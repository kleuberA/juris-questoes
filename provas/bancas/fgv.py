"""Adapter FGV (conhecimento.fgv.br).

Cargo e nível vêm da estrutura da página do concurso: cada bloco de data traz um título
("Prova Objetiva"), cabeçalhos recuados (`Indent1..3`: nível/cargo) e os links "Tipo N".
O parser de PDF ainda é o de `scrape_fgv_questoes.py` (importado sob demanda).
"""
import hashlib
import re
import unicodedata
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlparse

from bs4 import BeautifulSoup

from ..core.http import Cliente
from ..core.models import GabaritoItem, QuestaoLida
from ..core.normalize import normalizar
from .base import BancaAdapter, CadernoLido, ConcursoRef, Documento

URL_CONCURSOS = "https://conhecimento.fgv.br/concursos"
REGEX_TIPO_ROTULO = re.compile(r"^\s*tipo\s*0*(\w+)\s*$", re.I)
REGEX_TIPO_ARQUIVO = re.compile(r"tipo[\s_\-]*0*([a-z0-9]+?)(?:[\s_\-.]|$)", re.I)
REGEX_NIVEL = re.compile(r"(?i)\bn[íi]vel\s+(superior|m[ée]dio|fundamental|t[ée]cnico)\b")
NIVEIS = {"superior": "superior", "medio": "medio", "fundamental": "fundamental", "tecnico": "tecnico"}
NUMEROS = {"dez": 10, "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60,
           "setenta": 70, "oitenta": 80, "noventa": 90, "cem": 100}


def _sem_acento(t):
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if not unicodedata.combining(c))


def _nivel(texto):
    m = REGEX_NIVEL.search(texto or "")
    return NIVEIS[_sem_acento(m.group(1))] if m else None


# ------------------------------------------------------------ página HTML ---
def classificar(titulo, rotulo, url):
    """(tipo_doc, caderno_tipo, fase) de um link de PDF, olhando título do bloco, rótulo e arquivo."""
    rot, tit = _sem_acento(rotulo), _sem_acento(titulo or "")
    arquivo = unquote(urlparse(url).path.rsplit("/", 1)[-1])
    m = REGEX_TIPO_ROTULO.match(rotulo) or REGEX_TIPO_ARQUIVO.search(arquivo)
    tipo = m.group(1).upper() if m else None
    if "gabarito" in rot:
        if re.match(r"\s*(resposta|interposi)", rot):
            return "outro", None, "objetiva"
        if "definitivo" in rot:     # inclui "Edital nº X - ... Recursos, do Gabarito Definitivo"
            return "gabarito_def", None, "objetiva"
        if "preliminar" in rot:
            return "gabarito_prelim", None, "objetiva"
        return "outro", None, "objetiva"
    if re.search(r"discursiv|pratic|sentenc|redacao", tit + " " + rot):
        fase = "pratica" if re.search(r"pratic|sentenc", tit + " " + rot) else "discursiva"
        return ("prova_outra" if tipo or tit else "outro"), tipo, fase
    de_prova = re.search(r"objetiva|exame|conhecimento", tit) or REGEX_TIPO_ROTULO.match(rotulo)
    if de_prova and (tipo or "objetiva" in tit) and not re.search(
            r"resultado|edital|comunicado|convoca|recurso", rot):
        return "prova_objetiva", tipo, "objetiva"
    if rot.startswith("edital"):
        return "edital", None, "objetiva"
    return "outro", None, "objetiva"


def documentos_da_pagina(html, url_pagina):
    """Todos os PDFs da página do concurso, com cargo/nível/data quando a estrutura os traz."""
    soup = BeautifulSoup(html, "html.parser")
    docs, vistos = [], set()

    def novo(a, titulo, cargo, nivel, data):
        href = urljoin(url_pagina, a["href"]).split("#", 1)[0]
        if not urlparse(href).path.lower().endswith(".pdf") or href in vistos:
            return
        vistos.add(href)
        rotulo = " ".join(a.get_text(" ", strip=True).split())
        tipo_doc, tipo, fase = classificar(titulo, rotulo, href)
        if tipo_doc in ("prova_objetiva", "prova_outra") and not REGEX_TIPO_ROTULO.match(rotulo):
            # o rótulo é o próprio cargo ("Técnico de Gestão ... - Administrador")
            cargo = re.sub(r"(?i)\s*[-–]?\s*tipo\s*\w+\s*$", "", rotulo) or cargo
        aplicacao = "reaplicacao" if "reaplicacao" in _sem_acento(f"{titulo} {rotulo}") else None
        docs.append(Documento(tipo_doc, href, rotulo, cargo if tipo_doc.startswith("prova") else None,
                              nivel if tipo_doc.startswith("prova") else None, tipo, fase, data,
                              aplicacao if tipo_doc != "edital" else None))

    for bloco in soup.select("div.paragraph--type--texto-data"):
        t = bloco.select_one("time")
        data = date.fromisoformat(t["datetime"][:10]) if t and t.get("datetime") else None
        cabecalhos = {}   # nível de recuo -> texto
        for p in bloco.select(".field--name-field-td-texto p"):
            recuo = next((int(c[6:]) for c in (p.get("class") or []) if re.fullmatch(r"Indent\d", c)), 0)
            a = p.find("a", href=True)
            if a is None:
                texto = " ".join(p.get_text(" ", strip=True).split())
                if texto:
                    for k in [k for k in cabecalhos if k >= recuo]:
                        del cabecalhos[k]
                    cabecalhos[recuo] = texto
                continue
            titulo = cabecalhos.get(0, "")
            niveis = {k: v for k, v in cabecalhos.items() if k >= 1}
            nivel = next((_nivel(v) for v in niveis.values() if _nivel(v)), None)
            cargos = [v for k, v in sorted(niveis.items()) if not _nivel(v)]
            novo(a, titulo, cargos[-1] if cargos else None, nivel, data)
        for a in bloco.select("a[href]"):   # links fora de <p>
            novo(a, "", None, None, data)
    for a in soup.select("a[href]"):        # editais e demais fora dos blocos
        novo(a, "", None, None, None)
    return docs


def subpaginas(html, ref):
    """Links /concursos/<slug>/<sub> da página (concursos divididos por edital/cargo/área)."""
    base = urlparse(ref.url).path.rstrip("/") + "/"
    achados = {}
    for a in BeautifulSoup(html, "html.parser").select("main a[href], a[href]"):
        url = urljoin(ref.url, a["href"]).split("#", 1)[0].split("?", 1)[0]
        p = urlparse(url).path
        resto = p[len(base):].strip("/") if p.startswith(base) else ""
        if resto and "/" not in resto and not p.lower().endswith((".pdf", ".zip")):
            achados.setdefault(url, " ".join(a.get_text(" ", strip=True).split()).lstrip("»\xa0 "))
    return list(achados.items())


def _cargo_do_arquivo(url):
    """'201602_Professor_Brailista_(NM)_(ED01-NM003)_Tipo_1.pdf' -> 'Professor Brailista (NM)'."""
    nome = unquote(urlparse(url).path.rsplit("/", 1)[-1])
    nome = re.sub(r"\.pdf$", "", nome, flags=re.I)
    nome = re.sub(r"(?i)[_\-\s]*tipo[_\-\s]*\w+$", "", nome)
    nome = re.sub(r"_\d$", "", nome)
    nome = re.sub(r"\([A-Z]{2}\d+-[A-Z]+\d+\)", "", nome)
    nome = re.sub(r"^\d{4,8}[_\-\s]+", "", nome)
    return " ".join(nome.replace("_", " ").split())


def _nomear_cargos(docs, rotulo_subpagina):
    """Provas sem cargo na estrutura da página: usa o nome da subpágina (se há um só caderno-base)
    ou o nome do arquivo (se a subpágina reúne vários cargos)."""
    sem = [d for d in docs if d.tipo_doc.startswith("prova") and not d.cargo]
    if not sem:
        return
    nomes = {d.url: _cargo_do_arquivo(d.url) for d in sem}
    for d in sem:
        d.cargo = rotulo_subpagina if len(set(nomes.values())) == 1 and rotulo_subpagina else nomes[d.url]


# --------------------------------------------------------------- gabarito ---
def _ler_respostas(corpo):
    """{numero: GabaritoItem}. Números e letras saem em blocos, na ordem; o texto depois
    do último bloco (prosa) é ignorado tomando só tantas letras quantos números."""
    tokens = corpo.split()
    numeros, esperado = [], 1
    for t in tokens:
        if t.isdigit() and int(t) == esperado:
            numeros.append(esperado)
            esperado += 1
    marcas = [t for t in tokens if re.fullmatch(r"[A-E]\*{0,2}|\*", t)]
    if len(numeros) < 5 or len(marcas) < len(numeros):
        return None
    resultado = {}
    for n, t in zip(numeros, marcas):
        if t == "*":
            resultado[n] = GabaritoItem(None, "anulada")
        elif t.endswith("**"):
            resultado[n] = GabaritoItem(t[0], "alterada")
        else:
            resultado[n] = GabaritoItem(t[0])
    return resultado


REGEX_CABECALHO_GAB = re.compile(
    r"^[ \t]*(?:(?P<cargo>[^\n]*?)[ \t]*[–—-][ \t]*)?(?:PROVA[ \t]+(?:TIPO[ \t]*)?|TIPO[ \t]*)"
    r"(?P<tipo>\w+)[ \t]*(?:[–—-][ \t]*[^\n]*)?$",     # sufixo: "- BRANCA", "- Turno: Manhã"
    re.I | re.M)


def gabarito_do_texto(texto, tipo, cargo):
    """Seção "<cargo> – TIPO N" do gabarito; escolhe pelo cargo quando há vários."""
    marcas = list(REGEX_CABECALHO_GAB.finditer(texto))
    alvo, candidatos = normalizar(cargo), []
    for k, m in enumerate(marcas):
        if (m.group("tipo") or "").upper() != str(tipo).upper():
            continue
        fim = marcas[k + 1].start() if k + 1 < len(marcas) else len(texto)
        respostas = _ler_respostas(texto[m.end():fim])
        if not respostas:
            continue
        c = normalizar(re.sub(r"^\s*cn[sm]\d+\s*[-–—]\s*", "", m.group("cargo") or "", flags=re.I))
        pontos = 2 if c and c == alvo else 1 if c and (c in alvo or alvo in c) else 0.5 if not c else 0
        candidatos.append((pontos, -k, respostas))
    if not candidatos:
        return None
    melhor = max(candidatos, key=lambda c: c[:2])
    if melhor[0] == 0 and len(candidatos) > 1:
        return None     # várias seções, nenhuma casa com o cargo: melhor não adivinhar
    return melhor[2]


# ---------------------------------------------------------------- adapter ---
class Fgv(BancaAdapter):
    id = "fgv"
    nome = "FGV"

    def listar_concursos(self, cliente: Cliente):
        soup = BeautifulSoup(cliente.get(URL_CONCURSOS).text, "html.parser")
        ultima = self._ultima_pagina(soup)
        refs = []
        for pagina in range(ultima + 1):
            if pagina:
                soup = BeautifulSoup(cliente.get(f"{URL_CONCURSOS}?page={pagina}").text, "html.parser")
            aba = soup.select_one("#tab-text-129-content .view-concursos-realizados")
            if aba is None:
                raise RuntimeError("Aba Realizados da FGV não encontrada; o HTML do site mudou.")
            for a in aba.select(".view-content .views-row a[href]"):
                url = urljoin(URL_CONCURSOS, a["href"])
                refs.append(ConcursoRef(urlparse(url).path.rstrip("/").rsplit("/", 1)[-1],
                                        " ".join(a.get_text(" ", strip=True).split()), url))
        return refs

    @staticmethod
    def _ultima_pagina(soup):
        aba = soup.select_one("#tab-text-129-content .view-concursos-realizados")
        paginas = [0]
        for a in (aba.select(".pager a[href]") if aba else []):
            v = parse_qs(urlparse(a["href"]).query).get("page", [])
            if v and v[0].isdigit():
                paginas.append(int(v[0]))
        return max(paginas)

    def obter_concurso(self, cliente, slug):
        url = f"{URL_CONCURSOS}/{slug}"
        soup = BeautifulSoup(cliente.get(url).text, "html.parser")
        h1 = soup.find("h1")
        return ConcursoRef(slug, " ".join(h1.get_text(" ", strip=True).split()) if h1 else slug, url)

    def listar_documentos(self, cliente, ref):
        html = cliente.get(ref.url).text
        docs = documentos_da_pagina(html, ref.url)
        vistos = {d.url for d in docs}
        for url, rotulo in subpaginas(html, ref):     # páginas-índice (tceba, see-pe, aleto...)
            sub = documentos_da_pagina(cliente.get(url).text, url)
            _nomear_cargos(sub, rotulo)
            docs += [d for d in sub if d.url not in vistos]
            vistos |= {d.url for d in sub}
        return docs

    def ler_caderno(self, doc, pdf, pasta_saida):
        import pymupdf
        import scrape_fgv_questoes as legado   # parser de PDF ainda vive no script original
        with pymupdf.open(str(pdf)) as d:
            linhas, figuras = legado.fluxo_de_linhas(d)
            brutas = legado.parse_questoes(linhas)
            usadas = [Path(i).name for q in brutas for i in q["imagens"]]
            pasta_img = Path(pasta_saida) / "imagens"
            if usadas:
                legado.salvar_imagens(d, figuras, usadas, pasta_img)
            capa = d[0].get_text()
        questoes = []
        # nº usual de alternativas do caderno (4 ou 5), para as questões cujas opções são só imagem
        tamanhos = [len(q["alternativas"]) for q in brutas if len(q["alternativas"]) in (4, 5)]
        usual = max(set(tamanhos), key=tamanhos.count) if tamanhos else 5
        for q in brutas:
            nomes = [Path(i).name for i in q["imagens"]]
            if not q["alternativas"] and nomes:     # opções só na figura (ex.: quadro como imagem)
                q["alternativas"] = {l: f"[alternativa {l} apenas na imagem]" for l in "ABCDE"[:usual]}
            shas = [hashlib.sha256((pasta_img / n).read_bytes()).hexdigest()[:16] for n in nomes]
            questoes.append(QuestaoLida(
                numero=q["numero"], enunciado=q["enunciado"], alternativas=q["alternativas"],
                texto_apoio=q["texto_apoio"], imagens=nomes, imagens_sha=shas,
                disciplina_raw=q["disciplina"], juridica=q["disciplina_juridica"]))
        m = re.search(r"(?i)conten(?:do|ha)\s+(\d+|[a-zçê]+)\s*(?:\([^)]*\)\s*)?quest", capa)
        esperado = None
        if m:
            esperado = int(m.group(1)) if m.group(1).isdigit() else NUMEROS.get(_sem_acento(m.group(1)))
        return CadernoLido(questoes, esperado, doc.data, doc.nivel or _nivel(capa))

    def ler_gabarito(self, doc, cargo, textos):
        import pymupdf
        for _, pdf in textos:
            with pymupdf.open(str(pdf)) as d:
                texto = "\n".join(p.get_text() for p in d)
            resp = gabarito_do_texto(texto, doc.caderno_tipo, cargo)
            if resp:
                return resp
        return {}
