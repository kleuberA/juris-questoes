"""Questão possivelmente desatualizada: o artigo cobrado mudou depois da prova (etapa 5 do detector de artigos).

O texto compilado do Planalto traz, em cada dispositivo, a nota da lei que o alterou ("Redação dada pela Lei nº
13.964, de 2019", "Incluído pela...", "Revogado pela...") e guarda a redação antiga riscada (enrich/leis.py:
`ano_nota`, `vigente`). Cruzando com o ano da prova:

  alterado   algum dispositivo do artigo (caput, §, inciso, alínea) tem redação ou inclusão de lei posterior ao ano da
             prova: o gabarito pode não valer mais. É um aviso, não um veredito: pode ter mudado um inciso que a
             questão nem cobra. A página de revisão mostra qual dispositivo mudou e por qual lei.
  revogado   o artigo inteiro está revogado hoje (nenhum dispositivo vigente) e a revogação é posterior à prova.

Só olha o artigo do mapa que é `ok` (citado, transcrição, revisado...). É leitura de dados já gravados (segundos).
"""
import re
import sqlite3
from collections import defaultdict

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_desatualizada (
  questao_id TEXT NOT NULL REFERENCES questao(id) ON DELETE CASCADE,
  norma_id TEXT NOT NULL, artigo TEXT NOT NULL,
  motivo TEXT NOT NULL CHECK (motivo IN ('alterado', 'revogado')),
  ano_prova INTEGER NOT NULL, ano_mudanca INTEGER NOT NULL,
  alterado_por TEXT,                  -- a lei que mudou (a mais recente)
  dispositivos TEXT,                  -- quais mudaram: "caput", "§ 1º", "inciso II"...
  PRIMARY KEY (questao_id, norma_id, artigo)
);
"""


def _rotulo(par, inc, ali):
    if ali:
        return f"alínea {ali}" + (f" do inciso {inc}" if inc else "")
    if inc:
        return f"inciso {inc}" + (f" do § {par}" if par and par != "unico" else "")
    if par:
        return "parágrafo único" if par == "unico" else f"§ {par}"
    return "caput"


def _revogacao(nota):
    return bool(re.search(r"(?i)revogad", nota or ""))


def executar(caminho_db):
    con = sqlite3.connect(str(caminho_db))
    con.executescript(ESQUEMA)
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='norma_dispositivo'").fetchone():
        con.close()
        return {"sem_texto_de_lei": 1}
    ano_prova = {q: a for q, a in con.execute(
        """SELECT a.questao_id, MIN(CAST(COALESCE(substr(c.data_aplicacao, 1, 4), k.ano) AS INTEGER))
           FROM aplicacao a JOIN caderno c ON c.id = a.caderno_id JOIN concurso k ON k.id = c.concurso_id
           GROUP BY 1""") if a}
    pares = defaultdict(list)            # (norma, artigo) -> [questões]
    for q, n, a in con.execute("SELECT questao_id, norma_id, artigo FROM questao_artigo WHERE status = 'ok'"):
        if q in ano_prova:
            pares[(n, a)].append(q)
    linhas = []
    for (n, a), qs in pares.items():
        disp = con.execute("""SELECT paragrafo, inciso, alinea, vigente, ano_nota, alterado_por, nota
                              FROM norma_dispositivo WHERE norma_id=? AND artigo=? ORDER BY seq""", (n, a)).fetchall()
        if not disp:
            continue
        vigentes = [d for d in disp if d[3]]
        anos_revog = [d[4] for d in disp if d[4] and _revogacao(d[6])]
        for q in qs:
            ano = ano_prova[q]
            if not vigentes and anos_revog and max(anos_revog) > ano:
                linhas.append((q, n, a, "revogado", ano, max(anos_revog), None, "artigo inteiro"))
                continue
            mudou = [d for d in vigentes if d[4] and d[4] > ano]
            if mudou:
                ultimo = max(mudou, key=lambda d: d[4])
                quais = list(dict.fromkeys(_rotulo(d[0], d[1], d[2]) for d in mudou))
                linhas.append((q, n, a, "alterado", ano, ultimo[4], ultimo[5],
                               ", ".join(quais[:6]) + (f" e mais {len(quais) - 6}" if len(quais) > 6 else "")))
    with con:
        con.execute("DELETE FROM questao_desatualizada")
        con.executemany("INSERT OR REPLACE INTO questao_desatualizada VALUES (?,?,?,?,?,?,?,?)", linhas)
    contagem = dict(con.execute("SELECT motivo, COUNT(DISTINCT questao_id) FROM questao_desatualizada GROUP BY 1"))
    con.close()
    return contagem


def da_questao(con, qid):
    from .normas import rotulo
    try:
        return [{"norma": r[0], "nome": r[1], "artigo": r[2], "motivo": r[3], "ano_prova": r[4], "ano_mudanca": r[5],
                 "alterado_por": (rotulo(r[6]) or r[6]) if r[6] else None, "dispositivos": r[7]} for r in con.execute(
            """SELECT d.norma_id, COALESCE(n.nome, d.norma_id), d.artigo, d.motivo, d.ano_prova, d.ano_mudanca,
                      d.alterado_por, d.dispositivos FROM questao_desatualizada d LEFT JOIN norma n ON n.id = d.norma_id
               WHERE d.questao_id = ?""", (qid,))]
    except sqlite3.OperationalError:
        return []
