"""Aplica uma função pura a muitos itens usando vários núcleos do processador, na mesma ordem.

Se o sistema não deixar abrir processos (ou forem poucos itens), roda aqui mesmo: o resultado é idêntico."""
import os
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

from ..paralelo import cabem, memoria_livre

NUCLEOS = min(8, os.cpu_count() or 1)


def _bloco(tarefa):
    func, itens = tarefa
    return [func(i) for i in itens]


def mapear(func, itens, minimo=3000, bloco=200):
    """[func(i) for i in itens]. `func` precisa ser de módulo (não lambda) e não depender de estado do processo.
    `minimo`: abaixo disso não compensa abrir processos."""
    itens = list(itens)
    if NUCLEOS < 2 or len(itens) < minimo:
        return [func(i) for i in itens]
    n = cabem(NUCLEOS, 0, memoria_livre())
    if n < 2:
        return [func(i) for i in itens]
    blocos = [(func, itens[i:i + bloco]) for i in range(0, len(itens), bloco)]
    try:
        with ProcessPoolExecutor(n) as ex:
            return [r for parte in ex.map(_bloco, blocos) for r in parte]
    except (OSError, BrokenProcessPool, ImportError, MemoryError):
        return [func(i) for i in itens]
