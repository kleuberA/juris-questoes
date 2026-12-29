import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.enrich import alinhamento, normas
from provas.enrich.mapa import construir, desfazer_pela_metade, ou_tudo_ou_nada, ranking


def q(n, texto):
    return QuestaoLida(n, texto, {l: f"{texto} alternativa {l}" for l in "ABCDE"})


class TestMapa(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.caminho = Path(self.tmp.name) / "p.db"
        b = Banco(self.caminho)
        b.upsert_banca("fgv", "FGV")
        for cid, ano in (("fgv:a", 2025), ("fgv:b", 2026)):
            b.upsert_concurso(Concurso(cid, "fgv", cid[4:], cid, "u", ano=ano))
            b.importar_caderno(Caderno(cid, f"u-{cid}", "s", cargo="Delegado", tipo="1", data_aplicacao=date(ano, 3, 1),
                                       cargo_oficial="Delegado de Polícia Civil"),
                               [q(1, "furto qualificado"), q(2, f"questão própria de {cid}")],
                               {1: GabaritoItem("A"), 2: GabaritoItem("B")})
        ids = [r[0] for r in b.con.execute("SELECT id FROM questao ORDER BY enunciado")]
        b.fechar()
        self.furto, self.outras = ids[0], ids[1:]
        con = sqlite3.connect(self.caminho)
        con.executescript(normas.ESQUEMA + alinhamento.ESQUEMA)
        con.execute("INSERT INTO norma (id, nome) VALUES ('dl:2848:1940', 'Código Penal')")
        con.execute("""INSERT INTO questao_dispositivo (questao_id, seq, norma_id, artigo, parte, papel, origem,
                       confianca, status, trecho, versao) VALUES (?, 0, 'dl:2848:1940', '155', 'enunciado',
                       'enunciado', 'explicita', 1, 'ok', 'art. 155 do CP', 1)""", (self.furto,))
        con.execute("""INSERT INTO questao_artigo_inferido VALUES (?, 0, 'dl:2848:1940', '121', 'bm25', 3.2,
                       'revisar', 'Homicídio simples', 1, NULL)""", (self.outras[0],))
        con.execute("""INSERT INTO questao_artigo_inferido VALUES (?, 0, 'dl:2848:1940', '999', 'bm25', 1.0,
                       'revisar', '', 1, NULL)""", (self.furto,))      # tem citação: a inferência não entra
        con.commit()
        con.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_citado_conta_uma_vez_por_questao_e_inferido_so_com_revisar(self):
        contagem = construir(self.caminho)
        self.assertEqual(contagem, {"citado:ok": 1, "inferido_bm25:revisar": 1})
        so_ok = ranking(self.caminho)
        self.assertEqual([(r["artigo"], r["questoes"], r["concursos"]) for r in so_ok], [("155", 1, 2)])
        todos = ranking(self.caminho, incluir_revisar=True)
        self.assertEqual({r["artigo"] for r in todos}, {"155", "121"})

    def test_dois_metodos_no_mesmo_artigo_confirmam(self):
        con = sqlite3.connect(self.caminho)
        construir(self.caminho)             # cria as tabelas das outras etapas
        q1, q2 = self.outras
        with con:
            con.execute("DELETE FROM questao_artigo_inferido")
            con.executemany("INSERT INTO questao_artigo_inferido VALUES (?, 0, 'dl:2848:1940', '121', 'rerank', 0.4, 'revisar', '', 1, ?)", [(q1, 0.6), (q2, 0.2)])
            con.executemany("INSERT INTO questao_artigo_apoio VALUES (?, 'dl:2848:1940', '121', 5, 0.4)", [(q1,), (q2,)])
        contagem = construir(self.caminho)
        self.assertEqual((contagem.get("inferido_apoio:ok"), contagem.get("inferido_rerank:revisar")), (1, 1))      # o de 0,2 continua sugestão
        self.assertNotIn("inferido_apoio:ok", construir(self.caminho, com_copia=False))         # não ensina o reordenador
        with con:
            con.execute("INSERT INTO questao_artigo_copia VALUES (?, 'dl:2848:1940', '129', 'trocada', 9, 0.9, '')", (q1,))
        self.assertEqual(construir(self.caminho).get("inferido_apoio:ok"), 1)                   # a alternativa trocada não desmente o outro artigo
        with con:
            con.execute("UPDATE questao_artigo_copia SET de = 'resposta'")
        self.assertNotIn("inferido_apoio:ok", construir(self.caminho))
        con.close()

    def _mapa(self, q, **kw):
        construir(self.caminho, **kw)
        con = sqlite3.connect(self.caminho)
        try:
            return {(n, a): (f, s) for n, a, f, s in con.execute("SELECT norma_id, artigo, fonte, status FROM questao_artigo WHERE questao_id=?", (q,))}
        finally:
            con.close()

    def test_citacao_sem_lei_e_confirmada_por_quem_nao_olha_a_citacao(self):
        con = sqlite3.connect(self.caminho)
        cp, furto = "dl:2848:1940", (self.furto,)
        with con:
            con.execute("UPDATE questao_dispositivo SET status='revisar', origem='norma_do_enunciado'")
            con.execute("UPDATE questao_artigo_inferido SET metodo='rerank', artigo='155', certeza=0.4 WHERE questao_id=?", furto)
        self.assertEqual(self._mapa(self.furto), {(cp, "155"): ("citado", "revisar")})
        with con:
            con.execute("UPDATE questao_artigo_inferido SET certeza=0.6 WHERE questao_id=?", furto)
        self.assertEqual(self._mapa(self.furto), {(cp, "155"): ("citado", "ok")})
        self.assertEqual(self._mapa(self.furto, com_copia=False), {(cp, "155"): ("citado", "revisar")})      # não ensina o reordenador
        with con:           # a citação em dúvida não impede a cópia, que aponta outro artigo
            con.execute("UPDATE questao_artigo_inferido SET certeza=0.1 WHERE questao_id=?", furto)
            con.execute("INSERT INTO questao_artigo_copia VALUES (?, ?, '157', 'resposta', 9, 0.9, '')", (*furto, cp))
        self.assertEqual(self._mapa(self.furto)[cp, "157"], ("inferido_copia", "ok"))
        con.close()

    def test_apoio_com_lei_so_provavel(self):
        construir(self.caminho)
        con = sqlite3.connect(self.caminho)
        q1, cp = self.outras[1], "dl:2848:1940"
        with con:
            colunas = [r[1] for r in con.execute("PRAGMA table_info(questao_norma_candidata)")]
            valores = {"questao_id": q1, "norma_id": cp, "artigo": "121", "nota": 0.1, "certeza": 0.5}
            con.execute(f"INSERT INTO questao_norma_candidata ({', '.join(colunas)}) VALUES ({', '.join('?' * len(colunas))})",
                        [valores.get(c, 0) for c in colunas])
            con.execute("INSERT INTO questao_artigo_apoio VALUES (?, ?, '121', 5, 0.4)", (q1, cp))
        self.assertEqual(self._mapa(q1), {})            # lei improvável
        with con:
            con.execute("UPDATE questao_norma_candidata SET nota=0.3")
        self.assertEqual(self._mapa(q1), {(cp, "121"): ("inferido_apoio", "ok")})
        con.close()

    def test_lei_revogada_antes_da_prova_nao_confirma(self):
        construir(self.caminho)
        con = sqlite3.connect(self.caminho)
        q1 = self.outras[0]
        with con:
            con.execute("DELETE FROM questao_artigo_inferido")
            con.executemany("INSERT INTO questao_artigo_copia VALUES (?, ?, '20', 'item', 9, 0.9, '')", [(q1, "lei:5869:1973"), (q1, "lei:13105:2015")])
        mapa = self._mapa(q1)
        self.assertEqual((mapa["lei:5869:1973", "20"][1], mapa["lei:13105:2015", "20"][1]), ("revisar", "ok"))
        self.assertEqual(con.execute("SELECT motivo FROM questao_artigo_duvida").fetchall(), [("lei_fora_do_tempo",)])
        con.close()

    def _artigos(self):
        con = sqlite3.connect(self.caminho)
        try:
            sobra = con.execute("SELECT name FROM sqlite_master WHERE name LIKE 'antes_%'").fetchall()
            return sobra, [con.execute(f"SELECT * FROM {t} ORDER BY 1, 2, 3").fetchall() for t in ("questao_artigo", "questao_artigo_inferido")]
        finally:
            con.close()

    def _apagar(self):
        con = sqlite3.connect(self.caminho)
        with con:
            con.execute("DELETE FROM questao_artigo")
            con.execute("DELETE FROM questao_artigo_inferido")
        con.close()

    def test_etapa_que_para_no_meio_nao_perde_artigo(self):
        construir(self.caminho)
        antes = self._artigos()
        with self.assertRaises(MemoryError), ou_tudo_ou_nada(self.caminho):
            self._apagar()
            raise MemoryError
        self.assertEqual(self._artigos(), antes)
        etapa = ou_tudo_ou_nada(self.caminho)       # o computador desligou: ninguém desfez
        etapa.__enter__()
        self._apagar()
        self.assertTrue(desfazer_pela_metade(self.caminho))
        self.assertEqual(self._artigos(), antes)
        self.assertFalse(desfazer_pela_metade(self.caminho))
        etapa.__exit__(None, None, None)

    def test_etapa_que_termina_fica_com_o_resultado_novo(self):
        construir(self.caminho)
        with ou_tudo_ou_nada(self.caminho):
            self._apagar()
        self.assertEqual(self._artigos(), ([], [[], []]))

    def test_filtros_de_ano_e_cargo_oficial(self):
        construir(self.caminho)
        self.assertEqual(ranking(self.caminho, anos={2026}, cargo="polícia civil")[0]["concursos"], 1)
        self.assertEqual(ranking(self.caminho, cargo="juiz"), [])

    def test_mapa_por_lei_conta_quem_nao_tem_artigo(self):
        """Lei citada no enunciado conta (ok); só numa alternativa errada fica revisar; a lei provável medida
        entra para quem não tem lei `ok`; "não cobra artigo de lei" tira a questão."""
        from provas import revisao
        from provas.enrich import lei_provavel
        con = sqlite3.connect(self.caminho)
        con.executescript(lei_provavel.ESQUEMA + revisao.ESQUEMA)
        con.execute("INSERT INTO norma (id, nome) VALUES ('lei:8112:1990', 'Lei 8.112')")
        a, c = self.outras
        con.executemany("INSERT INTO questao_norma_papel VALUES (?,?,?)",
                        [(a, "lei:8112:1990", "enunciado"), (c, "lei:9784:1999", "distrator")])
        con.execute("INSERT INTO questao_norma_inferida VALUES (?, 'lei:8112:1990', 0.5, 1.0, ?, 'ok', 1, 'votos', NULL)", (c, a))
        con.commit()
        con.close()
        construir(self.caminho)
        leis = {(r["norma_id"], r["questoes"]) for r in ranking(self.caminho, por="norma")}
        self.assertEqual(leis, {("dl:2848:1940", 1), ("lei:8112:1990", 2)})       # a (citada) + c (inferida)
        con = sqlite3.connect(self.caminho)
        fontes = set(con.execute("SELECT questao_id, norma_id, fonte || ':' || status FROM questao_lei WHERE questao_id IN (?, ?)",
                                 (a, c)))
        self.assertEqual(fontes, {(a, "lei:8112:1990", "citada:ok"), (a, "dl:2848:1940", "artigo:revisar"),
                                  (c, "lei:9784:1999", "citada:revisar"), (c, "lei:8112:1990", "inferida:ok")})
        con.execute("INSERT INTO questao_artigo_revisao (questao_id, norma_id, artigo, decisao) VALUES (?, '', '', 'sem_artigo')", (c,))
        con.commit()
        con.close()
        construir(self.caminho)
        self.assertEqual({(r["norma_id"], r["questoes"]) for r in ranking(self.caminho, por="norma")},
                         {("dl:2848:1940", 1), ("lei:8112:1990", 1)})

    def test_artigo_alterado_depois_da_prova(self):
        from provas.enrich import desatualizada, leis
        con = sqlite3.connect(self.caminho)
        con.executescript(leis.ESQUEMA)
        con.executemany("INSERT INTO norma_dispositivo VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            ("dl:2848:1940", 0, "155", None, None, None, "Art. 155 - Subtrair...", "Furto", None, 1, None, None, None),
            ("dl:2848:1940", 1, "155", "4", None, None, "§ 4º ...", None, None, 1, "(Redação dada pela Lei nº X)",
             "lei:13654:2018", 2026),
            ("dl:2848:1940", 2, "155", "4", None, None, "§ 4º redação antiga", None, None, 0, None, None, 1996)])
        con.commit()
        con.close()
        construir(self.caminho)
        self.assertEqual(desatualizada.executar(self.caminho), {"alterado": 1})
        con = sqlite3.connect(self.caminho)
        r = con.execute("SELECT ano_prova, ano_mudanca, alterado_por, dispositivos FROM questao_desatualizada").fetchone()
        self.assertEqual(r, (2025, 2026, "lei:13654:2018", "§ 4"))       # a prova mais antiga (2025) conta
        self.assertEqual(desatualizada.da_questao(con, self.furto)[0]["motivo"], "alterado")
        con.close()


if __name__ == "__main__":
    unittest.main()
