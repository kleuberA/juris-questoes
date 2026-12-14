import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas import conferencia
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida


def q(n, texto, alts=None):
    return QuestaoLida(n, texto, alts or {l: f"{texto} alternativa {l}" for l in "ABCDE"})


class TestConferencia(unittest.TestCase):
    def setUp(self):
        conferencia.invalidar()
        self.tmp = tempfile.TemporaryDirectory()
        caminho = Path(self.tmp.name) / "p.db"
        b = Banco(caminho)
        b.upsert_banca("fgv", "FGV")
        b.upsert_concurso(Concurso("fgv:pc", "fgv", "pc", "Concurso PC", "u", ano=2025))
        b.importar_caderno(Caderno("fgv:pc", "u-pc", "s", cargo="Delegado", tipo="1", data_aplicacao=date(2025, 3, 1)),
                           [q(1, "primeira questao"), q(2, "segunda questao", {"A": "x", "B": "x"})],
                           {1: GabaritoItem("A"), 2: GabaritoItem("B")})
        b.fechar()
        self.con = sqlite3.connect(caminho)
        self.con.row_factory = sqlite3.Row
        conferencia.garantir(self.con)
        self.ids = {r["enunciado"]: r["id"] for r in self.con.execute("SELECT id, enunciado FROM questao")}

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()
        conferencia.invalidar()

    def lista(self, **filtros):
        d, st = conferencia.api_get(self.con, "/api/conf/questoes", filtros)
        self.assertEqual(st, 200, d)
        return d

    def test_lista_traz_uma_linha_por_questao(self):
        d = self.lista()
        self.assertEqual(d["total"], 2)
        self.assertEqual({i["numero"] for i in d["questoes"]}, {1, 2})

    def test_filtro_de_conferencia_pendente_e_marcacao(self):
        qid = self.ids["primeira questao"]
        self.assertEqual(self.lista(conf="pendente")["total"], 2)
        d, st = conferencia.api_post(self.con, "/api/conf/conferir", {"ids": [qid], "estado": "ok"})
        self.assertEqual((st, d["afetadas"]), (200, 1))
        self.assertEqual(self.lista(conf="pendente")["total"], 1)
        self.assertEqual(self.lista(conf="ok")["questoes"][0]["id"], qid)
        conferencia.api_post(self.con, "/api/conf/conferir", {"ids": [qid], "estado": "pendente"})
        self.assertEqual(self.lista(conf="pendente")["total"], 2)

    def test_erro_exige_tipo_valido(self):
        qid = self.ids["primeira questao"]
        d, st = conferencia.api_post(self.con, "/api/conf/conferir", {"ids": [qid], "estado": "erro", "tipo": "inventado"})
        self.assertEqual(st, 422)
        d, st = conferencia.api_post(self.con, "/api/conf/conferir", {"ids": [qid], "estado": "erro", "tipo": "gabarito", "nota": "n"})
        self.assertEqual(st, 200)
        self.assertEqual(self.lista(conf="erro")["questoes"][0]["tipo_erro"], "gabarito")

    def test_estado_invalido_e_sem_ids(self):
        self.assertEqual(conferencia.api_post(self.con, "/api/conf/conferir", {"ids": ["x"], "estado": "talvez"})[1], 422)
        self.assertEqual(conferencia.api_post(self.con, "/api/conf/conferir", {"ids": [], "estado": "ok"})[1], 422)

    def test_ids_inexistentes_sao_ignorados(self):
        d, st = conferencia.api_post(self.con, "/api/conf/conferir", {"ids": ["nao-existe"], "estado": "ok"})
        self.assertEqual((st, d["afetadas"]), (200, 0))

    def _disciplinas(self):
        self.con.execute("INSERT INTO disciplina (id, nome, grupo, juridica) VALUES (1, 'Língua Portuguesa', 'x', 0)")
        self.con.execute("UPDATE questao SET disciplina_id = 1 WHERE id = ?", (self.ids["primeira questao"],))
        self.con.commit()

    def test_filtro_por_disciplina_e_opcoes(self):
        self._disciplinas()
        self.assertEqual(self.lista(disciplina="1")["total"], 1)
        self.assertEqual(self.lista(disciplina="-")["total"], 1)        # a que não tem disciplina
        ops, _ = conferencia.api_get(self.con, "/api/conf/opcoes", {})
        self.assertEqual([(d["nome"], d["questoes"]) for d in ops["disciplinas"]], [("Língua Portuguesa", 1)])

    def test_remover_filtro_remove_so_a_disciplina_e_da_para_restaurar(self):
        self._disciplinas()
        d, st = conferencia.api_post(self.con, "/api/conf/remover_filtro",
                                     {"filtros": {"disciplina": "1"}, "esperadas": 1, "motivo": "fora do escopo"})
        self.assertEqual((st, d["afetadas"]), (200, 1))
        self.assertEqual(d["ids"], [self.ids["primeira questao"]])
        self.assertEqual(self.lista()["total"], 1)                    # a outra continua
        self.assertEqual(self.lista(removidas="1")["total"], 1)
        d2, st = conferencia.api_post(self.con, "/api/conf/remover_filtro",
                                      {"filtros": {"disciplina": "1", "removidas": "1"}, "restaurar": True, "esperadas": 1})
        self.assertEqual((st, d2["afetadas"]), (200, 1))
        self.assertEqual(self.lista()["total"], 2)

    def test_remover_filtro_exige_filtro_e_contagem_certa(self):
        self._disciplinas()
        d, st = conferencia.api_post(self.con, "/api/conf/remover_filtro", {"filtros": {"conf": "pendente"}})
        self.assertEqual(st, 422)                                     # sem filtro que restrinja: não remove o banco todo
        d, st = conferencia.api_post(self.con, "/api/conf/remover_filtro", {"filtros": {"disciplina": "1"}, "esperadas": 5})
        self.assertEqual(st, 409)
        self.assertEqual(self.lista()["total"], 2)                    # nada foi removido

    def test_detalhe_traz_alternativas_e_sinais(self):
        d, st = conferencia.api_get(self.con, "/api/conf/questao", {"id": self.ids["segunda questao"]})
        self.assertEqual(st, 200)
        self.assertEqual(d["aplicacao"]["numero"], 2)
        self.assertTrue(d["sinais"], "alternativas repetidas e em falta devem gerar sinal")
        self.assertIn("edicao", d)

    def test_questao_inexistente_da_404(self):
        self.assertEqual(conferencia.api_get(self.con, "/api/conf/questao", {"id": "nada"})[1], 404)

    def test_resumo_e_opcoes(self):
        r, st = conferencia.api_get(self.con, "/api/conf/resumo", {})
        self.assertEqual((st, r["questoes"]), (200, 2))
        self.assertEqual(r["bancas"][0]["id"], "fgv")
        o, st = conferencia.api_get(self.con, "/api/conf/opcoes", {})
        self.assertEqual(st, 200)
        self.assertIn("gabarito", o["tipos_de_erro"])

    def test_cadernos(self):
        d, st = conferencia.api_get(self.con, "/api/conf/cadernos", {"banca": "fgv"}, self.tmp.name)
        self.assertEqual((st, d["total"]), (200, 1))
        self.assertEqual(d["cadernos"][0]["lidas"], 2)

    def test_imagem_fora_de_raw_e_recusada(self):
        (Path(self.tmp.name) / "raw").mkdir()
        (Path(self.tmp.name) / "segredo.png").write_bytes(b"x")
        self.assertIsNone(conferencia.caminho_da_imagem(self.tmp.name, "../segredo.png"))

    def test_rota_desconhecida(self):
        self.assertEqual(conferencia.api_get(self.con, "/api/conf/zzz", {})[1], 404)
        self.assertEqual(conferencia.api_post(self.con, "/api/conf/zzz", {})[1], 404)


if __name__ == "__main__":
    unittest.main()


class TestExportacaoComConferencia(unittest.TestCase):
    def setUp(self):
        import json
        self.json = json
        self.tmp = tempfile.TemporaryDirectory()
        self.b = Banco(Path(self.tmp.name) / "p.db")
        self.b.upsert_banca("fgv", "FGV")
        self.b.upsert_concurso(Concurso("fgv:pc", "fgv", "pc", "Concurso PC", "u", ano=2025))
        # questão 2 tem alternativas repetidas: o leitor a marca como revisar
        self.b.importar_caderno(Caderno("fgv:pc", "u-pc", "s", cargo="Delegado", tipo="1", data_aplicacao=date(2025, 3, 1)),
                                [q(1, "questao boa"), q(2, "questao ruim", {l: "igual" for l in "ABCDE"})],
                                {1: GabaritoItem("A"), 2: GabaritoItem("B")})
        conferencia.garantir(self.b.con)
        self.ids = {r["enunciado"]: r["id"] for r in self.b.con.execute("SELECT id, enunciado FROM questao")}

    def tearDown(self):
        self.b.fechar()
        self.tmp.cleanup()

    def exportadas(self, **kw):
        destino = Path(self.tmp.name) / "o.jsonl"
        self.b.exportar_jsonl(destino, **kw)
        return {r["id"]: r for r in map(self.json.loads, destino.read_text(encoding="utf-8").splitlines())}

    def test_questao_para_revisar_so_sai_depois_de_conferida(self):
        ruim = self.ids["questao ruim"]
        self.assertNotIn(ruim, self.exportadas())
        conferencia.conferir(self.b.con, {"ids": [ruim], "estado": "ok"})
        out = self.exportadas()
        self.assertEqual(out[ruim]["conferida"], "ok")

    def test_erro_marcado_segura_a_questao_ate_incluir_revisar(self):
        boa = self.ids["questao boa"]
        conferencia.conferir(self.b.con, {"ids": [boa], "estado": "erro", "tipo": "gabarito"})
        self.assertNotIn(boa, self.exportadas())
        self.assertEqual(self.exportadas(incluir_revisar=True)[boa]["conferida"], "erro")

    def test_sem_conferencia_o_comportamento_antigo_vale(self):
        self.assertEqual(self.exportadas(), {})          # o caderno tem alerta, então nada sai
        out = self.exportadas(incluir_revisar=True)
        self.assertIsNone(out[self.ids["questao boa"]]["conferida"])
