"""Canal WhatsApp da Sofia, pela API oficial da Meta (WhatsApp Cloud API).

Só os clientes falam por aqui; o patrão continua com o seu menu no Telegram (`main.py`).
A conversa é a mesma do Telegram: este ficheiro só recebe a mensagem, chama
`atendimento.atender` dentro da oficina certa e envia as respostas.

Configuração no .env (nunca no Git):
  WHATSAPP_VERIFY_TOKEN       frase escolhida por nós, que a Meta repete ao ligar o webhook
  WHATSAPP_APP_SECRET         segredo da app na Meta: confirma que o pedido vem mesmo da Meta
  WHATSAPP_TOKEN_<ID>         token de acesso do número da oficina <ID>
  WHATSAPP_PHONE_ID_<ID>      identificador do número de WhatsApp da oficina <ID>
  WHATSAPP_PORTA              porta do servidor (por omissão 8080)

Cada número de WhatsApp pertence a uma oficina: a Meta diz-nos para que número foi
a mensagem (phone_number_id) e é por aí que escolhemos a oficina, sem misturar dados.

Correr:  python whatsapp.py   (precisa de um endereço https público: túnel ou servidor)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import httpx

import atendimento
import oficina

logger = logging.getLogger("whatsapp")

GRAPH = "https://graph.facebook.com/" + os.getenv("WHATSAPP_GRAPH_VERSION", "v23.0")
PREFIXO = "wa"  # os clientes do WhatsApp ficam "wa351912345678", nunca iguais a um do Telegram
BOTOES_IDIOMA = (("lang_pt", "Português"), ("lang_en", "English"))
LIMITE_TEXTO = 4096  # máximo de uma mensagem de texto no WhatsApp


# ---------------------------------------------------------------- receber

def verificar_subscricao(params: dict, verify_token: str) -> str | None:
    """Pedido GET da Meta ao ligar o webhook: devolve o desafio se a frase bater certo."""
    if not verify_token:
        return None
    modo = params.get("hub.mode")
    frase = params.get("hub.verify_token", "")
    if modo == "subscribe" and hmac.compare_digest(frase, verify_token):
        return params.get("hub.challenge", "")
    return None


def assinatura_valida(corpo: bytes, cabecalho: str, segredo: str) -> bool:
    """X-Hub-Signature-256: só aceitamos pedidos assinados com o segredo da nossa app."""
    if not segredo or not cabecalho or not cabecalho.startswith("sha256="):
        return False
    esperado = hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(cabecalho[len("sha256="):], esperado)


@dataclass
class Mensagem:
    phone_id: str        # número da oficina que recebeu a mensagem
    de: str              # número do cliente (wa_id)
    id: str              # identificador da mensagem (a Meta pode reenviar a mesma)
    tipo: str            # "texto", "audio", "idioma" ou "outro"
    texto: str = ""
    media_id: str = ""
    idioma: str = ""


def extrair_mensagens(payload: dict) -> list[Mensagem]:
    """Tira do aviso da Meta as mensagens dos clientes (ignora estados de entrega, etc.)."""
    mensagens = []
    for entrada in payload.get("entry", []) or []:
        for mudanca in entrada.get("changes", []) or []:
            valor = mudanca.get("value", {}) or {}
            phone_id = str((valor.get("metadata") or {}).get("phone_number_id", ""))
            for m in valor.get("messages", []) or []:
                base = dict(phone_id=phone_id, de=str(m.get("from", "")), id=str(m.get("id", "")))
                tipo = m.get("type")
                if tipo == "text":
                    mensagens.append(Mensagem(tipo="texto", texto=(m.get("text") or {}).get("body", ""), **base))
                elif tipo == "audio":
                    mensagens.append(Mensagem(tipo="audio", media_id=(m.get("audio") or {}).get("id", ""), **base))
                elif tipo == "interactive":
                    botao = (m.get("interactive") or {}).get("button_reply") or {}
                    escolha = botao.get("id", "")
                    if escolha.startswith("lang_"):
                        mensagens.append(Mensagem(tipo="idioma", idioma=escolha[5:], **base))
                    else:
                        mensagens.append(Mensagem(tipo="texto", texto=botao.get("title", ""), **base))
                elif tipo == "button":  # resposta a um botão de modelo
                    mensagens.append(Mensagem(tipo="texto", texto=(m.get("button") or {}).get("text", ""), **base))
                else:
                    mensagens.append(Mensagem(tipo="outro", **base))
    return [m for m in mensagens if m.phone_id and m.de and m.id]


class JaVistas:
    """Lembra as últimas mensagens tratadas: a Meta reenvia se não responder a tempo."""

    def __init__(self, maximo: int = 5000):
        self._ids: OrderedDict[str, None] = OrderedDict()
        self.maximo = maximo

    def primeira_vez(self, mid: str) -> bool:
        if mid in self._ids:
            return False
        self._ids[mid] = None
        if len(self._ids) > self.maximo:
            self._ids.popitem(last=False)
        return True


# ---------------------------------------------------------------- oficinas

def oficina_do_numero(phone_id: str):
    """Qual a oficina dona deste número de WhatsApp (ou None)."""
    for o in oficina.todas():
        if os.getenv(f"WHATSAPP_PHONE_ID_{o.id.upper()}", "").strip() == phone_id:
            return o
    return None


def token_da(o) -> str:
    return os.getenv(f"WHATSAPP_TOKEN_{o.id.upper()}", "").strip()


# ---------------------------------------------------------------- enviar

class ClienteMeta:
    """Fala com a API da Meta em nome de um número de WhatsApp."""

    def __init__(self, phone_id: str, token: str, http: httpx.Client | None = None):
        self.phone_id = phone_id
        self.http = http or httpx.Client(timeout=30)
        self.cabecalhos = {"Authorization": f"Bearer {token}"}

    def _mensagem(self, para: str, corpo: dict) -> None:
        r = self.http.post(f"{GRAPH}/{self.phone_id}/messages", headers=self.cabecalhos,
                           json={"messaging_product": "whatsapp", "to": para, **corpo})
        r.raise_for_status()

    def enviar_texto(self, para: str, texto: str) -> None:
        for i in range(0, len(texto), LIMITE_TEXTO) or [0]:
            self._mensagem(para, {"type": "text", "text": {"body": texto[i:i + LIMITE_TEXTO]}})

    def enviar_botoes_idioma(self, para: str, texto: str) -> None:
        self._mensagem(para, {"type": "interactive", "interactive": {
            "type": "button",
            "body": {"text": texto[:1024]},
            "action": {"buttons": [{"type": "reply", "reply": {"id": i, "title": t}}
                                   for i, t in BOTOES_IDIOMA]},
        }})

    def enviar_audio(self, para: str, audio: bytes) -> None:
        r = self.http.post(f"{GRAPH}/{self.phone_id}/media", headers=self.cabecalhos,
                           data={"messaging_product": "whatsapp", "type": "audio/ogg"},
                           files={"file": ("sofia.ogg", audio, "audio/ogg")})
        r.raise_for_status()
        self._mensagem(para, {"type": "audio", "audio": {"id": r.json()["id"]}})

    def descarregar(self, media_id: str) -> bytes:
        info = self.http.get(f"{GRAPH}/{media_id}", headers=self.cabecalhos)
        info.raise_for_status()
        ficheiro = self.http.get(info.json()["url"], headers=self.cabecalhos)
        ficheiro.raise_for_status()
        return ficheiro.content


# ---------------------------------------------------------------- tratar

AVISO_SO_TEXTO = {"pt": "Por agora só consigo ler texto e mensagens de voz.",
                  "en": "For now I can only read text and voice messages."}


def tratar(m: Mensagem, cliente) -> None:
    """Uma mensagem de um cliente -> respostas da Sofia, dentro da oficina dona do número."""
    o = oficina_do_numero(m.phone_id)
    if o is None:
        logger.warning("Mensagem para um número sem oficina: %s", m.phone_id)
        return
    user_id = PREFIXO + m.de
    with oficina.usar(o):
        if m.tipo == "idioma":
            respostas = atendimento.escolher_idioma(user_id, m.idioma)
        elif m.tipo == "audio":
            respostas = atendimento.atender(user_id, audio=cliente.descarregar(m.media_id))
        elif m.tipo == "texto":
            respostas = atendimento.atender(user_id, m.texto)
        else:
            idioma = atendimento.user_languages.get(user_id, "pt")
            respostas = [atendimento.Resposta(AVISO_SO_TEXTO.get(idioma, AVISO_SO_TEXTO["pt"]))]
    for r in respostas:
        if r.escolher_idioma:
            cliente.enviar_botoes_idioma(m.de, r.texto)
        elif r.voz is not None:
            cliente.enviar_audio(m.de, r.voz)
        elif r.texto:
            cliente.enviar_texto(m.de, r.texto)


# ---------------------------------------------------------------- servidor

class Webhook:
    """Recebe os avisos da Meta. Responde logo 200 e trata a mensagem noutra thread,
    porque a Sofia pode demorar uns segundos e a Meta reenvia se esperar demais."""

    def __init__(self, verify_token: str, segredo: str, fazer_cliente=None, trabalhadores: int = 4):
        self.verify_token = verify_token
        self.segredo = segredo
        self.vistas = JaVistas()
        self.fila = ThreadPoolExecutor(max_workers=trabalhadores)
        self.fazer_cliente = fazer_cliente or (lambda o, phone_id: ClienteMeta(phone_id, token_da(o)))

    def get(self, query: str) -> tuple[int, str]:
        params = {k: v[0] for k, v in parse_qs(query).items()}
        desafio = verificar_subscricao(params, self.verify_token)
        return (200, desafio) if desafio is not None else (403, "")

    def post(self, corpo: bytes, assinatura: str) -> int:
        if not assinatura_valida(corpo, assinatura, self.segredo):
            return 403
        try:
            payload = json.loads(corpo or b"{}")
        except ValueError:
            return 400
        for m in extrair_mensagens(payload):
            if self.vistas.primeira_vez(m.id):
                self.fila.submit(self._seguro, m)
        return 200

    def _seguro(self, m: Mensagem) -> None:
        try:
            o = oficina_do_numero(m.phone_id)
            if o is None:
                logger.warning("Número sem oficina: %s", m.phone_id)
                return
            tratar(m, self.fazer_cliente(o, m.phone_id))
        except Exception:
            logger.exception("Erro a tratar a mensagem %s", m.id)


def servidor(webhook: Webhook, porta: int) -> ThreadingHTTPServer:
    class Pedido(BaseHTTPRequestHandler):
        def _responder(self, codigo: int, texto: str = "") -> None:
            corpo = texto.encode()
            self.send_response(codigo)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def do_GET(self):
            codigo, texto = webhook.get(urlparse(self.path).query)
            self._responder(codigo, texto)

        def do_POST(self):
            tamanho = int(self.headers.get("Content-Length") or 0)
            corpo = self.rfile.read(min(tamanho, 1_000_000))
            self._responder(webhook.post(corpo, self.headers.get("X-Hub-Signature-256", "")))

        def log_message(self, *args):  # sem números de telefone no terminal
            pass

    return ThreadingHTTPServer(("0.0.0.0", porta), Pedido)


def main():
    from dotenv import load_dotenv
    import db

    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    verify, segredo = os.getenv("WHATSAPP_VERIFY_TOKEN", ""), os.getenv("WHATSAPP_APP_SECRET", "")
    if not verify or not segredo:
        raise SystemExit("Faltam WHATSAPP_VERIFY_TOKEN e WHATSAPP_APP_SECRET no .env.")
    ativas = [o for o in oficina.carregar() if token_da(o) and os.getenv(f"WHATSAPP_PHONE_ID_{o.id.upper()}")]
    if not ativas:
        raise SystemExit("Nenhuma oficina com WHATSAPP_TOKEN_<ID> e WHATSAPP_PHONE_ID_<ID> no .env.")
    db.init_dbs()
    porta = int(os.getenv("WHATSAPP_PORTA", "8080"))
    logger.info("WhatsApp: %s oficina(s), porta %s", len(ativas), porta)
    servidor(Webhook(verify, segredo), porta).serve_forever()


if __name__ == "__main__":
    main()
