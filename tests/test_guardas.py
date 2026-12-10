"""Guardas aplicadas a cada resposta da IA ao cliente (sofia_rules.aplica_regras_finas).

Os testes marcados com @expectedFailure descrevem o comportamento certo de erros confirmados
na auditoria de 10/12/2026: passam a testes normais quando o erro for corrigido.
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import db  # noqa: E402
import deterministic_flow as df  # noqa: E402
import oficina  # noqa: E402
import sofia_rules  # noqa: E402
from test_oficinas import Base  # noqa: E402

HORARIO = "DENTRO_DE_HORARIO"


class Guardas(Base):
    def regra(self, pergunta, resposta, user_id="1"):
        with oficina.usar(self.a), mock.patch.object(sofia_rules, "disparar_aviso") as aviso:
            final = sofia_rules.aplica_regras_finas(pergunta, resposta, HORARIO, user_id)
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

    @unittest.expectedFailure  # erro 1: cliente em inglês recebe a resposta dos preços em português
    def test_preco_em_ingles_responde_em_ingles(self):
        final, _ = self.regra("how much is it?", "It costs 100 euros.")
        self.assertNotIn("Os preços", final)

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

    # --- dados já recolhidos ------------------------------------------------
    def _cliente_com_dados(self, user_id="7"):
        with oficina.usar(self.a):
            db.criar_ou_atualizar_cliente_idioma(user_id, "pt")
            df.criar_registo_inicial(user_id, "pt")
            for texto, estado in (("Ana Exemplo", df.WAITING_NAME), ("912345678", df.WAITING_TELEMOVEL),
                                  ("revisão", df.WAITING_ASSUNTO)):
                df.validate_and_save_data(user_id, texto, estado, "pt")
        return user_id

    @unittest.expectedFailure  # erro 2: volta a pedir nome e telefone que o cliente já deu
    def test_nao_volta_a_pedir_dados_ja_dados(self):
        uid = self._cliente_com_dados()
        texto = "A nossa equipa entra em contacto consigo amanhã."
        final, _ = self.regra("obrigado", texto, uid)
        self.assertEqual(final, texto)

    def test_sem_dados_nao_promete_contacto(self):
        final, _ = self.regra("obrigado", "Vou contactar o senhor amanhã.", "99")
        self.assertIn("Antes de podermos contactar", final)


if __name__ == "__main__":
    unittest.main()
