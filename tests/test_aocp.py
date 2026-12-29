"""Coletor do Instituto AOCP: menus, tabela de respostas da página e a sessão de cada concurso. Sem rede."""
import copy
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from provas.bancas import adapter, aocp
from provas.bancas.base import ConcursoRef, Documento
from provas.busca import classificar_concurso
from provas.core import http
from provas.core.gabarito_posicional import conferir, ler_trechos
from provas.core.instituicao import esfera_do_orgao
from provas.lote import ano_do_concurso

DEFINITIVO = "visualizar-prova-gabarito-definitivo-public"


def linha(n, marca, cor=None):
    resposta = (f'<label class="badge" style="background-color: {cor}">{marca}</label>' if cor else f"<strong>{marca}</strong>")
    return (f'<div class="row"><div class="col-md-6"><strong>{n}</strong></div><div class="col-md-6">{resposta}</div></div>')


def pagina(cargos=(("35", "401 - ANALISTA JUDICIÁRIO; ÁREA JUDICIÁRIA - PALMAS/TO"),), itens=None, pdf="https://s3/x.pdf?assina=1&amp;b=2"):
    menus = ("<select name='cargo'><option value=\"\">SELECIONE</option>"
             + "".join(f'<option value="{v}">{t}</option>' for v, t in cargos)
             + "</select><select name='tipo_prova'><option value=\"\">Selecione</option><option value=\"1\">Tipo 1</option>"
               "<option value=\"2\">Tipo 2</option></select>")
    if itens is None:
        return menus
    return (menus + f"<iframe src={pdf} style='x'></iframe><div class='col-md-2 pre-scrollable'><div class='row'><div>Questão</div>"
            "<div>Gabarito</div></div>" + "".join(linha(*i) for i in itens) + "</div>")


TABELA = [(1, "C"), (2, "E"), (3, "X", "red"), (4, "A", "goldenrod"), (5, "B"), (6, "D")]


class Leitura(unittest.TestCase):
    def test_nome_do_cargo_sem_o_codigo_e_sem_o_local(self):
        casos = {"401 - ANALISTA JUDICIÁRIO; ÁREA JUDICIÁRIA - PALMAS/TO": "ANALISTA JUDICIÁRIO; ÁREA JUDICIÁRIA",
                 "406 - TÉCNICO JUDICIÁRIO - APOIO - PALMAS/TO": "TÉCNICO JUDICIÁRIO - APOIO",
                 "403 - SOLDADO QPPMC -": "SOLDADO QPPMC",
                 "201 - AGENTE ADMINISTRATIVO OPERACIONAL - -": "AGENTE ADMINISTRATIVO OPERACIONAL",
                 "402 - ----- -": "Cargo 402"}
        self.assertEqual({t: aocp.nome_do_cargo(t) for t in casos}, casos)

    def test_tabela_com_anulada_e_alterada(self):
        url, itens = aocp.ler_resposta(pagina(itens=TABELA))
        self.assertEqual(url, "https://s3/x.pdf?assina=1&b=2")
        self.assertEqual(itens, [(1, "C", False), (2, "E", False), (3, "X", False), (4, "A", True), (5, "B", False), (6, "D", False)])

    def test_o_que_nao_se_entende_nunca_vira_resposta(self):
        ruins = {"numero pulado": [(1, "C"), (3, "E")], "marca estranha": [(1, "F")], "cor desconhecida": [(1, "C", "blue")],
                 "X sem o vermelho": [(1, "X")], "vazia": [(1, "")], "nenhuma linha": []}
        for caso, itens in ruins.items():
            with self.subTest(caso), self.assertRaises(aocp.PaginaMudou):
                aocp.ler_resposta(pagina(itens=itens))
        with self.assertRaises(aocp.PaginaMudou):
            aocp.ler_resposta(pagina())     # só os menus: a prova não abriu

    def test_lingua_estrangeira_a_escolha_fica_sem_resposta(self):
        itens = [(1, "C"), (2, "B"), (2, "A"), (3, "D"), (3, "D"), (4, "E")]
        self.assertEqual([n for n, *_ in aocp.ler_resposta(pagina(itens=itens))[1]], [1, 4])
        with self.assertRaises(aocp.PaginaMudou):       # a tabela inteira em dobro não é língua estrangeira
            aocp.ler_resposta(pagina(itens=[(n, "A") for n in range(1, 21) for _ in "12"]))

    def test_pdf_do_gabarito_e_lido_pelas_duas_leituras(self):
        itens = [(n, "ABCDE"[n % 5], False) for n in range(1, 101)]
        itens[6], itens[8] = (7, "X", False), (9, "B", True)
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "1_open-link"
            arq.write_bytes(aocp.pdf_do_gabarito("https://x/a?b=1" + aocp.GABARITO, "ANALISTA - tipo 1", itens))
            doc = Documento("prova_objetiva", f"{aocp.LINK}?identificador=u&cargo=1&tipo_prova=1", "x", cargo="ANALISTA")
            v = adapter("aocp").vincular_gabarito(doc, "ANALISTA", [(doc, arq)])
            trechos = ler_trechos(arq)
        self.assertEqual({n: i.letra for n, i in v.respostas.items()}, {n: None if m == "X" else m for n, m, _ in itens})
        self.assertEqual((v.respostas[7].status, v.respostas[9].status, v.respostas[1].status), ("anulada", "alterada", "valido"))
        guardadas = {n: ("*" if m == "X" else m, False) for n, m, _ in itens}
        ok, divergentes, _ = conferir(guardadas, trechos)
        self.assertEqual((len(ok), divergentes), (100, {}))

    def test_ano_vem_do_comunicado_e_nao_do_numero_do_edital(self):
        pubs = [{"nome": "19/05/2023 - Comunicado Recursos contra o Gabarito Preliminar"}, {"nome": "28/02/2026 - Convocação"}]
        self.assertEqual(aocp.ano_da_prova({"publicacoes": pubs, "dataFinalInscricao": "2022-12-01 10:00:00"}), 2023)
        self.assertEqual(aocp.ano_da_prova({"publicacoes": [], "dataFinalInscricao": "2025-04-22 10:00:00"}), 2025)
        self.assertIsNone(aocp.ano_da_prova({}))


class SiteFalso:
    """O site guarda o concurso escolhido na sessão, como o de verdade: cada `isolado()` é uma sessão."""

    def __init__(self, links, detalhe=None):
        self.links, self.detalhe, self.pedidos = links, detalhe or {}, []
        self.sessoes, self.trava_das_sessoes, self.aberto = {}, threading.Lock(), None

    def isolado(self):
        outro = copy.copy(self)
        outro.aberto = None
        return outro

    def get(self, url, assinado=False):
        self.pedidos.append(url)
        if url == aocp.API:
            return SimpleNamespace(json=lambda: self.detalhe["lista"])
        if url.startswith(aocp.API):
            return SimpleNamespace(json=lambda: [self.detalhe[url.rsplit("/", 1)[1]]])
        if url.startswith("https://s3/"):
            assert assinado
            return SimpleNamespace(content=b"%PDF " + url.encode())
        if url.startswith(aocp.LINK):
            self.aberto = url.split("identificador=")[1]
            destino, html = self.links[self.aberto]
            return SimpleNamespace(url=f"https://{aocp.HOST}/{destino}", text=html)
        cargo = url.split("cargo=")[1].split("&")[0]
        if not self.aberto:
            return SimpleNamespace(url=url, text=pagina())
        cargos = [(o, t) for o, t in aocp.ler_menus(self.links[self.aberto][1])[0]]
        return SimpleNamespace(url=url, text=pagina([(v, f"1 - {t} - X") for v, t in cargos], TABELA, f"https://s3/{self.aberto}-{cargo}.pdf"))


class Site(unittest.TestCase):
    def setUp(self):
        self.links = {"def": (f"{DEFINITIVO}/index.jsp?concurso=631", pagina()),
                      "outro": (f"{DEFINITIVO}/index.jsp?concurso=700", pagina([("9", "1 - MÉDICO - X")])),
                      "prov": ("visualizar-prova-public/index.jsp?concurso=631", pagina()),
                      "login": ("validar-candidato-autenticado.jsp", "<form>CPF</form>")}
        link = lambda nome, i: {"nome": nome, "url": f"{aocp.LINK}?identificador={i}"}     # noqa: E731
        self.concurso = {"links": [link("Visualizar Cadernos de Questões e Gabarito Provisório", "prov")],
                         "publicacoes": [link("Visualizar Cadernos de Questões e Gabarito Definitivo", "def"),
                                         link("Visualizar Cadernos de Questões e Gabarito Definitivo", "login"),
                                         link("Visualizar Folha de Respostas", "outro"),
                                         {"nome": "Caderno e Gabarito", "url": "https://arquivos-site.institutoaocp.org.br/a.pdf"},
                                         {"nome": "20/06/2025 - Recurso Contra o Gabarito Preliminar e o Caderno", "url": "https://arquivos-site/b.pdf"}]}
        base = {"edital": "tre2025", "nome": "TRE/TO", "status": "FINISHED"}
        self.site = SiteFalso(self.links, {"631": self.concurso, "lista": [
            {**base, "id": 631}, {**base, "id": 10, "edital": "antigo2014"}, {**base, "id": 800, "edital": "novo2026", "status": "SUBSCRIBE"}]})
        self.a = adapter("aocp")

    def test_lista_junta_o_site_e_o_catalogo(self):
        slugs = [r.slug for r in self.a.listar_concursos(self.site)]
        self.assertEqual(slugs[0], "tre2025")
        self.assertIn("mprs-analista-direito-2025", slugs)
        self.assertFalse({"antigo2014", "novo2026"} & set(slugs))

    def test_provas_do_catalogo_continuam_sem_precisar_do_site(self):
        refs = [r for r in self.a.listar_concursos(self.site) if self.a._do_catalogo(r.slug)]
        self.assertTrue(refs)
        for ref in refs:
            docs = self.a.listar_documentos(None, ref)
            provas = [d for d in docs if d.tipo_doc == "prova_objetiva"]
            self.assertTrue(provas)
            self.assertTrue(all(self.a.gabaritos_do_caderno(d, [g for g in docs if "gabarito" in g.tipo_doc]) for d in provas))
            self.assertIsNotNone(self.a.montar_concurso(ref).orgao)

    def test_so_o_que_a_banca_publicou_e_o_definitivo_vence_o_provisorio(self):
        ref = self.a.obter_concurso(self.site, "tre2025")
        docs = self.a.listar_documentos(self.site, ref)
        self.assertEqual(ref.ano, 2025)
        self.assertEqual([(d.tipo_doc, d.cargo, d.caderno_tipo) for d in docs[:2]],
                         [("prova_objetiva", "ANALISTA JUDICIÁRIO; ÁREA JUDICIÁRIA", "1"), ("gabarito_def", "ANALISTA JUDICIÁRIO; ÁREA JUDICIÁRIA", "1")])
        self.assertEqual(len(docs), 4)
        self.assertTrue(all("identificador=def" in d.url for d in docs))
        provas = [d for d in docs if d.tipo_doc == "prova_objetiva"]
        self.assertEqual([[g.url for g in grupo] for grupo in self.a.gabaritos_do_caderno(provas[1], [d for d in docs if d not in provas])],
                         [[provas[1].url + aocp.GABARITO]])
        self.assertEqual(self.a.montar_concurso(ref).ano, 2025)

    def test_so_provisorio_fica_marcado_como_preliminar(self):
        self.concurso["publicacoes"] = []
        docs = self.a.listar_documentos(self.site, ConcursoRef("tre2025", "TRE", aocp.PAGINA.format(631)))
        self.assertEqual({d.tipo_doc for d in docs}, {"prova_objetiva", "gabarito_prelim"})

    def test_cada_concurso_na_sua_sessao(self):
        def url(i, cargo):
            return f"{aocp.LINK}?identificador={i}&cargo={cargo}&tipo_prova=1"
        # intercalados: numa sessão só, o segundo concurso responderia no lugar do primeiro
        self.assertIn(b"def-35.pdf", http.FONTES[aocp.HOST](self.site, url("def", "35")))
        self.assertIn(b"outro-9.pdf", http.FONTES[aocp.HOST](self.site, url("outro", "9")))
        antes = len(self.site.pedidos)
        self.assertTrue(http.FONTES[aocp.HOST](self.site, url("def", "35") + aocp.GABARITO).startswith(b"%PDF"))
        self.assertEqual(len(self.site.pedidos), antes)     # o gabarito sai da página que já veio com a prova
        self.site.sessoes[f"{aocp.LINK}?identificador=def"]["cliente"].aberto = None    # expirou
        self.assertIn(b"def-35.pdf", http.FONTES[aocp.HOST](self.site, url("def", "35")))

    def test_resposta_de_outro_concurso_e_recusada(self):
        url = f"{aocp.LINK}?identificador=def&cargo=35&tipo_prova=1"
        http.FONTES[aocp.HOST](self.site, url)
        self.site.sessoes[f"{aocp.LINK}?identificador=def"]["html"].clear()
        self.site.sessoes[f"{aocp.LINK}?identificador=def"]["cliente"].aberto = "outro"
        with self.assertRaises(aocp.PaginaMudou):
            http.FONTES[aocp.HOST](self.site, url)


class Cliente(unittest.TestCase):
    def test_isolado_tem_cookies_proprios_e_o_mesmo_ritmo(self):
        c = http.Cliente(delay=0)
        outro = c.isolado()
        outro.session.cookies.set("JSESSIONID", "1")
        self.assertEqual(len(c.session.cookies), 0)
        self.assertIs(outro._proxima, c._proxima)
        self.assertIs(outro._robots, c._robots)
        self.assertEqual(outro.session.headers["User-Agent"], http.USER_AGENT)

    def test_instituto_federal_do_estado_e_federal(self):
        self.assertEqual(esfera_do_orgao("Instituto Federal de Educação, Ciência e Tecnologia do Estado do Ceará"), "federal")

    def test_ano_informado_vale_mais_do_que_o_nome(self):
        ref = ConcursoRef("pmdf2022", "PMDF 2022", "x", ano=2023)
        self.assertEqual(ano_do_concurso(ref), 2023)
        docs = [Documento("prova_objetiva", "u", "x")]
        self.assertEqual([classificar_concurso(ref, docs, a)[0] for a in (2023, 2022)], ["sem_data", "nao"])


if __name__ == "__main__":
    unittest.main()
