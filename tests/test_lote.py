import unittest

from provas.bancas.base import ConcursoRef
from provas.lote import ano_do_concurso, parse_anos, selecionar_concursos


def ref(slug, nome=None):
    return ConcursoRef(slug, nome or slug, "http://x/" + slug)


REFS = [ref("a24", "Concurso A 2024"), ref("b23"), ref("c22"), ref("d21"), ref("13415", "XXXV Exame")]


class TestLote(unittest.TestCase):
    def test_ano(self):
        self.assertEqual(ano_do_concurso(REFS[0]), 2024)
        self.assertEqual(ano_do_concurso(REFS[1]), 2023)
        self.assertIsNone(ano_do_concurso(REFS[4]))

    def test_aviso_de_banca_sem_caderno(self):
        from provas.lote import ResumoConcurso, imprimir_relatorio
        for status, detalhe, avisa in (("vazio", "", True), ("pulado", "nada novo na página", False), ("pulado", "já coletado", False)):
            saida = []
            imprimir_relatorio([ResumoConcurso("oab", str(i), "x", status, detalhe=detalhe) for i in range(3)], saida.append)
            self.assertEqual(any("ATENÇÃO" in l for l in saida), avisa, (status, detalhe))

    def test_parse_anos(self):
        self.assertEqual(parse_anos("2021-2023"), {2021, 2022, 2023})
        self.assertEqual(parse_anos("2020,2024"), {2020, 2024})
        with self.assertRaises(SystemExit):
            parse_anos("abc")

    def test_selecao(self):
        s = lambda **k: [r.slug for r in selecionar_concursos(REFS, **{"n": 10, **k})]
        self.assertEqual(s(n=2), ["a24", "b23"])
        self.assertEqual(s(anos={2022, 2023}), ["b23", "c22", "13415"])   # ano desconhecido passa
        self.assertEqual(s(ja_coletados={"a24"}, n=1), ["b23"])
        self.assertEqual(s(ja_coletados={"a24"}, refazer=True, n=1), ["a24"])
        self.assertEqual(s(aleatorio=True, seed=3), s(aleatorio=True, seed=3))


if __name__ == "__main__":
    unittest.main()
