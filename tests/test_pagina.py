import unittest

import pymupdf

from provas.pagina import localizar, png_da_pagina


def caderno():
    """2 páginas em 2 colunas: Q1 e Q2 na página 1 (colunas), Q3 no alto da página 2."""
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((40, 100), "1")
    p1.insert_text((40, 115), "Sobre a prescrição no Código Civil, assinale a afirmativa correta.")
    p1.insert_text((40, 400), "2")
    p1.insert_text((40, 415), "Acerca da tutela provisória de urgência no processo, é correto afirmar")
    p1.insert_text((320, 100), "texto da coluna direita qualquer")
    p2 = doc.new_page()
    p2.insert_text((320, 80), "3")
    p2.insert_text((320, 95), "Em relação ao inquérito policial e à prisão preventiva, analise")
    return doc


class TestLocalizar(unittest.TestCase):
    def test_pelo_enunciado_e_ate_a_proxima(self):
        doc = caderno()
        r = localizar(doc, 1, "Sobre a prescrição no Código Civil, assinale a afirmativa correta.",
                      "Acerca da tutela provisória de urgência no processo, é correto afirmar")
        self.assertEqual(r["pagina"], 0)
        x0, y0, x1, y1 = r["rect"]
        self.assertLess(x1, doc[0].rect.width / 2)         # só a coluna da esquerda
        self.assertLess(y1, 400)                           # termina antes da questão 2

    def test_outra_pagina_e_coluna(self):
        r = localizar(caderno(), 3, "Em relação ao inquérito policial e à prisão preventiva, analise")
        self.assertEqual(r["pagina"], 1)
        self.assertGreater(r["rect"][0], 250)              # coluna da direita

    def test_enunciado_so_imagem_cai_no_numero(self):
        r = localizar(caderno(), 2, "[[IMG:p1.png]]")
        self.assertEqual(r["pagina"], 0)
        self.assertIsNotNone(r["rect"])

    def test_nao_achou_nao_inventa(self):
        r = localizar(caderno(), 9, "texto que não existe em lugar nenhum do caderno")
        self.assertIsNone(r["rect"])

    def test_png(self):
        self.assertTrue(png_da_pagina(caderno(), 0, (40, 90, 290, 390)).startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
