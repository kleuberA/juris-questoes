import unittest

from provas.enrich import leis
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

    def _artigos(self, *linhas, norma="lei:1:2000"):
        return {u.artigo: (u.texto, u.vigente) for u in dividir("".join(f"<p>{x}</p>" for x in linhas), norma) if u.paragrafo is None}

    def test_rotulos_fora_do_padrao(self):
        # CLT 195, Lei 4.320 art. 69 e Código Eleitoral 337/248: o artigo sumia e o texto dele ia para o anterior
        a = self._artigos("Art. 194 - O direito cessa.", "Art. . 195 - A caracterização da insalubridade.", "Artigo 196. Os efeitos.",
                          "Ar. 197. Os materiais.", "At. 198. O peso máximo.")
        self.assertEqual(list(a), ["194", "195", "196", "197", "198"])
        self.assertNotIn("insalubridade", a["194"][0])

    def test_numero_partido_e_faixa_revogada(self):
        a = self._artigos("Art. 51. Texto.", "Arts. 52 a 54. (Revogados pelo Decreto-lei nº 406, de 1968)", "Art. 55. Texto.", "Art. 5 6. (VETADO)",
                          "Art. 57. Texto.")
        self.assertEqual(list(a), ["51", "52", "53", "54", "55", "56", "57"])
        self.assertEqual([a[n][1] for n in ("51", "52", "54", "55")], [True, False, False, True])

    def test_tabela_do_anexo_nao_e_a_lei_recomecando(self):        # Decreto 10.540: 11 dos 20 artigos, com o texto da tabela
        a = self._artigos("Art. 1º A transparência da gestão.", "Art. 2º Entende-se por:", "Este texto não substitui o publicado no DOU de 5.11.2020",
                          "ANEXO", "Art. 1º, § 1º Adesão de todos os Poderes.", "Art. 4º, caput Processar o registro.")
        self.assertEqual(list(a), ["1", "2"])
        self.assertIn("transparência", a["1"][0])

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


class LeiDeOutroEnte(unittest.TestCase):
    def test_numeracao_federal_desmente_o_ano(self):
        for i in ("lei:7751:2015", "lc:70:2025", "lei:6404:1964", "decreto:2479:1979", "decreto:1171:1999", "lc:840:2011"):
            self.assertFalse(leis.plausivel(i), i)
        for i in ("lei:8112:1990", "lei:9826:1999", "lc:70:1991", "decreto:70235:1972", "dl:200:1967", "dl:2848:1940",
                  "decreto:1171:1994", "lei:3071:1916", "lei:14133:2021", "cf:1988", "lei:99999:2030"):
            self.assertTrue(leis.plausivel(i), i)

    def test_o_ano_do_titulo_tem_de_ser_o_da_norma(self):
        pagina = "<p>LEI COMPLEMENTAR Nº 70, DE 30 DE DEZEMBRO DE 1991</p><p>Art. 1º Texto</p>"
        self.assertTrue(leis._confere("lc:70:1991", pagina))
        self.assertFalse(leis._confere("lc:70:2025", pagina))
        self.assertTrue(leis._confere("lei:9784:1999", "<p>LEI N<sup>o</sup> 9.784 , DE 29 DE JANEIRO DE 1999.</p>"))
        self.assertTrue(leis._confere("lei:50:1999", "<p>LEI Nº 50 (sem data no título)</p>"))

    def test_decreto_que_promulga_tratado_usa_os_artigos_do_tratado(self):
        pagina = "<p>Art. 1º Fica promulgado.</p>" + "".join(f"<p>Artigo {n}</p><p>Texto {n}.</p>" for n in range(1, 10))
        self.assertEqual(len({u.artigo for u in leis.dividir(pagina, "decreto:99:1992")}), 9)
        self.assertEqual(len({u.artigo for u in leis.dividir("<p>Art . 1º Um.</p><p>Art . 2º Dois.</p>", "lei:6803:1980")}), 2)


class SiteFalso:
    """Responde só os endereços de `paginas`; em `cai`, fica fora do ar."""
    def __init__(self, paginas, cai=()):
        self.paginas, self.cai, self.pedidos = paginas, cai, []

    def get(self, url):
        import requests
        from types import SimpleNamespace
        self.pedidos.append(url)
        if any(c in url for c in self.cai):
            raise requests.ConnectionError("fora do ar")
        for fim, html in self.paginas.items():
            if url.endswith(fim):
                return SimpleNamespace(content=html.encode())
        r = requests.Response()
        r.status_code = 404
        raise requests.HTTPError("404", response=r)


class Coleta(unittest.TestCase):
    def setUp(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pasta = Path(tmp.name)
        self.con = sqlite3.connect(self.pasta / "p.db")
        self.addCleanup(self.con.close)
        self.con.executescript("CREATE TABLE questao_norma (questao_id, norma_id); CREATE TABLE norma (id, url_texto);")

    def citar(self, *ids):
        self.con.executemany("INSERT INTO questao_norma VALUES (?, ?)", [(q, i) for i in ids for q in "ab"])
        self.con.commit()

    def coletar(self, site):
        site.pedidos.clear()
        return leis.coletar(self.pasta / "p.db", self.pasta, site, log=lambda *_: None)

    def test_nao_procura_de_novo_o_que_o_planalto_nao_tem(self):
        self.citar("lei:8112:1990", "lei:8234:1991", "lei:7751:2015")
        site = SiteFalso({"l8112cons.htm": "<p>LEI Nº 8.112, DE 11 DE DEZEMBRO DE 1990</p><p>Art. 1º Um.</p>"})
        r = self.coletar(site)
        self.assertEqual((r["baixadas"], r["novas"], r["sem_fonte"], r["de_outro_ente"]),
                         (1, 1, ["lei:8234:1991"], ["lei:7751:2015"]))
        self.assertFalse([u for u in site.pedidos if "7751" in u])
        r = self.coletar(site)
        self.assertEqual((r["baixadas"], r["novas"], r["sem_fonte"], site.pedidos), (1, 0, ["lei:8234:1991"], []))
        self.con.execute("UPDATE norma_sem_fonte SET em = datetime('now', '-60 days')")
        self.con.commit()
        self.coletar(site)
        self.assertTrue(site.pedidos)
        self.assertIn("1 lei(s) com texto", leis.frase(r))

    def test_site_fora_do_ar_nao_vira_lei_inexistente(self):
        self.citar("lei:8234:1991")
        r = self.coletar(SiteFalso({}, cai=("8234",)))
        self.assertEqual((r["fora_do_ar"], r["sem_fonte"]), (["lei:8234:1991"], []))
        r = self.coletar(SiteFalso({"/l8234.htm": "<p>LEI Nº 8.234, DE 17 DE SETEMBRO DE 1991</p><p>Art. 1º A.</p>"}))
        self.assertEqual(r["novas"], 1)

    def test_pagina_indice_sem_artigos_passa_para_o_proximo_endereco(self):
        self.citar("lei:10639:2003")
        titulo = "<p>LEI Nº 10.639, DE 9 DE JANEIRO DE 2003</p>"
        r = self.coletar(SiteFalso({"/l10639.htm": titulo + "<a>texto</a>", "/l10.639.htm": titulo + "<p>Art. 1º A.</p>"}))
        self.assertEqual((r["novas"], r["sem_fonte"]), (1, []))

    def test_pagina_indice_guardada_por_versao_anterior_e_trocada_pelo_texto(self):     # ficava "página sem artigos" para sempre
        titulo = "<p>LEI Nº 10.639, DE 9 DE JANEIRO DE 2003</p>"
        guardada = self.pasta / "lei_10639_2003.html"
        guardada.write_text(titulo + "<a href='L10.639-texto.htm'>texto</a>", encoding="utf-8")
        guardada.with_suffix(".url").write_text("https://www.planalto.gov.br/ccivil_03/leis/2003/l10639.htm", encoding="utf-8")
        site = SiteFalso({"/l10639.htm": guardada.read_text(encoding="utf-8"), "L10.639-texto.htm": titulo + "<p>Art. 1º A.</p>"})
        url, _ = leis.baixar("lei:10639:2003", self.pasta, site, log=lambda *_: None)
        self.assertTrue(url.endswith("L10.639-texto.htm"))
        self.assertIn("Art. 1º", guardada.read_text(encoding="utf-8"))

    def test_segue_o_link_da_pagina_indice_so_no_mesmo_site(self):
        self.citar("lei:10639:2003")
        indice = ("<p>LEI Nº 10.639, DE 9 DE JANEIRO DE 2003</p><a href='http://outro.site/L10.639.htm'>x</a>"
                  "<a href='http://[ruim/l10.639.htm'>y</a><a href='Mostra/L10.640.htm'>z</a><a href='../Msg/L10.639-texto.htm#a'>texto</a>")
        site = SiteFalso({"/l10639.htm": indice, "/leis/Msg/L10.639-texto.htm":
                          "<p>LEI Nº 10.639, DE 9 DE JANEIRO DE 2003</p><p>Art. 1º A.</p>"})
        r = self.coletar(site)
        self.assertEqual((r["novas"], r["sem_fonte"]), (1, []))
        self.assertFalse([u for u in site.pedidos if "outro.site" in u or "640" in u])

    def test_indice_que_aponta_para_si_mesmo_nao_prende(self):
        self.citar("lei:10639:2003")
        r = self.coletar(SiteFalso({"l10639": "".join(f"<a href='l10639-{i}.htm'>x</a>" for i in range(50))}))
        self.assertEqual(r["sem_fonte"], ["lei:10639:2003"])

    def test_texto_de_outra_lei_guardado_antes_sai_do_banco(self):
        self.citar("lc:70:2025")
        self.con.executescript(leis.ESQUEMA)
        self.con.execute("INSERT INTO norma_fonte (norma_id,url,sha256,n_dispositivos,versao) VALUES ('lc:70:2025','u','s',1,1)")
        self.con.execute("INSERT INTO norma_dispositivo (norma_id,seq,artigo,texto,vigente) VALUES ('lc:70:2025',0,'1','x',1)")
        self.con.commit()
        self.coletar(SiteFalso({}))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM norma_dispositivo").fetchone()[0], 0)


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
