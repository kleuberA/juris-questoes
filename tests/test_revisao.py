import json
import sqlite3
import tempfile
import unittest
import urllib.request
from datetime import date
from pathlib import Path

from provas import revisao
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.enrich import alinhamento, normas
from provas.enrich.mapa import construir


class Revisao(unittest.TestCase):
    """Decisões da página de revisão: gravam, mandam no mapa e medem as fontes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "provas.db"
        b = Banco(self.db)
        b.upsert_banca("fgv", "FGV")
        b.upsert_concurso(Concurso("fgv:a", "fgv", "a", "Concurso A", "u", ano=2026))
        b.importar_caderno(Caderno("fgv:a", "u", "s", cargo="Delegado", tipo="1", data_aplicacao=date(2026, 3, 1)),
                           [QuestaoLida(1, "Fulano subtraiu coisa alheia", {l: f"alt {l}" for l in "ABCDE"}),
                            QuestaoLida(2, "Questão de português", {l: f"opção {l}" for l in "ABCDE"})],
                           {1: GabaritoItem("A"), 2: GabaritoItem("B")})
        b.fechar()
        con = sqlite3.connect(self.db)
        con.executescript(normas.ESQUEMA + alinhamento.ESQUEMA)
        con.execute("""CREATE TABLE IF NOT EXISTS norma_dispositivo (norma_id TEXT, seq INTEGER, artigo TEXT, paragrafo TEXT,
                       inciso TEXT, alinea TEXT, texto TEXT, rubrica TEXT, secao TEXT, vigente INTEGER, nota TEXT,
                       alterado_por TEXT, ano_nota INTEGER)""")
        con.execute("INSERT INTO norma (id, nome) VALUES ('dl:2848:1940', 'Código Penal')")
        con.executemany("INSERT INTO norma_dispositivo (norma_id, seq, artigo, texto, rubrica, vigente) VALUES (?,?,?,?,?,?)",
                        [("dl:2848:1940", 1, "155", "Art. 155 - Subtrair, para si ou para outrem, coisa alheia móvel", "Furto", 1),
                         ("dl:2848:1940", 2, "157", "Art. 157 - Subtrair coisa móvel alheia, mediante grave ameaça", "Roubo", 1)])
        self.q1, self.q2 = [r[0] for r in con.execute("SELECT questao_id FROM aplicacao ORDER BY numero")]
        con.execute("""INSERT INTO questao_artigo_inferido VALUES (?, 0, 'dl:2848:1940', '157', 'bm25', 3.0, 'revisar', '', 1, NULL)""",
                    (self.q1,))
        con.execute("""INSERT INTO questao_artigo_inferido VALUES (?, 0, 'dl:2848:1940', '155', 'bm25', 2.0, 'revisar', '', 1, NULL)""",
                    (self.q2,))
        con.commit()
        con.close()
        construir(self.db)
        self.con = sqlite3.connect(self.db)
        self.con.row_factory = sqlite3.Row
        revisao.garantir(self.con)

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def mapa(self):
        return {(r[0], r[1], r[2]): (r[3], r[4]) for r in
                self.con.execute("SELECT questao_id, norma_id, artigo, status, revisado FROM questao_artigo")}

    def test_errado_sai_do_mapa_e_acrescentado_entra_como_ok(self):
        revisao.decidir(self.con, self.q1, {"decisoes": [
            {"norma": "dl:2848:1940", "artigo": "157", "decisao": "errado"},
            {"norma": "dl:2848:1940", "artigo": "Art. 155º", "decisao": "certo"}], "aleatoria": True})
        construir(self.db)
        m = self.mapa()
        self.assertNotIn((self.q1, "dl:2848:1940", "157"), m)
        self.assertEqual(m[(self.q1, "dl:2848:1940", "155")], ("ok", 1))
        met = revisao.metricas(self.con)
        self.assertEqual(met["acrescentados"], 1)
        self.assertEqual([(x["fonte"], x["erradas"], x["aleatoria"]) for x in met["por_fonte"]], [("inferido_bm25", 1, True)])

    def test_confirmar_sugestao_vira_ok_e_sem_artigo_tira_do_mapa(self):
        revisao.decidir(self.con, self.q1, {"decisoes": [{"norma": "dl:2848:1940", "artigo": "157", "decisao": "certo"}]})
        revisao.decidir(self.con, self.q2, {"sem_artigo": True})
        construir(self.db)
        m = self.mapa()
        self.assertEqual(m[(self.q1, "dl:2848:1940", "157")], ("ok", 1))
        self.assertFalse(any(k[0] == self.q2 for k in m))
        self.assertEqual(revisao.fila(self.con, {"situacao": "revisadas"})["total"], 2)   # a "sem artigo" continua na fila

    def test_detalhe_traz_texto_da_lei_e_alternativa_certa(self):
        d = revisao.questao(self.con, self.q1)
        self.assertEqual([a["correta"] for a in d["alternativas"]].count(True), 1)
        s = d["sugestoes"][0]
        self.assertEqual((s["artigo"], s["rubrica"]), ("157", "Roubo"))
        self.assertIn("grave ameaça", s["texto"])

    def test_decisao_invalida_e_recusada(self):
        with self.assertRaises(ValueError):
            revisao.decidir(self.con, self.q1, {"decisoes": [{"norma": "lei:inventada", "artigo": "1", "decisao": "certo"}]})
        with self.assertRaises(ValueError):
            revisao.decidir(self.con, self.q1, {"decisoes": [{"norma": "dl:2848:1940", "artigo": "1", "decisao": "talvez"}]})

    def test_busca_na_lei_acha_o_trecho_e_o_artigo_pedido(self):
        r = revisao.buscar(self.con, ["dl:2848:1940"], "subtrair coisa móvel alheia mediante grave ameaça")
        self.assertEqual(r["resultados"][0]["artigo"], "157")
        self.assertGreaterEqual(r["resultados"][0]["trincas"], 2)
        self.assertIn("ameaca", r["termos"])
        r = revisao.buscar(self.con, ["dl:2848:1940"], "art. 155")
        self.assertTrue(r["resultados"][0]["pedido"])
        self.assertEqual(r["resultados"][0]["artigo"], "155")

    def test_ler_artigo_navega_pelos_vizinhos(self):
        a = revisao.ler_artigo(self.con, "dl:2848:1940", "155")
        self.assertEqual((a["anterior"], a["proximo"], a["rubrica"]), (None, "157", "Furto"))
        self.assertEqual(revisao.ler_artigo(self.con, "dl:2848:1940", "157")["anterior"], "155")

    def test_desfazer_volta_a_decisao_anterior(self):
        revisao.decidir(self.con, self.q1, {"decisoes": [{"norma": "dl:2848:1940", "artigo": "157", "decisao": "certo"}]})
        revisao.decidir(self.con, self.q1, {"decisoes": [{"norma": "dl:2848:1940", "artigo": "157", "decisao": "errado"}]})
        decisao = lambda: [r[0] for r in self.con.execute("SELECT decisao FROM questao_artigo_revisao WHERE questao_id=?", (self.q1,))]
        self.assertEqual(decisao(), ["errado"])
        self.assertEqual(revisao.desfazer(self.con), self.q1)
        self.assertEqual(decisao(), ["certo"])
        self.assertEqual(revisao.desfazer(self.con), self.q1)
        self.assertEqual(decisao(), [])
        self.assertIsNone(revisao.desfazer(self.con))

    def test_lote_decide_um_artigo_sem_apagar_as_outras_decisoes(self):
        revisao.decidir(self.con, self.q1, {"decisoes": [{"norma": "dl:2848:1940", "artigo": "155", "decisao": "certo"}]})
        pend = revisao.artigos_pendentes(self.con)
        self.assertEqual([(x["artigo"], x["pendentes"]) for x in pend], [("155", 1)])     # q1 já foi revisada
        lt = revisao.lote(self.con, "dl:2848:1940", "157")
        self.assertEqual([x["id"] for x in lt["itens"]], [self.q1])
        self.assertIn("grave ameaça", lt["texto"])
        revisao.decidir_um(self.con, self.q1, "dl:2848:1940", "157", "errado")
        decisoes = dict(self.con.execute("SELECT artigo, decisao FROM questao_artigo_revisao WHERE questao_id=?", (self.q1,)))
        self.assertEqual(decisoes, {"155": "certo", "157": "errado"})

    def test_backup_exporta_e_importa(self):
        revisao.decidir(self.con, self.q1, {"decisoes": [{"norma": "dl:2848:1940", "artigo": "155", "decisao": "certo"}],
                                            "aleatoria": True})
        revisao.decidir(self.con, self.q2, {"sem_artigo": True})
        dados = revisao.exportar(self.con)
        self.assertEqual(len(dados["revisoes"]), 2)
        self.con.execute("DELETE FROM questao_artigo_revisao")
        dados["revisoes"].append({"questao_id": "nao-existe", "norma_id": "x", "artigo": "1", "decisao": "certo"})
        self.assertEqual(revisao.importar(self.con, dados), {"importadas": 2, "puladas": 1})
        self.assertEqual(self.con.execute("SELECT aleatoria FROM questao_artigo_revisao WHERE questao_id=?",
                                          (self.q1,)).fetchone()[0], 1)
        destino = revisao.gravar_backup(self.con, self.db)
        self.assertEqual(destino.name, "revisoes_backup.json")
        self.assertIn(self.q1, destino.read_text(encoding="utf-8"))

    def test_ordem_aleatoria_nao_muda_quando_a_fila_encolhe(self):
        antes = [x["id"] for x in revisao.fila(self.con, {"situacao": "pendentes", "semente": "7"})["itens"]]
        self.assertEqual(len(antes), 2)
        revisao.decidir(self.con, antes[0], {"sem_artigo": True})
        self.assertEqual([x["id"] for x in revisao.fila(self.con, {"situacao": "pendentes", "semente": "7"})["itens"]], antes[1:])
        ordens = {tuple(x["id"] for x in revisao.fila(self.con, {"semente": str(n)})["itens"]) for n in range(12)}
        self.assertEqual(len(ordens), 2)            # a semente sorteia

    def test_normaliza_artigo(self):
        for entrada, saida in (("Art. 5º", "5"), ("art 121-a", "121-A"), ("28-A", "28-A"), ("", "")):
            self.assertEqual(revisao.normalizar_artigo(entrada), saida)

    def test_pagina_e_api_pelo_servidor(self):
        import socket
        from provas.servidor import servir
        self.con.close()
        with socket.socket() as s:            # porta livre: o servidor só aceita o Host com a porta que recebeu
            s.bind(("127.0.0.1", 0))
            porta = s.getsockname()[1]
        srv = servir(self.db, self.tmp.name, porta, bloquear=False)
        try:
            base = f"http://127.0.0.1:{porta}"
            with urllib.request.urlopen(f"{base}/revisao.html?id={self.q1}") as r:      # favorito antigo leva à tela do app
                self.assertEqual(r.geturl(), f"{base}/#/revisao?id={self.q1}")
                self.assertIn("Falta compilar o app", r.read().decode("utf-8"))
            fila = json.loads(urllib.request.urlopen(f"{base}/api/revisao/fila?situacao=pendentes").read())
            self.assertEqual(fila["total"], 2)
            req = urllib.request.Request(f"{base}/api/revisao/decidir", method="POST",
                                         data=json.dumps({"id": self.q1, "sem_artigo": True}).encode(),
                                         headers={"Content-Type": "application/json"})
            r = json.loads(urllib.request.urlopen(req).read())
            self.assertTrue(r["ok"])
        finally:
            srv.shutdown()
            srv.server_close()
            self.con = sqlite3.connect(self.db)


if __name__ == "__main__":
    unittest.main()
