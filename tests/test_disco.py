"""Falha de disco: para na hora, explica, e a rodada seguinte continua (provas/disco.py)."""
import contextlib
import errno
import io
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from provas import cli, disco, lote, pipeline
from provas.core.db import Banco


def erro_de_leitura():
    exc = sqlite3.OperationalError("disk I/O error")
    exc.sqlite_errorcode, exc.sqlite_errorname = 778, "SQLITE_IOERR_WRITE"
    return exc


class TestDisco(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.pasta = Path(pasta.name)
        self.addCleanup(setattr, disco, "PASTA", disco.PASTA)
        self.log = []

    def verificar(self):
        return disco.verificar(self.pasta, self.log.append, tamanho=1 << 20)

    def test_reconhece_so_falha_de_disco(self):
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        con.execute("PRAGMA max_page_count = 2")
        with self.assertRaises(sqlite3.Error) as cheio:         # o erro de verdade do SQLite
            con.execute("CREATE TABLE t (x)")
            con.execute("INSERT INTO t VALUES (zeroblob(100000))")
        with self.assertRaises(sqlite3.Error) as sintaxe:
            con.execute("SELEKT 1")
        self.assertIn("sem espaço", disco.motivo(cheio.exception))
        self.assertIn("ler ou gravar", disco.motivo(erro_de_leitura()))
        self.assertIn("sem espaço", disco.motivo(OSError(errno.ENOSPC, "cheio")))
        for outro in (sintaxe.exception, sqlite3.OperationalError("database is locked"), OSError(errno.ENOENT, "x"), ValueError("x"),
                      ConnectionResetError(errno.ECONNRESET, "x")):
            self.assertIsNone(disco.motivo(outro))

    def test_coleta_para_no_primeiro_erro_de_disco_e_segue_nos_outros(self):
        ref, banca = SimpleNamespace(slug="x", nome="X"), SimpleNamespace(id="b")
        with mock.patch.object(lote, "coletar", side_effect=erro_de_leitura()), self.assertRaises(sqlite3.OperationalError):
            lote.coletar_e_resumir(banca, ref, None, self.pasta, None, None, self.log.append)
        with mock.patch.object(lote, "coletar", side_effect=ValueError("pdf ruim")):
            self.assertEqual(lote.coletar_e_resumir(banca, ref, None, self.pasta, None, None, self.log.append).status, "erro")

    def test_comando_mostra_a_explicacao_e_nao_o_erro_do_python(self):
        import runpy
        saida = io.StringIO()
        with mock.patch.object(cli, "main", side_effect=erro_de_leitura()), contextlib.redirect_stdout(saida), \
                self.assertRaises(SystemExit) as fim:
            runpy.run_module("provas", run_name="__main__")
        self.assertEqual(fim.exception.code, 1)
        for trecho in ("PAREI", "SQLITE_IOERR_WRITE", "espaço livre", "verificar-banco", "provas.db-journal"):
            self.assertIn(trecho, saida.getvalue())

    def test_verificar_banco_inteiro_nao_muda_nada(self):
        Banco(self.pasta / "provas.db").fechar()
        antes = (self.pasta / "provas.db").read_bytes()
        self.assertTrue(self.verificar(), self.log)
        self.assertEqual((self.pasta / "provas.db").read_bytes(), antes)
        self.assertEqual(os.listdir(self.pasta), ["provas.db"])         # o arquivo do teste saiu

    def test_verificar_acusa_banco_danificado_ausente_e_disco_que_nao_grava(self):
        self.assertFalse(self.verificar())
        self.assertIn("não existe", self.log[-1])
        self.assertFalse((self.pasta / "provas.db").exists())           # não cria um banco vazio
        Banco(self.pasta / "provas.db").fechar()
        dados = bytearray((self.pasta / "provas.db").read_bytes())
        dados[4096 * 3:4096 * 12] = b"\xff" * (4096 * 9)
        (self.pasta / "provas.db").write_bytes(dados)
        self.assertFalse(self.verificar())
        self.assertTrue(any("DANIFICADO" in x or "danificado" in x for x in self.log), self.log)
        with mock.patch.object(disco.os, "fsync", side_effect=OSError(errno.EIO, "falha")):
            self.assertIn("falha", disco._testar_gravacao(self.pasta, 1 << 20))

    def test_sem_espaco_nem_comeca(self):
        with mock.patch.object(disco.shutil, "disk_usage", return_value=SimpleNamespace(free=5 << 20)), \
                self.assertRaisesRegex(SystemExit, "Pouco espaço"):
            disco.exigir_espaco(self.pasta)
        disco.exigir_espaco(self.pasta)

    def test_coleta_continua_de_onde_parou(self):
        from tests.test_bancas import Falso, FakeCliente
        db = Banco(self.pasta / "provas.db")
        self.addCleanup(db.fechar)

        def coletar():
            return pipeline.coletar(Falso(), "c1", db, self.pasta, pipeline.Politica(), FakeCliente(), log=self.log.append)
        gravar, vezes = db.importar_caderno, []

        def falha_no_segundo(*a, **k):
            vezes.append(1)
            if len(vezes) == 2:
                raise erro_de_leitura()
            return gravar(*a, **k)
        with mock.patch.object(db, "importar_caderno", falha_no_segundo), self.assertRaises(sqlite3.OperationalError):
            coletar()
        self.assertEqual(db.con.execute("SELECT COUNT(*) FROM caderno").fetchone()[0], 1)       # o primeiro ficou gravado
        self.assertEqual([r.ok for r in coletar()], [True, True])
        self.assertEqual(db.con.execute("SELECT COUNT(*) FROM questao").fetchone()[0], 3)       # nada em dobro


if __name__ == "__main__":
    unittest.main()
