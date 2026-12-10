"""Duas oficinas no mesmo processo: nada de uma pode aparecer na outra."""
import asyncio
import json
import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cryptography.fernet import Fernet

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import admin_menu  # noqa: E402
import atendimento  # noqa: E402
import cifra  # noqa: E402
import db  # noqa: E402
import main  # noqa: E402
import notifications  # noqa: E402
import oficina  # noqa: E402
import sofia_brain  # noqa: E402

A, B = "oficina_exemplo", "demo_mecanica"
ENV = {
    "MECANOIA_SECRET_KEY": Fernet.generate_key().decode(),
    "TELEGRAM_TOKEN_OFICINA_EXEMPLO": "111:aaa",
    "ADMIN_ID_OFICINA_EXEMPLO": "1000",
    "TELEGRAM_TOKEN_DEMO_MECANICA": "222:bbb",
    "ADMIN_ID_DEMO_MECANICA": "2000",
}


class Mensagem:
    def __init__(self, texto, respostas):
        self.text, self.voice, self.from_user, self.message_id = texto, None, None, 1
        self.chat = SimpleNamespace(send_action=self._nada)
        self._respostas = respostas

    async def _nada(self, *a, **k):
        pass

    async def reply_text(self, texto, **k):
        self._respostas.append(texto)
        return self


class Base(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.pasta = Path(pasta.name)
        env = mock.patch.dict(os.environ, {**ENV, "MECANOIA_DADOS": pasta.name})
        env.start()
        self.addCleanup(env.stop)
        oficina.carregar()
        self.addCleanup(oficina._registo.clear)
        for estado in (atendimento.user_languages, atendimento.data_question_shown,
                       notifications._ultimo_aviso):  # memória entre testes
            estado._todos.clear()
        self.avisos_patch = mock.patch.object(notifications, "disparar_aviso")  # nada sai para o Telegram
        self.avisos = self.avisos_patch.start()
        self.addCleanup(mock.patch.stopall)
        db.init_dbs()
        self.a, self.b = oficina.obter(A), oficina.obter(B)

    def enviar(self, o, user_id, texto):
        """Passa uma mensagem pelo handler real do bot dessa oficina."""
        app = main.criar_app(o)
        handler = app.handlers[0][-1].callback
        respostas = []

        async def nada(*a, **k):
            pass

        update = SimpleNamespace(message=Mensagem(texto, respostas),
                                 effective_user=SimpleNamespace(id=user_id),
                                 effective_chat=SimpleNamespace(id=user_id))
        context = SimpleNamespace(bot=SimpleNamespace(delete_message=nada))
        asyncio.run(handler(update, context))
        return respostas


class Isolamento(Base):
    def test_o_mesmo_cliente_em_duas_oficinas(self):
        for o, nome in ((self.a, "Ana Primeira"), (self.b, "Bruno Segundo")):
            with oficina.usar(o):
                db.guardar_dado_parcial("5", "nome", nome)
        with oficina.usar(self.a):
            self.assertEqual([c["nome"] for c in db.listar_todos_clientes()], ["Ana Primeira"])
            self.assertEqual(db.procurar_por_nome("Bruno"), [])
            db.apagar_cliente("5")
        with oficina.usar(self.b):
            self.assertEqual(db.obter_dado_parcial("5", "nome"), "Bruno Segundo")
        self.assertTrue((self.pasta / A / "sofia_cliente.sqlite3").exists())
        self.assertTrue((self.pasta / B / "sofia_cliente.sqlite3").exists())

    def test_fluxo_do_cliente_pelo_bot_de_cada_oficina(self):
        for o in (self.a, self.b):
            with oficina.usar(o):
                db.criar_ou_atualizar_cliente_idioma("5", "pt")
        for texto in ("olá", "Ana Primeira", "912345678", "polimento"):
            self.enviar(self.a, 5, texto)
        with oficina.usar(self.a):
            self.assertEqual(db.obter_dado_parcial("5", "nome"), "Ana Primeira")
        with oficina.usar(self.b):
            self.assertIsNone(db.obter_dado_parcial("5", "nome"))

    def test_o_patrao_de_uma_nao_manda_na_outra(self):
        with mock.patch.object(main.conversa, "responder", return_value="ok") as ia:
            self.enviar(self.a, 1000, "relatório")
            self.assertEqual(ia.call_args.kwargs["role"], "patrão")
            ia.reset_mock()
            self.enviar(self.b, 1000, "relatório")  # na oficina B é um cliente novo
            ia.assert_not_called()

    def test_estado_em_memoria_separado(self):
        with oficina.usar(self.a):
            admin_menu.agendar_state["servico"] = "Polimento"
        with oficina.usar(self.b):
            self.assertNotIn("servico", admin_menu.agendar_state)

    def test_pedidos_em_simultaneo_mantem_a_sua_oficina(self):
        async def quem():
            await asyncio.sleep(0.01)
            return await asyncio.to_thread(lambda: oficina.atual().id)

        async def os_dois():
            return await asyncio.gather(*(oficina.na_oficina(o, quem)() for o in (self.a, self.b)))

        self.assertEqual(asyncio.run(os_dois()), [A, B])

    def test_chave_propria_por_oficina(self):
        os.environ["MECANOIA_SECRET_KEY_DEMO_MECANICA"] = Fernet.generate_key().decode()
        with oficina.usar(self.b):
            token = cifra.cifrar("segredo")
            self.assertEqual(cifra.decifrar(token), "segredo")
        with oficina.usar(self.a), self.assertLogs("cifra", "ERROR"):
            self.assertEqual(cifra.decifrar(token), cifra.ILEGIVEL)

    def test_sem_oficina_ativa_falha(self):
        with self.assertRaises(RuntimeError):
            db.get_db_connection("5")


class Avisos(Base):
    def test_aviso_chega_ao_patrao_certo_mesmo_a_partir_de_uma_thread(self):
        self.avisos_patch.stop()  # aqui quer-se o aviso verdadeiro (com um Bot falso)
        enviados = []

        class Bot:
            def __init__(self, token):
                self.token = token

            async def send_message(self, chat_id, text):
                enviados.append((self.token, chat_id))

        async def pedido():
            await asyncio.to_thread(notifications.disparar_aviso, "novo pedido")

        with mock.patch.object(notifications, "Bot", Bot):
            asyncio.run(oficina.na_oficina(self.b, pedido)())
        self.assertEqual(enviados, [("222:bbb", 2000)])


class Configuracao(Base):
    def test_cada_oficina_com_o_seu_prompt_e_plano(self):
        with oficina.usar(self.a):
            a = sofia_brain.get_system_prompt_por_tier()
        with oficina.usar(self.b):
            b = sofia_brain.get_system_prompt_por_tier()
        self.assertIn("Oficina Exemplo", a)
        self.assertNotIn("Mecânica Demonstração", a)
        self.assertIn("Pastilhas, discos", b)
        self.assertIn("NÃO podes agendar", b)
        self.assertIn("NÃO podes agendar", a)  # nenhum plano marca sozinho

    def test_agendar_funciona_com_os_servicos_configurados(self):
        with oficina.usar(self.b):
            _, teclado = admin_menu.processar_admin_callback("admin_agendar")
            primeiro = teclado.inline_keyboard[0][0].callback_data
            _, dias = admin_menu.processar_agendar_callback(primeiro)
            admin_menu.processar_agendar_callback(dias.inline_keyboard[0][0].callback_data)
            admin_menu.processar_agendar_callback("aghor_10:00")
            self.assertIn("AGENDADO", admin_menu.processar_agendar_nome("Maria"))

    def test_configuracao_errada_impede_o_arranque(self):
        pasta = self.pasta / "cfg"
        pasta.mkdir()
        (pasta / "x.json").write_text(json.dumps({"nome": "X"}), encoding="utf-8")
        with self.assertRaises(ValueError):
            oficina.carregar(pasta)

    def test_dois_bots_com_o_mesmo_token_nao_arrancam(self):
        os.environ["TELEGRAM_TOKEN_DEMO_MECANICA"] = "111:aaa"
        with self.assertRaises(ValueError):
            oficina.carregar()


class Arranque(Base):
    def test_arranca_e_para_um_bot_por_oficina(self):
        chamadas = []

        def falsa(o):
            def passo(nome):
                async def f():
                    chamadas.append((nome, o.id))
                return f
            updater = SimpleNamespace(start_polling=passo("ouvir"), stop=passo("calar"), running=True)
            return SimpleNamespace(initialize=passo("iniciar"), start=passo("arrancar"), stop=passo("parar"),
                                   shutdown=passo("fechar"), running=True, updater=updater, bot=None)

        async def ensaio():
            asyncio.get_running_loop().call_later(0.2, os.kill, os.getpid(), signal.SIGINT)
            await asyncio.wait_for(main.correr([self.a, self.b]), 5)

        with mock.patch.object(main, "criar_app", falsa):
            asyncio.run(ensaio())
        for passo in ("ouvir", "fechar"):
            self.assertEqual({o for p, o in chamadas if p == passo}, {A, B})


if __name__ == "__main__":
    unittest.main()
