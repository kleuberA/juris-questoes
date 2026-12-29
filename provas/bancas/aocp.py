"""Instituto AOCP: a própria banca publica, sem login, o caderno e o gabarito definitivo dos concursos recentes.

A lista de concursos vem do serviço que o site deles usa (`API`). O concurso com prova publicada traz um link "Visualizar
Cadernos de Questões e Gabarito Definitivo", que leva a uma página com dois menus (cargo e tipo) e mostra o PDF ao lado da
tabela de respostas. Não há PDF de gabarito: a tabela da página é guardada num PDF próprio, com o endereço de onde saiu,
para a segunda leitura e a tela de conferência funcionarem como nas outras bancas.

O que fica de fora: links que pedem o login do candidato, e os PDFs de `arquivos-site.institutoaocp.org.br` (o robots.txt
de lá proíbe). As provas da AOCP publicadas por um órgão continuam vindo de `catalogo.json`.
"""
import re
import threading
from datetime import date
from html import unescape
from urllib.parse import parse_qs, urlencode, urlparse

from bs4 import BeautifulSoup

from ..core import http
from ..core.models import Concurso, GabaritoItem, VinculoGabarito
from .base import BancaAdapter, CadernoLido, ConcursoRef, Documento
from .fgv import NUMEROS
from .oficiais import Oficiais, ler_prova

HOST = "link.institutoaocp.org.br"
API = f"https://{HOST}/api/concursos"
LINK = f"https://{HOST}/open-link"
PAGINA = "https://www.institutoaocp.org.br/concursos/{}"
# Conferido em 29/12/2026: nenhum dos concursos anteriores a este tem o link das provas, e concurso encerrado não ganha link
PRIMEIRO_COM_PROVA = 549
GABARITO = "&ver=gabarito"
REGEX_LINK = re.compile(r"(?i)caderno.*gabarito")
REGEX_PAGINA = re.compile(r"/(visualizar-prova(?:-gabarito-definitivo)?-public)/index\.jsp$")
REGEX_PRELIMINAR = re.compile(r"(?i)provis[óo]ri|preliminar")
REGEX_DIA = re.compile(r"\s*(\d{2})/(\d{2})/(\d{4})\s*-")
REGEX_LINHA = re.compile(r"(?m)^(\d{1,3}) ([A-EX])(\*?)$")
ALTERADA, ANULADA = "*", "X"
POR_COLUNA = 25
MAIS_REPETIDOS = 10


class PaginaMudou(RuntimeError):
    """A página da banca não veio como se espera: melhor parar do que guardar resposta errada."""


def nome_do_cargo(texto):
    """'401 - ANALISTA JUDICIÁRIO; ÁREA JUDICIÁRIA - PALMAS/TO' → 'ANALISTA JUDICIÁRIO; ÁREA JUDICIÁRIA'. O último
    trecho é o local da vaga, e fica vazio em vários concursos."""
    codigo, _, resto = (" ".join(unescape(texto).split()) + " ").partition(" - ")
    return resto.rsplit(" - ", 1)[0].strip(" -") or f"Cargo {codigo.strip()}"


def ler_menus(html):
    """([(valor, cargo)], [tipo]) dos dois menus da página."""
    sopa = BeautifulSoup(html, "html.parser")

    def opcoes(nome):
        menu = sopa.find("select", attrs={"name": nome})
        return [(o["value"], o.get_text()) for o in menu.find_all("option") if o.get("value")] if menu else []
    return [(v, nome_do_cargo(t)) for v, t in opcoes("cargo")], [v for v, _ in opcoes("tipo_prova")]


def ler_resposta(html):
    """(endereço do PDF, [(número, letra ou 'X', alterada?)]) da página com a prova aberta. Qualquer coisa fora do
    esperado levanta `PaginaMudou`: número pulado, marca desconhecida, cor que não se sabe o que quer dizer."""
    sopa = BeautifulSoup(html, "html.parser")
    quadro = next((q for q in sopa.find_all("iframe") if ".pdf" in (q.get("src") or "")), None)
    if quadro is None:
        raise PaginaMudou("a página não mostrou o PDF da prova")
    itens = []
    for linha in sopa.select("div.pre-scrollable div.row"):
        celulas = linha.find_all("div", recursive=False)
        if len(celulas) != 2 or not celulas[0].get_text(strip=True).isdecimal():
            continue
        marca, selo = celulas[1].get_text(strip=True), celulas[1].find("label")
        cor = re.search(r"background-color:\s*(\w+)", selo.get("style", "")) if selo else None
        cor = cor.group(1) if cor else None
        # X em vermelho: anulada; letra em amarelo: trocada depois dos recursos; letra sem cor: como saiu no preliminar
        if not (marca in "ABCDE" and len(marca) == 1 and cor in (None, "goldenrod") or marca == ANULADA and cor == "red"):
            raise PaginaMudou(f"resposta que não sei ler na questão {celulas[0].get_text(strip=True)}: {marca!r} ({cor})")
        itens.append((int(celulas[0].get_text(strip=True)), marca, cor == "goldenrod"))
    numeros = [n for n, *_ in itens]
    if not itens or sorted(set(numeros)) != list(range(1, max(numeros) + 1)):
        raise PaginaMudou("a tabela de respostas veio incompleta")
    # inglês ou espanhol, à escolha do candidato: o mesmo número com duas respostas, e a página não diz qual é de qual língua
    repetidos = {n for n in numeros if numeros.count(n) > 1}
    if len(repetidos) > MAIS_REPETIDOS:
        raise PaginaMudou(f"{len(repetidos)} números repetidos na tabela de respostas")
    itens = [i for i in itens if i[0] not in repetidos]
    return unescape(quadro["src"]), itens


def pdf_do_gabarito(url, titulo, itens):
    """A tabela da página, num PDF de uma folha: colunas de "número letra", com o endereço de onde saiu."""
    import pymupdf
    with pymupdf.open() as d:
        folha = d.new_page()
        cabecalho = [titulo, "Respostas copiadas da página do Instituto AOCP:", url.replace(GABARITO, ""),
                     f"X = anulada pela banca    {ALTERADA} = letra trocada depois dos recursos"]
        for i, linha in enumerate(cabecalho):
            folha.insert_text((40, 40 + 14 * i), linha[:130], fontsize=8)
        for i, (n, marca, alterada) in enumerate(itens):
            x, y = 50 + 80 * (i // POR_COLUNA), 120 + 24 * (i % POR_COLUNA)
            folha.insert_text((x, y), f"{n} {marca}{ALTERADA if alterada else ''}", fontsize=11)
        return d.tobytes()


def _baixar(cliente, url):
    """Os bytes do PDF de uma prova (ou do gabarito dela), pela página da banca.

    O concurso escolhido fica guardado na sessão do site, então cada concurso usa a sua: numa sessão só, dois downloads ao
    mesmo tempo trocariam a prova de um pela do outro. O endereço do PDF vale 10 minutos, e por isso é pedido na hora."""
    q = parse_qs(urlparse(url).query)
    link = f"{LINK}?identificador={q['identificador'][0]}"
    with cliente.trava_das_sessoes:
        sessao = cliente.sessoes.setdefault(link, {"trava": threading.Lock(), "cliente": None, "html": {}})
    chave = (q["cargo"][0], q["tipo_prova"][0])
    with sessao["trava"]:
        html = sessao["html"].pop(chave, None)
        if html is None:
            for tentativa in range(2):      # a sessão do site expira: abre o concurso outra vez
                if sessao["cliente"] is None:
                    sessao["cliente"] = cliente.isolado()
                    entrada = sessao["cliente"].get(link)       # só quem entra pelo link publicado vê as provas
                    sessao["pagina"], sessao["menus"] = entrada.url.split("?")[0], dict(ler_menus(entrada.text)[0])
                html = sessao["cliente"].get(f"{sessao['pagina']}?{urlencode({'cargo': chave[0], 'tipo_prova': chave[1]})}").text
                try:
                    ler_resposta(html)
                    break
                except PaginaMudou:
                    sessao["cliente"] = None
                    if tentativa:
                        raise
            if dict(ler_menus(html)[0]) != sessao["menus"]:
                raise PaginaMudou("a página respondeu com outro concurso")
            sessao["html"][chave] = html        # a prova e o gabarito saem da mesma página: a segunda não é pedida
        endereco, itens = ler_resposta(html)
        if url.endswith(GABARITO):
            return pdf_do_gabarito(url, f"{sessao['menus'][chave[0]]} - tipo {chave[1]}", itens)
        # o endereço, assinado, é a autorização que a página pública dá a quem a abre; o depósito de arquivos responde 403
        # a qualquer pedido sem assinatura, inclusive ao do robots.txt, que assim não diz nada
        return sessao["cliente"].get(endereco, assinado=True).content


http.FONTES[HOST] = _baixar


def ano_da_prova(concurso):
    """O ano em que a prova foi aplicada: o do último comunicado de recurso contra o gabarito preliminar, que sai na semana
    da prova (o número do edital engana: o da PM-DF de 2022 teve prova em 2023). Sem ele, o do fim das inscrições."""
    dias = [date(int(m[3]), int(m[2]), int(m[1])) for p in concurso.get("publicacoes") or []
            if (m := REGEX_DIA.match(p["nome"])) and re.search(r"(?i)gabarito preliminar", p["nome"])]
    if dias:
        return max(dias).year
    m = re.match(r"(20\d\d)-", concurso.get("dataFinalInscricao") or "")
    return int(m[1]) if m else None


class Aocp(Oficiais):
    id = "aocp"
    nome = "Instituto AOCP"

    def _do_catalogo(self, slug):
        return any(c["slug"] == slug for c in self._entradas())

    def listar_concursos(self, cliente):
        refs = [ConcursoRef(c["edital"], " ".join(c["nome"].split()), PAGINA.format(c["id"]),
                            encerrado=c["status"] == "FINISHED")
                for c in sorted(cliente.get(API).json(), key=lambda c: -c["id"])
                if c["id"] >= PRIMEIRO_COM_PROVA and c["status"] != "SUBSCRIBE" and c.get("edital")]
        return refs + super().listar_concursos(cliente)

    def _detalhe(self, cliente, ref):
        """Os dados do concurso, com o ano da prova posto em `ref`."""
        concurso = cliente.get(f"{API}/{ref.url.rsplit('/', 1)[-1]}").json()
        concurso = concurso[0] if concurso else {}
        ref.ano = ano_da_prova(concurso)
        return concurso

    def obter_concurso(self, cliente, slug):
        if self._do_catalogo(slug):
            return super().obter_concurso(cliente, slug)
        ref = next((r for r in self.listar_concursos(cliente) if r.slug == slug), None)
        if ref is None:
            raise RuntimeError(f"Concurso '{slug}' não está na lista do Instituto AOCP. Veja: python -m provas listar aocp")
        self._detalhe(cliente, ref)
        return ref

    def montar_concurso(self, ref):
        if self._do_catalogo(ref.slug):
            return super().montar_concurso(ref)
        c = BancaAdapter.montar_concurso(self, ref)
        return Concurso(id=c.id, banca_id=c.banca_id, slug=c.slug, nome=c.nome, url_pagina=c.url_pagina, orgao=c.orgao,
                        esfera=c.esfera, ano=ref.ano)

    def listar_documentos(self, cliente, ref):
        if self._do_catalogo(ref.slug):
            return super().listar_documentos(cliente, ref)
        concurso = self._detalhe(cliente, ref)
        paginas = {}        # número do concurso no visualizador -> (definitivo?, link publicado, html)
        for p in [*(concurso.get("links") or []), *(concurso.get("publicacoes") or [])]:
            if not p["url"].startswith(LINK + "?identificador=") or not REGEX_LINK.search(p["nome"]):
                continue
            r = cliente.isolado().get(p["url"])
            destino = urlparse(r.url)
            m, numero = REGEX_PAGINA.search(destino.path), parse_qs(destino.query).get("concurso")
            if not m or not numero:
                continue        # pede o login do candidato
            definitivo = "definitivo" in m.group(1) and not REGEX_PRELIMINAR.search(p["nome"])
            if definitivo or numero[0] not in paginas:
                paginas[numero[0]] = (definitivo, p["url"], r.text)
        docs = []
        for definitivo, link, html in paginas.values():
            cargos, tipos = ler_menus(html)
            for valor, cargo in cargos:
                for tipo in tipos:
                    url = f"{link}&cargo={valor}&tipo_prova={tipo}"
                    docs.append(Documento("prova_objetiva", url, f"{ref.nome} - {cargo}", cargo=cargo, caderno_tipo=tipo))
                    docs.append(Documento("gabarito_def" if definitivo else "gabarito_prelim", url + GABARITO,
                                          f"Gabarito - {cargo}", cargo=cargo, caderno_tipo=tipo))
        return docs

    def ler_caderno(self, doc, pdf, pasta_saida):
        if urlparse(doc.url).netloc != HOST:
            return super().ler_caderno(doc, pdf, pasta_saida)
        questoes, alertas, doc.capa = ler_prova(pdf, pasta_saida)
        m = re.search(r"(?i)com\s+([\wçãéê]+(?:\s+e\s+\w+)?)\s+(?:\(\d+\)\s+)?questões\s+objetivas", doc.capa or "")
        n = NUMEROS.get(" ".join(m.group(1).lower().split())) or (int(m.group(1)) if m.group(1).isdecimal() else None) if m else None
        return CadernoLido(questoes, n, doc.data, doc.nivel, alertas)

    def gabaritos_do_caderno(self, doc, gabaritos):
        if urlparse(doc.url).netloc != HOST:
            return super().gabaritos_do_caderno(doc, gabaritos)
        return [[g] for g in gabaritos if g.url == doc.url + GABARITO]

    def vincular_gabarito(self, doc, cargo, textos):
        if urlparse(doc.url).netloc != HOST:
            return super().vincular_gabarito(doc, cargo, textos)
        import pymupdf
        with pymupdf.open(str(textos[0][1])) as d:
            itens = REGEX_LINHA.findall(d[0].get_text())
        respostas = {int(n): GabaritoItem(None, "anulada") if letra == ANULADA else GabaritoItem(letra, "alterada" if troca else "valido")
                     for n, letra, troca in itens}
        return VinculoGabarito(respostas or None, rotulo=doc.cargo or "", confianca="alta",
                               motivo="" if respostas else "tabela de respostas ilegível")
