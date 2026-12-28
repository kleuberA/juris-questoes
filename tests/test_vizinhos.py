import random
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.enrich import alinhamento, normas, vizinhos
from provas.enrich.mapa import construir

TEMAS = {   # artigo -> vocabulário típico das questões sobre ele
    "155": "furto subtração coisa alheia móvel repouso noturno chave falsa destreza escalada",
    "157": "roubo violência grave ameaça arma emprego restrição liberdade vítima latrocínio",
    "121": "homicídio matar alguém motivo torpe fútil asfixia emboscada feminicídio",
}


def questao(rng, art):
    ws = TEMAS[art].split()
    return f"Questão {rng.random():.6f}: " + " ".join(rng.sample(ws, 7)) + " conforme o Código Penal."


class Calibracao(unittest.TestCase):
    def test_wilson(self):
        self.assertAlmostEqual(vizinhos.wilson(30, 30), 0.886, places=3)    # 30/30 não prova 100%
        self.assertGreater(vizinhos.wilson(290, 300), 0.93)
        self.assertEqual(vizinhos.wilson(0, 0), 0.0)

    def test_escolhe_o_menor_limiar_que_bate_a_meta(self):
        casos = [(0.25, True, i % 2 == 0) for i in range(40)] + [(0.5, True, True)] * 60
        r = vizinhos._escolher(casos, lambda c: c[1])
        self.assertEqual((r["limiar"], r["casos"], r["precisao"]), (0.3, 60, 1.0))    # 1º da grade acima de 0,25
        r = vizinhos._escolher(casos[:40], lambda c: True)          # 50% de acerto: nenhuma regra dá ok
        self.assertIsNone(r["limiar"])

    def test_confere_com_as_outras_etapas(self):
        rot = ("cf:1988", "155")
        self.assertTrue(vizinhos.confere(rot, False, ("cf:1988", 0.6, "revisar"), None))
        self.assertTrue(vizinhos.confere(rot, False, ("cf:1988", None, "ok"), (rot, 0.9)))
        self.assertFalse(vizinhos.confere(rot, False, ("cf:1988", 0.3, "revisar"), None))      # lei provável fraca
        self.assertFalse(vizinhos.confere(rot, False, ("lei:5172:1966", 0.9, "ok"), None))     # outra lei
        self.assertFalse(vizinhos.confere(rot, False, None, None))                             # nenhuma etapa disse a lei
        self.assertTrue(vizinhos.confere(rot, True, None, None))
        self.assertFalse(vizinhos.confere(rot, True, None, (("cf:1988", "156"), 0.9)))                # o texto da lei aponta outro artigo
        self.assertFalse(vizinhos.confere(rot, True, None, (rot, 0.4)))                        # o mesmo, mas quase no chute

    def test_vizinho_mais_parecido_vota_e_respeita_a_lei(self):
        rng = random.Random(3)
        textos, rot = {}, {}
        for i in range(30):
            art = "155" if i % 2 else "157"
            textos[f"q{i}"] = questao(rng, art)
            rot[f"q{i}"] = {("cp", art)}
        textos["q99"] = questao(rng, "157")
        rot["q99"] = {("outra", "1")}
        base = vizinhos.Base(textos, rot)
        vet = base.pesar(vizinhos.termos(questao(rng, "157")))
        self.assertEqual(base.prever(vet)[0], ("cp", "157"))
        self.assertIsNone(base.prever(vet, {"inexistente"}))     # lei filtrada entre os K vizinhos: nada dela, nada
        self.assertNotEqual(base.prever(base.vetores["q0"], excluir="q0")[3], "q0")


class NoBanco(unittest.TestCase):
    """Ponta a ponta: questões rotuladas ensinam o artigo das parecidas, inclusive sem lei citada."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "provas.db"
        rng = random.Random(7)
        b = Banco(self.db)
        b.upsert_banca("fgv", "FGV")
        b.upsert_concurso(Concurso("fgv:a", "fgv", "a", "Concurso A", "u", ano=2026))
        self.rotulo = {}
        lidas, gab = [], {}
        for i in range(120):
            art = list(TEMAS)[i % 3]
            lidas.append(QuestaoLida(i + 1, questao(rng, art), {l: f"alternativa {l} {i}" for l in "ABCDE"}))
            gab[i + 1] = GabaritoItem("A")
            self.rotulo[i + 1] = art
        b.importar_caderno(Caderno("fgv:a", "u", "s", cargo="Delegado", tipo="1", data_aplicacao=date(2026, 3, 1)),
                           lidas, gab)
        b.fechar()
        con = sqlite3.connect(self.db)
        con.executescript(normas.ESQUEMA + alinhamento.ESQUEMA)
        con.execute("""CREATE TABLE IF NOT EXISTS norma_dispositivo (norma_id TEXT, seq INTEGER, artigo TEXT, paragrafo TEXT,
                       inciso TEXT, alinea TEXT, texto TEXT, rubrica TEXT, secao TEXT, vigente INTEGER, nota TEXT,
                       alterado_por TEXT, ano_nota INTEGER)""")
        con.execute("INSERT INTO norma (id, nome) VALUES ('dl:2848:1940', 'Código Penal')")
        con.executemany("INSERT INTO norma_dispositivo (norma_id, seq, artigo, texto, rubrica, vigente) VALUES (?,?,?,?,?,?)",
                        [("dl:2848:1940", k, a, f"Art. {a} - {TEMAS[a]}", None, 1) for k, a in enumerate(TEMAS)])
        ids = {n: q for q, n in con.execute("SELECT questao_id, numero FROM aplicacao")}
        self.ids = ids
        # 100 primeiras citam o artigo (rótulo); as 20 últimas não citam nem a lei
        con.executemany("""INSERT INTO questao_dispositivo (questao_id, seq, norma_id, artigo, parte, papel, origem,
                           confianca, status, trecho, versao)
                           VALUES (?, 0, 'dl:2848:1940', ?, 'enunciado', 'enunciado', 'teste', 1.0, 'ok', 'art.', 1)""",
                        [(ids[n], self.rotulo[n]) for n in range(1, 101)])
        from provas.enrich import juridica
        con.executescript(juridica.ESQUEMA)
        con.executemany("INSERT INTO questao_juridica VALUES (?, 'sim', 5, 'teste', '[]', 2)",
                        [(ids[n],) for n in range(1, 121)])
        con.commit()
        con.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_aprende_e_entra_no_mapa_como_ok(self):
        construir(self.db)
        r = vizinhos.executar(self.db, log=lambda m: None)
        self.assertEqual(r["exemplos"], 100)
        construir(self.db)
        con = sqlite3.connect(self.db)
        # sem outra etapa apontando a mesma lei, a parecida é só sugestão
        self.assertEqual(con.execute("SELECT COUNT(*) FROM questao_artigo WHERE fonte='inferido_vizinho'").fetchone()[0], 0)
        con.executemany("INSERT OR REPLACE INTO questao_norma_inferida (questao_id, norma_id, similaridade, votos, vizinho_id, status, versao, nota) "
                        "VALUES (?, 'dl:2848:1940', 0.9, 0.9, '', 'revisar', 1, 0.8)", [(self.ids[n],) for n in range(101, 121)])
        con.commit()
        con.close()
        vizinhos.executar(self.db, log=lambda m: None)
        construir(self.db)
        con = sqlite3.connect(self.db)
        cal = {x[0]: x[1] for x in con.execute("SELECT regra, limiar FROM calibracao_vizinho")}
        self.assertIsNotNone(cal["sem_lei:concorda"])
        mapa = {q: (a, f, s) for q, a, f, s in con.execute(
            "SELECT questao_id, artigo, fonte, status FROM questao_artigo WHERE fonte='inferido_vizinho'")}
        novas = [n for n in range(101, 121) if self.ids[n] in mapa]
        self.assertGreaterEqual(len(novas), 12)      # só com o BM25 concordando (eram 15 com a regra "forte", que saiu)
        self.assertTrue(all(mapa[self.ids[n]] == (self.rotulo[n], "inferido_vizinho", "ok") for n in novas))
        con.close()


if __name__ == "__main__":
    unittest.main()


class LeiProvavel(NoBanco):
    """Quem não cita lei recebe a lei das questões parecidas que citam, com calibração."""

    def test_lei_das_parecidas_entra_no_mapa_por_lei(self):
        from provas.enrich import lei_provavel
        from provas.enrich.mapa import ranking
        lei = {"155": "dl:2848:1940", "157": "dl:2848:1940", "121": "lei:9999:2020"}
        con = sqlite3.connect(self.db)
        con.execute("INSERT OR IGNORE INTO norma (id, nome) VALUES ('lei:9999:2020', 'Lei de teste')")
        con.executemany("INSERT INTO questao_norma_papel VALUES (?, ?, 'enunciado')",
                        [(self.ids[n], lei[self.rotulo[n]]) for n in range(1, 101)])
        con.commit()
        con.close()
        r = lei_provavel.executar(self.db, log=lambda m: None)
        self.assertEqual(r["exemplos"], 100)
        con = sqlite3.connect(self.db)
        lim = con.execute("SELECT limiar FROM calibracao_lei_provavel").fetchone()[0]
        self.assertIsNotNone(lim)
        prev = dict(con.execute("SELECT questao_id, norma_id FROM questao_norma_inferida WHERE status='ok'"))
        con.close()
        novas = [n for n in range(101, 121) if self.ids[n] in prev]
        self.assertGreaterEqual(len(novas), 12)      # só com o BM25 concordando (eram 15 com a regra "forte", que saiu)
        self.assertTrue(all(prev[self.ids[n]] == lei[self.rotulo[n]] for n in novas))
        construir(self.db)
        con = sqlite3.connect(self.db)
        com_lei = con.execute("SELECT COUNT(DISTINCT questao_id) FROM questao_lei WHERE status='ok'").fetchone()[0]
        inferidas = con.execute("SELECT COUNT(*) FROM questao_lei WHERE fonte='inferida'").fetchone()[0]
        con.close()
        self.assertEqual((com_lei, inferidas), (100 + len(novas), len(novas)))
        self.assertTrue(ranking(self.db, por="norma"))


class LeiPeloTexto(NoBanco):
    """A questão é comparada com o texto de todas as leis, não só com as questões parecidas."""

    def test_nota_e_da_lei_que_trata_do_assunto(self):
        from provas.enrich.lei_provavel import TextoDasLeis
        con = sqlite3.connect(self.db)
        con.executemany("INSERT INTO norma_dispositivo (norma_id, seq, artigo, texto, vigente) VALUES ('lei:8245:1991', ?, ?, ?, 1)",
                        [(1, "4", "O locatário pode devolver o imóvel alugado pagando a multa pactuada"),
                         (2, "22", "O locador é obrigado a entregar o imóvel alugado em estado de servir ao uso")])
        leis = TextoDasLeis(con)
        con.close()
        from provas.enrich.alinhamento import palavras
        notas = leis.notas(palavras("O inquilino, locatário do imóvel alugado, quer devolver o bem antes do prazo e discute a multa"))
        self.assertEqual(max(notas, key=lambda n: notas[n]), "lei:8245:1991")

    def test_modelo_so_aprova_lei_com_texto_e_questao_de_direito(self):
        from provas.enrich import lei_provavel
        lei = {"155": "dl:2848:1940", "157": "dl:2848:1940", "121": "lei:9999:2020"}
        con = sqlite3.connect(self.db)
        con.execute("INSERT OR IGNORE INTO norma (id, nome) VALUES ('lei:9999:2020', 'Lei de teste')")
        con.executemany("INSERT INTO questao_norma_papel VALUES (?, ?, 'enunciado')",
                        [(self.ids[n], lei[self.rotulo[n]]) for n in range(1, 101)])
        con.execute("DELETE FROM norma_dispositivo WHERE artigo = '121'")       # a lei:9999 não tem texto
        for k in range(1, 6):                                                   # validação precisa de vários concursos
            con.execute("INSERT INTO concurso (id, banca_id, slug, nome, url_pagina) VALUES (?, 'fgv', ?, ?, 'u')", (f"fgv:{k}", str(k), str(k)))
            con.execute("""INSERT INTO caderno (id, concurso_id, cargo_id, fase, tipo, url_prova, pdf_sha256, extrator_versao)
                           SELECT ?, ?, cargo_id, fase, tipo, url_prova, pdf_sha256, extrator_versao FROM caderno WHERE id = 1""",
                        (100 + k, f"fgv:{k}"))
            con.execute("UPDATE aplicacao SET caderno_id = ? WHERE numero % 6 = ?", (100 + k, k))
        con.execute("UPDATE questao_juridica SET nivel = 'revisar' WHERE questao_id = ?",
                    (next(self.ids[n] for n in range(101, 121) if self.rotulo[n] == "155"),))
        con.commit()
        r = lei_provavel.executar(self.db, log=lambda m: None)
        self.assertGreater(r["ok_comparacao"], 5)
        ok = con.execute("""SELECT i.norma_id, i.nota, j.nivel FROM questao_norma_inferida i
                            JOIN questao_juridica j ON j.questao_id = i.questao_id WHERE i.status = 'ok'""").fetchall()
        con.close()
        self.assertEqual({(n, j) for n, _, j in ok}, {("dl:2848:1940", "sim")})
        self.assertTrue(all(nota >= lei_provavel.PISO_COMPARACAO for _, nota, _ in ok))


class DisciplinaComoSegundaPista(unittest.TestCase):
    def test_lei_dominante_da_disciplina_sem_contar_a_propria(self):
        from provas.enrich.lei_provavel import Disciplinas, concorda_disciplina
        con = sqlite3.connect(":memory:")
        con.execute("CREATE TABLE questao_disciplina (questao_id TEXT, disciplina_id TEXT)")
        con.executemany("INSERT INTO questao_disciplina VALUES (?, ?)",
                        [("a", "pc"), ("b", "pc"), ("c", "pc"), ("d", "pen"), ("x", "pc")])
        rot = {"a": {("cpc", "")}, "b": {("cpc", "")}, "c": {("cf", "")}, "d": {("cp", "")}}
        d = Disciplinas(con, rot)
        self.assertEqual(d.lei("x"), (("cpc", ""), 2 / 3))
        self.assertTrue(concorda_disciplina(d, "x", ("cpc", "")))
        self.assertFalse(concorda_disciplina(d, "x", ("cf", "")))
        # na calibração a própria questão sai da conta: sem "a", cpc e cf empatam com 1 cada (50%)
        lab, frac = d.lei("a", tirar=rot["a"])
        self.assertEqual(frac, 0.5)
        self.assertEqual(d.lei("d", tirar=rot["d"]), (None, 0.0))      # única da disciplina: sem pista
