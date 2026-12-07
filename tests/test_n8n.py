"""A entrega ao n8n: leva a senha, e uma falha não para a Sofia."""
import asyncio
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import notifications  # noqa: E402
import oficina  # noqa: E402
from test_oficinas import Base  # noqa: E402


class N8n(Base):
    def servidor(self, codigo):
        recebidos = []

        class H(BaseHTTPRequestHandler):
            def do_POST(h):
                corpo = json.loads(h.rfile.read(int(h.headers["Content-Length"])))
                recebidos.append((h.headers["X-Sofia-Token"], corpo))
                h.send_response(codigo)
                h.end_headers()

            def log_message(h, *a):
                pass

        s = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        env = mock.patch.dict(os.environ, {"N8N_URL": f"http://127.0.0.1:{s.server_port}/x", "N8N_TOKEN": "senha"})
        env.start()
        self.addCleanup(env.stop)
        return recebidos

    def enviar(self, texto="quero marcar", **k):
        with oficina.usar(self.a):
            return asyncio.run(notifications.enviar_ao_n8n(texto, **k))

    def test_entrega_com_senha_e_oficina(self):
        recebidos = self.servidor(200)
        self.assertTrue(self.enviar())
        self.assertEqual(recebidos, [("senha", {"oficina": self.a.id, "pedido": "quero marcar"})])

    def test_erro_tenta_duas_vezes_e_desiste_sem_rebentar(self):
        recebidos = self.servidor(500)
        self.assertFalse(self.enviar())
        self.assertEqual(len(recebidos), 2)

    def test_sem_configuracao_nao_envia(self):
        with mock.patch.dict(os.environ, {"N8N_URL": "", "N8N_TOKEN": ""}):
            self.assertFalse(self.enviar())
