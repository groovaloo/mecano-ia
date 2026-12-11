"""Ligação ao CRM (crm.py), sem ligar a nenhum CRM verdadeiro: as respostas são imitadas.

Prova que: só o plano premium envia; o pedido novo cria o contacto e a nota na HubSpot
sem duplicar; o webhook vai assinado; uma falha do CRM não para a Sofia nem mostra dados
do cliente nos registos; o fluxo fixo completo chega mesmo ao CRM.
"""
import json
import os
import sys
import unittest
from dataclasses import replace
from unittest import mock

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import atendimento  # noqa: E402
import crm  # noqa: E402
import db  # noqa: E402
import oficina  # noqa: E402
from test_oficinas import Base  # noqa: E402

ENV = {"CRM_TOKEN_OFICINA_EXEMPLO": "tok-crm", "CRM_URL_OFICINA_EXEMPLO": "https://crm.exemplo/sofia"}


class CRM(Base):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, ENV)
        env.start()
        self.addCleanup(env.stop)
        self.pedidos = []
        self.contactos = []  # telefones que a HubSpot imitada "já conhece"
        self.falhar = 0

    def com_crm(self, tipo, o=None):
        o = o or self.a
        novo = replace(o, dados={**o.dados, "crm": {"tipo": tipo}})
        oficina._registo[novo.id] = novo
        return novo

    def http(self):
        def responder(pedido):
            self.pedidos.append(pedido)
            if self.falhar:
                self.falhar -= 1
                return httpx.Response(503)
            caminho = pedido.url.path
            if caminho.endswith("/contacts/search"):
                tel = json.loads(pedido.content)["filterGroups"][0]["filters"][0]["value"]
                return httpx.Response(200, json={"results": [{"id": "77"}] if tel in self.contactos else []})
            if caminho.endswith("/contacts"):
                return httpx.Response(201, json={"id": "88"})
            return httpx.Response(201, json={"id": "n1"})
        return httpx.Client(transport=httpx.MockTransport(responder))

    def cliente(self, o, user_id="5"):
        with oficina.usar(o):
            atendimento.escolher_idioma(user_id, "pt")
            db.guardar_dado_parcial(user_id, "nome", "Ana Maria Exemplo")
            db.guardar_dado_parcial(user_id, "telemovel", "912345678")
            db.guardar_dado_parcial(user_id, "assunto", "revisão")

    def enviar(self, o, user_id="5", tipo="Pedido novo", texto=""):
        with oficina.usar(o):
            return crm.enviar(user_id, tipo, texto, http=self.http(), espera=0)

    def corpos(self):
        return [json.loads(p.content) for p in self.pedidos]

    # -------------------------------------------------- quem envia
    def test_sem_crm_configurado_nada_sai(self):
        self.cliente(self.a)
        self.assertFalse(self.enviar(self.a))
        self.assertEqual(self.pedidos, [])

    def test_plano_que_nao_e_premium_nao_envia(self):
        b = self.com_crm("hubspot", self.b)  # demo_mecanica é basic
        self.cliente(b)
        self.assertFalse(self.enviar(b))
        self.assertEqual(self.pedidos, [])

    def test_tipo_desconhecido_nao_envia(self):
        a = self.com_crm("salesforce")
        self.cliente(a)
        self.assertFalse(self.enviar(a))

    # -------------------------------------------------- HubSpot
    def test_hubspot_cliente_novo_cria_contacto_e_nota(self):
        a = self.com_crm("hubspot")
        self.cliente(a)
        self.assertTrue(self.enviar(a))
        procura, cria, nota = self.corpos()
        self.assertEqual(procura["filterGroups"][0]["filters"][0]["value"], "912345678")
        self.assertEqual(cria["properties"]["firstname"], "Ana")
        self.assertEqual(cria["properties"]["lastname"], "Maria Exemplo")
        self.assertEqual(nota["associations"][0]["to"]["id"], "88")
        self.assertIn("Assunto: revisão", nota["properties"]["hs_note_body"])
        self.assertTrue(all(p.headers["Authorization"] == "Bearer tok-crm" for p in self.pedidos))

    def test_hubspot_cliente_conhecido_nao_e_duplicado(self):
        a = self.com_crm("hubspot")
        self.cliente(a)
        self.contactos.append("912345678")
        self.assertTrue(self.enviar(a, tipo="RECLAMAÇÃO DE UM CLIENTE.", texto="O carro ainda faz barulho"))
        caminhos = [p.url.path for p in self.pedidos]
        self.assertFalse(any(c.endswith("/contacts") for c in caminhos))  # não cria outro
        nota = self.corpos()[-1]
        self.assertEqual(nota["associations"][0]["to"]["id"], "77")
        self.assertIn("O carro ainda faz barulho", nota["properties"]["hs_note_body"])

    def test_hubspot_sem_telefone_nao_envia(self):
        a = self.com_crm("hubspot")
        with oficina.usar(a):
            atendimento.escolher_idioma("6", "pt")
        self.assertFalse(self.enviar(a, user_id="6"))
        self.assertEqual(self.pedidos, [])

    def test_canal_vem_do_identificador(self):
        self.assertEqual(crm.canal("wa351912"), "WhatsApp")
        self.assertEqual(crm.canal("tel+351912"), "Telefone")
        self.assertEqual(crm.canal("12345"), "Telegram")

    # -------------------------------------------------- webhook
    def test_webhook_vai_assinado_com_os_dados_do_pedido(self):
        a = self.com_crm("webhook")
        self.cliente(a, "wa351912345678")
        self.assertTrue(self.enviar(a, user_id="wa351912345678"))
        [p] = self.pedidos
        self.assertEqual(str(p.url), "https://crm.exemplo/sofia")
        self.assertEqual(p.headers["X-Sofia-Assinatura"], crm.assinar(p.content, "tok-crm"))
        ev = json.loads(p.content)
        self.assertEqual((ev["oficina"], ev["canal"], ev["nome"], ev["telefone"]),
                         ("oficina_exemplo", "WhatsApp", "Ana Maria Exemplo", "912345678"))

    def test_webhook_sem_endereco_nao_envia(self):
        a = self.com_crm("webhook")
        self.cliente(a)
        with mock.patch.dict(os.environ, {"CRM_URL_OFICINA_EXEMPLO": ""}):
            self.assertFalse(self.enviar(a))
        self.assertEqual(self.pedidos, [])

    # -------------------------------------------------- falhas
    def test_crm_em_baixo_tenta_duas_vezes_e_desiste_sem_mostrar_dados(self):
        a = self.com_crm("webhook")
        self.cliente(a)
        self.falhar = 5
        with self.assertLogs("crm", level="WARNING") as registos:
            self.assertFalse(self.enviar(a))
        self.assertEqual(len(self.pedidos), 2)
        self.assertNotIn("912345678", "\n".join(registos.output))
        self.assertNotIn("Ana", "\n".join(registos.output))

    def test_crm_falha_uma_vez_e_a_segunda_entra(self):
        a = self.com_crm("webhook")
        self.cliente(a)
        self.falhar = 1
        self.assertTrue(self.enviar(a))
        self.assertEqual(len(self.pedidos), 2)

    # -------------------------------------------------- de ponta a ponta
    def test_fluxo_fixo_completo_chega_ao_crm(self):
        a = self.com_crm("webhook")
        with oficina.usar(a), mock.patch.object(crm, "registar") as registar:
            atendimento.escolher_idioma("9", "pt")
            for t in ("Rui Exemplo", "913 000 000", "travões"):
                atendimento.atender("9", t)
        registar.assert_called_once_with("9", "Pedido novo")

    def test_registar_corre_noutra_thread_na_oficina_certa(self):
        a = self.com_crm("webhook")
        self.cliente(a)
        vista = []
        with oficina.usar(a), mock.patch.object(crm, "enviar",
                                                side_effect=lambda *x: vista.append(oficina.atual().id)):
            with mock.patch("threading.Thread.start", lambda t: t.run()):
                crm.registar("5", "Pedido novo")
        self.assertEqual(vista, ["oficina_exemplo"])


if __name__ == "__main__":
    unittest.main()
