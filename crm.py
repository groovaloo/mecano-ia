"""Ligação ao CRM da oficina (só no plano premium).

O que vai para o CRM:
  - pedido novo (o cliente acabou o registo): o contacto (nome, telefone, idioma) e uma nota
    com o assunto e o canal (Telegram, WhatsApp ou telefone);
  - durante a conversa, quando a Sofia avisa o responsável (marcação, reclamação, contacto):
    uma nota no mesmo contacto.
A Sofia nunca lê nem apaga nada no CRM; só acrescenta. Uma falha do CRM nunca para a conversa.

Dois tipos, escolhidos em oficinas/<id>.json:  "crm": {"tipo": "hubspot"}  ou  {"tipo": "webhook"}
  - hubspot: CRM gratuito da HubSpot. Procura o contacto pelo telefone (não duplica),
    cria-o se não existir e junta-lhe a nota. .env: CRM_TOKEN_<ID> (token de uma app privada,
    com permissão de escrita em contactos).
  - webhook: envia o evento em JSON para um endereço (n8n, Make, Zapier ou o programa da
    própria oficina), que o põe em qualquer CRM. Assinado com HMAC-SHA256 no cabeçalho
    X-Sofia-Assinatura. .env: CRM_URL_<ID> e CRM_TOKEN_<ID>.
"""
from __future__ import annotations

import contextvars
import hashlib
import hmac
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone

import httpx

import db
import oficina

log = logging.getLogger(__name__)

HUBSPOT = "https://api.hubapi.com"
NOTA_PARA_CONTACTO = 202  # tipo de associação da HubSpot: nota -> contacto
TIPOS = ("hubspot", "webhook")
CANAIS = (("wa", "WhatsApp"), ("tel", "Telefone"))


def canal(user_id: str) -> str:
    for prefixo, nome in CANAIS:
        if str(user_id).startswith(prefixo):
            return nome
    return "Telegram"


def configuracao(o) -> dict | None:
    """Configuração do CRM desta oficina, ou None se não tiver (ou não for premium)."""
    cfg = o.dados.get("crm")
    if not cfg:
        return None
    if o.dados.get("tier") != "premium":
        log.warning("Oficina %s tem CRM configurado mas não é premium: ignorado", o.id)
        return None
    if cfg.get("tipo") not in TIPOS:
        log.error("Oficina %s: crm.tipo tem de ser um de %s", o.id, TIPOS)
        return None
    sufixo = o.id.upper()
    return {"tipo": cfg["tipo"], "token": os.getenv(f"CRM_TOKEN_{sufixo}", "").strip(),
            "url": os.getenv(f"CRM_URL_{sufixo}", "").strip()}


def evento(user_id, tipo: str, texto: str = "") -> dict:
    """O que se envia: só os dados que o responsável já recebe no aviso."""
    c = db.obter_dados_parciais(user_id) or {}
    return {"oficina": oficina.atual().id, "tipo": tipo, "canal": canal(user_id),
            "data": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "nome": c.get("nome") or "", "telefone": c.get("telemovel") or "",
            "idioma": c.get("idioma") or "pt", "assunto": c.get("assunto") or "",
            "texto": (texto or "")[:500]}


# ---------------------------------------------------------------- webhook

def assinar(corpo: bytes, token: str) -> str:
    return "sha256=" + hmac.new(token.encode(), corpo, hashlib.sha256).hexdigest()


def enviar_webhook(ev: dict, cfg: dict, http: httpx.Client) -> None:
    if not cfg["url"] or not cfg["token"]:
        raise ValueError("faltam CRM_URL_<ID> ou CRM_TOKEN_<ID>")
    corpo = json.dumps(ev, ensure_ascii=False).encode()
    r = http.post(cfg["url"], content=corpo, headers={
        "Content-Type": "application/json", "X-Sofia-Assinatura": assinar(corpo, cfg["token"])})
    r.raise_for_status()


# ---------------------------------------------------------------- HubSpot

def _nota(ev: dict) -> str:
    linhas = [f"Sofia ({ev['canal']}): {ev['tipo']}"]
    if ev["assunto"]:
        linhas.append(f"Assunto: {ev['assunto']}")
    if ev["texto"]:
        linhas.append(f"Cliente disse: \"{ev['texto']}\"")
    return "\n".join(linhas)


def enviar_hubspot(ev: dict, cfg: dict, http: httpx.Client) -> str:
    """Procura o contacto pelo telefone; cria-o se faltar; junta a nota. Devolve o id do contacto."""
    if not cfg["token"]:
        raise ValueError("falta CRM_TOKEN_<ID>")
    if not ev["telefone"]:
        raise ValueError("cliente sem telefone: não há como o encontrar no CRM")
    cab = {"Authorization": f"Bearer {cfg['token']}"}
    r = http.post(f"{HUBSPOT}/crm/v3/objects/contacts/search", headers=cab, json={
        "filterGroups": [{"filters": [{"propertyName": "phone", "operator": "EQ", "value": ev["telefone"]}]}],
        "properties": ["phone"], "limit": 1})
    r.raise_for_status()
    encontrados = r.json().get("results") or []
    if encontrados:
        contacto = encontrados[0]["id"]
    else:
        nome, _, apelido = ev["nome"].partition(" ")
        r = http.post(f"{HUBSPOT}/crm/v3/objects/contacts", headers=cab, json={"properties": {
            "firstname": nome, "lastname": apelido, "phone": ev["telefone"],
            "hs_language": ev["idioma"], "hs_lead_status": "NEW"}})
        r.raise_for_status()
        contacto = r.json()["id"]
    r = http.post(f"{HUBSPOT}/crm/v3/objects/notes", headers=cab, json={
        "properties": {"hs_timestamp": ev["data"], "hs_note_body": _nota(ev)},
        "associations": [{"to": {"id": contacto}, "types": [
            {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": NOTA_PARA_CONTACTO}]}]})
    r.raise_for_status()
    return contacto


ENVIOS = {"webhook": enviar_webhook, "hubspot": enviar_hubspot}


# ---------------------------------------------------------------- entrada

def enviar(user_id, tipo: str, texto: str = "", http: httpx.Client | None = None,
           tentativas: int = 2, espera: float = 1.0) -> bool:
    """Envia agora (corre na oficina atual). Devolve True se o CRM aceitou."""
    o = oficina.atual()
    cfg = configuracao(o)
    if cfg is None:
        return False
    ev = evento(user_id, tipo, texto)
    http = http or httpx.Client(timeout=10)
    for tentativa in range(1, tentativas + 1):
        try:
            ENVIOS[cfg["tipo"]](ev, cfg, http)
            return True
        except ValueError as e:
            log.error("CRM da oficina %s: não enviado (%s)", o.id, e)
            return False
        except httpx.HTTPError as e:
            # sem dados do cliente nos registos
            log.warning("CRM da oficina %s falhou (tentativa %s): %s", o.id, tentativa, type(e).__name__)
            if tentativa < tentativas:
                time.sleep(espera)
    return False


def registar(user_id, tipo: str, texto: str = "") -> None:
    """Envia numa thread à parte, com a oficina atual: a conversa não espera pelo CRM."""
    if configuracao(oficina.atual()) is None:
        return
    contexto = contextvars.copy_context()
    threading.Thread(target=contexto.run, args=(enviar, user_id, tipo, texto), daemon=True).start()
