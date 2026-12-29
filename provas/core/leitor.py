"""Leitor genérico de caderno de múltipla escolha (A-D ou A-E) e de gabarito, para qualquer banca.

Cada banca numera a questão e a alternativa do seu jeito ("01. ... (A)", "QUESTÃO 1 ... A)", número sozinho na linha).
Em vez de um parser por banca, o leitor experimenta os estilos conhecidos e fica com o que lê mais questões completas.
O que dá segurança é a sequência: a questão n+1 só começa depois que a n teve as suas alternativas, e a alternativa
só vale se for a letra seguinte. Assim uma lista "1. 2. 3." no meio do enunciado não vira questão.
"""
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

import pymupdf

from ..figuras import tirar_logotipos
from .models import GabaritoItem

ESTILOS_NUMERO = {
    "questao": re.compile(r"(?i)^\W{0,3}quest[ãa]o\s*(?:n[º°o]?\.?\s*)?0*(\d{1,3})\b\s*[-–—.:)]*\s*(.*)$"),
    "ponto": re.compile(r"^\s*0*(\d{1,3})\s*[.)](?!\d)\s*(.*)$"),
    "solto": re.compile(r"^\s*0*(\d{1,3})\s*()$"),
    "traco": re.compile(r"^\s*0*(\d{1,3})\s*[-–—]\s+(\S.*)$"),
    "espaco": re.compile(r"^\s*0*(\d{1,3})\s+([A-ZÀ-Ý“\"(].*)$"),
}
ESTILOS_ALTERNATIVA = {
    "(A)": re.compile(r"^\s*\(\s*([A-E])\s*\)\s*(.*)$"),
    "(a)": re.compile(r"^\s*\(\s*([a-e])\s*\)\s*(.*)$"),
    "A)": re.compile(r"^\s*([A-E])\s*\)\s*(.*)$"),
    "a)": re.compile(r"^\s*([a-e])\s*\)\s*(.*)$"),
    "A.": re.compile(r"^\s*([A-E])\s*[.\-–]\s+(\S.*)$"),
}
REGEX_FIM = re.compile(r"^\s*(?:RASCUNHO|GABARITO|FOLHA DE RESPOSTAS?|REALIZAÇÃO|(?:PROVA|QUEST(?:ÃO|ÕES))\s+(?:DISCURSIVA|DISSERTATIVA)S?"
                       r"|PROVA DE REDAÇÃO|REDAÇÃO)\b|^\s*Vers[ãa]o\s+\d+\s*\(GABARITO\)")
REGEX_APOIO = re.compile(
    r"(?i)^\s*(?:texto\s+(?:[ivx]+|\d+)?\s*[-–:.]?\s*$|(?:leia|considere|analise|utilize|observe)\s+(?:atentamente\s+)?[oa]s?\s+(?:seguintes?\s+)?"
    r"(?:textos?|figura|gr[áa]fico|tabela|charge)\b.{0,160}quest|(?:instru[çc][ãa]o|aten[çc][ãa]o)\s*:|(?:o texto|a figura|as quest[õo]es)\b.{0,60}"
    r"(?:quest[õo]es|refere)|para responder [àa]s?\s+quest|read (?:the )?text)")
REGEX_AGRUPADOR = re.compile(r"(?i)^\s*(?:bloco|eixo|grupo(?:\s+tem[áa]tico)?|parte|m[óo]dulo)\s+(?:[ivx]+|\d+)\b\s*[-–:]?\s*(.*)$")
REGEX_NUMERO_DA_PAGINA = re.compile(r"^\s*[-–]\s*\d{1,3}\s*[-–]\s*$")
REGEX_NOME_DO_CADERNO = re.compile(r"(?i)^\s*(?:prova\s+\d+|gabarito\s+\d+)\b|^\s*(?:manh[ãa]|tarde)\b")
REGEX_NUMERO_LEI = re.compile(
    r"((?:Lei|Leis|Decreto|Decreto-Lei|Complementar|Federal|Estadual|Municipal|Constitucional|Provimento|Resolu[çc][ãa]o|S[úu]mula|Vinculante"
    r"|Provis[óo]ria|Normativa|CNJ|STF|STJ|Conjunta|Portaria|Tema)\s+)n[o0]\s+(?=\d)")
REGEX_CONTROLE = re.compile(r"[\x00-\x08\x0b-\x1f\xad]")
FIM_DE_FRASE = re.compile(r"[.?!;:…”\")\]]\s*$")
MAX_QUESTAO = 300


@dataclass
class Lida:
    numero: int
    enunciado: list = field(default_factory=list)
    alternativas: dict = field(default_factory=dict)     # {'A': [linhas]}
    disciplina: str | None = None
    apoio: str | None = None

    @property
    def completa(self):
        return len(self.alternativas) >= 4 and all(any(x.strip() for x in v) for v in self.alternativas.values())


MIN_TRACOS = 300        # página sem texto e com centenas de desenhos: as letras viraram curvas


def paginas_sem_texto(doc):
    """Páginas que só o OCR lê, quando são a maior parte do PDF (prova digitalizada ou com as letras em curvas).
    Uma ou outra página assim no meio de um PDF com texto é figura, e fica como está."""
    from . import ocr
    sem = set()
    for pg in doc:
        texto = pg.get_text()
        if ocr.pagina_escaneada(pg, texto) or (
                sum(c.isalnum() for c in texto) < 60 and len(pg.get_drawings()) >= MIN_TRACOS):
            sem.add(pg.number)
    return sem if len(sem) >= 0.5 * len(doc) else set()


def _linhas_da_pagina(pagina, topo, base, por_ocr=False):
    """[(x0, y0, x1, y1, texto)] das linhas do corpo da página."""
    from . import ocr
    if (por_ocr or ocr.pagina_precisa_de_ocr(pagina, pagina.get_text())) and ocr.disponivel():
        return ocr.ocr_linhas(pagina)
    # por palavra: a caixa da linha inclui espaços em branco do fim, que às vezes atravessam a coluna vizinha
    # texto girado é tarja de assinatura digital ou marca d'água, na margem: fica fora
    giradas = [pymupdf.Rect(l["bbox"]) for b in pagina.get_text("dict", flags=0)["blocks"]
               for l in b.get("lines", ()) if abs(l["dir"][1]) > 0.1]
    saida, anterior = [], None
    for x0, y0, x1, y1, palavra, bloco, linha, _ in pagina.get_text("words"):
        partida = palavra.endswith("\xad")       # hífen que só existe na quebra de linha: `juntar` emenda a palavra
        palavra = REGEX_CONTROLE.sub("", palavra) + ("\xad" if partida else "")
        if not palavra.strip() or y1 <= topo or y0 >= base:
            continue
        if any(r.contains(pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2)) for r in giradas):
            continue
        if anterior == (bloco, linha) and -2 <= x0 - saida[-1][2] <= 10:
            u = saida[-1]
            saida[-1] = (u[0], min(u[1], y0), x1, max(u[3], y1), f"{u[4]} {palavra}")
        else:
            saida.append((x0, y0, x1, y1, palavra))
        anterior = (bloco, linha)
    return saida


REGEX_MARCADOR = re.compile(r"^\(?[A-Ea-e]\s?\)$|^\d{1,3}\s?[.)]$")


def _alinhar_marcadores(linhas):
    """O "(A)" ou o "12." solto às vezes está um pouco acima ou abaixo da linha que ele abre: assume a altura dela."""
    saida = []
    for m in linhas:
        if REGEX_MARCADOR.match(m[4].strip()):
            def sobra(l, m=m):
                return min(m[3], l[3]) - max(m[1], l[1])
            vizinhas = [l for l in linhas if l is not m and l[0] >= m[2] - 2 and l[0] - m[2] < 60
                        and sobra(l) > 0.3 * (m[3] - m[1])]
            if vizinhas:
                v = max(vizinhas, key=sobra)
                m = (m[0], v[1], m[2], v[3], m[4])
        saida.append(m)
    return saida


class Linha(str):
    """Texto de uma linha que lembra onde ela começa na página (`x`): em prova de certo/errado é o recuo que separa o item
    do comando seguinte."""
    def __new__(cls, texto, x=None):
        linha = super().__new__(cls, texto)
        linha.x = x
        return linha


def _agrupar(linhas):
    """Pedaços na mesma altura são uma linha só (texto justificado sai palavra por palavra em alguns PDFs)."""
    saida = []
    for x0, y0, x1, y1, texto in sorted(_alinhar_marcadores(linhas), key=lambda l: ((l[1] + l[3]) / 2, l[0])):
        meio = (y0 + y1) / 2
        if saida and abs(meio - saida[-1][0]) < 0.35 * max(y1 - y0, 6):
            saida[-1][1].append((x0, texto))
        else:
            saida.append([meio, [(x0, texto)]])
    return [(meio, Linha(" ".join(t.strip() for _, t in sorted(partes, key=lambda p: p[0])), min(x for x, _ in partes)))
            for meio, partes in saida]


def _sem_repetidas(paginas):
    """Tira o cabeçalho e o rodapé que o corte por posição deixou passar: linha que se repete (a menos dos números)
    no começo ou no fim de boa parte das páginas."""
    def chave(l):
        return re.sub(r"\d+", "#", _normal(l))
    vistas = Counter(c for p in paginas for c in {chave(l) for l in (*p[:4], *p[-4:])} if len(c) > 5)
    minimo = max(4, 0.3 * len(paginas))
    fora = {c for c, n in vistas.items() if n >= minimo and "[[img" not in c}
    fora = {c for c in fora if not re.match(r"\(?[a-e]\)|quest", c)}
    return [[l for k, l in enumerate(p) if not (chave(l) in fora and (k < 5 or k >= len(p) - 5))] for p in paginas]


REGEX_ABRE_QUESTAO = re.compile(r"^\s*(?:\d{1,3}\s?[.)](?:\s|$)|quest[ãa]o\s+\d)", re.I)


def _margem_da_direita(lidas):
    """Onde começa a coluna da direita (x), quando a maior parte do caderno é de duas colunas; senão None."""
    colunas = [l[3] for l in lidas if l[-1]]
    if len(colunas) < 3 or len(colunas) < 0.5 * len(lidas):
        return None
    xs = Counter(round(i[0]) for direita in colunas for i in direita)
    return xs.most_common(1)[0][0]


def _continua_em_colunas(itens, atravessam, esquerda, direita, margem):
    """Página de um caderno de duas colunas em que faltam linhas cheias (contas, alternativas curtas, a última
    página): também é de duas colunas se uma questão começa bem na margem da coluna da direita."""
    return (margem is not None and bool(esquerda) and len(atravessam) < 0.25 * len(itens)
            and any(abs(i[0] - margem) <= 4 and REGEX_ABRE_QUESTAO.match(i[4]) for i in direita))


def linhas_do_pdf(doc):
    """(linhas, figuras) na ordem de leitura, sem o cabeçalho e o rodapé que se repetem. A ordem vem da POSIÇÃO de
    cada linha, não da ordem interna do PDF (que em várias provas embaralha as alternativas). Numa página de duas
    colunas, uma linha que atravessa o meio separa faixas, e cada faixa se lê coluna por coluna.
    `figuras` = {nome: xref} das imagens do corpo, marcadas no texto como [[IMG:nome]]."""
    from .pdf import corpo_das_paginas
    paginas, lidas, figuras, sem_texto = [], [], {}, paginas_sem_texto(doc)
    for pagina, corpo in zip(doc, corpo_das_paginas(doc)):
        W, H = pagina.rect.width, pagina.rect.height
        topo, base = (corpo.y0, corpo.y1) if corpo is not None else (0, H + 1)
        itens = _linhas_da_pagina(pagina, topo, base, pagina.number in sem_texto)
        for info in pagina.get_image_info(xrefs=True):
            x0, y0, x1, y1 = info["bbox"]
            if (not info.get("xref") or y0 < topo or y1 > base or y1 - y0 < 12 or x1 - x0 < 12
                    or (x1 - x0) * (y1 - y0) > 0.7 * W * H):
                continue
            nome = f"p{pagina.number + 1}_{int(y0)}_{int(x0)}_{info['xref']}.png"
            figuras[nome] = info["xref"]
            itens.append((x0, y0, x1, y0 + 1, f"[[IMG:{nome}]]"))
        meio = W / 2
        atravessam = [i for i in itens if i[0] < meio - 15 and i[2] > meio + 15]
        # o "(A)" solto ao lado de uma linha larga pertence a ela, não à coluna da esquerda
        alturas = [(i[1] + 2, i[3] - 2) for i in atravessam]
        lado = [i for i in itens if not (i[0] < meio - 15 and i[2] > meio + 15)]
        junto = [i for i in lado if any(y0 < (i[1] + i[3]) / 2 < y1 for y0, y1 in alturas)]
        for i in lado:          # "(A) 5 km   (B) 6 km   (C) 7 km   (D) 8 km" de ponta a ponta é uma linha, não duas colunas
            fila = sorted(o for o in lado if abs((o[1] + o[3]) - (i[1] + i[3])) < 4)
            marcas = "".join(REGEX_MARCA.findall(" ".join(o[4].strip() for o in fila)))
            if len(marcas) >= 4 and "ABCDE".startswith(marcas) and i not in junto:
                junto.append(i)
        atravessam += junto
        esquerda = [i for i in lado if i not in junto and i[0] + i[2] < W]
        direita = [i for i in lado if i not in junto and i[0] + i[2] >= W]
        # coluna de verdade tem linhas cheias; a tabela do gabarito tem só células estreitas
        cortes = sorted(i[1] for i in atravessam)

        def faixa(i, cortes=cortes):
            return sum(1 for y in cortes if y <= i[1] + 1)

        def em_colunas(esq, dir_, W=W):
            return min(sum(1 for i in c if i[2] - i[0] > 0.25 * W) for c in (esq, dir_)) >= 5
        # meia página larga e meia em duas colunas: basta uma faixa ser claramente de duas colunas
        duas = em_colunas(esquerda, direita) and (len(atravessam) < 0.25 * len(itens) or any(
            em_colunas([i for i in esquerda if faixa(i) == f], [i for i in direita if faixa(i) == f])
            for f in range(len(cortes) + 1)))
        lidas.append((itens, atravessam, esquerda, direita, faixa, len(cortes) + 1, duas))
    margem = _margem_da_direita(lidas)
    for itens, atravessam, esquerda, direita, faixa, faixas, duas in lidas:
        linhas = []
        if duas or _continua_em_colunas(itens, atravessam, esquerda, direita, margem):
            for f in range(faixas):
                for grupo in ([i for i in atravessam if faixa(i) == f], [i for i in esquerda if faixa(i) == f],
                              [i for i in direita if faixa(i) == f]):
                    linhas += [t for _, t in _agrupar(grupo)]
        else:
            linhas = [t for _, t in _agrupar(itens)]
        paginas.append(linhas)
    return tirar_logotipos([l for p in _sem_repetidas(paginas) for l in p], figuras)


def juntar(linhas):
    """Une as linhas de um parágrafo, desfazendo a hifenização de fim de linha ("imple-" + "mentação")."""
    from .pdf import _frequencia
    saida = ""
    for bruta in linhas:
        l = " ".join(bruta.split())
        if not l:
            continue
        if saida.endswith("\xad"):
            saida = saida[:-1] + l
            continue
        if saida.endswith("-") and re.match(r"-[^\W\d_]", l):        # "tornam-" / "-se": o hífen é repetido na quebra
            saida += l[1:]
            continue
        m = re.search(r"([^\W\d_]{2,})-$", saida)
        n = re.match(r"[^\W\d_]+", l)
        if m and n and l[0].islower():
            inteira = m.group(1) + n.group(0)
            composta = _frequencia(m.group(1)) >= 3 and _frequencia(n.group(0)) >= 3 and _frequencia(inteira) < 2
            saida = saida + l if composta or _frequencia(inteira) == 0 else saida[:-1] + l
        else:
            saida = f"{saida} {l}" if saida else l
    return REGEX_NUMERO_LEI.sub(r"\1nº ", saida.replace("\xad", ""))


def _so_maiusculas(linha):
    letras = [c for c in linha if c.isalpha()]
    return len(letras) >= 4 and sum(c.isupper() for c in letras) / len(letras) > 0.9


def _titulo(linha):
    """A linha é título de matéria/seção? ("DIREITO CIVIL", "Bloco II", "Noções de Direito Penal")"""
    from . import extrator_fgv as extrator
    s = " ".join(linha.split())
    return bool(s) and len(s) <= 110 and "[[IMG" not in s and (
        _so_maiusculas(s) or REGEX_AGRUPADOR.match(s) is not None or extrator.cabecalho_de_disciplina(s) is not None)


def _nome_da_materia(titulos):
    """Matéria anunciada pelos títulos em sequência; "Bloco I" sozinho não é matéria."""
    nomes = []
    for t in titulos:
        m = REGEX_AGRUPADOR.match(t)
        t = m.group(1) if m else t
        if t.strip() and not REGEX_NOME_DO_CADERNO.match(t):
            nomes.append(" ".join(t.split()))
    nome = " ".join(nomes)
    return nome if 4 <= len(nome) <= 110 else None


REGEX_MARCA = re.compile(r"(?:^|(?<=\s))\(([A-E])\)(?=\s)")


def _abrir_alternativas(linhas):
    """Alternativas curtas lado a lado, uma por linha: "(A) 20 (B) 45 (C) 55" ou, em duas colunas, "(A) x (D) y" /
    "(B) z (E) w" / "(C) v". Só quando o resto da questão confirma: a próxima linha de alternativa continua de onde
    esta parou (senão "(B)" é citação dentro do texto)."""
    marcas = [[m.group(1) for m in REGEX_MARCA.finditer(l)] if l.startswith("(") else [] for l in linhas]
    saida, i = [], 0
    while i < len(linhas):
        letras = marcas[i]
        if letras == ["A", "D"] and marcas[i + 1:i + 3] == [["B", "E"], ["C"]]:
            colunas = [REGEX_MARCA.split(l)[1:] for l in linhas[i:i + 3]]
            partes = {letra: texto for c in colunas for letra, texto in zip(c[::2], c[1::2])}
            saida += [f"({letra}) {partes[letra].strip()}" for letra in "ABCDE"]
            i += 3
            continue
        if len(letras) > 1 and "".join(letras) in "ABCDE":
            seguinte = next((m[0] for m in marcas[i + 1:i + 12] if m), None)
            if letras[-1] == "E" or seguinte == "ABCDE"["ABCDE".index(letras[-1]) + 1]:
                partes = REGEX_MARCA.split(linhas[i])[1:]
                saida += [f"({letra}) {texto.strip()}" for letra, texto in zip(partes[::2], partes[1::2])]
                i += 1
                continue
        saida.append(linhas[i])
        i += 1
    return saida


def _segmentar(linhas, rx_num, rx_alt, primeiro=1, relaxadas=frozenset()):
    questoes, atual, letra = [], None, None
    inicio = 0
    for i, linha in enumerate(linhas):
        m = rx_num.match(linha)
        if m:
            n = int(m.group(1))
            abre = (atual is None and n == primeiro) or (
                atual is not None and n == atual.numero + 1 and (len(atual.alternativas) >= 4 or n in relaxadas))
            recomeca = atual is not None and len(questoes) == 1 and n == primeiro and not atual.alternativas
            if abre or recomeca:
                if recomeca:
                    questoes.pop()
                if atual is None or recomeca:
                    inicio = i
                atual, letra = Lida(n, [m.group(2)] if m.group(2) else []), None
                questoes.append(atual)
                continue
        if atual is None:
            continue
        a = rx_alt.match(linha)
        if a and len(atual.alternativas) < 5 and a.group(1).upper() == "ABCDE"[len(atual.alternativas)]:
            letra = a.group(1).upper()
            atual.alternativas[letra] = [a.group(2)]
        elif letra:
            atual.alternativas[letra].append(linha)
        else:
            atual.enunciado.append(linha)
    return questoes, inicio


def _alternativas_em_outro_estilo(q):
    """Uma questão digitada com "a)" numa prova em que as outras usam "(a)"."""
    for rx in ESTILOS_ALTERNATIVA.values():
        novas, _ = _segmentar(["1", *q.enunciado], ESTILOS_NUMERO["solto"], rx)
        if novas and novas[0].completa:
            q.enunciado, q.alternativas = novas[0].enunciado, novas[0].alternativas
            return


def _letra_trocada(q):
    """"(A) ... (B) ... (c) ... (D) ...": uma letra digitada em minúscula colou o resto na alternativa anterior."""
    corpo = [*q.enunciado, *(l for a, v in q.alternativas.items() for l in (f"({a}) {v[0]}", *v[1:]))]
    novas, _ = _segmentar(["1", *corpo], ESTILOS_NUMERO["solto"], re.compile(ESTILOS_ALTERNATIVA["(A)"].pattern, re.I))
    if novas and novas[0].completa and novas[0].enunciado == q.enunciado:
        q.alternativas = novas[0].alternativas


def _sem_grupo_repetido(linhas):
    """MPF: toda página abre com "- 5 -" e "GRUPO I". Repetido, é cabeçalho no meio de uma questão, não começo de seção."""
    saida, grupo = [], None
    for l in linhas:
        if REGEX_AGRUPADOR.match(l):
            if saida and REGEX_NUMERO_DA_PAGINA.match(saida[-1]):
                saida.pop()
                if l.strip() == grupo:
                    continue
            grupo = l.strip()
        saida.append(l)
    return saida


def _afirmativas_depois(q):
    """"Consideradas as afirmativas abaixo, marque: a)... d)... I - ... II - ...": as afirmativas são do enunciado."""
    if not q.alternativas or not re.search(r"(?i)\b(?:afirmativas|assertivas|proposições|itens)\s+abaixo\b", juntar(q.enunciado)):
        return
    linhas = q.alternativas[max(q.alternativas)]
    k = next((k for k, l in enumerate(linhas) if k and re.match(r"I\s*[-–)]\s", l) and FIM_DE_FRASE.search(linhas[k - 1])), None)
    if k and not any(re.match(r"I\s*[-–)]\s", l) for l in q.enunciado):
        q.enunciado, q.alternativas[max(q.alternativas)] = [*q.enunciado, *linhas[k:]], linhas[:k]


def _faixa_citada(texto):
    m = re.search(r"(?i)quest[õo]es\s+(?:de\s+n[úu]meros?\s+|de\s+)?0*(\d{1,3})\s*(?:a|à|e|até|to|-|–)\s*0*(\d{1,3})", texto)
    return (int(m.group(1)), int(m.group(2))) if m and int(m.group(1)) <= int(m.group(2)) else None


def _parece_titulo(linha):
    l = linha.strip()
    return (len(l) <= 80 and l[0].isupper() and l[-1] != "," and not FIM_DE_FRASE.search(l) and not re.match(
        r"(?i)(?:assinale|considere|analise|marque|leia|sobre|de acordo|em rela)", l))


def _separar_sobras(q):
    """O que vem depois da última alternativa (título da próxima matéria, texto-base) não é dela.
    Devolve (títulos, linhas do texto de apoio) da próxima questão."""
    if not q.alternativas:
        return [], []
    ultima = max(q.alternativas)
    linhas = q.alternativas[ultima]
    fim = next((k for k, l in enumerate(linhas) if k and REGEX_FIM.match(l)), len(linhas))
    linhas = linhas[:fim]
    # "EIXO 5" sozinho na linha: o que vem abaixo é da próxima questão, mesmo sem "Leia o texto"
    secao = next((k for k, l in enumerate(linhas) if k and (m := REGEX_AGRUPADOR.match(l)) and not m.group(1).strip()), None)
    if secao is not None:
        resto = [l for l in linhas[secao + 1:] if l.strip()]
        n = next((k for k, l in enumerate(resto) if not _titulo(l)), len(resto))
        q.alternativas[ultima] = linhas[:secao]
        titulos, _ = _separar_sobras(q)
        return [*titulos, linhas[secao], *resto[:n]], resto[n:]
    corte = next((k for k, l in enumerate(linhas) if k and REGEX_APOIO.match(l)), None)
    apoio = [] if corte is None else linhas[corte:]
    linhas = linhas if corte is None else linhas[:corte]
    while linhas and not linhas[-1].strip():
        linhas.pop()
    titulos = []
    if not _so_maiusculas(linhas[0] if linhas else ""):
        while len([l for l in linhas if l.strip()]) > 1 and (not linhas[-1].strip() or _titulo(linhas[-1])):
            l = linhas.pop()
            if l.strip():
                titulos.insert(0, l)
    # título que não está na lista de matérias ("Formação Humanística" / "Sociologia do Direito"): as outras alternativas
    # terminam em ponto, e esta tem até três linhas a mais depois do ponto final, todas com cara de título
    cheias = [k for k, l in enumerate(linhas) if l.strip()]
    outras = [juntar(v) for a, v in q.alternativas.items() if a != ultima]
    if not titulos and outras and all(FIM_DE_FRASE.search(t) for t in outras):
        n = 0
        while n < len(cheias) and _parece_titulo(linhas[cheias[-1 - n]]):
            n += 1
        if 0 < n <= 3 and n < len(cheias) and FIM_DE_FRASE.search(linhas[cheias[-1 - n]]):
            titulos = [linhas[k] for k in cheias[-n:]]
            linhas = linhas[:cheias[-n]]
    q.alternativas[ultima] = linhas
    return titulos, apoio


def _encerrar_ultima(q):
    """Depois da última alternativa da prova vem capa, redação, gabarito ou outro caderno: fica só a primeira frase
    (ou, se as alternativas desta prova não terminam em ponto, só as linhas até a primeira que destoa)."""
    if not q.alternativas:
        return
    ultima = max(q.alternativas)
    linhas = [l for l in q.alternativas[ultima] if l.strip()]
    demais = [juntar(v) for a, v in q.alternativas.items() if a != ultima]
    limite = max([len(t) for t in demais] + [80]) * 2 + 80
    pontuadas = bool(demais) and all(FIM_DE_FRASE.search(t) for t in demais)
    guardadas = []
    for l in linhas:
        if guardadas and (len(juntar(guardadas + [l])) > limite or (
                not pontuadas and (_titulo(l) or l.strip()[0].isupper() or "[[IMG" in l))):
            break
        guardadas.append(l)
        if pontuadas and FIM_DE_FRASE.search(l):
            break
    q.alternativas[ultima] = guardadas


REGEX_CAPA = re.compile(r"(?i)folha de respostas?|caderno|candidat|fiscal|cart[ãa]o")
REGEX_TITULO_CAPA = re.compile(r"(?i)\d|orienta|instru|prova|cargo|caderno|crit[ée]rio|vers[ãa]o|tipo|juiz|promotor|analista|t[ée]cnico")


def _apoio_da_questao(q, textos):
    """Textos-base que valem para a questão: os da faixa anunciada; o anunciado logo antes dela; e o último ainda em
    vigor, se o enunciado fala em "texto" ("Texto 2": só o que tem esse rótulo)."""
    corpo = " ".join([*q.enunciado, *(l for v in q.alternativas.values() for l in v)])
    rotulos = {r.lower() for r in re.findall(r"(?i)\btextos?\s+(\d+|[IVX]+)\b", corpo)}
    usados = []
    for t, de, ate in textos:
        m = re.match(r"(?i)texto\s+(\d+|[IVX]+)\b", t)
        if rotulos and m:
            vale = m.group(1).lower() in rotulos
        elif ate:
            vale = de <= q.numero <= ate
        else:
            vale = q.numero == de or (t == textos[-1][0] and re.search(r"(?i)\btext[oe]?\b", corpo) is not None)
        if vale:
            usados.append(t)
    return "\n\n".join(usados[-2:]) or None


def ler_questoes(linhas, primeiro=1):
    """[Lida] do caderno, no estilo de numeração que rende mais questões completas."""
    linhas = _abrir_alternativas(_sem_grupo_repetido(linhas))
    melhor, nota_melhor = ([], 0), (-1, 0)
    for rx_num in ESTILOS_NUMERO.values():
        for rx_alt in ESTILOS_ALTERNATIVA.values():
            relaxadas = set()
            qs, ini = _segmentar(linhas, rx_num, rx_alt, primeiro)
            for _ in range(8):      # questão cujas alternativas são imagem trava a sequência: solta só aquele número
                if not qs:
                    break
                tentativa = relaxadas | {qs[-1].numero + 1}
                novas, ini2 = _segmentar(linhas, rx_num, rx_alt, primeiro, tentativa)
                if len(novas) < len(qs) + 3:
                    break
                qs, ini, relaxadas = novas, ini2, tentativa
            nota = (sum(q.completa for q in qs), -len(qs))
            if nota > nota_melhor:
                melhor, nota_melhor = (qs, ini), nota
    qs, ini = melhor
    if not qs:
        return []
    for q in qs:
        if not q.alternativas:
            _alternativas_em_outro_estilo(q)
        elif not q.completa:
            _letra_trocada(q)
        _afirmativas_depois(q)
    quatro = sum(len(q.alternativas) == 4 for q in qs) > len(qs) / 2
    for q in qs:        # "(E)" impresso por engano, sem texto, numa prova de quatro alternativas
        if quatro and len(q.alternativas) == 5 and not juntar(q.alternativas["E"]):
            del q.alternativas["E"]
    antes = linhas[max(0, ini - 150):ini]
    corte = next((k for k, l in enumerate(antes) if REGEX_APOIO.match(l)), None)
    apoio = antes[corte:] if corte is not None else []
    if REGEX_CAPA.search(" ".join(apoio)):          # instruções da capa, não texto-base
        corte, apoio = None, []
    titulos = [l for l in antes[:corte] if l.strip()][-1:]
    if not titulos or not _titulo(titulos[0]) or REGEX_TITULO_CAPA.search(titulos[0]):
        titulos = []
    materia, textos = _nome_da_materia(titulos), []         # textos = [(texto, de, até | None)]
    for q in qs:
        if titulos:
            materia = _nome_da_materia(titulos) or materia
            textos = [t for t in textos if t[2] and t[2] >= q.numero]
        if apoio:
            t = juntar(apoio)
            faixa = _faixa_citada(t[:400])
            textos.append((t, *(faixa or (q.numero, None))))
        q.disciplina = materia
        titulos, apoio = _separar_sobras(q)
        if q is qs[-1]:
            _encerrar_ultima(q)
        q.apoio = _apoio_da_questao(q, textos)
    return qs


REGEX_ITEM = re.compile(r"^\s*0*(\d{1,3})\s+(\S.*)$")                 # "03 É constitucional lei estadual que..."
REGEX_ITEM_PARENTESES = re.compile(r"^\s*\(\s*\)\s*(\S.*)$")          # "( ) É constitucional...", debaixo de "3ª QUESTÃO:"
REGEX_QUESTAO_ORDINAL = re.compile(r"(?i)^\s*0*(\d{1,3})\s*[ªa]\s*quest[ãa]o\s*:?\s*$")
REGEX_COMANDO_CE = re.compile(r"(?i)\b(?:julgue|avalie|analise|assinale)\b")
FOLGA_DO_RECUO = 4      # pontos


def ler_itens(linhas):
    """[Lida] de um caderno de certo/errado (ou verdadeiro/falso), com o comando de cada item em `apoio`.

    O item começa no número (ou no "( )") e as outras linhas dele têm recuo; linha que volta à margem é título de matéria,
    texto-base ou o comando dos próximos itens. Item cortado no meio, ou "3ª QUESTÃO" fora de ordem, é erro de leitura:
    para tudo, em vez de dar a resposta de um item a outro."""
    parenteses = sum(REGEX_ITEM_PARENTESES.match(l) is not None for l in linhas) >= 20
    itens, soltas, materia, comando, ate = [], [], None, None, None

    def fechar():
        """Lê os títulos e o comando acumulados desde o item anterior."""
        nonlocal materia, comando, ate
        numero = len(itens) + 1
        titulos = [l for l in soltas if _so_maiusculas(l)]
        corpo = [l for l in soltas if not _so_maiusculas(l)]
        if not itens:           # antes do 1º item vem a capa
            titulos = [t for t in titulos[-1:] if not REGEX_TITULO_CAPA.search(t)]
            k = max((k for k, l in enumerate(corpo) if REGEX_COMANDO_CE.search(l) or _faixa_citada(l)), default=None)
            while k and not FIM_DE_FRASE.search(corpo[k - 1]):
                k -= 1
            corpo = [] if k is None or REGEX_CAPA.search(" ".join(corpo[k:])) else corpo[k:]
        nome = _nome_da_materia(titulos)
        if nome:
            materia, comando, ate = nome, None, None
        texto = juntar(corpo)
        if texto:
            if itens and (texto[0].islower() or not FIM_DE_FRASE.search(juntar(itens[-1].enunciado))):
                raise ValueError(f"não entendi o texto entre os itens {numero - 1} e {numero}: {texto[:80]!r}")
            faixa = _faixa_citada(texto[:400])
            um_so = re.search(r"(?i)\b(?:julgue|avalie|analise)\s+o\s+(?:próximo\s+)?item\b", texto)
            comando, ate = texto, faixa[1] if faixa and faixa[0] == numero else numero if um_so else None
        elif ate and numero > ate:
            comando = ate = None

    margem, recuo = 0, None
    for l in linhas:
        if "[[IMG" in l or not l.strip():       # emblema e enfeite; figura de item, quem cadastra a prova vê e deixa a prova fora
            continue
        x = getattr(l, "x", None)
        na_margem = not itens or x is None or x <= margem + FOLGA_DO_RECUO
        if parenteses:
            ordinal = REGEX_QUESTAO_ORDINAL.match(l)
            if ordinal:
                if int(ordinal[1]) != len(itens) + 1:
                    raise ValueError(f"{l.strip()!r} veio depois do item {len(itens)}")
                continue
            m = REGEX_ITEM_PARENTESES.match(l)
        else:
            m = REGEX_ITEM.match(l)
            if m and (int(m[1]) != len(itens) + 1 or not na_margem):
                m = None
        if m:
            fechar()
            soltas = []
            itens.append(Lida(len(itens) + 1, [m[m.lastindex]], {}, materia, comando))
            margem = x or 0
        elif not itens or soltas:
            soltas.append(l)
        elif parenteses and re.match(r"\([a-z]\)\s", l):       # "(a) Sempre me disseram..." logo abaixo: exemplo do próprio item
            itens[-1].enunciado.append(l)
        elif na_margem or re.search(r"[.?!”]$", itens[-1].enunciado[-1]) and (         # título centrado, parágrafo de texto-base
                _so_maiusculas(l) or recuo and x > recuo + 1.5 * FOLGA_DO_RECUO):
            soltas.append(l)
        else:
            recuo = x           # muda um pouco quando o número do item ganha um algarismo
            itens[-1].enunciado.append(l)
    return itens


def recortar(linhas, apos=(), ate=None):
    """Trecho de um PDF que reúne várias provas: depois dos títulos `apos` (em sequência) e antes de `ate`."""
    ini = 0
    for a in apos or ():
        alvo = _normal(a)
        ini = next((k + 1 for k in range(ini, len(linhas)) if alvo in _normal(linhas[k])), None)
        if ini is None:
            raise ValueError(f"não achei no PDF o título {a!r}")
    fim = len(linhas)
    if ate:
        fim = next((k for k in range(ini, len(linhas)) if _normal(ate) in _normal(linhas[k])), None)
        if fim is None:
            raise ValueError(f"não achei no PDF o título {ate!r}")
    return linhas[ini:fim]


# --------------------------------------------------------------------------------------------- gabarito ---
ANULADAS = {"X", "N", "*", "#", "ANULADA", "ANULADO", "NULA", "ANUL", "Anulada", "Nula"}
REGEX_FICHA = re.compile(r"\d+|[^\W\d_]+|[*#]")


def _sem_acento(t):
    # preserva o comprimento: as posições achadas aqui valem no texto original
    return "".join((unicodedata.normalize("NFD", c)[0]) for c in t)


def _normal(t):
    return " ".join(_sem_acento(t).lower().split())


def posicao_apos(texto, ancoras):
    """Posição logo depois das âncoras, procuradas em sequência (sem acento nem caixa); None se faltar uma."""
    base, pos = _sem_acento(texto).lower(), 0
    for a in ancoras or ():
        padrao = r"\s+".join(re.escape(p) for p in _sem_acento(a).lower().split())
        m = re.compile(padrao).search(base, pos)
        if not m:
            return None
        pos = m.end()
    return pos


def secoes_de_respostas(texto):
    """[(posição, {número: GabaritoItem})] de cada tabela do texto, em qualquer arranjo: "1 A 2 B", "01 - C",
    "1 C 41 ANULADA 2 D 42 A" (colunas) ou os números em bloco e as letras depois. Cada letra responde ao número
    pendente mais antigo; uma tabela começa no 1 e termina no 1 seguinte."""
    fichas = [(m.start(), m.group(0)) for m in REGEX_FICHA.finditer(texto)]

    def marca(t):
        return t in "ABCDE" and len(t) == 1 or t in ANULADAS

    inicios = [k for k, (_, t) in enumerate(fichas[:-1]) if t.isdecimal() and int(t) == 1
               and (marca(fichas[k + 1][1]) or fichas[k + 1][1].lstrip("0") == "2")]
    secoes = []
    for k, ini in enumerate(inicios):
        fim = inicios[k + 1] if k + 1 < len(inicios) else len(fichas)
        respostas, pendentes = {}, []
        for _, t in fichas[ini:fim]:
            if t.isdecimal():
                n = int(t)
                if 1 <= n <= MAX_QUESTAO and n not in respostas and n not in pendentes:
                    pendentes.append(n)
            elif marca(t):
                if pendentes:
                    respostas[pendentes.pop(0)] = (GabaritoItem(None, "anulada") if t in ANULADAS else GabaritoItem(t))
            elif len(t) >= 3:
                pendentes = []
        n = 0
        while n + 1 in respostas:
            n += 1
        if n >= 5:
            secoes.append((fichas[ini][0], {i: respostas[i] for i in range(1, n + 1)}))
    return secoes


def ler_respostas(texto, ancoras=None, tipo=None, n=None):
    """(respostas, motivo). Com âncoras, a primeira tabela depois delas; sem âncoras, a única tabela do tamanho certo
    ou a do tipo/versão pedido. Com mais de uma possível, não escolhe: devolve ({}, motivo)."""
    secoes = secoes_de_respostas(texto)
    if isinstance(ancoras, str):        # um título solto viraria uma âncora por letra e cairia na tabela errada, calado
        ancoras = [ancoras]
    if ancoras:
        pos = posicao_apos(texto, ancoras)
        if pos is None:
            return {}, f"não achei no gabarito a seção {' > '.join(ancoras)!r}"
        depois = [r for p, r in secoes if p >= pos]
        return (depois[0], "") if depois else ({}, "nenhuma tabela de respostas depois da seção indicada")
    if n:
        secoes = [(p, {i: r[i] for i in r if i <= n}) for p, r in secoes if len(r) >= n]
    if len(secoes) > 1 and tipo:
        rx = re.compile(rf"(?i)(?:tipo|vers[ãa]o|prova|caderno)\s*[:\-–]?\s*0*{re.escape(str(tipo))}\b(?!.*(?:tipo|vers[ãa]o)\s*\d)", re.S)
        anterior, do_tipo = 0, []
        for p, r in secoes:
            if rx.search(texto[max(anterior, p - 160):p]):
                do_tipo.append((p, r))
            anterior = p
        secoes = do_tipo or secoes
    distintas = []
    for _, r in secoes:
        if r not in distintas:
            distintas.append(r)
    if len(distintas) == 1:
        return distintas[0], ""
    if not distintas:
        return {}, "nenhuma tabela de respostas legível no gabarito"
    return {}, f"o gabarito tem {len(distintas)} tabelas diferentes: indique a seção (o título acima da tabela certa)"
