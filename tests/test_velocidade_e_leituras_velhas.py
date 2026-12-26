"""Página antiga não é reaberta à toa, leitura velha não contradiz a nova e o gabarito certo é achado pelo nome colado ao código."""
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from provas import busca
from provas.bancas.base import Documento
from provas.bancas.cebraspe import _definitivo_pelo_arquivo, _nome_do_caderno, documentos_do_evento
from provas.bancas.fgv import questoes_da_capa, vincular_gabarito
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.lote import ResumoConcurso, mais_demorados


def secao(titulo, letras):
    n = len(letras)
    return "\n".join([titulo, *(str(i) for i in range(1, n + 1)), *letras])


class ComBanco(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Banco(Path(self.tmp.name) / "p.db")
        self.db.upsert_banca("fgv", "FGV")
        self.db.upsert_concurso(Concurso("fgv:x", "fgv", "x", "X", "u"))

    def tearDown(self):
        self.db.fechar()
        self.tmp.cleanup()


class TestLeiturasVelhas(ComBanco):
    def imp(self, tipo, letra, textos=range(1, 21), cargo="Auditor", horas_atras=0):
        qs = [QuestaoLida(i, f"Pergunta número {n} sobre o tema {n * 7919} do edital", {x: f"resposta {x} {n * 31}" for x in "ABCDE"})
              for i, n in enumerate(textos, 1)]
        self.db.importar_caderno(Caderno("fgv:x", f"http://x/{cargo}{tipo}.pdf", "0" * 64, cargo, tipo=tipo, n_questoes_esperado=20,
                                         gabarito_situacao="definitivo"), qs, {q.numero: GabaritoItem(letra) for q in qs})
        self.db.con.execute("UPDATE caderno SET coletado_em = datetime('now', ?) WHERE url_prova=?",
                            (f"-{horas_atras} hours", f"http://x/{cargo}{tipo}.pdf"))
        self.db.con.commit()

    def tipos(self):
        return [r[0] for r in self.db.con.execute("SELECT tipo FROM caderno ORDER BY tipo")]

    def test_resposta_velha_que_contradiz_sai_e_a_questao_e_liberada(self):
        self.imp("4", "B", horas_atras=500)         # gabarito de outro cargo, lido por uma versão antiga
        self.imp("1", "A")
        self.assertEqual(self.db.tirar_leituras_velhas(), 1)
        self.assertEqual(self.tipos(), ["1"])
        self.assertEqual({tuple(r) for r in self.db.con.execute("SELECT alt_correta_ordem, qa_status FROM questao")}, {(0, "ok")})
        self.assertEqual(self.db.tirar_leituras_velhas(), 0)

    def test_tipos_que_concordam_ou_da_mesma_coleta_ficam(self):
        self.imp("4", "A", horas_atras=500)
        self.imp("1", "A")
        self.assertEqual(self.db.tirar_leituras_velhas(), 0)
        self.imp("2", "B")                           # diverge, mas é da mesma coleta: é caso para a revisão, não para apagar
        self.db.con.execute("DELETE FROM aplicacao WHERE caderno_id IN (SELECT id FROM caderno WHERE tipo='4')")
        self.assertEqual(self.db.tirar_leituras_velhas(), 0)

    def test_outra_prova_do_mesmo_cargo_e_o_que_voce_conferiu_ficam(self):
        self.imp("3", "B", textos=range(101, 121), horas_atras=500)      # nenhuma questão em comum: é outra prova
        self.imp("1", "A")
        self.assertEqual(self.db.tirar_leituras_velhas(), 0)
        self.imp("4", "B", horas_atras=500)
        q = self.db.con.execute("SELECT a.questao_id FROM aplicacao a JOIN caderno k ON k.id=a.caderno_id WHERE k.tipo='4'").fetchone()[0]
        self.db.con.execute("INSERT INTO conferencia (questao_id, estado) VALUES (?, 'certa')", (q,))
        self.assertEqual(self.db.tirar_leituras_velhas(), 0)


class TestPaginaParada(ComBanco):
    def docs(self, dias):
        return [Documento("prova_objetiva", "http://x/p.pdf", "P", "A", data=date.today() - timedelta(days=dias))]

    def test_so_prova_antiga_sem_falha_de_rede_fica_parada(self):
        self.assertTrue(busca._parado(self.db, "fgv:x", self.docs(800)))
        self.assertFalse(busca._parado(self.db, "fgv:x", self.docs(100)))
        self.assertFalse(busca._parado(self.db, "fgv:x", [Documento("prova_objetiva", "u", "P", "A")]))
        self.db.anotar_coleta("fgv:x", "A", "objetiva", "temporaria")
        self.assertFalse(busca._parado(self.db, "fgv:x", self.docs(800)))

    def test_pagina_parada_volta_a_ser_aberta_depois_do_prazo(self):
        class Fgv:
            id = "fgv"
        busca._anotar(self.db, "fgv:x", {2020}, None, self.docs(800), "parado", Fgv)
        self.assertEqual(busca.paginas_dispensadas(self.db, Fgv, {2020}, None), {"x": "parado"})
        self.db.con.execute("UPDATE coleta_vista SET em = datetime('now', '-8 days')")
        self.assertEqual(busca.paginas_dispensadas(self.db, Fgv, {2020}, None), {})


class TestSegundaPassada(ComBanco):
    def vezes(self, diverge, trocado_depois):
        chamadas = []

        def falsa(adapter, ref, *_, **__):
            chamadas.append(ref.slug)
            return ResumoConcurso("fgv", ref.slug, "X", "coletado")
        ref = mock.Mock(slug="x", nome="X")
        adapter = mock.Mock(id="fgv", versao_leitura=0)
        fila = [(adapter, ref, "", [], (None, "1/1"))]
        with mock.patch.object(busca, "_o_que_falta", lambda *_: ([], fila)), mock.patch.object(busca, "coletar_e_resumir", falsa), \
                mock.patch.object(busca, "gabarito_trocado", side_effect=[True, trocado_depois, False]), \
                mock.patch.object(busca, "_gabarito_diverge", lambda *_: diverge), mock.patch.object(busca, "_falta", lambda *_: False):
            busca.coletar_achados([(adapter, [], [])], self.db, self.tmp.name, {2020}, log=lambda *_: None)
        return len(chamadas)

    def test_so_rele_se_ainda_ha_divergencia(self):
        self.assertEqual(self.vezes(False, False), 1)
        self.assertEqual(self.vezes(True, False), 2)
        self.assertEqual(self.vezes(False, True), 2)

    def test_mais_demorados(self):
        r = [ResumoConcurso("fgv", s, s, "coletado", segundos=t) for s, t in (("a", 3), ("b", 50), ("c", 200))]
        self.assertEqual(mais_demorados(r), [("fgv:c", 200), ("fgv:b", 50)])


class TestVinculoFgv(unittest.TestCase):
    def test_codigo_colado_ao_nome_e_jornada(self):        # SEMAD Manaus 2022
        t = "\n".join([secao("AS-Assistente em Administração (30 H/S) – Tipo 1", "ABCDE" * 4),
                       secao("AS-Assistente em Administração (40 H/S) – Tipo 1", "BCDEA" * 4),
                       secao("AS-Técnico em Enfermagem – Tipo 1", "EDCBA" * 4)])
        v = vincular_gabarito(t, "1", "as-tecnico em enfermagemnm205", "AS-TÉCNICO EM ENFERMAGEM\nTIPO 1")
        self.assertEqual((v.respostas[1].letra, v.confianca), ("E", "alta"))
        v = vincular_gabarito(t, "1", "as-assistente em administracao 40 hnm301", "AS-ASSISTENTE EM ADMINISTRAÇÃO\n(40 H)\nTIPO 1")
        self.assertEqual((v.respostas[1].letra, len(v.respostas)), ("B", 20))
        v = vincular_gabarito(t, "1", "as-assistente em administracao", "AS-ASSISTENTE EM ADMINISTRAÇÃO\nTIPO 1")
        self.assertIsNone(v.respostas)                      # não se sabe qual das duas: não chuta

    def test_titulos_que_so_diferem_numa_palavra(self):     # TJ-RN 2023
        nome = "Analista Judiciário - Apoio Especializado - Tecnologia de Informação - Análise de"
        t = "\n".join([secao(f"{nome} Suporte – Tipo 1", "ABCDE" * 4), secao(f"{nome} Sistemas – Tipo 1", "ABCDE" * 3 + "EDCBA")])
        capa = "ANALISTA JUDICIÁRIO - APOIO \nESPECIALIZADO - ESPECIALIDADE - \nTECNOLOGIA DE INFORMAÇÃO - ANÁLISE DE \nSISTEMAS \nTIPO 1"
        v = vincular_gabarito(t, "1", "Analista Judiciário - Tecnologia de Informação – Análise de Sistemas", capa)
        self.assertEqual((len(v.respostas), v.respostas[16].letra), (20, "E"))

    def test_especialidades_listadas_na_capa(self):         # HUEM 2025
        def gab(uma):
            return "\n".join([secao("Urologia - Pré-Requisito – Tipo 1", "ABCDE" * 4), secao("Mastologia - Pré-Requisito – Tipo 1", uma),
                              secao("Neurologia - Acesso Direto – Tipo 1", "EDCBA" * 8)])
        capa = "PROCESSO SELETIVO\nCIRURGIA GERAL\n(CIRURGIA DO TRAUMA; UROLOGIA; MASTOLOGIA)\nTIPO 1\nAlém deste caderno contendo 20 (vinte) questões"
        v = vincular_gabarito(gab("ABCDE" * 4), "1", "Cirurgia Geral", capa)
        self.assertEqual((len(v.respostas), v.confianca), (20, "media"))
        self.assertIsNone(vincular_gabarito(gab("BBCDE" * 4), "1", "Cirurgia Geral", capa).respostas)     # respostas diferentes

    def test_numero_de_discursivas_nao_e_o_da_prova(self):  # TCE-PA 2024
        self.assertIsNone(questoes_da_capa("deste caderno contendo 5 (cinco) questões \ndiscursivas você receberá"))
        self.assertEqual(questoes_da_capa("deste caderno contendo 70 (setenta) questões objetivas"), 70)


class TestGabaritoPorNivel(unittest.TestCase):
    def donos(self, cargos):
        def arq(desc, nome):
            return {"nomeArquivo": nome, "descricaoArquivo": desc, "tipoExtensaoArquivo": "pdf"}
        gabs = [arq(f"GABARITO DEFINITIVO - CONHECIMENTOS BÁSICOS PARA {x}", f"GB{i}.PDF") for i, x in
                enumerate(("TODOS OS CARGOS DE NÍVEL SUPERIOR", "O CARGO DE NÍVEL MÉDIO"))]
        for i in range(1, len(cargos) + 1):
            gabs += [arq(f"PROVA OBJETIVA - CARGO {i}", f"P{i}.PDF"), arq(f"GABARITO DEFINITIVO - CONHECIMENTOS ESPECÍFICOS - CARGO {i}", f"GE{i}.PDF")]
        docs = documentos_do_evento({"eventoURL": "X", "arquivosGabarito": gabs,
                                     "eventoCargos": [{"area": f"Cargo {i}: {c}"} for i, c in enumerate(cargos, 1)]})
        return {d.url.rsplit("/", 1)[-1]: len(d.donos) for d in docs if d.tipo_doc == "gabarito_def" and "GB" in d.url}

    def test_so_quando_a_funcao_separa_os_niveis(self):        # DEPEN 2020
        self.assertEqual(self.donos(["Especialista - Enfermagem", "Especialista - Psicologia", "Especialista - Serviço Social", "Agente"]),
                         {"GB0.PDF": 3, "GB1.PDF": 1})
        self.assertEqual(self.donos(["Especialista - Enfermagem", "Analista", "Técnico", "Agente"]), {"GB0.PDF": 0, "GB1.PDF": 0})


class TestCurarGabaritos(ComBanco):
    def test_resposta_guardada_de_leitura_que_nao_existe_mais(self):
        qs = [QuestaoLida(1, "Pergunta sobre o tema do edital do concurso", {x: f"resposta {x}" for x in "ABCDE"})]
        self.db.importar_caderno(Caderno("fgv:x", "http://x/1.pdf", "0" * 64, "A", tipo="1"), qs, {1: GabaritoItem("C")})
        self.db.con.execute("UPDATE questao SET alt_correta_ordem=0, qa_motivo='gabarito', qa_status='revisar'")
        self.assertEqual(self.db.curar_gabaritos(), 1)
        ordem, texto, status = self.db.con.execute("SELECT alt_correta_ordem, alt_correta_texto, qa_status FROM questao").fetchone()
        self.assertEqual((ordem, texto, status), (2, "resposta C", "ok"))
        self.assertEqual(json.loads(self.db.con.execute("SELECT qa_alertas FROM caderno").fetchone()[0]), [])


class TestDefinitivoPeloArquivo(unittest.TestCase):
    """TC-DF, PC-DF e CAESB 2024: o título do definitivo mudou e só o nome do arquivo ainda liga os dois."""
    BASE = "https://cdn.cebraspe.org.br/concursos/x/arquivos/"

    def doc(self, tipo, arquivo, cargo=None):
        d = Documento(tipo_doc=tipo, url=self.BASE + arquivo, rotulo=arquivo, cargo=cargo)
        d.donos = set()
        return d

    def test_mesmo_codigo_liga_e_ambiguo_nao(self):
        p1 = self.doc("prova_objetiva", "012_TCDF_AUDITOR_CG1_01.PDF", "A")
        p2 = self.doc("prova_objetiva", "012_TCDF_AUDITOR_CE2_01.PDF", "B")
        g1 = self.doc("gabarito_def", "GAB_DEFINITIVO_012_TCDF_AUDITOR_CG1_01.PDF")
        _definitivo_pelo_arquivo([p1, p2], [g1])
        self.assertEqual(len(g1.donos), 1)
        a, b = (self.doc("gabarito_def", "GAB_DEFINITIVO_012_TCDF_AUDITOR_CE2_01.PDF") for _ in range(2))
        _definitivo_pelo_arquivo([p1, p2], [a, b])          # dois definitivos com o mesmo nome: não escolhe
        self.assertEqual((a.donos, b.donos), (set(), set()))

    def test_nome_sem_codigo_nao_serve(self):
        self.assertIsNone(_nome_do_caderno(self.BASE + "GABARITO.PDF"))
        self.assertEqual(_nome_do_caderno(self.BASE + "012_TCDF_AUDITOR_CG1_01_COM_JUSTIFICATIVA.PDF"), "012_TCDF_AUDITOR_CG1_01")


if __name__ == "__main__":
    unittest.main()
