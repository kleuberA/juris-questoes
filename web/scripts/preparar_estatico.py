"""Prepara os arquivos da versão publicada em web/public/: o Pyodide, o código Python (zip) e o banco.

Uso (a partir da raiz do repositório): python web/scripts/preparar_estatico.py [site/provas.db]
"""
import shutil
import sys
import zipfile
from pathlib import Path

raiz = Path(__file__).resolve().parents[2]
publico = raiz / "web" / "public"
banco = Path(sys.argv[1]) if len(sys.argv) > 1 else raiz / "site" / "provas.db"
if not banco.exists():
    sys.exit(f"falta {banco}: rode python exportar_site.py no computador onde está data/provas.db")

py = publico / "pyodide"
shutil.rmtree(py, ignore_errors=True)
py.mkdir(parents=True)
for nome in ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"):
    shutil.copy(raiz / "web" / "node_modules" / "pyodide" / nome, py / nome)

dados = publico / "dados"
dados.mkdir(parents=True, exist_ok=True)
shutil.copy(banco, dados / "provas.db")
with zipfile.ZipFile(dados / "provas-py.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for arq in sorted((raiz / "provas").rglob("*")):
        if arq.is_file() and "__pycache__" not in arq.parts and arq.suffix in (".py", ".json"):
            z.write(arq, arq.relative_to(raiz).as_posix())
print("ok:", dados / "provas.db", f"{(dados / 'provas.db').stat().st_size / 1e6:.1f} MB")
