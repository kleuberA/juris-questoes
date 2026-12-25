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


def maiores(notas, n, chave=int):
    """[(documento, nota)] das `n` maiores notas (só as positivas); empate pela `chave` do documento."""
    if notas is None:
        return []
    idx = np.flatnonzero(notas)
    if len(idx) > n:
        v = notas[idx]
        idx = idx[v >= np.partition(v, len(v) - n)[len(v) - n]]
    return heapq.nsmallest(n, ((int(i), float(notas[i])) for i in idx), key=lambda kv: (-kv[1], chave(kv[0])))


def ajustar_logistica(linhas, nomes, l2=1.0, iteracoes=25):
    """[(sinais, 0/1)] -> [viés, pesos...]: regressão logística por Newton, com regularização L2 (menos no viés)."""
    d = len(nomes) + 1
    x = np.array([[1.0] + [s[k] for k in nomes] for s, _ in linhas], dtype=np.float64).reshape(-1, d)
    y = np.array([t for _, t in linhas], dtype=np.float64)
    w, freio = np.zeros(d), np.array([0.0] + [l2] * (d - 1))
    for _ in range(iteracoes):
        p = 1 / (1 + np.exp(-np.clip(x @ w, -35, 35)))
        g = x.T @ (p - y) + freio * w
        h = (x * (p * (1 - p))[:, None]).T @ x + np.diag(freio)
        if h[0, 0] < 1e-12:             # sem exemplos: nada a ajustar
            break
        passo = np.linalg.solve(h, g)
        w = w - passo
        if np.abs(passo).max() < 1e-6:
            break
    return [float(v) if math.isfinite(v) else 0.0 for v in w]
