"""Prepara o banco da versão publicada (GitHub Pages): uma cópia somente leitura de data/provas.db em site/provas.db.

Uso: python exportar_site.py [data/provas.db] [site/provas.db]
Depois: git add site/provas.db && git commit && git push (o Pages republica sozinho).
O banco original não muda; a cópia é só para leitura.
"""
import sqlite3
import sys
from pathlib import Path

from provas import servidor

origem = Path(sys.argv[1] if len(sys.argv) > 1 else "data/provas.db")
destino = Path(sys.argv[2] if len(sys.argv) > 2 else "site/provas.db")
if not origem.exists():
    sys.exit(f"não achei {origem}")
destino.parent.mkdir(parents=True, exist_ok=True)
destino.unlink(missing_ok=True)

con = sqlite3.connect(origem)
con.execute("VACUUM INTO ?", (str(destino),))
con.close()
servidor.garantir_tabela(destino)           # as tabelas que o app lê (remoções, conferência...) precisam existir
con = sqlite3.connect(destino)
con.execute("VACUUM")
con.close()
print(f"{destino}: {destino.stat().st_size / 1e6:.1f} MB")
