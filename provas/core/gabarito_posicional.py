"""Segunda leitura do gabarito, independente da primeira: pela POSIÇÃO das palavras no PDF.

Os leitores das bancas (bancas/*.py) leem o texto corrido e escolhem a seção do cargo. Se um deles pular uma casa ou juntar
duas colunas, o erro sai coerente e nenhuma regra dele mesmo o percebe. Aqui não há seção nem cargo: cada marca (A-E, C/E,
anulada) é casada com o número que está logo acima dela ou à sua esquerda, e os pares viram trechos de números seguidos.

`conferir` pergunta: as respostas guardadas para o caderno estão escritas assim no PDF? Uma resposta só é confirmada se faz
parte de um trecho que bate por inteiro. Um trecho de outro cargo bater por acaso é improvável: 1 em 3.125 com cinco
questões de múltipla escolha, 1 em 1.024 com dez itens de certo ou errado.
"""
import re
from collections import defaultdict

NUMERO = re.compile(r"0*(\d{1,3})[ºª.):]?")
JUNTOS = re.compile(r"0*(\d{1,3})[.)\-–:]+([A-E]|\*|ANULADA)(\*{0,2})", re.I)     # "01-A", "13.B"
MARCA = re.compile(r"\*?([A-E])\*{0,2}|(\*{1,2}|#|[XN]|anulad[ao]s?|nula)", re.I)
TRACO = re.compile(r"[-–—:.|]+")
ANULADA = "*"
MIN_TRECHO, MIN_TRECHO_CE = 5, 10


def _marca(t):
    m = MARCA.fullmatch(t)
    if not m or (len(t) == 1 and t.islower()):
        return None
    return m.group(1).upper() if m.group(1) else ANULADA


def _pares_da_pagina(palavras):
    """[(número, marca, x, y)] nos dois arranjos: número acima da marca e número à esquerda."""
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
    acima, esquerda = [], list(juntos)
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
    return acima, esquerda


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


def ler_trechos(pdf):
    """Todos os trechos de respostas do PDF: [{número: letra ou '*'}]."""
    import pymupdf
    saida = []
    with pymupdf.open(str(pdf)) as d:
        for pagina in d:
            for pares in _pares_da_pagina([w[:5] for w in pagina.get_text("words")]):
                saida += _trechos(pares)
    return saida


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
