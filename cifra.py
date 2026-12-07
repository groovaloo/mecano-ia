"""Cifra dos dados pessoais guardados na base de dados (Fernet, com troca de chave).

MECANOIA_SECRET_KEY aceita uma ou várias chaves separadas por vírgulas: a primeira cifra,
todas decifram. Cada oficina pode ter a sua: MECANOIA_SECRET_KEY_<ID>. Para trocar de chave: pôr a nova à frente, correr rodar_chave.py e depois
retirar a antiga.
"""
import logging
import os

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

import oficina

CAMPOS_SENSIVEIS = ("nome", "telemovel", "matricula", "assunto")
ILEGIVEL = "[ilegível]"
_PREFIXO = "gAAAA"  # todos os tokens Fernet começam assim
log = logging.getLogger(__name__)


def _fernet():
    propria = os.getenv(f"MECANOIA_SECRET_KEY_{oficina.atual().id.upper()}")
    valor = propria or os.getenv("MECANOIA_SECRET_KEY", "")
    chaves = [c.strip() for c in valor.split(",") if c.strip()]
    if not chaves:
        raise RuntimeError("MECANOIA_SECRET_KEY não definida (pôr no .env, nunca no git).")
    return MultiFernet([Fernet(c.encode()) for c in chaves])


def verificar_chave():
    """Para a Sofia falhar logo ao arrancar, e não a meio de uma conversa."""
    _fernet()


def cifrar(valor):
    return _fernet().encrypt(valor.encode()).decode() if valor else valor


def decifrar(valor):
    """Texto antigo (nunca cifrado) passa tal como está; um token que não abre é registado."""
    if not valor or not valor.startswith(_PREFIXO):
        return valor
    try:
        return _fernet().decrypt(valor.encode()).decode()
    except InvalidToken:
        log.error("Não foi possível decifrar um campo: chave errada ou dados corrompidos.")
        return ILEGIVEL


def recifrar(valor):
    """Passa um valor (antigo ou cifrado com outra chave) para a chave principal."""
    if not valor:
        return valor
    if valor.startswith(_PREFIXO):
        return _fernet().rotate(valor.encode()).decode()  # falha alto se nenhuma chave abrir
    return cifrar(valor)
