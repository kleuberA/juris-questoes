import sys

from .cli import main

if __name__ == "__main__":        # os processos auxiliares importam este módulo no Windows
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrompido. O que já foi gravado está salvo: rode o mesmo comando para continuar.")
        sys.exit(130)
