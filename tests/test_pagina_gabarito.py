import unittest

import pymupdf

from provas.pagina import pagina_do_gabarito


def _pdf(textos):
    doc = pymupdf.open()
    for t in textos:
        doc.new_page().insert_text((72, 72), t)
    return doc


class PaginaDoGabarito(unittest.TestCase):
    def test_acha_a_pagina_da_secao_do_cargo(self):
        doc = _pdf(["Gabaritos Professor de Educacao Basica - Artes", "Professor de Educacao Basica - Ciencias",
                    "Professor de Educacao Basica - Lingua estrangeira - Ingles"])
        self.assertEqual(pagina_do_gabarito(doc, "Professor de Educação Básica - Língua estrangeira - Inglês"), 2)
        self.assertEqual(pagina_do_gabarito(doc, "Professor de Educação Básica - Artes"), 0)

    def test_titulo_com_prefixo_estranho_usa_o_final(self):
        doc = _pdf(["Capa", "TRIBUNAL DE JUSTICA tecnico do poder judiciario area administrativa"])
        self.assertEqual(pagina_do_gabarito(doc, "XYZ 2025 Técnico do Poder Judiciário - Área administrativa"), 1)

    def test_sem_secao_ou_sem_achar_volta_a_primeira_pagina(self):
        doc = _pdf(["a", "b"])
        self.assertEqual(pagina_do_gabarito(doc, None), 0)
        self.assertEqual(pagina_do_gabarito(doc, "cargo que nao existe"), 0)


if __name__ == "__main__":
    unittest.main()
