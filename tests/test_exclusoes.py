import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas import dados_api, exclusoes
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.enrich import disciplinas, juridica


def q(n, texto):
    return QuestaoLida(n, texto, {l: f"{texto} alternativa {l}" for l in "ABCDE"})


class TestExclusaoDeDisciplina(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        caminho = Path(self.tmp.name) / "p.db"
        b = Banco(caminho)
        b.upsert_banca("fgv", "FGV")
        b.upsert_concurso(Concurso("fgv:a", "fgv", "a", "Concurso A", "u", ano=2025))
        b.importar_caderno(Caderno("fgv:a", "u-a", "s", cargo="Médico", tipo="1", data_aplicacao=date(2025, 3, 1)),
                           [q(1, "anatomia do joelho"), q(2, "fisiologia renal"), q(3, "lei do SUS")],
                           {i: GabaritoItem("A") for i in (1, 2, 3)})
        self.ids = {r[1]: r[0] for r in b.con.execute("SELECT id, enunciado FROM questao")}
        b.fechar()
        self.con = sqlite3.connect(caminho)
        self.con.executescript(disciplinas.ESQUEMA + juridica.ESQUEMA)
        self.con.execute("INSERT OR IGNORE INTO disciplina (id, nome) VALUES ('med', 'Medicina')")
        def inserir(tabela, valores):
            cols = [r[1] for r in self.con.execute(f"PRAGMA table_info({tabela})")]
            self.con.execute(f"INSERT INTO {tabela} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                             [valores.get(c, 0) for c in cols])
        for t in self.ids:
            inserir("questao_disciplina", {"questao_id": self.ids[t], "disciplina_id": "med", "status": "ok",
                                           "confianca": 1, "origem": "conteudo", "motivos": "[]", "versao": 1})
        inserir("questao_juridica", {"questao_id": self.ids["lei do SUS"], "nivel": "sim", "pontos": 5,
                                     "regra": "teste", "motivos": "[]", "versao": 1})
        self.con.commit()

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def removidas(self):
        return {r[0] for r in self.con.execute("SELECT questao_id FROM questao_removida")}

    def test_previa_e_protecao_da_questao_de_lei(self):
        p = exclusoes.previa(self.con, "Medicina")
        self.assertEqual((p["questoes"], p["de_legislacao"], p["sairiam_protegendo"]), (3, 1, 2))
        self.assertEqual(exclusoes.excluir(self.con, "Medicina"), {"removidas": 2})
        self.assertNotIn(self.ids["lei do SUS"], self.removidas())

    def test_sem_protecao_tira_todas_e_restaurar_devolve(self):
        exclusoes.excluir(self.con, "Medicina", proteger=False)
        self.assertEqual(len(self.removidas()), 3)
        self.assertEqual(exclusoes.restaurar(self.con, "Medicina"), {"restauradas": 3})
        self.assertEqual(self.removidas(), set())
        self.assertEqual(exclusoes.listar(self.con), [])

    def test_questao_nova_da_disciplina_sai_ao_reaplicar(self):
        exclusoes.excluir(self.con, "Medicina")
        self.con.execute("DELETE FROM questao_removida")          # simula questões que chegaram depois
        self.assertEqual(exclusoes.aplicar(self.con), {"Medicina": 2})

    def test_reaplicar_so_grava_o_que_mudou(self):
        """A que já saiu fica como está, com a data em que saiu; a que passou a ser de lei volta."""
        exclusoes.excluir(self.con, "Medicina")
        self.con.execute("UPDATE questao_removida SET removida_em = '2026-01-01'")
        self.con.execute("UPDATE questao_juridica SET questao_id = ?", (self.ids["fisiologia renal"],))
        self.assertEqual(exclusoes.aplicar(self.con), {"Medicina": 2})
        datas = dict(self.con.execute("SELECT questao_id, removida_em FROM questao_removida"))
        self.assertEqual(set(datas), {self.ids["anatomia do joelho"], self.ids["lei do SUS"]})
        self.assertEqual(datas[self.ids["anatomia do joelho"]], "2026-01-01")
        self.assertNotEqual(datas[self.ids["lei do SUS"]], "2026-01-01")

    def test_restaurar_nao_mexe_na_remocao_manual(self):
        self.con.execute("INSERT INTO questao_removida (questao_id, motivo) VALUES (?, 'duplicada')",
                         (self.ids["anatomia do joelho"],))
        exclusoes.excluir(self.con, "Medicina")
        exclusoes.restaurar(self.con, "Medicina")
        self.assertEqual(self.removidas(), {self.ids["anatomia do joelho"]})

    def test_api(self):
        corpo, status = dados_api.api_post(self.con, "/api/dados/disciplina",
                                           {"nome": "Medicina", "acao": "excluir", "proteger": True})
        self.assertEqual((status, corpo), (200, {"removidas": 2}))
        self.assertEqual(dados_api.api_post(self.con, "/api/dados/disciplina", {"nome": "X", "acao": "excluir"})[1], 400)
        self.assertEqual(dados_api.api_post(self.con, "/api/dados/disciplina", {"nome": "Medicina", "acao": "?"})[1], 400)


if __name__ == "__main__":
    unittest.main()
