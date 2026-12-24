import json
import socket
import sqlite3
import tempfile
import unittest
import urllib.request
from datetime import date
from pathlib import Path

from provas import lei_mapa
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.enrich import leis, normas
from provas.enrich.mapa import construir


class MapaDaLei(unittest.TestCase):
    """Estrutura da lei com as questões por artigo, texto do artigo e as que cobram a lei sem artigo."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "provas.db"
        b = Banco(self.db)
        b.upsert_banca("fgv", "FGV")
        b.upsert_concurso(Concurso("fgv:a", "fgv", "a", "Concurso A", "u", ano=2024))
        b.importar_caderno(Caderno("fgv:a", "u", "s", cargo="Delegado", tipo="1", data_aplicacao=date(2024, 3, 1)),
                           [QuestaoLida(1, "Nos termos do art. 155 do Código Penal, furto", {l: f"a{l}" for l in "ABCDE"}),
                            QuestaoLida(2, "Segundo o Código Penal, assinale", {l: f"b{l}" for l in "ABCDE"})],
                           {1: GabaritoItem("A"), 2: GabaritoItem("B")})
        b.fechar()
        normas.classificar_banco(self.db, log=lambda *a: None)
        con = sqlite3.connect(self.db)
        con.executescript(leis.ESQUEMA)
        con.executemany("INSERT INTO norma_dispositivo VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            ("dl:2848:1940", 0, "155", None, None, None, "Art. 155 - Subtrair coisa alheia móvel", "Furto",
             "PARTE ESPECIAL > TÍTULO II", 1, None, None, None),
            ("dl:2848:1940", 1, "155", "4", None, None, "§ 4º qualificado", None, None, 1, "(Redação dada pela Lei X)",
             "lei:13654:2018", 2025),
            ("dl:2848:1940", 2, "157", None, None, None, "Art. 157 - Subtrair mediante grave ameaça", "Roubo",
             "PARTE ESPECIAL > TÍTULO II", 1, None, None, None)])
        con.commit()
        con.close()
        construir(self.db)
        from provas.enrich import desatualizada
        desatualizada.executar(self.db)
        self.con = sqlite3.connect(self.db)

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def test_estrutura_conta_questoes_por_artigo_e_por_lei(self):
        e = lei_mapa.estrutura(self.con, "dl:2848:1940")
        self.assertEqual([a["a"] for a in e["artigos"]], ["155", "157"])
        self.assertEqual(e["secoes"], ["PARTE ESPECIAL > TÍTULO II"])
        self.assertEqual(len(e["linhas_art"]), 1)               # só a questão 1 tem artigo
        art, _q, ok, _b, ano, _c, desat = e["linhas_art"][0]
        self.assertEqual((e["artigos"][art]["a"], ok, ano, desat), ("155", 1, 2024, 1))   # § 4º mudou em 2025
        self.assertEqual(len({l[0] for l in e["linhas_lei"]}), 2)     # as duas cobram o CP
        cp = next(n for n in lei_mapa.normas(self.con) if n["id"] == "dl:2848:1940")
        self.assertEqual((cp["questoes"], cp["com_artigo"], cp["artigos_texto"]), (2, 1, 2))

    def test_artigo_traz_dispositivos_e_questoes_e_sem_artigo(self):
        a = lei_mapa.artigo(self.con, "dl:2848:1940", "155")
        self.assertEqual([d["rotulo"] for d in a["dispositivos"]], ["caput", "§ 4"])
        self.assertEqual(a["proximo"], "157")
        self.assertEqual(len(a["questoes"]), 1)
        self.assertEqual(a["questoes"][0]["desatualizada"]["ano_mudanca"], 2025)
        self.assertEqual(a["questoes"][0]["aplicacoes"][0]["banca"], "fgv")
        s = lei_mapa.sem_artigo(self.con, "dl:2848:1940")
        self.assertEqual(s["total"], 1)
        self.assertIn("Segundo o Código Penal", s["questoes"][0]["enunciado"])

    def test_pagina_e_api_pelo_servidor(self):
        from provas.servidor import servir
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            porta = s.getsockname()[1]
        srv = servir(self.db, self.tmp.name, porta, bloquear=False)
        try:
            base = f"http://127.0.0.1:{porta}"
            with urllib.request.urlopen(f"{base}/lei.html?norma=cf:1988") as r:
                self.assertEqual(r.geturl(), f"{base}/#/leis?norma=cf:1988")
            e = json.loads(urllib.request.urlopen(f"{base}/api/lei/estrutura?norma=dl:2848:1940").read())
            self.assertEqual(len(e["artigos"]), 2)
            a = json.loads(urllib.request.urlopen(f"{base}/api/lei/artigo?norma=dl:2848:1940&artigo=art.%20155").read())
            self.assertEqual(a["rubrica"], "Furto")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
