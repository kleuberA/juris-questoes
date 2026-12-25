"""Nada mudou, nada é refeito: a impressão digital do banco no fim de cada execução completa do autopilot.

As etapas depois da coleta (conferir, classificar, achar lei e artigo) dependem só do que está no banco e do programa. Se os
dois estão como a última execução deixou, repetir as contas daria o mesmo resultado: o autopilot pula tudo. Qualquer mudança
(questão nova, revisão sua, área de interesse, lei baixada, versão nova do programa) muda a impressão e refaz as etapas.
"""
import hashlib
import sqlite3
from pathlib import Path

ESQUEMA = "CREATE TABLE IF NOT EXISTS rodada (id INTEGER PRIMARY KEY CHECK (id = 1), digital TEXT NOT NULL, em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);"
# controle da coleta: muda a cada busca e não entra em conta nenhuma
CONTROLE = {"rodada", "rodada_historico", "coleta_vista", "coleta_cargo", "norma_sem_fonte"}
PACOTE = Path(__file__).resolve().parent


def _programa():
    h = hashlib.sha256()
    for arq in sorted(p for p in PACOTE.rglob("*") if p.suffix in (".py", ".json")):
        h.update(arq.relative_to(PACOTE).as_posix().encode() + arq.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def digital(caminho_db):
    """Impressão do conteúdo de todas as tabelas, sem depender da ordem das linhas nem das datas de gravação (`*_em`)."""
    con = sqlite3.connect(str(caminho_db))
    try:
        h = hashlib.sha256(_programa().encode())
        for (tabela,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
            if tabela in CONTROLE:
                continue
            colunas = [r[1] for r in con.execute(f"PRAGMA table_info({tabela})") if r[1] != "em" and not r[1].endswith("_em")]
            soma = n = 0
            for linha in con.execute(f"SELECT {','.join(colunas)} FROM {tabela}"):
                soma += int.from_bytes(hashlib.blake2b(repr(linha).encode(), digest_size=16).digest(), "big")
                n += 1
            if n:           # tabela vazia é igual a tabela que ainda não existe (cada tela cria as suas)
                h.update(f"{tabela}:{n}:{soma % 2 ** 128};".encode())
        return h.hexdigest()
    finally:
        con.close()


def igual_a_ultima(caminho_db):
    con = sqlite3.connect(str(caminho_db))
    con.executescript(ESQUEMA)
    r = con.execute("SELECT digital FROM rodada WHERE id = 1").fetchone()
    con.close()
    return bool(r) and r[0] == digital(caminho_db)


def concluir(caminho_db):
    nova = digital(caminho_db)
    con = sqlite3.connect(str(caminho_db))
    with con:
        con.executescript(ESQUEMA)
        con.execute("INSERT OR REPLACE INTO rodada (id, digital) VALUES (1, ?)", (nova,))
    con.close()
