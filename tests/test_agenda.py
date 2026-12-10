"""Menu do patrão: agendar, agenda e relatório diário dos pedidos pendentes.

Os testes marcados com @expectedFailure descrevem o comportamento certo de erros confirmados
na auditoria de 10/12/2026: passam a testes normais quando o erro for corrigido.
"""
import asyncio
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import admin_menu  # noqa: E402
import atendimento  # noqa: E402
import main  # noqa: E402
import oficina  # noqa: E402
from test_oficinas import Base  # noqa: E402


def botoes(markup):
    return [b for linha in markup.inline_keyboard for b in linha]


class Agenda(Base):
    def agendar(self, nome="Ana Exemplo", hora_indice=0):
        """Percorre o fluxo do botão "Agendar" na oficina A e devolve o texto final."""
        with oficina.usar(self.a):
            _, servicos = admin_menu.processar_admin_callback("admin_agendar")
            _, dias = admin_menu.processar_agendar_callback(botoes(servicos)[0].callback_data)
            _, horas = admin_menu.processar_agendar_callback(botoes(dias)[0].callback_data)
            texto, espera = admin_menu.processar_agendar_callback(botoes(horas)[hora_indice].callback_data)
            self.assertIs(espera, False)
            return admin_menu.processar_agendar_nome(nome)

    def test_sete_dias_abertos_sem_domingos(self):
        with oficina.usar(self.a):
            _, servicos = admin_menu.processar_admin_callback("admin_agendar")
            _, dias = admin_menu.processar_agendar_callback(botoes(servicos)[0].callback_data)
        etiquetas = [b.text for b in botoes(dias) if b.callback_data.startswith("agdia_")]
        self.assertEqual(len(etiquetas), 7)
        self.assertFalse([e for e in etiquetas if e.startswith("Dom")])

    def test_horas_dentro_do_horario(self):
        with oficina.usar(self.a):
            _, sabado = admin_menu._agendar_escolher_hora("2026-12-12")   # sábado 09:00-13:00
            _, segunda = admin_menu._agendar_escolher_hora("2026-12-14")  # segunda 08:30-18:30
        horas = lambda m: [b.text for b in botoes(m) if b.callback_data.startswith("aghor_")]  # noqa: E731
        self.assertEqual(horas(sabado), ["09:00", "10:00", "11:00", "12:00"])
        self.assertEqual(horas(segunda)[0], "08:30")
        self.assertEqual(horas(segunda)[-1], "17:30")

    def test_marcacao_gravada_aparece_na_agenda(self):
        self.assertIn("AGENDADO COM SUCESSO", self.agendar())
        with oficina.usar(self.a):
            agenda, _ = admin_menu.processar_admin_callback("admin_agenda")
        self.assertIn("Cliente: Ana Exemplo", agenda)

    @unittest.expectedFailure  # a agenda aceita duas marcações à mesma hora
    def test_nao_aceita_duas_marcacoes_a_mesma_hora(self):
        self.agendar("Ana Exemplo")
        self.assertNotIn("AGENDADO COM SUCESSO", self.agendar("Rui Exemplo"))

    @unittest.expectedFailure  # erro 6: dias mal escritos no horário fazem o "Agendar" rebentar
    def test_horario_mal_escrito_nao_rebenta(self):
        with oficina.usar(self.a), mock.patch.dict(self.a.dados, {"horario": {"terça": "09:00-18:00"}}):
            texto, _ = admin_menu._agendar_escolher_dia("Revisão")
        self.assertIn("horário", texto.lower())


class RelatorioDiario(Base):
    def enviar(self):
        bot = mock.Mock()
        bot.send_message = mock.AsyncMock()
        asyncio.run(oficina.na_oficina(self.a, main.enviar_lista_pendentes)(bot))
        return bot.send_message.call_args.kwargs

    def test_sem_clientes_diz_que_nao_ha_pendentes(self):
        enviado = self.enviar()
        self.assertEqual(enviado["chat_id"], 1000)
        self.assertIn("nao ha pedidos pendentes", enviado["text"])

    @unittest.expectedFailure  # erro 5: o relatório das 9h ignora os pedidos dos clientes
    def test_pedido_novo_aparece_no_relatorio(self):
        with oficina.usar(self.a), mock.patch.object(atendimento, "processar_chamada_sofia"):
            atendimento.escolher_idioma("5", "pt")
            for texto in ("Ana Exemplo", "912345678", "revisão"):
                atendimento.atender("5", texto)
        self.assertIn("revisão", self.enviar()["text"])


if __name__ == "__main__":
    unittest.main()
