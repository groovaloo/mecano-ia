"""Canal de telefone da Sofia: atende chamadas pela Twilio (Programmable Voice).

A Twilio liga o número da oficina a este servidor. Em cada vez que o cliente fala, a Twilio
passa o que ouviu para texto (<Gather input="speech">) e nós devolvemos o que a Sofia diz
(<Say>, voz portuguesa). A conversa é a mesma do Telegram e do WhatsApp (`atendimento.py`).

Diferenças do telefone:
  - não há botões: o idioma começa em português (o cliente pode falar inglês depois);
  - o número que liga fica como o do cliente ("tel+351912345678");
  - no passo do telefone, "nove um dois..." passa a "912...";
  - se o cliente não diz nada duas vezes, ou se despede, a Sofia desliga com educação.

Configuração no .env (nunca no Git):
  TWILIO_AUTH_TOKEN          confirma que o pedido vem mesmo da Twilio (assinatura)
  TELEFONE_URL_PUBLICO       endereço https público deste servidor (ex.: https://x.exemplo.pt)
  TELEFONE_NUMERO_<ID>       número da oficina <ID> na Twilio (ex.: +351210000000)
  TELEFONE_PORTA             porta do servidor (por omissão 8090)

Correr:  python telefone.py
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import re
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse
from xml.sax.saxutils import escape, quoteattr

import atendimento
import db
import deterministic_flow as df
import oficina

logger = logging.getLogger("telefone")

PREFIXO = "tel"
MAX_SILENCIOS = 2
VOZ = {"pt": ("pt-PT", "Polly.Ines-Neural"), "en": ("en-GB", "Polly.Amy-Neural")}
FRASES = {
    "pt": {"ola": "Olá, fala a Sofia, a assistente da {nome}.",
           "repetir": "Desculpe, não ouvi. Pode repetir?",
           "adeus": "Obrigada pela chamada. Bom dia!",
           "silencio": "Não consegui ouvir. Pode voltar a ligar, ou escrever-nos. Obrigada!",
           "erro": "Desculpe, estou com um problema. Ligue mais tarde, por favor."},
    "en": {"ola": "Hello, this is Sofia, the assistant at {nome}.",
           "repetir": "Sorry, I didn't hear you. Could you repeat?",
           "adeus": "Thank you for calling. Goodbye!",
           "silencio": "I couldn't hear you. Please call again or write to us. Thank you!",
           "erro": "Sorry, I'm having a problem. Please call later."},
}
DESPEDIDAS = ("adeus", "e tudo", "era so isso", "so isso obrigad", "tchau", "goodbye", "bye", "that's all")
NUMEROS = {"zero": "0", "um": "1", "uma": "1", "dois": "2", "duas": "2", "tres": "3", "quatro": "4",
           "cinco": "5", "seis": "6", "sete": "7", "oito": "8", "nove": "9",
           "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
           "seven": "7", "eight": "8", "nine": "9", "oh": "0"}


def _simples(texto: str) -> str:
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def numeros_falados(texto: str) -> str:
    """'nove um dois, três quatro' -> '912, 34' (só palavras de algarismos; o resto fica)."""
    t = re.sub(r"[a-z]+", lambda m: NUMEROS.get(m.group(0), m.group(0)), _simples(texto))
    return re.sub(r"(?<=\d) (?=\d)", "", t)


def e_despedida(texto: str) -> bool:
    t = _simples(texto)
    return any(d in t for d in DESPEDIDAS)


# ---------------------------------------------------------------- segurança

def assinatura_twilio(url: str, params: dict, token: str) -> str:
    """Assinatura que a Twilio põe em X-Twilio-Signature: HMAC-SHA1 do URL + parâmetros ordenados."""
    dados = url + "".join(k + params[k] for k in sorted(params))
    return base64.b64encode(hmac.new(token.encode(), dados.encode(), hashlib.sha1).digest()).decode()


def assinatura_valida(url: str, params: dict, cabecalho: str, token: str) -> bool:
    if not token or not cabecalho:
        return False
    return hmac.compare_digest(assinatura_twilio(url, params, token), cabecalho)


# ---------------------------------------------------------------- TwiML

def _say(texto: str, idioma: str) -> str:
    lingua, voz = VOZ.get(idioma, VOZ["pt"])
    return f"<Say language={quoteattr(lingua)} voice={quoteattr(voz)}>{escape(texto)}</Say>"


def twiml(*partes: str) -> str:
    return '<?xml version="1.0" encoding="UTF-8"?><Response>' + "".join(partes) + "</Response>"


def ouvir(dizer: list[str], idioma: str, silencios: int = 0) -> str:
    """Diz as frases e fica à escuta; sem resposta, volta a /voz/resposta a contar o silêncio."""
    lingua, _ = VOZ.get(idioma, VOZ["pt"])
    acao = quoteattr("/voz/resposta?" + urlencode({"silencios": silencios}))
    falas = "".join(_say(t, idioma) for t in dizer if t)
    return twiml(f'<Gather input="speech" language={quoteattr(lingua)} speechTimeout="auto" '
                 f'action={acao} method="POST">{falas}</Gather>',
                 f'<Redirect method="POST">{escape("/voz/resposta?" + urlencode({"silencios": silencios + 1, "vazio": 1}))}</Redirect>')


def desligar(texto: str, idioma: str) -> str:
    return twiml(_say(texto, idioma), "<Hangup/>")


# ---------------------------------------------------------------- chamadas

def oficina_do_numero(numero: str):
    for o in oficina.todas():
        if os.getenv(f"TELEFONE_NUMERO_{o.id.upper()}", "").replace(" ", "") == numero.replace(" ", ""):
            return o
    return None


def _idioma(user_id: str) -> str:
    return atendimento.user_languages.get(user_id) or db.obter_idioma_cliente(user_id) or "pt"


def chamada_nova(params: dict) -> str:
    """O cliente ligou: cumprimenta e faz a primeira pergunta (ou convida a falar)."""
    o = oficina_do_numero(params.get("To", ""))
    if o is None:
        logger.warning("Chamada para um número sem oficina")
        return desligar(FRASES["pt"]["erro"], "pt")
    user_id = PREFIXO + params.get("From", "")
    with oficina.usar(o):
        if not db.obter_idioma_cliente(user_id):
            atendimento.escolher_idioma(user_id, "pt")  # sem botões: começa em português
        idioma = _idioma(user_id)
        ola = FRASES[idioma]["ola"].format(nome=o.dados.get("nome", "oficina"))
        estado, dados = df.get_user_state(user_id, idioma)
        if dados and dados.get("nome") and dados.get("assunto"):
            segue = "Em que posso ajudar?" if idioma == "pt" else "How can I help?"
        else:
            segue = df.get_next_question(estado, idioma)
    return ouvir([ola, segue], idioma)


def resposta(params: dict, query: dict) -> str:
    """O cliente falou (ou ficou calado): passa à Sofia e devolve o que ela diz."""
    o = oficina_do_numero(params.get("To", ""))
    if o is None:
        return desligar(FRASES["pt"]["erro"], "pt")
    user_id = PREFIXO + params.get("From", "")
    silencios = int(query.get("silencios", "0") or 0)
    with oficina.usar(o):
        idioma = _idioma(user_id)
        frases = FRASES[idioma]
        texto = (params.get("SpeechResult") or "").strip()
        if not texto:
            if silencios >= MAX_SILENCIOS:
                return desligar(frases["silencio"], idioma)
            return ouvir([frases["repetir"]], idioma, silencios)
        if e_despedida(texto):
            return desligar(frases["adeus"], idioma)
        estado, _ = df.get_user_state(user_id, idioma)
        if estado == df.WAITING_TELEMOVEL:
            texto = numeros_falados(texto)
        try:
            respostas = atendimento.atender(user_id, texto)
        except Exception:
            logger.exception("Erro na chamada")
            return desligar(frases["erro"], idioma)
        idioma = _idioma(user_id)
    return ouvir([r.texto for r in respostas if r.texto], idioma)


# ---------------------------------------------------------------- servidor

class Voz:
    def __init__(self, token: str, url_publico: str):
        self.token = token
        self.url_publico = url_publico.rstrip("/")

    def post(self, caminho: str, corpo: bytes, assinatura: str) -> tuple[int, str]:
        params = {k: v[0] for k, v in parse_qs(corpo.decode("utf-8", "replace"), keep_blank_values=True).items()}
        if not assinatura_valida(self.url_publico + caminho, params, assinatura, self.token):
            return 403, ""
        partes = urlparse(caminho)
        query = {k: v[0] for k, v in parse_qs(partes.query).items()}
        if partes.path == "/voz":
            return 200, chamada_nova(params)
        if partes.path == "/voz/resposta":
            return 200, resposta(params, query)
        return 404, ""


def servidor(voz: Voz, porta: int) -> ThreadingHTTPServer:
    class Pedido(BaseHTTPRequestHandler):
        def do_POST(self):
            tamanho = int(self.headers.get("Content-Length") or 0)
            corpo = self.rfile.read(min(tamanho, 100_000))
            codigo, xml = voz.post(self.path, corpo, self.headers.get("X-Twilio-Signature", ""))
            dados = xml.encode()
            self.send_response(codigo)
            self.send_header("Content-Type", "text/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)

        def log_message(self, *args):  # sem números de telefone no terminal
            pass

    return ThreadingHTTPServer(("0.0.0.0", porta), Pedido)


def main():
    from dotenv import load_dotenv

    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    token, url = os.getenv("TWILIO_AUTH_TOKEN", ""), os.getenv("TELEFONE_URL_PUBLICO", "")
    if not token or not url:
        raise SystemExit("Faltam TWILIO_AUTH_TOKEN e TELEFONE_URL_PUBLICO no .env.")
    ativas = [o for o in oficina.carregar() if os.getenv(f"TELEFONE_NUMERO_{o.id.upper()}")]
    if not ativas:
        raise SystemExit("Nenhuma oficina com TELEFONE_NUMERO_<ID> no .env.")
    db.init_dbs()
    porta = int(os.getenv("TELEFONE_PORTA", "8090"))
    logger.info("Telefone: %s oficina(s), porta %s", len(ativas), porta)
    servidor(Voz(token, url), porta).serve_forever()


if __name__ == "__main__":
    main()
