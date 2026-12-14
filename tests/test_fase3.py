import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from provas.core import dedupe
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.legado import semear_cache
from provas.pipeline import destino_pdf

ENUN = ("Em 2019 a empresa Alfa celebrou contrato de prestação de serviços com a empresa Beta, "
        "prevendo multa de dez por cento sobre o valor total em caso de rescisão imotivada. "
        "Considerando a legislação aplicável, assinale a afirmativa correta sobre a cláusula penal.")
ALTS = ["A multa é válida e proporcional ao valor do contrato.",
        "A multa é nula porque excede o limite legal permitido.",
        "A multa só vale se houver prova de prejuízo efetivo.",
        "A multa deve ser reduzida equitativamente pelo juiz.",
        "A multa depende de homologação judicial prévia."]


def q(n, enun=ENUN, alts=ALTS):
    return QuestaoLida(n, enun, dict(zip("ABCDE", alts)))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Banco(Path(self.tmp.name) / "t.db")
        self.db.upsert_banca("fgv", "FGV")
        self.db.upsert_concurso(Concurso("fgv:x", "fgv", "x", "X", "http://x"))

    def tearDown(self):
        self.db.fechar()
        self.tmp.cleanup()

    def imp(self, tipo, questoes, gab, cargo="Contador"):
        return self.db.importar_caderno(
            Caderno("fgv:x", "u", "sha", cargo=cargo, tipo=tipo), questoes, gab)

    def n(self, sql):
        return self.db.con.execute(sql).fetchone()[0]


class TestSimilaridade(unittest.TestCase):
    def test_extracao_ruidosa_casa_mas_numero_diferente_nao(self):
        a = dedupe.texto_norm(ENUN, None, ALTS)
        ruido = dedupe.texto_norm(ENUN.replace("afirmativa", "afirma tiva"), None, ALTS)
        outro_valor = dedupe.texto_norm(ENUN.replace("dez por cento", "vinte por cento")
                                        .replace("2019", "2020"), None, ALTS)
        self.assertTrue(dedupe.parecidas(a, ruido))
        self.assertFalse(dedupe.parecidas(a, outro_valor))

    def test_mapear_alternativas_embaralhadas_e_vazia(self):
        guardadas = list(ALTS)
        novas = dict(zip("ABCDE", [ALTS[3], ALTS[0], "", ALTS[4], ALTS[1]]))
        mapa = dedupe.mapear_alternativas(novas, guardadas)
        self.assertEqual(mapa, {"A": 3, "B": 0, "C": 2, "D": 4, "E": 1})

    def test_alternativas_que_nao_se_parecem_nao_mapeiam(self):
        novas = dict(zip("ABCDE", ["x1", "y2", "z3", "w4", "k5"]))
        self.assertIsNone(dedupe.mapear_alternativas(novas, ALTS))


class TestFusao(Base):
    def test_quase_duplicata_vira_a_mesma_questao_com_letra_certa(self):
        self.imp("1", [q(1)], {1: GabaritoItem("D")})   # correta: ALTS[3]
        # tipo 2: enunciado com ruído e alternativas embaralhadas (a correta agora é a letra B)
        emb = [ALTS[0], ALTS[3], ALTS[1], ALTS[2], ALTS[4]]
        r = self.imp("2", [q(1, ENUN.replace("contrato de prestação", "contrato de presta ção"), emb)],
                     {1: GabaritoItem("B")})
        self.assertEqual((r.novas, r.fundidas), (0, 1))
        self.assertTrue(r.ok, r.alertas)
        self.assertEqual(self.n("SELECT COUNT(*) FROM questao"), 1)
        self.assertEqual(self.n("SELECT COUNT(*) FROM questao_alias"), 2)

    def test_gabarito_divergente_apos_fusao_e_detectado(self):
        self.imp("1", [q(1)], {1: GabaritoItem("D")})
        r = self.imp("2", [q(1, ENUN + " ", ALTS)], {1: GabaritoItem("A")})   # mesma ordem, outra letra
        self.assertTrue(any("diverge" in a for a in r.alertas))

    def test_numeros_diferentes_nao_fundem(self):
        self.imp("1", [q(1)], {1: GabaritoItem("A")})
        r = self.imp("2", [q(1, ENUN.replace("2019", "2020"))], {1: GabaritoItem("A")})
        self.assertEqual((r.novas, r.fundidas), (1, 0))

    def test_leitura_melhor_substitui_a_defeituosa(self):
        defeituosa = ALTS[:2] + [""] + ALTS[3:]
        r1 = self.imp("1", [q(1, alts=defeituosa)], {1: GabaritoItem("D")})
        self.assertEqual(r1.status, "revisar")
        qid = self.n("SELECT id FROM questao")
        r2 = self.imp("2", [q(1)], {1: GabaritoItem("D")})
        self.assertEqual((r2.fundidas, r2.status), (1, "ok"))
        self.assertEqual(self.db.con.execute("SELECT texto FROM alternativa WHERE questao_id=? AND ordem=2",
                                             (qid,)).fetchone()[0].startswith("A multa"), True)
        self.assertEqual(self.n("SELECT qa_status FROM questao"), "ok")
        # a verificação cruzada limpa o alerta que o tipo 1 ficou com
        self.db.verificar_cruzado("fgv:x")
        self.assertEqual(self.n("SELECT COUNT(*) FROM caderno WHERE qa_status != 'ok'"), 0)

    def test_reimportar_com_fusao_e_idempotente(self):
        self.imp("1", [q(1)], {1: GabaritoItem("D")})
        ruido = [q(1, ENUN.replace("afirmativa", "afirma tiva"))]
        for _ in range(2):
            self.imp("2", ruido, {1: GabaritoItem("D")})
        self.assertEqual((self.n("SELECT COUNT(*) FROM questao"), self.n("SELECT COUNT(*) FROM aplicacao")), (1, 2))

    def test_imagem_so_casa_por_hash_exato(self):
        a, b = q(1), q(1, ENUN + " ")
        a.imagens_sha, b.imagens_sha = ["aaaa"], ["bbbb"]
        self.imp("1", [a], {1: GabaritoItem("A")})
        r = self.imp("2", [b], {1: GabaritoItem("A")})
        self.assertEqual(r.novas, 1)


class TestCruzada(Base):
    def test_aponta_questoes_que_so_um_tipo_tem(self):
        outra = q(2, "Pergunta totalmente diferente sobre direito tributário e imunidade recíproca "
                     "dos entes federados em 2021", ["um", "dois", "tres", "quatro"])
        self.imp("1", [q(1), outra], {1: GabaritoItem("A"), 2: GabaritoItem("A")})
        self.imp("2", [q(1), q(2, "Texto sem relação nenhuma com o outro caderno, outro assunto, 77",
                              ["a1", "b2", "c3", "d4"])], {1: GabaritoItem("A"), 2: GabaritoItem("A")})
        resumo = self.db.verificar_cruzado("fgv:x")
        self.assertEqual(resumo[0]["comuns"], 1)
        self.assertEqual(resumo[0]["divergentes"], {"1": 1, "2": 1})
        alertas = json.loads(self.db.con.execute("SELECT qa_alertas FROM caderno WHERE tipo='1'").fetchone()[0])
        self.assertTrue(any(a.startswith("[cruzada]") for a in alertas))
        # idempotente: rodar de novo não duplica alertas
        self.db.verificar_cruzado("fgv:x")
        alertas2 = json.loads(self.db.con.execute("SELECT qa_alertas FROM caderno WHERE tipo='1'").fetchone()[0])
        self.assertEqual(len(alertas), len(alertas2))

    def test_tipos_iguais_sem_alerta(self):
        self.imp("1", [q(1)], {1: GabaritoItem("A")})
        self.imp("2", [q(1)], {1: GabaritoItem("A")})
        self.db.verificar_cruzado()
        self.assertEqual(self.n("SELECT COUNT(*) FROM caderno WHERE qa_status != 'ok'"), 0)


class TestMigracao(unittest.TestCase):
    def test_v1_para_v2_preserva_dados(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "v1.db"
            b = Banco(caminho)           # cria v2 e regride para v1 para simular um banco antigo
            b.upsert_banca("fgv", "FGV")
            b.upsert_concurso(Concurso("fgv:x", "fgv", "x", "X", "u"))
            b.importar_caderno(Caderno("fgv:x", "u", "s", cargo="C", tipo="1"), [q(1)], {1: GabaritoItem("D")})
            c = b.con
            antes = c.execute("SELECT alt_correta_ordem FROM questao").fetchone()[0]
            c.execute("DROP TABLE questao_alias")
            for col in ("alt_correta_ordem", "texto_norm", "qa_motivo"):
                c.execute(f"ALTER TABLE questao DROP COLUMN {col}")
            c.execute("PRAGMA user_version = 1")
            c.commit()
            b.fechar()
            novo = Banco(caminho)
            linha = novo.con.execute("SELECT alt_correta_ordem, texto_norm FROM questao").fetchone()
            self.assertEqual(novo.con.execute("PRAGMA user_version").fetchone()[0], 3)   # v1 -> v2 -> v3
            self.assertIn("gabarito_vinculo", {r[1] for r in novo.con.execute("PRAGMA table_info(caderno)")})
            self.assertEqual(linha["alt_correta_ordem"], antes)
            self.assertTrue(linha["texto_norm"])
            self.assertEqual(novo.con.execute("SELECT COUNT(*) FROM questao_alias").fetchone()[0], 1)
            novo.fechar()


class TestLegado(unittest.TestCase):
    def test_semeia_cache_com_o_mesmo_nome_do_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz, data = Path(tmp) / "proj", Path(tmp) / "data"
            pasta = raiz / "fgv_dados" / "abc23_tipo_1"
            pasta.mkdir(parents=True)
            (pasta / "prova.pdf").write_bytes(b"%PDF-p")
            (pasta / "edital.pdf").write_bytes(b"%PDF-e")
            meta = {"prova_objetiva": {"url_oficial": "http://h/a/prova-tipo-1.pdf"},
                    "gabarito_definitivo": {"url_oficial": "http://h/a/edital-gab.pdf"}}
            (raiz / "fgv_dados" / "abc23_tipo_1_links.json").write_text(json.dumps(meta), encoding="utf-8")
            oab = raiz / "oab_dados" / "99_Exame"
            (oab / "pdfs").mkdir(parents=True)
            (oab / "pdfs" / "x.pdf").write_bytes(b"%PDF-o")
            (oab / "indice.json").write_text(json.dumps([{"url": "http://o/c.pdf", "arquivo": "x.pdf"}]),
                                             encoding="utf-8")
            achados = semear_cache(raiz, data)
            self.assertEqual(sorted(achados), [("fgv", "abc23", 2), ("oab", "99", 1)])
            self.assertEqual(destino_pdf(data / "raw/fgv/abc23/pdfs", "http://h/a/prova-tipo-1.pdf").read_bytes(), b"%PDF-p")
            self.assertEqual(destino_pdf(data / "raw/fgv/abc23/pdfs", "http://h/a/edital-gab.pdf").read_bytes(), b"%PDF-e")
            self.assertEqual(semear_cache(raiz, data)[0][2], 0)     # segunda vez: nada a copiar


if __name__ == "__main__":
    unittest.main()


class TestDefinitivoSubstituiPreliminar(unittest.TestCase):
    """O gabarito definitivo corrige respostas após recursos: não é "divergência" com o preliminar."""

    def _importar(self, db, cargo, letra, situacao):
        from datetime import date
        from provas.core.models import Caderno, GabaritoItem, QuestaoLida
        q = QuestaoLida(1, "Qual é a capital do Brasil e por que ela foi escolhida?",
                        {"A": "São Paulo", "B": "Rio", "C": "Brasília", "D": "Salvador"})
        cad = Caderno("fgv:x", f"http://x/{cargo}.pdf", "0" * 64, cargo, data_aplicacao=date(2026, 1, 1),
                      gabarito_situacao=situacao)
        return db.importar_caderno(cad, [q], {1: GabaritoItem(letra)})

    def setUp(self):
        import tempfile
        from pathlib import Path
        from provas.core.db import Banco
        from provas.core.models import Concurso
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Banco(Path(self.tmp.name) / "p.db")
        self.db.upsert_banca("fgv", "FGV")
        self.db.upsert_concurso(Concurso("fgv:x", "fgv", "x", "X", "http://x"))

    def tearDown(self):
        self.db.fechar()
        self.tmp.cleanup()

    def test_definitivo_substitui_resposta_vinda_do_preliminar(self):
        self._importar(self.db, "A", "B", "preliminar")
        rel = self._importar(self.db, "A", "C", "definitivo")       # mesmo caderno, resposta corrigida
        self.assertEqual(rel.status, "ok")
        self.assertEqual(self.db.con.execute("SELECT alt_correta_texto FROM questao").fetchone()[0], "Brasília")

    def test_cargo_novo_definitivo_tambem_nao_acusa(self):
        self._importar(self.db, "A", "B", "preliminar")
        self._importar(self.db, "B", "C", "definitivo")
        self.assertEqual(self.db.con.execute("SELECT alt_correta_texto FROM questao").fetchone()[0], "Brasília")

    def test_dois_definitivos_que_discordam_ainda_alertam(self):
        self._importar(self.db, "A", "C", "definitivo")
        rel = self._importar(self.db, "B", "B", "definitivo")
        self.assertEqual(rel.status, "revisar")
        self.assertTrue(any("diverge" in a for a in rel.alertas))

    def test_preliminar_contra_definitivo_alerta(self):
        self._importar(self.db, "A", "C", "definitivo")
        rel = self._importar(self.db, "B", "B", "preliminar")
        self.assertEqual(rel.status, "revisar")


class TestCuraDoMotivoGabarito(TestDefinitivoSubstituiPreliminar):
    """O motivo 'gabarito' nasce de leituras antigas; sai sozinho quando tudo hoje concorda."""

    def test_flag_velha_com_aplicacoes_consistentes_e_curada(self):
        self._importar(self.db, "A", "C", "definitivo")
        self._importar(self.db, "B", "C", "definitivo")
        self.db.con.execute("UPDATE questao SET qa_status='revisar', qa_motivo='gabarito'")
        self.db.verificar_cruzado()
        self.assertEqual(self.db.con.execute("SELECT qa_status, qa_motivo FROM questao").fetchone()[:], ("ok", ""))

    def test_conflito_real_nao_e_curado(self):
        self._importar(self.db, "A", "C", "definitivo")
        self._importar(self.db, "B", "B", "definitivo")       # discorda de A: a questão fica marcada
        self.db.verificar_cruzado()
        self.assertEqual(self.db.con.execute("SELECT qa_status FROM questao").fetchone()[0], "revisar")

    def test_alerta_do_caderno_sai_junto(self):
        self._importar(self.db, "A", "C", "definitivo")
        self._importar(self.db, "B", "B", "definitivo")
        self._importar(self.db, "B", "C", "definitivo")       # B reimportado, agora concorda
        self.db.con.execute("UPDATE questao SET qa_status='revisar', qa_motivo='gabarito'")
        self.db.verificar_cruzado()
        self.assertEqual(self.db.con.execute("SELECT COUNT(*) FROM caderno WHERE qa_status!='ok'").fetchone()[0], 0)


class TestLimparOrfas(TestDefinitivoSubstituiPreliminar):
    def test_apaga_so_a_que_ninguem_usa_e_nao_mexe_na_removida(self):
        self._importar(self.db, "A", "C", "definitivo")
        usada = self.db.con.execute("SELECT id FROM questao").fetchone()[0]
        for qid, removida in (("orfa1", False), ("orfa2", True)):
            self.db.con.execute("INSERT INTO questao (id, enunciado, qa_status) VALUES (?, 'x', 'ok')", (qid,))
            self.db.con.execute("INSERT INTO alternativa VALUES (?, 0, 'a')", (qid,))
            self.db.con.execute("INSERT INTO questao_alias VALUES (?, ?)", (f"h-{qid}", qid))
            if removida:
                self.db.con.execute("INSERT INTO questao_removida (questao_id, motivo) VALUES (?, 'minha')", (qid,))
        self.assertEqual(self.db.limpar_orfas(), 1)
        ids = {r[0] for r in self.db.con.execute("SELECT id FROM questao")}
        self.assertEqual(ids, {usada, "orfa2"})
        self.assertEqual(self.db.con.execute("SELECT COUNT(*) FROM questao_alias WHERE questao_id='orfa1'").fetchone()[0], 0)


class TestEnunciadoQuaseVazio(TestDefinitivoSubstituiPreliminar):
    def test_marca_so_a_questao_e_nao_o_caderno(self):
        from datetime import date
        from provas.core.models import Caderno, GabaritoItem, QuestaoLida
        alts = {"A": "um", "B": "dois", "C": "três", "D": "quatro"}
        qs = [QuestaoLida(1, "1", alts), QuestaoLida(2, "Qual é o resultado da soma indicada a seguir?", alts)]
        cad = Caderno("fgv:x", "http://x/e.pdf", "0" * 64, "A", data_aplicacao=date(2026, 1, 1))
        rel = self.db.importar_caderno(cad, qs, {1: GabaritoItem("A"), 2: GabaritoItem("B")})
        self.assertEqual(rel.status, "ok")
        self.assertEqual(self.db.con.execute(
            "SELECT qa_motivo FROM questao WHERE enunciado='1'").fetchone()[0], "enunciado")
