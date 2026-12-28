"""Contas pesadas divididas entre os núcleos do processador (processos: threads não aceleram conta em Python).

Cada processo guarda uma cópia dos dados, e é a memória que acaba primeiro. Por isso: só se abrem os processos que cabem na memória livre, as
questões vão em lotes pequenos, e se mesmo assim um processo morrer o que falta é refeito com menos processos (no fim, sem nenhum)."""
import ctypes
import multiprocessing
import os
import pickle
import signal
import tempfile
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

CONTEXTO = multiprocessing.get_context("spawn")     # o único do Windows: em todo lugar roda do mesmo jeito
MINIMO = 3000                                       # menos itens que isto não paga abrir os processos
LOTE = 200                                          # itens por envio: um lote de milhares de questões são dezenas de MB de uma vez
FOLGA = 0.7                                         # parte da memória livre que os processos podem tomar
BASE_DO_PROCESSO = 100e6                            # o Python com o numpy, antes dos dados
VEZES_O_ARQUIVO = 3                                 # em memória, os dados com a conta ocupam 2,4 vezes o arquivo (medido)
_dados = None

# o numpy reserva memória para uma thread por núcleo em CADA processo (no Windows, centenas de MB). Os processos já dividem o trabalho: basta uma.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")


def nucleos(maximo=8):
    """Processos auxiliares: sobra um núcleo para quem grava o banco e para a pessoa usar o computador."""
    return max(0, min(maximo, (os.cpu_count() or 1) - 1))


def memoria_livre():
    """Bytes que ainda dá para usar, ou None se o sistema não diz."""
    try:
        if os.name == "nt":
            class Estado(ctypes.Structure):
                _fields_ = [("tamanho", ctypes.c_ulong), ("carga", ctypes.c_ulong)] + [
                    (n, ctypes.c_ulonglong) for n in ("total", "livre", "total_com_disco", "livre_com_disco", "total_virtual", "livre_virtual", "extra")]
            e = Estado()
            e.tamanho = ctypes.sizeof(e)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(e)):
                return None
            return min(e.livre, e.livre_com_disco)      # o 2º é o limite do Windows para reservar: passou dele, MemoryError
        with open("/proc/meminfo", encoding="ascii") as f:
            return next(int(x.split()[1]) * 1024 for x in f if x.startswith("MemAvailable"))
    except (OSError, AttributeError, StopIteration, ValueError):
        return None


def cabem(n, arquivo_bytes, livre):
    """Quantos de `n` processos cabem na memória livre, com os dados que cada um carrega."""
    if livre is None:
        return n
    return min(n, int(livre * FOLGA / (BASE_DO_PROCESSO + VEZES_O_ARQUIVO * arquivo_bytes)))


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
    tam = max(1, min(LOTE, len(itens) // (n * 8)))
    lotes = [itens[i:i + tam] for i in range(0, len(itens), tam)]
    prontos = {}
    with tempfile.TemporaryDirectory(prefix="provas-") as pasta:
        arquivo = Path(pasta) / "dados.pickle"
        with open(arquivo, "wb") as g:
            pickle.dump(dados, g, pickle.HIGHEST_PROTOCOL)
        n = cabem(n, arquivo.stat().st_size, memoria_livre())
        while n >= 2 and len(prontos) < len(lotes):
            try:
                with ProcessPoolExecutor(n, mp_context=CONTEXTO, initializer=_preparar, initargs=(str(arquivo),)) as grupo:
                    futuros = {i: grupo.submit(_lote, f, lote) for i, lote in enumerate(lotes) if i not in prontos}
                    try:
                        for i, x in futuros.items():
                            prontos[i] = x.result()
                    except BaseException:
                        grupo.shutdown(cancel_futures=True)     # espera sair: a pasta com os dados some logo depois
                        raise
            except (BrokenProcessPool, MemoryError):
                n //= 2
                print(f"  (faltou memória para os processos auxiliares: {len(prontos)} de {len(lotes)} partes prontas, o resto segue com {max(n, 1)})", flush=True)
    return [r for i, lote in enumerate(lotes) for r in (prontos[i] if i in prontos else _aqui(f, dados, lote))]


def _aqui(f, dados, itens):
    return [f(dados, x) for x in itens]
