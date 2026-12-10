"""A Sofia não marca nada: nunca pode dizer ao cliente que a marcação está feita."""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import notifications  # noqa: E402
import oficina  # noqa: E402
import sofia_brain  # noqa: E402
import sofia_rules  # noqa: E402
from test_oficinas import Base  # noqa: E402


class Marcacoes(Base):
    def test_o_plano_premium_nao_promete_marcar(self):
        with oficina.usar(self.a):
            prompt = sofia_brain.get_system_prompt_por_tier(self.a.id)
        self.assertIn("NÃO podes agendar", prompt)
        self.assertNotIn("PODES agendar", prompt)

    def test_marcacao_afirmada_e_substituida_e_o_responsavel_avisado(self):
        for resposta in ("Está marcado para sexta às 10h.", "A sua marcação está confirmada.",
                         "Agendei para amanhã.", "Your appointment is confirmed for Friday."):
            notifications._ultimo_aviso._todos.clear()
            with oficina.usar(self.a), mock.patch.object(notifications, "disparar_aviso") as aviso:
                final = sofia_rules.aplica_regras_finas("sexta às 10h", resposta, "DENTRO_DE_HORARIO", "1")
            self.assertNotEqual(final, resposta)
            aviso.assert_called_once()

    def test_resposta_normal_passa(self):
        texto = "Vou registar o seu pedido."
        with oficina.usar(self.a), mock.patch.object(notifications, "disparar_aviso"):
            self.assertEqual(sofia_rules.aplica_regras_finas("olá", texto, "DENTRO_DE_HORARIO", "1"), texto)
