"""Avisos ao responsável da oficina (Telegram e, se configurado, n8n e CRM).

Dois tipos, para não o encher de mensagens:
  - avisar_pedido_novo: uma vez, quando o cliente acaba o registo (nome, telefone, assunto);
  - avisar_conversa: quando o cliente pede uma marcação ou para falar com alguém,
    no máximo um aviso por cliente a cada INTERVALO_CONVERSA (memória do processo).
"""
import asyncio
import logging
import os
from datetime import datetime, timedelta

import httpx
from telegram import Bot

import crm
import db
import oficina

log = logging.getLogger(__name__)

async def enviar_ao_n8n(mensagem: str, tentativas: int = 2) -> bool:
    """Entrega o pedido a um fluxo n8n, se estiver configurado. Uma falha nunca para a Sofia."""
    url, token = os.getenv("N8N_URL"), os.getenv("N8N_TOKEN")
    if not url or not token:
        return False
    corpo = {"oficina": oficina.atual().id, "pedido": mensagem}
    for tentativa in range(1, tentativas + 1):
        try:
            async with httpx.AsyncClient(timeout=5) as cliente:
                r = await cliente.post(url, json=corpo, headers={"X-Sofia-Token": token})
            r.raise_for_status()
            return True
        except httpx.HTTPError as e:
            # sem o texto do cliente nos registos
            log.warning("n8n falhou (tentativa %s): %s", tentativa, type(e).__name__)
            if tentativa < tentativas:
                await asyncio.sleep(1)
    return False

async def notificar_responsavel(mensagem: str):
    await enviar_ao_n8n(mensagem)
    o = oficina.atual()
    token, admin_id = o.token, o.admin_id
    
    if not token or not admin_id:
        log.error("Oficina %s sem token ou responsável no .env: aviso não enviado", o.id)
        return

    try:
        bot = Bot(token=token)
        await bot.send_message(chat_id=admin_id, text=mensagem)
        log.info("Aviso enviado ao responsável da oficina %s", o.id)
    except Exception:
        log.exception("Falha ao enviar o aviso ao responsável da oficina %s", o.id)

def disparar_aviso(texto):
    """Chamada de código síncrono, dentro do loop do bot ou numa thread à parte."""
    try:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # thread sem loop (a resposta da IA corre assim); a oficina atual vai junto
            asyncio.run(notificar_responsavel(texto))
        else:
            loop.create_task(notificar_responsavel(texto))
    except Exception:
        log.exception("Falha ao disparar o aviso")


INTERVALO_CONVERSA = timedelta(hours=12)
_ultimo_aviso = oficina.PorOficina()  # user_id -> hora do último aviso da conversa


def _cliente(user_id) -> dict:
    return db.obter_dados_parciais(user_id) or {}


def avisar_pedido_novo(user_id) -> None:
    """O cliente acabou o registo: um aviso com os dados para o responsável ligar."""
    c = _cliente(user_id)
    _ultimo_aviso[str(user_id)] = datetime.now()  # a conversa a seguir não repete o aviso
    disparar_aviso("PEDIDO NOVO\n\n"
                   f"Nome: {c.get('nome') or '---'}\n"
                   f"Tel: {c.get('telemovel') or '---'}\n"
                   f"Assunto: {c.get('assunto') or '---'}\n"
                   f"Idioma: {c.get('idioma') or 'pt'}\n\n"
                   "Depois de ligar, marque como contactado em Pendentes.")
    crm.registar(user_id, "Pedido novo")


def avisar_conversa(user_id, motivo: str, texto_cliente: str) -> bool:
    """Aviso durante a conversa (ex.: pede marcação). Devolve False se já houve um há pouco tempo."""
    chave = str(user_id or "")
    agora = datetime.now()
    ultimo = _ultimo_aviso.get(chave)
    if ultimo and agora - ultimo < INTERVALO_CONVERSA:
        return False
    _ultimo_aviso[chave] = agora
    c = _cliente(user_id) if user_id else {}
    quem = f"{c.get('nome') or 'Cliente sem nome'} ({c.get('telemovel') or 'sem telefone'})"
    disparar_aviso(f"{motivo}\n\nCliente: {quem}\nDisse: \"{texto_cliente[:300]}\"")
    if user_id:
        crm.registar(user_id, motivo, texto_cliente)
    return True
