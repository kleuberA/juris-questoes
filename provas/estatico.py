"""Ponte da versão estática (GitHub Pages): roda no navegador, via Pyodide, sobre uma cópia somente leitura do banco.

O JavaScript chama `requisitar(metodo, url, corpo)` com o mesmo caminho que o app usa contra o servidor Python
(`/api/dados/...`, `/api/conf/...`, `/api/revisao/artigo`) e recebe `(status, json)`. Nada aqui grava no banco.
"""
import json
import sqlite3
from urllib.parse import parse_qs, urlparse

from . import conferencia, dados_api, revisao

_CON = {}
SOMENTE_LEITURA = {"erro": "Esta é a versão publicada, somente leitura. Para conferir e corrigir, use o app local (python -m provas app)."}


def abrir(caminho="/provas.db"):
    con = sqlite3.connect(f"file:{caminho}?mode=ro&immutable=1", uri=True)
    con.row_factory = sqlite3.Row
    _CON["con"] = con
    return con


def requisitar(metodo, url, corpo=None):
    con = _CON.get("con") or abrir()
    u = urlparse(url)
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    if metodo.upper() != "GET":
        obj, status = SOMENTE_LEITURA, 403
    elif u.path.startswith("/api/dados/"):
        obj, status = dados_api.api_get(con, u.path, q)
    elif u.path.startswith("/api/conf/"):
        obj, status = conferencia.api_get(con, u.path, q)
    elif u.path == "/api/revisao/artigo":
        obj, status = revisao.api_get(con, u.path, q)
    else:
        obj, status = {"erro": "indisponível na versão publicada"}, 404
    return json.dumps([status, obj], ensure_ascii=False, default=str)
