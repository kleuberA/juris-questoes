"""Texto das normas, dividido por dispositivo (etapa 2 do detector de artigos).

Fonte: páginas compiladas do Planalto (planalto.gov.br/ccivil_03). Cada página traz a redação atual e as
anteriores riscadas (<strike>), com notas como "(Redação dada pela Lei nº 9.527, de 10.12.97)". Guardamos
as duas: a redação anterior é o que uma prova antiga cobrou (base para marcar questão desatualizada).

  data/raw/normas/<id>.html   HTML original, imutável (proveniência: URL + sha256 em norma_fonte)
  norma_fonte                 de onde veio o texto de cada norma
  norma_dispositivo           um registro por caput, parágrafo, inciso e alínea, com `vigente` e a nota

O endereço de cada norma no Planalto não segue uma regra só (l8112cons.htm, l10406compilada.htm,
_ato2015-2018/2015/lei/l13105.htm...). Por isso cada norma tem uma lista de candidatos e a página só é aceita
se o número da norma aparece no começo dela.
"""
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from bs4 import BeautifulSoup

from ..core.http import Cliente, sha256_arquivo
from . import normas

VERSAO = 1
BASE = "https://www.planalto.gov.br/ccivil_03/"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS norma_fonte (
  norma_id TEXT PRIMARY KEY, url TEXT NOT NULL, sha256 TEXT NOT NULL,
  coletado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, n_dispositivos INTEGER NOT NULL, versao INTEGER NOT NULL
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

_FAIXAS = [(2004, 2006), (2007, 2010), (2011, 2014), (2015, 2018), (2019, 2022), (2023, 2026)]


def _faixa(ano):
    return next((f"_ato{a}-{b}" for a, b in _FAIXAS if a <= ano <= b), None)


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
        elif ano == 2001:
            out += [f"leis/leis_2001/l{num}{s}.htm" for s in sufixos]
        elif ano <= 2003:
            out += [f"leis/{ano}/l{n}{s}.htm" for n in (num, pontuado) for s in sufixos]
        else:
            out += [f"{_faixa(ano)}/{ano}/lei/l{num}{s}.htm" for s in sufixos]
    elif tipo == "lc":
        out += [f"leis/lcp/lcp{num}{s}.htm" for s in sufixos]
    elif tipo == "dl":
        # os decretos-leis antigos usam número com 4 dígitos: del0025.htm (DL 25/1937), Del0200.htm (DL 200/1967)
        out += [f"decreto-lei/del{n}{s}.htm" for n in dict.fromkeys((num, num.zfill(4))) for s in sufixos]
    elif tipo in ("dec", "decreto"):
        n4 = num.zfill(4)
        if ano < 2004:
            out += [f"decreto/{d}" for d in (f"d{n4}.htm", f"{ano}/d{num}.htm", f"1990-1994/d{n4}.htm",
                                             f"antigos/d{num}.htm", f"D{num}.htm")]
        else:
            out += [f"{_faixa(ano)}/{ano}/decreto/d{num}{s}.htm" for s in ("compilado", "")]
    elif tipo == "ec":
        out += [f"constituicao/emendas/emc/emc{num}.htm"]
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
    """A página é desta norma? O número (ou o título da CF) tem de estar no começo do texto."""
    if norma_id in FONTES_EXTERNAS:
        return True             # endereço fixo e oficial
    inicio = " ".join(BeautifulSoup(html[:60000], "html.parser").get_text(" ").split())[:3000]
    if norma_id in ("cf:1988", "adct:1988"):
        return bool(re.search(r"CONSTITUI[ÇC][ÃA]O\s+DA\s+REP[ÚU]BLICA\s+FEDERATIVA", inicio, re.I))
    p = norma_id.split(":")
    if len(p) < 2 or not p[1].isdigit():
        return False
    num = int(p[1])
    return bool(re.search(rf"(?<![\d.]){num:,}(?![\d])".replace(",", r"\.?"), inicio))


def baixar(norma_id, destino_dir, cliente, refazer=False, log=print):
    """(url, caminho) do HTML da norma, baixando se preciso; (None, None) se nenhum candidato confere."""
    destino = Path(destino_dir) / (norma_id.replace(":", "_") + ".html")
    meta = destino.with_suffix(".url")
    if destino.exists() and meta.exists() and not refazer:
        return meta.read_text(encoding="utf-8").strip(), destino
    for url in candidatos(norma_id):
        try:
            r = cliente.get(url)
        except Exception:               # 404 e afins: próximo candidato
            continue
        html = _texto_html(r.content) if not r.content.startswith(b"%PDF") else ""
        if not _confere(norma_id, html):
            log(f"  {norma_id}: {url} respondeu, mas não é esta norma")
            continue
        destino.parent.mkdir(parents=True, exist_ok=True)
        parcial = destino.with_name(destino.name + ".parcial")
        parcial.write_bytes(r.content)
        parcial.replace(destino)
        meta.write_text(url, encoding="utf-8")
        return url, destino
    return None, None


# ------------------------------------------------------------------- divisão ---
_RISCO_INI, _RISCO_FIM, _FIM_LINHA = "\x01", "\x02", "\x03"
_BLOCOS = ["p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "blockquote", "center"]

REGEX_ART = re.compile(r"^Art\.?\s*(\d{1,4}(?:\.\d{3})?)\s*(?:[º°o]|\.(?!\d))?(?:-([A-Z]{1,2})(?![A-Za-zà-ú]))?\s*[.\-–—]?\s*")
# tratados promulgados por decreto: "Artigo 4 - Direito à vida", parágrafos "1. Toda pessoa..."
REGEX_ART_TRATADO = re.compile(r"^Artigo\s+(\d{1,3})\b\s*(?:[-–—.:]\s*(.*))?$", re.I)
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


def _maiusculo(texto):
    letras = [c for c in texto if c.isalpha()]
    return len(letras) >= 3 and all(c.isupper() for c in letras)


def dividir(html, norma_id):
    """Unidades (caput, §, inciso, alínea) da página do Planalto, na ordem, com rubrica e seção do artigo."""
    linhas = _linhas(html)
    tratado = norma_id.startswith("dec:") and any(REGEX_ART_TRATADO.match(t) for t, _ in linhas)
    unidades, atual = [], None
    norma = "cf:1988" if norma_id == "adct:1988" else norma_id     # a página da CF começa pela CF
    art = par = inc = None
    apos_rodape = False
    titulos, estrutura = [], {}          # títulos vistos desde o último dispositivo; nível -> título estrutural
    rubrica = secao = None
    citando = False                      # dentro do texto que esta lei manda inserir em OUTRA ("passa a vigorar...")
    for texto, riscado in linhas:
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
        if REGEX_FIM.search(texto) and art is not None and not (norma_id in ("cf:1988", "adct:1988")
                                                                 and norma == "cf:1988"):
            apos_rodape, atual = True, None     # na página da CF o rodapé vem antes do ADCT
            continue
        if apos_rodape:
            # CLT: decreto-lei de aprovação (arts. 1º e 2º), rodapé, e só então a Consolidação, que recomeça no
            # art. 1º. Se recomeça, o que veio antes era o ato de aprovação; se não, o resto da página é anexo/nota.
            m = REGEX_ART.match(texto)
            if not (m and _num(m.group(1)) == "1" and not m.group(2)):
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
        elif atual is not None and atual.vigente == vigente and not re.search(r"[.;:]\s*$", atual.texto) \
                and len(texto) < 2000 and not (_nivel(texto) or _maiusculo(texto)):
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


def coletar(caminho_db, data_dir, cliente=None, minimo=2, refazer=False, ids=None, log=print):
    """Baixa (ou reaproveita) e divide o texto das normas; regrava norma_fonte e norma_dispositivo delas."""
    cliente = cliente or Cliente(delay=1.0)
    con = sqlite3.connect(str(caminho_db))
    colunas = {r[1] for r in con.execute("PRAGMA table_info(norma_dispositivo)")}
    if colunas and "rubrica" not in colunas:
        con.execute("DROP TABLE norma_dispositivo")      # dado derivado do HTML em cache: recria
    con.executescript(ESQUEMA)
    alvo = ids or normas_a_baixar(con, minimo)
    if "cf:1988" in alvo and "adct:1988" not in alvo:
        alvo.append("adct:1988")
    pasta = Path(data_dir) / "raw" / "normas"
    resumo = {"baixadas": 0, "sem_fonte": [], "dispositivos": 0}
    for nid in alvo:
        inicio = time.time()
        try:
            url, caminho = baixar(nid, pasta, cliente, refazer=refazer, log=log)
            unidades = _so_o_codigo(dividir(_html_da_fonte(caminho.read_bytes()), nid), nid) if url else []
        except Exception as exc:              # uma página estranha não para o lote
            log(f"  {nid}: erro {type(exc).__name__}: {exc}")
            url, unidades = None, []
        if not url or not unidades:
            resumo["sem_fonte"].append(nid)
            log(f"  {nid}: nenhum endereço do Planalto conferiu" if not url else f"  {nid}: página sem artigos")
            continue
        arts = {u.artigo for u in unidades}
        con.execute("DELETE FROM norma_dispositivo WHERE norma_id=?", (nid,))
        con.executemany("INSERT INTO norma_dispositivo VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        [(nid, k, u.artigo, u.paragrafo, u.inciso, u.alinea, u.texto, u.rubrica, u.secao,
                          int(u.vigente), u.nota, u.alterado_por, u.ano_nota) for k, u in enumerate(unidades)])
        con.execute("INSERT OR REPLACE INTO norma_fonte (norma_id, url, sha256, n_dispositivos, versao) "
                    "VALUES (?,?,?,?,?)", (nid, url, sha256_arquivo(caminho), len(unidades), VERSAO))
        con.execute("UPDATE norma SET url_texto=? WHERE id=?", (url, nid))
        con.commit()
        resumo["baixadas"] += 1
        resumo["dispositivos"] += len(unidades)
        log(f"  {nid:18} {len(arts):5} artigos {len(unidades):6} dispositivos "
            f"({sum(not u.vigente for u in unidades)} não vigentes)  {time.time() - inicio:4.1f}s  {url}")
    con.close()
    return resumo
