import unittest
from types import SimpleNamespace

from provas.core import extrator_fgv as L


def prova(numeros, formato="isolado"):
    """Linhas de uma prova sintética: cada questão com enunciado e alternativas (A)-(E)."""
    linhas = []
    for n in numeros:
        if formato == "colado":
            linhas += [f"{n} A questão {n} pergunta qual é a opção correta aqui"]
        elif formato == "inline":
            linhas += [f"Questão {n} – Assinale a opção correta da pergunta {n}."]
        else:
            linhas += [f"{n}", f"Enunciado da pergunta {n}."]
        linhas += [f"({l}) opção {l} da questão {n}." for l in "ABCDE"]
    return linhas


class TestNumeracao(unittest.TestCase):
    def test_caderno_so_com_especificos_comeca_na_41(self):
        q = L.parse_questoes(prova(range(41, 51)))
        self.assertEqual([x["numero"] for x in q], list(range(41, 51)))      # número impresso, não 1..10
        self.assertTrue(all(len(x["alternativas"]) == 5 for x in q))

    def test_comecando_na_1_nada_muda(self):
        q = L.parse_questoes(prova(range(1, 6)))
        self.assertEqual([x["numero"] for x in q], [1, 2, 3, 4, 5])

    def test_numero_colado_no_enunciado(self):
        q = L.parse_questoes(prova([1]) + prova(range(2, 6), "colado"))
        self.assertEqual(len(q), 5)
        self.assertTrue(q[3]["enunciado"].startswith("A questão 4"))

    def test_linha_da_capa_com_1_nao_vira_questao(self):
        capa = ["1 (uma) hora após o início da prova, é possível retirar-se da sala"]
        q = L.parse_questoes(capa + prova(range(1, 5)))
        self.assertTrue(q[0]["enunciado"].startswith("Enunciado da pergunta 1"))

    def test_questao_n_travessao_inline(self):
        q = L.parse_questoes(prova(range(1, 5), "inline"))
        self.assertEqual([x["numero"] for x in q], [1, 2, 3, 4])
        self.assertTrue(q[0]["enunciado"].startswith("Assinale a opção"))

    def test_numero_no_meio_do_enunciado_nao_vira_questao(self):
        linhas = prova([1]) + ["2 Em 2 de maio de 2020 o governo anunciou novas regras sobre o tema"] + \
            ["(A) um", "(B) dois", "(C) três", "(D) quatro", "(E) cinco"]
        # o "2 Em 2 de maio..." só vale se for a questão seguinte E tiver alternativa: aqui é a 2 de verdade
        self.assertEqual(len(L.parse_questoes(linhas)), 2)
        # data solta numa alternativa nunca abre questão
        solta = prova([1]) + ["3 de maio de 2020 foi a data do evento anunciado aqui no texto"]
        self.assertEqual(len(L.parse_questoes(solta)), 1)

    def test_codigo_interno_no_lugar_do_numero(self):         # CBMERJ 2023, ALEP 2024, CM Fortaleza 2024
        for codigo in ("NMCB109-00_08", "uestão NSCE016-00_06"):
            linhas = prova(range(1, 8))
            linhas[linhas.index("4")] = codigo
            self.assertEqual([x["numero"] for x in L.parse_questoes(linhas)], list(range(1, 8)))
            linhas = prova(range(1, 8))
            linhas[linhas.index("7")] = codigo                      # a última
            self.assertEqual(len(L.parse_questoes(linhas)), 7)

    def test_codigo_interno_ao_lado_do_numero_nao_conta(self):
        linhas = prova(range(1, 8))
        linhas.insert(linhas.index("4"), "NMCB109-00_08")           # o número 4 também foi impresso
        self.assertEqual([x["numero"] for x in L.parse_questoes(linhas)], list(range(1, 8)))
        linhas = prova([1, 2, 3, 6, 7])
        linhas.insert(linhas.index("6"), "NMCB109-00_08")           # falta mais de uma: não adivinha qual é
        self.assertEqual(len(L.parse_questoes(linhas)), 3)

    def test_questao_n_travessao_com_o_enunciado_na_linha_seguinte(self):       # IBGE 2021
        linhas = prova(range(1, 6))
        linhas[linhas.index("3")] = "Questão 3 – "
        self.assertEqual(len(L.parse_questoes(linhas)), 5)

    def test_numero_no_topo_da_coluna_nao_e_cabecalho(self):        # PM-CE 2021: "5" colado no cabeçalho
        texto = (312, 62, 452, 110, "Analise o seguinte texto humorístico:", 1, 0)
        self.assertTrue(L._numero_no_topo([(312, 45, 320, 56, "5 \n", 0, 0), texto], 0))
        self.assertFalse(L._numero_no_topo([(555, 45, 560, 56, "5 \n", 0, 0), texto], 0))      # número da página

    def test_sequencia_curta_demais_nao_inventa_questoes(self):
        self.assertEqual(L.parse_questoes(prova([7, 8])), [])


class TestBlocos(unittest.TestCase):
    def test_bloco_com_caixa_fora_da_pagina_e_corrigido(self):
        import pymupdf
        doc = pymupdf.open()
        pg = doc.new_page(width=595, height=842)
        pg.insert_text((312, 100), "11 (COD)", fontsize=10)
        pg.insert_text((312, 120), "Texto da questão onze", fontsize=10)
        blocos = L._blocos_da_pagina(pg)
        self.assertTrue(all(0 <= b[1] <= 842 for b in blocos))


class CapaDe2026(unittest.TestCase):
    """TRF5, TJRS notarial, Seplag-RJ 2026: "1", "2" e "5" sozinhos numa linha da capa."""
    def test_numeros_da_capa_nao_viram_questoes(self):
        from provas.core.extrator_fgv import parse_questoes
        capa = ["JUIZ FEDERAL SUBSTITUTO", "1", "(uma) folha de respostas.", "2", "(duas) horas após o início da prova é possível",
                "retirar-se da sala.", "Boa prova!"]
        qs = []
        for n in range(1, 6):
            qs += [str(n), f"Enunciado da questão {n} sobre o Ministério Público:"] + [f"({l}) opção {l} da {n};" for l in "ABCDE"]
        lidas = parse_questoes(capa + qs)
        self.assertEqual([q["numero"] for q in lidas], [1, 2, 3, 4, 5])
        self.assertEqual(lidas[0]["enunciado"], "Enunciado da questão 1 sobre o Ministério Público:")
        self.assertEqual(lidas[1]["alternativas"]["C"], "opção C da 2;")


class GabaritoDeOutroCargo(unittest.TestCase):
    def vincular(self, titulos, cargo, capa, url):
        from provas.bancas.fgv import vincular_gabarito
        blocos = [f"{t}\n" + "\n".join(f"{n}\n{'ABCDE'[(n + k) % 5]}" for n in range(1, 21)) for k, t in enumerate(titulos)]
        return vincular_gabarito("\n".join(blocos), "1", [cargo], capa, url)

    def test_tecnico_nao_serve_ao_analista(self):          # TJ-RJ 2025: o final igual dava nota 0,95
        capa = "TARDE\nANALISTA JUDICIÁRIO - SEM ESPECIALIDADE\nTIPO 1 – BRANCA"
        url = "http://x/analista-judiciario-sem-especialidade-ns-a01-se-tipo-1.pdf"
        v = self.vincular(["Técnico de Atividade Judiciária - Sem Especialidade - Tipo 1"], "analista-judiciario-sem-especialidade",
                          capa, url)
        self.assertIsNone(v.respostas)
        v = self.vincular(["Analista Judiciário - Sem Especialidade - Tipo 1"], "analista-judiciario-sem-especialidade", capa, url)
        self.assertEqual(v.confianca, "alta")

    def test_outra_especialidade_nao_serve(self):          # PBH 2023: só a seção de Computação pôde ser lida
        v = self.vincular(["AUDITOR INTERNO - CIÊNCIA DA COMPUTAÇÃO - Tipo 1"], "Auditor Interno - Direito - Manhã",
                          "AUDITOR INTERNO\nDIREITO\nTIPO 1 – BRANCA", "http://x/auditor-interno-direitocns103-tipo-1.pdf")
        self.assertIsNone(v.respostas)

    def test_titulo_mais_comprido_que_o_da_pagina_serve(self):     # STN 2024
        v = self.vincular(["AUDITOR FEDERAL DE FINANÇAS E CONTROLE - CONTÁBIL - Tipo 1"], "Área Contábil",
                          "SECRETARIA DO TESOURO NACIONAL\nÁREA CONTÁBIL\nTIPO 1", "http://x/area-contabilcns103-tipo-1.pdf")
        self.assertTrue(v.respostas)

    def test_degrau_da_carreira_nao_e_outra_especialidade(self):    # PC-RJ 2021: a capa não diz "de 3ª Classe"
        capa, url = "TARDE\nPERITO LEGISTA\nPROVA ESCRITA OBJETIVA - NÍVEL SUPERIOR\nTIPO 1", "http://x/perito_legista_tipo_1.pdf"
        self.assertTrue(self.vincular(["Perito Legista de 3ª Classe - Tipo 1"], "Edital nº 05 - Perito Legista", capa, url).respostas)
        v = self.vincular(["Técnico Policial de Necropsia de 3ª Classe - Tipo 1"], "Edital nº 05 - Perito Legista", capa, url)
        self.assertIsNone(v.respostas)

    def test_metade_do_titulo_igual_nao_basta(self):       # Câmara 2023: a seção da Área XIII não pôde ser lida
        capa = "CÂMARA DOS DEPUTADOS\nTARDE\nCONSULTOR LEGISLATIVO\nÁREA XIII\nTIPO 1 – BRANCA"
        cargo, url = "Analista Legislativo / Consultoria - Consultor Legislativo Área XIII (Tarde)", "http://x/area-xiii-t1-tarde.pdf"
        self.assertIsNone(self.vincular(["Analista Legislativo - Informática Legislativa - Tipo 1"], cargo, capa, url).respostas)
        v = self.vincular(["Analista Legislativo-Consultoria - Consultor Legislativo - Área XIII - Tipo 1"], cargo, capa, url)
        self.assertEqual(v.confianca, "alta")

    def test_so_o_comeco_do_titulo_igual_nao_basta(self):      # Câmara 2023: nota 0,9 no gabarito de outro edital
        capa = "CÂMARA DOS DEPUTADOS\nTARDE\nANALISTA LEGISLATIVO\nMÉDICO - ÁREA MEDICINA DE\nEMERGÊNCIA\nTIPO 1 – BRANCA"
        cargo, url = "Analista Legislativo - Médico – Área Medicina de Emergência (Tarde)", "http://x/medico-area-medicina-de-emergencia.pdf"
        for outro in ("Técnica Legislativa", "Contador"):
            self.assertIsNone(self.vincular([f"Analista Legislativo - {outro} - Tipo 1"], cargo, capa, url).respostas, outro)
        v = self.vincular(["Analista Legislativo - Médico - Área Medicina de Emergência - Tipo 1",
                           "Analista Legislativo - Médico - Área Medicina do Trabalho - Tipo 1"], cargo, capa, url)
        self.assertEqual(v.rotulo, "Analista Legislativo - Médico - Área Medicina de Emergência")

    def test_mesma_area_com_outra_terminacao_serve(self):       # TJ-MS 2025: a prova diz "Enfermagem"
        v = self.vincular(["Técnico de Nível Superior - Enfermeiro - Tipo 1"], "Técnico de Nível Superior - Enfermagem",
                          "TRIBUNAL DE JUSTIÇA\nTÉCNICO DE NÍVEL SUPERIOR\nENFERMAGEM\nTIPO 1", "http://x/tecnico-enfermagem.pdf")
        self.assertTrue(v.respostas)

    def test_letra_minuscula_no_meio_das_respostas(self):
        from provas.bancas.fgv import secoes_do_gabarito
        letras = list("ABCDEABCDEABCDEABCDE")
        letras[5] = "a"
        texto = "Cargo X - TIPO 1\n" + "\n".join(map(str, range(1, 21))) + "\n" + "\n".join(letras)
        (secao,) = secoes_do_gabarito(texto)
        self.assertEqual((len(secao[3]), secao[3][6].letra), (20, "A"))


class GabaritoPorSexo(unittest.TestCase):
    """PM-CE 2021 e PM-RJ 2024: a seção diz "Soldado - Masculino", e a capa não fala em sexo."""

    @staticmethod
    def _vincular(secoes, capa="SOLDADO DA PM-CE\nTipo 1", cargo="Soldado"):
        from unittest import mock
        from provas.bancas import fgv
        from provas.core.models import GabaritoItem
        feitas = [(r, "1", None, {n: GabaritoItem(l) for n, l in enumerate(letras, 1)}, None) for r, letras in secoes]
        with mock.patch.object(fgv, "secoes_do_gabarito", lambda t: feitas):
            v = fgv.vincular_gabarito("", "1", cargo, capa, None)
        return "".join(i.letra for i in v.respostas.values()) if v.respostas else None

    def test_mesmas_respostas_sao_uma_prova_so(self):
        self.assertEqual(self._vincular([("Soldado Policial Militar - Feminino", "ABCDEA"),
                                         ("Soldado Policial Militar - Masculino", "ABCDEA")]), "ABCDEA")
        self.assertEqual(self._vincular([("Soldado Policial Militar - Masculino", "ABCDEA")],
                                        "SOLDADO POLICIAL MILITAR CLASSE C\nTIPO 1", "Soldado Policial Militar Classe C"), "ABCDEA")

    def test_respostas_diferentes_nao_sao_escolhidas(self):
        self.assertIsNone(self._vincular([("Soldado Policial Militar - Feminino", "ABCDEA"),
                                          ("Soldado Policial Militar - Masculino", "EEEEEE")]))

    def test_capa_que_diz_o_sexo_continua_valendo(self):
        from provas.bancas.fgv import _sem_sexo_no_titulo
        s = [("Soldado - Masculino", "1", None, {}, None)]
        self.assertEqual(_sem_sexo_no_titulo(s, ["Soldado", "SOLDADO FEMININO"]), s)


class GabaritoDoOutroTurno(unittest.TestCase):
    """Câmara dos Deputados 2023: mesmo cargo de manhã e à tarde, e o turno só aparece no nome do PDF de gabarito."""
    CAPA = "CÂMARA DOS DEPUTADOS\nMANHÃ\nCONSULTOR LEGISLATIVO ÁREA I\nTIPO 1 – BRANCA"

    def test_turno_no_nome_do_arquivo(self):
        from provas.bancas.fgv import turno_do_arquivo
        for nome, turno in (("tardecamara-edital-4-tarde.pdf", "tarde"), ("manhacamara-edital-4.pdf", "manha"),
                            ("gabarito-manh%C3%A3.pdf", "manha"), ("gabarito-manha-e-tarde.pdf", None),
                            ("lingua-alemanha.pdf", None), ("gabarito.pdf", None)):
            self.assertEqual(turno_do_arquivo("http://x/" + nome), turno, nome)

    def test_recusa_so_o_turno_contrario(self):
        from provas.bancas.fgv import outro_turno
        self.assertTrue(outro_turno("http://x/edital-4-tarde.pdf", "Consultor", self.CAPA).conflito)
        self.assertTrue(outro_turno("http://x/edital-4-tarde.pdf", "Consultor (Manhã)", ""))
        self.assertIsNone(outro_turno("http://x/edital-4-manha.pdf", "Consultor", self.CAPA))
        self.assertIsNone(outro_turno("http://x/edital-4.pdf", "Consultor", self.CAPA))
        self.assertIsNone(outro_turno("http://x/edital-4-tarde.pdf", "Consultor", "CONSULTOR"))

    def test_nota_maior_vence_confianca_quando_as_respostas_sao_de_outra_prova(self):
        from provas.core.models import GabaritoItem, QuestaoLida, VinculoGabarito
        from provas.pipeline import escolher_gabarito
        qs = [QuestaoLida(n, f"e{n}", {l: f"{l}{n}" for l in "ABCDE"}) for n in range(1, 21)]
        gabs = [SimpleNamespace(url=u, tipo_doc="gabarito_def", v=(letras, nota, conf)) for u, letras, nota, conf in
                (("certo", "ABCDE" * 4, 1.0, "media"), ("outro", "BCDEA" * 4, 0.9, "alta"))]

        class Banca:
            def vincular_gabarito(self, doc, cargo, textos):
                letras, nota, conf = textos[0][0].v
                return VinculoGabarito({n: GabaritoItem(letras[n - 1]) for n in range(1, 21)}, "Cargo", nota, None, conf)
        self.assertEqual(escolher_gabarito(Banca(), SimpleNamespace(cargo="Cargo"), qs, gabs, lambda g: None)[0][2], "certo")

    def test_dois_gabaritos_iguais_no_titulo_e_diferentes_nas_respostas_avisam(self):
        from provas.core.models import GabaritoItem, QuestaoLida, VinculoGabarito
        from provas.pipeline import escolher_gabarito
        qs = [QuestaoLida(n, f"e{n}", {l: f"{l}{n}" for l in "ABCDE"}) for n in range(1, 21)]

        def escolher(*letras):
            gabs = [SimpleNamespace(url=f"http://x/{k}.pdf", tipo_doc="gabarito_def", letras=x) for k, x in enumerate(letras)]

            class Banca:
                def vincular_gabarito(self, doc, cargo, textos):
                    return VinculoGabarito({n: GabaritoItem(textos[0][0].letras[n - 1]) for n in range(1, 21)}, "Cargo", 0.95, None, "alta")
            return escolher_gabarito(Banca(), SimpleNamespace(cargo="Cargo"), qs, gabs, lambda g: None)[1]
        self.assertEqual(len(escolher("ABCDE" * 4, "BCDEA" * 4)), 1)
        self.assertEqual(escolher("ABCDE" * 4, "BBCDE" + "ABCDE" * 3), [], "retificação de uma questão não é outra prova")


if __name__ == "__main__":
    unittest.main()


class TestUmSoltoNaoImpedeSequencia(unittest.TestCase):
    def test_numero_1_solto_e_prova_comecando_na_41(self):
        linhas = ["1", "item de lista", "(A) um", "(B) dois"] + prova(range(41, 46))
        q = L.parse_questoes(linhas)
        self.assertEqual([x["numero"] for x in q], [41, 42, 43, 44, 45])
