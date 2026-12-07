"""Programa de oficina de DEMONSTRAÇÃO, exposto por MCP (armazém e encomendas, só leitura).

Faz o papel do programa real de uma oficina: a Sofia só o conhece pelas ferramentas MCP,
por isso trocá-lo por outro servidor MCP não muda o código da Sofia. Os dados são inventados.

Uso: python programa_demo.py <caminho_da_base.sqlite3>
"""
import sqlite3
import sys
from contextlib import closing

from mcp.server.fastmcp import FastMCP

BASE = sys.argv[1] if len(sys.argv) > 1 else "programa_demo.sqlite3"
ESTADOS = ("pedida", "enviada", "recebida")
mcp = FastMCP("oficina-demo")


def ligar():
    conn = sqlite3.connect(BASE)
    with conn:
        conn.execute("CREATE TABLE IF NOT EXISTS pecas (ref TEXT PRIMARY KEY, nome TEXT, stock INT, minimo INT)")
        conn.execute("CREATE TABLE IF NOT EXISTS encomendas "
                     "(id INTEGER PRIMARY KEY, ref TEXT, quantidade INT, estado TEXT, prevista TEXT)")
        if not conn.execute("SELECT 1 FROM pecas LIMIT 1").fetchone():
            conn.executemany("INSERT INTO pecas VALUES (?, ?, ?, ?)", [
                ("FO-001", "Filtro de óleo", 12, 5), ("PT-010", "Pastilhas de travão dianteiras", 2, 4),
                ("OL-530", "Óleo 5W30 (litros)", 40, 20), ("BT-070", "Bateria 70Ah", 0, 2),
            ])
            conn.executemany("INSERT INTO encomendas VALUES (?, ?, ?, ?, ?)", [
                (101, "BT-070", 3, "enviada", "2030-01-15"), (102, "PT-010", 6, "pedida", "2030-01-20"),
                (100, "FO-001", 10, "recebida", "2030-01-02"),
            ])
    return conn


def consultar(sql, args=()):
    with closing(ligar()) as conn:
        return conn.execute(sql, args).fetchall()


def _pecas(linhas):
    return "\n".join(f"{ref} {nome}: {stock} em armazém (mínimo {minimo})" for ref, nome, stock, minimo in linhas)


@mcp.tool()
def procurar_peca(texto: str) -> str:
    """Procura peças no armazém por nome ou referência e diz quantas há."""
    t = texto.casefold().strip()
    linhas = [p for p in consultar("SELECT * FROM pecas ORDER BY ref") if t in f"{p[0]} {p[1]}".casefold()]
    return _pecas(linhas) or f"Nenhuma peça encontrada para '{texto}'."


@mcp.tool()
def pecas_em_falta() -> str:
    """Lista as peças com stock abaixo do mínimo."""
    return _pecas(consultar("SELECT * FROM pecas WHERE stock < minimo ORDER BY ref")) or "Nada em falta."


@mcp.tool()
def listar_encomendas(estado: str = "") -> str:
    """Lista encomendas a fornecedores. estado: pedida, enviada, recebida ou vazio (as por receber)."""
    if estado and estado not in ESTADOS:
        return f"Estado desconhecido. Usar um de: {', '.join(ESTADOS)}."
    onde = "e.estado = ?" if estado else "e.estado != ?"
    linhas = consultar(
        "SELECT e.id, p.nome, e.quantidade, e.estado, e.prevista FROM encomendas e "
        f"JOIN pecas p ON p.ref = e.ref WHERE {onde} ORDER BY e.prevista", (estado or "recebida",))
    return "\n".join(f"Encomenda {i}: {q} x {n}, {s}, prevista {d}" for i, n, q, s, d in linhas) or "Sem encomendas."


if __name__ == "__main__":
    mcp.run()
