"""Mapa visual de uma lei (comando `lei`): a estrutura da lei (títulos, capítulos, seções), cada artigo pintado
pelo número de questões que o cobram e, ao clicar, o texto do artigo com as questões.

    python -m provas lei                     # abre http://127.0.0.1:8765/lei.html (escolha a lei na página)
    python -m provas lei --norma cf:1988     # já abre na Constituição

Os dados vêm do mapa (enrich/mapa.py): `v_mapa_artigos` (questão x artigo, com fonte e status) e `v_mapa_leis`
(questão x lei, inclusive sem artigo). A página filtra no navegador (banca, anos, cargo, só confiáveis), por isso
`estrutura` manda linhas compactas em vez de contagens prontas. Rotas em servidor.py: /lei.html e /api/lei/*.
"""
import re
import sqlite3

from .revisao import ler_artigo

LIMITE_QUESTOES = 200


def normas(con):
    """Leis com texto ou no mapa, com quantas questões as cobram (ok) e quantas têm artigo identificado."""
    com_texto = {r[0]: r[1] for r in con.execute("SELECT norma_id, COUNT(DISTINCT artigo) FROM norma_dispositivo GROUP BY 1")}
    lei_ok = dict(con.execute("SELECT norma_id, COUNT(DISTINCT questao_id) FROM questao_lei WHERE status='ok' GROUP BY 1"))
    art_ok = dict(con.execute("SELECT norma_id, COUNT(DISTINCT questao_id) FROM questao_artigo WHERE status='ok' GROUP BY 1"))
    nomes = {r[0]: (r[1], r[2]) for r in con.execute("SELECT id, COALESCE(nome, id), sigla FROM norma")}
    ids = set(com_texto) | set(lei_ok)
    saida = [{"id": n, "nome": nomes.get(n, (n, None))[0], "sigla": nomes.get(n, (n, None))[1],
              "artigos_texto": com_texto.get(n, 0), "questoes": lei_ok.get(n, 0), "com_artigo": art_ok.get(n, 0)}
             for n in ids]
    saida.sort(key=lambda x: (-x["questoes"], x["nome"]))
    return saida


def _num(artigo):
    m = re.match(r"(\d+)(?:-([A-Z]+))?", artigo or "")
    return (int(m.group(1)), m.group(2) or "") if m else (10 ** 6, artigo or "")


def estrutura(con, norma):
    """Tudo que a página precisa para desenhar o mapa de uma lei e filtrar no navegador."""
    nome = con.execute("SELECT COALESCE(nome, id), sigla FROM norma WHERE id=?", (norma,)).fetchone()
    url = con.execute("SELECT url FROM norma_fonte WHERE norma_id=?", (norma,)).fetchone() \
        if con.execute("SELECT 1 FROM sqlite_master WHERE name='norma_fonte'").fetchone() else None
    secoes, pos_secao, artigos, pos_art = [], {}, [], {}
    for art, secao, rubrica, vigente in con.execute(
            """SELECT artigo, (SELECT secao FROM norma_dispositivo d2 WHERE d2.norma_id = d.norma_id
                                AND d2.artigo = d.artigo AND d2.secao IS NOT NULL ORDER BY seq LIMIT 1),
                      (SELECT rubrica FROM norma_dispositivo d3 WHERE d3.norma_id = d.norma_id
                                AND d3.artigo = d.artigo AND d3.rubrica IS NOT NULL ORDER BY seq LIMIT 1),
                      MAX(vigente)
               FROM norma_dispositivo d WHERE norma_id = ? GROUP BY artigo ORDER BY MIN(seq)""", (norma,)):
        secao = secao or "(sem título)"
        if secao not in pos_secao:
            pos_secao[secao] = len(secoes)
            secoes.append(secao)
        pos_art[art] = len(artigos)
        artigos.append({"a": art, "s": pos_secao[secao], "r": rubrica, "v": int(bool(vigente))})
    dic = {"bancas": [], "cargos": [], "concursos": []}
    pos = {k: {} for k in dic}

    def idx(tipo, valor):
        valor = valor or "(sem)"
        if valor not in pos[tipo]:
            pos[tipo][valor] = len(dic[tipo])
            dic[tipo].append(valor)
        return pos[tipo][valor]

    qids, qpos = [], {}

    def qi(q):
        if q not in qpos:
            qpos[q] = len(qids)
            qids.append(q)
        return qpos[q]

    desat = {(r[0], r[1]) for r in con.execute(
        "SELECT questao_id, artigo FROM questao_desatualizada WHERE norma_id=?", (norma,))} \
        if con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_desatualizada'").fetchone() else set()
    fora = []           # artigos do mapa que não estão no texto baixado (revogados, renumerados, erro de leitura)
    linhas_art = []     # [artigo, questão, ok, banca, ano, cargo, desatualizada]
    for q, art, status, banca, ano, cargo in con.execute(
            """SELECT DISTINCT questao_id, artigo, status, banca_id, ano, cargo FROM v_mapa_artigos
               WHERE norma_id = ? AND removida IS NULL""", (norma,)):
        if art not in pos_art:
            pos_art[art] = len(artigos)
            artigos.append({"a": art, "s": -1, "r": None, "v": 0})
            fora.append(art)
        linhas_art.append([pos_art[art], qi(q), int(status == "ok"), idx("bancas", banca), ano, idx("cargos", cargo),
                           int((q, art) in desat)])
    linhas_lei = []     # [questão, ok, banca, ano, cargo, fonte]
    fontes = {"citada": 0, "artigo": 1, "inferida": 2}
    for q, status, fonte, banca, ano, cargo in con.execute(
            """SELECT DISTINCT questao_id, status, fonte, banca_id, ano, cargo FROM v_mapa_leis
               WHERE norma_id = ? AND removida IS NULL""", (norma,)):
        linhas_lei.append([qi(q), int(status == "ok"), idx("bancas", banca), ano, idx("cargos", cargo),
                           fontes.get(fonte, 0)])
    return {"norma": norma, "nome": nome[0] if nome else norma, "sigla": nome[1] if nome else None,
            "url": url[0] if url else None, "secoes": secoes, "artigos": artigos, "fora_do_texto": sorted(fora, key=_num),
            "dic": dic, "linhas_art": linhas_art, "linhas_lei": linhas_lei, "n_questoes": len(qids)}


def _rotulo(par, inc, ali):
    if ali:
        return f"alínea {ali}"
    if inc:
        return f"inciso {inc}"
    if par:
        return "parágrafo único" if par == "unico" else f"§ {par}"
    return "caput"


def _aplicacoes(con, qid):
    return [{"concurso": r[0], "ano": r[1], "cargo": r[2], "banca": r[3]} for r in con.execute(
        """SELECT DISTINCT k.nome, CAST(COALESCE(substr(c.data_aplicacao, 1, 4), k.ano) AS INTEGER),
                  COALESCE(g.nome_oficial, g.nome), k.banca_id
           FROM aplicacao a JOIN caderno c ON c.id = a.caderno_id JOIN concurso k ON k.id = c.concurso_id
           JOIN cargo g ON g.id = c.cargo_id WHERE a.questao_id = ? ORDER BY 2 DESC LIMIT 6""", (qid,))]


def _questao_curta(con, qid):
    q = con.execute("SELECT enunciado, texto_apoio, alt_correta_ordem FROM questao WHERE id=?", (qid,)).fetchone()
    if not q:
        return None
    alt = con.execute("SELECT texto FROM alternativa WHERE questao_id=? AND ordem=?", (qid, q[2])).fetchone()
    return {"id": qid, "enunciado": q[0], "apoio": (q[1] or "")[:1500], "correta": alt[0] if alt else None,
            "aplicacoes": _aplicacoes(con, qid)}


def artigo(con, norma, art):
    """Texto do artigo por dispositivo (com a nota de alteração e o que está revogado) e as questões que o cobram."""
    base = ler_artigo(con, norma, art)
    dispositivos = [{"rotulo": _rotulo(r[0], r[1], r[2]), "texto": r[3], "vigente": bool(r[4]), "nota": r[5]}
                    for r in con.execute("""SELECT paragrafo, inciso, alinea, texto, vigente, nota FROM norma_dispositivo
                                            WHERE norma_id=? AND artigo=? ORDER BY seq""", (norma, art))]
    desat = {}
    if con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_desatualizada'").fetchone():
        from .enrich.normas import rotulo
        desat = {r[0]: {"motivo": r[1], "ano_prova": r[2], "ano_mudanca": r[3],
                        "alterado_por": (rotulo(r[4]) or r[4]) if r[4] else None, "dispositivos": r[5]}
                 for r in con.execute("""SELECT questao_id, motivo, ano_prova, ano_mudanca, alterado_por, dispositivos
                                         FROM questao_desatualizada WHERE norma_id=? AND artigo=?""", (norma, art))}
    questoes = []
    for qid, fonte, status, revisado in con.execute(
            """SELECT x.questao_id, x.fonte, x.status, x.revisado FROM questao_artigo x
               WHERE x.norma_id=? AND x.artigo=?
               AND NOT EXISTS (SELECT 1 FROM questao_removida r WHERE r.questao_id = x.questao_id)
               AND NOT EXISTS (SELECT 1 FROM conferencia h WHERE h.questao_id = x.questao_id AND h.estado = 'erro')
               ORDER BY x.status = 'ok' DESC, x.revisado DESC, x.questao_id LIMIT ?""", (norma, art, LIMITE_QUESTOES)):
        q = _questao_curta(con, qid)
        if q:
            questoes.append({**q, "fonte": fonte, "status": status, "revisado": bool(revisado),
                             "desatualizada": desat.get(qid)})
    return {**base, "dispositivos": dispositivos, "questoes": questoes}


def sem_artigo(con, norma, limite=LIMITE_QUESTOES):
    """Questões que cobram a lei mas sem artigo identificado dela (citam só a lei, ou lei provável)."""
    saida = []
    for qid, fonte, status in con.execute(
            """SELECT x.questao_id, x.fonte, x.status FROM questao_lei x WHERE x.norma_id=?
               AND NOT EXISTS (SELECT 1 FROM questao_artigo a WHERE a.questao_id = x.questao_id AND a.norma_id = x.norma_id)
               AND NOT EXISTS (SELECT 1 FROM questao_removida r WHERE r.questao_id = x.questao_id)
               AND NOT EXISTS (SELECT 1 FROM conferencia h WHERE h.questao_id = x.questao_id AND h.estado = 'erro')
               ORDER BY x.status = 'ok' DESC, x.questao_id LIMIT ?""", (norma, limite)):
        q = _questao_curta(con, qid)
        if q:
            saida.append({**q, "fonte": fonte, "status": status})
    total = con.execute("""SELECT COUNT(*) FROM questao_lei x WHERE x.norma_id=? AND NOT EXISTS
                           (SELECT 1 FROM questao_artigo a WHERE a.questao_id = x.questao_id AND a.norma_id = x.norma_id)""",
                        (norma,)).fetchone()[0]
    return {"total": total, "questoes": saida}


def api_get(con, rota, q):
    try:
        if rota == "/api/lei/normas":
            return {"normas": normas(con)}, 200
        if rota == "/api/lei/estrutura":
            return estrutura(con, q.get("norma", "")), 200
        if rota == "/api/lei/artigo":
            from .revisao import normalizar_artigo
            return artigo(con, q.get("norma", ""), normalizar_artigo(q.get("artigo"))), 200
        if rota == "/api/lei/sem_artigo":
            return sem_artigo(con, q.get("norma", "")), 200
    except sqlite3.OperationalError as exc:
        return {"erro": f"rode antes: python -m provas inferir-artigos ({exc})"}, 409
    return {"erro": "rota desconhecida"}, 404
