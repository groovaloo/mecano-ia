import os
import sqlite3
import sys
import tempfile
import unittest

from cryptography.fernet import Fernet

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
ANTIGA, NOVA = Fernet.generate_key().decode(), Fernet.generate_key().decode()
os.environ["MECANOIA_SECRET_KEY"] = ANTIGA

_pasta = tempfile.TemporaryDirectory()

import admin_menu  # noqa: E402
import cifra  # noqa: E402
import db  # noqa: E402
import oficina  # noqa: E402
import rodar_chave  # noqa: E402

CLIENTE = {"nome": "Maria Exemplo", "telemovel": "900000000", "matricula": "AA-00-BB", "assunto": "revisão"}


def tearDownModule():
    _pasta.cleanup()


def base():
    return oficina.atual().pasta / "sofia_cliente.sqlite3"


def sql(consulta, args=()):
    conn = sqlite3.connect(base())
    with conn:
        linhas = conn.execute(consulta, args).fetchall()
    conn.close()
    return linhas


class Dados(unittest.TestCase):
    def setUp(self):
        os.environ["MECANOIA_SECRET_KEY"] = ANTIGA
        os.environ["MECANOIA_DADOS"] = _pasta.name
        ativa = oficina.usar(oficina.obter("oficina_exemplo"))
        ativa.__enter__()
        self.addCleanup(ativa.__exit__, None, None, None)
        db.get_db_connection().close()
        for tabela in ("clientes", "messages", "sessions", "processos", "pecas_encomendas", "agenda"):
            sql(f"DELETE FROM {tabela}")
        for campo, valor in CLIENTE.items():
            db.guardar_dado_parcial("1", campo, valor)

    def test_campos_pessoais_cifrados_na_base(self):
        linha = sql("SELECT nome, telemovel, matricula, assunto FROM clientes")[0]
        for guardado, original in zip(linha, CLIENTE.values()):
            self.assertNotIn(original, guardado)
        dados = db.obter_dados_parciais("1")
        self.assertEqual({c: dados[c] for c in CLIENTE}, CLIENTE)

    def test_listagem_e_pesquisa_do_patrao(self):
        self.assertEqual(db.listar_todos_clientes()[0]["nome"], "Maria Exemplo")
        self.assertEqual(len(db.procurar_por_nome("maria")), 1)
        self.assertEqual(len(db.procurar_por_matricula("aa-00")), 1)
        self.assertEqual(db.procurar_por_nome("outra"), [])

    def test_chave_errada_fica_visivel(self):
        os.environ["MECANOIA_SECRET_KEY"] = NOVA
        with self.assertLogs("cifra", "ERROR"):
            self.assertEqual(db.obter_dado_parcial("1", "nome"), cifra.ILEGIVEL)

    def test_sem_chave_falha(self):
        os.environ["MECANOIA_SECRET_KEY"] = ""
        with self.assertRaises(RuntimeError):
            cifra.verificar_chave()

    def test_troca_de_chave_inclui_dados_antigos_sem_cifra(self):
        sql("UPDATE clientes SET matricula = 'ZZ-99-ZZ'")
        os.environ["MECANOIA_SECRET_KEY"] = f"{NOVA},{ANTIGA}"
        self.assertEqual(rodar_chave.rodar(base()), 4)
        os.environ["MECANOIA_SECRET_KEY"] = NOVA
        dados = db.obter_dados_parciais("1")
        self.assertEqual((dados["nome"], dados["matricula"]), ("Maria Exemplo", "ZZ-99-ZZ"))

    def test_troca_de_chave_e_tudo_ou_nada(self):
        antes = sql("SELECT * FROM clientes")
        sql("INSERT INTO agenda (notas) VALUES (?)", (Fernet(Fernet.generate_key()).encrypt(b"x").decode(),))
        os.environ["MECANOIA_SECRET_KEY"] = f"{NOVA},{ANTIGA}"
        with self.assertRaises(Exception):
            rodar_chave.rodar(base())
        self.assertEqual(sql("SELECT * FROM clientes"), antes)

    def test_nome_na_agenda_cifrado(self):
        admin_menu.agendar_state.update(servico="x", servico_nome="Lavagem", dia="2030-01-02", hora="10:00")
        admin_menu._agendar_confirmar_e_gravar("Maria Exemplo")
        notas = sql("SELECT notas FROM agenda")[0][0]
        self.assertNotIn("Maria", notas)
        self.assertEqual(cifra.decifrar(notas), "Cliente: Maria Exemplo")

    def test_apagar_cliente_nao_deixa_nada(self):
        sql("INSERT INTO processos (id, cliente_id, status) VALUES (7, '1', 'aberto')")
        sql("INSERT INTO pecas_encomendas (processo_id, descricao) VALUES (7, 'filtro')")
        db.update_session_after_message("1", "olá")
        db.apagar_cliente("1")
        for tabela in ("clientes", "messages", "processos", "pecas_encomendas"):
            self.assertEqual(sql(f"SELECT * FROM {tabela}"), [], tabela)


if __name__ == "__main__":
    unittest.main()
