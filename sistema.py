"""Ligação, por MCP, ao programa de cada oficina.

Em oficinas/<id>.json:
    "sistema": {"comando": ["{python}", "{codigo}/programa_demo.py", "{dados}/programa.sqlite3"],
                "ferramentas": ["procurar_peca", "pecas_em_falta", "listar_encomendas"]}

Só as ferramentas listadas podem ser usadas. O programa não recebe o .env da Sofia
(o cliente MCP passa apenas variáveis básicas como PATH e HOME).
"""
import asyncio
import logging
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import oficina

INDISPONIVEL = "Não consegui ligar ao programa da oficina."
TEMPO_LIMITE = 20
log = logging.getLogger(__name__)


def configurado() -> bool:
    return bool(oficina.atual().dados.get("sistema"))


def _parametros():
    o = oficina.atual()
    o.pasta.mkdir(parents=True, exist_ok=True)
    valores = {"python": sys.executable, "codigo": Path(__file__).resolve().parent, "dados": o.pasta.resolve()}
    comando = [parte.format(**valores) for parte in o.dados["sistema"]["comando"]]
    return StdioServerParameters(command=comando[0], args=comando[1:])


def _permitidas():
    return set(oficina.atual().dados["sistema"].get("ferramentas", []))


async def _com_sessao(acao):
    async with stdio_client(_parametros()) as (ler, escrever):
        async with ClientSession(ler, escrever) as sessao:
            await sessao.initialize()
            return await acao(sessao)


def _correr(acao):
    # chamado sempre fora do loop do bot (asyncio.to_thread)
    return asyncio.run(asyncio.wait_for(_com_sessao(acao), TEMPO_LIMITE))


def ferramentas() -> list[dict]:
    """Ferramentas permitidas, no formato que o modelo de linguagem espera."""
    if not configurado():
        return []
    try:
        resposta = _correr(lambda s: s.list_tools())
    except Exception:
        log.exception("Programa da oficina indisponível")
        return []
    return [{"type": "function", "function": {
                "name": t.name, "description": t.description or "", "parameters": t.inputSchema}}
            for t in resposta.tools if t.name in _permitidas()]


def chamar(nome: str, argumentos: dict | None = None) -> str:
    if not configurado() or nome not in _permitidas():
        return "Ferramenta não permitida."
    try:
        r = _correr(lambda s: s.call_tool(nome, argumentos or {}))
    except Exception:
        log.exception("Falha ao chamar %s", nome)
        return INDISPONIVEL
    texto = "\n".join(c.text for c in r.content if getattr(c, "type", "") == "text")
    return INDISPONIVEL if r.isError else texto
