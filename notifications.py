import asyncio
import logging
import os

import httpx
from telegram import Bot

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
        await bot.send_message(chat_id=admin_id, text=f"NOVO PEDIDO NA OFICINA\n\n{mensagem}")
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
