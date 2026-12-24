"""Atualizar e exportar pelo app: os mesmos comandos do terminal, com o andamento na tela.

A atualização roda `python -m provas autopilot` em outro processo (uma por vez); a saída vai para `data/atualizacao.log`.
Interromper é seguro: cada concurso é gravado inteiro ou não é gravado, e a próxima atualização continua de onde parou.
"""
import atexit
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
REGEX_ETAPA = re.compile(r"^={70}\n(\d+)\. (.+)\n={70}$", re.M)
ETAPAS = 7                              # as de provas/autopilot.py
REGEX_ANOS = re.compile(r"^20\d\d(-(20\d\d)?)?$")
REGEX_EXPORTADO = re.compile(r"^questoes-[\w-]+\.jsonl$")


class Atualizacao:
    def __init__(self, data):
        self.data = Path(data).resolve()
        self.log = self.data / "atualizacao.log"
        self.processo, self.inicio, self.fim, self.parada = None, None, None, False
        self.trava = threading.Lock()

    def comando(self, anos):
        return [sys.executable, "-m", "provas", "--data", str(self.data), "autopilot", "--anos", anos]

    def rodando(self):
        return self.processo is not None and self.processo.poll() is None

    def iniciar(self, anos):
        if not REGEX_ANOS.match(anos):
            return {"erro": "período inválido"}, 400
        with self.trava:
            if self.rodando():
                return {"erro": "Já há uma atualização em andamento."}, 409
            ambiente = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
            with open(self.log, "wb") as saida:
                self.processo = subprocess.Popen(self.comando(anos), cwd=str(RAIZ), env=ambiente, stdin=subprocess.DEVNULL,
                                                 stdout=saida, stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
            self.inicio, self.fim, self.parada = time.time(), None, False
            atexit.register(self.parar)              # fechar o app não deixa uma coleta solta rodando
        return self.estado(), 200

    def parar(self):
        with self.trava:
            if self.rodando():
                self.parada = True
                if os.name == "nt":                  # leva junto os processos da classificação
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.processo.pid)], capture_output=True)
                else:
                    os.killpg(self.processo.pid, signal.SIGTERM)
                self.processo.wait(timeout=20)
        return self.estado(), 200

    def estado(self):
        if self.processo is None:
            return {"situacao": "parada"}
        codigo = self.processo.poll()
        if codigo is not None and self.fim is None:
            self.fim = time.time()
        texto = self.log.read_text("utf-8", "replace").replace("\r\n", "\n") if self.log.exists() else ""
        etapas = REGEX_ETAPA.findall(texto)
        linhas = [linha.rstrip()[:300] for linha in texto.splitlines() if linha.strip() and not linha.startswith("=====")]
        return {"situacao": "rodando" if codigo is None else "interrompida" if self.parada else
                "concluida" if codigo == 0 else "falhou",
                "etapa": int(etapas[-1][0]) if etapas else 0, "etapas": ETAPAS,
                "nome": etapas[-1][1] if etapas else "preparando", "linhas": linhas[-12:],
                "segundos": int((self.fim or time.time()) - self.inicio), "log": str(self.log)}


def exportar(caminho_db, corpo):
    """Grava data/exportacoes/questoes-….jsonl com as mesmas regras do comando `exportar`."""
    from .core.db import Banco
    ano = corpo.get("ano")
    if ano is not None and not isinstance(ano, int):
        return {"erro": "ano inválido"}, 400
    partes = ["questoes", date.today().isoformat()]
    partes += ["juridicas"] if corpo.get("juridicas") else []
    partes += ["com-preliminares"] if corpo.get("preliminares") else []
    partes += [f"ano-{ano}"] if ano else []
    pasta = Path(caminho_db).resolve().parent / "exportacoes"
    destino = pasta / ("-".join(partes) + ".jsonl")
    banco = Banco(caminho_db)
    try:
        n = banco.exportar_jsonl(destino, juridica="sim" if corpo.get("juridicas") else None, ano=ano,
                                 incluir_preliminares=bool(corpo.get("preliminares")))
    finally:
        banco.fechar()
    return {"questoes": n, "arquivo": destino.name, "caminho": str(destino)}, 200


def exportado(caminho_db, nome):
    """O arquivo exportado com esse nome, ou None (só nomes que o próprio app gera)."""
    if not REGEX_EXPORTADO.match(nome):
        return None
    arq = Path(caminho_db).resolve().parent / "exportacoes" / nome
    return arq if arq.is_file() else None
