import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas import dados_api
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.enrich import alinhamento, normas
from provas.enrich.mapa import construir


def q(n, texto):
    return QuestaoLida(n, texto, {l: f"{texto} alternativa {l}" for l in "ABCDE"})


class TestDadosApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        caminho = Path(self.tmp.name) / "p.db"
        b = Banco(caminho)
        b.upsert_banca("fgv", "FGV")
        for cid, ano, cargo in (("fgv:pc", 2025, "Delegado"), ("fgv:tj", 2024, "Juiz")):
            b.upsert_concurso(Concurso(cid, "fgv", cid[4:], f"Concurso {cid}", "u", ano=ano))
            b.importar_caderno(Caderno(cid, f"u-{cid}", "s", cargo=cargo, tipo="1", data_aplicacao=date(ano, 3, 1)),
                               [q(1, f"furto em {cid}"), q(2, f"outra de {cid}")], {1: GabaritoItem("A"), 2: GabaritoItem("B")})
        self.ids = {r[1]: r[0] for r in b.con.execute("SELECT id, enunciado FROM questao")}
        b.fechar()
        con = sqlite3.connect(caminho)
        con.executescript(normas.ESQUEMA + alinhamento.ESQUEMA)
        con.execute("INSERT INTO norma (id, nome, sigla) VALUES ('dl:2848:1940', 'Código Penal', 'CP')")
        for i, cid in enumerate(("fgv:pc", "fgv:tj")):
            con.execute("""INSERT INTO questao_dispositivo (questao_id, seq, norma_id, artigo, parte, papel, origem,
                           confianca, status, trecho, versao) VALUES (?, 0, 'dl:2848:1940', '155', 'enunciado',
                           'enunciado', 'explicita', 1, 'ok', 'art. 155 do CP', 1)""", (self.ids[f"furto em {cid}"],))
            con.execute("INSERT INTO questao_norma_papel VALUES (?, 'dl:2848:1940', 'enunciado')",
                        (self.ids[f"furto em {cid}"],))
        con.commit()
        con.close()
        construir(caminho)
        self.con = sqlite3.connect(caminho)
        self.con.row_factory = sqlite3.Row

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def get(self, rota, **q):
        corpo, status = dados_api.api_get(self.con, f"/api/dados/{rota}", q)
        self.assertEqual(status, 200, corpo)
        return corpo

    def test_provas_e_busca_pelo_cargo(self):
        provas = self.get("provas")["provas"]
        self.assertEqual({p["id"]: (p["questoes"], p["com_artigo"]) for p in provas},
                         {"fgv:pc": (2, 1), "fgv:tj": (2, 1)})
        self.assertEqual([p["id"] for p in self.get("provas", q="Delegado")["provas"]], ["fgv:pc"])
        self.assertEqual([p["id"] for p in self.get("provas", id="fgv:tj")["provas"]], ["fgv:tj"])

    def test_recorte_de_uma_prova(self):
        r = self.get("resumo", concurso="fgv:pc")
        self.assertEqual((r["questoes"], r["com_artigo"], r["com_lei"]), (2, 1, 1))
        arts = self.get("artigos", concurso="fgv:pc")["artigos"]
        self.assertEqual([(a["artigo"], a["questoes"], a["sigla"]) for a in arts], [("155", 1, "CP")])
        todos = self.get("artigos")["artigos"]
        self.assertEqual(todos[0]["questoes"], 2)
        self.assertEqual(self.get("artigos", anos="2024")["artigos"][0]["questoes"], 1)

    def test_questoes_de_um_artigo_e_evolucao(self):
        lista = self.get("questoes", norma="dl:2848:1940", artigo="155")
        self.assertEqual(lista["total"], 2)
        self.assertEqual(lista["questoes"][0]["artigos"][0]["artigo"], "155")
        self.assertEqual([(a["ano"], a["questoes"]) for a in self.get("evolucao", norma="dl:2848:1940", artigo="155")["anos"]],
                         [(2024, 1), (2025, 1)])
        self.assertEqual(self.get("questoes", concurso="fgv:pc")["total"], 2)

    def test_questao_com_erro_marcado_sai_do_mapa(self):
        furto_pc = self.ids["furto em fgv:pc"]
        self.con.execute("INSERT INTO conferencia (questao_id, estado, tipo) VALUES (?, 'erro', 'gabarito')", (furto_pc,))
        self.con.commit()
        self.assertEqual(self.get("resumo")["com_artigo"], 1)
        self.assertEqual(self.get("artigos")["artigos"][0]["questoes"], 1)
        self.assertEqual(self.get("provas", id="fgv:pc")["provas"][0]["com_artigo"], 0)
        self.assertEqual(self.get("questoes", norma="dl:2848:1940", artigo="155")["total"], 1)
        self.con.execute("UPDATE conferencia SET estado = 'ok'")        # conferida como certa: volta
        self.con.commit()
        self.assertEqual(self.get("artigos")["artigos"][0]["questoes"], 2)

    def test_rota_desconhecida(self):
        self.assertEqual(dados_api.api_get(self.con, "/api/dados/nada", {})[1], 404)


if __name__ == "__main__":
    unittest.main()
