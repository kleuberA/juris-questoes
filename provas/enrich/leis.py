"""Texto das normas, dividido por dispositivo (etapa 2 do detector de artigos).

Fonte: páginas compiladas do Planalto (planalto.gov.br/ccivil_03). Cada página traz a redação atual e as
anteriores riscadas (<strike>), com notas como "(Redação dada pela Lei nº 9.527, de 10.12.97)". Guardamos
as duas: a redação anterior é o que uma prova antiga cobrou (base para marcar questão desatualizada).

  data/raw/normas/<id>.html   HTML original, imutável (proveniência: URL + sha256 em norma_fonte)
  norma_fonte                 de onde veio o texto de cada norma
  norma_dispositivo           um registro por caput, parágrafo, inciso e alínea, com `vigente` e a nota

O endereço de cada norma no Planalto não segue uma regra só (l8112cons.htm, l10406compilada.htm,
_ato2015-2018/2015/lei/l13105.htm...). Por isso cada norma tem uma lista de candidatos e a página só é aceita
se o número E o ano da norma aparecem no título dela: a "LC 70/2025" de um município caía na LC federal 70/1991. O
que não pode ser federal pela numeração (`plausivel`) nem é procurado, e o que o Planalto não tem fica anotado em
norma_sem_fonte para não ser procurado de novo a cada coleta.
"""
import hashlib
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from ..core.http import Cliente, sha256_arquivo, temporario
from . import normas

VERSAO = 5             # muda quando o divisor muda: as páginas em cache são divididas de novo, sem baixar
DIAS_SEM_FONTE = 30    # norma que o Planalto não tinha: só procura de novo depois disso (ou se a lista de endereços mudar)
DIAS_CACHE = 90        # texto mais velho que isso é baixado de novo (a lei pode ter mudado), poucas por coleta
RENOVAR_POR_COLETA = 40
BASE = "https://www.planalto.gov.br/ccivil_03/"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS norma_fonte (
  norma_id TEXT PRIMARY KEY, url TEXT NOT NULL, sha256 TEXT NOT NULL,
  coletado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, n_dispositivos INTEGER NOT NULL, versao INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS norma_sem_fonte (       -- procurada em todos os endereços, sem sucesso
  norma_id TEXT PRIMARY KEY, enderecos TEXT NOT NULL, em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS norma_dispositivo (
  norma_id TEXT NOT NULL, seq INTEGER NOT NULL,
  artigo TEXT NOT NULL, paragrafo TEXT, inciso TEXT, alinea TEXT,   -- paragrafo: '1', 'unico'; NULL = caput
  texto TEXT NOT NULL,
  rubrica TEXT, secao TEXT,           -- nome do artigo ("Roubo") e onde ele está (título > capítulo > seção)
  vigente INTEGER NOT NULL,           -- 0: redação anterior (riscada no Planalto) ou dispositivo revogado
  nota TEXT,                          -- "(Redação dada pela Lei nº 13.964, de 2019)"
  alterado_por TEXT, ano_nota INTEGER,
  PRIMARY KEY (norma_id, seq)
);
CREATE INDEX IF NOT EXISTS ix_norma_dispositivo ON norma_dispositivo (norma_id, artigo);
"""

# Normas que valem o download: as mais citadas no banco (ver ARQUITETURA.md, seção 15). Caminho explícito
# quando a regra geral (candidatos()) não acha; o resto é deduzido do id.
CAMINHOS = {
    "cf:1988": ["constituicao/constituicao.htm"],
    "adct:1988": ["constituicao/constituicao.htm"],
    "dl:5452:1943": ["decreto-lei/del5452compilado.htm", "decreto-lei/del5452.htm"],
    "lei:10406:2002": ["leis/2002/l10406compilada.htm"],
    "lei:13105:2015": ["_ato2015-2018/2015/lei/l13105.htm"],
    "lei:10826:2003": ["leis/2003/l10.826compilado.htm", "leis/2003/l10.826.htm"],
    "lei:10741:2003": ["leis/2003/l10.741compilado.htm", "leis/2003/l10.741.htm"],
    "lei:10257:2001": ["leis/leis_2001/l10257.htm"],
    "dec:678:1992": ["decreto/d0678.htm"],
    "dec:592:1992": ["decreto/1990-1994/d0592.htm"],
    "dec:591:1992": ["decreto/1990-1994/d0591.htm"],
    "dec:1973:1996": ["decreto/1996/d1973.htm"],
    "dec:4388:2002": ["decreto/2002/d4388.htm"],
    "lei:6404:1976": ["leis/l6404consol.htm"],
}
# Fora do Planalto, mas com texto oficial estável: a página ou o PDF do Conselho Federal da OAB (87 questões no
# banco em 2026-11-08). O PDF vira linhas (`_html_da_fonte`) e passa pelo mesmo divisor.
FONTES_EXTERNAS = {
    "res:cfoab:2:2015": "https://www.oab.org.br/leisnormas/legislacao/resolucoes/02-2015",   # Código de Ética e Disciplina
    "rg:eaoab:1994": "https://s.oab.org.br/PDF/REGULAMENTO%20GERAL.pdf",                    # Regulamento Geral
}
# Fora do Planalto ou sem texto federal único (famílias genéricas): não baixamos.
FORA_DO_PLANALTO = ("res:", "rg:", "ce", "ri", "lo", "codigo", "estatuto", "tratado", "sumula", "sv:", "dudh:",
                    "portaria", "in:", "lei-", "decreto-", "provimento", "circular")

# Numeração federal conferida nas próprias páginas do Planalto: {ano: (primeiro, último) número visto}. Ela só cresce
# com o tempo, então "Lei 7.751/2015" (a 7.713 é de 1988) só pode ser de um estado ou município.
NUMERACAO = {
    "lei": {1950: (1060, 1079), 1951: (1521, 1521), 1956: (2889, 2889), 1961: (4024, 4024), 1964: (4320, 4595),
            1965: (4717, 4878), 1966: (5070, 5194), 1968: (5474, 5553), 1971: (5692, 5709), 1973: (5869, 6015),
            1974: (6019, 6019), 1975: (6259, 6259), 1976: (6368, 6404), 1977: (6437, 6515), 1979: (6683, 6766),
            1980: (6815, 6880), 1981: (6938, 6938), 1984: (7210, 7210), 1985: (7347, 7433), 1986: (7492, 7565),
            1988: (7661, 7713), 1989: (7716, 7990), 1990: (8001, 8142), 1991: (8159, 8313), 1992: (8397, 8457),
            1993: (8625, 8745), 1994: (8842, 8935), 1995: (8987, 9099), 1996: (9263, 9430), 1997: (9433, 9532),
            1998: (9601, 9718), 1999: (9782, 9883), 2000: (9961, 10169), 2001: (10180, 10357), 2002: (10406, 10552),
            2003: (10639, 10826), 2004: (10871, 11079), 2005: (11091, 11196), 2006: (11284, 11440),
            2007: (11442, 11638), 2008: (11645, 11889), 2009: (11904, 12187), 2010: (12188, 12378),
            2011: (12414, 12550), 2012: (12587, 12764), 2013: (12796, 12850), 2014: (12965, 13060),
            2015: (13089, 13204), 2016: (13243, 13334), 2017: (13415, 13575), 2018: (13654, 13786),
            2019: (13847, 13969), 2020: (13979, 14113), 2021: (14119, 14286), 2022: (14344, 14510),
            2023: (14532, 14785), 2024: (14819, 15070), 2025: (15190, 15263), 2026: (15358, 15397)},
    "lc": {1970: (7, 8), 1975: (24, 24), 1979: (35, 35), 1990: (64, 64), 1991: (70, 70), 1993: (73, 75), 1994: (80, 80),
           1996: (87, 87), 1998: (94, 95), 2000: (101, 101), 2001: (105, 109), 2003: (116, 116), 2005: (118, 118),
           2006: (123, 123), 2010: (135, 135), 2011: (140, 140), 2012: (141, 141), 2017: (159, 160),
           2021: (178, 182), 2022: (192, 194), 2023: (200, 200), 2024: (208, 208), 2025: (214, 214)},
    "dec": {1992: (591, 678), 1994: (1171, 1171), 1996: (1832, 1973), 1997: (2181, 2338), 1998: (2519, 2745),
            1999: (3048, 3298), 2000: (3551, 3591), 2002: (4073, 4463), 2003: (4584, 4942), 2004: (5015, 5296),
            2005: (5472, 5626), 2006: (5687, 5912), 2007: (6017, 6268), 2008: (6514, 6666), 2009: (6759, 7053),
            2010: (7174, 7215), 2011: (7469, 7611), 2012: (7724, 7845), 2013: (7892, 8033), 2014: (8373, 8373),
            2015: (8437, 8539), 2016: (8660, 8945), 2017: (9013, 9235), 2018: (9278, 9637), 2019: (9739, 10160),
            2020: (10278, 10593), 2021: (10711, 10835), 2022: (10932, 11255), 2023: (11430, 11855),
            2024: (11878, 12150), 2025: (12456, 12686)},
    "dl": {1966: (37, 73), 1967: (167, 288), 1968: (406, 406), 1969: (467, 1002), 1976: (1510, 1510)},
}
INICIO_DA_NUMERACAO = {"lei": 1947, "lc": 1967, "dec": 1991, "dl": 1965}   # antes disso, séries que recomeçavam


def plausivel(norma_id):
    """O número e o ano podem ser de uma norma federal? Falso só com prova: a numeração federal contradiz o ano."""
    p = norma_id.split(":")
    if norma_id in CAMINHOS or norma_id in FONTES_EXTERNAS or len(p) != 3 or not (p[1].isdigit() and p[2].isdigit()):
        return True
    tipo, num, ano = {"decreto": "dec"}.get(p[0], p[0]), int(p[1]), int(p[2])
    if tipo == "dec" and 1946 <= ano <= 1990:
        return num >= 20000             # a série daqueles anos ia de 20 mil a 99 mil: "Decreto 2.479/1979" é do RJ
    if ano < INICIO_DA_NUMERACAO.get(tipo, 9999):
        return True
    return all((ano >= a or num < ini) and (ano <= a or num > fim) for a, (ini, fim) in NUMERACAO[tipo].items())


_FAIXAS = [(2004, 2006), (2007, 2010), (2011, 2014), (2015, 2018), (2019, 2022), (2023, 2026)]


def _faixa(ano):
    return next((f"_ato{a}-{b}" for a, b in _FAIXAS if a <= ano <= b), None)


# pastas por época, para o que não está na pasta principal (endereços vistos no site em 2026-12)
_PASTAS_LEI = [(1930, 1949), (1950, 1969), (1970, 1979), (1980, 1988), (1989, 1994)]
_PASTAS_DEC = [(1930, 1949), (1950, 1969), (1970, 1979), (1980, 1989)]


def _pasta(faixas, ano, sep="-"):
    return next((f"{a}{sep if a != 1989 else '_'}{b}/" for a, b in faixas if a <= ano <= b), None)


def candidatos(norma_id):
    """URLs prováveis do texto compilado no Planalto, da mais para a menos provável."""
    if norma_id in FONTES_EXTERNAS:
        return [FONTES_EXTERNAS[norma_id]]
    if norma_id in CAMINHOS:
        return [BASE + c for c in CAMINHOS[norma_id]]
    p = norma_id.split(":")
    if len(p) != 3 or not p[1].isdigit():
        return []
    tipo, num, ano = p[0], p[1], int(p[2])
    pontuado = f"{int(num):,}".replace(",", ".")
    sufixos = ["compilado", "compilada", "cons", "consol", ""]
    out = []
    if tipo == "lei":
        if ano <= 2000:
            out += [f"leis/l{n}{s}.htm" for n in dict.fromkeys((num, num.zfill(4))) for s in sufixos]
            if _pasta(_PASTAS_LEI, ano):
                out += [f"leis/{_pasta(_PASTAS_LEI, ano)}l{num}.htm"]
        elif ano == 2001:
            out += [f"leis/leis_2001/l{num}{s}.htm" for s in sufixos]
        elif ano <= 2003:
            out += [f"leis/{ano}/l{n}{s}.htm" for n in (num, pontuado) for s in sufixos]
        else:
            out += [f"{_faixa(ano)}/{ano}/lei/l{n}{s}.htm" for n in ((num, pontuado) if ano <= 2006 else (num,))
                    for s in sufixos]
    elif tipo == "lc":
        out += [f"leis/lcp/lcp{n}{s}.htm" for n in dict.fromkeys((num, num.zfill(2))) for s in sufixos]
    elif tipo == "dl":
        # os decretos-leis antigos usam número com 4 dígitos: del0025.htm (DL 25/1937), Del0200.htm (DL 200/1967)
        out += [f"decreto-lei/del{n}{s}.htm" for n in dict.fromkeys((num, num.zfill(4))) for s in sufixos]
        pasta = "1937-1946" if ano <= 1946 else "1965-1988"
        out += [f"decreto-lei/{pasta}/del{num.zfill(4)}.htm"]
    elif tipo in ("dec", "decreto"):
        n4 = num.zfill(4)
        if ano < 2004:
            out += [f"decreto/{d}" for d in (f"d{n4}.htm", f"{ano}/d{num}.htm", f"1990-1994/d{n4}.htm",
                                             f"antigos/d{num}.htm", f"D{num}.htm", f"d{n4}cons.htm",
                                             f"d{n4}compilado.htm")]
            if _pasta(_PASTAS_DEC, ano):
                out += [f"decreto/{_pasta(_PASTAS_DEC, ano)}d{num}.htm"]
        else:
            out += [f"{_faixa(ano)}/{ano}/decreto/d{num}{s}.htm" for s in ("compilado", "")]
    elif tipo == "ec":
        out += ["constituicao/emendas/emc_anterior1988/emc01-69.htm"] if (num, ano) == ("1", 1969) else \
            [f"constituicao/emendas/emc/emc{n}.htm" for n in dict.fromkeys((num, num.zfill(2)))]
    return [BASE + c for c in out]


def _texto_html(conteudo):
    if conteudo[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return conteudo.decode("utf-16", errors="replace")   # páginas antigas (FrontPage), às vezes com byte a mais
    try:
        return conteudo.decode("utf-8")
    except UnicodeDecodeError:
        return conteudo.decode("cp1252", errors="replace")


def _html_da_fonte(conteudo):
    """HTML da norma a partir do arquivo baixado. PDF (Regulamento Geral da OAB): uma linha por <p>, sem o
    cabeçalho repetido em toda página nem o número da página; o divisor junta as linhas quebradas."""
    if not conteudo.startswith(b"%PDF"):
        return _texto_html(conteudo)
    import html as html_lib
    from collections import Counter
    import pymupdf
    with pymupdf.open(stream=conteudo, filetype="pdf") as doc:
        paginas = [p.get_text().splitlines() for p in doc]
    linhas = [ln.strip() for pg in paginas for ln in pg if ln.strip()]
    cabecalhos = {t for t, k in Counter(linhas).items() if k >= len(paginas) * 0.6 and len(t) < 60}
    return "".join(f"<p>{html_lib.escape(t)}</p>" for t in linhas
                   if t not in cabecalhos and not re.fullmatch(r"\d{1,3}", t))


def _so_o_codigo(unidades, norma_id):
    """A página do Código de Ética da OAB começa pela resolução que o aprova (arts. 1º e 2º dela): o código
    começa no segundo art. 1º."""
    if norma_id != "res:cfoab:2:2015":
        return unidades
    inicios = [k for k, u in enumerate(unidades) if u.artigo == "1" and u.paragrafo is None and u.inciso is None]
    return unidades[inicios[1]:] if len(inicios) > 1 else unidades


def _confere(norma_id, html):
    """A página é desta norma? O número (ou o título da CF) tem de estar no começo do texto e, quando o título traz a
    data ("LEI Nº 9.433, DE 8 DE JANEIRO DE 1997"), o ano tem de ser o da norma citada."""
    if norma_id in FONTES_EXTERNAS:
        return True             # endereço fixo e oficial
    inicio = " ".join(BeautifulSoup(html[:60000], "html.parser").get_text(" ").split())[:3000]
    if norma_id in ("cf:1988", "adct:1988"):
        return bool(re.search(r"CONSTITUI[ÇC][ÃA]O\s+DA\s+REP[ÚU]BLICA\s+FEDERATIVA", inicio, re.I))
    p = norma_id.split(":")
    if len(p) < 2 or not p[1].isdigit():
        return False
    num = f"{int(p[1]):,}".replace(",", r"\.?")
    if not re.search(rf"(?<![\d.])0*{num}(?!\d)", inicio):
        return False
    if len(p) < 3 or not p[2].isdigit():
        return True
    anos = re.findall(rf"(?<![\d.])0*{num}(?!\d)\s*[,.\-–]?\s*de\s+\d{{1,2}}\s*[º°ªo]?\s*[º°.]?\s*de\s+[a-zç]+\s*"
                      r"(?:de|,)?\s*(\d{4})", inicio, re.I)
    return not anos or p[2] in anos


REGEX_TEM_ARTIGO = re.compile(r"\bArt(?:igo)?\s*\.?\s*(?:1\b|1[º°o])", re.I)


def _tem_artigos(html):
    """Página-índice (só um link para o texto: leis/2003/l10639.htm) não serve: o próximo endereço pode ter o texto."""
    html = html.replace("&nbsp;", " ").replace("\xa0", " ")
    html = re.sub(r"</?(?:sup|sub|b|i|u|a|em|strong|span|font|small)\b[^>]*>", "", html, flags=re.I)     # "1<sup>o</sup>"
    texto = re.sub(r"<[^>]*>", " ", html)
    return bool(REGEX_TEM_ARTIGO.search(" ".join(texto.split())))


MAX_LINKS = 6                   # endereços a mais que as páginas-índice de uma norma podem somar


def _links_da_norma(norma_id, html, url):
    """Endereços do mesmo site para onde a página-índice aponta com o número da norma no nome do arquivo."""
    p, saida = norma_id.split(":"), []
    if len(p) < 2 or not p[1].isdigit():
        return saida
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        try:
            novo = urljoin(url, a["href"].strip()).split("#")[0]
            partes, base = urlsplit(novo), urlsplit(url)
        except ValueError:          # link malformado
            continue
        nome = partes.path.rsplit("/", 1)[-1]
        numeros = re.findall(r"\d+", re.sub(r"(?<=\d)\.(?=\d{3})", "", nome))
        if partes.hostname == base.hostname and partes.scheme in ("http", "https") and re.search(r"\.html?$", nome, re.I) \
                and any(int(n) == int(p[1]) for n in numeros):
            saida.append(partes._replace(scheme=base.scheme, netloc=base.netloc).geturl())
    return list(dict.fromkeys(saida))


class ForaDoAr(Exception):
    """O site não respondeu: não dá para dizer que a norma não está lá."""


def baixar(norma_id, destino_dir, cliente, refazer=False, log=print):
    """(url, caminho) do HTML da norma, baixando se preciso; (None, None) se nenhum candidato confere. `ForaDoAr` se
    algum endereço não respondeu e os outros não serviram. Com `refazer`, a cópia antiga só sai quando a nova chega."""
    destino = Path(destino_dir) / (norma_id.replace(":", "_") + ".html")
    meta = destino.with_suffix(".url")
    if destino.exists() and meta.exists() and not refazer:
        conteudo = destino.read_bytes()
        html = "" if conteudo.startswith(b"%PDF") else _texto_html(conteudo)
        if html and _confere(norma_id, html) and not _tem_artigos(html) and _links_da_norma(
                norma_id, html, meta.read_text(encoding="utf-8").strip()):
            pass                # página-índice guardada por versão antiga: o texto está no endereço que ela aponta
        elif not html or _confere(norma_id, html):
            return meta.read_text(encoding="utf-8").strip(), destino
        else:
            log(f"  {norma_id}: o texto guardado é de outra norma (ano diferente); procurando o certo")
    fora, fila, seguidos = None, candidatos(norma_id), 0
    for url in fila:                    # (a página-índice acrescenta endereços à fila enquanto ela é percorrida)
        try:
            r = cliente.get(url)
        except Exception as exc:        # 404 e afins: próximo candidato
            if temporario(exc):
                fora = exc
            continue
        html = _texto_html(r.content) if not r.content.startswith(b"%PDF") else ""
        if html and not _tem_artigos(html):
            novos = [u for u in _links_da_norma(norma_id, html, url) if u not in fila][:MAX_LINKS - seguidos]
            seguidos += len(novos)
            i = fila.index(url) + 1
            fila[i:i] = novos           # o texto que a própria página aponta vem antes dos outros palpites
            continue
        if not _confere(norma_id, html):
            continue
        destino.parent.mkdir(parents=True, exist_ok=True)
        parcial = destino.with_name(destino.name + ".parcial")
        parcial.write_bytes(r.content)
        parcial.replace(destino)
        meta.write_text(url, encoding="utf-8")
        return url, destino
    if fora:
        raise ForaDoAr(str(fora))
    return None, None


# ------------------------------------------------------------------- divisão ---
_RISCO_INI, _RISCO_FIM, _FIM_LINHA = "\x01", "\x02", "\x03"
_BLOCOS = ["p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "blockquote", "center"]

# o Planalto também escreve "Art. . 195 -" (CLT), "Artigo 69." (Lei 4.320) e "Ar. 337."/"At. 248." (Código Eleitoral)
REGEX_ART = re.compile(r"^(?:Art\s?|Ar(?=\.)|At(?=\.)|Artigo(?=\s+[\d.]+\s*[º°o]?\s*[.\-–—]))\.?(?:\s*\.)?\s*(\d{1,4}(?:\.\d{3})?)\s*(?:[º°o]|\.(?!\d))?(?:-([A-Z]{1,2})(?![A-Za-zà-ú]))?\s*[.\-–—]?\s*")
REGEX_ART_PARTIDO = re.compile(r"^(Art\.\s*\d)\s(\d\.)")               # "Art. 5 7. (VETADO)" depois do 56
# "Arts. 52 a 58. (Revogados...)", "Art. 561. e Art. 562. (Revogado...)": uma linha só para vários artigos
_N_ART = r"(\d{1,4}(?:\.\d{3})?)\s*[º°o]?\s*\.?"
REGEX_FAIXA = re.compile(rf"^Arts?\s?\.?\s*{_N_ART}\s*(?:a|ao|e)\s+(?:Arts?\s?\.?\s*)?{_N_ART}\s*[-–—]?\s*\(\s*(?:Revogad|Vetad)", re.I)
# tratados promulgados por decreto: "Artigo 4 - Direito à vida", parágrafos "1. Toda pessoa..."
REGEX_ART_TRATADO = re.compile(r"^Artigo\s+(\d{1,3})(?:[º°o]|\b)\s*(?:[-–—.:]\s*(.*))?$", re.I)
REGEX_PAR_TRATADO = re.compile(r"^(\d{1,2})\.\s+(?=[A-ZÀ-Ú])")
# títulos estruturais (vão para `secao`); o título curto logo antes de um artigo é a rubrica ("Roubo")
REGEX_ESTRUTURA = re.compile(r"^(?:PARTE|LIVRO|T[ÍI]TULO|CAP[ÍI]TULO|SE[ÇC][ÃA]O|SUBSE[ÇC][ÃA]O)\b", re.I)
REGEX_PAR = re.compile(r"^(?:§\s*(\d{1,3})\s*[º°o]?\s*(?:-\s*([A-Z])\b)?|(Par[áa]grafo\s+[úu]nico))\s*[.\-–—:]?\s*", re.I)
REGEX_INC = re.compile(r"^([IVXLC]{1,8})(?:\s*-\s*([A-Z])\b)?\s*[-–—]\s*")
REGEX_ALI = re.compile(r"^([a-z])(?:-([A-Z]))?\)\s*")
_NOTA = (r"\(\s*(?:Reda[çc][ãa]o\s+dada|Inclu[íi]d[oa]|Acrescid[oa]|Acrescentad[oa]|Revogad[oa]|Renumerad[oa]|Vide"
         r"|Vig[êe]ncia|Regulamento|Regulamenta[çc][ãa]o|Express[ãa]o\s+suprimida|Produ[çc][ãa]o\s+de\s+efeito|Vetad[oa]"
         r"|Suprimid[oa]|Alterad[oa]|Declarad[oa]|Retificad[oa]|Execu[çc][ãa]o\s+suspensa|Revigorad[oa]"
         r"|Restabelecid[oa]|Convers[ãa]o|Promulga[çc][ãa]o|Mantid[oa]|Transformad[oa]|Inclus[ãa]o)")
REGEX_NOTA = re.compile(_NOTA + r"[^()]*(?:\([^()]*\)[^()]*)*\)", re.I)
REGEX_NOTA_ABERTA = re.compile(_NOTA + r"[^()]*$", re.I)       # a página às vezes não fecha o parêntese
REGEX_SO_NOTA = re.compile(r"^\)|^" + _NOTA, re.I)
REGEX_SO_REVOGADO = re.compile(r"\(?\s*(?:revogad[oa]s?|vetad[oa]s?)\s*\)?\s*[.;]?", re.I)
REGEX_FIM = re.compile(r"Este\s+texto\s+n[ãa]o\s+substitui\s+o\s+publicado", re.I)
REGEX_ADCT = re.compile(r"^ATO\s+DAS\s+DISPOSI[ÇC][ÕO]ES\s+CONSTITUCIONAIS\s+TRANSIT[ÓO]RIAS", re.I)


@dataclass
class Unidade:
    norma_id: str
    artigo: str
    paragrafo: str | None
    inciso: str | None
    alinea: str | None
    texto: str
    vigente: bool
    rubrica: str | None = None          # "Roubo", "Direito à vida": o nome do artigo
    secao: str | None = None            # "TÍTULO II DOS CRIMES CONTRA O PATRIMÔNIO > CAPÍTULO II DO ROUBO..."
    nota: str | None = None
    alterado_por: str | None = None
    ano_nota: int | None = None


def _linhas(html):
    """[(texto, fração riscada)] na ordem da página, uma por bloco/linha."""
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "head"]):
        t.decompose()
    for t in soup.find_all(["strike", "s", "del"]):
        t.insert(0, _RISCO_INI)
        t.append(_RISCO_FIM)
    # fim de linha = fim de bloco ou <br>; a quebra de linha do código-fonte é só espaço ("Art.⏎427." é um artigo)
    for t in soup.find_all("br"):
        t.replace_with(_FIM_LINHA)
    for t in soup.find_all(_BLOCOS):
        t.insert_before(_FIM_LINHA)
        t.insert_after(_FIM_LINHA)
    saida = []
    profundidade = 0
    for bruta in soup.get_text().split(_FIM_LINHA):
        riscado = total = 0
        limpa = []
        for ch in bruta:
            if ch == _RISCO_INI:
                profundidade += 1
            elif ch == _RISCO_FIM:
                profundidade = max(0, profundidade - 1)
            else:
                limpa.append(ch)
                if not ch.isspace():
                    total += 1
                    riscado += profundidade > 0
        texto = " ".join("".join(limpa).replace("\xa0", " ").split())
        if texto:
            saida.append((texto, riscado / total if total else 0.0))
    return saida


def _num(n):
    return re.sub(r"\.", "", n)


def _ano_da_nota(nota):
    anos = [int(a) for a in re.findall(r"\b(1[89]\d\d|20[0-3]\d)\b", nota)]
    if not anos:
        m = re.search(r"\d{1,2}\.\d{1,2}\.(\d{2})\b", nota)
        if m:
            a = int(m.group(1))
            anos = [a + (2000 if a < 30 else 1900)]
    return anos[0] if anos else None


def _rotulo_e_corpo(texto):
    """Tira o rótulo ("Art. 5º", "§ 1º", "I -", "a)") do começo."""
    for r in (REGEX_ART, REGEX_PAR, REGEX_INC, REGEX_ALI):
        m = r.match(texto)
        if m:
            return texto[m.end():]
    return texto


def _separar_notas(u):
    """Tira as notas do Planalto do texto (inclusive a que não fecha no fim) e preenche nota/alterado_por/ano."""
    notas = [m.group(0) for m in REGEX_NOTA.finditer(u.texto)]
    texto = REGEX_NOTA.sub(" ", u.texto)
    aberta = REGEX_NOTA_ABERTA.search(texto)
    if aberta:
        notas.append(aberta.group(0))
        texto = texto[:aberta.start()]
    u.texto = " ".join(texto.split()).strip()
    if notas:
        u.nota = " ".join(" ".join(n.split()) for n in notas)
        leis = [x.norma_id for x in normas.mencoes_de_normas(u.nota) if not x.fraca]
        u.alterado_por = leis[0] if leis else None
        u.ano_nota = _ano_da_nota(u.nota)
        if u.alterado_por and u.alterado_por.count(":") == 1 and u.ano_nota:
            u.alterado_por += f":{u.ano_nota}"        # "Lei nº 9.527, de 10.12.97": o ano está na data
    corpo = _rotulo_e_corpo(u.texto).strip(" .;")
    if REGEX_SO_REVOGADO.fullmatch(corpo) or not corpo and re.search(r"revogad|vetad", u.nota or "", re.I):
        u.vigente = False            # "I - (revogado);" e "Art. 54. (Revogado pela Lei nº ...)"


_ORDEM_NIVEL = {"PAR": 0, "LIV": 1, "TIT": 2, "CAP": 3, "SEC": 4, "SUB": 5}


REGEX_ABRE_CITACAO = re.compile(r"^\s*[“\"]")
REGEX_FECHA_CITACAO = re.compile(r"[”\"]\s*(?:\((?:NR|AC)\)\s*)?[.;]?\s*$")


def _nivel(titulo):
    m = REGEX_ESTRUTURA.match(titulo)
    return normas._sem_acento(m.group(0)).upper()[:3] if m else None


def _e_titulo(texto):
    """Linha curta que não é dispositivo nem frase: rubrica ou título de seção."""
    return len(texto) <= 160 and not re.search(r"[.;:]\s*$", texto) and not REGEX_SO_NOTA.match(texto)


REGEX_NOME = re.compile(r"(?!Penas?\b|Infração\s*[-–]|Penalidade|Medida\s+[Aa]dministrativa\s*[-–]|(?:Il|[IVXLC]+)\b)[A-ZÀ-Ú][A-Za-zà-úÀ-Ú]")        # não é "Pena - ...", "1. ...", "IX outras..."


def _acabou(texto, proxima):
    """O dispositivo já terminou? Terminou com pontuação; ou, antes das notas do Planalto, já tinha terminado ("...integralmente. (Redação dada
    pela Lei...)") ou foi revogado: o título na linha seguinte é o nome do próximo artigo. Sem isto, o "Art. 350 - (Revogado pela Lei...)" do
    Código Penal virava "Art. 350 - Fuga de pessoa presa", valendo, e o 351 ficava sem o nome do crime."""
    if re.search(r"[.;:]\s*$", texto):
        return True
    sem_notas = REGEX_NOTA.sub(" ", texto).strip()
    if sem_notas == texto.strip() or not (_e_titulo(proxima) and REGEX_NOME.match(proxima)):
        return False
    corpo = _rotulo_e_corpo(sem_notas).strip(" .;")
    return bool(re.search(r"[.;:]\s*$", sem_notas) if corpo else re.search(r"\(\s*(?:revogad|vetad)", texto, re.I))


def _maiusculo(texto):
    letras = [c for c in texto if c.isalpha()]
    return len(letras) >= 3 and all(c.isupper() for c in letras)


def _faixa_revogada(texto):
    """["52", ..., "58"] de "Arts. 52 a 58. (Revogados pelo...)"; [] se a linha não é isso."""
    m = REGEX_FAIXA.match(texto)
    if not m:
        return []
    ini, fim = (int(_num(m.group(i))) for i in (1, 2))
    return [str(n) for n in range(ini, fim + 1)] if 0 < fim - ini <= 100 else []


def dividir(html, norma_id):
    """Unidades (caput, §, inciso, alínea) da página do Planalto, na ordem, com rubrica e seção do artigo."""
    linhas = _linhas(html)
    # decreto que promulga tratado: o texto que se cobra está nos "Artigo N", não nos 3 artigos do decreto
    n_tratado = sum(bool(REGEX_ART_TRATADO.match(t)) for t, _ in linhas) if norma_id.startswith("dec") else 0
    tratado = n_tratado >= (1 if norma_id.startswith("dec:") else 8)
    unidades, atual = [], None
    norma = "cf:1988" if norma_id == "adct:1988" else norma_id     # a página da CF começa pela CF
    art = par = inc = None
    apos_rodape = False
    titulos, estrutura = [], {}          # títulos vistos desde o último dispositivo; nível -> título estrutural
    rubrica = secao = None
    citando = False                      # dentro do texto que esta lei manda inserir em OUTRA ("passa a vigorar...")
    for texto, riscado in linhas:
        m = REGEX_ART_PARTIDO.match(texto)
        if m and art and art.isdigit() and re.sub(r"\D", "", m.group(0)) == str(int(art) + 1):
            texto = m.group(1) + texto[m.start(2):]
        if not tratado and art is not None and (citando or REGEX_ABRE_CITACAO.match(texto)):
            # “Art. 1.783-A. ...” transcrito pela Lei 13.146 é artigo do Código Civil, não da 13.146: fica de fora.
            # Sem aspas de fechamento, o artigo seguinte da própria lei encerra a citação.
            m = REGEX_ART.match(texto)
            num_art = re.match(r"\d+", art)
            proximo = bool(m and not REGEX_ABRE_CITACAO.match(texto) and num_art
                           and _num(m.group(1)) == str(int(num_art.group()) + 1))
            if not proximo:
                citando = not REGEX_FECHA_CITACAO.search(texto)
                continue
            citando = False
        if norma_id.startswith("ec:") and art is not None:
            # a emenda numera os próprios artigos sem letra e sem pular: o "Art. 156-B" dentro da EC 132 é da Constituição, mesmo que as
            # aspas da página tenham fechado antes. O que vem depois dele também, até o artigo seguinte da emenda.
            m = REGEX_ART.match(texto)
            if m and (m.group(2) or _num(m.group(1)) != str(int(art) + 1)):
                citando = True
                continue
        if REGEX_FIM.search(texto) and art is not None and not (norma_id in ("cf:1988", "adct:1988")
                                                                 and norma == "cf:1988"):
            apos_rodape, atual = True, None     # na página da CF o rodapé vem antes do ADCT
            continue
        if apos_rodape:
            # CLT: decreto-lei de aprovação (arts. 1º e 2º), rodapé, e só então a Consolidação, que recomeça no
            # art. 1º. Se recomeça, o que veio antes era o ato de aprovação; se não, o resto da página é anexo/nota.
            m = REGEX_ART.match(texto)
            # "Art. 1º, § 1º Adesão de todos...": tabela do anexo (Decreto 10.540), não a lei recomeçando
            if not (m and _num(m.group(1)) == "1" and not m.group(2)) or texto[m.end():].startswith(","):
                continue
            unidades, apos_rodape, titulos, estrutura, rubrica, secao = [], False, [], {}, None, None
        if norma_id in ("cf:1988", "adct:1988") and art is not None and norma == "cf:1988" and REGEX_ADCT.match(texto):
            # o título do ADCT aparece também no índice do topo; só vale depois do texto da CF
            norma, art, par, inc, atual, estrutura, titulos = "adct:1988", None, None, None, None, {}, []
            rubrica = secao = None
            continue
        vigente = riscado < 0.5
        chave = None
        if tratado:
            m = REGEX_ART_TRATADO.match(texto)
            if m:
                art, par, inc = m.group(1), None, None
                chave = (art, None, None, None)
                if m.group(2) and _e_titulo(m.group(2)):
                    titulos.append(m.group(2))
            elif art and (m := REGEX_PAR_TRATADO.match(texto)):
                par, inc = m.group(1), None
                chave = (art, par, None, None)
            elif art and (m := REGEX_ALI.match(texto)):
                chave = (art, par, inc, m.group(1))
        elif (faixa := _faixa_revogada(texto)):
            for art in faixa:
                unidades.append(Unidade(norma_id, art, None, None, None, texto=texto, vigente=False, secao=secao))
            atual = par = inc = None
            titulos = []
            continue
        else:
            m = REGEX_ART.match(texto)
            if m:
                art, par, inc = _num(m.group(1)) + (f"-{m.group(2)}" if m.group(2) else ""), None, None
                chave = (art, None, None, None)
            elif art and (m := REGEX_PAR.match(texto)):
                par = "unico" if m.group(3) else m.group(1) + (f"-{m.group(2)}" if m.group(2) else "")
                inc = None
                chave = (art, par, None, None)
            elif art and (m := REGEX_INC.match(texto)) and normas._romano_valido(m.group(1)):
                inc = m.group(1) + (f"-{m.group(2)}" if m.group(2) else "")
                chave = (art, par, inc, None)
            elif art and (m := REGEX_ALI.match(texto)):
                chave = (art, par, inc, m.group(1) + (f"-{m.group(2)}" if m.group(2) else ""))
        if chave:
            if chave[1:] == (None, None, None):        # artigo novo: os títulos vistos antes dele são dele
                novos = [t for t in (" ".join(REGEX_NOTA.sub(" ", x).split()) for x in titulos) if t]
                soltas = []
                for t in novos:
                    nivel = _nivel(t)
                    if nivel:
                        for k in [k for k in estrutura if _ORDEM_NIVEL.get(k, 9) >= _ORDEM_NIVEL.get(nivel, 9)]:
                            del estrutura[k]
                        estrutura[nivel] = t
                    elif _maiusculo(t) and estrutura and not soltas:
                        ultimo = list(estrutura)[-1]
                        estrutura[ultimo] += " " + t          # "TÍTULO II" + "DOS CRIMES CONTRA O PATRIMÔNIO"
                    else:
                        soltas.append(t)
                if novos:
                    secao = " > ".join(estrutura.values()) or None
                    rubrica = soltas[-1] if soltas else None
                else:
                    rubrica = None
                titulos = []
            if norma == "adct:1988" and norma_id == "cf:1988" or norma == "cf:1988" and norma_id == "adct:1988":
                atual = None           # a página da CF traz as duas; cada id fica com a sua parte
                continue
            atual = Unidade(norma_id, *chave, texto=texto, vigente=vigente, rubrica=rubrica, secao=secao)
            unidades.append(atual)
        elif tratado and atual is not None and REGEX_ART_TRATADO.fullmatch(atual.texto) and _e_titulo(texto):
            atual.rubrica = rubrica = texto     # "ARTIGO 4" / "Direito à vida": o título vem na linha seguinte
        elif atual is not None and (REGEX_SO_NOTA.match(texto) or re.search(r"\([^()]*$", atual.texto)):
            atual.texto += " " + texto          # a nota (ou o resto dela) costuma vir na linha seguinte
        elif atual is not None and atual.vigente == vigente and not _acabou(atual.texto, texto) and len(texto) < 2000 and not (_nivel(texto) or _maiusculo(texto)):
            atual.texto += " " + texto          # continuação depois de <br>
        else:
            atual = None                        # título ("Subseção I", "Roubo"): guardado para o próximo artigo
            if vigente and _e_titulo(texto) and (art is not None or _nivel(texto)):
                titulos = (titulos + [texto])[-6:]
    for u in unidades:
        _separar_notas(u)
    return unidades


# ------------------------------------------------------------------- banco ---
def normas_a_baixar(con, minimo=2):
    """Normas federais citadas em pelo menos `minimo` questões, mais citadas primeiro."""
    ids = [r[0] for r in con.execute(
        "SELECT norma_id FROM questao_norma GROUP BY norma_id HAVING COUNT(*) >= ? ORDER BY COUNT(*) DESC", (minimo,))]
    return [i for i in ids if (i in FONTES_EXTERNAS or not i.startswith(FORA_DO_PLANALTO)) and candidatos(i)]


def _descartar(con, nid):
    con.execute("DELETE FROM norma_dispositivo WHERE norma_id=?", (nid,))
    con.execute("DELETE FROM norma_fonte WHERE norma_id=?", (nid,))
    con.execute("UPDATE norma SET url_texto=NULL WHERE id=?", (nid,))


def _marca_dos_enderecos(nid):
    return hashlib.sha256("\n".join(["segue o índice, troca o guardado", *candidatos(nid)]).encode()).hexdigest()[:16]


def _vencidas(alvo, pasta):
    """As cópias mais velhas que DIAS_CACHE, no máximo RENOVAR_POR_COLETA por vez."""
    limite, velhas = time.time() - DIAS_CACHE * 86400, []
    for nid in alvo:
        f = pasta / (nid.replace(":", "_") + ".html")
        if f.exists() and f.stat().st_mtime < limite:
            velhas.append((f.stat().st_mtime, nid))
    return {nid for _, nid in sorted(velhas)[:RENOVAR_POR_COLETA]}


def coletar(caminho_db, data_dir, cliente=None, minimo=2, refazer=False, ids=None, log=print):
    """Baixa (ou reaproveita) e divide o texto das normas; regrava norma_fonte e norma_dispositivo das que mudaram.
    Devolve {"baixadas": com texto, "novas": divididas agora, "dispositivos", "de_outro_ente": estaduais/municipais,
    "sem_fonte": não estão no Planalto, "fora_do_ar": o site não respondeu (a próxima coleta tenta)}."""
    cliente = cliente or Cliente(delay=1.0)
    con = sqlite3.connect(str(caminho_db))
    colunas = {r[1] for r in con.execute("PRAGMA table_info(norma_dispositivo)")}
    if colunas and "rubrica" not in colunas:
        con.execute("DROP TABLE norma_dispositivo")      # dado derivado do HTML em cache: recria
    con.executescript(ESQUEMA)
    pedidas = ids or normas_a_baixar(con, minimo)
    alvo = [i for i in pedidas if ids or plausivel(i)]
    resumo = {"baixadas": 0, "novas": 0, "dispositivos": 0, "sem_fonte": [], "fora_do_ar": [],
              "de_outro_ente": [i for i in pedidas if i not in alvo]}
    for (nid,) in con.execute("SELECT norma_id FROM norma_fonte").fetchall():
        if not plausivel(nid):
            _descartar(con, nid)        # texto federal guardado no lugar de uma lei estadual (versões anteriores)
    if "cf:1988" in alvo and "adct:1988" not in alvo:
        alvo.append("adct:1988")
    pasta = Path(data_dir) / "raw" / "normas"
    lidas = {r[0]: r[1:] for r in con.execute("SELECT norma_id, sha256, versao, n_dispositivos, url FROM norma_fonte")}
    procuradas = {} if refazer or ids else dict(con.execute(
        "SELECT norma_id, enderecos FROM norma_sem_fonte WHERE em > datetime('now', ?)", (f"-{DIAS_SEM_FONTE} days",)))
    renovar = set(alvo) if refazer else _vencidas(alvo, pasta)
    for nid in alvo:
        inicio = time.time()
        if procuradas.get(nid) == _marca_dos_enderecos(nid):
            resumo["sem_fonte"].append(nid)
            continue
        try:
            try:
                url, caminho = baixar(nid, pasta, cliente, refazer=nid in renovar, log=log)
                if not url and nid in renovar:
                    url, caminho = baixar(nid, pasta, cliente, log=log)
            except ForaDoAr:
                if nid not in renovar:
                    raise
                url, caminho = baixar(nid, pasta, cliente, log=log)      # fica a cópia que já se tem
            sha = sha256_arquivo(caminho) if url else None
            if url and lidas.get(nid, ())[:2] == (sha, VERSAO):
                resumo["baixadas"] += 1
                resumo["dispositivos"] += lidas[nid][2]
                continue
            unidades = _so_o_codigo(dividir(_html_da_fonte(caminho.read_bytes()), nid), nid) if url else []
        except ForaDoAr:
            resumo["fora_do_ar"].append(nid)
            continue
        except Exception as exc:              # uma página estranha não para o lote
            log(f"  {nid}: erro {type(exc).__name__}: {exc}")
            url, unidades = None, []
        if not url or not unidades:
            resumo["sem_fonte"].append(nid)
            _descartar(con, nid)
            con.execute("INSERT OR REPLACE INTO norma_sem_fonte (norma_id, enderecos) VALUES (?,?)",
                        (nid, _marca_dos_enderecos(nid)))
            con.commit()
            log(f"  {nid}: não encontrada no Planalto" if not url else f"  {nid}: página sem artigos")
            continue
        arts = {u.artigo for u in unidades}
        con.execute("DELETE FROM norma_dispositivo WHERE norma_id=?", (nid,))
        con.executemany("INSERT INTO norma_dispositivo VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        [(nid, k, u.artigo, u.paragrafo, u.inciso, u.alinea, u.texto, u.rubrica, u.secao,
                          int(u.vigente), u.nota, u.alterado_por, u.ano_nota) for k, u in enumerate(unidades)])
        con.execute("INSERT OR REPLACE INTO norma_fonte (norma_id, url, sha256, n_dispositivos, versao) "
                    "VALUES (?,?,?,?,?)", (nid, url, sha, len(unidades), VERSAO))
        con.execute("DELETE FROM norma_sem_fonte WHERE norma_id=?", (nid,))
        con.execute("UPDATE norma SET url_texto=? WHERE id=?", (url, nid))
        con.commit()
        resumo["baixadas"] += 1
        resumo["novas"] += 1
        resumo["dispositivos"] += len(unidades)
        log(f"  {nid:18} {len(arts):5} artigos {len(unidades):6} dispositivos "
            f"({sum(not u.vigente for u in unidades)} não vigentes)  {time.time() - inicio:4.1f}s  {url}")
    con.commit()
    con.close()
    return resumo


def frase(r):
    """O resumo de `coletar` em linguagem comum."""
    def lista(ids):
        return f"{len(ids)} ({', '.join(ids[:8])}{'…' if len(ids) > 8 else ''})"
    partes = [f"{r['baixadas']} lei(s) com texto ({r['novas']} lida(s) agora), {r['dispositivos']} dispositivos"]
    if r["de_outro_ente"]:
        partes.append(f"estaduais/municipais ou citadas com o ano errado, sem texto federal: {lista(r['de_outro_ente'])}")
    if r["sem_fonte"]:
        partes.append(f"não encontradas no Planalto: {lista(r['sem_fonte'])}")
    if r["fora_do_ar"]:
        partes.append(f"o site não respondeu, a próxima coleta tenta de novo: {lista(r['fora_do_ar'])}")
    return "\n  ".join(partes)
