import sqlite3
import tempfile
import unittest
from pathlib import Path

from provas.enrich.normas import classificar_banco, detectar, mencoes_de_normas, rotulo


def disp(texto, **kw):
    """[(norma, artigo, paragrafo, inciso, alinea, origem)] de um texto de enunciado."""
    return [(d.norma_id, d.artigo, d.paragrafo, d.inciso, d.alinea, d.origem)
            for d in detectar(texto, kw.pop("alternativas", {}), **kw).dispositivos]


class TestNormas(unittest.TestCase):
    def test_formas_de_escrever_o_artigo(self):
        achados = lambda t: [(d[0], d[1]) for d in disp(t)]
        cf, cp, el = "cf:1988", "dl:2848:1940", "lei:9504:1997"
        for texto, esperado in (
                ("previstas no art. 6.º do Código de Processo Penal", [("dl:3689:1941", "6")]),
                ("no artigo 37, § 6.º, da Constituição Federal", [(cf, "37")]),
                ("o §11, do art. 14, da CR/88", [(cf, "14")]),
                ("o art. 227, “caput” da Constituição Federal", [(cf, "227")]),
                ("previsto no Art. 150, Inc. VI, Al. d, da Constituição da República", [(cf, "150")]),
                ("segundo os art. 1852 e 1836 do Código Civil", [("lei:10406:2002", "1852"), ("lei:10406:2002", "1836")]),
                ("dos artigos 147, 147–A e 147–B do Código Penal", [(cp, "147"), (cp, "147-A"), (cp, "147-B")]),
                ("Arts. 23, §4º, inciso V e 39, §7º, da Lei nº 9.504/1997", [(el, "23"), (el, "39")]),
                ("A Lei nº 14.133/2021 preceitua que: Art. 75. É dispensável a licitação", [("lei:14133:2021", "75")])):
            self.assertEqual(sorted(achados(texto)), sorted(esperado), texto)

    def test_numerada_com_e_sem_ano(self):
        ids = [m.norma_id for m in mencoes_de_normas(
            "Lei nº 8.112/90; Lei 8.112, de 11 de dezembro de 1990; Lei Complementar nº 101/2000; "
            "Decreto-Lei nº 2.848/1940; Lei n° 9.394 (LDB), de 1996; Decreto nº 20.910/1932")]
        self.assertEqual(ids, ["lei:8112:1990", "lei:8112:1990", "lc:101:2000", "dl:2848:1940",
                               "lei:9394:1996", "decreto:20910:1932"])

    def test_ano_deduzido_do_catalogo(self):
        self.assertEqual([m.norma_id for m in mencoes_de_normas("conforme a Lei nº 8.112")], ["lei:8112:1990"])

    def test_orgao_e_esfera(self):
        ids = [m.norma_id for m in mencoes_de_normas(
            "Resolução CNJ nº 125/2010 e Lei Estadual nº 1.234/2010")]
        self.assertEqual(ids, ["res:cnj:125:2010", "lei-estadual:1234:2010"])

    def test_nao_e_norma(self):
        for texto in ("o MP 2 ofereceu denúncia", "Comissão de Constituição e Justiça", "a Lei 2 revogou a Lei 1",
                      "a constituição de uma nova coletividade", "a Constituição de 1946 restabeleceu",
                      "a Constituição Federal de 1967"):
            self.assertEqual([m.norma_id for m in mencoes_de_normas(texto)], [], texto)

    def test_nomes_e_siglas(self):
        ids = [m.norma_id for m in mencoes_de_normas(
            "CRFB/88, CPC/73, Código Penal Militar, Estatuto da OAB, Pacto de São José da Costa Rica, ADCT")]
        self.assertEqual(ids, ["cf:1988", "lei:5869:1973", "dl:1001:1969", "lei:8906:1994", "dec:678:1992",
                               "adct:1988"])

    def test_familias_genericas(self):
        ids = [m.norma_id for m in mencoes_de_normas("Constituição do Estado do Tocantins e Regimento Interno da Alerj")]
        self.assertEqual(ids, ["ce:tocantins", "ri:assembleia-legislativa-estado-rio-janeiro"])

    def test_sigla_ambigua_so_vale_com_artigo(self):
        for texto in ("A Curva de Possibilidades de Produção (CPP) representa", "Em um diagrama PERT/CPM, o caminho",
                      "o Tratado de Psiquiatria da ABP", "o protocolo TCP", "o código de Hamming", "licença CC BY-SA 3.0"):
            r = detectar(texto, {})
            self.assertEqual((list(r.normas), r.dispositivos), ([], []), texto)
        self.assertEqual(list(detectar("Art. 403, § 3º, do CPP", {}).normas), ["dl:3689:1941"])
        self.assertEqual(list(detectar("o Código de Ética Médica e o Estatuto do Estrangeiro", {}).normas),
                         ["codigo-etica:medica", "lei:6815:1980"])

    def test_sumulas(self):
        ids = [m.norma_id for m in mencoes_de_normas("Súmulas 7 e 83 do STJ; Súmula Vinculante 13; Súmula 691 do Supremo "
                                                     "Tribunal Federal; Súmula 1")]
        self.assertEqual(ids, ["sumula:stj:7", "sumula:stj:83", "sv:13", "sumula:stf:691", "sumula:1"])


class TestArtigos(unittest.TestCase):
    def test_artigo_inciso_lei_depois(self):
        self.assertEqual(disp("advertência prevista no Art. 28, inciso I, da Lei nº 11.343/2006, considerando"),
                         [("lei:11343:2006", "28", None, "I", None, "explicita")])

    def test_paragrafo_antes_do_artigo(self):
        self.assertEqual(disp("nos termos do § 1º do art. 17-B da Lei nº 8.429/1992."),
                         [("lei:8429:1992", "17-B", "1", None, None, "explicita")])
        self.assertEqual(disp("o parágrafo único do Art. 316 do CPP não se aplica"),
                         [("dl:3689:1941", "316", "unico", None, None, "explicita")])
        self.assertEqual(disp("na forma do parágrafo 5º, do Art. 14, da Constituição da República de 1988."),
                         [("cf:1988", "14", "5", None, None, "explicita")])
        self.assertEqual(disp("alínea a do inciso II do art. 5º da Lei 8.666/93"),
                         [("lei:8666:1993", "5", None, "II", "a", "explicita")])

    def test_incisos_soltos_e_duas_normas(self):
        self.assertEqual(disp("fundado no art. 129, VI e VIII, da Constituição Federal e no art. 8º, II e IV, "
                              "da Lei nº 7.347/1985"),
                         [("cf:1988", "129", None, "VI", None, "explicita"),
                          ("cf:1988", "129", None, "VIII", None, "explicita"),
                          ("lei:7347:1985", "8", None, "II", None, "explicita"),
                          ("lei:7347:1985", "8", None, "IV", None, "explicita")])

    def test_lista_herda_a_norma(self):
        self.assertEqual(disp("Art. 37, §3º, inciso II, e no Art. 216, §2º, todos da Constituição Federal"),
                         [("cf:1988", "37", "3", "II", None, "lista"), ("cf:1988", "216", "2", None, None, "explicita")])
        self.assertEqual(disp("nenhuma das hipóteses do Art. 108 ou do Art. 109 da Constituição Federal."),
                         [("cf:1988", "108", None, None, None, "explicita"), ("cf:1988", "109", None, None, None, "explicita")])
        self.assertEqual(disp("Art. 138 c/c. o Art. 141, inciso II, ambos do CP."),
                         [("dl:2848:1940", "138", None, None, None, "lista"), ("dl:2848:1940", "141", None, "II", None, "explicita")])
        self.assertEqual([d[:2] for d in disp("pelo § 1º do art. 6º e pelos arts. 15 a 16 da Lei nº 8.080/1990")],
                         [("lei:8080:1990", "6"), ("lei:8080:1990", "15"), ("lei:8080:1990", "16")])

    def test_paragrafos_em_lista_e_com_letra(self):
        self.assertEqual(disp("Art. 98, §§ 2º e 3º, da Lei nº 8.112/1990"),
                         [("lei:8112:1990", "98", "2", None, None, "explicita"),
                          ("lei:8112:1990", "98", "3", None, None, "explicita")])
        self.assertEqual(disp("Art. 157, § 2º-A, I, do Código Penal"),
                         [("dl:2848:1940", "157", "2-A", "I", None, "explicita")])

    def test_ligacoes_menos_comuns(self):
        casos = {
            "violação prevista no capítulo II (Art. 3 ao 5) da Convenção Americana": ("dec:678:1992", "3"),
            "o crime do Art. 304 (uso de documento falso) do Código Penal": ("dl:2848:1940", "304"),
            "o prequestionamento ficto (art. 1.025, CPC), além": ("lei:13105:2015", "1025"),
            "violando o disposto nos artigos 158- A e seguintes do CPP.": ("dl:3689:1941", "158-A"),
            "nos termos do art. 16 da Lei da Ação Civil Pública": ("lei:7347:1985", "16"),
            "pela contravenção penal de vias de fato (Art. 21 da LCP)": ("dl:3688:1941", "21"),
        }
        for texto, esperado in casos.items():
            self.assertEqual(disp(texto)[0][:2], esperado, texto)
        self.assertEqual(disp("A Constituição Federal de 1988 prevê expressamente, em seu Art. 98, a criação"),
                         [("cf:1988", "98", None, None, None, "anafora")])
        self.assertEqual(disp("O Art. 146, III, a, da Constituição Federal estabelece"),
                         [("cf:1988", "146", None, "III", "a", "explicita")])

    def test_ponto_e_virgula_encerra_o_artigo(self):
        d = disp("I. reorganização dos incisos que compõem o Art. 2º; II. foram renumerados")
        self.assertEqual([(x[1], x[3]) for x in d], [("2", None)])

    def test_sufixo_do_artigo(self):
        self.assertEqual([d[1] for d in disp("Art. 121-A do CP e Art. 2º-B da Lei nº 9.494/97")], ["121-A", "2-B"])
        self.assertEqual([d[1] for d in disp("art. 241- A e do Art. 241-B, ambos do ECA")], ["241-A", "241-B"])
        self.assertEqual([d[1] for d in disp("Art. 100 - A ação penal é pública")], ["100"])

    def test_sigla_romana_nao_e_inciso(self):
        self.assertEqual(disp("(Arts. 113, 187 e 422, do CC)")[-1], ("lei:10406:2002", "422", None, None, None, "explicita"))

    def test_faixas(self):
        self.assertEqual([d[1] for d in disp("Constituição Federal de 1988 (artigos 37 a 40)")], ["37", "38", "39", "40"])
        self.assertEqual([d[1] for d in disp("(do Art. 59 ao Art. 61 da Constituição Federal)")], ["59", "60", "61"])
        self.assertEqual([d[3] for d in disp("Art. 1º, I a IV, da CF")], ["I", "II", "III", "IV"])

    def test_norma_antes(self):
        self.assertEqual(disp("A Lei nº 5.010/1966, Art. 62, inciso I, considera feriados"),
                         [("lei:5010:1966", "62", None, "I", None, "antes")])

    def test_anafora(self):
        self.assertEqual(disp("O Pacto de São José da Costa Rica prevê, em seu Art. 68 do referido diploma, que"),
                         [("dec:678:1992", "68", None, None, None, "anafora")])
        # o enunciado define a norma e a alternativa a retoma
        d = detectar("Segundo o Código Civil, assinale a correta.", {0: "O art. 186 do mesmo código trata do ilícito."},
                     correta=0).dispositivos
        self.assertEqual([(x.norma_id, x.artigo, x.origem, x.papel) for x in d],
                         [("lei:10406:2002", "186", "anafora", "correta")])

    def test_sem_ligacao_e_palpite_em_revisao(self):
        d = detectar("A Lei nº 9.983/2000 introduziu no artigo 168-A uma modalidade", {}).dispositivos
        self.assertEqual([(x.norma_id, x.origem, x.status) for x in d],
                         [("lei:9983:2000", "norma_do_enunciado", "revisar")])
        d = detectar("O art. 10 trata do tema.", {}).dispositivos
        self.assertEqual([(x.norma_id, x.origem, x.status) for x in d], [(None, "sem_norma", "revisar")])

    def test_papel_da_alternativa(self):
        d = detectar("Assinale a correta.", {0: "pois o art. 42 do CP trata da detração", 1: "art. 59 do CP"},
                     correta=1).dispositivos
        self.assertEqual([(x.artigo, x.papel) for x in d], [("42", "distrator"), ("59", "correta")])

    def test_rotulo(self):
        self.assertEqual(rotulo("lei:5010:1966"), "Lei 5.010/1966")
        self.assertEqual(rotulo("cf:1988"), "Constituição da República Federativa do Brasil de 1988")
        self.assertEqual(rotulo("sumula:stj:7"), "Súmula 7 do STJ")


class TestBanco(unittest.TestCase):
    def test_grava_dispositivos_e_ano_dominante(self):
        from provas.core.db import Banco
        with tempfile.TemporaryDirectory() as d:
            caminho = Path(d) / "p.db"
            Banco(caminho).fechar()
            con = sqlite3.connect(caminho)
            for qid, enun in (("q1", "Nos termos do art. 3º da Lei nº 5.678/2001, assinale."),
                              ("q2", "Segundo a Lei 5.678/2001, assinale."),
                              ("q3", "Conforme o art. 5º da Lei nº 5.678, assinale.")):
                con.execute("INSERT INTO questao (id, enunciado) VALUES (?, ?)", (qid, enun))
            con.commit()
            con.close()
            print_ = classificar_banco(caminho, log=lambda *a: None)
            self.assertEqual(print_["questoes_com_artigo_ok"], 2)
            con = sqlite3.connect(caminho)
            rows = con.execute("SELECT questao_id, norma_id, artigo, status FROM questao_dispositivo "
                               "ORDER BY questao_id").fetchall()
            self.assertEqual(rows, [("q1", "lei:5678:2001", "3", "ok"), ("q3", "lei:5678:2001", "5", "ok")])
            self.assertEqual(con.execute("SELECT artigos FROM questao_norma WHERE questao_id='q2'").fetchone()[0], "[]")
            self.assertEqual(con.execute("SELECT nome FROM norma WHERE id='lei:5678:2001'").fetchone()[0],
                             "Lei 5.678/2001")
            con.close()



class LeiHipoteticaEPapel(unittest.TestCase):
    def test_lei_123_do_municipio_alfa_nao_e_lei(self):
        from provas.enrich.normas import detectar
        r = detectar("A Câmara do Município Alfa editou a Lei nº 123, autorizando a despesa.", {})
        self.assertEqual(r.normas, {})
        self.assertIn("lei:8112:1990", detectar("Segundo a Lei nº 8.112/1990, assinale.", {}).normas)

    def test_onde_a_lei_aparece(self):
        from provas.enrich.normas import detectar
        r = detectar("Sobre o servidor público, assinale a correta.",
                     {0: "Conforme a Lei nº 8.112/1990, ...", 1: "Segundo a Lei nº 9.784/1999, ..."}, correta=1)
        self.assertEqual(r.papel_norma, {"lei:8112:1990": "distrator", "lei:9784:1999": "correta"})
        r = detectar("Nos termos da Lei nº 8.112/1990, assinale.", {0: "a Lei nº 8.112/1990 diz"}, correta=1)
        self.assertEqual(r.papel_norma["lei:8112:1990"], "enunciado")


if __name__ == "__main__":
    unittest.main()
