"""Quase-duplicatas: a mesma questão lida com pequenas diferenças de extração.

Duas leituras são a mesma questão quando os textos normalizados são ≥ LIMIAR parecidos
E têm exatamente os mesmos números (para não fundir "R$ 100" com "R$ 200").
"""
import re
from difflib import SequenceMatcher

from .normalize import normalizar

LIMIAR = 0.95
JACCARD_MIN = 0.8
MAX_COMPARACOES = 3


def texto_norm(enunciado, apoio, alternativas):
    valores = alternativas.values() if isinstance(alternativas, dict) else alternativas
    partes = [normalizar(enunciado), normalizar(apoio), *sorted(normalizar(a) for a in valores)]
    return " ".join(p for p in partes if p)


def numeros(texto):
    return sorted(re.findall(r"\d+", texto))


def parecidas(a, b):
    if not a or not b or not 0.8 <= len(a) / len(b) <= 1.25 or numeros(a) != numeros(b):
        return False
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= LIMIAR


def candidatas_ranqueadas(texto, candidatos):
    """Ids de candidatas ({id: (texto_norm, conjunto_de_palavras)}) mais parecidas por
    sobreposição de palavras. É só um pré-filtro barato; quem decide é `mesma_questao`."""
    palavras = set(texto.split())
    ranque = []
    for cid, (_, ps) in candidatos.items():
        uniao = len(palavras | ps)
        if uniao and len(palavras & ps) / uniao >= JACCARD_MIN:
            ranque.append((len(palavras & ps) / uniao, cid))
    return [cid for _, cid in sorted(ranque, reverse=True)[:MAX_COMPARACOES]]


def mesma_questao(enunciado, apoio, novas, guardado_enunciado, guardado_apoio, guardadas):
    """Mesma questão se o enunciado (+apoio) é ≥ LIMIAR parecido, com os mesmos números, e as
    alternativas se alinham. Devolve o mapa {letra: ordem} ou None.
    Compara o enunciado à parte porque uma alternativa que falhou na leitura (vazia) derruba
    a similaridade do texto inteiro sem que a questão seja outra."""
    a = " ".join(p for p in (normalizar(enunciado), normalizar(apoio)) if p)
    b = " ".join(p for p in (normalizar(guardado_enunciado), normalizar(guardado_apoio)) if p)
    if not parecidas(a, b):
        return None
    return mapear_alternativas(novas, guardadas)


def mapear_alternativas(novas, guardadas):
    """{letra: ordem} casando as alternativas lidas (dict letra->texto) com as guardadas
    (lista por ordem). None se não for possível alinhar com segurança."""
    if len(novas) != len(guardadas):
        return None
    letras = sorted(novas)
    n_novas = {l: normalizar(novas[l]) for l in letras}
    n_guard = [normalizar(t) for t in guardadas]
    mapa, usadas = {}, set()
    # textos idênticos primeiro (semelhança 1, sempre no topo da ordem): quase todas as alternativas acabam aqui, e a
    # comparação letra a letra, que tomava mais da metade do tempo de gravação, fica só para o resto
    for l, o in sorted(((l, o) for l in letras for o, g in enumerate(n_guard) if g and n_novas[l] == g), reverse=True):
        if l not in mapa and o not in usadas:
            mapa[l] = o
            usadas.add(o)
    pares = sorted(((SequenceMatcher(None, n_novas[l], g, autojunk=False).ratio(), l, o)
                    for l in letras if l not in mapa for o, g in enumerate(n_guard)
                    if o not in usadas and n_novas[l] and g and numeros(n_novas[l]) == numeros(g)),
                   reverse=True)
    for score, l, o in pares:
        if l not in mapa and o not in usadas and score >= 0.7:
            mapa[l] = o
            usadas.add(o)
    restantes_l = [l for l in letras if l not in mapa]
    restantes_o = [o for o in range(len(guardadas)) if o not in usadas]
    # o que sobra só pode ser par em que um dos lados está vazio (leitura falhou)
    if len(restantes_l) != len(restantes_o):
        return None
    for l, o in zip(restantes_l, restantes_o):
        if n_novas[l] and n_guard[o]:
            return None             # duas alternativas com texto que não se parecem: não adivinhar
        mapa[l] = o
    return mapa


def defeitos(enunciado, alternativas):
    """Quantos problemas de extração a leitura tem (menos é melhor)."""
    valores = list(alternativas.values()) if isinstance(alternativas, dict) else list(alternativas)
    from .models import alternativas_validas
    return (sum(1 for a in valores if not a.strip()) + (0 if alternativas_validas(alternativas) else 1)
            + (0 if enunciado.strip() else 1))
