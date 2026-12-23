import unittest

from provas.core import extrator_fgv as L


def prova(numeros, formato="isolado"):
    """Linhas de uma prova sintética: cada questão com enunciado e alternativas (A)-(E)."""
    linhas = []
    for n in numeros:
        if formato == "colado":
            linhas += [f"{n} A questão {n} pergunta qual é a opção correta aqui"]
        elif formato == "inline":
            linhas += [f"Questão {n} – Assinale a opção correta da pergunta {n}."]
        else:
            linhas += [f"{n}", f"Enunciado da pergunta {n}."]
        linhas += [f"({l}) opção {l} da questão {n}." for l in "ABCDE"]
    return linhas


class TestNumeracao(unittest.TestCase):
    def test_caderno_so_com_especificos_comeca_na_41(self):
        q = L.parse_questoes(prova(range(41, 51)))
        self.assertEqual([x["numero"] for x in q], list(range(41, 51)))      # número impresso, não 1..10
        self.assertTrue(all(len(x["alternativas"]) == 5 for x in q))

    def test_comecando_na_1_nada_muda(self):
        q = L.parse_questoes(prova(range(1, 6)))
        self.assertEqual([x["numero"] for x in q], [1, 2, 3, 4, 5])

    def test_numero_colado_no_enunciado(self):
        q = L.parse_questoes(prova([1]) + prova(range(2, 6), "colado"))
        self.assertEqual(len(q), 5)
        self.assertTrue(q[3]["enunciado"].startswith("A questão 4"))

    def test_linha_da_capa_com_1_nao_vira_questao(self):
        capa = ["1 (uma) hora após o início da prova, é possível retirar-se da sala"]
        q = L.parse_questoes(capa + prova(range(1, 5)))
        self.assertTrue(q[0]["enunciado"].startswith("Enunciado da pergunta 1"))

    def test_questao_n_travessao_inline(self):
        q = L.parse_questoes(prova(range(1, 5), "inline"))
        self.assertEqual([x["numero"] for x in q], [1, 2, 3, 4])
        self.assertTrue(q[0]["enunciado"].startswith("Assinale a opção"))

    def test_numero_no_meio_do_enunciado_nao_vira_questao(self):
        linhas = prova([1]) + ["2 Em 2 de maio de 2020 o governo anunciou novas regras sobre o tema"] + \
            ["(A) um", "(B) dois", "(C) três", "(D) quatro", "(E) cinco"]
        # o "2 Em 2 de maio..." só vale se for a questão seguinte E tiver alternativa: aqui é a 2 de verdade
        self.assertEqual(len(L.parse_questoes(linhas)), 2)
        # data solta numa alternativa nunca abre questão
        solta = prova([1]) + ["3 de maio de 2020 foi a data do evento anunciado aqui no texto"]
        self.assertEqual(len(L.parse_questoes(solta)), 1)

    def test_sequencia_curta_demais_nao_inventa_questoes(self):
        self.assertEqual(L.parse_questoes(prova([7, 8])), [])


class TestBlocos(unittest.TestCase):
    def test_bloco_com_caixa_fora_da_pagina_e_corrigido(self):
        import pymupdf
        doc = pymupdf.open()
        pg = doc.new_page(width=595, height=842)
        pg.insert_text((312, 100), "11 (COD)", fontsize=10)
        pg.insert_text((312, 120), "Texto da questão onze", fontsize=10)
        blocos = L._blocos_da_pagina(pg)
        self.assertTrue(all(0 <= b[1] <= 842 for b in blocos))


if __name__ == "__main__":
    unittest.main()


class TestUmSoltoNaoImpedeSequencia(unittest.TestCase):
    def test_numero_1_solto_e_prova_comecando_na_41(self):
        linhas = ["1", "item de lista", "(A) um", "(B) dois"] + prova(range(41, 46))
        q = L.parse_questoes(linhas)
        self.assertEqual([x["numero"] for x in q], [41, 42, 43, 44, 45])
