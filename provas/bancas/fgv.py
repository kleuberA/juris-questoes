"""Adapter FGV (conhecimento.fgv.br).

Cargo e nível vêm da estrutura da página do concurso: cada bloco de data traz um título
("Prova Objetiva"), cabeçalhos recuados (`Indent1..3`: nível/cargo) e os links "Tipo N".
O parser de PDF ainda é o de `scrape_fgv_questoes.py` (importado sob demanda).
"""
import difflib
import hashlib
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


PALAVRAS_VAZIAS = {"de", "da", "do", "das", "dos", "e", "em", "a", "o", "para", "com", "nivel", "prova",
                   "tipo", "cargo", "especialidade", "ed", "edital", "cbo"}
RUIDO_CAPA = {"branca", "amarela", "verde", "rosa", "cinza", "manha", "tarde", "noite", "turno", "objetiva",
              "discursiva", "sua", "caderno", "provas"}     # linhas da capa que não falam do cargo
REGEX_CODIGO = re.compile(r"(?i)\b(cn[sm]\d{3}|[a-z]{2}\d{2}-[a-z]{2}\d{3})\b")   # "CNS106", "ED02-NS002"
SIGLAS_NIVEL = {"nm": "medio", "ns": "superior", "nf": "fundamental", "nt": "tecnico"}
REGEX_FIM_CAPA = re.compile(r"(?i)al[ée]m deste|as quest[õo]es|instru[çc][õo]es|verifique se|sua prova")


SIGLAS_AREA = {"ti": ["tecnologia", "informacao"], "tic": ["tecnologia", "informacao", "comunicacao"],
               "rh": ["recursos", "humanos"]}       # "Analista de Sistemas (TI)" x "Tecnologia da Informação" na capa


def _tokens_cargo(texto):
    """Palavras que identificam um cargo: sem acento, sem artigos/rótulos, "NM" -> "medio", "TI" -> "tecnologia informacao"."""
    brutos = normalizar(re.sub(r"\(.*?\)", lambda m: " " + m.group(0)[1:-1] + " ", texto or "")).split()
    saida = []
    for t in brutos:
        if t in PALAVRAS_VAZIAS or re.fullmatch(r"\d+", t):
            continue
        saida.extend(SIGLAS_AREA.get(t) or [SIGLAS_NIVEL.get(t, t)])
    return saida


def _parecidos(a, b):
    """Mesma palavra a menos de um erro de grafia ("Brailista"/"Braillista"); o começo tem de ser igual,
    senão "Neurologista" e "Pneumologista" viram a mesma especialidade."""
    return a == b or (min(len(a), len(b)) >= 6 and a[:3] == b[:3]
                      and difflib.SequenceMatcher(None, a, b).ratio() >= 0.88)


def _unicos(tokens):
    return list(dict.fromkeys(tokens))


def _f1(tk, ev):
    """Concordância entre as palavras do título da seção (tk) e as de uma evidência (ev): a precisão pune
    palavra do título que a evidência não tem ("Educação Física" contra "Professor de Física"), a
    cobertura pune título genérico demais ("Analista Judiciário" contra "... - Assistente Social")."""
    if not tk or not ev:
        return 0.0
    p = sum(any(_parecidos(t, e) for e in ev) for t in tk) / len(tk)
    r = sum(any(_parecidos(e, t) for t in tk) for e in ev) / len(ev)
    return 2 * p * r / (p + r) if p + r else 0.0


@dataclass
class Evidencias:
    """O que o caderno diz do próprio cargo, para conferir com o título de cada seção do gabarito."""
    nomes: list = field(default_factory=list)     # tokens do nome na página e no nome do arquivo da prova
    capa: list = field(default_factory=list)      # tokens de janelas de 1 a 3 linhas do topo da capa
    codigos: set = field(default_factory=set)     # "cns106": código do cargo no arquivo ou na capa
    capa_identifica: bool = False                 # o topo da capa tem texto (deveria trazer o cargo)


def evidencias_do_caderno(cargo, capa=None, url_prova=None):
    """Três fontes independentes do cargo: o nome na página do concurso, o nome do arquivo da prova e
    as linhas do topo da capa (o cargo vem numa linha própria: "PROFESSOR DE FÍSICA")."""
    nomes = [cargo] if isinstance(cargo, str) else list(cargo or [])
    if url_prova:
        nomes.append(_cargo_do_arquivo(url_prova))
    ev = Evidencias()
    for n in nomes:
        n = re.sub(r"\s*\((?:reaplica[çc][ãa]o)\)\s*$", "", n or "", flags=re.I)
        tk = _unicos(t for t in _tokens_cargo(n) if not REGEX_CODIGO.fullmatch(t))
        if tk and normalizar(n) != normalizar(CARGO_UNICO):
            ev.nomes.append(tk)
    cabeca = REGEX_FIM_CAPA.split(capa or "", 1)[0][:1200]
    linhas = [[t for t in _tokens_cargo(l) if t not in RUIDO_CAPA] for l in cabeca.split("\n")]
    linhas = [l for l in linhas if l]
    for i in range(len(linhas)):
        for w in (1, 2, 3):
            if i + w <= len(linhas):
                ev.capa.append(_unicos(t for l in linhas[i:i + w] for t in l))
    ev.capa_identifica = sum(len(l) for l in linhas) >= 2
    ev.codigos = {c.lower() for c in REGEX_CODIGO.findall(f"{unquote(url_prova or '')} {cabeca}")}
    return ev


def pontuar_secao(rotulo, ev, codigo=None):
    """(nota 0..1+, desempate) do título de uma seção do gabarito para este caderno. Vale a melhor
    concordância com qualquer evidência, para o título inteiro ou só a parte final ("Técnico em
    Desenvolvimento ... - Assistente Administrativo": a capa só diz "ASSISTENTE ADMINISTRATIVO").
    Título vazio ("PROVA TIPO 1") é neutro: 0,5. Código de cargo igual decide; diferente derruba."""
    if codigo and ev.codigos:
        return (1.5, 1.5) if codigo.lower() in ev.codigos else (0.0, 0.0)
    segmentos = [s for s in re.split(r"\s+[-–—]\s+|\s*[–—]\s*", rotulo or "") if s.strip()]
    variantes = [(_unicos(_tokens_cargo(rotulo)), 1.0)]
    variantes += [(_unicos(_tokens_cargo(" ".join(segmentos[i:]))), 0.95) for i in range(1, len(segmentos))]
    if not variantes[0][0]:
        return 0.5, 0.5
    por_fonte = []
    for fonte in (ev.nomes, ev.capa):
        por_fonte.append(max((_f1(tk, e) * peso for tk, peso in variantes if tk for e in fonte), default=0.0))
    return max(por_fonte), sum(por_fonte)


def pontuar_cargo(rotulo, alvo, capa=None):
    """Atalho: nota do título `rotulo` para os nomes `alvo` e o texto da capa."""
    return pontuar_secao(rotulo, evidencias_do_caderno(alvo, capa))[0]


REGEX_MARCA = re.compile(r"[A-E]\*{0,2}|\*")
REGEX_PAGINA = re.compile(r"(?i)p[áa]gina\s+\d+\s+de\s+\d+")
REGEX_FORA_DO_CABECALHO = re.compile(r"(?i)gabarito|aplicadas?\b|anulad|^\(\*\)")
REGEX_TURNO_CAB = re.compile(r"(?i)\s*[-–—]\s*turno\s*:?\s*(manh[ãa]|tarde|noite)\s*$")
REGEX_TURNO_CAPA = re.compile(r"(?i)[-–—]\s*(manh[ãa]|tarde|noite)\b")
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
                or REGEX_FORA_DO_CABECALHO.search(L[j]):
            break
        partes.insert(0, L[j])
    return partes


def decompor_cabecalho(partes):
    """(cargo, tipo, turno) de "Cargo – Tipo 1", "Cargo - PROVA 2", "Cargo - 1 - Turno Manhã"..."""
    h = " ".join(" ".join(partes).split())
    turno = None
    m = REGEX_TURNO_CAB.search(h)
    if m:
        turno, h = _sem_acento(m.group(1)), h[:m.start()]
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


def secoes_do_gabarito(texto):
    """[(cargo, tipo, turno, {número: GabaritoItem}, código)] de um PDF de gabarito, nos dois layouts:
    "Cargo – Tipo 1" com as respostas em blocos, e "Cargo - 1 - Turno Manhã" com número e letra
    intercalados. O cargo e o tipo vêm do título acima de cada tabela."""
    L = _linhas_do_gabarito(texto)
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
            secoes.append((*decompor_cabecalho(partes), respostas, _codigo_do_cabecalho(partes)))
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
MARGEM_EMPATE = 0.03


def vincular_gabarito(texto, tipo, cargo, capa=None, url_prova=None):
    """Seção do gabarito deste caderno, com a nota e o porquê (VinculoGabarito), ou None se o PDF não
    tem seção do tipo. Escolhe pelo tipo e turno e depois pelo cargo, conferido contra três fontes
    (página, arquivo da prova, capa). Nunca chuta: sem seção que case, empate ou seção que contradiz
    a capa, `respostas` fica None e `motivo` explica."""
    ev = evidencias_do_caderno(cargo, capa, url_prova)
    m_turno = REGEX_TURNO_CAPA.search((capa or "")[:1200])
    turno_capa = _sem_acento(m_turno.group(1)) if m_turno else None
    candidatos = []
    secoes = secoes_do_gabarito(texto) or _secoes_pelo_regex(texto)
    for k, (rotulo, tipo_sec, turno, respostas, codigo) in enumerate(secoes):
        if tipo is not None and str(tipo_sec or "").upper() != str(tipo).upper():
            continue        # caderno sem tipo na página (reaplicação): aceita qualquer; o desempate abaixo não adivinha
        if turno and turno_capa and turno != turno_capa:
            continue        # mesmo cargo e tipo, mas a prova do outro turno
        nota, desempate = pontuar_secao(rotulo, ev, codigo)
        candidatos.append((nota, desempate, -k, respostas, rotulo))
    if not candidatos:
        return None
    candidatos.sort(key=lambda c: c[:3], reverse=True)
    nota, _, _, respostas, rotulo = candidatos[0]
    rivais = [c for c in candidatos[1:] if c[3] != respostas]      # mesmas respostas não é conflito
    margem = nota - rivais[0][0] if rivais else None
    v = VinculoGabarito(None, rotulo.strip(), round(nota, 3), None if margem is None else round(margem, 3),
                        "baixa", len({normalizar(c[4]) for c in candidatos}))
    if rivais and nota < NOTA_MINIMA:
        v.motivo = "nenhuma seção do gabarito casa com o cargo"
    elif rivais and margem < MARGEM_EMPATE:
        # se a certa está entre as empatadas, onde todas concordam a resposta é certa (ex.: Tipo 1 Inglês
        # e Tipo 1 Espanhol só diferem nas questões de língua estrangeira)
        empatadas = [c[3] for c in rivais if nota - c[0] < MARGEM_EMPATE]
        consenso = {n: it for n, it in respostas.items() if all(e.get(n) == it for e in empatadas)}
        v.motivo = f"empate entre as seções '{rotulo.strip()}' e '{rivais[0][4].strip()}'"
        if len(consenso) >= 5:
            v.respostas = consenso
            v.motivo += f": usadas só as {len(consenso)} respostas iguais nas duas"
    elif nota < NOTA_SEGURA and _tokens_cargo(rotulo) and ev.capa_identifica:
        v.conflito = True
        v.motivo = f"a seção '{rotulo.strip()}' não confere com o cargo da capa (nota {nota:.2f})"
    else:
        v.respostas = respostas
        v.confianca = ("alta" if nota >= NOTA_ALTA and (margem is None or margem >= 0.1)
                       else "media" if nota >= NOTA_SEGURA else "baixa")
    return v


def gabarito_do_texto(texto, tipo, cargo, capa=None, url_prova=None):
    """Só as respostas da seção deste caderno (ver vincular_gabarito); None se não há uma segura."""
    v = vincular_gabarito(texto, tipo, cargo, capa, url_prova)
    return v.respostas if v else None


# ---------------------------------------------------------------- adapter ---
class Fgv(BancaAdapter):
    id = "fgv"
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
                disciplina_raw=q["disciplina"], juridica=q["disciplina_juridica"]))
        m = re.search(r"(?i)conten(?:do|ha)\s+(\d+|[a-zçê]+)\s*(?:\([^)]*\)\s*)?quest", capa)
        esperado = None
        if m:
            esperado = int(m.group(1)) if m.group(1).isdigit() else NUMEROS.get(_sem_acento(m.group(1)))
        return CadernoLido(questoes, esperado, doc.data, doc.nivel or _nivel(capa))

    def ler_gabarito(self, doc, cargo, textos):
        v = self.vincular_gabarito(doc, cargo, textos)
        return v.respostas if v and v.respostas else {}

    def vincular_gabarito(self, doc, cargo, textos):
        """A seção usada e a nota dela; se nenhum PDF tem seção segura, devolve a recusa mais
        informativa (conflito com a capa vem antes de "nenhuma casa")."""
        import pymupdf
        recusa = None
        for _, pdf in textos:
            with pymupdf.open(str(pdf)) as d:
                texto = "\n".join(p.get_text() for p in d)
            v = vincular_gabarito(texto, doc.caderno_tipo, [cargo, doc.cargo or cargo], doc.capa, doc.url)
            if v and v.respostas:
                return v
            if v and (recusa is None or v.conflito):
                recusa = v
        return recusa
