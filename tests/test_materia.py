"""Matéria das questões jurídicas que o título da prova não resolve (provas/enrich/materia.py)."""
import sqlite3
import unittest

import numpy as np

from provas.areas import JURIDICAS
from provas.enrich import materia
from provas.enrich.disciplinas import POR_ID

PENAL = "Pratica o crime de furto quem subtrai para si coisa alheia móvel, com pena de reclusão, aumentada no repouso noturno, segundo o Código Penal."


class TestMateria(unittest.TestCase):
    def test_lei_de_uma_materia_so(self):
        self.assertEqual(materia.materia_do_artigo("dl:2848:1940", "155"), "direito_penal")
        self.assertEqual(materia.materia_do_artigo("lei:10406:2002", "1.052"), "direito_empresarial")
        self.assertEqual(materia.materia_do_artigo("lei:10406:2002", "186"), "direito_civil")
        self.assertEqual(materia.materia_do_artigo("cf:1988", "150"), "direito_tributario")
        self.assertIsNone(materia.materia_do_artigo("cf:1988", "37"))
        self.assertIsNone(materia.materia_do_artigo("lei:1:1900", "1"))
        self.assertLessEqual(set(materia.MATERIA_DA_LEI.values()), JURIDICAS)

    def test_sinais_guardam_o_numero_da_lei_e_nao_o_ano(self):
        s = materia.sinais("Lei nº 14.133/2021, art. 75")
        self.assertIn("n14133", s)
        self.assertFalse({"n2021", "n75"} & s)

    def test_modelo_guardado(self):
        m = materia._modelo()
        self.assertLessEqual(set(m.classes) - {materia.FORA}, set(POR_ID))
        for texto, esperada in ((PENAL, "direito_penal"),
                                ("O fato gerador do ICMS e o lançamento do crédito tributário segundo o CTN; alíquota e base de cálculo do imposto.", "direito_tributario"),
                                ("Contra a sentença cabe apelação, no prazo do Código de Processo Civil, com preparo e contrarrazões do apelado.", "direito_processual_civil")):
            p = m.prever(materia.sinais(texto))
            self.assertEqual(m.classes[int(p.argmax())], esperada)
            self.assertAlmostEqual(float(p.sum()), 1, places=4)

    def test_a_vizinhanca_reforca_e_contesta(self):
        classes = ["direito_civil", "direito_penal", materia.FORA]
        p = {"a": np.array([.1, .9, 0]), "b": np.array([.5, .5, 0]), "c": np.array([.1, .9, 0]), "longe": np.array([.5, .5, 0])}
        v = materia.com_vizinhas(p, [[(1, "a"), (2, "b"), (3, "c"), (50, "longe")]], classes)
        self.assertGreater(v["b"][1], 0.85)
        self.assertAlmostEqual(v["longe"][1], 0.5)

    def test_na_duvida_nenhuma(self):
        classes = ["direito_civil", "direito_penal", materia.FORA]
        nunca = lambda: self.fail("não precisava do vocabulário")
        self.assertEqual(materia.escolher(np.array([.1, .9, 0]), 0, classes, nunca), "direito_penal")
        self.assertIsNone(materia.escolher(np.array([.4, .6, 0]), 0, classes, nunca))
        self.assertIsNone(materia.escolher(np.array([.1, .9, 0]), 0.6, classes, nunca))
        self.assertEqual(materia.escolher(np.array([.25, .75, 0]), 0, classes, lambda: "direito_penal"), "direito_penal")
        self.assertIsNone(materia.escolher(np.array([.25, .75, 0]), 0, classes, lambda: "direito_civil"))

    def test_treino_repete_igual(self):
        linhas = [(materia.sinais(f"{t} exemplo {i % 3}"), m, 1.0, "c") for i in range(12)
                  for t, m in ((PENAL, "direito_penal"), ("contrato de locação e posse do imóvel", "direito_civil"))]
        a, b = (materia.treinar(linhas, passos=20) for _ in range(2))
        self.assertTrue(np.array_equal(a.pesos, b.pesos))
        self.assertEqual(a.classes[int(a.prever(materia.sinais(PENAL)).argmax())], "direito_penal")

    def test_banco_so_decide_o_que_o_titulo_nao_decidiu(self):
        con = sqlite3.connect(":memory:")
        con.executescript("""CREATE TABLE questao (id, enunciado, texto_apoio); CREATE TABLE alternativa (questao_id, ordem, texto);
            CREATE TABLE aplicacao (caderno_id, numero, questao_id); CREATE TABLE questao_juridica (questao_id, nivel);
            CREATE TABLE questao_disciplina (questao_id, disciplina_id, status); CREATE TABLE questao_artigo (questao_id, norma_id, artigo, status);""")
        for n, (q, nivel, disc, status) in enumerate((("titulo", "sim", "direito_civil", "ok"), ("sem", "sim", "lingua_inglesa", "revisar"),
                                                      ("fora", "nao", None, "revisar"), ("vazia", "sim", None, "revisar"))):
            con.execute("INSERT INTO questao VALUES (?, ?, NULL)", (q, "Assinale a correta." if q == "vazia" else PENAL))
            con.execute("INSERT INTO aplicacao VALUES (1, ?, ?)", (n * 20, q))
            con.execute("INSERT INTO questao_juridica VALUES (?, ?)", (q, nivel))
            con.execute("INSERT INTO questao_disciplina VALUES (?, ?, ?)", (q, disc, status))
        self.assertEqual(materia.materias(con), {"sem": "direito_penal"})


if __name__ == "__main__":
    unittest.main()
