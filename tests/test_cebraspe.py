import tempfile
import unittest
from pathlib import Path

from provas.bancas import cebraspe as C


def pdf(paginas):
    """PDF de teste: paginas = [[(x, y, texto, tamanho), ...], ...]."""
    import pymupdf
    doc = pymupdf.open()
    for linhas in paginas:
        pg = doc.new_page(width=595, height=842)
        for x, y, texto, tam in linhas:
            pg.insert_text((x, y), texto, fontsize=tam)
    caminho = Path(tempfile.mkdtemp()) / "t.pdf"
    doc.save(caminho)
    return caminho


class Descricoes(unittest.TestCase):
    def test_tipo_e_chave(self):
        self.assertEqual(C.classificar("PROVA OBJETIVA – CONHECIMENTOS ESPECÍFICOS – CARGO 1"), "prova_objetiva")
        self.assertEqual(C.classificar("Caderno de provas - Conhecimentos Básicos - cargo 3: auditor"), "prova_objetiva")
        self.assertEqual(C.classificar("GABARITO DEFINITIVO – CONHECIMENTOS ESPECÍFICOS – CARGO 1"), "gabarito_def")
        self.assertEqual(C.classificar("Gabaritos oficiais preliminares"), "gabarito_prelim")
        self.assertEqual(C.classificar("PROVA DISCURSIVA – CARGO 1"), "prova_outra")
        # regressão: provas de defensor, procurador e juiz eram descartadas por causa de "ESCRITA"
        self.assertEqual(C.classificar("PROVA ESCRITA OBJETIVA (P1)"), "prova_objetiva")
        self.assertEqual(C.classificar("PROVAS OBJETIVAS E DISCURSIVA – CARGO 15: ASSESSOR JURÍDICO"), "prova_objetiva")
        self.assertEqual(C.chave("GABARITO DEFINITIVO - PROVA ESCRITA OBJETIVA (P1)"), C.chave("PROVA ESCRITA OBJETIVA (P1)"))
        self.assertEqual(C.classificar("PROVA ESCRITA ESPECÍFICA (P2)"), "prova_outra")
        self.assertEqual(C.classificar("PROVA OBJETIVA - CURSO DE FORMAÇÃO"), "prova_outra")
        self.assertEqual(C.classificar("PADRÃO DEFINITIVO DE RESPOSTA – PROVA DISCURSIVA – CARGO 1"), "outro")
        self.assertEqual(C.classificar("GABARITO DEFINITIVO - PROVA DE VERIFICAÇÃO DE APRENDIZAGEM"), "outro")
        self.assertEqual(C.chave("PROVA OBJETIVA – CONHECIMENTOS ESPECÍFICOS – CARGO 1"),
                         C.chave("GABARITO DEFINITIVO – CONHECIMENTOS ESPECÍFICOS – CARGO 1 - ATUALIZADO"))
        self.assertEqual(C.chave("GABARITO DEFINITIVO - PROVA OBJETIVA - CARGO 2"), "CARGO 2")
        self.assertEqual(C.chave("PROVA OBJETIVA - CARGO 2: ANALISTA BANCÁRIO 1"), "CARGO 2")

    def test_capa_e_discursiva_ficam_fora_dos_itens(self):
        linhas = [(0, 0, 50, 10, "1 Ao receber este caderno de provas, confira"), (0, 0, 50, 20, "2 Durante a realização"),
                  (2, 0, 50, 10, "1 O item de verdade."), (2, 0, 50, 20, "2 Outro item."),
                  (3, 0, 50, 10, "-- PROVA DISCURSIVA --"), (3, 0, 50, 20, "Nesta prova, faça o que se pede")]
        self.assertEqual([l[4] for l in C._so_a_objetiva(linhas)], ["1 O item de verdade.", "2 Outro item."])

    def test_pareamento_tolerante_mas_unico(self):
        gabs = {"PRE-REQUISITO EM CIRURGIA GERAL", "PEDIATRIA", "ACESSO DIRETO"}
        self.assertEqual(C.parear("RE-REQUISITO EM CIRURGIA GERAL", gabs), "PRE-REQUISITO EM CIRURGIA GERAL")
        self.assertEqual(C.parear("PRE-REQUISITO EM PEDIATRIA", gabs), "PEDIATRIA")
        self.assertIsNone(C.parear("CARGO 14", {"CONHECIMENTOS ESPECIFICOS - CARGO 14", "CARGO 13"}))

    def test_cargos_citados(self):
        self.assertEqual(C.numeros_de_cargo("CONHECIMENTOS BÁSICOS PARA OS CARGOS 13 E 14"), ({13, 14}, set(), False))
        self.assertEqual(C.numeros_de_cargo("CONHECIMENTOS BÁSICOS PARA OS CARGOS 1 AO 5")[0], {1, 2, 3, 4, 5})
        self.assertEqual(C.numeros_de_cargo("BÁSICOS PARA OS CARGOS DE NÍVEL SUPERIOR, EXCETO CARGO 1"),
                         (set(), {1}, True))

    def test_documentos_casam_prova_e_gabarito(self):
        arq = lambda d, n: {"nomeArquivo": n, "descricaoArquivo": d, "tipoExtensaoArquivo": "_.pdf",
                            "dataArquivoObj": "2025-08-01T10:00:00"}
        evento = {"eventoURL": "TJ_AM_19", "eventoCargos": [{"area": "Cargo 14: Analista Judiciário"}],
                  "arquivosGabarito": [
                      arq("PROVA OBJETIVA - CARGO 14", "p14.pdf"),
                      arq("PROVA OBJETIVA - CARGO 5", "p5.pdf"),
                      arq("PROVA OBJETIVA - CARGO 1 - VERSÃO AMPLIADA", "amp.pdf"),
                      arq("GABARITO DEFINITIVO - PROVA OBJETIVA - CONHECIMENTOS BÁSICOS PARA OS CARGOS 13 E 14", "gb.pdf"),
                      arq("GABARITO DEFINITIVO - PROVA OBJETIVA - CONHECIMENTOS BÁSICOS PARA OS CARGOS DE NÍVEL "
                          "SUPERIOR, EXCETO CARGO 1", "gns.pdf"),
                      arq("GABARITO DEFINITIVO - PROVA OBJETIVA - CONHECIMENTOS ESPECÍFICOS - CARGO 14", "ge14.pdf"),
                      arq("GABARITO DEFINITIVO - PROVA OBJETIVA - CONHECIMENTOS ESPECÍFICOS - CARGO 5", "ge5.pdf")],
                  "arquivosEdital": []}
        docs = C.documentos_do_evento(evento)
        self.assertFalse(any("amp.pdf" in d.url for d in docs))          # versão de acessibilidade fora
        provas = {d.url.rsplit("/", 1)[1]: d for d in docs if d.tipo_doc == "prova_objetiva"}
        self.assertEqual(provas["p14.pdf"].cargo, "Cargo 14: Analista Judiciário")
        gabs = [d for d in docs if d.tipo_doc == "gabarito_def"]
        ceb = C.Cebraspe()
        nomes = lambda p: sorted(g.url.rsplit("/", 1)[1] for grupo in ceb.gabaritos_do_caderno(p, gabs) for g in grupo)
        self.assertEqual(nomes(provas["p14.pdf"]), ["gb.pdf", "ge14.pdf"])     # básicos dos cargos 13 e 14 + específicos
        self.assertEqual(nomes(provas["p5.pdf"]), ["ge5.pdf", "gns.pdf"])      # o genérico "exceto cargo 1" serve ao 5


class Gabarito(unittest.TestCase):
    def test_blocos_com_lixo_e_pares(self):
        texto = ("EDITAL Nº 1 Aplicação: 27/07/2025 Página 1 de 20 51 52 53 54 C E X C 0 0 0 0 "
                 "Item 55 56 Gabarito E C Obs.: ( X ) item anulado")
        self.assertEqual(C.ler_respostas(texto), {51: "C", 52: "E", 53: "X", 54: "C", 55: "E", 56: "C"})
        pares = " ".join(f"{n} {'A' if n % 2 else 'D'}" for n in range(1, 13))
        self.assertEqual(C.ler_respostas(pares)[12], "D")

    def test_resposta_escrita_no_item(self):
        texto = ("GABARITO DEFINITIVO Acerca de gestão, julgue o item. 1 B0703445 - CORRETO | A EAP organiza o escopo. "
                 + " ".join(f"{n} B07034{n:02d} – ERRADO | Item {n}." for n in range(2, 7))
                 + " 7 J2418160 – CORRETO - ANULADO | Um quarto das vagas.")
        r = C.ler_respostas(texto)
        self.assertEqual((r[1], r[2], r[7]), ("C", "E", "X"))
        self.assertEqual(C.PREFIXO_RESPOSTA.sub("", "J2418160 – CORRETO - ANULADO | Um quarto das vagas."),
                         "Um quarto das vagas.")
        docs = C.documentos_do_evento({"eventoURL": "AGSUS_25", "eventoCargos": [], "arquivosEdital": [],
                                       "arquivosGabarito": [{"nomeArquivo": "x.pdf", "tipoExtensaoArquivo": "_.pdf",
                                                             "descricaoArquivo": "PROVA E GABARITO DEFINITIVO – "
                                                                                 "CONHECIMENTOS ESPECÍFICOS - CARGO 1"}]})
        self.assertEqual(sorted(d.tipo_doc for d in docs), ["gabarito_def", "prova_objetiva"])   # o mesmo PDF

    def test_pela_posicao_marca_faltando_so_perde_um_item(self):
        linhas = []
        for k, n in enumerate(range(21, 31)):
            x = 60 + 26 * k
            linhas.append((x, 300, str(n), 8))
            if n != 29:                                    # a marca do 29 não existe no PDF
                linhas.append((x, 312, "C" if n % 2 else "E", 8))
        resp = C.ler_respostas_pdf(pdf([linhas]))
        self.assertEqual(sorted(resp), [21, 22, 23, 24, 25, 26, 27, 28, 30])
        self.assertEqual((resp[28], resp[30]), ("E", "E"))
        g = C.gabarito_de_respostas({1: "C", 2: "X"})
        self.assertEqual((g[1].letra, g[2].letra, g[2].status), ("C", None, "anulada"))


class Caderno(unittest.TestCase):
    def test_certo_errado_com_comando_e_numeracao_que_nao_comeca_em_1(self):
        linhas = [(430, 32, "CEBRASPE – PF – Edital: 2025", 9),
                  (28, 70, "-- CONHECIMENTOS ESPECÍFICOS --", 10),
                  (28, 90, "Com fundamento na Lei n.º 8.429/1992, julgue os itens", 10),
                  (28, 102, "subsequentes.", 10),
                  (28, 118, "51 Constitui ato de improbidade a dispensa indevida", 10),
                  (46, 130, "de licitação com perda patrimonial efetiva.", 10),
                  (28, 146, "52 A ação de improbidade prescreve em oito anos.", 10),
                  (28, 170, "Acerca do processo penal, julgue os itens a seguir.", 10),
                  (28, 186, "53 O inquérito policial é dispensável.", 10),
                  (28, 210, "1", 10)]                      # número de linha de texto: não é item
        questoes = C.ler_caderno_pdf(pdf([linhas]))[1]
        self.assertEqual([q["numero"] for q in questoes], [51, 52, 53])
        self.assertEqual(questoes[0]["enunciado"],
                         "Constitui ato de improbidade a dispensa indevida de licitação com perda patrimonial efetiva.")
        self.assertIn("Lei n.º 8.429/1992", questoes[1]["apoio"])
        self.assertEqual(questoes[2]["apoio"], "Acerca do processo penal, julgue os itens a seguir.")
        self.assertEqual(questoes[2]["alternativas"], {"C": "Certo", "E": "Errado"})

    def test_multipla_escolha(self):
        linhas = [(35, 58, "QUESTÃO 1", 7), (28, 80, "Assinale a opção correta acerca do furto.", 10)]
        y = 100
        for letra in "ABCDE":
            linhas += [(28, y, letra, 10), (47, y, f"Opção {letra} primeira linha", 10),
                       (47, y + 12, f"continuação {letra}.", 10)]
            y += 30
        linhas += [(35, y + 10, "QUESTÃO 2", 7), (28, y + 30, "Segunda questão?", 10)]
        y += 50
        for letra in "ABCDE":
            linhas += [(28, y, f"{letra} Alternativa {letra}.", 10)]
            y += 14
        linhas += [(35, y + 10, "QUESTÃO 3", 7), (28, y + 30, "Terceira?", 10)]
        y += 50
        for letra in "ABCDE":
            linhas += [(28, y, f"{letra} Item {letra}.", 10)]
            y += 14
        formato, questoes = C.ler_caderno_pdf(pdf([linhas]))
        self.assertEqual(formato, "multipla")
        self.assertEqual([q["numero"] for q in questoes], [1, 2, 3])
        self.assertEqual(questoes[0]["alternativas"]["B"], "Opção B primeira linha continuação B.")
        self.assertEqual(questoes[1]["enunciado"], "Segunda questão?")
        self.assertEqual(sorted(questoes[2]["alternativas"]), list("ABCDE"))

    def _prova_justificada(self, titulo="JUSTIFICATIVAS"):
        """Três questões no formato da SEPLAD-DF 2022: a justificativa vem logo depois da última alternativa."""
        linhas, y = [], 60
        def por(x, texto):
            nonlocal y
            linhas.append((x, y, texto, 10))
            y += 12
        por(28, "Texto CB1A1-I")
        por(28, "O federalismo é um contrato entre os entes.")
        for n, rotulo, enunciado, certa in ((1, 1, "Conforme o texto CB1A1-I, o federalismo é", "C"),
                                            (2, 22, "A competência para legislar sobre direito penal é", "A"),
                                            (3, 3, "Assinale a opção correta acerca do habeas corpus.", "D")):
            por(51, f"Questão {rotulo}")
            por(28, enunciado)
            for letra in "ABCD":
                por(28, f"{letra} opção {letra} da questão {n}.")
            por(28, titulo if n != 3 else "Espaço livreA - 1 Remédios.Errado. Não cabe.*/")
            for letra in "ABCD" if n != 3 else "BCD":
                v = ("2.2_CERTO, pois" if letra == certa else "2.2Errado, pois") if n == 2 else \
                    f"4 Tópico do edital._Item {'correto' if letra == certa else 'incorreto'}. O texto"
                por(28, f"{letra} - {v} o item certo é outro.*/")
        return pdf([linhas])

    def test_justificativas_da_banca_ficam_fora_da_alternativa(self):
        # regressão (SEPLAD-DF 2022): a justificativa entrava na última alternativa, letras soltas da prova passavam
        # por gabarito e "Questão 344" no lugar de 34 perdia o resto do caderno
        caminho = self._prova_justificada()
        questoes = C.ler_caderno_pdf(caminho)[1]
        self.assertEqual([q["numero"] for q in questoes], [1, 2, 3])
        for q in questoes:
            self.assertEqual(q["alternativas"], {x: f"opção {x} da questão {q['numero']}." for x in "ABCD"})
        self.assertEqual([q["resposta"] for q in questoes], ["C", "A", "D"])
        self.assertIn("federalismo", questoes[0]["apoio"])
        self.assertIsNone(questoes[1]["apoio"])             # direito penal não usa o texto de português

    def test_justificativa_colada_e_com_marca_de_fim(self):
        # a justificativa no meio da linha entregava a resposta no enunciado, e o que vinha antes de "<FimJust>" virava texto de apoio
        textos = ["Julgue os itens a seguir, acerca do controle de constitucionalidade.",
                  "1 O STF julga a ADI.JUSTIFICATIVA - Certo. Está na Constituição.",
                  "2 O decreto pode criar tributo.",
                  "JUSTIFICATIVA - INCORRETO. Só a lei cria tributo.<FimJust>",
                  "Com base na Lei n.º 9.784/1999, julgue os próximos itens.",
                  "3 O recurso independe de caução.",
                  "JUSTIFICATIVA - CORRETO. É a regra da lei.<FimJust>"]
        questoes = C.ler_caderno_pdf(pdf([[(28, 60 + 14 * i, t, 10) for i, t in enumerate(textos)]]))[1]
        self.assertEqual([(q["numero"], q["enunciado"], q["resposta"]) for q in questoes],
                         [(1, "O STF julga a ADI.", "C"), (2, "O decreto pode criar tributo.", "E"), (3, "O recurso independe de caução.", "C")])
        self.assertIn("constitucionalidade", questoes[1]["apoio"])
        self.assertIn("9.784", questoes[2]["apoio"])
        self.assertNotIn("tributo", questoes[2]["apoio"])

    def test_resposta_da_justificativa_so_quando_e_inequivoca(self):
        r = C.resposta_das_justificativas
        self.assertEqual(r(["A - Errado. x*/", "B - CERTO Segundo a lei*/"], "AB"), "B")
        self.assertEqual(r(["||A|| - INCORRETA. x*/ ||B|| CORRETA. y*/"], "AB"), "B")
        self.assertEqual(r(["QUESTÃO ANULADA"], "AB"), "X")
        self.assertIsNone(r(["A - CERTO. x*/", "B - CERTO. y*/"], "AB"))         # duas certas
        self.assertIsNone(r(["A - Errado. x*/", "B - CERTO. y*/"], "ABC"))       # falta a C
        self.assertIsNone(r(["A - Errado. x*/", "B - a tese vence*/"], "AB"))    # sem veredito

    def test_definitivo_publicado_por_partes(self):
        arq = lambda d, n: {"nomeArquivo": n, "descricaoArquivo": d, "tipoExtensaoArquivo": "_.pdf",
                            "dataArquivo": "01/05/2023"}
        prova = arq("PROVA OBJETIVA (P1 E P2) E GABARITO PRELIMINAR COM JUSTIFICATIVAS - CARGO 2", "p.pdf")
        p1 = arq("GABARITO DEFINITIVO - CONHECIMENTOS BÁSICOS (PROVA OBJETIVA P1) - CARGO 2", "g1.pdf")
        p2 = arq("GABARITO DEFINITIVO - CONHECIMENTOS ESPECÍFICOS (PROVA OBJETIVA P2) - CARGO 2", "g2.pdf")
        outro = arq("GABARITO DEFINITIVO - CONHECIMENTOS ESPECÍFICOS (PROVA OBJETIVA P2) - CARGO 1", "g3.pdf")

        def definitivos(*arquivos):
            docs = C.documentos_do_evento({"eventoURL": "X", "arquivosGabarito": list(arquivos)})
            return sorted(d.url[-6:] for d in docs if d.tipo_doc == "gabarito_def" and getattr(d, "donos", None))
        self.assertEqual(definitivos(prova, p1, p2, outro), ["g1.pdf", "g2.pdf"])
        self.assertEqual(definitivos(prova, p1, outro), [])          # falta a P2 deste cargo: fica o preliminar

    def test_caderno_de_provas_objetivas_e_discursiva_com_gabarito_em_partes(self):       # MP-CE 2019
        arq = lambda d, n: {"nomeArquivo": n, "descricaoArquivo": d, "tipoExtensaoArquivo": "_.pdf"}
        docs = C.documentos_do_evento({"eventoURL": "X", "arquivosGabarito": [
            arq("CADERNO DE PROVAS OBJETIVAS E DISCURSIVA - CARGO 5", "p5.pdf"),
            arq("CADERNO DE PROVAS OBJETIVAS E DISCURSIVA - CARGO 9", "p9.pdf"),
            arq("GABARITO DEFINITIVO - CONHECIMENTOS BÁSICOS - CARGOS 1 A 8", "gb.pdf"),
            arq("GABARITO DEFINITIVO - CONHECIMENTOS ESPECÍFICOS - CARGO 5", "g5.pdf"),
            arq("GABARITO DEFINITIVO - CONHECIMENTOS ESPECÍFICOS - CARGO 9", "g9.pdf")]})
        p5 = next(d for d in docs if d.url.endswith("p5.pdf"))
        self.assertEqual(sorted(d.url[-6:] for d in docs if (p5.cargo, p5.capa) in getattr(d, "donos", ())), ["g5.pdf", "gb.pdf"])

    def test_definitivo_que_contradiz_as_justificativas_e_recusado(self):
        from unittest import mock
        banca, doc = C.Cebraspe(), C.Documento(tipo_doc="prova_objetiva", url="u", rotulo="r", cargo="c", capa="k")
        gab = C.Documento(tipo_doc="gabarito_def", url="g", rotulo="g")
        gab.donos = {("c", "k")}
        banca._justificadas["u"] = {n: "A" for n in range(1, 21)}
        for letra, aceito in (("A", True), ("B", False)):
            with mock.patch.object(C, "ler_respostas_pdf", return_value={n: letra for n in range(1, 21)}):
                self.assertEqual(bool(banca.vincular_gabarito(doc, "c", [(gab, "x")]).respostas), aceito)


class ProvaJaComAsRespostas(unittest.TestCase):
    """AGSUS 2025 e 2026: o único arquivo é o caderno com a resposta impressa em cada item."""

    def _pdf(self, paginas):
        import tempfile
        from pathlib import Path
        import pymupdf
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        doc = pymupdf.open()
        for linhas in paginas:
            pagina = doc.new_page()
            for x, y, t in linhas:
                pagina.insert_text((x, y), t, fontsize=9)
        destino = Path(pasta.name) / "p.pdf"
        doc.save(str(destino))
        return destino

    def test_item_com_barra(self):
        from provas.bancas.cebraspe import ler_caderno_pdf, ler_respostas_pdf
        marcas = ["CORRETO", "B0702397 - ERRADO", "ERRADO - ANULADO", "ALTERADO PARA ERRADO", "CORRETO", "ERRADO"]
        linhas, y = [(200, 40, "GABARITO DEFINITIVO"), (76, 60, "CONHECIMENTOS ESPECÍFICOS")], 90
        for n, marca in enumerate(marcas, 1):
            if n == 4:
                linhas.append((46, y, "Um paciente procurou a unidade de saúde do seu bairro."))      # parágrafo recuado
                y += 12
            linhas += [(28, y, f"Acerca do tema {n}, julgue o item a seguir."), (28, y + 15, str(n)),
                       (46, y + 15, f"{marca} | O texto do item {n} começa"), (46, y + 26, "e termina aqui.")]
            y += 50
        pdf = self._pdf([linhas])
        tipo, questoes = ler_caderno_pdf(pdf)
        self.assertEqual((tipo, [q["numero"] for q in questoes]), ("certo_errado", [1, 2, 3, 4, 5, 6]))
        for q in questoes:
            self.assertEqual(q["enunciado"], f"O texto do item {q['numero']} começa e termina aqui.")
            self.assertTrue(q["apoio"].endswith(f"Acerca do tema {q['numero']}, julgue o item a seguir."))
        self.assertTrue(questoes[3]["apoio"].startswith("Um paciente"))
        self.assertEqual("".join(ler_respostas_pdf(pdf)[n] for n in range(1, 7)), "CEXECE")

    def test_item_rotulado(self):
        from provas.bancas.cebraspe import ler_itens_rotulados
        texto = "BLOCO I\n" + "".join(
            f"ITEM {n}\nGABARITO: {r}\nNo caso, a Lei n.º {n} vale.\nCONSIDERANDO O CASO, JULGUE O ITEM A SEGUIR.\nO texto\ndo item {n}.\n"
            for n, r in enumerate(["CERTO", "ERRADO", "ANULADO", "CERTO", "ERRADO"], 1))
        questoes = ler_itens_rotulados(texto)
        self.assertEqual("".join(q["resposta"] for q in questoes), "CEXCE")
        self.assertEqual(questoes[1]["enunciado"], "O texto do item 2.")
        self.assertEqual(questoes[1]["apoio"], "No caso, a Lei n.º 2 vale. CONSIDERANDO O CASO, JULGUE O ITEM A SEGUIR.")
        self.assertEqual(ler_itens_rotulados(texto.replace("ITEM 3", "ITEM 9")), [])        # numeração não fecha


if __name__ == "__main__":
    unittest.main()
