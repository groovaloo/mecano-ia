"""Canal de telefone (telefone.py), sem ligar à Twilio: as chamadas são imitadas.

Prova que: só aceitamos pedidos assinados pela Twilio; cada número leva à sua oficina;
a chamada faz o mesmo fluxo do Telegram (nome, telefone, assunto, conversa);
números ditos por extenso são percebidos; silêncio e despedidas desligam com educação.
"""
import os
import sys
import unittest
from unittest import mock
from urllib.parse import urlencode
from xml.etree import ElementTree

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import atendimento  # noqa: E402
import db  # noqa: E402
import oficina  # noqa: E402
import telefone  # noqa: E402
from test_oficinas import Base  # noqa: E402

TOKEN = "token-twilio"
URL = "https://sofia.exemplo.pt"
TEL_ENV = {"TELEFONE_NUMERO_OFICINA_EXEMPLO": "+351210000001",
           "TELEFONE_NUMERO_DEMO_MECANICA": "+351210000002"}
CLIENTE = "+351912345678"


def falas(xml):
    """O que a Sofia diz, e se desliga, a partir da resposta TwiML."""
    raiz = ElementTree.fromstring(xml)
    return [s.text for s in raiz.iter("Say")], raiz.find("Hangup") is not None


class Seguranca(unittest.TestCase):
    def test_exemplo_oficial_da_twilio(self):
        # Exemplo da documentação da Twilio ("Validating requests")
        params = {"Digits": "1234", "To": "+18005551212", "From": "+14158675310",
                  "Caller": "+14158675310", "CallSid": "CA1234567890ABCDE"}
        url = "https://example.com/myapp.php?foo=1&bar=2"
        self.assertEqual(telefone.assinatura_twilio(url, params, "12345"), "L/OH5YylLD5NRKLltdqwSvS0BnU=")

    def test_assinatura_errada_ou_sem_token_e_recusada(self):
        params = {"From": CLIENTE}
        certa = telefone.assinatura_twilio(URL + "/voz", params, TOKEN)
        self.assertTrue(telefone.assinatura_valida(URL + "/voz", params, certa, TOKEN))
        self.assertFalse(telefone.assinatura_valida(URL + "/voz", params, "x" + certa, TOKEN))
        self.assertFalse(telefone.assinatura_valida(URL + "/voz", params, "", TOKEN))
        self.assertFalse(telefone.assinatura_valida(URL + "/voz", params, certa, ""))

    def test_pedido_sem_assinatura_nao_chega_a_sofia(self):
        v = telefone.Voz(TOKEN, URL)
        with mock.patch.object(telefone, "chamada_nova") as nova:
            self.assertEqual(v.post("/voz", b"From=%2B351912345678", "")[0], 403)
            nova.assert_not_called()


class Palavras(unittest.TestCase):
    def test_numeros_por_extenso(self):
        self.assertEqual(telefone.numeros_falados("nove um dois, três quatro cinco"), "912, 345")
        self.assertEqual(telefone.numeros_falados("912 345 678"), "912345678")

    def test_despedidas(self):
        self.assertTrue(telefone.e_despedida("Era só isso, obrigado"))
        self.assertTrue(telefone.e_despedida("Ok, adeus"))
        self.assertFalse(telefone.e_despedida("Fazem revisões?"))

    def test_texto_da_sofia_e_escapado(self):
        xml = telefone.ouvir(["Preços < 100 & mais"], "pt")
        self.assertEqual(falas(xml)[0], ["Preços < 100 & mais"])


class Chamada(Base):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, TEL_ENV)
        env.start()
        self.addCleanup(env.stop)
        self.voz = telefone.Voz(TOKEN, URL)

    def pedido(self, caminho, ia="Resposta da IA", **params):
        params = {"From": CLIENTE, "To": "+351210000001", "CallSid": "CA1", **params}
        assinatura = telefone.assinatura_twilio(URL + caminho, params, TOKEN)
        with mock.patch.object(atendimento, "responder", return_value=ia) as chamada:
            codigo, xml = self.voz.post(caminho, urlencode(params).encode(), assinatura)
        self.assertEqual(codigo, 200)
        return xml, chamada

    def dizer(self, texto, **k):
        return self.pedido("/voz/resposta?silencios=0", SpeechResult=texto, **k)

    def test_atende_com_o_nome_da_oficina_e_pede_o_nome(self):
        xml, _ = self.pedido("/voz")
        ditas, desliga = falas(xml)
        self.assertIn("Oficina Exemplo", ditas[0])
        self.assertIn("Diga-me o seu nome", ditas[1])
        self.assertFalse(desliga)
        self.assertIn('language="pt-PT"', xml)

    def test_chamada_completa_com_numero_por_extenso(self):
        self.pedido("/voz")
        self.dizer("Ana Exemplo")
        self.dizer("nove um dois três quatro cinco seis sete oito")
        self.dizer("revisão dos trinta mil")
        xml, ia = self.dizer("Fazem renovação de faróis?", ia="Fazemos, sim.")
        ia.assert_called_once()
        self.assertEqual(falas(xml)[0], ["Fazemos, sim."])
        with oficina.usar(self.a):
            dados = db.obter_dados_parciais("tel" + CLIENTE)
        self.assertEqual((dados["nome"], dados["telemovel"]), ("Ana Exemplo", "912345678"))

    def test_cliente_que_volta_a_ligar_nao_repete_os_dados(self):
        self.pedido("/voz")
        for t in ("Ana Exemplo", "912345678", "travões"):
            self.dizer(t)
        xml, _ = self.pedido("/voz")
        self.assertIn("Em que posso ajudar?", falas(xml)[0])

    def test_silencio_pede_para_repetir_e_depois_desliga(self):
        self.pedido("/voz")
        xml, _ = self.pedido("/voz/resposta?silencios=1&vazio=1")
        self.assertEqual(falas(xml), (["Desculpe, não ouvi. Pode repetir?"], False))
        xml, _ = self.pedido("/voz/resposta?silencios=2&vazio=1")
        self.assertTrue(falas(xml)[1])

    def test_despedida_desliga(self):
        self.pedido("/voz")
        xml, ia = self.dizer("Era só isso, adeus")
        self.assertTrue(falas(xml)[1])
        ia.assert_not_called()

    def test_cada_numero_vai_para_a_sua_oficina(self):
        self.pedido("/voz", To="+351210000002")
        self.pedido("/voz/resposta?silencios=0", To="+351210000002", SpeechResult="Rui Exemplo")
        with oficina.usar(self.b):
            self.assertEqual(db.obter_dados_parciais("tel" + CLIENTE)["nome"], "Rui Exemplo")
        with oficina.usar(self.a):
            self.assertFalse((db.obter_dados_parciais("tel" + CLIENTE) or {}).get("nome"))

    def test_numero_sem_oficina_desliga(self):
        xml, _ = self.pedido("/voz", To="+351219999999")
        self.assertTrue(falas(xml)[1])

    def test_erro_da_sofia_desliga_com_educacao(self):
        self.pedido("/voz")
        for t in ("Ana Exemplo", "912345678", "travões"):
            self.dizer(t)
        with mock.patch.object(atendimento, "atender", side_effect=RuntimeError("falhou")):
            params = {"From": CLIENTE, "To": "+351210000001", "SpeechResult": "Olá"}
            caminho = "/voz/resposta?silencios=0"
            _, xml = self.voz.post(caminho, urlencode(params).encode(),
                                   telefone.assinatura_twilio(URL + caminho, params, TOKEN))
        self.assertIn("Ligue mais tarde", falas(xml)[0][0])

    def test_cliente_do_telefone_nao_se_confunde_com_o_whatsapp(self):
        with oficina.usar(self.a):
            atendimento.escolher_idioma("wa351912345678", "en")
        xml, _ = self.pedido("/voz")
        self.assertIn('language="pt-PT"', xml)


if __name__ == "__main__":
    unittest.main()
