import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.enrich import alinhamento, interpretacao, normas
from provas.enrich.interpretacao import _ajustar, _limiar, comando, funcao, negativa, sinais
from provas.enrich.mapa import construir

ROUBO = ("Antônio foi denunciado pela prática do crime de roubo (art. 157 do CP). Regularmente citado, Antônio "
         "não constituiu advogado e foi preso. De acordo com o Código de Processo Penal, a decisão do juiz está")


def cit(trecho, norma, artigo):
    return {"norma_id": norma, "artigo": artigo, "trecho": trecho}


class TestSinais(unittest.TestCase):
    def test_comando_e_pergunta_pela_incorreta(self):
        self.assertTrue(comando(ROUBO)[1].startswith("De acordo com o Código de Processo Penal"))
        self.assertFalse(negativa(ROUBO))
        self.assertTrue(negativa("Sobre o tema, assinale a afirmativa INCORRETA."))
        # a última frase curta ("Nesse caso,") leva junto a anterior
        self.assertTrue(comando("Fato. O juiz decidiu com base no art. 5º. Nesse caso,")[1].startswith("O juiz"))

    def test_crime_do_caso_numa_questao_de_outra_lei(self):
        x = sinais(cit("art. 157 do CP", "dl:2848:1940", "157"), ROUBO, "correta, pois cabe ao acusado...")
        self.assertEqual((x["tipificacao"], x["outra_lei"], x["comando"], x["narrativa"]), (1, 1, 0, 1))
        self.assertEqual(funcao(cit("art. 157 do CP", "dl:2848:1940", "157"), ROUBO, "correta, pois...")[0],
                         "contexto")

    def test_o_crime_e_o_assunto_quando_a_pergunta_fala_dele(self):
        texto = ("Tício foi condenado pelo crime de tráfico de drogas em sua modalidade privilegiada (art. 33, § 4º, "
                 "da Lei nº 11.343/2006). Com base na jurisprudência do STF, assinale a afirmativa correta.")
        x = sinais(cit("art. 33, § 4º, da Lei nº 11.343/2006", "lei:11343:2006", "33"), texto,
                   "O tráfico privilegiado não configura crime hediondo.")
        self.assertEqual(x["tipificacao"], 0)

    def test_citacao_no_comando_e_nos_itens_e_cobrada(self):
        texto = "Sobre o registro de estabelecimentos, segundo o Art. 12 do Decreto nº 12.031/2024, assinale a correta."
        x = sinais(cit("Art. 12 do Decreto nº 12.031/2024", "decreto:12031:2024", "12"), texto, "Os fabricantes...")
        self.assertEqual(x["comando"], 1)
        self.assertEqual(funcao(cit("Art. 12 do Decreto nº 12.031/2024", "decreto:12031:2024", "12"), texto,
                                "Os fabricantes...")[0], "cobrado")
        itens = ("Analise as afirmativas a seguir. I. O art. 26 da LINDB permite compromissos. II. A lei veda "
                 "acordos. III. Outra coisa. Está correto o que se afirma em")
        self.assertEqual(sinais(cit("art. 26 da LINDB", "dl:4657:1942", "26"), itens, "I, apenas.")["item"], 1)
        caso = ("Considere os fatos. I. Rodrigo fraudou licitação (art. 337-L do CP). II. Os atos foram repetidos. "
                "Diante de tal situação hipotética, assinale a afirmativa correta.")
        self.assertEqual(sinais(cit("art. 337-L do CP", "dl:2848:1940", "337-L"), caso, "Há concurso.")["item"], 0)

    def test_faixa_so_o_artigo_apontado_e_cobrado(self):
        c = {**cit("artigos 37 a 42 da Constituição", "cf:1988", "40"), "faixa": ["37", "38", "39", "40", "41", "42"]}
        self.assertEqual(funcao(c, "x", "y")[0], "faixa")
        self.assertEqual(funcao({**c, "escolhido": True}, "x", "y"), ("cobrado", "faixa_escolhido"))


class TestModelo(unittest.TestCase):
    def test_regressao_logistica_aprende_o_sinal(self):
        base = dict.fromkeys(interpretacao.SINAIS, 0)
        linhas = [({**base, "comando": 1}, 1)] * 20 + [({**base, "tipificacao": 1}, 0)] * 20 + [(base, 1)] * 10
        m = _ajustar(linhas, passos=500)
        self.assertGreater(m["pesos"]["comando"], 0)
        self.assertLess(m["pesos"]["tipificacao"], 0)

    def test_limiar_exige_precisao_e_casos(self):
        probs = [(0.9, 1)] * 40 + [(0.5, 0)] * 30
        self.assertEqual(_limiar(probs)[0], 0.9)
        self.assertIsNone(_limiar([(0.9, 1)] * 10))          # poucos casos: nenhum limiar
        self.assertIsNone(_limiar([(0.9, 1)] * 30 + [(0.9, 0)] * 10))   # 75%: não chega a 90%

    def test_modelo_gravado_tem_medicao_acima_da_meta(self):
        m = interpretacao.MODELO
        self.assertIsNotNone(m)
        self.assertGreaterEqual(m["medicao"]["precisao"], 0.90)
        self.assertGreaterEqual(m["medicao"]["wilson"], 0.87)


def q(n, texto):
    return QuestaoLida(n, texto, {l: f"{texto} alternativa {l}" for l in "ABCDE"})


class TestNoMapa(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.caminho = Path(self.tmp.name) / "p.db"
        b = Banco(self.caminho)
        b.upsert_banca("fgv", "FGV")
        b.upsert_concurso(Concurso("fgv:a", "fgv", "a", "fgv:a", "u", ano=2025))
        b.importar_caderno(Caderno("fgv:a", "u-a", "s", cargo="Delegado", tipo="1", data_aplicacao=date(2025, 3, 1)),
                           [q(1, "caso de roubo")], {1: GabaritoItem("A")})
        self.qid = b.con.execute("SELECT id FROM questao").fetchone()[0]
        b.fechar()
        con = sqlite3.connect(self.caminho)
        con.executescript(normas.ESQUEMA + alinhamento.ESQUEMA + interpretacao.ESQUEMA)
        con.execute("""INSERT INTO questao_dispositivo (questao_id, seq, norma_id, artigo, parte, papel, origem,
                       confianca, status, trecho, versao) VALUES (?, 0, 'dl:2848:1940', '157', 'enunciado',
                       'enunciado', 'explicita', 1, 'ok', 'art. 157 do CP', 1)""", (self.qid,))
        con.execute("INSERT INTO questao_norma_papel VALUES (?, 'dl:2848:1940', 'enunciado')", (self.qid,))
        con.execute("""INSERT INTO questao_artigo_inferido VALUES (?, 0, 'dl:3689:1941', '367', 'literal_enunciado',
                       0.9, 'ok', 'Art. 367', 1, NULL)""", (self.qid,))
        con.commit()
        con.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_citacao_de_contexto_vira_sugestao_e_libera_a_inferencia(self):
        self.assertEqual(construir(self.caminho), {"citado:ok": 1})       # sem interpretação: citou = cobrado
        con = sqlite3.connect(self.caminho)
        con.execute("INSERT INTO questao_dispositivo_funcao VALUES (?, 0, 'contexto', 'tipificacao', 1)", (self.qid,))
        con.execute("INSERT INTO questao_norma_contexto VALUES (?, 'dl:2848:1940')", (self.qid,))
        con.commit()
        con.close()
        self.assertEqual(construir(self.caminho), {"citado_contexto:revisar": 1, "inferido_literal_enunciado:ok": 1})
        con = sqlite3.connect(self.caminho)
        self.assertEqual(con.execute("SELECT fonte, status FROM questao_lei WHERE norma_id='dl:2848:1940'").fetchone(),
                         ("citada_contexto", "revisar"))
        con.close()


if __name__ == "__main__":
    unittest.main()
