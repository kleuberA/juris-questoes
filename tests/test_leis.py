import unittest

from provas.enrich.leis import _confere, candidatos, dividir

# Trechos no formato das páginas do Planalto (redação antiga riscada, nota na linha seguinte, rubrica de seção)
HTML = """<html><body>
<p align="center">LEI Nº 8.112, DE 11 DE DEZEMBRO DE 1990</p>
<p>Dispõe sobre o regime jurídico dos servidores.</p>
<p><a name="art5"></a>Art. 5<sup>o</sup> São requisitos básicos para investidura em cargo público:</p>
<p>I - a nacionalidade brasileira;</p>
<p>II - o gozo dos direitos políticos;</p>
<p>§ 1<sup>o</sup> As atribuições do cargo podem justificar a exigência de outros requisitos.</p>
<p ALIGN="CENTER">Subseção I</p>
<p ALIGN="CENTER">Da Ajuda de Custo</p>
<p><strike>Art. 53. A ajuda-de-custo destina-se a compensar as despesas.</strike></p>
<p>Art.&nbsp;53.&nbsp;&nbsp;A ajuda de custo destina-se a compensar as despesas de instalação
do servidor. <a href="L9527.htm">(Redação dada pela Lei nº 9.527, de 10.12.97)</a></p>
<p>XIX - recusar-se a atualizar seus dados cadastrais. <a>(Incluído pela Lei nº 9.527,<br>de 10.12.97</a></p>
<p>)</p>
<p>Parágrafo único. A vedação não se aplica nos seguintes casos:</p>
<p>a) participação em conselhos;</p>
<p>Art. 54. (Revogado pela Lei nº 9.527, de 10.12.97)</p>
<p>Art. 1.022-A. Texto do artigo com milhar.</p>
<p><span><a name="art1023"></a>Art.
        1.023.&nbsp; Quebra de linha do código-fonte no meio do rótulo.</span></p>
<p>Este texto não substitui o publicado no DOU de 12.12.1990</p>
<p>Art. 99. Não deve entrar.</p>
</body></html>"""


class TestDividir(unittest.TestCase):
    def setUp(self):
        self.us = dividir(HTML, "lei:8112:1990")
        self.chaves = [(u.artigo, u.paragrafo, u.inciso, u.alinea, u.vigente) for u in self.us]

    def test_estrutura(self):
        self.assertEqual(self.chaves, [
            ("5", None, None, None, True), ("5", None, "I", None, True), ("5", None, "II", None, True),
            ("5", "1", None, None, True),
            ("53", None, None, None, False), ("53", None, None, None, True),
            ("53", None, "XIX", None, True), ("53", "unico", None, None, True), ("53", "unico", None, "a", True),
            ("54", None, None, None, False), ("1022-A", None, None, None, True), ("1023", None, None, None, True)])

    def test_rubrica_nao_entra_no_texto(self):
        self.assertEqual(self.us[3].texto, "§ 1o As atribuições do cargo podem justificar a exigência de outros requisitos.")

    def test_notas(self):
        u = self.us[5]
        self.assertEqual(u.texto, "Art. 53. A ajuda de custo destina-se a compensar as despesas de instalação do servidor.")
        self.assertEqual((u.alterado_por, u.ano_nota), ("lei:9527:1997", 1997))
        xix = self.us[6]       # nota quebrada em duas linhas, fecha na linha seguinte
        self.assertEqual(xix.texto, "XIX - recusar-se a atualizar seus dados cadastrais.")
        self.assertIn("Incluído", xix.nota)


class TestFonte(unittest.TestCase):
    def test_candidatos(self):
        self.assertIn("https://www.planalto.gov.br/ccivil_03/leis/l8112cons.htm", candidatos("lei:8112:1990"))
        self.assertIn("https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2021/lei/l14133.htm",
                      candidatos("lei:14133:2021"))
        self.assertIn("https://www.planalto.gov.br/ccivil_03/leis/lcp/lcp101.htm", candidatos("lc:101:2000"))
        self.assertEqual(candidatos("ce:tocantins"), [])

    def test_pagina_em_utf16(self):
        from provas.enrich.leis import _texto_html
        self.assertTrue(_confere("lei:8112:1990", _texto_html(HTML.encode("utf-16"))))

    def test_confere_o_numero(self):
        self.assertTrue(_confere("lei:8112:1990", HTML))
        self.assertFalse(_confere("lei:8213:1991", HTML))


if __name__ == "__main__":
    unittest.main()


class TextoCitadoDeOutraLei(unittest.TestCase):
    """Lei que altera outra transcreve entre aspas os artigos alterados: esse texto não é dela."""
    HTML = """<html><body>
    <p>Art. 115. O Título IV do Livro IV da Parte Especial da Lei nº 10.406 (Código Civil) passa a vigorar com a seguinte redação:</p>
    <p>“Art. 1.783-A. A tomada de decisão apoiada é o processo pelo qual a pessoa com deficiência elege apoiadores.</p>
    <p>§ 1º Para formular pedido de tomada de decisão apoiada, a pessoa apresenta termo.” (NR)</p>
    <p>Art. 116. Esta Lei entra em vigor após decorridos 180 dias de sua publicação.</p>
    <p>Art. 117. Ficam revogados os dispositivos em contrário.</p>
    </body></html>"""

    def test_artigo_transcrito_fica_de_fora(self):
        us = dividir(self.HTML, "lei:13146:2015")
        self.assertEqual([u.artigo for u in us], ["115", "116", "117"])

    def test_citacao_sem_aspas_de_fechamento_termina_no_artigo_seguinte(self):
        html = self.HTML.replace("termo.” (NR)", "termo.")
        self.assertEqual([u.artigo for u in dividir(html, "lei:13146:2015")], ["115", "116", "117"])


class FontesNovas(unittest.TestCase):
    def test_decreto_lei_antigo_com_quatro_digitos(self):
        self.assertIn("https://www.planalto.gov.br/ccivil_03/decreto-lei/del0025.htm", candidatos("dl:25:1937"))

    def test_codigo_de_etica_da_oab_sem_os_artigos_da_resolucao(self):
        from provas.enrich.leis import _so_o_codigo
        html = ("<p>Art. 1º Fica aprovado o Código de Ética.</p><p>Art. 2º Esta Resolução entra em vigor.</p>"
                "<p>CÓDIGO DE ÉTICA E DISCIPLINA</p><p>Art. 1º O exercício da advocacia exige conduta compatível.</p>"
                "<p>Art. 2º O advogado é indispensável.</p>")
        u = _so_o_codigo(dividir(html, "res:cfoab:2:2015"), "res:cfoab:2:2015")
        self.assertEqual([x.artigo for x in u], ["1", "2"])
        self.assertIn("exercício da advocacia", u[0].texto)
        self.assertEqual(candidatos("rg:eaoab:1994"), ["https://s.oab.org.br/PDF/REGULAMENTO%20GERAL.pdf"])

    def test_pdf_vira_linhas_sem_cabecalho_nem_numero_de_pagina(self):
        import pymupdf
        from provas.enrich.leis import _html_da_fonte
        doc = pymupdf.open()
        for k, corpo in enumerate(["Art. 1º A advocacia é exercida", "com observância do Estatuto.",
                                   "Art. 2º O visto do advogado é indispensável."]):
            pg = doc.new_page()
            pg.insert_text((50, 40), "REGULAMENTO GERAL")
            pg.insert_text((50, 100), corpo)
            pg.insert_text((50, 800), str(k + 1))
        u = dividir(_html_da_fonte(doc.tobytes()), "rg:eaoab:1994")
        self.assertEqual([(x.artigo, x.texto) for x in u],
                         [("1", "Art. 1º A advocacia é exercida com observância do Estatuto."),
                          ("2", "Art. 2º O visto do advogado é indispensável.")])
