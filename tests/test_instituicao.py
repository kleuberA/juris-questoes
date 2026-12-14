import unittest

from provas.core.instituicao import ano_da_capa, derivar, esfera_do_orgao, nivel_da_capa, orgao_do_titulo


class TestOrgaoEEsfera(unittest.TestCase):
    def test_titulo_fgv(self):
        casos = {
            "Concurso Público para o Tribunal de Justiça do Estado de Goiás": ("Tribunal de Justiça do Estado de Goiás", "estadual"),
            "Concurso Público para o Tribunal Regional do Trabalho da 24ª Região (TRT-24)": ("Tribunal Regional do Trabalho da 24ª Região", "federal"),
            "Concurso Público para a Prefeitura Municipal do Salvador 2026": ("Prefeitura Municipal do Salvador", "municipal"),
            "Concurso Público para a Prefeitura Municipal de Canaã dos Carajás/PA": ("Prefeitura Municipal de Canaã dos Carajás", "municipal"),
            "XXXIX Concurso para Ingresso na Classe Inicial da Carreira do Ministério Público do Estado do Rio de Janeiro": ("Ministério Público do Estado do Rio de Janeiro", "estadual"),
            "Concurso Público para o Banco do Estado do Espírito Santo - BANESTES": ("Banco do Estado do Espírito Santo", "estadual"),
        }
        for titulo, esperado in casos.items():
            self.assertEqual(derivar("fgv", "x", titulo), esperado, titulo)

    def test_sem_evidencia_fica_vazio(self):
        self.assertEqual(derivar("fgv", "x", "Exame Nacional da Magistratura - ENAM (2025.1)"), (None, "nacional"))
        self.assertEqual(derivar("fgv", "seadse25", "Concurso Público para o Cargo Especialista em Políticas Públicas - SEAD/SE"),
                         (None, None))
        # "Intermunicipal" + "do Estado": esfera ambígua
        self.assertIsNone(esfera_do_orgao("Agência Reguladora Intermunicipal de Saneamento do Estado do Rio Grande do Sul"))
        self.assertIsNone(orgao_do_titulo("Concurso Público Nacional Unificado 2"))

    def test_conselho_e_oab(self):
        self.assertEqual(derivar("oab", "1", "XXXV Exame de Ordem Unificado"), ("Ordem dos Advogados do Brasil", "conselho"))
        self.assertEqual(esfera_do_orgao("Conselho de Arquitetura e Urbanismo do Estado de Minas Gerais"), "conselho")
        self.assertEqual(derivar("fgv", "exames__cfceqt__2025.1", "1ª Edição do Exame de Qualificação Técnica (EQT) de 2025"),
                         ("Conselho Federal de Contabilidade", "conselho"))

    def test_cebraspe(self):
        self.assertEqual(derivar("cebraspe", "TCE_RS_25", "TCE RS 25 (2025)"),
                         ("Tribunal de Contas do Estado do Rio Grande do Sul", "estadual"))
        self.assertEqual(derivar("cebraspe", "PF_25_ADM", "PF 25 ADM (2025)"), ("Polícia Federal", "federal"))
        self.assertEqual(derivar("cebraspe", "ANM_24", "ANM 24 (2024)", "AGÊNCIA NACIONAL DE MINERAÇÃO - ANM"),
                         ("Agência Nacional de Mineração", "federal"))
        self.assertEqual(derivar("cebraspe", "SIGLA_DESCONHECIDA_24", "SIGLA 24", "SIGLA_DESCONHECIDA_24"), (None, None))


class TestPagina(unittest.TestCase):
    def test_ano_da_pagina_antiga(self):
        from provas.core.instituicao import ano_da_pagina
        html = ("<div>Resultado Preliminar da Prova Escrita Objetiva</div><div>05/04/2022</div>"
                "<div>Prova Escrita Objetiva</div><div>18/10/2023</div><div>Prova Objetiva</div>"
                "<div>20/01/2025</div><div>Gabarito Oficial da Prova Objetiva</div>")
        self.assertEqual(ano_da_pagina(html), 2022)
        self.assertIsNone(ano_da_pagina("<div>21/09/2026</div><div>Edital de Abertura</div>"))


class TestCapa(unittest.TestCase):
    def test_ano_so_se_as_capas_concordam(self):
        self.assertEqual(ano_da_capa(["Tribunal\nConcurso Público 2016\nMANHÃ", "Concurso Público 2016"]), 2016)
        self.assertIsNone(ano_da_capa(["Concurso Público 2016", "Concurso Público 2017"]))
        self.assertIsNone(ano_da_capa(["EDITAL Nº 01/2022"]))      # ano do edital não é ano da prova

    def test_nivel(self):
        self.assertEqual(nivel_da_capa(["ANALISTA\nNÍVEL SUPERIOR   TIPO 1"]), "superior")
        self.assertIsNone(nivel_da_capa(["PROVA OBJETIVA – NÍVEL INTERMEDIÁRIO"]))
        self.assertIsNone(nivel_da_capa(["Nível Médio", "Nível Superior"]))


if __name__ == "__main__":
    unittest.main()
