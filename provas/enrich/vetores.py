"""Índice invertido em blocos de números (numpy): a mesma conta que era feita palavra por palavra em Python.

As etapas de lei e de artigo comparam cada questão com dezenas de milhares de textos. Somar as notas num laço de Python
levava dezenas de minutos no banco completo. Aqui a lista de cada palavra é um bloco contíguo e `somar` junta tudo de uma vez. A ordem das
somas é a mesma, em precisão dupla: o resultado é idêntico, bit a bit (tests/test_vetores.py).
"""
import heapq
import math

import numpy as np


class Postos:
    """palavra -> [(documento, peso)], para somar as notas de uma consulta em todos os documentos."""

    def __init__(self, listas, n):
        self.n = n
        self.onde, self.ini = {}, [0]
        ids, pesos = [], []
        for w, lista in listas.items():
            self.onde[w] = len(self.onde)
            for i, x in lista:
                ids.append(i)
                pesos.append(x)
            self.ini.append(len(ids))
        self.ini = np.array(self.ini, dtype=np.int64)
        self.ids = np.array(ids, dtype=np.int32)
        self.pesos = np.array(pesos, dtype=np.float64)

    def somar(self, ws, fatores=None):
        """Vetor de notas (uma por documento), ou None se nenhuma palavra existe. `fatores`: peso de cada palavra."""
        ids, pesos = [], []
        for j, w in enumerate(ws):
            k = self.onde.get(w)
            if k is not None:
                a, b = self.ini[k], self.ini[k + 1]
                ids.append(self.ids[a:b])
                pesos.append(self.pesos[a:b] if fatores is None else self.pesos[a:b] * fatores[j])
        if not ids:
            return None
        return np.bincount(np.concatenate(ids), weights=np.concatenate(pesos), minlength=self.n)

    def presenca(self, ws):
        """Tabela palavra x documento: a palavra está nele?"""
        tem = np.zeros((len(ws), self.n), dtype=bool)
        for j, w in enumerate(ws):
            k = self.onde.get(w)
            if k is not None:
                tem[j, self.ids[self.ini[k]:self.ini[k + 1]]] = True
        return tem


class Trechos:
    """Em que trechos (dispositivos de uma lei) aparece cada trinca de palavras: dois blocos de números, em vez de um
    dicionário de conjuntos de textos, que com 640 leis passava de 1 GB em cada processo."""

    def __init__(self, chaves, trechos, n):
        """`chaves[i]` (trinca em número, ver `Vocabulario`) aparece no trecho `trechos[i]`; são `n` trechos."""
        chaves = np.array(chaves, dtype=np.int64)
        ordem = np.argsort(chaves, kind="stable")
        self.chaves, self.trechos, self.n = chaves[ordem], np.array(trechos, dtype=np.int32)[ordem], n

    def contar(self, chaves, minimo=1):
        """[(trecho, quantas das `chaves` ele tem)] dos que têm ao menos `minimo`, na ordem dos trechos."""
        ini, fim = np.searchsorted(self.chaves, chaves, "left"), np.searchsorted(self.chaves, chaves, "right")
        partes = [self.trechos[a:b] for a, b in zip(ini.tolist(), fim.tolist()) if a < b]
        if not partes:
            return []
        achados, vezes = np.unique(np.concatenate(partes), return_counts=True)
        return [(k, v) for k, v in zip(achados.tolist(), vezes.tolist()) if v >= minimo]


class Vocabulario:
    """Palavra -> número (e o mesmo texto para a palavra repetida: na memória e no envio aos outros processos)."""

    BITS = 21                   # 3 palavras num inteiro de 64 bits: até 2 milhões de palavras diferentes, sem colisão

    def __init__(self):
        self.numero, self.palavras = {}, []

    def aprender(self, ws):
        """As mesmas palavras, cada uma como o texto já guardado, e os números delas."""
        saida, nums = [], []
        for w in ws:
            k = self.numero.get(w)
            if k is None:
                k = self.numero[w] = len(self.palavras)
                self.palavras.append(w)
                if k >> self.BITS:
                    raise OverflowError("palavras demais para o índice de trincas")
            saida.append(self.palavras[k])
            nums.append(k)
        return saida, nums

    def chave(self, a, b, c):
        return a << 2 * self.BITS | b << self.BITS | c

    def chaves(self, trincas):
        """Números das trincas de palavras conhecidas (a que tem palavra nova não está em lei nenhuma)."""
        g = self.numero.get
        nums = ((g(a), g(b), g(c)) for a, b, c in trincas)
        return np.array(sorted(self.chave(*t) for t in nums if None not in t), dtype=np.int64)


class Vetor(dict):
    """Vetor de um exemplo da base: sabe de qual questão é."""
    __slots__ = ("de",)


class Vetores:
    """questão -> {termo: peso}, guardado em blocos de números e montado quando se pede."""

    def __init__(self, itens):
        self.posicao, self.termos, numero = {}, [], {}
        ids, pesos, self.ini = [], [], [0]
        for q, v in itens:
            self.posicao[q] = len(self.posicao)
            for w, x in v.items():
                k = numero.get(w)
                if k is None:
                    k = numero[w] = len(self.termos)
                    self.termos.append(w)
                ids.append(k)
                pesos.append(x)
            self.ini.append(len(ids))
        self.ids, self.pesos = np.array(ids, dtype=np.int32), np.array(pesos, dtype=np.float64)

    def __getitem__(self, q):
        i = self.posicao[q]
        a, b = self.ini[i], self.ini[i + 1]
        v = Vetor(zip((self.termos[k] for k in self.ids[a:b].tolist()), self.pesos[a:b].tolist()))
        v.de = q
        return v

    def __iter__(self):
        return iter(self.posicao)

    def __len__(self):
        return len(self.posicao)

    def __contains__(self, q):
        return q in self.posicao

    def values(self):
        return (self[q] for q in self.posicao)


def maiores(notas, n, chave=int):
    """[(documento, nota)] das `n` maiores notas (só as positivas); empate pela `chave` do documento."""
    if notas is None:
        return []
    idx = np.flatnonzero(notas)
    if len(idx) > n:
        v = notas[idx]
        idx = idx[v >= np.partition(v, len(v) - n)[len(v) - n]]
    return heapq.nsmallest(n, ((int(i), float(notas[i])) for i in idx), key=lambda kv: (-kv[1], chave(kv[0])))


def ajustar_logistica(linhas, nomes, l2=1.0, iteracoes=25, vale=None):
    """[(sinais, 0/1)] -> [viés, pesos...]: regressão logística por Newton, com regularização L2 (menos no viés). `vale`: quanto conta cada linha."""
    d = len(nomes) + 1
    x = np.array([[1.0] + [s[k] for k in nomes] for s, _ in linhas], dtype=np.float64).reshape(-1, d)
    y = np.array([t for _, t in linhas], dtype=np.float64)
    vale = np.ones(len(y)) if vale is None else np.array(vale, dtype=np.float64)
    w, freio = np.zeros(d), np.array([0.0] + [l2] * (d - 1))
    for _ in range(iteracoes):
        p = 1 / (1 + np.exp(-np.clip(x @ w, -35, 35)))
        g = x.T @ (vale * (p - y)) + freio * w
        h = (x * (vale * p * (1 - p))[:, None]).T @ x + np.diag(freio)
        if h[0, 0] < 1e-12:             # sem exemplos: nada a ajustar
            break
        passo = np.linalg.solve(h, g)
        w = w - passo
        if np.abs(passo).max() < 1e-6:
            break
    return [float(v) if math.isfinite(v) else 0.0 for v in w]
