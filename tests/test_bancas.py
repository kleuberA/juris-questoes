import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas.bancas.base import BancaAdapter, CadernoLido, ConcursoRef, Documento
from provas.bancas.fgv import classificar, documentos_da_pagina, gabarito_do_texto
from provas.core.db import Banco
from provas.core.models import GabaritoItem, QuestaoLida
from provas.pipeline import Politica, coletar, selecionar

BASE = "https://conhecimento.fgv.br/sites/default/files/concursos/"


def bloco(data, itens):
    return (f'<div class="paragraph paragraph--type--texto-data"><time datetime="{data}T12:00:00Z"></time>'
            f'<div class="field--name-field-td-texto"><div class="field__item">{itens}</div></div></div>')


def link(arq, rot, recuo):
    return f'<p class="Indent{recuo}"><a href="{BASE}{arq}">{rot}</a></p>'


HTML = "<html><body>" + bloco("2023-04-04", (
    '<p><strong>Prova Objetiva</strong></p>'
    '<p class="Indent1"><strong>Contador</strong></p>' + link("cont-tipo-1.pdf", "Tipo 1", 2)
    + link("cont-tipo-2.pdf", "Tipo 2", 2)
    + '<p class="Indent1"><strong>Técnico de Controle Interno</strong></p>'
    + link("tci-tipo-1.pdf", "Tipo 1", 2))) + bloco("2023-05-08", (
        f'<p><a href="{BASE}gab-def.pdf">Gabarito Oficial Definitivo da Prova Objetiva</a></p>'
        f'<p><a href="{BASE}rec.pdf">Resposta aos recursos contra o Gabarito Oficial</a></p>')
) + bloco("2023-08-22", (
    '<p><strong>Prova Objetiva</strong></p><p class="Indent1"><strong>Nível Superior</strong></p>'
    '<p class="Indent2"><strong>Advogado</strong></p>' + link("adv-tipo01.pdf", "Tipo 1", 3)
    + link("eng-tipo_01.pdf", "Engenheiro Civil", 2))) + "</body></html>"


class TestFgvPagina(unittest.TestCase):
    def setUp(self):
        self.docs = documentos_da_pagina(HTML, "https://conhecimento.fgv.br/concursos/x")

    def test_cargo_por_tipo(self):
        provas = [(d.cargo, d.caderno_tipo) for d in self.docs if d.tipo_doc == "prova_objetiva"]
        self.assertEqual(provas[:3], [("Contador", "1"), ("Contador", "2"), ("Técnico de Controle Interno", "1")])

    def test_nivel_e_cargo_em_tres_niveis_e_cargo_no_rotulo(self):
        adv = next(d for d in self.docs if "adv-tipo01" in d.url)
        eng = next(d for d in self.docs if "eng-tipo" in d.url)
        self.assertEqual((adv.cargo, adv.nivel, adv.caderno_tipo), ("Advogado", "superior", "1"))
        self.assertEqual((eng.cargo, eng.caderno_tipo), ("Engenheiro Civil", "1"))

    def test_gabaritos_e_data(self):
        gab = [d for d in self.docs if d.tipo_doc.startswith("gabarito")]
        self.assertEqual([g.tipo_doc for g in gab], ["gabarito_def"])   # 'Resposta aos recursos' fica de fora
        self.assertEqual(gab[0].data, date(2023, 5, 8))

    def test_classificar(self):
        self.assertEqual(classificar("Edital", "Edital nº 6 - Julgamento dos Recursos, do Gabarito Definitivo", "x.pdf")[0],
                         "gabarito_def")
        self.assertEqual(classificar("Prova Escrita Discursiva", "Tipo 1", "a-tipo-1-discursivas.pdf")[:1],
                         ("prova_outra",))
        self.assertEqual(classificar("Exames de Conhecimentos", "Tipo 3", "cabo-tipo-3.pdf")[:2],
                         ("prova_objetiva", "3"))


def respostas(n, letras):
    return "\n".join(map(str, range(1, n + 1))) + "\n" + "\n".join(letras)


class TestGabarito(unittest.TestCase):
    TEXTO = ("prosa inicial\nContador – TIPO 1\n" + respostas(6, list("ABCDE") + ["*"])
             + "\n(*) Questão Anulada\nContador - TIPO  2\n" + respostas(6, list("EDCBAB"))
             + "\nTécnico de Controle Interno - TIPO  1\n" + respostas(6, ["B**"] + list("AAAAA"))
             + "\nrodapé A E")

    def test_escolhe_por_cargo_e_tipo(self):
        c = gabarito_do_texto(self.TEXTO, "1", "Contador")
        t = gabarito_do_texto(self.TEXTO, "1", "Técnico de Controle Interno")
        self.assertEqual(c[1].letra, "A")
        self.assertEqual(c[6].status, "anulada")
        self.assertEqual((t[1].letra, t[1].status), ("B", "alterada"))
        self.assertEqual(gabarito_do_texto(self.TEXTO, "2", "Contador")[1].letra, "E")

    def test_prosa_depois_do_bloco_nao_contamina(self):
        self.assertEqual(len(gabarito_do_texto(self.TEXTO, "1", "Técnico de Controle Interno")), 6)

    def test_cargo_sem_secao_nao_chuta(self):
        self.assertIsNone(gabarito_do_texto(self.TEXTO, "1", "Analista"))


class Falso(BancaAdapter):
    """Banca de mentira: 2 cargos, 2 tipos; o Tipo 2 vem com ordem embaralhada."""
    id, nome = "fake", "Fake"
    ALTS = ["um", "dois", "tres", "quatro"]

    def listar_concursos(self, cliente): return []
    def obter_concurso(self, cliente, slug): return ConcursoRef(slug, "Concurso Fake", "http://f")

    def listar_documentos(self, cliente, ref):
        d = [Documento("prova_objetiva", f"http://f/{c}-{t}.pdf", f"Tipo {t}", cargo=c, caderno_tipo=t)
             for c in ("A", "B") for t in ("2", "1")]
        return d + [Documento("gabarito_def", "http://f/gab.pdf", "Gabarito Definitivo")]

    def ler_caderno(self, doc, pdf, pasta):
        qs = [QuestaoLida(1, "enunciado comum", dict(zip("ABCD", self.ALTS))),
              QuestaoLida(2, f"enunciado do cargo {doc.cargo}", dict(zip("ABCD", self.ALTS)))]
        if doc.caderno_tipo == "2":
            qs = [QuestaoLida(1, qs[1].enunciado, qs[1].alternativas), QuestaoLida(2, qs[0].enunciado, qs[0].alternativas)]
        return CadernoLido(qs, 2, date(2024, 1, 2))

    def ler_gabarito(self, doc, cargo, textos):
        return {1: GabaritoItem("A"), 2: GabaritoItem("A")}


class FakeCliente:
    def baixar_pdf(self, url, destino):
        Path(destino).write_bytes(b"%PDF")
        return "sha-" + url


class TestPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Banco(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.db.fechar()
        self.tmp.cleanup()

    def test_um_tipo_por_cargo_e_questao_comum_nao_repete(self):
        res = coletar(Falso(), "c1", self.db, self.tmp.name, Politica(), FakeCliente(), log=lambda *_: None)
        self.assertEqual([(r.cargo, r.tipo) for r in res], [("A", "1"), ("B", "1")])
        self.assertTrue(all(r.ok for r in res), [r.relatorio.alertas for r in res])
        n = lambda t: self.db.con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        self.assertEqual((n("questao"), n("aplicacao"), n("cargo")), (3, 4, 2))   # 1 comum + 1 por cargo
        self.assertEqual(self.db.con.execute("SELECT ano FROM concurso").fetchone()[0], 2024)

    def test_todos_tipos_reaproveita(self):
        res = coletar(Falso(), "c1", self.db, self.tmp.name, Politica(todos_tipos=True),
                      FakeCliente(), log=lambda *_: None)
        self.assertEqual(len(res), 4)
        self.assertEqual(sum(r.relatorio.novas for r in res), 3)

    def test_filtro_de_cargo_e_tipo(self):
        docs = Falso().listar_documentos(None, None)
        self.assertEqual(list(selecionar(docs, Politica(cargos=("b",)))), [("B", "objetiva")])
        self.assertEqual([d.caderno_tipo for d in selecionar(docs, Politica(tipo="2"))[("A", "objetiva")]], ["2"])


if __name__ == "__main__":
    unittest.main()


class TestCabecalhoGabarito(unittest.TestCase):
    def _bloco(self, letras="ABCDE" * 4):
        return "\n".join(str(i) for i in range(1, 21)) + "\n" + "\n".join(letras)

    def test_prova_tipo_sem_cargo_e_com_cargo(self):
        from provas.bancas.fgv import gabarito_do_texto
        txt = ("PROVA TIPO 1\n" + self._bloco() + "\nTÉCNICO EM X - PROVA TIPO  1\n" + self._bloco("EDCBA" * 4))
        self.assertEqual(gabarito_do_texto(txt, "1", "Técnico em X")[1].letra, "E")
        self.assertEqual(gabarito_do_texto(txt, "1", "Outro Cargo")[1].letra, "A")

    def test_codigo_no_cargo_turno_e_prova_sem_tipo(self):
        from provas.bancas.fgv import gabarito_do_texto
        txt = ("CNS004 - Analista em Infra - PROVA  1 - BRANCA\n" + self._bloco()
               + "\nAgente (ACS) - Prova Tipo 1 - Turno: Manhã\n" + self._bloco("EDCBA" * 4))
        self.assertEqual(gabarito_do_texto(txt, "1", "Analista em Infra - Engenharia")[1].letra, "A")
        self.assertEqual(gabarito_do_texto(txt, "1", "Agente (ACS)")[1].letra, "E")


class TestGabaritoCompativel(unittest.TestCase):
    def test_numeros_e_letras(self):
        from provas.core.models import GabaritoItem, QuestaoLida
        from provas.pipeline import gabarito_compativel
        qs = [QuestaoLida(n, "enun", {"A": "a", "B": "b", "C": "c", "D": "d"}) for n in (1, 2)]
        self.assertTrue(gabarito_compativel({1: GabaritoItem("A"), 2: GabaritoItem(None, "anulada")}, qs))
        self.assertFalse(gabarito_compativel({1: GabaritoItem("E"), 2: GabaritoItem("E")}, qs))
        self.assertFalse(gabarito_compativel({1: GabaritoItem("A")}, qs))


class TestParserFgvLayout(unittest.TestCase):
    """Regressões do parser de PDF (core/extrator_fgv.py) com PDFs sintéticos."""

    def _pdf(self, desenhar):
        import pymupdf
        doc = pymupdf.open()
        desenhar(doc.new_page())
        return doc

    def test_trecho_largo_reinicia_colunas(self):
        from provas.core import extrator_fgv as L

        def desenhar(pg):
            pg.insert_text((43, 70), "58", fontsize=9)
            pg.insert_text((43, 90), "Enunciado da questao cinquenta e oito.", fontsize=9)
            pg.insert_text((43, 110), "(A) a", fontsize=9)
            pg.insert_text((312, 70), "59", fontsize=9)
            pg.insert_text((312, 90), "Enunciado da questao cinquenta e nove.", fontsize=9)
            pg.insert_text((312, 110), "(A) b", fontsize=9)
            pg.insert_text((43, 200), "60", fontsize=9)
            pg.insert_text((43, 215), "Enunciado largo da sessenta " + "x" * 90, fontsize=9)
            pg.insert_text((43, 235), "(A) c", fontsize=9)
        linhas, _ = L.fluxo_de_linhas(self._pdf(desenhar))
        nums = [l.strip() for l in linhas if l.strip() in ("58", "59", "60")]
        self.assertEqual(nums, ["58", "59", "60"])
