import tempfile
import unittest
from pathlib import Path

from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.core.normalize import glifos_perdidos, limpar
from provas.core.simbolos import decodificar, residuos


class TestSimbolos(unittest.TestCase):
    def test_symbol_e_wingdings(self):
        self.assertEqual(decodificar("−1 ≤ r  1"), "−1 ≤ r ≤ 1")
        self.assertEqual(decodificar("A = 14,2  0,2 e 200 C"), "A = 14,2 ± 0,2 e 200 °C")
        self.assertEqual(decodificar("k, 1.000 F, "), "kΩ, 1.000 µF, θ")
        self.assertEqual(decodificar("P  Q"), "P → Q")        # Wingdings: a seta do condicional
        self.assertEqual(decodificar("sem nada"), "sem nada")

    def test_residuo_sem_traducao_fica_marcado(self):
        t = decodificar("valor  estranho")
        self.assertEqual(residuos(t), [""])
        self.assertEqual(residuos("texto normal"), [])

    def test_limpar_traduz_e_glifo_perdido_conta_antes_de_limpar(self):
        self.assertEqual(limpar("gmol1"), "g⋅mol−1")
        bruto = "função de densidade \t(\n, \x0b) = 1 \x02"
        self.assertEqual(glifos_perdidos(bruto), 2)       # \\t e \\n não contam
        self.assertEqual(glifos_perdidos("texto limpo"), 0)


class TestImportacao(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Banco(Path(self.tmp.name) / "t.db")
        self.db.upsert_banca("cebraspe", "Cebraspe")
        self.db.upsert_concurso(Concurso("cebraspe:x", "cebraspe", "x", "X", "http://x"))

    def tearDown(self):
        self.db.fechar()
        self.tmp.cleanup()

    def importar(self, enunciado):
        cad = Caderno("cebraspe:x", "http://p.pdf", "sha")
        q = QuestaoLida(1, enunciado, {"A": "primeira opção", "B": "segunda opção", "C": "terceira opção",
                                       "D": "quarta opção"})
        r = self.db.importar_caderno(cad, [q], {1: GabaritoItem("A")})
        return r, self.db.con.execute("SELECT qa_status, qa_motivo FROM questao").fetchone()

    def test_formula_com_glifo_perdido_vai_para_revisao(self):
        r, qa = self.importar("Seja a função de densidade \x0b(\x08, \x0b) = 1 − \x02, julgue o item.")
        self.assertEqual((qa[0], qa[1]), ("revisar", "simbolos"))
        self.assertTrue(any("símbolo" in a for a in r.avisos))

    def test_texto_normal_fica_ok(self):
        _, qa = self.importar("Enunciado completo e sem símbolos perdidos, com ≤ e  traduzido.")
        self.assertEqual((qa[0], qa[1]), ("ok", ""))


if __name__ == "__main__":
    unittest.main()


class TestOcr(unittest.TestCase):
    def test_texto_ilegivel_x_normal(self):
        from provas.core import ocr
        lixo = ("|\t|\t||\n" * 40) + "!\"#$%&'()*+" * 10
        normal = "A questão pergunta qual é a opção correta entre as alternativas apresentadas. " * 5
        self.assertTrue(ocr.texto_ilegivel(lixo))
        self.assertFalse(ocr.texto_ilegivel(normal))
        self.assertFalse(ocr.texto_ilegivel("curto"))      # página quase vazia não é "ilegível": só tem pouco texto

    def test_limpar_ocr_parenteses_largos(self):
        from provas.core import ocr
        self.assertEqual(ocr.limpar_ocr("A\uff09 opção"), "A) opção")


class TestCorpoDasPaginas(unittest.TestCase):
    def test_codigo_da_questao_nao_e_cabecalho(self):
        import pymupdf
        from provas.core.pdf import corpo_das_paginas
        doc = pymupdf.open()
        for i in range(6):
            pg = doc.new_page(width=595, height=842)
            pg.insert_text((60, 30), "EXAME DE ORDEM UNIFICADO TIPO 1", fontsize=9)       # cabeçalho corrente
            pg.insert_text((60, 120), f"{i + 1}", fontsize=10)                              # nº da questão
            pg.insert_text((60, 134), "A00130", fontsize=10)                                # código (sem 3 letras)
            pg.insert_text((60, 160), "Enunciado da questão com texto suficiente.", fontsize=10)
        corpos = corpo_das_paginas(doc)
        for pg, c in zip(doc, corpos):
            texto = pg.get_text(clip=c) if c is not None else pg.get_text()
            self.assertIn("A00130", texto)
            self.assertNotIn("EXAME DE ORDEM", texto)           # o cabeçalho de verdade continua sendo cortado
