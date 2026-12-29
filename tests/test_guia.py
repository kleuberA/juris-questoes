"""`baixar-provas`: a pessoa baixa, o programa guarda na pasta certa (provas/guia.py). Sem rede e sem navegador."""
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from provas import guia
from provas.bancas.pasta import SO_A_MAO


class TestLista(unittest.TestCase):
    def test_lista_so_tem_o_que_foi_pedido(self):
        provas = json.loads(guia.LISTA.read_text(encoding="utf-8"))
        self.assertGreater(len(provas), 300)
        self.assertEqual(max(Counter(p["link"] for p in provas).values()), 1)
        for p in provas:
            self.assertIn(p["banca"], SO_A_MAO)
            self.assertTrue(2019 <= p["ano"] <= 2026 and p["cargo"] and p["orgao"], p)
            self.assertTrue(p["link"].startswith("https://www.pciconcursos.com.br/provas/download/"), p)

    def test_duas_provas_nunca_vao_para_a_mesma_pasta_sem_ser_a_mesma(self):
        provas = guia.carregar()
        self.assertIn("juiz", provas[0]["cargo"].lower())
        self.assertTrue(all(not set('<>:"/\\|?*') & set(guia.pasta_da_prova("b", p).name) for p in provas))
        self.assertEqual(max(Counter(str(guia.pasta_da_prova("b", p)).lower() for p in provas).values()), 1)

    def test_filtros(self):
        self.assertEqual({p["banca"] for p in guia.carregar(["VUNESP"])}, {"VUNESP"})
        self.assertEqual({p["ano"] for p in guia.carregar(anos={2023})}, {2023})
        with self.assertRaises(SystemExit):
            guia.carregar(["fgv"])


class TestGuardar(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.raiz = Path(pasta.name)
        self.downloads = self.raiz / "Downloads"
        self.downloads.mkdir()
        self.log = []

    def rodar(self, *passos, **k):
        """`passos`: (arquivos que chegam, resposta)."""
        passos = iter(passos)

        def perguntar(_):
            arquivos, resposta = next(passos)
            for a in arquivos:
                (self.downloads / a).write_bytes(b"%PDF " + a.encode())
            return resposta
        self.abertos = []
        return guia.executar(self.raiz, ["quadrix"], raiz=self.raiz / "baixadas", downloads=self.downloads, perguntar=perguntar,
                             abrir=self.abertos.append, log=self.log.append, **k)

    def guardados(self):
        return sorted(p.relative_to(self.raiz / "baixadas").as_posix() for p in (self.raiz / "baixadas").rglob("*.pdf"))

    def test_guarda_so_o_que_chegou_e_continua_na_proxima_vez(self):
        (self.downloads / "conta de luz.pdf").write_bytes(b"antigo")
        (self.downloads / "gabarito_definitivo.pdf").write_bytes(b"antigo")
        n = self.rodar((["advogado.pdf"], ""), (["gabarito_definitivo (1).pdf", "foto.png"], ""), ([], "p"), ([], "s"))
        self.assertEqual(n, 1)
        self.assertTrue(any("só chegou advogado.pdf" in x for x in self.log))
        a, b = self.guardados()
        self.assertTrue(a.startswith("Quadrix/") and a.endswith("/advogado.pdf") and b.endswith("/gabarito_definitivo.pdf"))
        self.assertEqual(Path(a).parent, Path(b).parent)
        self.assertEqual(sorted(p.name for p in self.downloads.iterdir()), ["conta de luz.pdf", "foto.png", "gabarito_definitivo.pdf"])
        antes = self.abertos
        self.rodar(([], "s"))
        self.assertEqual(self.abertos, [antes[2]])          # nem a guardada nem a pulada voltam

    def test_nao_escreve_por_cima(self):
        destino = self.raiz / "x"
        for texto in (b"um", b"dois"):
            (self.downloads / "prova.pdf").write_bytes(texto)
            guia.guardar([self.downloads / "prova.pdf"], destino)
        self.assertEqual([(destino / n).read_bytes() for n in ("prova.pdf", "prova 2.pdf")], [b"um", b"dois"])

    def test_espera_o_download_acabar(self):
        (self.downloads / "a.pdf.crdownload").write_bytes(b"meio")
        self.assertEqual(guia.novos_pdfs(self.downloads, {}, espera=0), [])


if __name__ == "__main__":
    unittest.main()
