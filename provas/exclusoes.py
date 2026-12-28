"""Tirar do mapa uma disciplina inteira (Medicina, TI, Português...): o ruído de questões que não são de lei.

Excluir uma disciplina não apaga nada. As questões dela vão para `questao_removida` com o motivo
"disciplina: <nome>", o mesmo mecanismo de remover uma questão no app. Por isso somem do mapa, do app, da
revisão e do `exportar`. Restaurar desfaz.

A exclusão fica gravada (`disciplina_excluida`) e é reaplicada a cada coleta (`aplicar`, chamado no enriquecimento):
as questões novas dessa disciplina também saem.

Proteção (ligada por padrão): a questão da disciplina que é de legislação fica. Isso vale para a questão marcada como
jurídica ("sim"), com lei `ok` ou com artigo `ok`. Uma questão de "Administração Pública" que cobra a Lei 8.112 não
é ruído. A classificação de disciplina erra, e a proteção evita perder justo o que interessa.
"""
import sqlite3

ESQUEMA = """
CREATE TABLE IF NOT EXISTS disciplina_excluida (
  nome TEXT PRIMARY KEY,
  proteger INTEGER NOT NULL DEFAULT 1,   -- 1 = mantém as questões de legislação da disciplina
  excluida_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""
PREFIXO = "disciplina: "


def garantir(con):
    con.executescript(ESQUEMA)
    from .servidor import ESQUEMA as ESQUEMA_REMOVIDA
    con.executescript(ESQUEMA_REMOVIDA)


def _existe(con, tabela):
    return con.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (tabela,)).fetchone() is not None


def _de_legislacao(con):
    """SQL (sobre `qd.questao_id`) que diz se a questão é de legislação."""
    partes = []
    if _existe(con, "questao_juridica"):
        partes.append("EXISTS (SELECT 1 FROM questao_juridica j WHERE j.questao_id = qd.questao_id AND j.nivel = 'sim')")
    for tabela in ("questao_lei", "questao_artigo"):
        if _existe(con, tabela):
            partes.append(f"EXISTS (SELECT 1 FROM {tabela} x WHERE x.questao_id = qd.questao_id AND x.status = 'ok')")
    return "(" + " OR ".join(partes) + ")" if partes else "0"


def previa(con, nome):
    """Quantas questões a disciplina tem, quantas são de legislação e quantas sairiam com e sem a proteção."""
    garantir(con)
    leg = _de_legislacao(con)
    total, legislacao, ja_removidas = con.execute(
        f"""SELECT COUNT(*), SUM(CASE WHEN {leg} THEN 1 ELSE 0 END),
                   SUM(CASE WHEN EXISTS (SELECT 1 FROM questao_removida r WHERE r.questao_id = qd.questao_id
                                         AND r.motivo NOT LIKE ?) THEN 1 ELSE 0 END)
            FROM questao_disciplina qd JOIN disciplina d ON d.id = qd.disciplina_id WHERE d.nome = ?""",
        (PREFIXO + "%", nome)).fetchone()
    return {"disciplina": nome, "questoes": total or 0, "de_legislacao": legislacao or 0,
            "ja_removidas": ja_removidas or 0,
            "sairiam_protegendo": (total or 0) - (legislacao or 0), "sairiam_todas": total or 0}


def aplicar(con, nome=None):
    """Sincroniza `questao_removida` com as exclusões (todas ou só `nome`). Devolve {disciplina: removidas}."""
    garantir(con)
    leg = _de_legislacao(con)
    regras = con.execute("SELECT nome, proteger FROM disciplina_excluida" + (" WHERE nome = ?" if nome else ""),
                         (nome,) if nome else ()).fetchall()
    saida = {}
    for disc, proteger in regras:
        motivo = PREFIXO + disc
        con.execute("DELETE FROM questao_removida WHERE motivo = ?", (motivo,))
        con.execute(
            f"""INSERT OR IGNORE INTO questao_removida (questao_id, motivo)
                SELECT qd.questao_id, ? FROM questao_disciplina qd JOIN disciplina d ON d.id = qd.disciplina_id
                WHERE d.nome = ? {f'AND NOT {leg}' if proteger else ''}""", (motivo, disc))
        saida[disc] = con.execute("SELECT COUNT(*) FROM questao_removida WHERE motivo = ?", (motivo,)).fetchone()[0]
    con.commit()
    return saida


def excluir(con, nome, proteger=True):
    garantir(con)
    if not con.execute("SELECT 1 FROM disciplina WHERE nome = ?", (nome,)).fetchone():
        raise ValueError(f"disciplina desconhecida: {nome}")
    con.execute("INSERT OR REPLACE INTO disciplina_excluida (nome, proteger) VALUES (?, ?)", (nome, int(bool(proteger))))
    return {"removidas": aplicar(con, nome).get(nome, 0)}


def restaurar(con, nome):
    garantir(con)
    con.execute("DELETE FROM disciplina_excluida WHERE nome = ?", (nome,))
    n = con.execute("DELETE FROM questao_removida WHERE motivo = ?", (PREFIXO + nome,)).rowcount
    con.commit()
    return {"restauradas": n}


def listar(con):
    garantir(con)
    return [{"nome": r[0], "proteger": bool(r[1]), "excluida_em": r[2], "removidas": r[3]} for r in con.execute(
        """SELECT e.nome, e.proteger, e.excluida_em,
                  (SELECT COUNT(*) FROM questao_removida r WHERE r.motivo = ? || e.nome)
           FROM disciplina_excluida e ORDER BY e.nome""", (PREFIXO,))]


def aplicar_banco(caminho_db):
    """Para o pipeline: reaplica as exclusões depois de classificar as disciplinas das questões novas."""
    con = sqlite3.connect(str(caminho_db))
    con.execute("PRAGMA cache_size = -262144")      # 256 MB (ver limpeza.aplicar_banco)
    try:
        return aplicar(con)
    finally:
        con.close()
