"""Coleta adiantada em paralelo: mesmo banco da coleta em fila, falha guardada, ritmo por site (sem rede real)."""
import tempfile
import threading
import time
import unittest
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool
from datetime import date
from pathlib import Path
from unittest import mock

import requests

from provas.adiantar import Adiantador
from provas.bancas.base import BancaAdapter, CadernoLido, ConcursoRef, Documento
from provas.busca import buscar_bancas, buscar_periodo
from provas.core.db import Banco
from provas.core.dedupe import mapear_alternativas
from provas.core.http import Cliente, Interrompido
from provas.core.models import GabaritoItem, QuestaoLida
from provas.paralelo import mapear


class Banca(BancaAdapter):
    nome = "Falsa"

    def __init__(self, id):
        self.id = id

    def listar_concursos(self, cliente):
        return [ConcursoRef(f"{self.id}{n}25", f"Concurso {n}", f"http://{self.id}/{n}") for n in range(4)]

    def obter_concurso(self, cliente, slug):
        return next(r for r in self.listar_concursos(cliente) if r.slug == slug)

    def listar_documentos(self, cliente, ref):
        docs = [Documento("prova_objetiva", f"{ref.url}/{c}.pdf", "Tipo 1", c, data=date(2025, 5, 1)) for c in "AB"]
        return [*docs, Documento("gabarito_def", f"{ref.url}/gab.pdf", "Gabarito")]

    def ler_caderno(self, doc, pdf, pasta):
        texto = Path(pdf).read_text()
        return CadernoLido([QuestaoLida(n, f"Enunciado {n} do caderno {texto}, com palavras bastantes",
                                        {l: f"alternativa {l} {n} {texto}" for l in "ABCDE"}) for n in range(1, 6)])

    def ler_gabarito(self, doc, cargo, textos):
        return {n: GabaritoItem("C") for n in range(1, 6)}


class ClienteFalso(Cliente):
    """As primeiras respostas demoram mais: os downloads terminam fora de ordem."""

    def __init__(self, sumidos=()):
        super().__init__(delay=0)
        self.pedidos, self.sumidos = [], sumidos

    def get(self, url):
        self.pedidos.append(url)
        time.sleep(0.03 / len(self.pedidos))
        r = requests.Response()
        r.status_code, r._content = 200, b"%PDF " + url.encode()
        if url in self.sumidos:
            r.status_code = 404
            raise requests.HTTPError("404", response=r)
        return r


class TestMesmoResultado(unittest.TestCase):
    def coletar(self, f, bancas):
        with tempfile.TemporaryDirectory() as t:
            db = Banco(Path(t) / "p.db")
            resumos = f(db, t, bancas)
            tabelas = {x: [{k: r[k] for k in r.keys() if not k.endswith("_em")}        # menos a hora da gravação
                           for r in db.con.execute(f"SELECT * FROM {x}")]
                       for x in ("caderno", "questao", "alternativa", "aplicacao", "coleta_cargo")}
            db.fechar()
            return [(r.slug, r.status, r.cadernos, r.falhas) for r in resumos], tabelas

    def test_banco_igual_ao_da_coleta_em_fila(self):
        sumido = "http://b/1/A.pdf"
        nada = lambda *_: None
        fila = self.coletar(lambda db, t, bs: [r for b in bs for r in buscar_periodo(
            b, db, t, {2025}, cliente=ClienteFalso(), log=nada)], [Banca("a"), Banca("b")])
        junto = self.coletar(lambda db, t, bs: buscar_bancas(
            bs, db, t, {2025}, cliente=ClienteFalso(), log=nada), [Banca("a"), Banca("b")])
        self.assertEqual(fila, junto)
        self.assertEqual(len(junto[1]["caderno"]), 16)
        with mock.patch.object(ClienteFalso, "arquivado", return_value=None):
            resumos, _ = self.coletar(lambda db, t, bs: buscar_bancas(
                bs, db, t, {2025}, cliente=ClienteFalso([sumido]), log=nada), [Banca("a"), Banca("b")])
        self.assertEqual([r for r in resumos if r[3]], [("b125", "coletado", 2, 1)])      # só o cargo sem PDF falha

    def test_uma_banca_fora_do_ar_nao_impede_as_outras(self):
        ruim = Banca("x")
        ruim.listar_concursos = mock.Mock(side_effect=requests.ConnectionError("fora do ar"))
        resumos, _ = self.coletar(lambda db, t, bs: buscar_bancas(
            bs, db, t, {2025}, cliente=ClienteFalso(), log=lambda *_: None), [ruim, Banca("b")])
        self.assertEqual(len(resumos), 4)


class TestLeitura(unittest.TestCase):
    def test_processo_que_morre_nao_perde_o_caderno(self):
        banca, doc = Banca("b"), Documento("prova_objetiva", "http://b/x.pdf", "Tipo 1")
        with tempfile.TemporaryDirectory() as t, Adiantador(ClienteFalso(), processos=2) as adi:
            pdf, morto = Path(t) / "x.pdf", Future()
            pdf.write_text("%PDF x")
            morto.set_exception(BrokenProcessPool("morreu"))
            adi._leituras[(doc.url, Path(t))] = morto
            lido, _ = adi.ler(banca, doc, pdf, Path(t))
            self.assertEqual((len(lido.questoes), adi.processos), (5, 0))


class TestRede(unittest.TestCase):
    def test_o_mesmo_pdf_e_pedido_uma_vez_e_o_sumido_vai_ao_arquivo_da_web(self):
        url = "http://b/x.pdf"
        c = ClienteFalso([url])
        with tempfile.TemporaryDirectory() as t, Adiantador(c, processos=0) as adi, \
                mock.patch.object(c, "arquivado", return_value="https://web.archive.org/web/1id_/" + url):
            doc = Documento("gabarito_def", url, "g")
            for _ in range(3):
                destino, _ = adi.esperar(adi.baixar(doc, Path(t)))
            self.assertTrue(destino.with_name(destino.name + ".arquivado").exists())
        self.assertEqual(len(c.pedidos), 2)

    def test_intervalo_vale_para_o_site_mesmo_com_varias_conexoes(self):
        c, saidas = Cliente(delay=0.05), []

        def pedir(url):
            c._vez(url)
            saidas.append((time.monotonic()))
        ts = [threading.Thread(target=pedir, args=(f"https://a/{i}",)) for i in range(5)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertGreaterEqual(max(saidas) - min(saidas), 0.18)
        c._mais_devagar("https://a/1")
        self.assertEqual((c._lento["a"], c._lento.get("b")), (2, None))

    def test_pagina_quebrada_nao_freia_o_site_e_o_freio_solta(self):
        # regressão: a Cebraspe tem 492 páginas e algumas dão sempre erro 500; cada uma dobrava a espera de todas as
        # outras, para sempre, e o autopilot ficou horas em "abrindo as páginas"
        c, r = Cliente(delay=0), lambda s: mock.Mock(status_code=s, headers={}, raise_for_status=lambda: None)
        ruim = requests.Response()
        ruim.status_code = 500
        c._robots["https://a"] = None
        with mock.patch.object(c, "_pedir", return_value=ruim), self.assertRaises(requests.HTTPError):
            c.get("https://a/quebrada")
        self.assertEqual(c._lento["a"], 1)
        for _ in range(9):
            c._mais_devagar("https://a/1")
        self.assertEqual(c._lento["a"], 8)
        with mock.patch.object(c, "_pedir", return_value=r(200)):
            for _ in range(6):
                c.get("https://a/boa")
        self.assertEqual(c._lento["a"], 1)

    def test_site_que_caiu_nao_e_procurado_pagina_por_pagina(self):
        c = Cliente(delay=0)
        c._robots["https://a"] = None
        with mock.patch.object(c, "_pedir", side_effect=requests.ConnectTimeout()) as rede:
            for i in range(50):
                with self.assertRaises(requests.ConnectionError):
                    c.get(f"https://a/{i}")
        self.assertEqual(rede.call_count, 6)

    def test_espera_longa_mostra_o_andamento(self):
        linhas = []
        with Adiantador(ClienteFalso(), log=linhas.append) as adi, mock.patch("provas.adiantar.AVISO", 0):
            adi.esperar(adi.na_rede("https://a", time.sleep, 1.3, conta="páginas a"))
        self.assertEqual(linhas, ["  ... páginas a 0/1"])

    def test_ctrl_c_solta_quem_espera_a_vez(self):
        c = Cliente(delay=60)
        c._vez("https://a/1")
        c.parar.set()
        with self.assertRaises(Interrompido):
            c._vez("https://a/2")


def _soma(dados, x):
    return dados["mais"] + x


class TestContas(unittest.TestCase):
    def test_processos_devolvem_na_ordem(self):
        self.assertEqual(mapear(_soma, {"mais": 10}, range(50), minimo=1, processos=2), [10 + x for x in range(50)])

    def test_alternativas_identicas_e_repetidas(self):
        self.assertEqual(mapear_alternativas({"A": "um", "B": "dois", "C": "certo mesmo"}, ["dois", "certo mesma", "um"]),
                         {"A": 2, "B": 0, "C": 1})
        self.assertEqual(mapear_alternativas({"A": "x", "B": "x", "C": ""}, ["x", "", "x"]), {"B": 2, "A": 0, "C": 1})
        self.assertIsNone(mapear_alternativas({"A": "um", "B": "azul"}, ["um", "verde"]))


class DetalhesDaLeitura(unittest.TestCase):
    def test_erro_do_pymupdf_atravessa_o_processo_com_o_motivo(self):
        """CPRM 2025: o log dizia "cannot pickle 'SwigPyObject'" no lugar do erro de verdade."""
        import pickle

        import pymupdf

        from provas import adiantar

        def falha(*_):
            pymupdf.mupdf.fz_open_document("nao-existe.pdf")
        with mock.patch("provas.pipeline.ler", falha), mock.patch.dict(adiantar.ADAPTERS, {"x": lambda: None}), \
                self.assertRaises(RuntimeError) as e:
            adiantar._ler_no_processo("x", None, None, None)
        self.assertIn("nao-existe.pdf", str(pickle.loads(pickle.dumps(e.exception))))

    def test_cargos_de_nome_comprido_nao_dividem_a_pasta(self):
        from provas.pipeline import pasta_do_caderno
        doc = Documento("prova_objetiva", "u", "t", "c", caderno_tipo="1")
        base = "Analista em Geociências - Comunicação - Produção e divulgação de conteúdo "
        a, b = (pasta_do_caderno(Path("p"), base + fim, "objetiva", doc) for fim in ("textual", "audiovisual"))
        self.assertNotEqual(a, b)
        self.assertEqual(pasta_do_caderno(Path("p"), "Contador", "objetiva", doc).name, "Contador_objetiva_t1")


if __name__ == "__main__":
    unittest.main()
