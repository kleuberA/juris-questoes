"""Regressões de extração de questões FGV e de gabarito por cargo (casos reais dos PDFs)."""
import unittest
from types import SimpleNamespace

from provas.core import extrator_fgv as legado
from provas.bancas.fgv import gabarito_do_texto, pontuar_cargo, _tokens_cargo
from provas.pipeline import _descartar_se_nao_for_objetiva


def _linhas(texto):
    return texto.strip("\n").split("\n")


class NumeroComAnotacao(unittest.TestCase):
    def test_aceita_anotacao_solta_depois_do_numero(self):
        self.assertEqual(legado.REGEX_NUMERO.match("34 (reescrever opções) ").group(1), "34")
        self.assertEqual(legado.REGEX_NUMERO.match("7 ").group(1), "7")

    def test_nao_confunde_com_marcador_de_alternativa(self):
        self.assertIsNone(legado.REGEX_NUMERO.match("34 (A)"))
        self.assertIsNone(legado.REGEX_NUMERO.match("34 pessoas foram"))


class FracaoEmpilhada(unittest.TestCase):
    INVERTIDA = _linhas("""
Considere os números 2, 4 e 6. A média harmônica é
12
11.
(A)
24
11.
(B)
36
11.
(C)
48
11.
(D)
54
11.
(E)
14
O texto da questão seguinte, longo o bastante para ser enunciado.
""")

    def test_conteudo_antes_do_marcador_vira_alternativa(self):
        saida = legado.alternativas_invertidas(self.INVERTIDA)
        self.assertEqual([l for l in saida if l.startswith("(")],
                         ["(A) 12/11.", "(B) 24/11.", "(C) 36/11.", "(D) 48/11.", "(E) 54/11."])
        self.assertEqual(saida[0], "Considere os números 2, 4 e 6. A média harmônica é")
        self.assertIn("14", saida)

    def test_layout_misto_com_alternativa_inteira(self):
        linhas = _linhas("""
Enunciado da questão.
5
2.
(A)
3
2.
(B)
(C) 4.
4
3.
(D)
7
3.
(E)
16
Texto da questão seguinte, bastante longo para valer como enunciado.
""")
        alts = [l for l in legado.alternativas_invertidas(linhas) if l.startswith("(")]
        self.assertEqual(alts, ["(A) 5/2.", "(B) 3/2.", "(C) 4.", "(D) 4/3.", "(E) 7/3."])

    def test_layout_normal_nao_e_tocado(self):
        normal = _linhas("""
Enunciado.
(A)
12
11.
(B)
13
12.
(C)
14
13.
(D)
15
14.
(E)
2
1 .
""")
        self.assertEqual(legado.alternativas_invertidas(normal), normal)

    def test_tabela_com_linhas_irregulares_nao_e_tocada(self):
        tabela = _linhas("""
Enunciado.
Apenas Eco RI
Apenas Hind II
Eco RI e Hind II
(A)
3
4
8
(B)
4
5
(C)
4
5
10
(D)
5
(E)
14
Questão seguinte com texto suficientemente longo para ser enunciado.
""")
        self.assertEqual(legado.alternativas_invertidas(tabela), tabela)


class TituloSolto(unittest.TestCase):
    def test_titulo_de_secao_no_fim_da_ultima_alternativa(self):
        alts = {"A": ["preparação."], "B": ["alerta."], "C": ["ação."], "D": ["recurso."],
                "E": ["resposta.", "Vigilância Sanitária - Ciências Biológicas"]}
        legado._tirar_titulo_solto(alts)
        self.assertEqual(alts["E"], ["resposta."])

    def test_nao_corta_texto_com_numero_ou_dois_pontos(self):
        alts = {"A": ["a."], "B": ["b."], "C": ["c."], "D": ["d."], "E": ["e.", "Dados: massas molares"]}
        legado._tirar_titulo_solto(alts)
        self.assertEqual(len(alts["E"]), 2)

    def test_alternativas_sem_pontuacao_nao_sao_tocadas(self):
        alts = {"A": ["Maria"], "B": ["João"], "C": ["Ana"], "D": ["Pedro"], "E": ["Carlos", "da Silva"]}
        legado._tirar_titulo_solto(alts)
        self.assertEqual(alts["E"], ["Carlos", "da Silva"])


class CargoDoGabarito(unittest.TestCase):
    TEXTO = """Analista Contábil – Tipo 1
1 2 3 4 5
A B C D E
Analista Jurídico – Tipo 1
1 2 3 4 5
E E E E E
"""

    def test_grafia_diferente_e_sigla_de_nivel(self):
        self.assertEqual(_tokens_cargo("Professor Braillista (Nível Médio)"), ["professor", "braillista", "medio"])
        self.assertEqual(_tokens_cargo("Professor Brailista (NM)"), ["professor", "brailista", "medio"])
        self.assertGreaterEqual(pontuar_cargo("Professor Braillista (Nível Médio)",
                                              ["Professor Brailista (NM)"]), 0.99)

    def test_cargo_da_pagina_generico_usa_a_capa(self):
        r = gabarito_do_texto(self.TEXTO, "1", ["Único"], "MINISTÉRIO PÚBLICO ANALISTA JURÍDICO NÍVEL SUPERIOR")
        self.assertIsNotNone(r)
        self.assertEqual({v.letra for v in r.values()}, {"E"})

    def test_sem_pista_nenhuma_nao_adivinha(self):
        self.assertIsNone(gabarito_do_texto(self.TEXTO, "1", ["Único"], "ABC DEF"))

    def test_secao_mais_especifica_vence(self):
        texto = ("Analista – Tipo 1\n1 2 3 4 5\nA A A A A\n"
                 "Analista Jurídico – Tipo 1\n1 2 3 4 5\nB B B B B\n")
        r = gabarito_do_texto(texto, "1", ["Único"], "ANALISTA JURÍDICO NÍVEL SUPERIOR")
        self.assertEqual({v.letra for v in r.values()}, {"B"})


class CadernoNaoObjetivo(unittest.TestCase):
    def _lido(self, n_com, n_sem):
        qs = [SimpleNamespace(alternativas={l: "x" for l in "ABCDE"}) for _ in range(n_com)]
        qs += [SimpleNamespace(alternativas={}) for _ in range(n_sem)]
        return SimpleNamespace(questoes=qs, alertas=[])

    def test_caderno_sem_alternativas_nao_importa_nada(self):
        lido = self._lido(1, 14)
        _descartar_se_nao_for_objetiva(lido)
        self.assertEqual(lido.questoes, [])
        self.assertTrue(lido.alertas)

    def test_caderno_objetivo_com_poucas_falhas_fica(self):
        lido = self._lido(58, 2)
        _descartar_se_nao_for_objetiva(lido)
        self.assertEqual(len(lido.questoes), 60)
        self.assertFalse(lido.alertas)


if __name__ == "__main__":
    unittest.main()


class AplicacoesDaOab(unittest.TestCase):
    def _doc(self, tipo_doc, rotulo, data, tipo=None):
        from datetime import date
        from provas.bancas.base import Documento
        return Documento(tipo_doc, f"http://x/{rotulo}", rotulo, caderno_tipo=tipo, data=date(*data))

    def test_reaplicacao_separa_provas_e_gabaritos_pela_data(self):
        from provas.bancas.oab import separar_aplicacoes
        docs = [self._doc("prova_objetiva", "Tipo 1 (Reaplicação)", (2016, 8, 14), "1"),
                self._doc("gabarito_prelim", "Gabaritos Preliminares", (2016, 8, 14)),
                self._doc("prova_objetiva", "Tipo 1", (2016, 7, 24), "1"),
                self._doc("gabarito_prelim", "Gabaritos Preliminares", (2016, 7, 24))]
        r = separar_aplicacoes(docs)
        self.assertEqual([d.aplicacao for d in r], ["reaplicacao", "reaplicacao", None, None])

    def test_gabarito_vai_para_a_aplicacao_de_data_mais_proxima(self):
        from provas.bancas.oab import separar_aplicacoes
        docs = [self._doc("prova_objetiva", "Caderno 01 (Reaplicação)", (2012, 3, 1), "1"),
                self._doc("prova_objetiva", "Caderno 01", (2012, 2, 5), "1"),
                self._doc("gabarito_prelim", "Gabarito Preliminar", (2012, 2, 26)),     # 3 dias da reaplicação
                self._doc("gabarito_prelim", "Gabarito Preliminar", (2012, 2, 5))]      # mesmo dia da original
        r = separar_aplicacoes(docs)
        self.assertEqual([d.aplicacao for d in r], ["reaplicacao", None, "reaplicacao", None])

    def test_exame_com_uma_so_data_nao_muda(self):
        from provas.bancas.oab import separar_aplicacoes
        docs = [self._doc("prova_objetiva", "Tipo 1", (2016, 7, 24), "1"),
                self._doc("gabarito_def", "Gabarito", (2016, 7, 24))]
        self.assertEqual([d.aplicacao for d in separar_aplicacoes(docs)], [None, None])


class RodapeDaOab(unittest.TestCase):
    def test_rodape_com_erro_de_digitacao_da_oab_e_removido(self):
        from provas.core import extrator_oab as oab
        texto = "ok\n46o EXAME DO ORDEM UNIFICADO Tipo Branca – Página 4\nfim"
        self.assertNotIn("Página", oab.REGEX_CABECALHO.sub("", texto))

    def test_auditor_reconhece_as_duas_grafias_do_rodape(self):
        from provas.auditoria import CABECALHO
        self.assertTrue(CABECALHO.search("inscrição. 46o EXAME DO ORDEM UNIFICADO Tipo Verde – Página 4"))
        self.assertTrue(CABECALHO.search("EXAME DE ORDEM UNIFICADO – TIPO 1"))
        self.assertFalse(CABECALHO.search("O Exame de Ordem é aplicado pela OAB."))


class CabecalhoERodapeCorrentes(unittest.TestCase):
    def _pdf(self, tmp, paginas=6):
        import pymupdf
        doc = pymupdf.open()
        for i in range(1, paginas + 1):
            pg = doc.new_page()
            pg.insert_text((50, 200), "Questao %d texto do corpo da prova numero %d." % (i, i))
            pg.insert_text((50, 700), "(E) ultima alternativa %d." % i)
            pg.insert_text((290, 760), str(i))                                  # número de página
            pg.insert_text((200, 790), "46o EXAME DO ORDEM UNIFICADO Tipo Verde - Pagina %d" % i)
        doc.save(tmp)
        doc.close()
        return tmp

    def test_rodape_repetido_sai_e_corpo_fica(self):
        import os
        import tempfile
        from provas.core.pdf import _texto_pymupdf
        with tempfile.TemporaryDirectory() as d:
            texto = _texto_pymupdf(self._pdf(os.path.join(d, "p.pdf")))
        self.assertIn("ultima alternativa 3", texto)
        self.assertIn("Questao 6 texto do corpo", texto)
        self.assertNotIn("Verde", texto)
        self.assertNotIn("EXAME", texto)

    def test_documento_curto_nao_e_recortado(self):
        import os
        import tempfile
        from provas.core.pdf import _texto_pymupdf
        with tempfile.TemporaryDirectory() as d:
            texto = _texto_pymupdf(self._pdf(os.path.join(d, "p.pdf"), paginas=2))
        self.assertIn("Verde", texto)       # sem repetição suficiente, não arrisca cortar conteúdo

    def test_numero_de_questao_no_topo_da_coluna_nao_e_numero_de_pagina(self):
        import os
        import tempfile
        import pymupdf
        from provas.core.pdf import _texto_pymupdf
        with tempfile.TemporaryDirectory() as d:
            caminho = os.path.join(d, "p.pdf")
            doc = pymupdf.open()
            numeros = [(1, 3), (4, 6), (7, 9), (10, 12), (13, 15), (16, 18)]   # não crescem 1 por página
            for i, (esq, dir_) in enumerate(numeros, start=1):
                pg = doc.new_page()
                pg.insert_text((30, 40), "Questão %d" % esq)
                pg.insert_text((150, 18), str(100 + esq))
                pg.insert_text((300, 40), "Questão %d" % dir_)
                pg.insert_text((50, 300), "corpo da pagina %d com texto suficiente." % i)
                pg.insert_text((290, 770), str(i))                       # esse sim cresce 1 por página
            doc.save(caminho)
            doc.close()
            texto = _texto_pymupdf(caminho)
        self.assertIn("Questão 16", texto)
        self.assertIn("116", texto)
        self.assertIn("Questão 18", texto)
        self.assertIn("corpo da pagina 4", texto)


class SegundaFaseDaOab(unittest.TestCase):
    def test_caderno_por_area_de_direito_nao_e_prova_objetiva(self):
        from unittest import mock
        from provas.core import extrator_oab
        from provas.bancas.oab import Oab
        links = {"http://x/a.pdf": "25/08/2011 - Caderno de Prova (Direito Civil)",
                 "http://x/b.pdf": "19/07/2011 - Caderno de Prova 01"}
        with mock.patch.object(extrator_oab, "pdfs_da_pagina", return_value=links):
            cliente = mock.Mock()
            cliente.get.return_value.text = ""
            docs = Oab().listar_documentos(cliente, mock.Mock(url="http://x"))
        por_url = {d.url: d for d in docs}
        self.assertEqual(por_url["http://x/a.pdf"].tipo_doc, "prova_outra")
        self.assertEqual(por_url["http://x/b.pdf"].tipo_doc, "prova_objetiva")
        self.assertEqual(por_url["http://x/b.pdf"].caderno_tipo, "1")


class FimDaProvaObjetiva(unittest.TestCase):
    """A última alternativa da última questão não pode engolir a prova discursiva que vem depois."""
    PROVA = _linhas("""
1
Qual a capital do Brasil?
(A) São Paulo.
(B) Rio de Janeiro.
(C) Brasília.
(D) Salvador.
(E) Recife.
2
Qual é o maior oceano?
(A) Atlântico.
(B) Pacífico.
(C) Índico.
(D) Ártico.
(E) Antártico.
""")

    def _alt_e(self, depois):
        return legado.parse_questoes(self.PROVA + depois)[-1]["alternativas"]["E"]

    def test_corta_antes_da_prova_discursiva(self):
        for titulo in ("Prova Discursiva", "QUESTÃO DISCURSIVA", "Questões Discursivas (Geografia)", "REDAÇÃO",
                       "Questão 1"):
            depois = [titulo, "Leia o texto a seguir e responda ao que se pede com no máximo trinta linhas."]
            self.assertEqual(self._alt_e(depois), "Antártico.", titulo)

    def test_sem_discursiva_nada_muda(self):
        self.assertEqual(self._alt_e(["(sem mais texto)"]), "Antártico. (sem mais texto)")

    def test_redacao_como_cabecalho_antes_das_alternativas_nao_corta(self):
        linhas = _linhas("""
1
Redação
Qual a capital do Brasil?
(A) São Paulo.
(B) Rio de Janeiro.
(C) Brasília.
(D) Salvador.
(E) Recife.
""")
        q = legado.parse_questoes(linhas)
        self.assertEqual(q[0]["alternativas"]["E"], "Recife.")

    def test_bloco_read_text_nao_vai_para_a_alternativa_e_vira_apoio(self):
        linhas = self.PROVA[:7] + _linhas("""
READ TEXT I AND ANSWER QUESTIONS 2 TO 3:
TEXT I How music is the real language of emotions and travels far.
2
Qual é o maior oceano?
(A) Atlântico.
(B) Pacífico.
(C) Índico.
(D) Ártico.
(E) Antártico.
""")
        q = legado.parse_questoes(linhas)
        self.assertEqual(q[0]["alternativas"]["E"], "Recife.")
        self.assertIn("How music", q[1]["texto_apoio"] or "")


class GabaritoDefinitivo2026(unittest.TestCase):
    """Layout novo do definitivo: "Cargo - 1 - Turno Manhã", número e letra intercalados."""
    @staticmethod
    def _tabela(letras):
        return "\n".join(f"{i}\n{letra}" for i, letra in enumerate(letras, 1))

    def test_le_intercalado_e_separa_cargo_tipo_e_turno(self):
        txt = ("GABARITO DEFINITIVO\n(provas aplicadas no dia 08/02/2026)\nPágina 1 de 2\n"
               "Procurador Legislativo - 1 - Turno Tarde\n" + self._tabela("ABCDE") + "\n"
               "Procurador Legislativo - 2 - Turno Tarde\n" + self._tabela("EDCBA") + "\n* Questão anulada\n")
        self.assertEqual(gabarito_do_texto(txt, "1", "Procurador Legislativo")[1].letra, "A")
        self.assertEqual(gabarito_do_texto(txt, "2", "Procurador Legislativo")[1].letra, "E")

    def test_cabecalho_quebrado_em_duas_linhas(self):
        txt = ("Página 1 de 2\nAnalista em Desenvolvimento - Analista de Negócios (CBO: 142330) - 1 -\n"
               "Turno Manhã\n" + self._tabela("ABCDE"))
        self.assertEqual(gabarito_do_texto(txt, "1", "Analista de Negócios")[1].letra, "A")

    def test_mesmo_cargo_e_tipo_em_dois_turnos_usa_o_da_capa(self):
        txt = ("Página 1 de 2\nAgente Técnico - 1 - Turno Manhã\n" + self._tabela("AAAAA") + "\n"
               "Agente Técnico - 1 - Turno Tarde\n" + self._tabela("BBBBB"))
        capa = "CONCURSO PÚBLICO\nNÍVEL SUPERIOR – TARDE\nAGENTE TÉCNICO\nPROVA OBJETIVA\nTIPO 1"
        self.assertEqual(gabarito_do_texto(txt, "1", "Agente Técnico", capa)[1].letra, "B")

    def test_tipo_nao_e_confundido_com_parte_do_cargo(self):
        from provas.bancas.fgv import decompor_cabecalho
        self.assertEqual(decompor_cabecalho(["Técnico em Tipografia - Tipo 2"]), ("Técnico em Tipografia", "2", None))
        self.assertEqual(decompor_cabecalho(["Professor I - 1 - Turno Manhã"]), ("Professor I", "1", "manha"))


class RodapeComPagina(unittest.TestCase):
    def test_tipo_e_pagina_sao_rodape(self):
        for linha in ("TIPO 1 – PÁGINA 17 ", "Tipo 2 - Página 3", "TIPO A – PÁGINA 120"):
            self.assertTrue(legado.eh_cabecalho(linha), linha)
        self.assertFalse(legado.eh_cabecalho("Tipo de contrato firmado na página 3"))


class SiglaDeAreaNoCargo(unittest.TestCase):
    def test_ti_casa_com_tecnologia_da_informacao_e_vence_o_rotulo_generico(self):
        capa = "ANALISTA JUDICIÁRIO - TECNOLOGIA DA INFORMAÇÃO - ANALISTA DE SISTEMAS"
        alvo = ["analista-judiciario-tecnologia-da-informacao-analista-de-sistemas-ns-a14"]
        especifico = pontuar_cargo("Analista Judiciário - Analista de Sistemas (TI)", alvo, capa)
        generico = pontuar_cargo("Analista Judiciário", alvo, capa)
        outro = pontuar_cargo("Analista Judiciário - Analista de Negócios (TI)", alvo, capa)
        self.assertGreater(especifico, generico)
        self.assertGreater(especifico, outro)


class VinculoGabaritoCargo(unittest.TestCase):
    """Casos reais em que o gabarito era de outro cargo (see-pe, pcpi25, macae, fempar)."""
    @staticmethod
    def _sec(titulo, letra):
        return f"{titulo}\n" + "\n".join(f"{i}\n{letra}" for i in range(1, 7)) + "\n"

    def test_palavra_a_mais_no_titulo_perde(self):
        from provas.bancas.fgv import vincular_gabarito
        txt = (self._sec("Professor de Educação Física - 1 - Turno Manhã", "A")
               + self._sec("Professor de Física - 1 - Turno Manhã", "B"))
        capa = "Secretaria de Educação do Estado de Pernambuco\nMagistério – Professor\nMANHÃ\nProfessor de Física\nTipo 1"
        v = vincular_gabarito(txt, "1", ["(Magisterio) Professor de Fisica"], capa)
        self.assertEqual(v.respostas[1].letra, "B")
        self.assertEqual(v.confianca, "alta")

    def test_gabarito_so_de_outro_cargo_e_recusado(self):
        from provas.bancas.fgv import vincular_gabarito
        txt = self._sec("Delegado de Polícia - 1 - Turno Manhã", "C")
        capa = "POLÍCIA CIVIL DO ESTADO DO PIAUÍ\nDELEGACIA-GERAL DO ESTADO DO PIAUÍ\nTARDE\nOFICIAL INVESTIGADOR\nTIPO 1"
        v = vincular_gabarito(txt, "1", ["oficial-investigador-cns100"], capa,
                              "https://x/oficial-investigador-cns100-tipo-1.pdf")
        self.assertIsNone(v.respostas)               # turno diferente (TARDE x Manhã) não salva a seção errada
        self.assertTrue(v.conflito)

    def test_especialidades_com_grafia_parecida_nao_se_confundem(self):
        from provas.bancas.fgv import vincular_gabarito
        txt = (self._sec("Médico I – Diarista Neurologista - 1 - Turno Manhã", "A")
               + self._sec("Médico I – Diarista Pneumologista - 1 - Turno Manhã", "D"))
        capa = "PREFEITURA MUNICIPAL DE MACAÉ\nNÍVEL SUPERIOR – MANHÃ\nMÉDICO I\nDIARISTA PNEUMOLOGISTA\nTIPO 1"
        self.assertEqual(vincular_gabarito(txt, "1", ["Médico I – Diarista Pneumologista"], capa).respostas[1].letra, "D")

    def test_empate_usa_so_as_respostas_iguais(self):
        from provas.bancas.fgv import vincular_gabarito
        a = "PROVA TIPO 1 – LÍNGUA ESTRANGEIRA (INGLÊS)\n" + "\n".join(f"{i}\nA" for i in range(1, 9))
        b = "PROVA TIPO 1 – LÍNGUA ESTRANGEIRA (ESPANHOL)\n" + "\n".join(
            f"{i}\n{'E' if i > 6 else 'A'}" for i in range(1, 9))
        v = vincular_gabarito(a + "\n" + b, "1", ["Único"], "VESTIBULAR\nMEDICINA\nPROVA - TIPO 1")
        self.assertEqual(sorted(v.respostas), [1, 2, 3, 4, 5, 6])
        self.assertEqual(v.confianca, "baixa")

    def test_codigo_do_cargo_decide(self):
        from provas.bancas.fgv import vincular_gabarito
        txt = (self._sec("CNS106 - Especialista - Comunicação - 1 - Turno Manhã", "A")
               + self._sec("CNS107 - Especialista - Comunicação Social - 1 - Turno Manhã", "B"))
        v = vincular_gabarito(txt, "1", ["Especialista"], None, "https://x/cns106-especialista-tipo-1.pdf")
        self.assertEqual(v.respostas[1].letra, "A")


class VinculoCasosReais2(unittest.TestCase):
    """Segunda rodada de casos reais: CPRM, TCE-RR, SEDUC-MT, Canaã dos Carajás, CGE-SP, TRF3, residência."""
    @staticmethod
    def _sec(titulo, letra):
        return f"{titulo}\n" + "\n".join(f"{i}\n{letra}" for i in range(1, 7)) + "\n"

    def test_eletrica_nao_e_erro_de_digitacao_de_eletronica(self):
        from provas.bancas.fgv import _parecidos
        self.assertFalse(_parecidos("eletrica", "eletronica"))
        self.assertTrue(_parecidos("brailista", "braillista"))
        self.assertTrue(_parecidos("defensor", "defensoria"))

    def test_palavra_repetida_conta(self):
        from provas.bancas.fgv import vincular_gabarito
        txt = (self._sec("Auditor de Controle Externo - Controle Externo - 1 - Turno Manhã", "A")
               + self._sec("Auditor de Controle Externo - Ciências Jurídicas - 1 - Turno Manhã", "B"))
        capa = "TRIBUNAL DE CONTAS\nPROVA OBJETIVA – MANHÃ\nAUDITOR DE CONTROLE EXTERNO\nTIPO 1"
        v = vincular_gabarito(txt, "1", ["Auditor de Controle Externo - Ciências Jurídicas"], capa)
        self.assertEqual(v.respostas[1].letra, "B")

    def test_pedaco_comum_a_todas_as_secoes_nao_decide(self):
        from provas.bancas.fgv import vincular_gabarito
        txt = (self._sec("Professor de Educação Básica - Artes - 1 - Turno Tarde", "A")
               + self._sec("Professor de Educação Básica - Filosofia - 1 - Turno Tarde", "B"))
        capa = "CONCURSO PÚBLICO\nPROFESSOR\nEDUCAÇÃO BÁSICA\nTARDE\nTIPO 1"
        v = vincular_gabarito(txt, "1", ["Professor de Educação Básica - Habilitação: Filosofia"], capa)
        self.assertEqual(v.respostas[1].letra, "B")
        self.assertNotEqual(v.confianca, "baixa")

    def test_palavra_da_prefeitura_nao_faz_casar_outro_cargo(self):
        from provas.bancas.fgv import vincular_gabarito
        txt = self._sec("Procurador Municipal - Tipo 1", "A") + self._sec("Arquiteto - Tipo 1", "B")
        capa = "PREFEITURA MUNICIPAL DE\nCANAÃ DOS CARAJÁS\nPROVA OBJETIVA – MANHÃ\nPROFESSOR DE ARTES"
        self.assertIsNone(vincular_gabarito(txt, "1", ["Professor de Artes"], capa).respostas)

    def test_turno_em_linha_sozinha_e_tipo_pela_capa(self):
        from provas.bancas.fgv import vincular_gabarito
        txt = (self._sec("Auditor - Auditoria - 1 - Turno Manhã", "A") + self._sec("Auditor - Auditoria - 1 - Turno Tarde", "B")
               + self._sec("Auditor - Auditoria - 2 - Turno Manhã", "C"))
        capa = "Controladoria Geral\nMANHÃ\nAUDITOR\nAUDITORIA\nPROVA TIPO 1"
        self.assertEqual(vincular_gabarito(txt, None, ["Auditoria"], capa).respostas[1].letra, "A")

    def test_codigo_da_prova_decide(self):
        from provas.bancas.fgv import vincular_gabarito
        txt = (self._sec("JUIZ FEDERAL SUBSTITUTO - PROVA A101", "A") + self._sec("JUIZ FEDERAL SUBSTITUTO - PROVA B102", "B"))
        self.assertEqual(vincular_gabarito(txt, None, ["B102"], "MAGISTRATURA").respostas[1].letra, "B")

    def test_capa_em_duas_linhas_nao_empata_com_o_titulo_curto(self):
        from provas.bancas.fgv import vincular_gabarito
        txt = (self._sec("Grupo - Técnico em Enfermagem - Tipo 1", "A")
               + self._sec("Grupo - Técnico em Enfermagem - Especialização Técnica em Saúde do Trabalhador - Tipo 1", "B"))
        capa = "EBSERH\nTARDE\nGRUPO TÉCNICO EM ENFERMAGEM\nESPECIALIZAÇÃO TÉCNICA EM SAÚDE DO TRABALHADOR\nTIPO 1"
        v = vincular_gabarito(txt, "1", ["Técnico em Enfermagem - Especialização Técnica em Saúde do Trabalhador"], capa)
        self.assertEqual(v.respostas[1].letra, "B")

    def test_cargo_no_comeco_do_titulo(self):
        from provas.bancas.fgv import vincular_gabarito
        txt = (self._sec("Pediatria - Acesso Direto - 1 - Turno Manhã", "A")
               + self._sec("Psiquiatria da Infância e Adolescência - Pré-Requisito - 1 - Turno Manhã", "B")
               + self._sec("Cirurgia Geral - Acesso Direto - 1 - Turno Manhã", "C"))
        self.assertEqual(vincular_gabarito(txt, "1", ["Pediatria"], "HOSPITAL\nRESIDÊNCIA MÉDICA").respostas[1].letra, "A")


class ImpressaoDigital(unittest.TestCase):
    def test_gabarito_que_discorda_das_respostas_conhecidas_e_vetado(self):
        from types import SimpleNamespace
        from provas.core.models import GabaritoItem, VinculoGabarito
        from provas.pipeline import escolher_gabarito
        qs = [SimpleNamespace(numero=n, alternativas={l: f"opção {l} {n}" for l in "ABCDE"}) for n in range(1, 11)]
        conhecidas = {n: f"opcao b {n}" for n in range(1, 11)}         # outro cargo já respondeu B em todas

        class Banca:
            def vincular_gabarito(self, doc, cargo, textos):
                letra = "E" if "medico" in textos[0][0].url else "B"
                return VinculoGabarito({n: GabaritoItem(letra) for n in range(1, 11)}, "Grupo - Radioterapia", 1.0,
                                       confianca="alta")
        gabs = [SimpleNamespace(url="http://x/medico.pdf", tipo_doc="gabarito_def"),
                SimpleNamespace(url="http://x/assistencial.pdf", tipo_doc="gabarito_def")]
        (gab, _, url, v), alertas = escolher_gabarito(Banca(), SimpleNamespace(cargo="Físicos"), qs, gabs,
                                                      lambda g: g.url, log=lambda *_: None, conhecidas=conhecidas)
        self.assertEqual(url, "http://x/assistencial.pdf")


class EscolheEntreVariosGabaritos(unittest.TestCase):
    def test_pdf_com_o_cargo_certo_vence_o_primeiro_da_pagina(self):
        from types import SimpleNamespace
        from provas.core.models import GabaritoItem, VinculoGabarito
        from provas.pipeline import escolher_gabarito
        qs = [SimpleNamespace(numero=n, alternativas={l: "x" for l in "ABCDE"}) for n in range(1, 6)]
        resp = lambda l: {n: GabaritoItem(l) for n in range(1, 6)}

        class Banca:
            def vincular_gabarito(self, doc, cargo, textos):
                g = textos[0][0]
                if "delegado" in g.url:
                    return VinculoGabarito(None, "Delegado", 0.3, conflito=True, motivo="outro cargo")
                return VinculoGabarito(resp("B"), "Oficial Investigador", 1.0, confianca="alta")
        gabs = [SimpleNamespace(url="http://x/delegado.pdf", tipo_doc="gabarito_def"),
                SimpleNamespace(url="http://x/oficial.pdf", tipo_doc="gabarito_def")]
        (gab, situacao, url, v), alertas = escolher_gabarito(
            Banca(), SimpleNamespace(cargo="Oficial"), qs, gabs, lambda g: g.url, log=lambda *_: None)
        self.assertEqual((gab[1].letra, url, v.confianca), ("B", "http://x/oficial.pdf", "alta"))
        self.assertEqual(alertas, [])

    def test_so_gabarito_de_outro_cargo_vira_alerta_e_nao_resposta(self):
        from types import SimpleNamespace
        from provas.core.models import VinculoGabarito
        from provas.pipeline import escolher_gabarito

        class Banca:
            def vincular_gabarito(self, doc, cargo, textos):
                return VinculoGabarito(None, "Delegado", 0.3, conflito=True, motivo="a seção 'Delegado' não confere")
        (gab, situacao, url, v), alertas = escolher_gabarito(
            Banca(), SimpleNamespace(cargo="Oficial"), [], [SimpleNamespace(url="http://x/d.pdf", tipo_doc="gabarito_def")],
            lambda g: g.url, log=lambda *_: None)
        self.assertEqual((gab, url), ({}, None))
        self.assertIn("não confere", alertas[0])


class RodapeOab(unittest.TestCase):
    def test_rodape_e_numero_de_pagina_saem_mas_artigo_fica(self):
        from provas.core import extrator_oab as oab
        self.assertEqual(oab._limpa("serviços.  TIPO 1 – BRANCA – Página 10"), "serviços.")
        self.assertEqual(oab._limpa("os interessados. 2"), "os interessados.")
        self.assertEqual(oab._limpa("nos termos do art. 5"), "nos termos do art. 5")

    def test_questionario_de_percepcao_nao_vira_alternativa(self):
        from provas.core import extrator_oab as oab
        capa = "Além deste caderno contendo 2 questões objetivas e o questionário de percepção sobre a prova\n"
        texto = (capa + "1\nEnunciado da primeira questão sobre um tema qualquer?\nA) um\nB) dois\nC) três\nD) quatro\n"
                 "2\nEnunciado da segunda questão sobre outro tema qualquer?\nA) cinco\nB) seis\nC) sete\nD) oito\n"
                 "QUESTIONÁRIO DE PERCEPÇÃO SOBRE A PROVA\n1\nO layout da prova foi\n(A) muito bom.\n(B) bom.\n(C) regular.\n(D) ruim.\n")
        q = oab.parse_prova(texto)
        self.assertEqual(len(q), 2)                      # a menção na capa não corta a prova inteira
        self.assertEqual(q[-1]["alternativas"]["D"], "oito")


class TitulosComPrefixoComum(unittest.TestCase):
    """seducmt25: todas as seções são "Professor de Educação Básica - X"; o prefixo não pode decidir."""

    @staticmethod
    def _gabarito():
        cargos = ["Artes", "Biologia", "Física", "Língua estrangeira - Inglês", "Matemática", "Química"]
        blocos = []
        for k, c in enumerate(cargos):
            letras = "ABCDE"
            linhas = [f"{n}\n{letras[(n + k) % 5]}" for n in range(1, 21)]
            blocos.append(f"Professor de Educação Básica - {c} - 1 - Turno Tarde\n" + "\n".join(linhas))
        return "\n".join(blocos)

    def test_ingles_nao_vira_artes(self):
        from provas.bancas.fgv import vincular_gabarito
        capa = "CONCURSO PÚBLICO\nPROFESSOR DE EDUCAÇÃO BÁSICA\nTARDE\nHABILITAÇÃO LÍNGUA INGLESA\nTIPO 1 - BRANCA"
        v = vincular_gabarito(self._gabarito(), "1", ["Professor de Educação Básica - Habilitação: Inglês"], capa)
        self.assertIsNotNone(v.respostas)
        self.assertIn("Inglês", v.rotulo)
        self.assertEqual(v.respostas[1].letra, "ABCDE"[(1 + 3) % 5])


class QuestaoComTabelaENumeroSolto(unittest.TestCase):
    """seducmt25 Inglês: a tabela da Q25 tem a célula "26 / estudantes", que não abre a questão 26."""

    @staticmethod
    def _linhas(com_tabela=True):
        base = ["1 (M2CD_01)", "", "Enunciado um", "(A) a", "(B) b", "(C) c", "(D) d", "(E) e",
                "2 (M2CD_02)", "", "Enunciado dois, com quadro:"]
        if com_tabela:
            base += [f"linha {i}" for i in range(90)] + ["26 ", "estudantes ", "On "]
        base += ["Qual a correta?", "(A) a", "(B) b", "(C) c", " D) d sem parêntese", "(E) e",
                 "3 (M2CD_03)", "", "Enunciado três", "(A) a", "(B) b", "(C) c", "(D) d", "(E) e"]
        return base

    def test_numero_de_celula_nao_corta_a_questao(self):
        qs = legado.parse_questoes(self._linhas())
        self.assertEqual([q["numero"] for q in qs], [1, 2, 3])
        self.assertEqual(sorted(qs[1]["alternativas"]), list("ABCDE"))

    def test_alternativa_sem_parentese_de_abertura(self):
        qs = legado.parse_questoes(self._linhas(False))
        self.assertEqual(qs[1]["alternativas"]["D"].strip().startswith("d sem"), True)
