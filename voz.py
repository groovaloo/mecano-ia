"""Voz: transcrever o áudio do cliente (Whisper) e responder em voz (TTS). Precisa de OPENAI_API_KEY.

Sem chave, `disponivel()` é False: a conversa pede ao cliente que escreva.
"""
import io
import logging
import os
import re

from openai import OpenAI

log = logging.getLogger(__name__)

_EMOJIS = re.compile("[\U0001F600-\U0001F64F\U0001F300-\U0001F5FF\U0001F680-\U0001F6FF"
                     "\U0001F1E0-\U0001F1FF\U00002702-\U000027B0\U000024C2-\U0001F251]+", flags=re.UNICODE)

_INSTRUCOES = {
    "en": ("MANDATORY RULES: 1. Speak EXCLUSIVELY in English. 2. Use clear, professional English. "
           "3. Keep speech short, clear and professional. 4. Friendly but not exaggerated tone."),
    "pt": ("REGRAS OBRIGATÓRIAS: 1. Fala EXCLUSIVAMENTE em português de Portugal (PT-PT), com sotaque europeu. "
           "2. NUNCA uses português do Brasil nem inglês. "
           "3. Evita termos brasileiros: usa 'contacto' (não 'contato'), 'registo' (não 'registro'). "
           "4. Mantém a fala curta, clara e profissional. 5. Tom simpático, mas não exagerado."),
}


def disponivel() -> bool:
    return bool(os.getenv("OPENAI_API_KEY"))


def _cliente() -> OpenAI:
    return OpenAI(api_key=os.getenv("OPENAI_API_KEY"), timeout=60.0, max_retries=1)


def limpar_texto_para_voz(texto: str) -> str:
    """Remove emojis e símbolos que não devem ser lidos em voz alta."""
    texto = _EMOJIS.sub("", texto)
    texto = texto.replace("**", "").replace("__", "").replace("*", "").replace("`", "")
    return re.sub(r"\s+", " ", texto).strip()


def transcrever(audio: bytes) -> str:
    """Texto do áudio (.ogg/.oga do Telegram; o Whisper aceita-o sem ffmpeg). "" se falhar."""
    try:
        ficheiro = ("voz.oga", io.BytesIO(audio))
        return (getattr(_cliente().audio.transcriptions.create(model="whisper-1", file=ficheiro), "text", "")
                or "").strip()
    except Exception:
        log.exception("Falha na transcrição")
        return ""


def falar(texto: str, idioma: str = "pt") -> bytes:
    """Áudio opus com o texto dito pela Sofia. b"" se falhar (a conversa responde então por texto)."""
    try:
        resp = _cliente().audio.speech.create(
            model="gpt-4o-mini-tts", voice="shimmer", input=limpar_texto_para_voz(texto),
            instructions=_INSTRUCOES.get(idioma, _INSTRUCOES["pt"]), response_format="opus", speed=1.2)
        data = getattr(resp, "content", None)
        if data is None:
            data = resp.read()
        return bytes(data) if data else b""
    except Exception:
        log.exception("Falha na voz (TTS)")
        return b""
