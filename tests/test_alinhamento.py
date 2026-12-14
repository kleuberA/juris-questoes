import sqlite3
import tempfile
import unittest
from pathlib import Path

from provas.enrich import alinhamento, leis, normas

LEI = [  # (artigo, paragrafo, inciso, texto, rubrica)
    ("155", None, None, "Art. 155 - Subtrair, para si ou para outrem, coisa alheia móvel: Pena - reclusão, de um a quatro anos.", "Furto"),
    ("157", None, None, "Art. 157 - Subtrair coisa móvel alheia, para si ou para outrem, mediante grave ameaça ou violência a pessoa.", "Roubo"),
    ("304", None, None, "Art. 304 - Fazer uso de qualquer dos papéis falsificados ou alterados, a que se referem os arts. 297 a 302.",
     "Uso de documento falso"),
    ("121", None, None, "Art. 121. Matar alguém: Pena - reclusão, de seis a vinte anos.", "Homicídio simples"),
]


def banco(questoes):
    """Banco mínimo: o esquema do projeto, o texto do CP e as questões dadas [(id, enunciado, alternativas, correta)]."""
    d = tempfile.mkdtemp()
    caminho = Path(d) / "p.db"
    from provas.core.db import Banco
    Banco(caminho).fechar()
    con = sqlite3.connect(caminho)
    con.executescript(leis.ESQUEMA)
    for k, (art, par, inc, texto, rubrica) in enumerate(LEI):
        con.execute("INSERT INTO norma_dispositivo VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("dl:2848:1940", k, art, par, inc, None, texto, rubrica, None, 1, None, None, None))
    for qid, enun, alts, correta in questoes:
        con.execute("INSERT INTO questao (id, enunciado, alt_correta_ordem) VALUES (?,?,?)", (qid, enun, correta))
        for o, t in enumerate(alts):
            con.execute("INSERT INTO alternativa VALUES (?,?,?)", (qid, o, t))
    con.commit()
    con.close()
    normas.classificar_banco(caminho, log=lambda *a: None)
    return caminho


class TestAlinhamento(unittest.TestCase):
    def test_transcricao_no_enunciado_da_ok(self):
        caminho = banco([("q1", "Segundo o Código Penal, fazer uso de qualquer dos papéis falsificados ou alterados, a que se "
                                "referem os arts. 297 a 302, é crime. Assinale a correta.", ["Certo", "Errado"], 0)])
        r = alinhamento.classificar_banco(caminho)
        self.assertEqual(r["questoes_com_artigo_literal_ok"], 1)
        con = sqlite3.connect(caminho)
        primeiro = con.execute("SELECT norma_id, artigo, metodo, status FROM questao_artigo_inferido "
                               "WHERE questao_id='q1' ORDER BY rank").fetchone()
        con.close()
        self.assertEqual(primeiro, ("dl:2848:1940", "304", "literal_enunciado", "ok"))

    def test_rubrica_puxa_o_artigo_e_bm25_fica_em_revisao(self):
        caminho = banco([("q2", "Segundo o Código Penal, Tício praticou roubo ao ameaçar a vítima com arma. Assinale a correta.",
                          ["A pena é de reclusão.", "Não há crime."], 0)])
        alinhamento.classificar_banco(caminho)
        con = sqlite3.connect(caminho)
        primeiro = con.execute("SELECT artigo, metodo, status FROM questao_artigo_inferido WHERE questao_id='q2' "
                               "ORDER BY rank").fetchone()
        con.close()
        self.assertEqual(primeiro, ("157", "bm25", "revisar"))

    def test_quem_ja_cita_o_artigo_nao_recebe_sugestao(self):
        caminho = banco([("q3", "O art. 121 do Código Penal pune quem matar alguém. Assinale a correta.", ["Sim", "Não"], 0)])
        alinhamento.classificar_banco(caminho)
        con = sqlite3.connect(caminho)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM questao_artigo_inferido").fetchone()[0], 0)
        con.close()

    def test_avaliar_recupera_a_citacao_escondida(self):
        caminho = banco([("q4", "Matar alguém é crime, nos termos do art. 121 do Código Penal. Assinale a correta.",
                          ["Homicídio simples", "Furto"], 0)])
        m = alinhamento.avaliar(caminho, log=lambda *a: None)
        self.assertEqual((m["questoes_avaliadas"], m["bm25_top1"]), (1, 1.0))

    def test_esconder_citacoes(self):
        self.assertNotIn("121", alinhamento.esconder_citacoes("nos termos do art. 121 do Código Penal"))
        self.assertNotIn("Código Penal", alinhamento.esconder_citacoes("nos termos do art. 121 do Código Penal"))


if __name__ == "__main__":
    unittest.main()


class PesoDosMaisCobrados(unittest.TestCase):
    """Empate de vocabulário: ganha o artigo que mais cai (medido: 1º lugar 48,0% -> 52,8%)."""

    def test_prior_desempata_e_a_avaliacao_nao_usa_a_propria_resposta(self):
        caminho = banco([])
        con = sqlite3.connect(caminho)
        con.executescript(normas.ESQUEMA)
        con.executemany("""INSERT INTO questao_dispositivo (questao_id, seq, norma_id, artigo, parte, papel, origem,
                           confianca, status, trecho, versao) VALUES (?, 0, 'dl:2848:1940', '157', 'enunciado',
                           'enunciado', 'explicita', 1, 'ok', 'art. 157', 1)""", [(f"q{i}",) for i in range(20)])
        con.commit()
        idx = alinhamento.Indice(con)
        self.assertEqual(idx.prior[("dl:2848:1940", "157")], 20)
        texto = "subtrair coisa alheia para si ou para outrem"
        sem = alinhamento.Indice(con)
        sem.prior = {}
        self.assertEqual(sem.ranking(texto, {"dl:2848:1940"}, 1)[0].artigo, "155")
        self.assertEqual(idx.ranking(texto, {"dl:2848:1940"}, 1)[0].artigo, "157")
        idx.prior = {("dl:2848:1940", "157"): 1}       # a única cobrança é a da própria questão: não conta
        self.assertEqual(idx.ranking(texto, {"dl:2848:1940"}, 1, excluir={("dl:2848:1940", "157")})[0].artigo, "155")
        con.close()
