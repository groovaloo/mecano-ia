"""Canal WhatsApp (whatsapp.py), sem ligar à Meta: as mensagens são imitadas.

Prova que: só aceitamos pedidos assinados pela Meta; cada número leva à sua oficina;
a conversa é a mesma do Telegram; mensagens repetidas não são respondidas duas vezes;
o envio para a API tem o formato que a Meta pede.
"""
import hashlib
import hmac
import json
import os
import sys
import unittest
from unittest import mock

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import atendimento  # noqa: E402
import db  # noqa: E402
import oficina  # noqa: E402
import whatsapp  # noqa: E402
from test_oficinas import Base  # noqa: E402

SEGREDO = "segredo-da-app"
WA_ENV = {
    "WHATSAPP_PHONE_ID_OFICINA_EXEMPLO": "1001",
    "WHATSAPP_TOKEN_OFICINA_EXEMPLO": "tok-a",
    "WHATSAPP_PHONE_ID_DEMO_MECANICA": "2002",
    "WHATSAPP_TOKEN_DEMO_MECANICA": "tok-b",
}


def aviso(phone_id, de, mid, mensagem):
    """O JSON que a Meta envia quando um cliente escreve."""
    return {"object": "whatsapp_business_account", "entry": [{"id": "x", "changes": [{
        "field": "messages", "value": {
            "messaging_product": "whatsapp",
            "metadata": {"display_phone_number": "351900000000", "phone_number_id": phone_id},
            "contacts": [{"wa_id": de, "profile": {"name": "Cliente"}}],
            "messages": [{"from": de, "id": mid, "timestamp": "1", **mensagem}],
        }}]}]}


def texto(t):
    return {"type": "text", "text": {"body": t}}


def assinar(corpo: bytes) -> str:
    return "sha256=" + hmac.new(SEGREDO.encode(), corpo, hashlib.sha256).hexdigest()


class ClienteFalso:
    def __init__(self):
        self.enviadas = []

    def enviar_texto(self, para, t):
        self.enviadas.append(("texto", para, t))

    def enviar_botoes_idioma(self, para, t):
        self.enviadas.append(("botoes", para, t))

    def enviar_audio(self, para, audio):
        self.enviadas.append(("audio", para, audio))

    def descarregar(self, media_id):
        return b"OGG-" + media_id.encode()


class Seguranca(unittest.TestCase):
    def test_assinatura_certa_e_aceite(self):
        corpo = b'{"a": 1}'
        self.assertTrue(whatsapp.assinatura_valida(corpo, assinar(corpo), SEGREDO))

    def test_assinatura_errada_ou_ausente_e_recusada(self):
        corpo = b'{"a": 1}'
        self.assertFalse(whatsapp.assinatura_valida(corpo, assinar(b"outro"), SEGREDO))
        self.assertFalse(whatsapp.assinatura_valida(corpo, "", SEGREDO))
        self.assertFalse(whatsapp.assinatura_valida(corpo, "sha1=abc", SEGREDO))
        self.assertFalse(whatsapp.assinatura_valida(corpo, assinar(corpo), ""))  # sem segredo, nada passa

    def test_subscricao_so_com_a_frase_certa(self):
        ok = {"hub.mode": "subscribe", "hub.verify_token": "frase", "hub.challenge": "123"}
        self.assertEqual(whatsapp.verificar_subscricao(ok, "frase"), "123")
        self.assertIsNone(whatsapp.verificar_subscricao({**ok, "hub.verify_token": "x"}, "frase"))
        self.assertIsNone(whatsapp.verificar_subscricao(ok, ""))

    def test_post_sem_assinatura_nao_chega_a_sofia(self):
        w = whatsapp.Webhook("frase", SEGREDO)
        corpo = json.dumps(aviso("1001", "351911111111", "m1", texto("Olá"))).encode()
        with mock.patch.object(w.fila, "submit") as fila:
            self.assertEqual(w.post(corpo, ""), 403)
            fila.assert_not_called()

    def test_get_de_verificacao(self):
        w = whatsapp.Webhook("frase", SEGREDO)
        self.assertEqual(w.get("hub.mode=subscribe&hub.verify_token=frase&hub.challenge=77"), (200, "77"))
        self.assertEqual(w.get("hub.mode=subscribe&hub.verify_token=nao&hub.challenge=77")[0], 403)


class Leitura(unittest.TestCase):
    def test_texto_audio_e_botao_de_idioma(self):
        msgs = whatsapp.extrair_mensagens(aviso("1001", "351911", "m1", texto("Olá")))
        msgs += whatsapp.extrair_mensagens(aviso("1001", "351911", "m2", {"type": "audio", "audio": {"id": "med9"}}))
        msgs += whatsapp.extrair_mensagens(aviso("1001", "351911", "m3", {
            "type": "interactive", "interactive": {"type": "button_reply",
                                                   "button_reply": {"id": "lang_en", "title": "English"}}}))
        self.assertEqual([(m.tipo, m.texto, m.media_id, m.idioma) for m in msgs],
                         [("texto", "Olá", "", ""), ("audio", "", "med9", ""), ("idioma", "", "", "en")])

    def test_estados_de_entrega_sao_ignorados(self):
        payload = {"entry": [{"changes": [{"value": {
            "metadata": {"phone_number_id": "1001"}, "statuses": [{"id": "m1", "status": "read"}]}}]}]}
        self.assertEqual(whatsapp.extrair_mensagens(payload), [])

    def test_imagem_e_lida_como_outro(self):
        [m] = whatsapp.extrair_mensagens(aviso("1001", "351911", "m1", {"type": "image", "image": {"id": "i"}}))
        self.assertEqual(m.tipo, "outro")

    def test_mensagem_repetida_so_conta_uma_vez(self):
        vistas = whatsapp.JaVistas(maximo=2)
        self.assertTrue(vistas.primeira_vez("a"))
        self.assertFalse(vistas.primeira_vez("a"))
        vistas.primeira_vez("b"), vistas.primeira_vez("c")
        self.assertTrue(vistas.primeira_vez("a"))  # esquecida, para a memória não crescer sem fim


class Conversa(Base):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, WA_ENV)
        env.start()
        self.addCleanup(env.stop)
        self.cliente = ClienteFalso()

    def falar(self, phone_id, de, mid, mensagem, ia="Resposta da IA"):
        [m] = whatsapp.extrair_mensagens(aviso(phone_id, de, mid, mensagem))
        with mock.patch.object(atendimento, "responder", return_value=ia) as chamada:
            whatsapp.tratar(m, self.cliente)
        return chamada

    def test_primeiro_contacto_mostra_botoes_de_idioma(self):
        self.falar("1001", "351911111111", "m1", texto("Boa tarde"))
        [(tipo, para, t)] = self.cliente.enviadas
        self.assertEqual((tipo, para), ("botoes", "351911111111"))
        self.assertIn("Escolha o seu idioma", t)

    def test_conversa_completa_igual_ao_telegram(self):
        de = "351911111111"
        botao = {"type": "interactive", "interactive": {"button_reply": {"id": "lang_pt", "title": "Português"}}}
        self.falar("1001", de, "m1", botao)
        for i, t in enumerate(("Ana Exemplo", "912 345 678", "revisão dos 30 000 km"), start=2):
            self.falar("1001", de, f"m{i}", texto(t))
        ia = self.falar("1001", de, "m9", texto("Fazem renovação de faróis?"), ia="Fazemos, sim.")
        ia.assert_called_once()
        self.assertEqual(self.cliente.enviadas[-1], ("texto", de, "Fazemos, sim."))
        with oficina.usar(self.a):
            dados = db.obter_dados_parciais("wa" + de)
        self.assertEqual(dados["nome"], "Ana Exemplo")

    def test_cada_numero_vai_para_a_sua_oficina(self):
        de = "351922222222"
        self.falar("1001", de, "m1", texto("Olá"))
        self.falar("2002", de, "m2", texto("Olá"))
        with oficina.usar(self.a):
            atendimento.escolher_idioma("wa" + de, "en")
        with oficina.usar(self.a):
            self.assertEqual(db.obter_idioma_cliente("wa" + de), "en")
        with oficina.usar(self.b):
            self.assertIsNone(db.obter_idioma_cliente("wa" + de))  # a outra oficina não sabe nada

    def test_numero_desconhecido_nao_responde(self):
        self.falar("9999", "351933333333", "m1", texto("Olá"))
        self.assertEqual(self.cliente.enviadas, [])

    def test_cliente_do_whatsapp_nao_se_confunde_com_o_do_telegram(self):
        with oficina.usar(self.a):
            atendimento.escolher_idioma("351911111111", "en")  # mesmo número, mas do Telegram
        self.falar("1001", "351911111111", "m1", texto("Olá"))
        self.assertEqual(self.cliente.enviadas[0][0], "botoes")  # no WhatsApp ainda não escolheu

    def test_voz_e_descarregada_e_a_resposta_vai_em_audio(self):
        de = "351944444444"
        with oficina.usar(self.a):
            atendimento.escolher_idioma("wa" + de, "pt")
        for i, t in enumerate(("Rui Exemplo", "913 000 000", "travões"), start=1):
            self.falar("1001", de, f"t{i}", texto(t))
        ia = self.falar("1001", de, "v1", {"type": "audio", "audio": {"id": "med1"}}, ia=b"OGG-RESPOSTA")
        self.assertEqual(ia.call_args.kwargs.get("audio"), b"OGG-med1")
        self.assertEqual(self.cliente.enviadas[-1], ("audio", de, b"OGG-RESPOSTA"))

    def test_imagem_recebe_aviso_educado(self):
        self.falar("1001", "351955555555", "m1", {"type": "image", "image": {"id": "i"}})
        self.assertIn("só consigo ler texto", self.cliente.enviadas[0][2])

    def test_webhook_completo_responde_uma_so_vez_a_mensagem_repetida(self):
        cliente = self.cliente
        w = whatsapp.Webhook("frase", SEGREDO, fazer_cliente=lambda o, p: cliente)
        corpo = json.dumps(aviso("1001", "351966666666", "igual", texto("Olá"))).encode()
        with mock.patch.object(atendimento, "responder", return_value="x"):
            self.assertEqual(w.post(corpo, assinar(corpo)), 200)
            self.assertEqual(w.post(corpo, assinar(corpo)), 200)
            w.fila.shutdown(wait=True)
        self.assertEqual(len(cliente.enviadas), 1)


class EnvioParaAMeta(unittest.TestCase):
    """O que sai para a API: formato certo e o token do número certo."""

    def setUp(self):
        self.pedidos = []

        def responder(pedido):
            self.pedidos.append(pedido)
            if pedido.url.path.endswith("/media"):
                return httpx.Response(200, json={"id": "media-1"})
            if pedido.method == "GET" and pedido.url.path.endswith("/med9"):
                return httpx.Response(200, json={"url": "https://lookaside.example/ficheiro"})
            if pedido.method == "GET":
                return httpx.Response(200, content=b"AUDIO")
            return httpx.Response(200, json={"messages": [{"id": "wamid.1"}]})

        self.c = whatsapp.ClienteMeta("1001", "tok-a", http=httpx.Client(transport=httpx.MockTransport(responder)))

    def test_texto(self):
        self.c.enviar_texto("351911", "Olá")
        [p] = self.pedidos
        self.assertTrue(p.url.path.endswith("/1001/messages"))
        self.assertEqual(p.headers["Authorization"], "Bearer tok-a")
        self.assertEqual(json.loads(p.content), {"messaging_product": "whatsapp", "to": "351911",
                                                 "type": "text", "text": {"body": "Olá"}})

    def test_texto_comprido_e_partido(self):
        self.c.enviar_texto("351911", "a" * 5000)
        self.assertEqual(len(self.pedidos), 2)

    def test_botoes_de_idioma(self):
        self.c.enviar_botoes_idioma("351911", "Escolha")
        corpo = json.loads(self.pedidos[0].content)
        ids = [b["reply"]["id"] for b in corpo["interactive"]["action"]["buttons"]]
        self.assertEqual(ids, ["lang_pt", "lang_en"])

    def test_audio_e_carregado_e_depois_enviado(self):
        self.c.enviar_audio("351911", b"OGG")
        carregar, enviar = self.pedidos
        self.assertTrue(carregar.url.path.endswith("/1001/media"))
        self.assertEqual(json.loads(enviar.content)["audio"], {"id": "media-1"})

    def test_descarregar_voz_do_cliente(self):
        self.assertEqual(self.c.descarregar("med9"), b"AUDIO")
        self.assertTrue(all(p.headers["Authorization"] == "Bearer tok-a" for p in self.pedidos))


if __name__ == "__main__":
    unittest.main()
