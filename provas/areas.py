"""Áreas de interesse: o banco fica só com as questões das áreas que você quer.

A coleta traz a prova inteira (português, medicina, informática...). Este filtro tira do banco visível tudo que não é
das áreas escolhidas e é reaplicado a cada coleta. Padrão: todo o Direito e a legislação.

Nada é apagado: a questão vai para `questao_removida` com o motivo "fora das áreas de interesse" (o mesmo mecanismo
de remover no visualizador), some do app, do mapa, da revisão e do `exportar`, e volta se você mudar as áreas.

Quando a questão sai (na dúvida ela FICA, para você revisar):
  - a classificação jurídica diz "nao" (só diz isso com evidência de outro assunto) e a disciplina não é escolhida;
  - ou a disciplina foi confirmada pelo texto e não é escolhida. Com todo o Direito escolhido, a questão de
    legislação fica mesmo assim (Administração Pública que cobra a Lei 8.112); com áreas específicas ("só penal"),
    ela sai, porque é de outra área.
Questão que você conferiu como certa, ou mandou manter na tela de limpeza, nunca sai.
"""
import sqlite3

from .core.normalize import normalizar
from .enrich.disciplinas import DISCIPLINAS
from .exclusoes import _de_legislacao, _existe
from .exclusoes import garantir as _garantir_removida

MOTIVO = "fora das áreas de interesse"
PADRAO = "direito"
TUDO = "*"
ESQUEMA = """
CREATE TABLE IF NOT EXISTS area_interesse (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  areas TEXT NOT NULL                    -- 'direito', '*' (sem filtro) ou ids de disciplina separados por vírgula
);
"""
JURIDICAS = frozenset(d.id for d in DISCIPLINAS if d.juridica) | {"legislacao_educacional"}
GRUPOS = {g: frozenset(d.id for d in DISCIPLINAS if d.grupo == g) for g in {d.grupo for d in DISCIPLINAS}}


def garantir(con):
    _garantir_removida(con)
    con.executescript(ESQUEMA)


def resolver(nomes):
    """Ids das disciplinas pedidas. Aceita o id, o nome, um grupo ('direito', 'saude') ou um trecho do nome
    ('penal' = Direito Penal e Processual Penal)."""
    ids = set()
    for bruto in nomes:
        n = normalizar(bruto.replace("_", " "))
        if n in ("direito", "juridicas", "legislacao"):
            ids |= JURIDICAS
            continue
        exatas = {d.id for d in DISCIPLINAS if n in (normalizar(d.nome), normalizar(d.id.replace("_", " ")))}
        achadas = exatas or GRUPOS.get(n) or {d.id for d in DISCIPLINAS if n and n in normalizar(d.nome)}
        if not achadas:
            raise ValueError(f"área desconhecida: {bruto}")
        ids |= achadas
    return ids


def escolhidas(con):
    """Conjunto de disciplinas escolhidas, ou None se o filtro está desligado."""
    garantir(con)
    r = con.execute("SELECT areas FROM area_interesse WHERE id = 1").fetchone()
    valor = r[0] if r else PADRAO
    if valor == TUDO:
        return None
    return set(JURIDICAS) if valor == PADRAO else set(valor.split(","))


def definir(con, nomes):
    """Grava as áreas (lista de nomes; None ou ['tudo'] desliga o filtro) e aplica."""
    garantir(con)
    if nomes is None or [normalizar(n) for n in nomes] == ["tudo"]:
        valor = TUDO
    else:
        ids = resolver(nomes)
        if not ids:
            raise ValueError("informe ao menos uma área")
        valor = PADRAO if ids == JURIDICAS else ",".join(sorted(ids))
    con.execute("INSERT OR REPLACE INTO area_interesse (id, areas) VALUES (1, ?)", (valor,))
    from . import limpeza
    limpeza.aplicar(con)         # a remoção automática respeita as áreas escolhidas fora do Direito (e chama `aplicar`)
    return resumo(con)


def aplicar(con):
    """Sincroniza as remoções com as áreas escolhidas. Devolve {'fora': n, 'dentro': n}."""
    ids = escolhidas(con)
    con.execute("DELETE FROM questao_removida WHERE motivo = ?", (MOTIVO,))
    if ids is not None and _existe(con, "questao_disciplina"):
        marcas = ",".join("?" * len(ids))
        nao = ("EXISTS (SELECT 1 FROM questao_juridica j WHERE j.questao_id = q.id AND j.nivel = 'nao')"
               if _existe(con, "questao_juridica") else "0")
        protege = f"AND NOT {_de_legislacao(con)}" if ids >= JURIDICAS else ""
        conferida = ("AND NOT EXISTS (SELECT 1 FROM conferencia c WHERE c.questao_id = q.id AND c.estado = 'ok')"
                     if _existe(con, "conferencia") else "")
        if _existe(con, "questao_mantida"):          # "Manter" na tela de limpeza
            conferida += " AND NOT EXISTS (SELECT 1 FROM questao_mantida m WHERE m.questao_id = q.id)"
        con.execute(
            f"""INSERT OR IGNORE INTO questao_removida (questao_id, motivo)
                SELECT q.id, ? FROM questao q LEFT JOIN questao_disciplina qd ON qd.questao_id = q.id
                WHERE COALESCE(qd.disciplina_id, '') NOT IN ({marcas})
                  AND ({nao} OR (qd.status = 'ok' AND qd.disciplina_id IS NOT NULL {protege})) {conferida}""",
            (MOTIVO, *sorted(ids)))
    con.commit()
    return resumo(con)


def resumo(con):
    garantir(con)
    fora = con.execute("SELECT COUNT(*) FROM questao_removida WHERE motivo = ?", (MOTIVO,)).fetchone()[0]
    dentro = con.execute("SELECT COUNT(*) FROM questao WHERE id NOT IN (SELECT questao_id FROM questao_removida)"
                         ).fetchone()[0]
    return {"fora": fora, "dentro": dentro}


def situacao(con):
    """Para o app e o comando `areas`: disciplinas possíveis, quais estão escolhidas e o efeito."""
    ids = escolhidas(con)
    return {"filtro_ligado": ids is not None, "todo_o_direito": ids is not None and ids == JURIDICAS,
            "disciplinas": [{"id": d.id, "nome": d.nome, "grupo": d.grupo, "escolhida": ids is None or d.id in ids}
                            for d in DISCIPLINAS], **resumo(con)}


def aplicar_banco(caminho_db):
    con = sqlite3.connect(str(caminho_db))
    try:
        return aplicar(con)
    finally:
        con.close()
