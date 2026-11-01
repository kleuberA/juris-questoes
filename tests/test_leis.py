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
