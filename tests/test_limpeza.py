import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas import areas, dados_api
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.enrich import disciplinas, juridica

NIVEIS = {"crase": "nao", "planilha": "nao", "ética": "revisar", "doutrina": "sim", "lei ok": "sim",
          "lei sugerida": "revisar", "sem classe": None}


class TestLimpeza(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        caminho = Path(tmp.name) / "p.db"
        b = Banco(caminho)
        b.upsert_banca("fgv", "FGV")
        b.upsert_concurso(Concurso("fgv:a", "fgv", "a", "Concurso A", "u", ano=2025))
        qs = [QuestaoLida(n, t, {l: f"{t} alternativa {l}" for l in "ABCDE"}) for n, t in enumerate(NIVEIS, 1)]
        b.importar_caderno(Caderno("fgv:a", "u-a", "s", cargo="Analista", tipo="1", data_aplicacao=date(2025, 3, 1)), qs,
                           {q.numero: GabaritoItem("A") for q in qs})
        self.id = {r[1]: r[0] for r in b.con.execute("SELECT id, enunciado FROM questao")}
        b.fechar()
        self.con = sqlite3.connect(caminho)
        self.addCleanup(self.con.close)
        self.con.executescript(disciplinas.ESQUEMA + juridica.ESQUEMA + """
            CREATE TABLE IF NOT EXISTS questao_lei (questao_id TEXT, norma_id TEXT, fonte TEXT, status TEXT);
            CREATE TABLE IF NOT EXISTS questao_artigo (questao_id TEXT, norma_id TEXT, artigo TEXT, fonte TEXT,
                                                       status TEXT, confianca REAL);""")
        for t, nivel in NIVEIS.items():
            if nivel:
                self.con.execute("""INSERT INTO questao_juridica (questao_id, nivel, pontos, regra, versao)
                                    VALUES (?, ?, 0, 'teste', 1)""", (self.id[t], nivel))
        self.con.execute("INSERT INTO questao_lei VALUES (?, 'cf:1988', 'citada', 'ok')", (self.id["lei ok"],))
        self.con.execute("INSERT INTO questao_artigo VALUES (?, 'cf:1988', '5', 'citado', 'revisar', 0.5)",
                         (self.id["lei sugerida"],))
        self.con.commit()

    def ver(self, **q):
        d, st = dados_api.api_get(self.con, "/api/dados/limpeza", q)
        self.assertEqual(st, 200, d)
        return d

    def nomes(self, **q):
        return {x["resumo"] for x in self.ver(**q)["questoes"]}

    def post(self, **corpo):
        return dados_api.api_post(self.con, "/api/dados/limpeza", corpo)

    def removidas(self):
        return {r[0] for r in self.con.execute("SELECT questao_id FROM questao_removida")}

    def test_lista_so_o_que_nao_tem_lei_nem_artigo_separado_por_grupo(self):
        self.assertEqual(self.ver()["grupos"], {"nao": 2, "duvida": 2, "juridica": 1})
        self.assertEqual(self.nomes(grupos="nao"), {"crase", "planilha"})
        self.assertEqual(self.nomes(grupos="nao,duvida"), {"crase", "planilha", "ética", "sem classe"})
        self.assertEqual(self.nomes(grupos="juridica"), {"doutrina"})
        self.assertEqual(self.nomes(), set())
        self.assertEqual(self.ver(banca="oab")["grupos"], {"nao": 0, "duvida": 0, "juridica": 0})

    def test_remover_marcadas_e_restaurar(self):
        r, st = self.post(acao="remover", ids=[self.id["crase"], self.id["lei ok"]])
        self.assertEqual((st, r["ids"]), (200, [self.id["crase"]]))       # a que tem lei não sai por aqui
        self.assertEqual((self.ver()["removidas"], self.nomes(ver="removidas")), (1, {"crase"}))
        self.assertEqual(dados_api.questoes(self.con, {})["total"], len(NIVEIS) - 1)
        self.assertEqual(self.post(acao="restaurar", ids=[self.id["crase"]]), ({"afetadas": 1}, 200))
        self.assertEqual(self.removidas(), set())

    def test_restaurar_nao_mexe_no_que_saiu_por_outro_motivo(self):
        self.con.execute("INSERT INTO questao_removida (questao_id, motivo) VALUES (?, 'repetida')", (self.id["crase"],))
        self.assertEqual(self.post(acao="restaurar", ids=[self.id["crase"]])[0], {"afetadas": 0})
        self.assertEqual(self.nomes(ver="removidas"), set())

    def test_remover_todas_do_filtro_confere_a_contagem(self):
        r, st = self.post(acao="remover", grupos=["nao"], filtros={"banca": "fgv"}, esperadas=5)
        self.assertEqual((st, self.removidas()), (409, set()))
        r, st = self.post(acao="remover", grupos=["nao"], filtros={"banca": "fgv"}, esperadas=2)
        self.assertEqual((st, self.removidas()), (200, {self.id["crase"], self.id["planilha"]}))

    def test_manter_tira_da_lista_e_protege_do_filtro_de_areas(self):
        self.post(acao="manter", ids=[self.id["crase"]])
        self.assertEqual(self.nomes(grupos="nao"), {"planilha"})
        self.assertEqual(self.nomes(ver="mantidas"), {"crase"})
        areas.definir(self.con, ["direito"])
        self.assertNotIn(self.id["crase"], self.removidas())
        self.assertIn(self.id["planilha"], self.removidas())
        self.post(acao="desfazer_manter", ids=[self.id["crase"]])
        self.assertEqual(self.nomes(grupos="nao"), {"crase"})

    def test_conferida_como_certa_nao_entra(self):
        self.con.execute("INSERT INTO conferencia (questao_id, estado) VALUES (?, 'ok')", (self.id["crase"],))
        self.assertEqual(self.nomes(grupos="nao"), {"planilha"})

    def test_pedidos_invalidos(self):
        for corpo in ({"acao": "apagar"}, {"acao": "remover", "ids": []}, {"acao": "remover", "grupos": []},
                      {"acao": "remover", "grupos": ["x"], "esperadas": 0}):
            self.assertEqual(self.post(**corpo)[1], 400, corpo)
        self.assertEqual(dados_api.api_get(self.con, "/api/dados/limpeza", {"ver": "x"})[1], 400)


if __name__ == "__main__":
    unittest.main()
