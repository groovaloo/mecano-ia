#!/usr/bin/env python3
"""Volta a cifrar todos os dados com a primeira chave de MECANOIA_SECRET_KEY.

Fazer uma cópia das bases de dados antes. Se algum valor não abrir, nada é alterado.
"""
import sqlite3

from dotenv import load_dotenv

import oficina
from cifra import CAMPOS_SENSIVEIS, recifrar

BASES = ("sofia_cliente.sqlite3", "sofia_admin.sqlite3")


def rodar(caminho):
    conn = sqlite3.connect(caminho)
    try:
        with conn:  # tudo ou nada
            alvos = [("clientes", c) for c in CAMPOS_SENSIVEIS] + [("agenda", "notas")]
            total = 0
            for tabela, campo in alvos:
                for rowid, valor in conn.execute(f"SELECT id, {campo} FROM {tabela}").fetchall():
                    if valor:
                        conn.execute(f"UPDATE {tabela} SET {campo} = ? WHERE id = ?", (recifrar(valor), rowid))
                        total += 1
        return total
    finally:
        conn.close()


if __name__ == "__main__":
    load_dotenv()
    for o in oficina.todas():
        with oficina.usar(o):
            for base in (o.pasta / b for b in BASES):
                if base.exists():
                    print(f"{base}: {rodar(base)} valores cifrados com a chave principal")
