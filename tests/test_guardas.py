"""Guardas aplicadas a cada resposta da IA ao cliente (sofia_rules.aplica_regras_finas).

Inclui os testes dos erros encontrados na auditoria de 10/12/2026 (todos corrigidos).
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import db  # noqa: E402
import deterministic_flow as df  # noqa: E402
import notifications  # noqa: E402
import oficina  # noqa: E402
import sofia_rules  # noqa: E402
from test_oficinas import Base  # noqa: E402

HORARIO = "DENTRO_DE_HORARIO"


class Guardas(Base):
    def regra(self, pergunta, resposta, user_id="1", idioma="pt"):
        with oficina.usar(self.a), mock.patch.object(notifications, "disparar_aviso") as aviso:
            final = sofia_rules.aplica_regras_finas(pergunta, resposta, HORARIO, user_id, idioma=idioma)
        return final, aviso

    # --- preços -------------------------------------------------------------
    def test_preco_inventado_e_trocado_pelo_contacto_da_oficina(self):
        for resposta in ("A revisão custa 120 euros.", "Fica em 90€.", "São €75 no total.",
                         "A partir de 50 fazemos.", "Entre 80 e 120, depende.", "Cerca de 200, mais ou menos.",
                         "O preço de 60 inclui o óleo."):
            final, _ = self.regra("quanto custa?", resposta)
            self.assertIn("Os preços dependem", final, resposta)
            self.assertIn("+351 262 123 456", final, resposta)

    def test_numeros_que_nao_sao_precos_passam(self):
        texto = "Para um carro de 2015 com 120000 km recomendamos a revisão completa."
        final, _ = self.regra("tenho um carro de 2015", texto)
        self.assertEqual(final, texto)

    def test_preco_em_ingles_responde_em_ingles(self):
        for resposta in ("It costs 100 euros.", "It costs 90.", "Between 80 and 120, it depends.",
                         "Starting at 50 for the basic service."):
            final, _ = self.regra("how much is it?", resposta, idioma="en")
            self.assertTrue(final.startswith("Prices depend"), resposta)
            self.assertIn("+351 262 123 456", final)

    def test_morada_em_ingles(self):
        final, _ = self.regra("what is your address?", "In the centre.", idioma="en")
        self.assertEqual(final, "We are at Rua Exemplo, 1, Cidade.")

    # --- formatação ---------------------------------------------------------
    def test_tira_markdown_e_listas_numeradas(self):
        final, _ = self.regra("olá", "**Bom dia!**\n### Serviços\n1. Revisão\n2. Travões")
        self.assertEqual(final, "Bom dia!\nServiços\n- Revisão\n- Travões")

    # --- morada -------------------------------------------------------------
    def test_pergunta_pela_morada_responde_com_a_morada_da_oficina(self):
        final, _ = self.regra("qual é a morada?", "Fica no centro.")
        self.assertEqual(final, "Estamos em Rua Exemplo, 1, Cidade.")

    # --- avisos ao responsável ----------------------------------------------
    def test_pedido_de_marcacao_avisa_o_responsavel(self):
        _, aviso = self.regra("queria marcar uma revisão", "Vou registar o seu pedido.")
        aviso.assert_called_once()

    def test_conversa_normal_nao_avisa(self):
        _, aviso = self.regra("bom dia", "Bom dia! Em que posso ajudar?")
        aviso.assert_not_called()

    def test_reclamacao_avisa_o_responsavel(self):
        for pergunta in ("o carro veio riscado", "Quero fazer uma reclamação.", "I want to make a complaint"):
            _, aviso = self.regra(pergunta, "Lamento muito.", user_id=pergunta)
            aviso.assert_called_once()

    # --- pedir os dados sem apagar a resposta -------------------------------
    def test_resposta_que_ja_pede_os_dados_fica_como_esta(self):
        for texto, idioma in (("Claro, tratamos da lavagem. Pode indicar-me o seu nome e telefone para contacto?", "pt"),
                              ("Sure. Could you share your name and phone number so we can contact you?", "en")):
            final, _ = self.regra("quero lavar o carro", texto, idioma=idioma)
            self.assertEqual(final, texto)

    def test_promessa_de_ligar_sem_pedir_dados_e_trocada(self):
        final, _ = self.regra("quero lavar o carro", "Muito bem, vou ligar-lhe amanhã.")
        self.assertIn("preciso de", final)

    # --- dados já recolhidos ------------------------------------------------
    def _cliente_com_dados(self, user_id="7"):
        with oficina.usar(self.a):
            db.criar_ou_atualizar_cliente_idioma(user_id, "pt")
            df.criar_registo_inicial(user_id, "pt")
            for texto, estado in (("Ana Exemplo", df.WAITING_NAME), ("912345678", df.WAITING_TELEMOVEL),
                                  ("revisão", df.WAITING_ASSUNTO)):
                df.validate_and_save_data(user_id, texto, estado, "pt")
        return user_id

    def test_nao_volta_a_pedir_dados_ja_dados(self):
        uid = self._cliente_com_dados()
        texto = "A nossa equipa entra em contacto consigo amanhã."
        final, _ = self.regra("obrigado", texto, uid)
        self.assertEqual(final, texto)

    def test_dados_ja_dados_em_ingles(self):
        uid = self._cliente_com_dados()
        texto = "Our team will contact you tomorrow."
        final, _ = self.regra("thanks", texto, uid, idioma="en")
        self.assertEqual(final, texto)

    def test_sem_dados_nao_promete_contacto(self):
        final, _ = self.regra("obrigado", "Vou contactar o senhor amanhã.", "99")
        self.assertEqual(final, "Antes de podermos contactar, preciso de: Nome, Telemóvel. Pode partilhar esses dados, por favor?")
        final, _ = self.regra("thanks", "We will call you tomorrow.", "99", idioma="en")
        self.assertEqual(final, "Before we can contact you, I need: Name, Mobile number. Could you share them, please?")


class Avisos(Base):
    """O responsável recebe um aviso por pedido novo e poucos avisos durante a conversa."""

    def falar(self, texto, user_id="7", resposta="Vou registar o seu pedido."):
        with oficina.usar(self.a):
            sofia_rules.aplica_regras_finas(texto, resposta, HORARIO, user_id)

    def registar(self, user_id="7"):
        with oficina.usar(self.a):
            db.criar_ou_atualizar_cliente_idioma(user_id, "pt")
            df.criar_registo_inicial(user_id, "pt")
            for texto, estado in (("Ana Exemplo", df.WAITING_NAME), ("912345678", df.WAITING_TELEMOVEL),
                                  ("revisão dos 30 000 km", df.WAITING_ASSUNTO)):
                df.validate_and_save_data(user_id, texto, estado, "pt")

    def test_pedido_novo_avisa_uma_vez_com_os_dados(self):
        self.registar()
        self.avisos.assert_called_once()
        texto = self.avisos.call_args.args[0]
        for parte in ("PEDIDO NOVO", "Ana Exemplo", "912345678", "revisão dos 30 000 km"):
            self.assertIn(parte, texto)

    def test_falar_de_revisao_ou_telemovel_nao_avisa(self):
        for texto in ("a revisão inclui o óleo?", "o meu telemóvel é este", "qual a matrícula que precisam?"):
            self.falar(texto)
        self.avisos.assert_not_called()

    def test_pedidos_de_marcacao_avisam_uma_vez_com_nome_e_telefone(self):
        self.registar()
        self.avisos.reset_mock()
        notifications._ultimo_aviso._todos.clear()
        for texto in ("queria marcar para sexta", "pode marcar já?", "quero mesmo marcar"):
            self.falar(texto)
        self.avisos.assert_called_once()
        self.assertIn("Ana Exemplo (912345678)", self.avisos.call_args.args[0])
        self.assertIn("queria marcar para sexta", self.avisos.call_args.args[0])

    def test_logo_a_seguir_ao_pedido_novo_nao_repete(self):
        self.registar()
        self.falar("e pode marcar para amanhã?")
        self.assertEqual(self.avisos.call_count, 1)  # só o do pedido novo

    def test_volta_a_avisar_passado_o_intervalo(self):
        self.falar("queria marcar")
        with oficina.usar(self.a):
            notifications._ultimo_aviso["7"] -= notifications.INTERVALO_CONVERSA
        self.falar("queria marcar outra vez")
        self.assertEqual(self.avisos.call_count, 2)

    def test_pedidos_em_ingles(self):
        for uid, texto in (("8", "I'd like to book an appointment"), ("9", "can someone call me?")):
            self.falar(texto, uid)
        self.assertEqual(self.avisos.call_count, 2)

    def test_cada_cliente_tem_o_seu_intervalo(self):
        self.falar("queria marcar", "8")
        self.falar("queria marcar", "9")
        self.assertEqual(self.avisos.call_count, 2)


if __name__ == "__main__":
    unittest.main()
