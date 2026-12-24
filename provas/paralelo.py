"""Contas pesadas divididas entre os núcleos do processador (processos: threads não aceleram conta em Python)."""
import multiprocessing
import os
import pickle
import signal
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

CONTEXTO = multiprocessing.get_context("spawn")     # o único do Windows: em todo lugar roda do mesmo jeito
MINIMO = 3000                                       # menos itens que isto não paga abrir os processos
_dados = None


def nucleos(maximo=8):
    """Processos auxiliares: sobra um núcleo para quem grava o banco e para a pessoa usar o computador."""
    return max(0, min(maximo, (os.cpu_count() or 1) - 1))


def ignorar_ctrl_c():
    signal.signal(signal.SIGINT, signal.SIG_IGN)    # quem encerra é o processo principal


def _preparar(arquivo):
    global _dados
    ignorar_ctrl_c()
    with open(arquivo, "rb") as f:
        _dados = pickle.load(f)


def _lote(f, itens):
    return [f(_dados, x) for x in itens]


def mapear(f, dados, itens, minimo=MINIMO, processos=None):
    """`[f(dados, x) for x in itens]`, na mesma ordem. `f` é função de módulo e não altera `dados`."""
    itens = list(itens)
    n = nucleos(4) if processos is None else processos      # cada processo guarda uma cópia de `dados`
    if n < 2 or len(itens) < minimo:
        return [f(dados, x) for x in itens]
    with tempfile.TemporaryDirectory(prefix="provas-") as pasta:
        arquivo = Path(pasta) / "dados.pickle"
        with open(arquivo, "wb") as g:
            pickle.dump(dados, g, pickle.HIGHEST_PROTOCOL)
        tam = max(1, len(itens) // (n * 8))
        with ProcessPoolExecutor(n, mp_context=CONTEXTO, initializer=_preparar, initargs=(str(arquivo),)) as grupo:
            futuros = [grupo.submit(_lote, f, itens[i:i + tam]) for i in range(0, len(itens), tam)]
            return [r for x in futuros for r in x.result()]
