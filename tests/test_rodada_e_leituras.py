"""Rodar de novo sem novidade não muda nada, e as leituras que já erraram em provas reais."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from provas import rodada
from provas.bancas import cebraspe as C
from provas.bancas.fgv import secoes_do_gabarito
from provas.busca import _alternativa_sumiu, gabarito_trocado
from provas.core import gabarito_posicional as gp
from provas.core.db import Banco
from provas.core.extrator_fgv import _repor_parenteses
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida, alternativas_validas
from provas.enrich.normas import _mesma_norma_outro_tipo


def _arq(descricao, nome):
    return {"nomeArquivo": nome, "descricaoArquivo": descricao, "tipoExtensaoArquivo": "_.pdf"}


def _pares(*arquivos):
    docs = C.documentos_do_evento({"eventoURL": "X", "arquivosGabarito": [_arq(*a) for a in arquivos]})
    return {p.url[p.url.rfind("/") + 1:]: sorted(g.url[g.url.rfind("/") + 1:] for g in docs if g.tipo_doc.startswith("gab")
                                                and (p.cargo, p.capa) in getattr(g, "donos", ()))
            for p in docs if p.tipo_doc == "prova_objetiva"}


class ComBanco(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.caminho = Path(self.tmp.name) / "p.db"
        self.db = Banco(self.caminho)
        self.addCleanup(self.db.fechar)

    def gravar(self, cargo="Juiz", url="http://x/p.pdf", curtas=(), n=20):
        self.db.upsert_banca("fgv", "FGV")
        self.db.upsert_concurso(Concurso("fgv:tj", "fgv", "tj", "TJ", "http://x"))
        qs = [QuestaoLida(i, f"Enunciado número {i} sobre o prazo da prescrição na hipótese {i * 7}.",
                          {a: f"Opção {a} do caso {i * 3}" for a in ("ABCD" if i in curtas else "ABCDE")}) for i in range(1, n + 1)]
        cad = Caderno("fgv:tj", url, "sha", cargo, tipo="1", n_questoes_esperado=n, url_gabarito="http://x/g.pdf",
                      gabarito_situacao="definitivo")
        return self.db.importar_caderno(cad, qs, {i: GabaritoItem("B", "valido") for i in range(1, n + 1)})


class TestRodada(ComBanco):
    def test_sem_novidade_e_igual_e_qualquer_mudanca_e_percebida(self):
        self.gravar()
        self.db.con.commit()
        self.assertFalse(rodada.igual_a_ultima(self.caminho))       # nunca rodou
        rodada.concluir(self.caminho)
        self.assertTrue(rodada.igual_a_ultima(self.caminho))
        self.db.con.execute("UPDATE caderno SET coletado_em='2001-01-01'")      # só a data da gravação
        self.db.con.commit()
        self.assertTrue(rodada.igual_a_ultima(self.caminho))
        self.db.con.execute("UPDATE aplicacao SET letra='C' WHERE numero=3")
        self.db.con.commit()
        self.assertFalse(rodada.igual_a_ultima(self.caminho))

    def test_a_ordem_das_linhas_nao_conta(self):
        outro = Path(self.tmp.name) / "q.db"
        for caminho, linhas in ((self.caminho, "ab"), (outro, "ba")):
            con = sqlite3.connect(caminho)
            con.execute("CREATE TABLE solta (x TEXT)")
            con.executemany("INSERT INTO solta VALUES (?)", [(x,) for x in linhas])
            con.commit()
            con.close()
        if not outro.exists():
            self.fail()
        Banco(outro).fechar()
        self.assertEqual(rodada.digital(self.caminho), rodada.digital(outro))


class TestAlternativaPerdida(ComBanco):
    def test_parentese_esquecido_na_prova(self):            # CAGE-RS 2024, questão 56
        linhas = ["Está correto o que se afirma em", "A) I, apenas.", "(B) II, apenas.", "(C) I e II, apenas.", "(D) III.", "(E) Todas."]
        self.assertEqual(_repor_parenteses(linhas)[1], "(A) I, apenas.")
        meio = ["(A) um", "(B) dois", "C) três", "(D) quatro", "(E) cinco"]
        self.assertEqual(_repor_parenteses(meio)[2], "(C) três")
        for normal in (["A) item citado no texto", "sem alternativas depois"], ["(A) um", "B) nota", "(B) dois", "(C) três"]):
            self.assertEqual(_repor_parenteses(normal), normal)

    def test_questao_com_uma_alternativa_a_menos_nao_sai_como_boa(self):
        rel = self.gravar(curtas=(7,))
        self.assertTrue(any("4 alternativas num caderno de 5" in a for a in rel.avisos))
        self.assertEqual([r[0] for r in self.db.con.execute(
            "SELECT a.numero FROM aplicacao a JOIN questao q ON q.id=a.questao_id WHERE q.qa_status='revisar'")], [7])
        self.assertFalse(_alternativa_sumiu(self.db, "fgv:tj"))         # já marcada: não relê a cada execução
        self.db.con.execute("UPDATE questao SET qa_status='ok'")        # como gravava a versão anterior
        self.assertTrue(_alternativa_sumiu(self.db, "fgv:tj"))

    def test_letras_sem_a_primeira(self):
        self.assertTrue(alternativas_validas(dict.fromkeys("ABCD", "x")))
        self.assertTrue(alternativas_validas(dict.fromkeys("CE", "x")))
        self.assertFalse(alternativas_validas(dict.fromkeys("BCDE", "x")))


class TestCadernoRenomeado(ComBanco):
    def test_sai_o_nome_antigo_da_mesma_prova(self):
        self.gravar("Cirurgia")
        novo = self.gravar("Clínica").caderno_id
        self.gravar("Pediatria", url="http://x/outra.pdf")
        self.db.tirar_renomeados("fgv:tj", {"http://x/p.pdf"}, {"Clínica", "Pediatria"}, {novo})
        nomes = {r[0] for r in self.db.con.execute("SELECT g.nome FROM caderno k JOIN cargo g ON g.id=k.cargo_id")}
        self.assertEqual(nomes, {"Clínica", "Pediatria"})

    def test_gabarito_que_hoje_se_sabe_ser_de_outro(self):
        self.gravar()
        p, certo, outro = (C.Documento(t, u, "r") for t, u in (
            ("prova_objetiva", "http://x/p.pdf"), ("gabarito_def", "http://x/g.pdf"), ("gabarito_def", "http://x/h.pdf")))
        p.cargo, p.capa = "Juiz", "JUIZ"
        certo.donos = {("Juiz", "JUIZ")}
        self.assertFalse(gabarito_trocado(self.db, "fgv:tj", [p, certo, outro]))
        certo.donos, outro.donos = set(), {("Juiz", "JUIZ")}
        self.assertTrue(gabarito_trocado(self.db, "fgv:tj", [p, certo, outro]))


class TestCodigoDoArquivo(unittest.TestCase):
    def test_codigo(self):
        for nome, codigo in (("561_RM_004_01.PDF", ("561", "004")), ("GAB_DEFINITIVO_561_RM_004_01.PDF", ("561", "004")),
                             ("GAB_DEFINITIVO_654_ICMBIO_CB1_01.PDF", ("654", "CB1"))):
            self.assertEqual(C.codigo_do_arquivo("http://x/" + nome), codigo)
        self.assertIsNone(C.codigo_do_arquivo("http://x/3EBA47D89E4F.pdf"))

    def test_gabaritos_com_os_titulos_trocados_no_site(self):       # HUB 2021
        self.assertEqual(_pares(("PROVA OBJETIVA - CARGO 1: MÉDICO", "561_RM_001_01.PDF"), ("PROVA OBJETIVA - CARGO 2: ENFERMEIRO", "561_RM_002_01.PDF"),
                                ("GABARITO DEFINITIVO - CARGO 1: MÉDICO", "GAB_DEFINITIVO_561_RM_002_01.PDF"),
                                ("GABARITO DEFINITIVO - CARGO 2: ENFERMEIRO", "GAB_DEFINITIVO_561_RM_001_01.PDF")),
                         {"561_RM_001_01.PDF": ["GAB_DEFINITIVO_561_RM_001_01.PDF"], "561_RM_002_01.PDF": ["GAB_DEFINITIVO_561_RM_002_01.PDF"]})

    def test_titulo_cortado_no_site(self):                          # ICMBio 2021
        self.assertEqual(_pares(("PROVA OBJETIVA -", "654_ICMBIO_001_01.PDF"), ("GABARI", "GAB_DEFINITIVO_654_ICMBIO_001_01.PDF"),
                                ("PROVA OBJETIVA - CARGO 2: TÉCNICO", "654_ICMBIO_002_01.PDF"),
                                ("GABARITO DEFINITIVO - CARGO 2: TÉCNICO", "GAB_DEFINITIVO_654_ICMBIO_002_01.PDF")),
                         {"654_ICMBIO_001_01.PDF": ["GAB_DEFINITIVO_654_ICMBIO_001_01.PDF"],
                          "654_ICMBIO_002_01.PDF": ["GAB_DEFINITIVO_654_ICMBIO_002_01.PDF"]})

    def test_partes_de_cargo_sem_numero(self):                      # ApexBrasil 2021
        gab = "GABARITO DEFINITIVO - CONHECIMENTOS {} PARA O CARGO DE {}"
        pares = _pares(("PROVA OBJETIVA - CARGO DE ANALISTA I.1", "p1.pdf"), ("PROVA OBJETIVA - CARGO DE ASSISTENTE I.1", "p2.pdf"),
                       (gab.format("BÁSICOS", "ANALISTA I.1"), "a1.pdf"), (gab.format("ESPECÍFICOS", "ANALISTA I.1"), "a2.pdf"),
                       (gab.format("BÁSICOS", "ASSISTENTE I.1"), "b1.pdf"))
        self.assertEqual(pares, {"p1.pdf": ["a1.pdf", "a2.pdf"], "p2.pdf": ["b1.pdf"]})       # nunca o do outro cargo


    def test_resposta_so_na_propria_prova(self):                    # PG-DF 2019
        self.assertEqual(_pares(("PROVA OBJETIVA - CARGO 1", "MATRIZ_521_PGDF_001_COM_JUSTIFICATIVA.PDF"), ("PROVA OBJETIVA - CARGO 2", "521_PGDF_002.PDF")),
                         {"MATRIZ_521_PGDF_001_COM_JUSTIFICATIVA.PDF": ["MATRIZ_521_PGDF_001_COM_JUSTIFICATIVA.PDF"], "521_PGDF_002.PDF": []})


class TestTiposLadoALado(unittest.TestCase):
    def test_uma_tabela_por_tipo_mesmo_com_quebra_de_pagina(self):         # PBH 2023
        linhas = ["AGENTE EXECUTIVO:"]
        for n in range(1, 13):
            linhas += [str(n), "ABCDE"[n % 5], str(n), "Anulada" if n == 7 else "ABCDE"[(n + 2) % 5]]
            if n == 6:
                linhas += ["CONCURSO PÚBLICO", "Conteúdo - Tipo 1", "Conteúdo - Tipo 2", "Página 1 de 2"]
        secoes = secoes_do_gabarito("\n".join(linhas))
        self.assertEqual([(s[0], s[1], len(s[3])) for s in secoes], [("AGENTE EXECUTIVO", "1", 12), ("AGENTE EXECUTIVO", "2", 12)])
        self.assertEqual([secoes[0][3][1].letra, secoes[1][3][1].letra, secoes[1][3][7].status], ["B", "D", "anulada"])


class TestSegundaLeituraNoTexto(unittest.TestCase):
    def test_item_com_a_resposta_ao_lado(self):                     # AGSUS 2026
        t = "8 B0702933 - ERRADO | Texto. 9 B0702934 - CORRETO | Outro texto. 10 B0702935 - ANULADO | Fim."
        self.assertEqual([m for _, m in gp._respostas_no_texto(t)], ["E", "C", gp.ANULADA])

    def test_justificativas_por_alternativa(self):
        bloco = lambda certa: "JUSTIFICATIVAS " + " ".join(f"||{a}|| - {'Correta' if a == certa else 'Incorreta'}. Porque sim.*/" for a in "ABCD")
        t = f"Questão 1 Enunciado. {bloco('C')} Questão 2 Enunciado. {bloco('A')}"
        self.assertEqual(gp._respostas_no_texto(t), [(1, "C"), (2, "A")])
        t += f" Enunciado sem cabeçalho. {bloco('B')}"              # CAESB 2024: a 53 recebia a resposta da 54
        self.assertEqual(gp._respostas_no_texto(t), [(1, "C"), (2, "A")])

    def test_duas_corretas_nao_prova_nada(self):
        t = "Questão 1 X JUSTIFICATIVAS ||A|| - Correta. ||B|| - Correta. ||C|| - Errada. ||D|| - Errada."
        self.assertEqual(gp._respostas_no_texto(t), [])


class TestNomesDeNorma(unittest.TestCase):
    def test_tipo_citado_errado(self):
        self.assertEqual(_mesma_norma_outro_tipo({"lei:101:2000", "decreto:3365:1941", "decreto:4657:1942", "decreto:7724:2012"}),
                         {"lei:101:2000": "lc:101:2000", "decreto:3365:1941": "dl:3365:1941", "decreto:4657:1942": "dl:4657:1942"})


if __name__ == "__main__":
    unittest.main()
