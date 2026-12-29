import sys
from importlib.util import find_spec

if __name__ == "__main__":        # os processos auxiliares importam este módulo no Windows
    # antes de começar: sem isto a falta só apareceria depois da coleta, horas adiante
    falta = [b for b in ("numpy", "pymupdf", "pypdf", "requests") if find_spec(b) is None]
    if falta:
        sys.exit(f"Falta instalar: {', '.join(falta)}. Rode:  python -m pip install -r requirements.txt")

from .cli import main  # noqa: E402

if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrompido. O que já foi gravado está salvo: rode o mesmo comando para continuar.")
        sys.exit(130)
    except Exception as exc:
        from . import disco
        if not disco.motivo(exc):
            raise
        print(disco.explicar(exc), flush=True)
        sys.exit(1)
