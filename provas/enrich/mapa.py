"""Mapa de incidência: quais artigos, de quais leis, mais caem (por banca, ano, cargo, disciplina).

Junta numa tabela só (`questao_artigo`) o artigo de cada questão, venha de onde vier:

  citado            o texto cita o artigo e a norma (questao_dispositivo, ver enrich/normas.py)
  citado_distrator  só uma alternativa errada cita o artigo: a questão fala dele, mas é palpite -> revisar
  inferido_<metodo> a questão cita só a lei; artigo provável (questao_artigo_inferido, ver enrich/alinhamento.py),
                    só o 1º colocado

O status vem da fonte (`ok` só com medição, como no resto do projeto). A view `v_mapa_artigos` cruza cada
linha com as aplicações (banca, concurso, ano, cargo oficial, nível, disciplina); `ranking` conta questões
DISTINTAS (a mesma questão nos 4 tipos de caderno conta uma vez) e concursos.

Uso direto em SQL:
  SELECT norma_id, artigo, COUNT(DISTINCT questao_id) n FROM v_mapa_artigos
  WHERE status='ok' AND ano=2026 GROUP BY 1,2 ORDER BY n DESC LIMIT 20;
"""
import csv
import sqlite3
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_artigo (
  questao_id TEXT NOT NULL REFERENCES questao(id) ON DELETE CASCADE,
  norma_id TEXT NOT NULL, artigo TEXT NOT NULL,
  fonte TEXT NOT NULL,                -- citado | citado_distrator | inferido_<metodo>
  status TEXT NOT NULL CHECK (status IN ('ok','revisar')),
  confianca REAL,
  PRIMARY KEY (questao_id, norma_id, artigo)
);
CREATE INDEX IF NOT EXISTS ix_questao_artigo ON questao_artigo (norma_id, artigo);
DROP VIEW IF EXISTS v_mapa_artigos;
CREATE VIEW v_mapa_artigos AS
SELECT x.questao_id, x.norma_id, n.nome AS norma_nome, n.sigla AS norma_sigla, x.artigo, x.fonte, x.status,
       x.confianca, k.banca_id, k.id AS concurso_id, k.nome AS concurso_nome, k.orgao,
       CAST(COALESCE(substr(c.data_aplicacao, 1, 4), k.ano) AS INTEGER) AS ano,
       COALESCE(g.nome_oficial, g.nome) AS cargo, g.nivel, c.tipo, a.numero,
       d.nome AS disciplina, qd.status AS disciplina_status,
       (SELECT 1 FROM questao_removida r WHERE r.questao_id = x.questao_id) AS removida
FROM questao_artigo x
JOIN aplicacao a ON a.questao_id = x.questao_id
JOIN caderno c ON c.id = a.caderno_id
JOIN concurso k ON k.id = c.concurso_id
JOIN cargo g ON g.id = c.cargo_id
LEFT JOIN norma n ON n.id = x.norma_id
LEFT JOIN questao_disciplina qd ON qd.questao_id = x.questao_id
LEFT JOIN disciplina d ON d.id = qd.disciplina_id;
"""

PESO_STATUS = {"ok": 1, "revisar": 0}


def _garantir_etapas(con):
    """Banco em que as etapas anteriores ainda não rodaram: cria as tabelas delas (vazias), com o esquema
    de cada uma, para a view existir; o mapa sai vazio até elas rodarem."""
    from .. import servidor
    from . import alinhamento, disciplinas, normas
    for esquema in (normas.ESQUEMA, alinhamento.ESQUEMA, disciplinas.ESQUEMA, servidor.ESQUEMA):
        con.executescript(esquema)


def construir(caminho_db):
    """Refaz `questao_artigo` a partir das tabelas das etapas 1 e 2. Devolve a contagem por fonte e status."""
    con = sqlite3.connect(str(caminho_db))
    _garantir_etapas(con)
    con.executescript(ESQUEMA)
    linhas = {}

    def guardar(q, norma, artigo, fonte, status, conf):
        chave = (q, norma, str(artigo))
        atual = linhas.get(chave)
        if atual is None or (PESO_STATUS[status], conf or 0) > (PESO_STATUS[atual[1]], atual[2] or 0):
            linhas[chave] = (fonte, status, conf)

    citados = {}
    for q, norma, artigo, papel, status, conf in con.execute(
            """SELECT questao_id, norma_id, artigo, papel, status, confianca FROM questao_dispositivo
               WHERE artigo IS NOT NULL AND norma_id IS NOT NULL"""):
        citados.setdefault(q, []).append((norma, artigo, papel, status, conf))
    for q, lista in citados.items():
        principais = [x for x in lista if x[2] != "distrator"]
        for norma, artigo, papel, status, conf in principais or lista:
            if principais:
                guardar(q, norma, artigo, "citado", status, conf)
            else:
                guardar(q, norma, artigo, "citado_distrator", "revisar", conf)
    for q, norma, artigo, metodo, status, score in con.execute(
            """SELECT questao_id, norma_id, artigo, metodo, status, score FROM questao_artigo_inferido
               WHERE rank = 0"""):
        if q not in citados:
            guardar(q, norma, artigo, f"inferido_{metodo}", status, score)
    with con:
        con.execute("DELETE FROM questao_artigo")
        con.executemany("INSERT INTO questao_artigo VALUES (?,?,?,?,?,?)",
                        [(*k, *v) for k, v in linhas.items()])
    contagem = {f"{f}:{s}": n for f, s, n in con.execute(
        "SELECT fonte, status, COUNT(*) FROM questao_artigo GROUP BY 1, 2 ORDER BY 1, 2")}
    con.close()
    return contagem


def ranking(caminho_db, por="artigo", banca=None, anos=None, cargo=None, disciplina=None, norma=None,
            incluir_revisar=False, incluir_removidas=False, top=30):
    """Linhas do mapa, da mais cobrada para a menos. `por`: 'artigo' (norma + artigo) ou 'norma'."""
    con = sqlite3.connect(str(caminho_db))
    con.row_factory = sqlite3.Row
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='v_mapa_artigos'").fetchone():
        con.close()
        construir(caminho_db)
        con = sqlite3.connect(str(caminho_db))
        con.row_factory = sqlite3.Row
    onde, args = [], []
    if not incluir_revisar:
        onde.append("status = 'ok'")
    if not incluir_removidas:
        onde.append("removida IS NULL")
    for coluna, valor in (("banca_id", banca), ("norma_id", norma)):
        if valor:
            onde.append(f"{coluna} = ?")
            args.append(valor)
    for coluna, valor in (("cargo", cargo), ("disciplina", disciplina)):
        if valor:
            onde.append(f"{coluna} LIKE ?")
            args.append(f"%{valor}%")
    if anos:
        onde.append(f"ano IN ({','.join('?' * len(anos))})")
        args += list(anos)
    grupo = "norma_id, norma_nome" + (", artigo" if por == "artigo" else "")
    sql = f"""SELECT {grupo}, COUNT(DISTINCT questao_id) AS questoes, COUNT(DISTINCT concurso_id) AS concursos,
                     COUNT(DISTINCT cargo) AS cargos, MIN(ano) AS de, MAX(ano) AS ate,
                     SUM(DISTINCT CASE WHEN status = 'ok' THEN 0 ELSE 1 END) AS tem_revisar
              FROM v_mapa_artigos {'WHERE ' + ' AND '.join(onde) if onde else ''}
              GROUP BY {grupo} ORDER BY questoes DESC, concursos DESC, norma_id LIMIT ?"""
    linhas = [dict(r) for r in con.execute(sql, (*args, top))]
    con.close()
    return linhas


def gravar_csv(linhas, destino):
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with open(destino, "w", encoding="utf-8-sig", newline="") as f:     # -sig: o Excel abre com acento
        if linhas:
            w = csv.DictWriter(f, fieldnames=list(linhas[0]), delimiter=";")
            w.writeheader()
            w.writerows(linhas)
    return destino
