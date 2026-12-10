"""Conversa com a IA, igual para o cliente e para o responsável, em qualquer canal.

    responder(user_id, texto=..., audio=..., role=..., idioma=...) -> str (texto) ou bytes (voz)

Passos: áudio -> texto (voz.py) · histórico · aberto/fechado (horario.py) · modelo (sofia_brain/modelo.py)
· guardas do cliente (sofia_rules.py) · texto -> voz, se o cliente falou por voz.
Se o modelo não estiver disponível, responde com uma mensagem fixa e o telefone da oficina.
"""
import logging

import db
import horario
import idioma as idiomas
import oficina
import voz
from modelo import ModeloIndisponivel
from sofia_brain import gera_resposta
from sofia_rules import aplica_regras_finas

log = logging.getLogger(__name__)

_FIXAS = {
    "pt": {"sem_audio": "Não consegui perceber o áudio. Pode repetir, por favor?",
           "so_texto": "De momento só consigo responder a mensagens escritas. Pode escrever, por favor?",
           "vazia": "Nenhuma mensagem recebida."},
    "en": {"sem_audio": "I couldn't understand the audio. Could you repeat, please?",
           "so_texto": "Right now I can only answer written messages. Could you type it, please?",
           "vazia": "No message received."},
}


def _fixa(chave: str, lingua: str | None) -> str:
    return _FIXAS.get(lingua or "pt", _FIXAS["pt"])[chave]


def sem_resposta(lingua: str | None = None) -> str:
    """Resposta quando a IA não está disponível (sem modelo, sem rede, erro do fornecedor)."""
    telefone = oficina.atual().dados.get("telefone")
    if lingua == "en":
        return "I can't answer right now. Please try again later" + (f" or call us on {telefone}." if telefone else ".")
    return "De momento não consigo responder. Tente mais tarde" + (f" ou ligue-nos para o {telefone}." if telefone else ".")


def _historico(user_id, texto, role):
    if role == "patrão":
        pendentes = db.obter_usuarios_pendentes()
        resumo = ("Pedidos pendentes: " + "; ".join(
            f"{p.get('nome') or '?'} ({p.get('assunto') or 'sem assunto'})" for p in pendentes)
            if pendentes else "Não há pedidos pendentes.")
        return [{"role": "user", "content": resumo}, {"role": "user", "content": texto}]
    rows = db.list_messages(user_id, limit=6)
    return [{"role": "user" if r["direction"] == "user" else "assistant", "content": r["text"]}
            for r in reversed(rows)]


def responder(user_id, texto: str | None = None, audio: bytes | None = None, role: str = "cliente",
              idioma: str | None = None):
    """Resposta da Sofia a uma mensagem: str, ou bytes (opus) se o cliente falou por voz."""
    por_voz = False
    texto = (texto or "").strip()
    if not texto and audio:
        if not voz.disponivel():
            return _fixa("so_texto", idioma)
        por_voz = True
        texto = voz.transcrever(audio)
        if not texto:
            return _fixa("sem_audio", idioma)
    if not texto:
        return _fixa("vazia", idioma)

    db.update_session_after_message(user_id, texto, "user")
    contexto = "DENTRO_DE_HORARIO" if horario.oficina_aberta(oficina.atual().dados) else "FORA_DE_HORARIO"
    try:
        resposta = gera_resposta(texto, contexto, _historico(user_id, texto, role), role,
                                 idioma=idioma, user_id=user_id)
    except ModeloIndisponivel:
        log.exception("Modelo indisponível ao responder a %s", user_id)
        return sem_resposta(idioma)

    if role != "patrão":  # filtros de preços, marcações e avisos são para clientes
        resposta = aplica_regras_finas(texto, resposta, contexto, user_id, idioma=idioma or "pt")
    db.update_session_after_message(user_id, resposta, "assistant")

    if not por_voz:
        return resposta
    audio_resposta = voz.falar(resposta, idiomas.detectar(resposta) or idioma or "pt")
    return audio_resposta or resposta
