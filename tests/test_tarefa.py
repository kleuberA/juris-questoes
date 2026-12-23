"""Exportar e atualizar pelo app (provas/tarefa.py)."""
import json
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from provas import tarefa
from provas.core.db import Banco

FALSO = """
import sys, time
print("=" * 70 + "\\n2. enriquecimento: normas\\n" + "=" * 70)
print("questão 1", flush=True)
time.sleep(float(sys.argv[1]))
sys.exit(int(sys.argv[2]))
"""


class TestAtualizacao(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        self.a = tarefa.Atualizacao(self.pasta.name)
        self.addCleanup(self.a.parar)

    def iniciar(self, segundos, codigo):
        with mock.patch.object(self.a, "comando", lambda anos: [sys.executable, "-c", FALSO, str(segundos), str(codigo)]):
            return self.a.iniciar("2019-")

    def esperar(self, condicao):
        for _ in range(100):
            if condicao(self.a.estado()):
                return self.a.estado()
            time.sleep(0.05)
        self.fail(self.a.estado())

    def test_andamento_uma_por_vez_e_interromper(self):
        self.assertEqual(self.a.estado(), {"situacao": "parada"})
        self.assertEqual(self.iniciar(30, 0)[1], 200)
        e = self.esperar(lambda e: e["etapa"] == 2 and "questão 1" in e["linhas"])
        self.assertEqual((e["situacao"], e["nome"]), ("rodando", "enriquecimento: normas"))
        self.assertEqual(self.iniciar(30, 0)[1], 409)
        self.assertEqual(self.a.parar()[0]["situacao"], "interrompida")

    def test_fim_com_e_sem_erro(self):
        self.iniciar(0, 0)
        self.assertEqual(self.esperar(lambda e: e["situacao"] != "rodando")["situacao"], "concluida")
        self.iniciar(0, 3)
        self.assertEqual(self.esperar(lambda e: e["situacao"] != "rodando")["situacao"], "falhou")

    def test_periodo_invalido_nao_vira_argumento(self):
        for anos in ("", "--refazer", "2019; rm", "19"):
            self.assertEqual(self.a.iniciar(anos)[1], 400, anos)

    def test_etapas_sao_as_do_autopilot(self):
        fonte = (Path(tarefa.__file__).parent / "autopilot.py").read_text("utf-8")
        self.assertIn(f'_etapa("{tarefa.ETAPAS}. ', fonte)
        self.assertNotIn(f'_etapa("{tarefa.ETAPAS + 1}. ', fonte)


class TestExportarPeloServidor(unittest.TestCase):
    def test_exporta_baixa_e_nao_serve_outro_arquivo(self):
        from provas.servidor import servir
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "provas.db"
            Banco(db).fechar()
            srv = servir(db, d, porta=8793, bloquear=False)
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
            base = "http://127.0.0.1:8793/api/"
            pedido = urllib.request.Request(base + "exportar", json.dumps({"juridicas": True, "ano": 2024}).encode(),
                                            {"Content-Type": "application/json"})
            r = json.load(urllib.request.urlopen(pedido))
            self.assertEqual(r["questoes"], 0)
            self.assertTrue(r["arquivo"].endswith("-juridicas-ano-2024.jsonl"))
            with urllib.request.urlopen(base + "exportado?arquivo=" + r["arquivo"]) as resposta:
                self.assertIn("attachment", resposta.headers["Content-Disposition"])
            for nome in ("../provas.db", "provas.db", ""):
                with self.assertRaises(urllib.error.HTTPError) as erro:
                    urllib.request.urlopen(base + "exportado?arquivo=" + nome)
                self.assertEqual(erro.exception.code, 404)
                erro.exception.close()
