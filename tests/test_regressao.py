"""A comparação da linha de base precisa dizer, em português, o que mudou."""
import unittest

from provas.regressao import comparar


class Comparar(unittest.TestCase):
    def test_igual_nao_tem_diferenca(self):
        base = {"a|x|objetiva|1": {"1": "h1", "2": "h2"}}
        self.assertEqual(comparar(base, base), [])

    def test_questao_com_texto_diferente(self):
        r = comparar({"c": {"1": "h1", "2": "h2"}}, {"c": {"1": "h1", "2": "XX"}})
        self.assertEqual(len(r), 1)
        self.assertIn("1 questões com texto diferente (nº 2)", r[0])

    def test_questao_que_sumiu_e_que_apareceu(self):
        r = comparar({"c": {"1": "h1", "2": "h2"}}, {"c": {"1": "h1", "3": "h3"}})
        self.assertIn("deixaram de ser lidas (nº 2)", r[0])
        self.assertIn("passaram a ser lidas (nº 3)", r[0])

    def test_caderno_novo_e_removido(self):
        r = comparar({"a": {"1": "h"}}, {"b": {"1": "h"}})
        self.assertEqual(len(r), 2)
        self.assertTrue(any("sumiu" in x for x in r))
        self.assertTrue(any("caderno novo" in x for x in r))

    def test_pdf_que_passou_a_falhar(self):
        r = comparar({"c": {"1": "h"}}, {"c": {"erro": "ValueError: x"}})
        self.assertIn("passou a falhar", r[0])


if __name__ == "__main__":
    unittest.main()
