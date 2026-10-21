from .fgv import Fgv
from .oab import Oab

ADAPTERS = {a.id: a for a in (Fgv, Oab)}


def adapter(banca):
    if banca not in ADAPTERS:
        raise SystemExit(f"Banca '{banca}' desconhecida. Disponíveis: {', '.join(sorted(ADAPTERS))}")
    return ADAPTERS[banca]()
