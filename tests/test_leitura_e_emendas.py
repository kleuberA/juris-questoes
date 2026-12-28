"""Rodada de 2026-12-28 (2ª): artigo da Constituição dentro da emenda, emenda citada procura na Constituição e alternativas iguais."""
import sqlite3
import unittest

from provas.enrich import alinhamento, leis, mapa, reranker
from tests.test_rodada_e_leituras import ComBanco

EMENDA = """<p>Art. 1º A Constituição Federal passa a vigorar com as seguintes alterações:</p>
<p>“Art. 156-A. Lei complementar instituirá imposto sobre bens e serviços.”</p>
<p>Art. 156-B. Os Estados exercerão as competências por meio do Comitê Gestor:</p><p>I - editar regulamento único;</p>
<p>Art. 158. Pertencem aos Municípios:</p>
<p>Art. 2º O Ato das Disposições Constitucionais Transitórias passa a vigorar assim:</p>
<p>Art. 3º Esta Emenda entra em vigor na data de sua publicação.</p>"""


class TestEmenda(unittest.TestCase):
    def test_artigo_da_constituicao_nao_e_da_emenda(self):
        self.assertEqual(list(dict.fromkeys(u.artigo for u in leis.dividir(EMENDA, "ec:132:2023"))), ["1", "2", "3"])
        self.assertFalse([u for u in leis.dividir(EMENDA, "ec:132:2023") if "regulamento único" in u.texto])

    def test_lei_comum_continua_com_artigo_de_letra(self):
        html = "<p>Art. 1º Um.</p><p>Art. 1º-A. Outro.</p><p>Art. 3º Terceiro.</p>"
        self.assertEqual([u.artigo for u in leis.dividir(html, "lei:9999:2000")], ["1", "1-A", "3"])

    def test_quem_cita_a_emenda_procura_na_constituicao(self):
        con = sqlite3.connect(":memory:")
        con.executescript("""CREATE TABLE alternativa (questao_id, ordem, texto); CREATE TABLE questao (id, enunciado, alt_correta_ordem);
            CREATE TABLE questao_norma (questao_id, norma_id);
            INSERT INTO questao_norma VALUES ('a', 'ec:132:2023'), ('b', 'lei:8112:1990');""")
        self.assertEqual(alinhamento._carregar(con)[1], {"a": {"ec:132:2023", "cf:1988"}, "b": {"lei:8112:1990"}})

    def test_emenda_so_na_alternativa_errada_nao_confirma_a_constituicao(self):
        con = sqlite3.connect(":memory:")
        con.executescript("""CREATE TABLE norma_dispositivo (norma_id, artigo); CREATE TABLE questao_dispositivo (questao_id, norma_id, artigo, papel);
            CREATE TABLE questao_norma_papel (questao_id, norma_id, papel);
            INSERT INTO norma_dispositivo VALUES ('cf:1988', '40');
            INSERT INTO questao_norma_papel VALUES ('a', 'ec:103:2019', 'distrator'), ('b', 'ec:103:2019', 'enunciado');""")
        linhas = {(q, "cf:1988", "40"): ("inferido_rerank", "ok", 0.9, 0) for q in "ab"}
        self.assertEqual(mapa.duvidas(con, linhas), {("a", "cf:1988", "40"): "lei_so_na_errada"})


class TestLimiar(unittest.TestCase):
    def test_a_media_boa_nao_esconde_a_faixa_ruim(self):
        certos = [(0.90 + i / 10000, True) for i in range(400)]
        ruins = [(0.80 + i / 1000, i % 5 != 0) for i in range(40)]        # 80% nos 40 de baixo; a média de todos dá 98%
        self.assertGreater(sum(c for _, c in certos + ruins) / 440, reranker.META)
        self.assertGreater(reranker.limiar(ruins + certos)["limiar"], 0.81)
        self.assertEqual(reranker.limiar(certos)["limiar"], 0.9)


class TestAlternativasIguais(ComBanco):
    def test_duas_alternativas_iguais_vao_para_revisao(self):
        self.gravar()
        con = self.db.con
        a = con.execute("SELECT questao_id FROM aplicacao ORDER BY numero LIMIT 1").fetchone()[0]
        con.execute("UPDATE questao SET qa_status='ok', qa_motivo=''")
        con.execute("UPDATE alternativa SET texto=CASE ordem WHEN 0 THEN 'João consome só o bem .' ELSE 'joão consome só o bem . ' END WHERE questao_id=? AND ordem < 2", (a,))
        self.assertEqual(self.db.marcar_defeitos_soltos(), 1)
        self.assertEqual(tuple(con.execute("SELECT qa_status, qa_motivo FROM questao WHERE id=?", (a,)).fetchone()), ("revisar", "alternativas"))
        self.assertEqual(self.db.marcar_defeitos_soltos(), 0)


if __name__ == "__main__":
    unittest.main()
