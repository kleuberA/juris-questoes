"""Limpeza: achar e tirar as questões sem nenhuma lei nem artigo, separadas por quanto parecem jurídicas.

Candidata é a questão visível sem lei, artigo ou norma citada (nem como sugestão), que você não conferiu como certa nem
mandou manter. Os grupos vêm da classificação jurídica:
  nao       não jurídica
  duvida    o classificador não decidiu (ou ainda não rodou)
  juridica  é de Direito, mas sem lei identificada: doutrina, jurisprudência ou lei que o sistema não reconheceu.
            São muitas e quase sempre boas, por isso o app não as marca sozinho.

Remover não apaga: a questão vai para `questao_removida` com o MOTIVO, como nas outras remoções, e `restaurar` só mexe
nas desta tela. "Manter" tira a questão desta lista e a protege do filtro de áreas (`areas.py`).

Remoção automática (`aplicar`, ligada por padrão): depois de cada coleta, as do grupo `nao` saem sozinhas com o
MOTIVO_AUTO. Só elas: "em dúvida" e "jurídica sem lei" sempre esperam você. É refeita do zero a cada vez, então a questão
volta se a classificação mudar. Pela mesma chave saem, com o MOTIVO_FIGURA, as questões com imagem ou fórmula que não
citam lei (ver figuras.py), mesmo as em dúvida. Restaurar uma questão equivale a mandar manter: a próxima coleta não a tira de novo.
"""
import sqlite3

from .exclusoes import _existe
from .exclusoes import garantir as _garantir_removida

MOTIVO = "limpeza: sem lei nem artigo"
MOTIVO_AUTO = "automática: não jurídica"
MOTIVO_FIGURA = "automática: imagem ou fórmula"
MOTIVOS = (MOTIVO, MOTIVO_AUTO, MOTIVO_FIGURA)      # os que esta tela mostra e restaura
GRUPOS = ("nao", "duvida", "juridica")
ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_mantida (
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  mantida_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS limpeza_automatica (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  ligada INTEGER NOT NULL                -- sem linha: ligada
);
"""


class ListaMudou(ValueError):
    """A quantidade que a pessoa confirmou não é mais a do filtro."""


def garantir(con):
    _garantir_removida(con)
    con.executescript(ESQUEMA)


def _grupo(con):
    """SQL do grupo da questão `a.questao_id`."""
    if not _existe(con, "questao_juridica"):
        return "'duvida'"
    return ("(CASE (SELECT j.nivel FROM questao_juridica j WHERE j.questao_id = a.questao_id) "
            "WHEN 'nao' THEN 'nao' WHEN 'sim' THEN 'juridica' ELSE 'duvida' END)")


def _origem(con, q, ver):
    """FROM/WHERE da lista: 'candidatas', 'removidas' (por esta tela) ou 'mantidas', com os filtros do Mapa."""
    from .dados_api import _escopo
    sql, args = _escopo(q, removidas=ver == "removidas")
    mantida = "EXISTS (SELECT 1 FROM questao_mantida m WHERE m.questao_id = a.questao_id)"
    if ver == "removidas":
        return (sql + " AND EXISTS (SELECT 1 FROM questao_removida r WHERE r.questao_id = a.questao_id AND r.motivo IN (?, ?, ?))",
                [*args, *MOTIVOS])
    if ver == "mantidas":
        return f"{sql} AND {mantida}", args
    for tabela in ("questao_lei", "questao_artigo", "questao_norma"):
        if _existe(con, tabela):
            sql += f" AND NOT EXISTS (SELECT 1 FROM {tabela} x WHERE x.questao_id = a.questao_id)"
    return (f"{sql} AND NOT {mantida} AND NOT EXISTS (SELECT 1 FROM conferencia h WHERE h.questao_id = a.questao_id "
            "AND h.estado = 'ok')"), args


def _grupos(valor):
    pedidos = valor.split(",") if isinstance(valor, str) else (valor or [])
    grupos = [g for g in pedidos if g]
    if any(g not in GRUPOS for g in grupos):
        raise ValueError(f"grupo desconhecido (use {', '.join(GRUPOS)})")
    return grupos


def _no_grupo(con, grupos):
    return f" AND {_grupo(con)} IN ({','.join('?' * len(grupos))})"


def listar(con, q):
    """GET /api/dados/limpeza?<filtros>&ver&grupos&pagina"""
    from .dados_api import POR_PAGINA, resumo_das_questoes
    garantir(con)
    ver = q.get("ver") or "candidatas"
    if ver not in ("candidatas", "removidas", "mantidas"):
        raise ValueError("ver deve ser candidatas, removidas ou mantidas")
    contagens = {"automatica": automatica_ligada(con)}
    for v in ("candidatas", "removidas", "mantidas"):
        sql, args = _origem(con, q, v)
        if v == "candidatas":
            por_grupo = dict(con.execute(f"SELECT {_grupo(con)}, COUNT(DISTINCT a.questao_id) {sql} GROUP BY 1", args))
            contagens["grupos"] = {g: por_grupo.get(g, 0) for g in GRUPOS}
        else:
            contagens[v] = con.execute(f"SELECT COUNT(DISTINCT a.questao_id) {sql}", args).fetchone()[0]
    sql, args = _origem(con, q, ver)
    if ver == "candidatas":
        grupos = _grupos(q.get("grupos"))
        sql, args = sql + _no_grupo(con, grupos), [*args, *grupos]
        total = sum(contagens["grupos"][g] for g in set(grupos))
    else:
        total = contagens[ver]
    pagina = min(max(int(q.get("pagina") or 1), 1), max(1, -(-total // POR_PAGINA)))
    linhas = con.execute(
        f"""SELECT a.questao_id, {_grupo(con)}, MAX(d.nome),
                   (SELECT r.motivo FROM questao_removida r WHERE r.questao_id = a.questao_id) {sql} GROUP BY a.questao_id
            ORDER BY CASE {_grupo(con)} WHEN 'nao' THEN 0 WHEN 'duvida' THEN 1 ELSE 2 END, 3, 1 LIMIT ? OFFSET ?""",
        (*args, POR_PAGINA, (pagina - 1) * POR_PAGINA)).fetchall()
    itens = resumo_das_questoes(con, [r[0] for r in linhas])
    for item, r in zip(itens, linhas):
        item.update(grupo=r[1], disciplina=r[2], automatica=r[3] in (MOTIVO_AUTO, MOTIVO_FIGURA), figura=r[3] == MOTIVO_FIGURA)
    return {**contagens, "total": total, "pagina": pagina, "por_pagina": POR_PAGINA, "questoes": itens}


def _ids(corpo):
    ids = corpo.get("ids")
    if not (isinstance(ids, list) and ids and all(isinstance(i, str) for i in ids)):
        raise ValueError("ids deve ser uma lista com ao menos uma questão")
    return ids


def remover(con, corpo):
    """Tira as questões de `ids` ou, sem `ids`, todas as dos `grupos` no filtro. `esperadas` é a quantidade que a
    pessoa viu: se a lista mudou (uma coleta terminou), nada é removido. Só sai o que ainda é candidata."""
    garantir(con)
    filtros = {} if "ids" in corpo else {k: str(v) for k, v in (corpo.get("filtros") or {}).items() if v}
    sql, args = _origem(con, filtros, "candidatas")
    if "ids" in corpo:
        pedidas = set(_ids(corpo))
        ids = [i for i in pedidas if con.execute(f"SELECT 1 {sql} AND a.questao_id = ? LIMIT 1", (*args, i)).fetchone()]
    else:
        grupos = _grupos(corpo.get("grupos"))
        if not grupos:
            raise ValueError("escolha ao menos um grupo")
        ids = [r[0] for r in con.execute(f"SELECT DISTINCT a.questao_id {sql} {_no_grupo(con, grupos)}", (*args, *grupos))]
        if corpo.get("esperadas") != len(ids):
            raise ListaMudou(f"a lista mudou: agora são {len(ids)} questões. Confira de novo antes de remover")
    con.executemany("INSERT OR IGNORE INTO questao_removida (questao_id, motivo) VALUES (?, ?)", [(i, MOTIVO) for i in ids])
    con.commit()
    return {"afetadas": len(ids), "ids": ids}


def restaurar(con, corpo, proteger=True):
    """Devolve as questões de `ids` que saíram por esta tela e as marca como mantidas, para não saírem de novo sozinhas.
    `proteger=False` é o "Desfazer" logo após remover: volta ao que era."""
    garantir(con)
    voltam = [i for i in _ids(corpo) if con.execute(
        "DELETE FROM questao_removida WHERE questao_id = ? AND motivo IN (?, ?, ?)", (i, *MOTIVOS)).rowcount]
    if proteger:
        marcar_mantidas(con, voltam)
    con.commit()
    return {"afetadas": len(voltam)}


def marcar_mantidas(con, ids):
    """A pessoa quis estas questões de volta: nem a remoção automática nem o filtro de áreas as tira de novo."""
    garantir(con)
    con.executemany("INSERT OR IGNORE INTO questao_mantida (questao_id) SELECT id FROM questao WHERE id = ?",
                    [(i,) for i in ids])


def automatica_ligada(con):
    garantir(con)
    r = con.execute("SELECT ligada FROM limpeza_automatica WHERE id = 1").fetchone()
    return r is None or bool(r[0])


def aplicar(con):
    """Refaz a remoção automática: não jurídicas sem lei nem artigo e as com imagem ou fórmula que não citam lei.
    Devolve (quantas estão fora por não serem jurídicas, quantas por imagem ou fórmula).
    Disciplina de fora do Direito que você escolheu nas áreas de interesse não sai."""
    from . import areas
    garantir(con)
    # as fora das áreas voltam por um instante: a não jurídica sai por aqui, onde você a vê e restaura; áreas pega o resto
    con.execute("DELETE FROM questao_removida WHERE motivo IN (?, ?, ?)",
                (MOTIVO_AUTO, MOTIVO_FIGURA, areas.MOTIVO))
    if automatica_ligada(con) and _existe(con, "questao_juridica"):
        from . import figuras
        sql, args = _origem(con, {}, "candidatas")
        escolhida = ""
        quero = sorted((areas.escolhidas(con) or set()) - areas.JURIDICAS)
        if quero and _existe(con, "questao_disciplina"):
            escolhida = (" AND NOT EXISTS (SELECT 1 FROM questao_disciplina qx WHERE qx.questao_id = a.questao_id "
                         f"AND qx.disciplina_id IN ({','.join('?' * len(quero))}))")
            sql, args = sql + escolhida, [*args, *quero]
        con.execute(f"""INSERT OR IGNORE INTO questao_removida (questao_id, motivo)
                        SELECT DISTINCT a.questao_id, '{MOTIVO_AUTO}' {sql} {_no_grupo(con, ['nao'])}""", (*args, "nao"))
        restam = [r[0] for r in con.execute(
            "SELECT a.id FROM (SELECT id, id AS questao_id FROM questao) a "
            "WHERE NOT EXISTS (SELECT 1 FROM questao_removida r WHERE r.questao_id = a.questao_id) "
            "AND NOT EXISTS (SELECT 1 FROM questao_mantida m WHERE m.questao_id = a.questao_id) "
            "AND NOT EXISTS (SELECT 1 FROM conferencia h WHERE h.questao_id = a.questao_id AND h.estado = 'ok')"
            + escolhida, quero if escolhida else ())]
        con.executemany("INSERT OR IGNORE INTO questao_removida (questao_id, motivo) VALUES (?, ?)",
                        [(q, MOTIVO_FIGURA) for q in figuras.questoes(con, restam)])
    areas.aplicar(con)
    return tuple(con.execute("SELECT COUNT(*) FROM questao_removida WHERE motivo = ?", (m,)).fetchone()[0]
                 for m in (MOTIVO_AUTO, MOTIVO_FIGURA))


def aplicar_banco(caminho_db):
    con = sqlite3.connect(str(caminho_db))
    con.execute("PRAGMA cache_size = -262144")      # 256 MB: com os 2 MB de fábrica, relia as mesmas páginas (791 mil leituras; assim, 140 mil)
    try:
        return aplicar(con)
    finally:
        con.close()


def definir_automatica(con, corpo):
    """Liga ou desliga a remoção automática e aplica na hora."""
    if not isinstance(corpo.get("ligada"), bool):
        raise ValueError("ligada deve ser true ou false")
    garantir(con)
    con.execute("INSERT OR REPLACE INTO limpeza_automatica (id, ligada) VALUES (1, ?)", (int(corpo["ligada"]),))
    return {"afetadas": sum(aplicar(con)), "ligada": corpo["ligada"]}


def manter(con, corpo, manter=True):
    garantir(con)
    sql = ("INSERT OR IGNORE INTO questao_mantida (questao_id) SELECT id FROM questao WHERE id = ?" if manter
           else "DELETE FROM questao_mantida WHERE questao_id = ?")
    n = sum(con.execute(sql, (i,)).rowcount for i in _ids(corpo))
    con.commit()
    return {"afetadas": n}


ACOES = {"remover": remover, "restaurar": restaurar, "manter": manter,
         "desfazer_remover": lambda con, corpo: restaurar(con, corpo, False), "automatica": definir_automatica,
         "desfazer_manter": lambda con, corpo: manter(con, corpo, False)}


def api_post(con, corpo):
    """POST /api/dados/limpeza {acao, ids}, {acao: 'remover', filtros, grupos, esperadas} ou {acao: 'automatica', ligada}."""
    acao = ACOES.get(corpo.get("acao"))
    if acao is None:
        return {"erro": f"acao deve ser {', '.join(ACOES)}"}, 400
    try:
        return acao(con, corpo), 200
    except ListaMudou as exc:
        return {"erro": str(exc)}, 409
    except ValueError as exc:
        return {"erro": str(exc)}, 400
