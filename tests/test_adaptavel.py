"""Um negócio novo configura-se só com o JSON."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import admin_menu  # noqa: E402
import language_selector  # noqa: E402
import oficina  # noqa: E402
import sofia_brain  # noqa: E402
from test_oficinas import Base  # noqa: E402


class Adaptavel(Base):
    def test_concessionario_so_por_configuracao(self):
        c = oficina.obter("demo_concessionario")
        with oficina.usar(c):
            prompt = sofia_brain.get_system_prompt_por_tier(c.id)
            ecra = language_selector.get_language_selection_message()
        self.assertIn("carta de condução", prompt)
        self.assertNotIn("DETAILING", prompt)
        self.assertIn("Venda e assistência automóvel", ecra)

    def test_botoes_cabem_no_telegram_e_apontam_ao_servico(self):
        nomes = ["Revisão completa com diagnóstico eletrónico e alinhamento de direção", "Pneus"]
        self.a.dados["especialidades"] = {n: "x" for n in nomes}
        with oficina.usar(self.a):
            _, teclado = admin_menu._iniciar_agendar()
            botoes = [b for linha in teclado.inline_keyboard for b in linha]
            self.assertTrue(all(len(b.callback_data.encode()) <= 64 for b in botoes))
            texto, _ = admin_menu.processar_agendar_callback("agsrv_0")
        self.assertIn(nomes[0], texto)
