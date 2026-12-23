"""API de leitura para o app (web/, Vite): provas, artigos e leis mais cobrados, questões, com os mesmos filtros.

    GET /api/dados/opcoes                      bancas, anos, leis e disciplinas (com contagens)
    GET /api/dados/provas?banca&ano&q          concursos, com cadernos, questões e quantas têm artigo `ok`
    GET /api/dados/cargos?concurso             cargos (cadernos) de um concurso
    GET /api/dados/resumo?<filtros>            números do recorte: questões, jurídicas, com lei/artigo `ok`...
    GET /api/dados/artigos?<filtros>&top       artigos mais cobrados (com o nome do artigo, a rubrica)
    GET /api/dados/leis?<filtros>&top          leis mais cobradas (inclui questões sem artigo)
    GET /api/dados/disciplinas?<filtros>       questões por disciplina no recorte
    GET /api/dados/evolucao?<filtros>&norma&artigo   questões por ano (de uma lei ou de um artigo)
    GET /api/dados/questoes?<filtros>&norma&artigo&pagina   questões do recorte (50 por página)
    GET /api/dados/limpeza?<filtros>&ver&grupos&pagina   questões sem lei nem artigo (limpeza.py)
    GET /api/dados/questao?id                  a questão inteira (a mesma da página de revisão)

<filtros>: banca, anos ("2024,2025"), concurso, cargo (exato), disciplina (exata), norma, revisar=1 (inclui as
sugestões, que ainda não foram conferidas). Sem revisar=1, só o que é `ok` (medido >= 90%) entra nas contagens.
Só leitura: nada aqui grava no banco.
"""
import sqlite3

POR_PAGINA = 50
TOP_PADRAO = 50
EXPR_ANO = "CAST(COALESCE(substr(c.data_aplicacao, 1, 4), k.ano) AS INTEGER)"
EXPR_CARGO = "COALESCE(g.nome_oficial, g.nome)"


def _anos(q):
    try:
        return [int(a) for a in (q.get("anos") or "").split(",") if a.strip()]
    except ValueError:
        return []


def _filtros_visao(q, com_norma=True, status=True):
    """WHERE para v_mapa_artigos / v_mapa_leis (colunas já com nome)."""
    onde, args = ["removida IS NULL"], []
    if status and q.get("revisar") != "1":
        onde.append("status = 'ok'")
    for campo, coluna in (("banca", "banca_id"), ("concurso", "concurso_id"), ("cargo", "cargo"),
                          ("disciplina", "disciplina")) + ((("norma", "norma_id"),) if com_norma else ()):
        if q.get(campo):
            onde.append(f"{coluna} = ?")
            args.append(q[campo])
    anos = _anos(q)
    if anos:
        onde.append(f"ano IN ({','.join('?' * len(anos))})")
        args += anos
    return " AND ".join(onde), args


def _escopo(q, removidas=False):
    """FROM/WHERE das questões do recorte (todas, com ou sem artigo); com `removidas`, só as que saíram do mapa."""
    sql = f"""FROM aplicacao a JOIN caderno c ON c.id = a.caderno_id JOIN concurso k ON k.id = c.concurso_id
             JOIN cargo g ON g.id = c.cargo_id
             LEFT JOIN questao_disciplina qd ON qd.questao_id = a.questao_id
             LEFT JOIN disciplina d ON d.id = qd.disciplina_id
             WHERE {'' if removidas else 'NOT'} EXISTS (SELECT 1 FROM questao_removida r WHERE r.questao_id = a.questao_id)
               AND NOT EXISTS (SELECT 1 FROM conferencia h WHERE h.questao_id = a.questao_id AND h.estado = 'erro')"""
    args = []
    for campo, coluna in (("banca", "k.banca_id"), ("concurso", "k.id"), ("cargo", EXPR_CARGO),
                          ("disciplina", "d.nome")):
        if q.get(campo):
            sql += f" AND {coluna} = ?"
            args.append(q[campo])
    anos = _anos(q)
    if anos:
        sql += f" AND {EXPR_ANO} IN ({','.join('?' * len(anos))})"
        args += anos
    return sql, args


def opcoes(con):
    bancas = [{"id": r[0], "nome": r[1], "concursos": r[2]} for r in con.execute(
        """SELECT b.id, b.nome, COUNT(k.id) FROM banca b LEFT JOIN concurso k ON k.banca_id = b.id
           GROUP BY b.id ORDER BY b.nome""")]
    anos = [r[0] for r in con.execute(
        f"""SELECT DISTINCT {EXPR_ANO} FROM caderno c JOIN concurso k ON k.id = c.concurso_id
            WHERE {EXPR_ANO} IS NOT NULL ORDER BY 1 DESC""")]
    leis = [{"id": r[0], "nome": r[1] or r[0], "sigla": r[2], "questoes": r[3]} for r in con.execute(
        """SELECT norma_id, MAX(norma_nome), MAX(norma_sigla), COUNT(DISTINCT questao_id) FROM v_mapa_leis
           WHERE status = 'ok' AND removida IS NULL GROUP BY 1 ORDER BY 4 DESC""")]
    disciplinas = [{"nome": r[0], "questoes": r[1]} for r in con.execute(
        """SELECT d.nome, COUNT(*) FROM questao_disciplina qd JOIN disciplina d ON d.id = qd.disciplina_id
           GROUP BY 1 ORDER BY 2 DESC""")]
    return {"bancas": bancas, "anos": anos, "leis": leis, "disciplinas": disciplinas}


def provas(con, q):
    onde, args = [], []
    if q.get("banca"):
        onde.append("k.banca_id = ?")
        args.append(q["banca"])
    anos = _anos(q) or ([int(q["ano"])] if (q.get("ano") or "").isdigit() else [])
    if anos:
        onde.append(f"{EXPR_ANO} IN ({','.join('?' * len(anos))})")
        args += anos
    if q.get("id"):
        onde.append("k.id = ?")
        args.append(q["id"])
    if q.get("q"):
        onde.append("""(k.nome LIKE ? OR k.orgao LIKE ? OR k.id LIKE ? OR EXISTS (SELECT 1 FROM cargo g2
                       WHERE g2.concurso_id = k.id AND COALESCE(g2.nome_oficial, g2.nome) LIKE ?))""")
        args += [f"%{q['q']}%"] * 4
    linhas = con.execute(
        f"""SELECT k.id, k.nome, k.banca_id, b.nome, k.orgao, MAX({EXPR_ANO}), COUNT(DISTINCT c.id),
                   COUNT(DISTINCT a.questao_id)
            FROM concurso k JOIN banca b ON b.id = k.banca_id JOIN caderno c ON c.concurso_id = k.id
            JOIN aplicacao a ON a.caderno_id = c.id {'WHERE ' + ' AND '.join(onde) if onde else ''}
            GROUP BY k.id ORDER BY 6 DESC, k.nome""", args).fetchall()
    # cobertura só das provas listadas, direto nas tabelas (as views juntam disciplina e aplicação: lento)
    ids = [r[0] for r in linhas]
    com_artigo, com_lei = {}, {}
    for i in range(0, len(ids), 500):
        lote = ids[i:i + 500]
        marca = ",".join("?" * len(lote))
        for tabela, destino in (("questao_artigo", com_artigo), ("questao_lei", com_lei)):
            destino.update(con.execute(
                f"""SELECT c.concurso_id, COUNT(DISTINCT x.questao_id) FROM {tabela} x
                    JOIN aplicacao a ON a.questao_id = x.questao_id JOIN caderno c ON c.id = a.caderno_id
                    WHERE x.status = 'ok' AND c.concurso_id IN ({marca})
                    AND NOT EXISTS (SELECT 1 FROM questao_removida r WHERE r.questao_id = x.questao_id)
                    AND NOT EXISTS (SELECT 1 FROM conferencia h WHERE h.questao_id = x.questao_id AND h.estado = 'erro')
                    GROUP BY 1""", lote))
    return {"provas": [{"id": r[0], "nome": r[1], "banca": r[2], "banca_nome": r[3], "orgao": r[4], "ano": r[5],
                        "cadernos": r[6], "questoes": r[7], "com_artigo": com_artigo.get(r[0], 0),
                        "com_lei": com_lei.get(r[0], 0)} for r in linhas]}


def cargos(con, q):
    return {"cargos": [{"cargo": r[0], "cadernos": r[1], "questoes": r[2]} for r in con.execute(
        f"""SELECT {EXPR_CARGO}, COUNT(DISTINCT c.id), COUNT(DISTINCT a.questao_id)
            FROM caderno c JOIN cargo g ON g.id = c.cargo_id JOIN aplicacao a ON a.caderno_id = c.id
            WHERE c.concurso_id = ? GROUP BY 1 ORDER BY 1""", (q.get("concurso", ""),))]}


def resumo(con, q):
    sql, args = _escopo(q)
    questoes, concursos, cadernos = con.execute(
        f"SELECT COUNT(DISTINCT a.questao_id), COUNT(DISTINCT k.id), COUNT(DISTINCT c.id) {sql}", args).fetchone()
    juridicas = None        # banco em que a classificação jurídica ainda não rodou
    if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'questao_juridica'").fetchone():
        juridicas = con.execute(
            f"""SELECT COUNT(DISTINCT a.questao_id) {sql} AND EXISTS (SELECT 1 FROM questao_juridica j
                WHERE j.questao_id = a.questao_id AND j.nivel = 'sim')""", args).fetchone()[0]
    sem_norma = dict(q, norma="")
    w, wa = _filtros_visao(sem_norma)
    com_lei = con.execute(f"SELECT COUNT(DISTINCT questao_id) FROM v_mapa_leis WHERE {w}", wa).fetchone()[0]
    com_artigo = con.execute(f"SELECT COUNT(DISTINCT questao_id) FROM v_mapa_artigos WHERE {w}", wa).fetchone()[0]
    artigos = con.execute(f"SELECT COUNT(DISTINCT norma_id || '|' || artigo) FROM v_mapa_artigos WHERE {w}",
                          wa).fetchone()[0]
    return {"questoes": questoes, "concursos": concursos, "cadernos": cadernos, "juridicas": juridicas,
            "com_lei": com_lei, "com_artigo": com_artigo, "artigos_distintos": artigos,
            "inclui_sugestoes": q.get("revisar") == "1"}


def _rubricas(con, pares):
    if not pares or not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'norma_dispositivo'").fetchone():
        return {}           # sem o texto das leis baixado: sem o nome do artigo
    saida = {}
    for n, a in pares:
        r = con.execute("""SELECT rubrica, texto FROM norma_dispositivo WHERE norma_id = ? AND artigo = ?
                           ORDER BY seq LIMIT 1""", (n, a)).fetchone()
        if r:
            saida[(n, a)] = (r[0], " ".join((r[1] or "").split())[:220])
    return saida


def artigos(con, q):
    w, args = _filtros_visao(q)
    top = min(int(q.get("top") or TOP_PADRAO), 500)
    linhas = con.execute(
        f"""SELECT norma_id, MAX(norma_nome), MAX(norma_sigla), artigo, COUNT(DISTINCT questao_id),
                   COUNT(DISTINCT CASE WHEN status = 'ok' THEN questao_id END), COUNT(DISTINCT concurso_id),
                   COUNT(DISTINCT cargo), MIN(ano), MAX(ano)
            FROM v_mapa_artigos WHERE {w} GROUP BY norma_id, artigo
            ORDER BY 5 DESC, 7 DESC, norma_id, artigo LIMIT ?""", (*args, top)).fetchall()
    total = con.execute(f"SELECT COUNT(DISTINCT questao_id) FROM v_mapa_artigos WHERE {w}", args).fetchone()[0]
    rub = _rubricas(con, [(r[0], r[3]) for r in linhas])
    return {"total_questoes": total, "artigos": [
        {"norma": r[0], "norma_nome": r[1] or r[0], "sigla": r[2], "artigo": r[3], "questoes": r[4], "ok": r[5],
         "concursos": r[6], "cargos": r[7], "de": r[8], "ate": r[9],
         "rubrica": rub.get((r[0], r[3]), (None, None))[0], "texto": rub.get((r[0], r[3]), (None, None))[1]}
        for r in linhas]}


def leis(con, q):
    w, args = _filtros_visao(q)
    top = min(int(q.get("top") or TOP_PADRAO), 500)
    linhas = con.execute(
        f"""SELECT norma_id, MAX(norma_nome), MAX(norma_sigla), COUNT(DISTINCT questao_id),
                   COUNT(DISTINCT concurso_id), MIN(ano), MAX(ano)
            FROM v_mapa_leis WHERE {w} GROUP BY norma_id ORDER BY 4 DESC, norma_id LIMIT ?""", (*args, top)).fetchall()
    wa, aa = _filtros_visao(q)
    com_artigo = dict(con.execute(f"""SELECT norma_id, COUNT(DISTINCT questao_id) FROM v_mapa_artigos WHERE {wa}
                                      GROUP BY 1""", aa))
    total = con.execute(f"SELECT COUNT(DISTINCT questao_id) FROM v_mapa_leis WHERE {w}", args).fetchone()[0]
    return {"total_questoes": total, "leis": [
        {"norma": r[0], "nome": r[1] or r[0], "sigla": r[2], "questoes": r[3], "com_artigo": com_artigo.get(r[0], 0),
         "concursos": r[4], "de": r[5], "ate": r[6]} for r in linhas]}


def disciplinas(con, q):
    """Questões por disciplina no recorte, com quantas são de legislação: é o que guia tirar o ruído (exclusoes.py)."""
    from . import exclusoes
    sql, args = _escopo(dict(q, disciplina=""))
    jur = ("EXISTS (SELECT 1 FROM questao_juridica j WHERE j.questao_id = a.questao_id AND j.nivel = 'sim')"
           if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'questao_juridica'").fetchone() else "0")
    lei = ("EXISTS (SELECT 1 FROM questao_lei x WHERE x.questao_id = a.questao_id AND x.status = 'ok')"
           if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'questao_lei'").fetchone() else "0")
    linhas = con.execute(
        f"""SELECT d.nome, COUNT(DISTINCT a.questao_id),
                   COUNT(DISTINCT CASE WHEN {jur} THEN a.questao_id END),
                   COUNT(DISTINCT CASE WHEN {lei} THEN a.questao_id END)
            {sql} GROUP BY 1 ORDER BY 2 DESC""", args).fetchall()
    return {"disciplinas": [{"nome": r[0] or "(sem disciplina)", "questoes": r[1], "juridicas": r[2], "com_lei": r[3],
                             "sem_disciplina": r[0] is None} for r in linhas],
            "excluidas": exclusoes.listar(con)}


def previa_exclusao(con, q):
    from . import exclusoes
    return exclusoes.previa(con, q.get("disciplina", ""))


def areas_de_interesse(con, q):
    from . import areas
    return areas.situacao(con)


def limpeza(con, q):
    from . import limpeza as modulo
    return modulo.listar(con, q)


def evolucao(con, q):
    if q.get("artigo"):
        w, args = _filtros_visao(q)
        w += " AND artigo = ?"
        args.append(q["artigo"])
        visao = "v_mapa_artigos"
    else:
        w, args = _filtros_visao(q)
        visao = "v_mapa_leis"
    return {"anos": [{"ano": r[0], "questoes": r[1]} for r in con.execute(
        f"SELECT ano, COUNT(DISTINCT questao_id) FROM {visao} WHERE {w} GROUP BY 1 ORDER BY 1", args)]}


def resumo_das_questoes(con, ids):
    """Uma linha por questão para as listas do app, na ordem de `ids`."""
    itens = []
    for qid in ids:
        e = con.execute("SELECT enunciado FROM questao WHERE id = ?", (qid,)).fetchone()
        ap = con.execute(f"""SELECT k.nome, k.banca_id, {EXPR_ANO}, {EXPR_CARGO}, a.numero
                             FROM aplicacao a JOIN caderno c ON c.id = a.caderno_id JOIN concurso k ON
                             k.id = c.concurso_id JOIN cargo g ON g.id = c.cargo_id WHERE a.questao_id = ?
                             ORDER BY 3 DESC LIMIT 1""", (qid,)).fetchone()
        arts = [{"norma": r[0], "artigo": r[1], "fonte": r[2], "status": r[3]} for r in con.execute(
            """SELECT norma_id, artigo, fonte, status FROM questao_artigo WHERE questao_id = ?
               ORDER BY status = 'ok' DESC, confianca DESC LIMIT 4""", (qid,))]
        itens.append({"id": qid, "resumo": " ".join((e[0] if e else "").split())[:260],
                      "concurso": ap[0] if ap else None, "banca": ap[1] if ap else None, "ano": ap[2] if ap else None,
                      "cargo": ap[3] if ap else None, "numero": ap[4] if ap else None, "artigos": arts})
    return itens


def questoes(con, q):
    pagina = max(int(q.get("pagina") or 1), 1)
    if q.get("norma"):
        w, args = _filtros_visao(q)
        visao = "v_mapa_artigos" if q.get("artigo") else "v_mapa_leis"
        if q.get("artigo"):
            w += " AND artigo = ?"
            args.append(q["artigo"])
        base = f"FROM {visao} WHERE {w}"
        ids_sql = f"SELECT DISTINCT questao_id {base}"
    else:
        sql, args = _escopo(q)
        ids_sql = f"SELECT DISTINCT a.questao_id {sql}"
    total = con.execute(f"SELECT COUNT(*) FROM ({ids_sql})", args).fetchone()[0]
    ids = [r[0] for r in con.execute(f"{ids_sql} ORDER BY 1 LIMIT ? OFFSET ?",
                                     (*args, POR_PAGINA, (pagina - 1) * POR_PAGINA))]
    return {"total": total, "pagina": pagina, "por_pagina": POR_PAGINA, "questoes": resumo_das_questoes(con, ids)}


ROTAS = {"previa_exclusao": previa_exclusao, "areas": areas_de_interesse, "limpeza": limpeza, "opcoes": lambda con, q: opcoes(con), "provas": provas, "cargos": cargos, "resumo": resumo,
         "artigos": artigos, "leis": leis, "disciplinas": disciplinas, "evolucao": evolucao, "questoes": questoes}


def api_post(con, rota, corpo):
    """POST /api/dados/disciplina {nome, acao: excluir|restaurar, proteger}: tira (ou devolve) uma disciplina do mapa.
    POST /api/dados/areas {areas: [ids ou nomes] | null}: define as áreas de interesse (null desliga o filtro).
    POST /api/dados/limpeza: tira questões sem lei nem artigo (ver limpeza.py)."""
    from . import areas, exclusoes
    if rota == "/api/dados/areas":
        pedidas = corpo.get("areas")
        if pedidas is not None and not (isinstance(pedidas, list) and pedidas and all(isinstance(a, str) for a in pedidas)):
            return {"erro": "areas deve ser uma lista com ao menos uma área, ou null"}, 400
        try:
            return areas.definir(con, pedidas), 200
        except ValueError as exc:
            return {"erro": str(exc)}, 400
    if rota == "/api/dados/limpeza":
        from . import limpeza as modulo
        return modulo.api_post(con, corpo)
    if rota != "/api/dados/disciplina":
        return {"erro": "rota desconhecida"}, 404
    nome = str(corpo.get("nome") or "")
    try:
        if corpo.get("acao") == "excluir":
            return exclusoes.excluir(con, nome, proteger=corpo.get("proteger", True) is not False), 200
        if corpo.get("acao") == "restaurar":
            return exclusoes.restaurar(con, nome), 200
    except ValueError as exc:
        return {"erro": str(exc)}, 400
    return {"erro": "acao deve ser excluir ou restaurar"}, 400


def api_get(con, rota, q):
    nome = rota.rsplit("/", 1)[-1]
    try:
        if nome == "questao":
            from .revisao import questao
            d = questao(con, q.get("id", ""))
            return (d, 200) if d else ({"erro": "questão não encontrada"}, 404)
        if nome in ROTAS:
            return ROTAS[nome](con, q), 200
    except sqlite3.OperationalError as exc:
        return {"erro": f"rode antes: python -m provas inferir-artigos ({exc})"}, 409
    except ValueError as exc:
        return {"erro": f"parâmetro inválido: {exc}"}, 400
    return {"erro": "rota desconhecida"}, 404
