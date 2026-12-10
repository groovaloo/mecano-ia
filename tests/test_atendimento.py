"""Conversa com o cliente, igual em todos os canais (atendimento.py), e deteção de idioma.

Os testes marcados com @expectedFailure descrevem o comportamento certo de erros confirmados
na auditoria de 10/12/2026: passam a testes normais quando o erro for corrigido.
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import atendimento  # noqa: E402
import audio_handler  # noqa: E402
import db  # noqa: E402
import oficina  # noqa: E402
from test_oficinas import Base  # noqa: E402


class Atendimento(Base):
    def falar(self, texto, user_id="5", audio=None, ia="Resposta da IA"):
        with oficina.usar(self.a), mock.patch.object(atendimento, "processar_chamada_sofia",
                                                     return_value=ia) as chamada:
            respostas = atendimento.atender(user_id, texto, audio)
        return respostas, chamada

    def registar(self, user_id="5"):
        with oficina.usar(self.a):
            atendimento.escolher_idioma(user_id, "pt")
        for texto in ("Ana Exemplo", "912 345 678", "revisão dos 30 000 km"):
            self.falar(texto, user_id)

    def test_primeiro_contacto_pede_o_idioma(self):
        [r], ia = self.falar("Boa tarde")
        self.assertTrue(r.escolher_idioma)
        self.assertIn("Escolha o seu idioma", r.texto)
        ia.assert_not_called()

    def test_escolher_idioma_confirma_e_pede_o_nome(self):
        with oficina.usar(self.a):
            confirma, nome = atendimento.escolher_idioma("5", "pt")
            self.assertEqual(db.obter_idioma_cliente("5"), "pt")
        self.assertEqual(confirma.texto, "Idioma: Portugues")
        self.assertIn("Diga-me o seu nome", nome.texto)

    def test_idioma_desconhecido_fica_em_portugues(self):
        with oficina.usar(self.a):
            atendimento.escolher_idioma("5", "xx")
            self.assertEqual(db.obter_idioma_cliente("5"), "pt")

    def test_fluxo_fixo_guarda_os_dados_sem_ia(self):
        self.registar()
        with oficina.usar(self.a):
            dados = db.obter_dados_parciais("5")
        self.assertEqual((dados["nome"], dados["telemovel"], dados["assunto"]),
                         ("Ana Exemplo", "912345678", "revisão dos 30 000 km"))

    def test_telefone_invalido_e_pedido_outra_vez(self):
        with oficina.usar(self.a):
            atendimento.escolher_idioma("5", "pt")
        self.falar("Ana Exemplo")
        [r], ia = self.falar("123")
        self.assertIn("mínimo 9 dígitos", r.texto)
        ia.assert_not_called()

    def test_audio_durante_o_fluxo_fixo_pede_texto(self):
        with oficina.usar(self.a):
            atendimento.escolher_idioma("5", "pt")
        [r], ia = self.falar("", audio=b"ogg")
        self.assertIn("use texto", r.texto)
        ia.assert_not_called()

    def test_depois_do_fluxo_a_conversa_vai_a_ia(self):
        self.registar()
        [r], ia = self.falar("E fazem travões?")
        self.assertEqual(r.texto, "Resposta da IA")
        self.assertEqual(ia.call_args.kwargs["role"], "cliente")
        self.assertEqual(ia.call_args.kwargs["idioma"], "pt")

    def test_cliente_que_muda_para_ingles_e_respondido_em_ingles(self):
        self.registar()
        _, ia = self.falar("Hello, could you tell me about the service?")
        self.assertEqual(ia.call_args.kwargs["idioma"], "en")

    def test_voz_da_ia_volta_como_audio(self):
        self.registar()
        [r], ia = self.falar("", audio=b"ogg", ia=b"opus")
        self.assertEqual(r.voz, b"opus")
        self.assertEqual(ia.call_args.kwargs["audio_bytes"], b"ogg")

    def test_sem_chave_o_texto_nao_fala_de_audio(self):
        self.registar()
        for idioma, inicio in (("pt", "De momento não consigo responder"), ("en", "I can't answer right now")):
            with oficina.usar(self.a), mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}), \
                    self.assertLogs("audio_handler", "ERROR"):
                resposta = audio_handler.processar_chamada_sofia(texto_utilizador="olá", user_id="5",
                                                                 role="cliente", idioma=idioma)
            self.assertTrue(resposta.startswith(inicio), resposta)
            self.assertIn("+351 262 123 456", resposta)

    def test_as_guardas_recebem_o_idioma_do_cliente(self):
        self.registar()
        with oficina.usar(self.a), mock.patch.object(audio_handler, "OpenAI"), \
                mock.patch.object(audio_handler, "gera_resposta", return_value="It costs 100 euros."):
            resposta = audio_handler.processar_chamada_sofia(texto_utilizador="how much?", user_id="5",
                                                             role="cliente", idioma="en")
        self.assertTrue(resposta.startswith("Prices depend"), resposta)


class Idioma(unittest.TestCase):
    def test_frases_claras(self):
        casos = {"hello": "en", "thank you": "en", "the car is making a strange noise": "en",
                 "bom dia": "pt", "obrigado": "pt", "o carro da minha mulher precisa de uma revisão": "pt"}
        for texto, idioma in casos.items():
            self.assertEqual(audio_handler.detectar_idioma_texto(texto), idioma, texto)

    def test_ok_nao_muda_o_idioma(self):
        self.assertIsNone(audio_handler.detectar_idioma_texto("ok"))

    def test_palavras_com_acento(self):
        for texto in ("não", "olá", "até amanhã"):
            self.assertEqual(audio_handler.detectar_idioma_texto(texto), "pt", texto)


if __name__ == "__main__":
    unittest.main()
