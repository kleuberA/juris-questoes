"""Servidor local do app: serve as páginas, as imagens e grava no banco o que você decide.

    python -m provas app            # abre em http://127.0.0.1:8765

Remover não apaga a questão: ela vai para `questao_removida` (com o motivo) e o `exportar` a deixa de
fora. Restaurar desfaz. Reimportar o mesmo caderno não traz a questão de volta (o id é estável).
Escuta só em 127.0.0.1; os POSTs exigem JSON (o navegador não os envia de outro site sem preflight).
"""
import json
import sqlite3
import sys

from . import conferencia, correcao, dados_api, lei_mapa, limpeza, pagina, revisao, tarefa
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_removida (
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  motivo TEXT NOT NULL DEFAULT '', removida_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS conferencia (
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  estado TEXT NOT NULL, tipo TEXT NOT NULL DEFAULT '', nota TEXT NOT NULL DEFAULT '',
  conferida_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


PAGINAS_ANTIGAS = {"/revisao.html": "revisao", "/lei.html": "leis"}
SEM_APP = """<!DOCTYPE html><html lang="pt-BR"><meta charset="utf-8"><title>App não compilado</title>
<body style="font:16px/1.6 system-ui;max-width:40rem;margin:4rem auto;padding:0 1rem"><h1>Falta compilar o app</h1>
<p>Pare este comando (Ctrl+C), rode as linhas abaixo na pasta do projeto e abra de novo:</p>
<pre>cd web\nnpm install\nnpm run build\ncd ..</pre></body></html>"""


def garantir_tabela(caminho_db):
    con = sqlite3.connect(str(caminho_db))
    con.executescript(ESQUEMA)
    correcao.garantir_tabela(con)
    revisao.garantir(con)
    conferencia.garantir(con)
    con.commit()
    con.close()


class Servidor(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        """O navegador desiste de respostas que não quer mais (trocar de tela, recarregar): não é erro do programa e
        não vai para o terminal. Qualquer outra falha continua aparecendo."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


def servir(caminho_db, raiz=".", porta=8765, bloquear=True, aviso=None):
    caminho_db, raiz = Path(caminho_db), str(Path(raiz).resolve())
    garantir_tabela(caminho_db)
    hosts = {f"127.0.0.1:{porta}", f"localhost:{porta}"}

    atualizacao = tarefa.Atualizacao(caminho_db.parent)

    def abrir():
        con = sqlite3.connect(str(caminho_db), timeout=30)
        con.row_factory = sqlite3.Row            # a camada de correção acessa colunas por nome
        con.execute("PRAGMA foreign_keys = ON")
        return con

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=raiz, **kw)

        def log_message(self, *args):       # sem ruído no terminal
            pass

        def _json(self, obj, status=200):
            corpo = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(corpo)

        def _host_ok(self):
            return self.headers.get("Host") in hosts      # barra DNS rebinding

        def do_GET(self):
            if not self._host_ok():
                return self._json({"erro": "host inválido"}, 403)
            if self.path.split("?")[0] == "/api/atualizacao":
                antes, estado = atualizacao.fim, atualizacao.estado()
                if antes is None and atualizacao.fim:
                    conferencia.invalidar()          # acabou agora: as listas em memória são de antes da coleta
                return self._json(estado)
            if self.path.split("?")[0] == "/api/exportado":
                from urllib.parse import parse_qs, urlparse
                arq = tarefa.exportado(caminho_db, parse_qs(urlparse(self.path).query).get("arquivo", [""])[0])
                if arq is None:
                    return self._json({"erro": "arquivo não encontrado"}, 404)
                return self._bytes(arq.read_bytes(), "application/x-ndjson; charset=utf-8", "no-store", arq.name)
            if self.path.split("?")[0] == "/api/removidas":
                con = abrir()
                try:
                    return self._json({r[0]: r[1] for r in
                                       con.execute("SELECT questao_id, motivo FROM questao_removida")})
                finally:
                    con.close()
            if self.path.split("?")[0] == "/api/corrigidas":
                con = abrir()
                try:
                    return self._json(correcao.corrigidas(con))
                finally:
                    con.close()
            if self.path.split("?")[0] in ("/api/localizar", "/api/pagina", "/api/pdf"):
                return self._pdf()
            if self.path.split("?")[0] == "/api/conf/imagem":
                from urllib.parse import parse_qs, urlparse
                q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                arq = conferencia.caminho_da_imagem(caminho_db.parent, q.get("arquivo", ""))
                if arq is None:
                    return self._json({"erro": "imagem não encontrada"}, 404)
                tipo = "image/png" if arq.suffix.lower() == ".png" else "image/jpeg"
                return self._bytes(arq.read_bytes(), tipo)
            if self.path.startswith("/api/conf/"):
                from urllib.parse import parse_qs, urlparse
                url = urlparse(self.path)
                con = abrir()
                try:
                    return self._json(*conferencia.api_get(con, url.path, {k: v[0] for k, v in parse_qs(url.query).items()},
                                                           caminho_db.parent))
                finally:
                    con.close()
            if self.path.split("?")[0] in PAGINAS_ANTIGAS:       # favoritos das páginas que viraram telas do app
                destino = "/#/" + PAGINAS_ANTIGAS[self.path.split("?")[0]] + self.path[len(self.path.split("?")[0]):]
                self.send_response(302)
                self.send_header("Location", destino)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
            if self.path.split("?")[0] in ("/", "/index.html") and not (Path(raiz) / "index.html").exists():
                return self._bytes(SEM_APP.encode("utf-8"), "text/html; charset=utf-8", "no-store")
            if self.path.startswith(("/api/revisao/", "/api/lei/", "/api/dados/")):
                from urllib.parse import parse_qs, urlparse
                url = urlparse(self.path)
                modulo = (revisao if url.path.startswith("/api/revisao/") else
                          dados_api if url.path.startswith("/api/dados/") else lei_mapa)
                con = abrir()
                try:
                    return self._json(*modulo.api_get(con, url.path, {k: v[0] for k, v in parse_qs(url.query).items()}))
                finally:
                    con.close()
            return super().do_GET()

        def _pdf(self):
            """Página da questão no PDF em cache (ver provas/pagina.py)."""
            import pymupdf
            from urllib.parse import parse_qs, urlparse
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                cad = int(q.get("cad", ""))
            except ValueError:
                return self._json({"erro": "cad inválido"}, 400)
            con = abrir()
            try:
                gab = q.get("tipo") == "gabarito"
                caminho = pagina.pdf_local(con, cad, caminho_db.parent, gabarito=gab)
                if caminho is None:
                    return self._json({"erro": ("PDF do gabarito" if gab else "PDF deste caderno")
                                       + " não está no cache local"}, 404)
                if url.path == "/api/pdf":
                    return self._bytes(caminho.read_bytes(), "application/pdf")
                with pymupdf.open(str(caminho)) as doc:
                    if url.path == "/api/localizar" and gab:
                        secao = con.execute("SELECT gabarito_secao FROM caderno WHERE id = ?", (cad,)).fetchone()[0]
                        return self._json({"pagina": pagina.pagina_do_gabarito(doc, secao), "total": len(doc), "rect": None})
                    if url.path == "/api/localizar":
                        n = int(q.get("n", "0") or 0)
                        return self._json(pagina.localizar(doc, n, *pagina.dados_da_questao(con, cad, n)))
                    hl = [float(x) for x in q["hl"].split(",")] if q.get("hl") else None
                    return self._bytes(pagina.png_da_pagina(doc, int(q.get("pg", "0") or 0),
                                                            hl if hl and len(hl) == 4 else None), "image/png")
            except (ValueError, RuntimeError) as exc:
                return self._json({"erro": f"{type(exc).__name__}: {exc}"}, 422)
            finally:
                con.close()

        def _bytes(self, corpo, tipo, cache="max-age=3600", baixar=None):
            self.send_response(200)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Disposition",
                             f'attachment; filename="{baixar}"' if baixar else "inline")      # inline: abre no navegador
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(corpo)

        def do_POST(self):
            try:
                self._post()
            except sqlite3.OperationalError as exc:
                # outro programa (recoleta, enriquecimento) está gravando no banco: avisa em vez de derrubar a conexão
                ocupado = "locked" in str(exc) or "busy" in str(exc)
                self._json({"erro": "O banco está ocupado com outra gravação (uma coleta em andamento?). "
                                    "Tente de novo em instantes." if ocupado else f"erro no banco: {exc}"},
                           503 if ocupado else 500)

        def _post(self):
            if not self._host_ok():
                return self._json({"erro": "host inválido"}, 403)
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self._json({"erro": "esperava JSON"}, 415)
            try:
                corpo = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                ids = [str(i) for i in corpo.get("ids", [])]
            except (ValueError, TypeError):
                return self._json({"erro": "JSON inválido"}, 400)
            rota = self.path.split("?")[0]
            if rota == "/api/exportar":
                return self._json(*tarefa.exportar(caminho_db, corpo))
            if rota == "/api/atualizacao/iniciar":
                return self._json(*atualizacao.iniciar(str(corpo.get("anos") or "")))
            if rota == "/api/atualizacao/parar":
                return self._json(*atualizacao.parar())
            conferencia.invalidar()          # qualquer gravação pode mudar as listas em memória
            if rota.startswith("/api/conf/"):
                con = abrir()
                try:
                    return self._json(*conferencia.api_post(con, rota, corpo))
                finally:
                    con.close()
            if rota.startswith("/api/dados/"):
                con = abrir()
                try:
                    return self._json(*dados_api.api_post(con, rota, corpo))
                finally:
                    con.close()
            if rota.startswith("/api/revisao/"):
                con = abrir()
                try:
                    return self._json(*revisao.api_post(con, caminho_db, rota, corpo))
                finally:
                    con.close()
            if rota in ("/api/corrigir", "/api/reverter"):
                return self._corrigir(rota, corpo)
            if rota not in ("/api/remover", "/api/restaurar"):
                return self._json({"erro": "rota desconhecida"}, 404)
            con = abrir()
            try:
                if rota == "/api/remover":
                    motivo = str(corpo.get("motivo") or "")[:200]
                    existentes = {r[0] for r in con.execute(
                        f"SELECT id FROM questao WHERE id IN ({','.join('?' * len(ids))})", ids)} if ids else set()
                    con.executemany("INSERT OR REPLACE INTO questao_removida (questao_id, motivo) VALUES (?,?)",
                                    [(i, motivo) for i in ids if i in existentes])
                    n = len(existentes)
                else:
                    n = con.executemany("DELETE FROM questao_removida WHERE questao_id=?",
                                        [(i,) for i in ids]).rowcount
                    limpeza.marcar_mantidas(con, ids)        # a próxima coleta não tira de novo
                con.commit()
                total = con.execute("SELECT COUNT(*) FROM questao_removida").fetchone()[0]
            finally:
                con.close()
            return self._json({"ok": True, "afetadas": n, "total_removidas": total})

    def _corrigir(self, rota, corpo):
            con = abrir()
            try:
                qid = str(corpo.get("id") or "")
                if rota == "/api/reverter":
                    resultado = correcao.reverter(con, qid)
                else:
                    resultado = correcao.corrigir(con, qid, corpo.get("enunciado"), corpo.get("texto_apoio"),
                                                  corpo.get("alternativas") or {}, corpo.get("resposta"))
                return self._json({"ok": True, **resultado, "corrigidas": correcao.corrigidas(con),
                                   "questao": correcao.estado(con, qid)})
            except correcao.ErroDeCorrecao as exc:
                con.rollback()
                return self._json({"erro": str(exc)}, 422)
            finally:
                con.close()

    Handler._corrigir = _corrigir
    ThreadingHTTPServer.allow_reuse_address = True
    srv = Servidor(("127.0.0.1", porta), Handler)
    if not bloquear:                      # uso em testes: o chamador faz srv.shutdown()
        import threading
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv
    print(aviso or f"App em http://127.0.0.1:{porta}/  (Ctrl+C para parar)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        atualizacao.parar()
        srv.server_close()
