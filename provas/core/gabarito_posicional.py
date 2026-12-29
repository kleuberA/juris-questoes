"""Segunda leitura do gabarito, independente da primeira: pela POSIÇÃO das palavras no PDF.

Os leitores das bancas (bancas/*.py) leem o texto corrido e escolhem a seção do cargo. Se um deles pular uma casa ou juntar
duas colunas, o erro sai coerente e nenhuma regra dele mesmo o percebe. Aqui não há seção nem cargo: cada marca (A-E, C/E,
anulada) é casada com o número que está logo acima dela ou à sua esquerda, e os pares viram trechos de números seguidos.

`conferir` pergunta: as respostas guardadas para o caderno estão escritas assim no PDF? Uma resposta só é confirmada se faz
parte de um trecho que bate por inteiro. Um trecho de outro cargo bater por acaso é improvável: 1 em 3.125 com cinco
questões de múltipla escolha, 1 em 1.024 com dez itens de certo ou errado.
"""
import re
from bisect import bisect_right
from collections import defaultdict

NUMERO = re.compile(r"0*(\d{1,3})[ºª.):]?[-–]?")          # "11", "11.", "11-"
JUNTOS = re.compile(r"0*(\d{1,3})[.)\-–:]+([A-E]|\*|ANULADA)(\*{0,2})", re.I)     # "01-A", "13.B"
MARCA = re.compile(r"\*?([A-E])\*{0,2}|(\*{1,2}|#|[XN]|anulad[ao]s?|nula)", re.I)
VERDADEIRO_FALSO = re.compile(r"([VF])\d?")      # página com tabela de V e F (MPSC 2019): são o C e o E; "V1" chama uma nota
TRACO = re.compile(r"[-–—:.|]+")
ANULADA = "*"
MIN_TRECHO, MIN_TRECHO_CE = 5, 10


def _marca(t):
    m = MARCA.fullmatch(t)
    if not m or (len(t) == 1 and t.islower()):
        return None
    return m.group(1).upper() if m.group(1) else ANULADA


def _pares_da_pagina(palavras):
    """[(número, marca, x, y)] em cada arranjo: número acima da marca, à esquerda, e uma lista por coluna alinhada."""
    nums, marcas, juntos, linhas = [], [], [], defaultdict(list)
    for x0, y0, x1, y1, t in palavras:
        t = t.strip()
        linhas[round((y0 + y1) / 6)].append((x0, y0, x1, y1, t))
        if m := NUMERO.fullmatch(t):
            nums.append((x0, y0, x1, y1, int(m.group(1))))
        elif m := JUNTOS.fullmatch(t):
            juntos.append((int(m.group(1)), _marca(m.group(2)) or ANULADA, x0, (y0 + y1) / 2))
        if (m := _marca(t)) is not None:
            marcas.append((x0, y0, x1, y1, m))
    acima, esquerda, pela_margem = [], list(juntos), []
    por_faixa = defaultdict(list)
    for n in nums:
        por_faixa[int((n[0] + n[2]) / 2) // 20].append(n)
    for x0, y0, x1, y1, m in marcas:
        cx, cy, alt = (x0 + x1) / 2, (y0 + y1) / 2, y1 - y0
        cands = [n for f in (-1, 0, 1) for n in por_faixa[int(cx) // 20 + f]
                 if n[3] <= y0 + alt / 2 and y0 - n[3] < alt * 2.5 and abs((n[0] + n[2]) / 2 - cx) < max(6, n[2] - n[0])]
        if cands:
            acima.append((max(cands, key=lambda n: n[3])[4], m, cx, cy))
        chave = round((y0 + y1) / 6)
        antes = [w for k in (chave - 1, chave, chave + 1) for w in linhas.get(k, ())
                 if w[2] <= x0 + 1 and abs((w[1] + w[3]) / 2 - cy) < alt * 0.4 and not TRACO.fullmatch(w[4])]
        if antes and (n := NUMERO.fullmatch(max(antes, key=lambda w: w[2])[4])):
            esquerda.append((int(n.group(1)), m, cx, cy))
            pela_margem.append((int(n.group(1)), m, x0, cy))       # "Anulada" é mais larga que "B": só a margem as alinha
    # colunas de verdade: margens a menos de 3 pontos umas das outras são a mesma (a grade fixa de `_trechos` partia a coluna)
    colunas, anterior = {}, None
    for x in sorted({p[2] for p in pela_margem}):
        colunas[x] = colunas[anterior] if anterior is not None and x - anterior < 3 else colunas.get(anterior, -1) + 1
        anterior = x
    # cada coluna é um arranjo à parte: com várias provas na página, o fim da 1ª coluna de uma emendava no começo da 2ª
    # coluna de outra (CNU 2024: 1-10 do bloco 2 com 11-20 do bloco 1)
    por_coluna = defaultdict(list)
    for n, m, x, y in pela_margem:
        por_coluna[colunas[x]].append((n, m, 0, y))
    return acima, esquerda, *por_coluna.values()


def _trechos(pares):
    """Números seguidos (n, n+1, n+2...) lendo linha a linha e também coluna a coluna."""
    saida = []
    for ordem in (lambda p: (round(p[3] / 3), p[2]), lambda p: (round(p[2] / 8), p[3])):
        atual = {}
        anterior = None
        for n, m, *_ in sorted(pares, key=ordem):
            if anterior is None or n != anterior + 1:
                if len(atual) > 1:
                    saida.append(atual)
                atual = {}
            atual[n] = m
            anterior = n
        if len(atual) > 1:
            saida.append(atual)
    return saida


# Provas que já trazem a resposta impressa em cada questão (Cebraspe): não há tabela nenhuma para ler pela posição
NO_ITEM = re.compile(r"(?<!\S)(\d{1,3}) (?:[A-Z]\d{5,} [-–] (?:ALTERADO PARA )?(CORRETO|ERRADO|ANULADO)\b(?: [-–] (ANULADO))?"
                     r"|(?:ALTERADO PARA )?(CORRETO|ERRADO)(?: [-–] (ANULADO))? \|)")          # AGSUS 2026, sem o código do item
ITEM_ROTULADO = re.compile(r"(?<!\S)ITEM (\d{1,3}) GABARITO: (CERTO|ERRADO|ANULADO)\b")      # AGSUS 2025
CABECALHO_QUESTAO = re.compile(r"(?<!\S)(?:QUEST[ÃA]O|Quest[ãa]o) (\d{1,3})(?!\S)")
ABRE_JUSTIFICATIVAS = re.compile(r"(?<!\S)(?:\|\|)?JUSTIFICATIVAS(?:\|\|)?(?!\S)")
LETRA_JUSTIFICADA = re.compile(r"\|\|([A-E])\|\||(?:(?<=JUSTIFICATIVAS )|(?<=\*/)|(?<=\*/ ))([A-E]) ?[-–]")
VEREDITO = re.compile(r"(?i)(?<![^\W\d_])(?:(incorret|errad)|corret|cert)[oa](?![^\W\d_])")
JUSTIFICATIVA_CE = re.compile(r"(?<!\S)JUSTIFICATIVA ?[-–:] ?(?i:(cert|corret)[oa]|(errad|incorret)[oa]|anulad[oa])")


def _respostas_no_texto(texto):
    """[(número, marca)] das respostas impressas junto de cada questão, na ordem em que o PDF foi gravado."""
    itens = [(int(n), ANULADA if a or b or r == "ANULADO" else (r or s)[0]) for n, r, a, s, b in NO_ITEM.findall(texto)] \
        or [(int(n), ANULADA if r == "ANULADO" else r[0]) for n, r in ITEM_ROTULADO.findall(texto)]
    if itens:
        return itens
    cabecalhos = [(m.start(), m.end(), int(m.group(1))) for m in CABECALHO_QUESTAO.finditer(texto)]
    anterior, blocos = -1, list(ABRE_JUSTIFICATIVAS.finditer(texto))
    limites = sorted([c[0] for c in cabecalhos] + [j.start() for j in blocos] + [len(texto)])
    for j in blocos:
        antes = [c for c in cabecalhos if anterior < c[0] < j.start()]
        anterior = j.start()
        if not antes:
            continue
        corpo = texto[j.start():limites[bisect_right(limites, j.start())]]
        letras = list(LETRA_JUSTIFICADA.finditer(corpo))
        certas, julgadas = [], []
        for a, b in zip(letras, [*letras[1:], None]):
            v = VEREDITO.search(corpo, a.end(), b.start() if b else len(corpo))
            if v:
                julgadas.append(a.group(1) or a.group(2))
                if not v.group(1):
                    certas.append(julgadas[-1])
        if len(certas) == 1 and len(julgadas) == len(letras) >= 4 and julgadas == list("ABCDE")[:len(julgadas)]:
            itens.append((antes[-1][2], certas[0]))
    if itens:
        return itens
    fim, ultimo = 0, None
    for j in JUSTIFICATIVA_CE.finditer(texto):      # o número do item está entre a justificativa anterior e esta
        numeros = [int(x) for x in re.findall(r"(?<!\S)(\d{1,3})(?!\S)", texto[fim:j.start()])]
        ultimo = ultimo + 1 if ultimo and ultimo + 1 in numeros else (numeros[-1] if numeros and ultimo is None else None)
        if ultimo:
            itens.append((ultimo, "C" if j.group(1) else "E" if j.group(2) else ANULADA))
        fim = j.end()
    return itens


def _janelas(itens):
    """Trechos curtos (o mínimo para confirmar) e o inteiro: ao lado da própria questão, uma casa errada não desalinha as
    outras, e só as janelas que passam por ela deixam de bater."""
    if len({n for n, _ in itens}) != len(itens):
        return []           # número repetido: não dá para saber qual é o certo
    saida = [dict(itens)]
    for tamanho in (MIN_TRECHO, MIN_TRECHO_CE):
        saida += [dict(itens[i:i + tamanho]) for i in range(len(itens) - tamanho + 1)]
    return saida


def _emendar(antes, depois):
    """Coluna partida pela página: 1-32 no pé de uma e 33-40 no alto da outra. Só quando uma única coluna para em 32 e uma
    única começa em 33."""
    def unica(trechos, ponta):
        por_ponta = defaultdict(list)
        for t in trechos:
            por_ponta[ponta(t)].append(t)
        maiores = {n: max(ts, key=len) for n, ts in por_ponta.items()}
        return {n: t for n, t in maiores.items() if all(x.items() <= t.items() for x in por_ponta[n])}
    fins, comecos = unica(antes, max), unica(depois, min)
    return [{**fins[n], **comecos[n + 1]} for n in fins if n + 1 in comecos]


def ler_trechos(pdf):
    """Todos os trechos de respostas do PDF: [{número: letra ou '*'}]."""
    import pymupdf
    saida, corrido, anteriores = [], [], []
    with pymupdf.open(str(pdf)) as d:
        for pagina in d:
            palavras = [w[:5] for w in pagina.get_text("words")]
            vf = [VERDADEIRO_FALSO.fullmatch(w[4]) for w in palavras]
            e_vf = min(sum(m is not None and m[1] == v for m in vf) for v in "VF") >= MIN_TRECHO_CE
            if e_vf:
                palavras = [(*w[:4], "C" if m[1] == "V" else "E") if m else w for w, m in zip(palavras, vf)]
            da_pagina = [t for pares in _pares_da_pagina(palavras) for t in _trechos(pares)]
            saida += da_pagina
            if e_vf:
                saida += _emendar(anteriores, da_pagina)
            anteriores = da_pagina if e_vf else []
            corrido += [w[4] for w in pagina.get_text("words", sort=False)]
    itens = _respostas_no_texto(" ".join(corrido))
    return saida + _janelas(itens) if len(itens) >= MIN_TRECHO else saida


def conferir(guardadas, trechos):
    """`guardadas`: {número: (marca, certo_errado)}, com a marca como o PDF a escreve ('*' = anulada).
    Devolve (confirmadas, divergentes, sem_leitura): dois conjuntos de números e um dicionário {número: marca do PDF}
    das questões em que o trecho mais parecido (só uma ou duas diferenças) diz outra coisa.

    Questão guardada como anulada aceita qualquer letra do PDF: a anulação pode ter saído em ato à parte, e quem está
    anulada não ensina resposta nenhuma. O contrário (letra guardada, anulada no PDF) é divergência."""
    certas, quase = {}, {}      # número -> tamanho do maior trecho que confirma; número -> (tamanho, marca) que contesta
    for t in trechos:
        comuns = [n for n in t if n in guardadas]
        com_letra = [n for n in comuns if guardadas[n][0] != ANULADA]
        minimo = MIN_TRECHO_CE if comuns and all(guardadas[n][1] for n in comuns) else MIN_TRECHO
        if len(comuns) < min(minimo, len(guardadas)):
            continue
        erradas = [n for n in com_letra if t[n] != guardadas[n][0]]
        if not erradas:
            for n in comuns:
                certas[n] = max(certas.get(n, 0), len(com_letra))
        elif len(erradas) <= 2 and len(com_letra) >= 2 * minimo:
            for n in erradas:
                quase[n] = max(quase.get(n, (0, "")), (len(com_letra), t[n]))
    # trecho curto que bate por acaso não vence um comprido que discorda numa casa
    divergentes = {n: m for n, (tam, m) in quase.items() if tam > certas.get(n, 0)}
    confirmadas = set(certas) - set(divergentes)
    return confirmadas, divergentes, set(guardadas) - confirmadas - set(divergentes)
