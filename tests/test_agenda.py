"""Menu do patrão: agendar, agenda e relatório diário dos pedidos pendentes.

Inclui os testes dos erros encontrados na auditoria de 10/12/2026 (todos corrigidos).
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

    def test_menu_mostra_todos_os_servicos(self):
        nomes = [f"Servico {n}" for n in range(1, 10)]
        with oficina.usar(self.a):
            with mock.patch.dict(oficina.atual().dados, {"especialidades": dict.fromkeys(nomes, "x")}):
                _, servicos = admin_menu.processar_admin_callback("admin_agendar")
                ultimo = [b for b in botoes(servicos) if b.text == "Servico 9"]
                self.assertEqual([b.text for b in botoes(servicos) if b.text.startswith("Servico ")], nomes)
                texto, _ = admin_menu.processar_agendar_callback(ultimo[0].callback_data)
                self.assertIn("Servico 9", texto)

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

    def test_nao_aceita_duas_marcacoes_a_mesma_hora(self):
        self.agendar("Ana Exemplo")
        texto = self.agendar("Rui Exemplo")
        self.assertNotIn("AGENDADO COM SUCESSO", texto)
        self.assertIn("Já há uma marcação", texto)
        self.assertIn("AGENDADO COM SUCESSO", self.agendar("Rui Exemplo", hora_indice=1))  # a hora seguinte está livre
        with oficina.usar(self.a):
            agenda, _ = admin_menu.processar_admin_callback("admin_agenda")
        self.assertEqual(agenda.count("Cliente:"), 2)

    def test_horario_sem_dias_abertos_nao_rebenta(self):
        with oficina.usar(self.a), mock.patch.dict(self.a.dados, {"horario": {"terça": "09:00-18:00"}}):
            texto, _ = admin_menu._agendar_escolher_dia("Revisão")
        self.assertIn("horário", texto.lower())


class Horario(unittest.TestCase):
    SEMANA = {"segunda": "09:00-18:00", "terca": "09:00-18:00", "quarta": "09:00-18:00", "quinta": "09:00-18:00",
              "sexta": "09:00-18:00", "sabado": "fechado", "domingo": "fechado"}

    def test_acentos_e_maiusculas_aceites(self):
        h = dict(self.SEMANA)
        del h["terca"], h["sabado"]
        h.update({"Terça": "09:00-18:00", "sábado": "Fechado"})
        self.assertEqual(oficina.validar_horario(h), self.SEMANA)

    def test_horarios_errados_impedem_o_arranque(self):
        erros = ({**self.SEMANA, "feriado": "fechado"},            # dia desconhecido
                 {k: v for k, v in self.SEMANA.items() if k != "sexta"},  # falta um dia
                 {**self.SEMANA, "segunda": "9h-18h"},               # formato
                 {**self.SEMANA, "segunda": "18:00-09:00"},          # fecha antes de abrir
                 {d: "fechado" for d in self.SEMANA})                # nunca abre
        for h in erros:
            with self.assertRaises(ValueError, msg=h):
                oficina.validar_horario(h, "teste.json")


class RelatorioDiario(Base):
    def enviar(self):
        bot = mock.Mock()
        bot.send_message = mock.AsyncMock()
        asyncio.run(oficina.na_oficina(self.a, main.enviar_lista_pendentes)(bot))
        return bot.send_message.call_args.kwargs

    def test_sem_clientes_diz_que_nao_ha_pendentes(self):
        enviado = self.enviar()
        self.assertEqual(enviado["chat_id"], 1000)
        self.assertIn("não há pedidos pendentes", enviado["text"])

    def registar(self, user_id="5", nome="Ana Exemplo", assunto="revisão"):
        with oficina.usar(self.a), mock.patch.object(atendimento, "responder"):
            atendimento.escolher_idioma(user_id, "pt")
            for texto in (nome, "912345678", assunto):
                atendimento.atender(user_id, texto)

    def test_pedido_novo_aparece_no_relatorio(self):
        self.registar()
        texto = self.enviar()["text"]
        self.assertIn("revisão", texto)
        self.assertIn("Ana Exemplo", texto)

    def test_registo_a_meio_nao_e_pedido(self):
        with oficina.usar(self.a), mock.patch.object(atendimento, "responder"):
            atendimento.escolher_idioma("6", "pt")
            atendimento.atender("6", "Rui Exemplo")
        self.assertIn("não há pedidos pendentes", self.enviar()["text"])

    def test_contactado_sai_dos_pendentes(self):
        self.registar("5", "Ana Exemplo")
        self.registar("6", "Rui Exemplo")
        with oficina.usar(self.a):
            texto, teclado = admin_menu.processar_admin_callback("admin_pendentes")
            self.assertIn("PEDIDOS PENDENTES (2)", texto)
            contactar = [b for b in botoes(teclado) if b.text == "Contactado: Ana Exemplo"][0]
            texto, _ = admin_menu.processar_admin_callback(contactar.callback_data)
            self.assertEqual(texto, "Pedido marcado como contactado.")
            texto, _ = admin_menu.processar_admin_callback(contactar.callback_data)
            self.assertEqual(texto, "Esse pedido já não está pendente.")
        enviado = self.enviar()["text"]
        self.assertNotIn("Ana Exemplo", enviado)
        self.assertIn("Rui Exemplo", enviado)

    def test_muitos_pedidos_cabem_numa_mensagem(self):
        pedidos = [{"nome": f"Cliente {i}", "telemovel": "912345678", "assunto": "revisão " * 10,
                    "data_registo": "2026-12-10"} for i in range(100)]
        texto = admin_menu.texto_pendentes(pedidos)
        self.assertLess(len(texto), 4096)
        self.assertIn("PEDIDOS PENDENTES (100)", texto)
        self.assertRegex(texto, r"\.\.\. e mais \d+ pedido")


if __name__ == "__main__":
    unittest.main()
