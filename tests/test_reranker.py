import unittest

from provas.enrich import reranker
from provas.enrich.alinhamento import Sugestao
from provas.enrich.reranker import Expansao, ajustar, limiar, prob


class TestExpansao(unittest.TestCase):
    def setUp(self):
        textos = {"q1": "comprador enganou quadro falso pintor", "q2": "comprador enganou joia falsa",
                  "q3": "servidor estabilidade estágio probatório"}
        rot = {"q1": {("cc", "138")}, "q2": {("cc", "138")}, "q3": {("cf", "41")}}
        self.exp = Expansao(textos, rot)

    def test_vocabulario_das_questoes_rotuladas_aponta_o_artigo(self):
        notas = self.exp.pontuar("o comprador se enganou sobre a joia", {"cc", "cf"})
        self.assertEqual(max(notas, key=notas.get), ("cc", "138"))

    def test_a_propria_questao_nao_se_encontra(self):
        """Deixando q2 de fora, a palavra "joia" só existia nela: não pode pontuar."""
        com = self.exp.pontuar("joia", {"cc"})
        sem = self.exp.pontuar("joia", {"cc"}, excluir_questao="q2")
        self.assertIn(("cc", "138"), com)
        self.assertNotIn(("cc", "138"), sem)


class TestModelo(unittest.TestCase):
    def test_newton_aprende_e_probabilidade_ordena(self):
        base = dict.fromkeys(reranker.SINAIS, 0.0)
        linhas = ([({**base, "lit_enun": 0.9, "bm25": 1.0}, 1)] * 30 + [({**base, "bm25": 0.4}, 0)] * 60
                  + [({**base, "bm25": 1.0}, 0)] * 10)
        m = ajustar(linhas)
        self.assertGreater(m["pesos"]["lit_enun"], 0)
        self.assertGreater(prob({**base, "lit_enun": 0.9, "bm25": 1.0}, m), prob({**base, "bm25": 0.4}, m))

    def test_limiar_so_com_precisao_medida(self):
        self.assertEqual(limiar([(0.95, True)] * 40 + [(0.3, False)] * 40)["limiar"], 0.95)
        self.assertIsNone(limiar([(0.95, True)] * 20))

    def test_folga_sobre_o_segundo_vale_na_confianca(self):
        m = {"confianca": {"vies": -3.0, "pesos": {"p": 2.0, "folga": 4.0, "parte": 2.0, "leis": 0.0}}}
        quase_empate, sozinho = [("a", 0.8), ("b", 0.75)], [("a", 0.8), ("b", 0.1)]
        self.assertLess(reranker.confianca(quase_empate, 1, m), 0.5)
        self.assertGreater(reranker.confianca(sozinho, 1, m), 0.8)
        self.assertEqual(reranker.confianca(sozinho, 1, {}), 0.8)       # modelo gravado pela versão anterior
        self.assertEqual(reranker.confianca([], 1, m), 0.0)
        self.assertLessEqual(reranker.confianca([("a", 0.0)], 0, m), 0.5)

    def test_status_do_rerank_vem_do_limiar(self):
        self.assertEqual(Sugestao("cc", "138", "rerank", 0.95, aprovado=True).status, "ok")
        self.assertEqual(Sugestao("cc", "138", "rerank", 0.95).status, "revisar")


if __name__ == "__main__":
    unittest.main()
