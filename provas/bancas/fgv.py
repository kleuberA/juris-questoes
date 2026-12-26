"""Adapter FGV (conhecimento.fgv.br).

Cargo e nível vêm da estrutura da página do concurso: cada bloco de data traz um título
("Prova Objetiva"), cabeçalhos recuados (`Indent1..3`: nível/cargo) e os links "Tipo N".
O leitor do PDF fica em `core/extrator_fgv.py`.
"""
import functools
import hashlib
import os.path
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from ..core.http import Cliente
from ..core.models import CARGO_UNICO, GabaritoItem, QuestaoLida, VinculoGabarito
from ..core.normalize import normalizar
from ..core.pdf import texto_corrido
from .base import BancaAdapter, CadernoLido, ConcursoRef, Documento

RAIZ = "https://conhecimento.fgv.br"
URL_CONCURSOS = f"{RAIZ}/concursos"
ABAS = {"andamento": "#tab-text-127-content .view-concursos-em-andamento",
        "realizados": "#tab-text-129-content .view-concursos-realizados"}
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


def slug_da_url(url):
    """'/concursos/tjpb26' -> 'tjpb26'; fora de /concursos/ o caminho inteiro, com '__' no lugar
    de '/' ('/exames/cfc/2026.3' -> 'exames__cfc__2026.3'): o último trecho sozinho colide
    ('2026.1' existe no CFC e no EQT)."""
    partes = urlparse(url).path.strip("/").split("/")
    if len(partes) == 2 and partes[0] == "concursos":
        return partes[1]
    return "__".join(partes) if len(partes) > 1 else partes[0]


def url_do_slug(slug):
    return f"{RAIZ}/{slug.replace('__', '/')}" if "__" in slug else f"{URL_CONCURSOS}/{slug}"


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
        if re.fullmatch(r"\s*gabarito( oficial)?( da prova( escrita)?( objetiva)?)?\s*", rot):
            return "gabarito_prelim", None, "objetiva"     # DPE-MS 2021 não diz qual é: vale como preliminar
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


FAMILIAS_APLICACAO = (("Curso de Formação", re.compile(r"curso de forma")), ("Reabertura", re.compile(r"reabertura")))


def separar_aplicacoes(docs):
    """A mesma página pode trazer a prova do concurso e, meses depois, a do curso de formação, a da reabertura e as sub
    judice, com os mesmos cargos e tipos (RFB 2022: cinco aplicações do Auditor). Sem separar, a prova de 2023 recebia o
    gabarito do curso de 2026. Cada gabarito preliminar sai no dia em que o caderno é publicado, e o definitivo é o
    seguinte da mesma família. A primeira prova comum fica sem rótulo; as outras ganham o nome e a data."""
    def familia(d):
        texto = _sem_acento(d.rotulo)
        return next((nome for nome, regex in FAMILIAS_APLICACAO if regex.search(texto)), "")

    gabaritos = [d for d in docs if d.tipo_doc in ("gabarito_prelim", "gabarito_def") and d.data and not d.aplicacao]
    provas = [d for d in docs if d.tipo_doc == "prova_objetiva" and d.data and not d.aplicacao]
    datas = {}
    for d in provas:
        datas.setdefault((d.cargo, d.caderno_tipo), set()).add(d.data)
    repetido = any(len(v) > 1 for v in datas.values())
    if not repetido and not any(familia(g) for g in gabaritos):
        return
    rodadas, do_gabarito = [], []      # (família, data em que o caderno saiu)
    for g in sorted(gabaritos, key=lambda g: (g.data, g.tipo_doc == "gabarito_def")):
        nome = familia(g)
        anterior = next((r for r in reversed(rodadas) if r[0] == nome), None)
        separa = nome or repetido
        if anterior is None or (separa and g.tipo_doc == "gabarito_prelim" and anterior[1] != g.data):
            anterior = (nome, g.data)
            rodadas.append(anterior)
        do_gabarito.append((g, anterior))
    primeira = next((r for r in rodadas if not r[0]), None)

    def rotulo(rodada):
        return None if rodada == primeira else f"{rodada[0] or 'Aplicação'} {rodada[1]:%d/%m/%Y}"

    for g, rodada in do_gabarito:
        g.aplicacao = rotulo(rodada)
    for d in provas:
        perto = min(rodadas, key=lambda r: abs((r[1] - d.data).days), default=None)
        if perto and abs((perto[1] - d.data).days) <= 15:
            d.aplicacao = rotulo(perto)
        elif len(datas[(d.cargo, d.caderno_tipo)]) > 1 and d.data != min(datas[(d.cargo, d.caderno_tipo)]):
            d.aplicacao = f"Aplicação {d.data:%d/%m/%Y}"     # sem gabarito próprio: não toma emprestado o de outra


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


REGEX_TIPO_NO_NOME = re.compile(r"(?i)[\s_\-]*\btipo[\s_\-]*0*[1-9]\b(?:[\s_\-]+(?:\d|colorida|revisada|ajustada|alterada|retificad[ao]|\d{6}))*")
REGEX_CODIGO_NO_FIM = re.compile(r"(?i)[\s_\-]*c?n[smf][a-z]{0,2}\d{2,3}$")
REGEX_CODIGO_NO_INICIO = re.compile(r"(?i)^c?n[smf][a-z]{0,2}\d{2,3}[\s_\-]+")


def _cargo_limpo_do_arquivo(url):
    """'cns101-delegado-de-policia-cns101-tipo-1.pdf' -> 'Delegado de policia'."""
    nome = re.sub(r"(?i)\.pdf$", "", unquote(urlparse(url).path.rsplit("/", 1)[-1])).replace("_", " ")
    nome = REGEX_TIPO_NO_NOME.sub(" ", " ".join(nome.split())).strip(" -")
    nome = re.sub(r"(?i)^([a-z]{1,5}\d{2,3})[\s\-]+(.+?)[\s\-]+\1$", r"\2", nome)     # "g002-anestesiologia-g002"
    nome = REGEX_CODIGO_NO_INICIO.sub("", REGEX_CODIGO_NO_FIM.sub("", " ".join(nome.split()).strip(" -")))
    nome = re.sub(r"\s\d{6}$", "", nome)
    if " " not in nome:
        nome = nome.replace("-", " ")
    return nome[:1].upper() + nome[1:]


def nomear_provas_sem_cargo(docs):
    """A página principal às vezes lista "Tipo 1, Tipo 2..." de vários cargos sem dizer o nome de nenhum (PC-PR 2026: delegado,
    agente e papiloscopista; TJ-RO 2021: sete cargos). Todas viravam o cargo "Único" e só UMA era lida. O nome vem do arquivo.
    Um cargo só, ou arquivos sem nome útil (um por tipo: "anexo-sem-titulo-00306"), continua sem nome."""
    sem = [d for d in docs if d.tipo_doc == "prova_objetiva" and not d.cargo]
    nomes = {d.url: _cargo_limpo_do_arquivo(d.url) for d in sem}
    codigos = {}        # o mesmo cargo em duas provas (SEPLAG-RJ 2026: CNS01 e CNS02): o código do arquivo separa
    for d in sem:
        if m := REGEX_CODIGO_NO_FIM.search(REGEX_TIPO_NO_NOME.sub("", re.sub(r"(?i)\.pdf$", "", unquote(d.url)))):
            codigos.setdefault(_sem_acento(nomes[d.url]), {})[d.url] = m.group(0).strip(" _-").upper()
    for do_nome in codigos.values():
        if len(set(do_nome.values())) > 1:
            nomes |= {url: f"{nomes[url]} ({codigo})" for url, codigo in do_nome.items()}
    tipos = {}
    for d in sem:
        tipos.setdefault(_sem_acento(nomes[d.url]), []).append(d.caderno_tipo)
    if len(tipos) < 2 or (all(len(t) == 1 for t in tipos.values()) and len({t[0] for t in tipos.values()}) == len(tipos)):
        return
    primeiro = {}
    for d in sem:
        d.cargo = primeiro.setdefault(_sem_acento(nomes[d.url]), nomes[d.url])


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


PALAVRAS_VAZIAS = {"de", "da", "do", "das", "dos", "e", "em", "a", "o", "para", "com", "nivel", "prova",
                   "tipo", "cargo", "especialidade", "ed", "edital", "cbo"}
RUIDO_CAPA = {"branca", "amarela", "verde", "rosa", "cinza", "manha", "tarde", "noite", "turno", "objetiva",
              "discursiva", "sua", "caderno", "provas"}     # linhas da capa que não falam do cargo
REGEX_CODIGO = re.compile(r"(?i)\b(cn[sm]\d{3}|[a-z]{2}\d{2}-[a-z]{2}\d{3}|[a-e]\d{3})\b")   # "CNS106", "ED02-NS002", "A101"
SIGLAS_NIVEL = {"nm": "medio", "ns": "superior", "nf": "fundamental", "nt": "tecnico"}
REGEX_FIM_CAPA = re.compile(r"(?i)al[ée]m deste|as quest[õo]es|instru[çc][õo]es|verifique se|sua prova")


SIGLAS_AREA = {"ti": ["tecnologia", "informacao"], "tic": ["tecnologia", "informacao", "comunicacao"],
               "rh": ["recursos", "humanos"]}       # "Analista de Sistemas (TI)" x "Tecnologia da Informação" na capa


REGEX_JORNADA = re.compile(r"(?i)\b(\d{2})\s*h(?:/s|oras?|rs?)?\b")


def _tokens_cargo(texto):
    """Palavras que identificam um cargo: sem acento, sem artigos/rótulos, "NM" -> "medio", "TI" -> "tecnologia informacao"."""
    texto = REGEX_JORNADA.sub(" ", texto or "")         # quem separa as jornadas é `_da_mesma_jornada`
    brutos = normalizar(re.sub(r"\(.*?\)", lambda m: " " + m.group(0)[1:-1] + " ", texto)).split()
    saida = []
    for t in brutos:
        if t in PALAVRAS_VAZIAS or re.fullmatch(r"\d+", t):
            continue
        saida.extend(SIGLAS_AREA.get(t) or [SIGLAS_NIVEL.get(t, t)])
    return saida


def _distancia(a, b, limite=3):
    """Distância de edição (Levenshtein), parando em `limite`."""
    if abs(len(a) - len(b)) >= limite:
        return limite
    anterior = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        atual = [i]
        for j, cb in enumerate(b, 1):
            atual.append(min(anterior[j] + 1, atual[j - 1] + 1, anterior[j - 1] + (ca != cb)))
        anterior = atual
    return min(anterior[-1], limite)


def _parecidos(a, b):
    """Mesma palavra a menos de um erro de digitação ("Brailista"/"Braillista") ou da terminação
    ("Defensor"/"Defensoria"). Não basta parecer: "Elétrica" x "Eletrônica" e "Neurologista" x
    "Pneumologista" são cargos diferentes (2 letras de diferença; começo diferente)."""
    if a == b:
        return True
    if min(len(a), len(b)) >= 6 and a[:3] == b[:3] and _distancia(a, b) <= 1:
        return True
    return min(len(a), len(b)) >= 8 and a[:7] == b[:7]


def _casar(tk, ev):
    """Quantas palavras do título casam, uma a uma, com palavras distintas da evidência. Conta
    repetição: "Controle Externo - Controle Externo" tem 5 palavras e não cabe em "CONTROLE EXTERNO"."""
    livres, casadas = list(ev), 0
    for t in tk:
        for i, e in enumerate(livres):
            if _parecidos(t, e):
                del livres[i]
                casadas += 1
                break
    return casadas


NIVEIS_SOLTOS = {"superior", "medio", "fundamental"}   # "Advogado (Superior)": nível que a capa às vezes omite


def _f1(tk, ev):
    """(F1, precisão) entre as palavras do título da seção (tk) e as de uma evidência (ev): a precisão
    pune palavra do título que a evidência não tem ("Educação Física" contra "Professor de Física"), a
    cobertura pune título genérico demais ("Analista Judiciário" contra "... - Assistente Social").
    Nível de escolaridade no título que a evidência não tem não conta contra."""
    if not tk or not ev:
        return 0.0, 0.0
    m = _casar(tk, ev)
    sobra_nivel = sum(1 for t in tk if t in NIVEIS_SOLTOS and not any(_parecidos(t, e) for e in ev))
    p = m / max(len(tk) - sobra_nivel, 1)
    r = m / len(ev)
    return (2 * p * r / (p + r) if p + r else 0.0), p


@dataclass
class Evidencias:
    """O que o caderno diz do próprio cargo, para conferir com o título de cada seção do gabarito."""
    nomes: list = field(default_factory=list)     # tokens do nome na página e no nome do arquivo da prova
    capa: list = field(default_factory=list)      # tokens de janelas de 1 a 3 linhas do topo da capa
    codigos: set = field(default_factory=set)     # "cns106": código do cargo no arquivo ou na capa
    capa_identifica: bool = False                 # o topo da capa tem texto (deveria trazer o cargo)


REGEX_CODIGO_COLADO = re.compile(r"(?i)(?<=[a-zà-ú])c?n[sm]\d{3}$")      # "as-tecnico em enfermagemnm205" (SEMAD Manaus 2022)


def evidencias_do_caderno(cargo, capa=None, url_prova=None):
    """Três fontes independentes do cargo: o nome na página do concurso, o nome do arquivo da prova e
    as linhas do topo da capa (o cargo vem numa linha própria: "PROFESSOR DE FÍSICA")."""
    nomes = [cargo] if isinstance(cargo, str) else list(cargo or [])
    if url_prova:
        nomes.append(_cargo_do_arquivo(url_prova))
    ev = Evidencias()
    for n in nomes:
        n = re.sub(r"\s*\((?:reaplica[çc][ãa]o)\)\s*$", "", n or "", flags=re.I)
        n = REGEX_CODIGO_COLADO.sub("", n)
        tk = [t for t in _tokens_cargo(n) if not REGEX_CODIGO.fullmatch(t)]
        if tk and normalizar(n) != normalizar(CARGO_UNICO) and tk not in ev.nomes:
            ev.nomes.append(tk)
    cabeca = REGEX_FIM_CAPA.split(capa or "", 1)[0][:1200]
    linhas = [[t for t in _tokens_cargo(l) if t not in RUIDO_CAPA] for l in cabeca.split("\n")]
    linhas = [l for l in linhas if l]
    for i in range(len(linhas)):
        for w in (1, 2, 3):
            if i + w <= len(linhas):
                ev.capa.append([t for l in linhas[i:i + w] for t in l])
    for l in cabeca.split("\n"):        # "E ENSINO MÉDIO – ARTES": a especialidade vem depois do travessão
        partes = [p for p in re.split(r"\s+[-–—]\s+", l) if p.strip()]
        for p in partes[1:] if len(partes) > 1 else []:
            tk = [t for t in _tokens_cargo(p) if t not in RUIDO_CAPA]
            if tk and tk not in ev.capa:
                ev.capa.append(tk)
    ev.capa_identifica = sum(len(l) for l in linhas) >= 2
    ev.codigos = {c.lower() for c in REGEX_CODIGO.findall(f"{unquote(url_prova or '')} {cabeca} {' '.join(nomes)}")}
    return ev


def variantes_do_titulo(rotulo):
    """[(tokens, peso)] do título inteiro (peso 1) e dos pedaços entre travessões: o final ("... - Assistente
    Administrativo", a capa só diz "ASSISTENTE ADMINISTRATIVO") e o começo ("Cirurgia Geral - Acesso Direto")."""
    segmentos = [s for s in re.split(r"\s+[-–—]\s+|\s*[–—]\s*", rotulo or "") if s.strip()]
    variantes = [(_tokens_cargo(rotulo), 1.0)]
    variantes += [(_tokens_cargo(" ".join(segmentos[i:])), 0.95) for i in range(1, len(segmentos))]
    variantes += [(_tokens_cargo(" ".join(segmentos[:i])), 0.9) for i in range(1, len(segmentos))]
    return [(tk, peso) for tk, peso in variantes if tk or peso == 1.0]


def pedacos_comuns(rotulos):
    """Pedaços de título (começo ou final) que aparecem em mais de um cargo do gabarito: "Professor de Educação
    Básica" está em todas as seções e não diz qual é a de Filosofia. Só pedaço que distingue vale como evidência
    (a mesma ideia do IDF: palavra que está em todo documento não discrimina nenhum)."""
    vistos, distintos = {}, {normalizar(r): r for r in rotulos}     # o normalizado tira o travessão
    for chave, r in distintos.items():
        for tk, peso in variantes_do_titulo(r)[1:]:
            vistos.setdefault(tuple(sorted(tk)), set()).add(chave)
    return {k for k, donos in vistos.items() if len(donos) > 1}


def _menos_uma_vez(palavras, comuns):
    """As palavras sem a 1ª ocorrência de cada palavra comum: "Educação" de "Educação Básica" sai, mas o de
    "Educação Física" fica (é o que separa esse cargo de "Física")."""
    faltam, saida = set(comuns), []
    for t in palavras:
        if t in faltam:
            faltam.discard(t)
        else:
            saida.append(t)
    return saida


def palavras_em_todas(rotulos, minimo=3):
    """Palavras presentes no título de todas as seções do gabarito (com pelo menos `minimo` títulos distintos)."""
    distintos = {normalizar(r): set(_tokens_cargo(r)) for r in rotulos}
    if len(distintos) < minimo:
        return frozenset()
    return frozenset(set.intersection(*distintos.values()))


def pontuar_secao(rotulo, ev, codigo=None, comuns=frozenset(), ubiquos=frozenset()):
    """(nota 0..1+, desempate, precisão) do título de uma seção do gabarito para este caderno. Vale a
    melhor concordância com qualquer evidência, para o título inteiro ou um pedaço que distingue a seção
    (ver variantes_do_titulo e pedacos_comuns). `precisão`: fração das palavras do título que a melhor
    evidência tem. Título vazio ("PROVA TIPO 1") é neutro: 0,5. Código de cargo igual decide; diferente
    derruba."""
    if codigo and ev.codigos:
        return (1.5, 1.5, 1.0) if codigo.lower() in ev.codigos else (0.0, 0.0, 0.0)
    variantes = variantes_do_titulo(rotulo)
    if not variantes[0][0]:
        return 0.5, 0.5, 1.0
    variantes = variantes[:1] + [(tk, peso) for tk, peso in variantes[1:] if tuple(sorted(tk)) not in comuns]
    fontes = (ev.nomes, ev.capa)
    if ubiquos:
        # palavra que está no título de TODAS as seções ("Professor de Educação Básica") não distingue nenhuma:
        # contava como acerto igual para "Artes" e "Língua estrangeira - Inglês" e o título mais curto ganhava
        variantes = [(_menos_uma_vez(tk, ubiquos) or tk, peso) for tk, peso in variantes]
        fontes = tuple([_menos_uma_vez(e, ubiquos) or e for e in fonte] for fonte in fontes)
    por_fonte, melhor = [], (0.0, 0.0)
    for fonte in fontes:
        topo = (0.0, 0.0)
        for tk, peso in variantes:
            for e in fonte:
                f, p = _f1(tk, e)
                topo = max(topo, (f * peso, p))
        por_fonte.append(topo[0])
        melhor = max(melhor, topo)
    return melhor[0], sum(por_fonte), melhor[1]


FUNCOES = {"analista", "tecnico", "auxiliar", "assistente", "auditor", "professor", "juiz", "procurador", "defensor",
           "promotor", "delegado", "escrivao", "investigador", "perito", "oficial", "soldado", "fiscal", "agente",
           "advogado", "medico", "enfermeiro", "engenheiro", "notario"}
NAO_DISTINGUE = NIVEIS_SOLTOS | {"area", "se", "sem"}
NOTA_CONTRADIZ = 0.25       # abaixo de NOTA_MINIMA: a seção nunca é aceita


def contradiz(rotulo, ev, minimo=2):
    """O título da seção é de outro cargo, por mais que um pedaço dele case. Dois casos:
    a função é outra ("Técnico de Atividade Judiciária - Sem Especialidade" para o "Analista Judiciário - Sem
    Especialidade", TJ-RJ 2025: o final igual dava nota 0,95) e a especialidade é outra ("Auditor Interno - Ciência da
    Computação" para o Auditor Interno - Direito, PBH 2023, quando só essa seção pôde ser lida).
    `minimo`: quantas palavras alheias no título acusam outra especialidade."""
    titulo = [t for t in _tokens_cargo(rotulo) if t != "conteudo"]
    fontes = [t for fonte in (ev.nomes, ev.capa) for e in fonte for t in e]
    if not titulo or not fontes:
        return False
    if titulo[0] in FUNCOES and titulo[0] not in fontes and FUNCOES & set(fontes):
        return True
    # "de 3ª Classe" é o degrau da carreira, não outra especialidade: a capa diz só "PERITO LEGISTA" (PC-RJ 2021)
    sobra = [t for t in titulo if t not in NIVEIS_SOLTOS and t != "classe" and not re.fullmatch(r"\d+[ªºa]", t)
             and not any(_parecidos(t, e) for e in fontes)]
    if len(sobra) < minimo:
        return False
    # sobra palavra no título: só é outro cargo se também falta nele uma palavra do nome do cargo (sem isto,
    # "Auditor Federal de Finanças e Controle - Contábil" cairia para a "Área Contábil" da STN)
    # ("direitocns103" é a palavra colada no código do cargo pelo nome do arquivo)
    nomes = [[re.sub(r"(?:cn[sm]|cqd)\d+$", "", t) for t in e] for e in ev.nomes]
    return bool(nomes) and all(any(not any(_parecidos(t, r) for r in titulo) for t in e
                                   if t and t not in NAO_DISTINGUE and not re.search(r"\d", t)) for e in nomes)


def especialidade_alheia(rotulo, ev):
    """Só o começo do título é deste cargo: nada do que vem depois do 1º travessão aparece na página, no arquivo ou na
    capa. "Analista Legislativo - Técnica Legislativa" casava com a linha "ANALISTA LEGISLATIVO" da capa do Médico da Área
    Medicina de Emergência e dava nota 0,9 (Câmara 2023)."""
    inicio, _, resto = re.sub(r"\s+[-–—]\s+", "\0", rotulo or "", count=1).partition("\0")
    inicio = _tokens_cargo(inicio)
    proprias = [t for t in _tokens_cargo(resto) if t not in NAO_DISTINGUE | {"bacharel", "licenciatura"}
                and not any(_parecidos(t, i) for i in inicio)]
    fontes = [t for fonte in (ev.nomes, ev.capa) for e in fonte for t in e]
    return bool(inicio and proprias) and contradiz(rotulo, ev, 1) and not any(
        _parecidos(t, e) or len(t) > 6 and t[:6] == e[:6] for t in proprias for e in fontes)    # "Enfermeiro" x "enfermagem"


def pontuar_cargo(rotulo, alvo, capa=None):
    """Atalho: nota do título `rotulo` para os nomes `alvo` e o texto da capa."""
    return pontuar_secao(rotulo, evidencias_do_caderno(alvo, capa))[0]


REGEX_MARCA = re.compile(r"[A-E]\*{0,2}|\*")
REGEX_PAGINA = re.compile(r"(?i)p[áa]gina\s+\d+\s+de\s+\d+")
REGEX_FORA_DO_CABECALHO = re.compile(r"(?i)gabarito|aplicadas?\b|anulad|^\(\*\)")
# "- Turno: Manhã", "TIPO 1 (Manhã)" (RFB 2022), "TIPO 1 - MANHÃ" (SMF-RJ 2023)
REGEX_TURNO_CAB = re.compile(r"(?i)\s*[-–—(]\s*(?:turno\s*:?\s*)?(manh[ãa]|tarde|noite)\s*\)?\s*$")
REGEX_TURNO_DEPOIS_DE_PROVA = re.compile(r"(?i)^\s*prova\b[^-–—]{0,40}[-–—]\s*(manh[ãa]|tarde|noite)\s+(?=\S)")   # "PROVA 1 - MANHÃ Auditor"
REGEX_DATA_POR_EXTENSO = re.compile(r"(?i)\bde\s+\w+\s+de\s+(?:19|20)\d\d\s*\.$")     # fim de um parágrafo do edital, não título
REGEX_TURNO_CAPA = re.compile(r"(?im)(?:[-–—]\s*|^\W*)(manh[ãa]|tarde|noite)\b(?=\W*$|\s*[-–—)])")  # "– MANHÃ", linha "MANHÃ"
REGEX_TURNO_PREFIXO = re.compile(r"(?i)^\s*(?:turno\s*:?\s*)?(manh[ãa]|tarde|noite)\s*(?:[-–—:]\s*|\s(?=\S))")  # "MANHÃ - AUDITOR", "TURNO: MANHÃ AUDITOR"
REGEX_COR_NO_FIM = re.compile(r"(?i)\s*\((?:branca|verde|amarela|azul|rosa|cinza)\)\s*$")    # "... PROVA TIPO 1 (BRANCA)"
REGEX_TIPO_CAPA = re.compile(r"(?i)\b(?:prova\s+)?tipo\s*[:\-–]?\s*0*(\d)\b")
REGEXES_TIPO_CAB = [      # do mais explícito ao mais frouxo; o tipo é número ou uma letra (não "Tipografia")
    re.compile(r"(?i)[-–—\s]*\b(?:prova\s+)?tipo\s*[:_]?\s*(\d+|[a-z])\b(?:\s*[-–—]\s*[^-–—]*)?$"),
    re.compile(r"(?i)[-–—\s]*\bprova\s+(\d+|[a-z])\b(?:\s*[-–—]\s*[^-–—]*)?$"),
    re.compile(r"[-–—]\s*(\d+)\s*$"),
]


def _item_do_gabarito(t):
    if t == "*":
        return GabaritoItem(None, "anulada")
    return GabaritoItem(t[0], "alterada") if t.endswith("**") else GabaritoItem(t[0])


def _linhas_do_gabarito(texto):
    """Linhas sem vazias; "1 A" numa linha só vira duas ("1", "A")."""
    saida = []
    for bruta in texto.split("\n"):
        linha = " ".join(bruta.split())
        if not linha:
            continue
        m = re.fullmatch(r"(\d+) ([A-E]\*{0,2}|\*)", linha)
        saida.extend(m.groups() if m else [linha])
    # um "c" minúsculo no meio das respostas (Câmara 2023, Área XIII) fazia a seção inteira se perder
    marca = [bool(REGEX_MARCA.fullmatch(x)) or x.isdigit() for x in saida]
    for i in range(1, len(saida) - 1):
        if marca[i - 1] and marca[i + 1] and re.fullmatch(r"[a-e]\*{0,2}|[A-E]\.", saida[i]):     # "C." (RFB, curso de 2024)
            saida[i] = saida[i].upper().rstrip(".")
    return saida


def _inicio_de_secao(L, i):
    """Na linha i (que é "1") começa uma tabela de respostas? 'intercalada' ("1 A 2 C 3 B": o gabarito
    definitivo de 2026) | 'blocos' (todos os números, depois todas as letras) | None."""
    if L[i] != "1" or i + 4 >= len(L):
        return None
    if REGEX_MARCA.fullmatch(L[i + 1]):
        return "intercalada" if L[i + 2] == "2" and REGEX_MARCA.fullmatch(L[i + 3]) else None
    return "blocos" if L[i:i + 5] == ["1", "2", "3", "4", "5"] else None


def _cabecalho_antes(L, i):
    """Até 3 linhas de texto logo acima da tabela (o cargo pode quebrar em duas): para na última
    resposta da tabela anterior, no "Página N de M" e nas linhas de título do documento."""
    partes = []
    for j in range(i - 1, max(-1, i - 4), -1):
        if L[j].isdigit() or REGEX_MARCA.fullmatch(L[j]) or REGEX_PAGINA.fullmatch(L[j]) \
                or REGEX_FORA_DO_CABECALHO.search(L[j]) or REGEX_DATA_POR_EXTENSO.search(L[j]):
            break
        partes.insert(0, L[j])
    while partes and partes[0][:1].islower():     # título de cargo começa com maiúscula: o resto é prosa
        partes.pop(0)
    return partes


def decompor_cabecalho(partes):
    """(cargo, tipo, turno) de "Cargo – Tipo 1", "Cargo - PROVA 2", "Cargo - 1 - Turno Manhã"..."""
    h = REGEX_COR_NO_FIM.sub("", " ".join(" ".join(partes).split()))
    turno = None
    m = REGEX_TURNO_CAB.search(h)
    if m:
        turno, h = _sem_acento(m.group(1)), h[:m.start()]
    m = REGEX_TURNO_PREFIXO.match(h) or REGEX_TURNO_DEPOIS_DE_PROVA.match(h)
    if m:
        turno, h = _sem_acento(m.group(1)), h[m.end():]
    tipo = None
    for rx in REGEXES_TIPO_CAB:
        m = rx.search(h)
        if m:
            tipo, h = m.group(1).upper(), h[:m.start()]
            break
    cargo = re.sub(r"^\s*cn[sm]\d+\s*[-–—]\s*", "", h.strip(" -–—"), flags=re.I)
    return cargo, tipo, turno


def _codigo_do_cabecalho(partes):
    m = REGEX_CODIGO.search(" ".join(partes))
    return m.group(1).lower() if m else None


REGEX_TURNO_DA_PAGINA = re.compile(r"(?i)\baplicadas?\b.*?[-–—]\s*(?:turno\s*:?\s*)?(manh[ãa]|tarde|noite)?\s*$")


def _turnos_da_pagina(L):
    """Turno dito só no alto da página ("APLICADAS NO DIA 07/07/2024 - TARDE"), linha a linha: o título das seções
    da manhã e da tarde é igual, e sem isto as duas empatam (STN 2024)."""
    saida, atual = [], None
    for i, linha in enumerate(L):
        if REGEX_FORA_DO_CABECALHO.search(linha) and re.search(r"(?i)\baplicadas?\b", linha):
            m = REGEX_TURNO_DA_PAGINA.search(linha)
            seguinte = L[i + 1] if i + 1 < len(L) else ""
            t = m and (m.group(1) or (seguinte if re.fullmatch(r"(?i)manh[ãa]|tarde|noite", seguinte) else None))
            atual = _sem_acento(t) if t else None
        saida.append(atual)
    return saida


REGEX_TIPOS_LADO_A_LADO = re.compile(r"(?i)^Conte[úu]do - Tipo \d$")


def _tipos_lado_a_lado(L):
    """Tabela com os tipos em colunas ("Conteúdo - Tipo 1 ... Tipo 4", PBH 2023): o texto sai "1 D 1 A 1 B 1 D 2 A ...",
    com o cargo só no começo e a tabela seguindo na outra página. Devolve uma tabela por tipo, no formato de sempre. O
    cargo em que a contagem 1, 2, 3... se quebra fica de fora."""
    if not any(REGEX_TIPOS_LADO_A_LADO.match(x) for x in L):
        return L
    marca = lambda x: "*" if x.lower() == "anulada" else x if REGEX_MARCA.fullmatch(x) else None
    pares = [(i, int(L[i]), marca(L[i + 1])) for i in range(len(L) - 1) if L[i].isdigit() and marca(L[i + 1])]
    saida, k = [], 0
    while k < len(pares):
        colunas = 0
        while k + colunas < len(pares) and pares[k + colunas][1] == 1:
            colunas += 1
        if not colunas:
            k += 1
            continue
        partes, linhas, n = _cabecalho_antes(L, pares[k][0]), [], 1
        while k + colunas <= len(pares) and all(x[1] == n for x in pares[k:k + colunas]):
            linhas.append([x[2] for x in pares[k:k + colunas]])
            k, n = k + colunas, n + 1
        if partes and (k == len(pares) or pares[k][1] == 1):
            for c in range(colunas):
                saida += [f"{' '.join(partes).rstrip(' :')} – Tipo {c + 1}"]
                saida += [x for q, linha in enumerate(linhas, 1) for x in (str(q), linha[c])]
    return saida


@functools.lru_cache(maxsize=64)       # o mesmo gabarito serve a todos os cargos; ninguém altera as seções
def secoes_do_gabarito(texto):
    """[(cargo, tipo, turno, {número: GabaritoItem}, código)] de um PDF de gabarito, nos dois layouts:
    "Cargo – Tipo 1" com as respostas em blocos, e "Cargo - 1 - Turno Manhã" com número e letra
    intercalados. O cargo e o tipo vêm do título acima de cada tabela."""
    L = _tipos_lado_a_lado(_linhas_do_gabarito(texto))
    turnos = _turnos_da_pagina(L)
    achadas = []
    for i in range(len(L)):
        forma = _inicio_de_secao(L, i)
        if forma:
            partes = _cabecalho_antes(L, i)
            achadas.append((i - len(partes), i, forma, partes))
    secoes = []
    for k, (_, i, forma, partes) in enumerate(achadas):
        if forma == "intercalada":
            respostas, esperado, j = {}, 1, i
            while j + 1 < len(L) and L[j] == str(esperado) and REGEX_MARCA.fullmatch(L[j + 1]):
                respostas[esperado] = _item_do_gabarito(L[j + 1])
                esperado, j = esperado + 1, j + 2
        else:
            fim = achadas[k + 1][0] if k + 1 < len(achadas) else len(L)
            respostas = _ler_respostas("\n".join(L[i:fim]))
        if respostas and len(respostas) >= 5:
            cargo, tipo, turno = decompor_cabecalho(partes)
            secoes.append((cargo, tipo, turno or turnos[i], respostas, _codigo_do_cabecalho(partes)))
    return secoes


def _secoes_pelo_regex(texto):
    """Leitor antigo (só "PROVA TIPO N" com respostas em blocos): rede de segurança."""
    marcas = list(REGEX_CABECALHO_GAB.finditer(texto))
    secoes = []
    for k, m in enumerate(marcas):
        fim = marcas[k + 1].start() if k + 1 < len(marcas) else len(texto)
        respostas = _ler_respostas(texto[m.end():fim])
        if respostas:
            cab = m.group("cargo") or ""
            rotulo = re.sub(r"^\s*cn[sm]\d+\s*[-–—]\s*", "", cab, flags=re.I)
            secoes.append((rotulo, (m.group("tipo") or "").upper(), None, respostas, _codigo_do_cabecalho([cab])))
    return secoes


NOTA_MINIMA = 0.30      # abaixo disso, com outras seções no gabarito, nenhuma é deste cargo
NOTA_SEGURA = 0.50      # abaixo disso, se a capa fala de outro cargo, a seção é de outro cargo
NOTA_ALTA = 0.75
NOTA_FRACA = 0.60       # casou pela metade: qualquer especialidade alheia no título derruba
NOTA_TITULO_INTEIRO = 0.95      # abaixo disso só um pedaço do título casou
MARGEM_EMPATE = 0.03
MARGEM_SOMA = 0.2       # diferença na soma das fontes (página + capa) que desfaz um empate de nota
PRECISAO_MINIMA = 0.66  # o título tem palavra demais que nenhuma evidência traz ("Procurador Municipal" para
                        # "PROFESSOR DE ARTES" só casava "MUNICIPAL", da linha da prefeitura)


def tipo_da_capa(capa):
    """'1' de "PROVA TIPO 1" / "TIPO 1 – BRANCA" no topo da capa: a página nem sempre diz o tipo."""
    m = REGEX_TIPO_CAPA.search((capa or "")[:1500])
    return m.group(1) if m else None


def turno_da_capa(capa):
    m = REGEX_TURNO_CAPA.search(REGEX_FIM_CAPA.split(capa or "", 1)[0][:1200])
    return _sem_acento(m.group(1)) if m else None


def turno_do_arquivo(url):
    """Turno no nome do PDF de gabarito ("...-edital-4-tarde.pdf", "manhacamara-dos-deputados..."), ou None se o nome não
    diz ou cita mais de um."""
    nome = _sem_acento(unquote(str(url or "")).rsplit("/", 1)[-1])
    turnos = set(re.findall(r"(?<!ale)manha|tarde|noite", nome))
    return turnos.pop() if len(turnos) == 1 else None


def outro_turno(url_gabarito, cargo, capa):
    """Recusa (VinculoGabarito) quando o PDF de gabarito é do outro turno. Câmara dos Deputados 2023: o cargo é o mesmo de
    manhã e à tarde, o turno só aparece no nome do arquivo, e o caderno da manhã recebia as respostas da tarde."""
    do_nome = re.search(r"(?i)\((manh[ãa]|tarde|noite)\)\s*$", cargo or "")
    prova, gabarito = turno_da_capa(capa) or (_sem_acento(do_nome.group(1)) if do_nome else None), turno_do_arquivo(url_gabarito)
    if not prova or not gabarito or prova == gabarito:
        return None
    return VinculoGabarito(None, motivo=f"o gabarito é do turno '{gabarito}' e a prova é do turno '{prova}'", conflito=True)


REGEX_SEXO = re.compile(r"(?i)\s*[-–(]\s*(?:masculino|feminino)\s*\)?\s*$")


def _sem_sexo_no_titulo(secoes, evidencias):
    """"Soldado - Masculino" e "Soldado - Feminino" com as mesmas respostas são uma prova só (PM-CE), e às vezes o
    gabarito só traz um deles (PM-RJ 2024): o sexo, que nem a capa nem a página citam, sai do título. Se a capa cita o
    sexo, ou as respostas diferem, os títulos ficam como estão."""
    if re.search(r"(?i)masculin|feminin", " ".join(str(e or "") for e in evidencias)):
        return secoes
    grupos = {}
    for s in secoes:
        grupos.setdefault((REGEX_SEXO.sub("", s[0]), s[1], s[2]), []).append(s)
    saida = []
    for (rotulo, *_), grupo in grupos.items():
        iguais = grupo[0][0] != rotulo and all(s[3] == grupo[0][3] for s in grupo)
        saida += [(rotulo, *grupo[0][1:])] if iguais else grupo
    return saida


# "contendo 5 (cinco) questões discursivas" (TCE-PA 2024) não é o número de objetivas
REGEX_QUANTAS_QUESTOES = re.compile(r"(?i)conten(?:do|ha)\s+(\d+|[a-zçê]+)\s*(?:\([^)]*\)\s*)?quest(?![õo]es\s+discursiv)")
REGEX_PARTE_DA_CAPA = re.compile(r"(?im)^\s*prova\s+(?:objetiva\s+)?p?(i{1,3}|[1-3])\s*(?:$|[-–—])")
REGEX_PARTE_DO_TITULO = re.compile(r"(?i)[-–—]\s*prova\s+(i{1,3}|[1-3])\s*$")


def questoes_da_capa(capa):
    m = REGEX_QUANTAS_QUESTOES.search(capa or "")
    if not m:
        return None
    return int(m.group(1)) if m.group(1).isdigit() else NUMEROS.get(_sem_acento(m.group(1)))


def _da_mesma_parte(base, capa):
    """O cargo que faz duas provas tem duas seções com o mesmo título. A capa separa: "PROVA II" (SEFAZ-AM 2022) e "contendo
    30 questões" (CGU 2021: 80 de manhã, 30 à tarde). Se nada na capa bate com alguma seção, ficam todas."""
    numero = lambda t: {"i": "1", "ii": "2", "iii": "3"}.get(t.lower(), t)
    if m := REGEX_PARTE_DA_CAPA.search(REGEX_FIM_CAPA.split(capa or "", 1)[0]):
        parte = [(k, s) for k, s in base if (x := REGEX_PARTE_DO_TITULO.search(s[0])) and numero(x.group(1)) == numero(m.group(1))]
        base = parte or base
    if n := questoes_da_capa(capa):
        base = [(k, s) for k, s in base if len(s[3]) == n] or base
        # prova básica comum: "Auditor - TI", "Auditor - Correição"... repetem as mesmas respostas e a capa diz só "Auditor"
        if len(base) > 1 and all(len(s[3]) == n and s[3] == base[0][1][3] for _, s in base):
            comum = os.path.commonprefix([s[0].split() for _, s in base])
            if len(_tokens_cargo(" ".join(comum))) >= 2 and len({s[0] for _, s in base}) > 1:
                k, s = base[0]
                base = [(k, (" ".join(comum).strip(" -–—"), *s[1:]))]
    return base


def _titulo_mais_completo(escolhido, candidatos, ev):
    """Outra seção que tem todas as palavras do cargo que a escolhida tem e mais alguma: "Oficial da PM - Enfermeiro" casava com
    "Aluno Oficial PM" havendo "Oficiais Enfermeiros - Enfermagem" no mesmo PDF (PM-AM 2021)."""
    def casadas(rotulo):
        titulo = _tokens_cargo(rotulo)
        return {t for nome in ev.nomes for t in nome if any(_parecidos(t, x) for x in titulo)}
    minhas = casadas(escolhido[4])
    return [c for c in candidatos if c[3] != escolhido[3] and casadas(c[4]) > minhas]


def _da_mesma_jornada(base, textos):
    """"Assistente em Administração (30 H/S)" e "(40 H/S)" são provas diferentes: se a capa ou a página dizem a jornada, as
    seções de outra saem. Só quando alguma seção tem a do caderno."""
    minhas = {h for t in textos for h in REGEX_JORNADA.findall(str(t or ""))}
    if len(minhas) != 1:
        return base
    return [(k, s) for k, s in base if set(REGEX_JORNADA.findall(s[0])) == minhas] or base


def _so_uma_tem_a_palavra(rotulo, rival, ev):
    """Títulos que só diferem numa palavra ("... - Análise de Sistemas" x "... - Análise de Suporte", TJ-RN 2023) quase
    empatam na nota. Não há dúvida quando tudo o que só a escolhida tem está na capa ou na página, e nada do que só a
    rival tem aparece."""
    dita = {t for fonte in (ev.nomes, ev.capa) for linha in fonte for t in linha}
    minhas, delas = set(_tokens_cargo(rotulo)), set(_tokens_cargo(rival))
    so_minhas, so_delas = minhas - delas, delas - minhas
    return bool(so_minhas and so_delas) and so_minhas <= dita and not any(_parecidos(t, d) for t in so_delas for d in dita)


def _pelas_especialidades_da_capa(cabeca, capa, base):
    """Prova única de várias especialidades: a capa diz "CLÍNICA MÉDICA (CARDIOLOGIA; NEFROLOGIA; ...)" e o gabarito tem uma
    seção para cada ("Cardiologia - Pré-Requisito", HUEM 2025). Vale quando a maioria das listadas tem seção com o número de
    questões da capa e todas dão exatamente as mesmas respostas. Devolve (título, respostas) ou None."""
    m = re.search(r"\(([^()]*;[^()]*;[^()]*)\)", " ".join(cabeca.split()))
    quantas = questoes_da_capa(capa)
    if not (m and quantas):
        return None
    listadas = [frozenset(tk) for x in m.group(1).split(";") if (tk := _tokens_cargo(x))]
    achadas = {}
    for _, (rotulo, _, _, respostas, _) in base:
        nome = frozenset(_tokens_cargo(REGEX_ACESSO.sub("", rotulo)))
        if nome in listadas and len(respostas) == quantas:
            achadas.setdefault(nome, []).append((rotulo.strip(), respostas))
    todas = [x for lista in achadas.values() for x in lista]
    if len(achadas) < 2 or 2 * len(achadas) <= len(listadas) or any(r != todas[0][1] for _, r in todas):
        return None
    return todas[0]


REGEX_ACESSO = re.compile(r"(?i)\s*[-–]\s*(?:pr[ée][-\s]?requisito|acesso direto)\s*$")


def vincular_gabarito(texto, tipo, cargo, capa=None, url_prova=None):
    """Seção do gabarito deste caderno, com a nota e o porquê (VinculoGabarito), ou None se o PDF não
    tem seção do tipo. Escolhe pelo tipo e turno e depois pelo cargo, conferido contra três fontes
    (página, arquivo da prova, capa). Nunca chuta: sem seção que case, empate ou seção que contradiz
    a capa, `respostas` fica None e `motivo` explica."""
    ev = evidencias_do_caderno(cargo, capa, url_prova)
    turno_capa = turno_da_capa(capa)
    tipo = tipo if tipo is not None else tipo_da_capa(capa)
    secoes = _sem_sexo_no_titulo(secoes_do_gabarito(texto) or _secoes_pelo_regex(texto), [cargo, capa, url_prova])
    do_tipo = [(k, s) for k, s in enumerate(secoes)       # sem tipo na página nem na capa: o desempate não adivinha
               if tipo is None or str(s[1] or "").upper() == str(tipo).upper()]
    # mesmo cargo e tipo, mas a prova do outro turno; se o turno elimina tudo, capa e gabarito divergem só no
    # rótulo do turno (TRF5: capa "TARDE", gabarito "Turno Manhã") e o turno não serve de filtro
    no_turno = [(k, s) for k, s in do_tipo if not (s[2] and turno_capa and s[2] != turno_capa)]
    cabeca = REGEX_FIM_CAPA.split(capa or "", 1)[0][:1200]
    base = _da_mesma_parte(_da_mesma_jornada(no_turno or do_tipo, [cabeca, *([cargo] if isinstance(cargo, str) else cargo or [])]), capa)
    comuns = pedacos_comuns(sc[0] for _, sc in base)

    def pontuar(ubiquos):
        cands = []
        for k, (rotulo, tipo_sec, turno, respostas, codigo) in base:
            nota, desempate, precisao = pontuar_secao(rotulo, ev, codigo, comuns, ubiquos)
            # nota fraca: uma palavra alheia já basta ("Analista Legislativo - Informática Legislativa" para o "Analista
            # Legislativo / Consultoria - Consultor Legislativo Área XIII", nota 0,5)
            if not (codigo and ev.codigos) and (contradiz(rotulo, ev, 1 if nota < NOTA_FRACA else 2)
                                                or nota < NOTA_TITULO_INTEIRO and especialidade_alheia(rotulo, ev)):
                nota = min(nota, NOTA_CONTRADIZ)
            cands.append((nota, desempate, -k, respostas, rotulo, precisao))
        cands.sort(key=lambda c: c[:3], reverse=True)
        return cands

    def empate_entre_respostas(cands):
        rv = [c for c in cands[1:] if c[3] != cands[0][3]]
        return bool(rv) and cands[0][0] - rv[0][0] < MARGEM_EMPATE and cands[0][1] - rv[0][1] < MARGEM_SOMA

    candidatos = pontuar(frozenset())
    if not candidatos:
        return None
    if empate_entre_respostas(candidatos):
        # todo título começa igual ("Professor de Educação Básica - Artes", "... - Língua estrangeira - Inglês"): a
        # palavra que está em todos não distingue nenhum. Descontada, a seção certa se destaca; senão fica o empate.
        melhor = pontuar(palavras_em_todas([sc[0] for _, sc in base]))
        if not empate_entre_respostas(melhor):
            candidatos = melhor
    nota, soma, _, respostas, rotulo, precisao = candidatos[0]
    rivais = [c for c in candidatos[1:] if c[3] != respostas]      # mesmas respostas não é conflito
    margem = nota - rivais[0][0] if rivais else None

    def empata(c):
        # mesma nota numa fonte só não é empate se as outras fontes juntas desempatam: a capa quebra o cargo
        # em duas linhas e a 1ª ("GRUPO TÉCNICO EM ENFERMAGEM") casa inteira com a seção mais curta, mas a
        # página e o arquivo dizem "... - Especialização Técnica em Saúde do Trabalhador"
        return nota - c[0] < MARGEM_EMPATE and soma - c[1] < MARGEM_SOMA and not _so_uma_tem_a_palavra(rotulo, c[4], ev)
    v = VinculoGabarito(None, rotulo.strip(), round(nota, 3), None if margem is None else round(margem, 3),
                        "baixa", len({normalizar(c[4]) for c in candidatos}))
    if rivais and (nota < NOTA_MINIMA or precisao < PRECISAO_MINIMA):
        v.motivo = "nenhuma seção do gabarito casa com o cargo"
        v.conflito = precisao < PRECISAO_MINIMA and nota >= NOTA_MINIMA
    elif rivais and empata(rivais[0]):
        # se a certa está entre as empatadas, onde todas concordam a resposta é certa (ex.: Tipo 1 Inglês
        # e Tipo 1 Espanhol só diferem nas questões de língua estrangeira)
        empatadas = [c[3] for c in rivais if empata(c)]
        consenso = {n: it for n, it in respostas.items() if all(e.get(n) == it for e in empatadas)}
        v.motivo = f"empate entre as seções '{rotulo.strip()}' e '{rivais[0][4].strip()}'"
        if len(consenso) >= 5:
            v.respostas = consenso
            v.motivo += f": usadas só as {len(consenso)} respostas iguais nas duas"
    elif nota < NOTA_SEGURA and _tokens_cargo(rotulo) and ev.capa_identifica:
        v.conflito = True
        v.motivo = f"a seção '{rotulo.strip()}' não confere com o cargo da capa (nota {nota:.2f})"
    elif not (nota >= NOTA_ALTA and (margem is None or margem >= 0.1)) and (melhores := _titulo_mais_completo(candidatos[0], candidatos, ev)):
        if any(c[3] != melhores[0][3] for c in melhores):
            v.conflito = True
            v.motivo = f"a seção '{rotulo.strip()}' não tem a especialidade do cargo, e outras têm"
        else:
            v.respostas, v.rotulo, v.confianca = melhores[0][3], melhores[0][4].strip(), "media"
    else:
        v.respostas = respostas
        v.confianca = ("alta" if nota >= NOTA_ALTA and (margem is None or margem >= 0.1)
                       else "media" if nota >= NOTA_SEGURA else "baixa")
    if v.respostas is None and (pela_capa := _pelas_especialidades_da_capa(cabeca, capa, base)):
        v.rotulo, v.respostas = pela_capa
        v.confianca, v.motivo, v.conflito = "media", None, False
    return v


def gabarito_do_texto(texto, tipo, cargo, capa=None, url_prova=None):
    """Só as respostas da seção deste caderno (ver vincular_gabarito); None se não há uma segura."""
    v = vincular_gabarito(texto, tipo, cargo, capa, url_prova)
    return v.respostas if v else None


# ---------------------------------------------------------------- adapter ---
class Fgv(BancaAdapter):
    id = "fgv"
    # 1: cargos sem nome na página, curso de formação e 2ª aplicação separados, turno e parte no gabarito. 2: código colado no
    # nome do arquivo, jornada (30h x 40h), títulos que só diferem numa palavra, especialidades listadas na capa. 3: número de tabela ou de fração que abria questão
    versao_leitura = 3
    nome = "FGV"

    def listar_concursos(self, cliente: Cliente):
        """Abas "Em andamento" e "Realizados". Concurso com prova já aplicada e gabarito publicado
        continua em "Em andamento" até a homologação (é onde estão quase todos os do ano corrente)."""
        soup = BeautifulSoup(cliente.get(URL_CONCURSOS).text, "html.parser")
        if soup.select_one(ABAS["realizados"]) is None:
            raise RuntimeError("Aba Realizados da FGV não encontrada; o HTML do site mudou.")
        ultima = max(self._ultima_pagina(soup, aba) for aba in ABAS.values())
        refs, vistos = [], set()
        for pagina in range(ultima + 1):
            if pagina:
                soup = BeautifulSoup(cliente.get(f"{URL_CONCURSOS}?page={pagina}").text, "html.parser")
            for seletor in ABAS.values():
                aba = soup.select_one(seletor)
                for a in (aba.select(".view-content .views-row a[href]") if aba else []):
                    url = urljoin(URL_CONCURSOS, a["href"]).split("#", 1)[0].split("?", 1)[0].rstrip("/")
                    if url in vistos or urlparse(url).netloc != urlparse(URL_CONCURSOS).netloc:
                        continue
                    vistos.add(url)
                    refs.append(ConcursoRef(slug_da_url(url), " ".join(a.get_text(" ", strip=True).split()), url))
        return refs

    @staticmethod
    def _ultima_pagina(soup, seletor):
        aba = soup.select_one(seletor)
        paginas = [0]
        for a in (aba.select(".pager a[href]") if aba else []):
            v = parse_qs(urlparse(a["href"]).query).get("page", [])
            if v and v[0].isdigit():
                paginas.append(int(v[0]))
        return max(paginas)

    def obter_concurso(self, cliente, slug):
        url = url_do_slug(slug)
        try:
            html = cliente.get(url).text
        except requests.HTTPError as exc:     # 'cpnu2': página na raiz do site, não em /concursos/
            if "__" in slug or exc.response is None or exc.response.status_code != 404:
                raise
            url = f"{RAIZ}/{slug}"
            html = cliente.get(url).text
        h1 = BeautifulSoup(html, "html.parser").find("h1")
        return ConcursoRef(slug, " ".join(h1.get_text(" ", strip=True).split()) if h1 else slug, url)

    def listar_documentos(self, cliente, ref):
        html = cliente.get(ref.url).text
        docs = documentos_da_pagina(html, ref.url)
        nomear_provas_sem_cargo(docs)
        separar_aplicacoes(docs)
        vistos = {d.url for d in docs}
        for url, rotulo in subpaginas(html, ref):     # páginas-índice (tceba, see-pe, aleto...)
            sub = documentos_da_pagina(cliente.get(url).text, url)
            _nomear_cargos(sub, rotulo)
            separar_aplicacoes(sub)
            docs += [d for d in sub if d.url not in vistos]
            vistos |= {d.url for d in sub}
        return docs

    def ler_caderno(self, doc, pdf, pasta_saida):
        import pymupdf
        from ..core import extrator_fgv as extrator
        with pymupdf.open(str(pdf)) as d:
            linhas, figuras = extrator.fluxo_de_linhas(d)
            brutas = extrator.parse_questoes(linhas)
            usadas = [Path(i).name for q in brutas for i in q["imagens"]]
            pasta_img = Path(pasta_saida) / "imagens"
            if usadas:
                extrator.salvar_imagens(d, figuras, usadas, pasta_img)
            capa = d[0].get_text()
        doc.capa = capa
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
                disciplina_raw=q["disciplina"], juridica=q["disciplina_juridica"], misturada=q.get("misturada", False)))
        return CadernoLido(questoes, questoes_da_capa(capa), doc.data, doc.nivel or _nivel(capa))

    def ler_gabarito(self, doc, cargo, textos):
        v = self.vincular_gabarito(doc, cargo, textos)
        return v.respostas if v and v.respostas else {}

    def secoes_de_gabarito(self, doc, textos):
        saida = []
        for _, pdf in textos:
            texto = texto_corrido(pdf)
            tipo = doc.caderno_tipo or tipo_da_capa(doc.capa)
            saida += [(rotulo, respostas) for rotulo, t, _, respostas, _ in
                      (secoes_do_gabarito(texto) or _secoes_pelo_regex(texto))
                      if tipo is None or t is None or str(t).upper() == str(tipo).upper()]
        return saida

    def vincular_gabarito(self, doc, cargo, textos):
        """A seção usada e a nota dela; se nenhum PDF tem seção segura, devolve a recusa mais
        informativa (conflito com a capa vem antes de "nenhuma casa")."""
        recusa = None
        for g, pdf in textos:
            errado = outro_turno(g.url, doc.cargo or cargo, doc.capa) if g is not None else None
            if errado:
                recusa = recusa or errado
                continue
            texto = texto_corrido(pdf)
            v = vincular_gabarito(texto, doc.caderno_tipo, [cargo, doc.cargo or cargo], doc.capa, doc.url)
            if v and v.respostas:
                return v
            if v and (recusa is None or v.conflito):
                recusa = v
        return recusa
