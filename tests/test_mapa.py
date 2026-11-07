import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.enrich import alinhamento, normas
from provas.enrich.mapa import construir, ranking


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
                       'revisar', 'Homicídio simples', 1)""", (self.outras[0],))
        con.execute("""INSERT INTO questao_artigo_inferido VALUES (?, 0, 'dl:2848:1940', '999', 'bm25', 1.0,
                       'revisar', '', 1)""", (self.furto,))      # tem citação: a inferência não entra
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

    def test_filtros_de_ano_e_cargo_oficial(self):
        construir(self.caminho)
        self.assertEqual(ranking(self.caminho, anos={2026}, cargo="polícia civil")[0]["concursos"], 1)
        self.assertEqual(ranking(self.caminho, cargo="juiz"), [])


if __name__ == "__main__":
    unittest.main()
