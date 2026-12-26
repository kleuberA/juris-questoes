"""Página da FGV com mais de uma aplicação ou com cargos sem nome, e a seção do gabarito quando o título se repete."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas.auditoria import CABECALHO
from provas.bancas.base import Documento
from provas.bancas.fgv import (decompor_cabecalho, nomear_provas_sem_cargo, secoes_do_gabarito, separar_aplicacoes,
                               vincular_gabarito)
from provas.core.db import Banco
from provas.core.extrator_fgv import parse_questoes
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.pipeline import Politica, gabaritos_da_aplicacao, selecionar


def prova(url, cargo, data=None, tipo="1"):
    return Documento("prova_objetiva", f"http://x/{url}.pdf", f"Tipo {tipo}", cargo, None, tipo, "objetiva", data)


def gab(url, rotulo, data, definitivo=True):
    return Documento("gabarito_def" if definitivo else "gabarito_prelim", f"http://x/{url}.pdf", rotulo, data=data)


def secao(titulo, letras):
    return "\n".join([titulo, *map(str, range(1, len(letras) + 1)), *letras])


class TestAplicacoes(unittest.TestCase):
    def test_curso_de_formacao_nao_empresta_gabarito_para_a_prova(self):      # RFB 2022
        p23, c24, c25 = (prova("p23", "Auditor", date(2023, 3, 21)), prova("c24", "Auditor", date(2024, 7, 30)),
                         prova("c25", "Auditor", date(2025, 4, 22)))
        gabs = [gab("g25d", "Gabarito Definitivo - Curso de Formação", date(2025, 5, 13)),
                gab("g25p", "Gabarito Preliminar - Curso de Formação", date(2025, 4, 22), False),
                gab("g24p", "Gabarito Preliminar - Curso de Formação (Sub Judice)", date(2024, 7, 30), False),
                gab("g23d", "Gabarito Definitivo da Prova Objetiva", date(2023, 5, 16)),
                gab("g23p", "Gabarito Preliminar da Prova Objetiva", date(2023, 3, 21), False)]
        docs = [c25, c24, p23, *gabs]
        separar_aplicacoes(docs)
        nomes = lambda d: [g.url[9:-4] for g in gabaritos_da_aplicacao(gabs, d)]
        self.assertEqual((nomes(p23), nomes(c24), nomes(c25)), (["g23d", "g23p"], ["g24p"], ["g25d", "g25p"]))
        self.assertEqual({c for c, _ in selecionar(docs, Politica())},
                         {"Auditor", "Auditor (Curso de Formação 30/07/2024)", "Auditor (Curso de Formação 22/04/2025)"})

    def test_pagina_comum_fica_como_estava(self):
        docs = [prova("a", "Juiz", date(2024, 1, 10)), prova("b", "Técnico", date(2024, 1, 17)),
                gab("gp", "Gabarito Preliminar", date(2024, 1, 10), False), gab("gd", "Gabarito Definitivo", date(2024, 2, 10))]
        separar_aplicacoes(docs)
        self.assertEqual({d.aplicacao for d in docs}, {None})

    def test_gabarito_de_anos_antes_nao_serve(self):       # SEFAZ-AM: prova de 2024 com o gabarito de 2022
        velho, novo = gab("v", "Gabarito Definitivo", date(2022, 6, 2)), gab("n", "Gabarito Definitivo", date(2024, 10, 22))
        self.assertEqual(gabaritos_da_aplicacao([velho, novo], prova("p", "Auditor", date(2024, 9, 24))), [novo])


class TestCargosSemNome(unittest.TestCase):
    def cargos(self, *arquivos):
        docs = [Documento("prova_objetiva", f"http://x/{a}.pdf", "Tipo", None, None, a[a.rindex("tipo") + 5], "objetiva")
                if "tipo" in a else prova(a, None, tipo=a[-1]) for a in arquivos]
        nomear_provas_sem_cargo(docs)
        return [d.cargo for d in docs]

    def test_cada_cargo_do_arquivo_vira_um_caderno(self):      # PC-PR 2026: só um dos três era lido
        self.assertEqual(self.cargos("cns101-delegado-de-policia-cns101-tipo-1", "cns101-delegado-de-policia-cns101-tipo-2",
                                     "cns201-agente-de-policia-cns201-tipo-1"),
                         ["Delegado de policia", "Delegado de policia", "Agente de policia"])

    def test_um_cargo_so_continua_sem_nome(self):
        self.assertEqual(self.cargos("juiz_js_tipo_1", "juiz_js_tipo_2"), [None, None])
        self.assertEqual(self.cargos("juizsubst_tipo_1_-_revisada", "juizsubst_tipo_2_-_revisada"), [None, None])
        self.assertEqual(self.cargos("anexo-sem-titulo-00306-4", "anexo-sem-titulo-00312-1"), [None, None])

    def test_mesmo_cargo_em_duas_provas(self):     # SEPLAG-RJ 2026
        self.assertEqual(self.cargos("cns01-gestor-publico-cns01-tipo-1", "cns02-gestor-publico-cns02-tipo-1"),
                         ["Gestor publico (CNS01)", "Gestor publico (CNS02)"])


class TestSecaoDoGabarito(unittest.TestCase):
    def test_turno_e_tipo_no_titulo(self):
        for titulo, esperado in (("Auditor-Fiscal - TIPO 1 (Manhã)", ("Auditor-Fiscal", "1", "manha")),
                                 ("Analista (APO) - TIPO  2 - TARDE", ("Analista (APO)", "2", "tarde")),
                                 ("PROVA 1 - MANHÃ Auditor Fiscal – Tipo 3", ("Auditor Fiscal", "3", "manha"))):
            self.assertEqual(decompor_cabecalho([titulo]), esperado)

    def test_parte_da_prova_e_quantidade_de_questoes_separam_titulos_iguais(self):
        t = "\n".join([secao("Auditor Fiscal – Prova 1 – Tipo 1", "ABCDE" * 4), secao("Auditor Fiscal – Prova 2 – Tipo 1", "EDCBA" * 4)])
        v = vincular_gabarito(t, "1", "Auditor Fiscal", "TARDE\nAUDITOR FISCAL\nPROVA II\nAs questões")
        self.assertEqual((v.respostas[1].letra, v.confianca), ("E", "alta"))
        t = "\n".join([secao("Auditor Federal - TI – Tipo 1", "ABCDE" * 4), secao("Auditor Federal - TI – Tipo 1", "EDCBA" * 6)])
        v = vincular_gabarito(t, "1", "Auditor Federal - TI", "AUDITOR FEDERAL - TI\nAlém deste caderno contendo 30 (trinta) questões")
        self.assertEqual((len(v.respostas), v.confianca), (30, "alta"))

    def test_prova_basica_comum_a_todas_as_areas(self):        # CGU 2021, manhã
        t = "\n".join([secao(f"Auditor Federal de Finanças - {a} – Tipo 1", "ABCDE" * 6) for a in ("Tecnologia da Informação", "Correição")]
                      + [secao("Técnico Federal de Finanças – Tipo 1", "EDCBA" * 4)])
        v = vincular_gabarito(t, "1", "Auditor federal de financas",
                              "AUDITOR FEDERAL DE FINANÇAS\nAlém deste caderno contendo 30 (trinta) questões")
        self.assertEqual(len(v.respostas or {}), 30)

    def test_especialidade_do_cargo_manda(self):       # PM-AM 2021: o Enfermeiro recebia as respostas do Aluno Oficial
        t = "\n".join([secao("Aluno Oficial De Saúde PM- Oficiais Enfermeiros - Enfermagem – Tipo 1", "ABCDE" * 4),
                       secao("Aluno Oficial De Saúde PM- Oficiais Médicos - Urologia – Tipo 1", "BCDEA" * 4),
                       secao("Aluno Oficial PM – Tipo 1", "EDCBA" * 4)])
        v = vincular_gabarito(t, "1", "Oficial da pm - enfermeiro", "OFICIAL DA PM – ENFERMEIRO\nNÍVEL SUPERIOR")
        self.assertIn("Enfermeiros", v.rotulo)
        self.assertEqual(v.respostas[1].letra, "A")

    def test_paragrafo_do_edital_nao_e_titulo_e_letra_com_ponto_vale(self):
        (s,) = secoes_do_gabarito("regulamentado pelo Edital\nFP Nº 57, de 29 de dezembro de 2022.\n"
                                  + secao("Contador – TIPO 1", ["A", "B", "C.", "D", "E", "A"]))
        self.assertEqual((s[0], s[1], s[3][3].letra), ("Contador", "1", "C"))


class TestLeitura(unittest.TestCase):
    def test_questao_por_extenso(self):
        linhas = []
        for n in range(1, 13):
            linhas += ["Questão24 ".replace("24", str(n)) if n == 5 else f"Questão {n}", f"Enunciado da questão de número {n}, assinale a correta.",
                       *(f"({x}) opção {x} da {n}." for x in "ABCDE")]
        self.assertEqual([q["numero"] for q in parse_questoes(linhas)], list(range(1, 13)))

    def test_prova_aplicada_em_no_texto_nao_e_cabecalho(self):
        self.assertIsNone(CABECALHO.search("o Pisa, prova aplicada em 81 países para avaliar alunos"))
        self.assertTrue(CABECALHO.search("PROVA APLICADA EM 04/06/2023"))


class TestFragmentos(unittest.TestCase):
    def test_leitura_pela_metade_sai_quando_outro_tipo_esta_inteiro(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Banco(Path(tmp) / "p.db")
            db.upsert_banca("fgv", "FGV")
            db.upsert_concurso(Concurso("fgv:x", "fgv", "x", "X", "u"))

            def imp(cargo, tipo, numeros):
                qs = [QuestaoLida(n, f"Pergunta {cargo} {tipo if len(numeros) < 5 else ''} número {n} sobre o tema {n * 7919}",
                                  {x: f"resposta {x} {n * 31}" for x in "ABCDE"}) for n in numeros]
                db.importar_caderno(Caderno("fgv:x", f"http://x/{cargo}{tipo}.pdf", "0" * 64, cargo, tipo=tipo, n_questoes_esperado=20),
                                    qs, {n: GabaritoItem("A") for n in numeros})
            imp("Monitor", "1", range(1, 21))
            imp("Monitor", "2", range(3, 7))
            imp("Guarda", "1", range(1, 4))        # pela metade, mas é a única que há
            self.assertEqual(db.tirar_fragmentos(), 1)
            self.assertEqual([tuple(r) for r in db.con.execute(
                "SELECT g.nome, k.tipo FROM caderno k JOIN cargo g ON g.id = k.cargo_id ORDER BY 1, 2")], [("Guarda", "1"), ("Monitor", "1")])
            self.assertEqual(db.tirar_fragmentos(), 0)
            db.fechar()


if __name__ == "__main__":
    unittest.main()
