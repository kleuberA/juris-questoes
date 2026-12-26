from .cebraspe import Cebraspe
from .fgv import Fgv
from .oab import Oab
from .oficiais import Aocp, Cesgranrio, Fundatec, Ibgp, Propria, Vunesp

ADAPTERS = {a.id: a for a in (Cebraspe, Fgv, Oab, Vunesp, Aocp, Fundatec, Ibgp, Cesgranrio, Propria)}


def adapter(banca):
    if banca not in ADAPTERS:
        raise SystemExit(f"Banca '{banca}' desconhecida. Disponíveis: {', '.join(sorted(ADAPTERS))}")
    return ADAPTERS[banca]()
