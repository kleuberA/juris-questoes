"""Revisão dos artigos de lei de cada questão, na tela Revisão do app (comando `revisar`).

    python -m provas revisar            # abre http://127.0.0.1:8765/#/revisao

Para cada questão do mapa a tela (web/src/Revisao.tsx) mostra o enunciado, as alternativas (a certa em destaque), as citações
achadas no texto, os artigos sugeridos com o TEXTO da lei e a página do PDF. Você marca cada sugestão como
certa ou errada, acrescenta o artigo que faltou ou diz que a questão não cobra artigo de lei. As decisões ficam em
`questao_artigo_revisao` e mandam no mapa (enrich/mapa.aplicar_revisoes): confirmado vira `ok`, negado sai.

As revisões também medem o algoritmo: revisando em ordem aleatória (amostra sem escolha), `metricas` dá a
precisão de cada fonte (citado, transcrição, BM25...), que o painel mostra ao lado das medições automáticas.
"""
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict

from .core.normalize import normalizar
from .enrich import desatualizada

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_artigo_revisao (
  questao_id TEXT NOT NULL REFERENCES questao(id) ON DELETE CASCADE,
  norma_id TEXT NOT NULL, artigo TEXT NOT NULL,     -- '' e '' na linha "sem artigo de lei"
  decisao TEXT NOT NULL CHECK (decisao IN ('certo', 'errado', 'sem_artigo')),
  fonte_sugerida TEXT,                -- de onde veio a sugestão (NULL: acrescentado por você)
  status_sugerido TEXT,               -- ok | revisar, como estava antes da revisão
  aleatoria INTEGER NOT NULL DEFAULT 0,   -- revisada na ordem aleatória (vale como amostra para medir)
  revisado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (questao_id, norma_id, artigo)
);
CREATE TABLE IF NOT EXISTS questao_artigo_revisao_historico (   -- para desfazer: como estava antes de cada gravação
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  questao_id TEXT NOT NULL,
  anterior TEXT NOT NULL,             -- JSON: as linhas de questao_artigo_revisao da questão antes da mudança
  em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  desfeito INTEGER NOT NULL DEFAULT 0
);
"""
COLUNAS_REVISAO = ("questao_id", "norma_id", "artigo", "decisao", "fonte_sugerida", "status_sugerido", "aleatoria",
                   "revisado_em")
LIMITE_TEXTO_ARTIGO = 4000
CANDIDATOS_EXTRAS = 4       # além do que está no mapa, os seguintes do BM25 (para trocar com um clique)


def garantir(con):
    from .enrich import mapa, vizinhos
    mapa._garantir_etapas(con)
    con.executescript(vizinhos.ESQUEMA)
    con.executescript(ESQUEMA)


def texto_do_artigo(con, norma, artigo):
    """Texto vigente do artigo (caput, parágrafos, incisos), na ordem da lei; a redação revogada fica de fora."""
    linhas = con.execute("""SELECT texto, rubrica, vigente FROM norma_dispositivo WHERE norma_id=? AND artigo=?
                            ORDER BY seq""", (norma, str(artigo))).fetchall()
    vigentes = [r for r in linhas if r[2] != 0] or linhas
    rubrica = next((r[1] for r in vigentes if r[1]), None)
    texto = "\n".join(r[0] for r in vigentes)
    return {"texto": texto[:LIMITE_TEXTO_ARTIGO] + ("…" if len(texto) > LIMITE_TEXTO_ARTIGO else ""),
            "rubrica": rubrica, "tem_texto": bool(linhas)}


def _artigos_em_ordem(con, norma):
    return [r[0] for r in con.execute("""SELECT artigo FROM norma_dispositivo WHERE norma_id=?
                                         GROUP BY artigo ORDER BY MIN(seq)""", (norma,))]


def ler_artigo(con, norma, artigo):
    """Texto do artigo com o que a página precisa para navegar na lei: seção, artigos vizinhos e o link
    do Planalto (âncora #artN, a que o Planalto usa na maioria das leis)."""
    r = texto_do_artigo(con, norma, artigo)
    ordem = _artigos_em_ordem(con, norma)
    i = ordem.index(artigo) if artigo in ordem else None
    secao = con.execute("SELECT secao FROM norma_dispositivo WHERE norma_id=? AND artigo=? AND secao IS NOT NULL "
                        "ORDER BY seq LIMIT 1", (norma, artigo)).fetchone()
    url = con.execute("SELECT url FROM norma_fonte WHERE norma_id=?", (norma,)).fetchone() \
        if con.execute("SELECT 1 FROM sqlite_master WHERE name='norma_fonte'").fetchone() else None
    ancora = re.sub(r"[^0-9a-z]", "", (artigo or "").lower())      # 48-A -> #art48a, como no Planalto
    return {**r, "norma": norma, "artigo": artigo, "secao": secao[0] if secao else None,
            "anterior": ordem[i - 1] if i else None,
            "proximo": ordem[i + 1] if i is not None and i + 1 < len(ordem) else None,
            "url": (url[0] + (f"#art{ancora}" if ancora else "")) if url else None}


_INDICES = {}           # norma -> (nº de dispositivos, Indice): montar o índice de uma lei grande leva ~0,3 s
RESULTADOS_BUSCA = 12
PESO_LITERAL = 0.6      # trecho transcrito pesa mais que vocabulário: é a evidência mais forte (92% medido)


def _indice(con, norma):
    from .enrich.alinhamento import Indice
    n = con.execute("SELECT COUNT(*) FROM norma_dispositivo WHERE norma_id=?", (norma,)).fetchone()[0]
    guardado = _INDICES.get(norma)
    if not guardado or guardado[0] != n:
        guardado = _INDICES[norma] = (n, Indice(con, [norma]))
    return guardado[1]


def normas_da_questao(con, qid):
    """Leis em que faz sentido procurar: as citadas e as das sugestões, na ordem de confiança."""
    vistas = []
    for (n,) in con.execute("""SELECT norma_id FROM questao_norma WHERE questao_id=? ORDER BY confianca DESC""", (qid,)):
        vistas.append(n)
    for (n,) in con.execute("""SELECT norma_id FROM questao_artigo WHERE questao_id=? UNION ALL
                               SELECT norma_id FROM questao_artigo_inferido WHERE questao_id=?""", (qid, qid)):
        vistas.append(n)
    tem_texto = {r[0] for r in con.execute("SELECT DISTINCT norma_id FROM norma_dispositivo")}
    return [n for n in dict.fromkeys(vistas) if n and n in tem_texto]


def texto_da_questao(con, qid):
    """Enunciado + alternativa certa: o mesmo texto que a inferência usa."""
    q = con.execute("SELECT enunciado, alt_correta_ordem FROM questao WHERE id=?", (qid,)).fetchone()
    if not q:
        return ""
    certa = con.execute("SELECT texto FROM alternativa WHERE questao_id=? AND ordem=?", (qid, q[1])).fetchone()
    return f"{q[0]} {certa[0] if certa else ''}"


def buscar(con, normas, texto, n=RESULTADOS_BUSCA):
    """Artigos das `normas` mais parecidos com `texto` (um trecho que você selecionou, palavras digitadas ou a
    questão inteira). Junta duas medidas, como a inferência: o trecho transcrito (trincas de palavras em comum
    com algum dispositivo) e o vocabulário (BM25 por artigo). Se o texto for "art. 121", o artigo vem primeiro."""
    from .enrich.alinhamento import palavras, trincas
    ws = palavras(texto)
    qsh = trincas(ws)
    candidatos = {}            # (norma, artigo) -> dict
    for norma in normas:
        idx = _indice(con, norma)
        for s in idx.ranking(texto, {norma}, n * 3):
            candidatos[(norma, s.artigo)] = {"bm25": s.score, "trincas": 0, "literal": 0.0}
        hits = Counter(k for s in qsh for k in idx.por_trinca[norma].get(s, ()))
        melhor_disp = {}
        for k, h in hits.items():
            art, ush, txt = idx.unidades[norma][k]
            score = h / max(min(len(qsh), len(ush)), 1)
            c = candidatos.setdefault((norma, art), {"bm25": 0.0, "trincas": 0, "literal": 0.0})
            if (h, score) > (c["trincas"], c["literal"]):
                c["trincas"], c["literal"] = h, round(score, 3)
                melhor_disp[art] = txt
        for (nn, art), c in candidatos.items():
            if nn == norma:
                c["trecho"] = melhor_disp.get(art)
    pedido = normalizar_artigo(texto) if re.match(r"(?i)\s*art(igo)?s?\.?\s*\d", texto or "") else None
    topo = max((c["bm25"] for c in candidatos.values()), default=0) or 1
    for c in candidatos.values():
        c["bm25"] /= topo            # o maior entre todas as leis vale 1 (não o maior de cada lei)
        lit = c["literal"] if c["trincas"] >= 2 else 0.0      # uma trinca só casa por acaso
        c["nota"] = round(PESO_LITERAL * lit + (1 - PESO_LITERAL) * c["bm25"], 3)
    if pedido:
        for norma in normas:
            if texto_do_artigo(con, norma, pedido)["tem_texto"]:
                candidatos.setdefault((norma, pedido), {"bm25": 0.0, "trincas": 0, "literal": 0.0})["nota"] = 9.0
    ordem = sorted(candidatos.items(), key=lambda kv: -kv[1]["nota"])[:n]
    nomes = {r[0]: r[1] for r in con.execute("SELECT id, COALESCE(nome, sigla, id) FROM norma")}
    saida = []
    for (norma, art), c in ordem:
        t = texto_do_artigo(con, norma, art)
        trecho = c.get("trecho") or _melhor_paragrafo(t["texto"], set(ws))
        saida.append({"norma": norma, "nome": nomes.get(norma, norma), "artigo": art, "rubrica": t["rubrica"],
                      "nota": min(c["nota"], 1.0), "bm25": round(c["bm25"], 3), "trincas": c["trincas"],
                      "literal": c["literal"], "trecho": (trecho or "")[:600], "pedido": c["nota"] >= 9})
    return {"termos": sorted(set(ws)), "resultados": saida}


def _melhor_paragrafo(texto, termos):
    from .enrich.alinhamento import palavras
    partes = [p for p in (texto or "").split("\n") if p.strip()]
    return max(partes, key=lambda p: len(termos & set(palavras(p))), default="")


def _filtrar(con, f):
    """ids das questões do mapa que passam nos filtros (dicionário vindo da query string)."""
    onde, args = ["v.removida IS NULL"], []
    if f.get("status") in ("ok", "revisar"):
        onde.append("v.status = ?")
        args.append(f["status"])
    for campo, coluna in (("fonte", "v.fonte"), ("norma", "v.norma_id"), ("banca", "v.banca_id")):
        if f.get(campo):
            onde.append(f"{coluna} = ?")
            args.append(f[campo])
    if f.get("ano"):
        onde.append("v.ano = ?")
        args.append(int(f["ano"]))
    for campo, coluna in (("disciplina", "v.disciplina"), ("cargo", "v.cargo")):
        if f.get(campo):
            onde.append(f"{coluna} LIKE ?")
            args.append(f"%{f[campo]}%")
    if f.get("artigo"):
        onde.append("v.artigo = ?")
        args.append(f["artigo"])
    if f.get("desatualizada"):
        onde.append("EXISTS (SELECT 1 FROM questao_desatualizada d WHERE d.questao_id = v.questao_id)")
    ids = [r[0] for r in con.execute(f"SELECT DISTINCT v.questao_id FROM v_mapa_artigos v WHERE {' AND '.join(onde)}",
                                     args)]
    revisadas = {r[0] for r in con.execute("SELECT DISTINCT questao_id FROM questao_artigo_revisao")}
    so_do_mapa = any(f.get(k) for k in ("status", "fonte", "norma", "banca", "ano", "disciplina", "cargo", "artigo",
                                        "desatualizada"))
    if f.get("situacao") != "pendentes" and not so_do_mapa:
        no_mapa = set(ids)       # "sem artigo de lei" tira a questão do mapa, mas ela continua revisada
        ids += sorted(q for q in revisadas if q not in no_mapa)
    if f.get("situacao") == "pendentes":
        ids = [i for i in ids if i not in revisadas]
    elif f.get("situacao") == "revisadas":
        ids = [i for i in ids if i in revisadas]
    return ids, revisadas


def fila(con, f):
    """{'total', 'itens': [...]} da fila de revisão. `ordem`: aleatoria (amostra para medir; semente fixa,
    a mesma fila volta igual) ou cobrados (artigos mais cobrados primeiro)."""
    ids, revisadas = _filtrar(con, f)
    if f.get("ordem") == "cobrados":
        peso = defaultdict(int)
        for q, n, a in con.execute("SELECT questao_id, norma_id, artigo FROM questao_artigo"):
            peso[(n, a)] += 1
        art = defaultdict(list)
        for q, n, a in con.execute("SELECT questao_id, norma_id, artigo FROM questao_artigo"):
            art[q].append(peso[(n, a)])
        ids.sort(key=lambda q: -max(art.get(q, [0])))
    else:
        # sorteio por questão (não embaralha a lista): a ordem não muda quando as já revisadas saem da fila
        semente = int(f.get("semente") or 1)
        ids.sort(key=lambda q: hashlib.md5(f"{semente}:{q}".encode()).digest())
    total = len(ids)
    ini, lim = int(f.get("inicio") or 0), min(int(f.get("limite") or 100), 500)
    pagina_ids = ids[ini:ini + lim]
    if not pagina_ids:
        return {"total": total, "itens": []}
    marcas = ",".join("?" * len(pagina_ids))
    textos = {r[0]: r[1] for r in con.execute(f"SELECT id, enunciado FROM questao WHERE id IN ({marcas})", pagina_ids)}
    artigos = defaultdict(list)
    for r in con.execute(f"""SELECT x.questao_id, x.norma_id, COALESCE(n.sigla, n.nome, x.norma_id), x.artigo, x.status
                             FROM questao_artigo x LEFT JOIN norma n ON n.id = x.norma_id
                             WHERE x.questao_id IN ({marcas})""", pagina_ids):
        artigos[r[0]].append({"norma": r[1], "nome": r[2], "artigo": r[3], "status": r[4]})
    return {"total": total, "itens": [
        {"id": q, "resumo": " ".join((textos.get(q) or "").split())[:140], "artigos": artigos.get(q, []),
         "revisada": q in revisadas} for q in pagina_ids]}


def questao(con, qid):
    """Tudo que a página precisa para revisar uma questão."""
    q = con.execute("SELECT * FROM questao WHERE id=?", (qid,)).fetchone()
    if q is None:
        return None
    alts = [r[0] for r in con.execute("SELECT texto FROM alternativa WHERE questao_id=? ORDER BY ordem", (qid,))]
    ap = con.execute("""SELECT a.caderno_id, a.numero, a.letras_json, a.gabarito_status, k.nome AS concurso,
                               CAST(COALESCE(substr(c.data_aplicacao, 1, 4), k.ano) AS INTEGER) AS ano,
                               COALESCE(g.nome_oficial, g.nome) AS cargo
                        FROM aplicacao a JOIN caderno c ON c.id = a.caderno_id JOIN concurso k ON k.id = c.concurso_id
                        JOIN cargo g ON g.id = c.cargo_id WHERE a.questao_id = ? ORDER BY c.id LIMIT 1""",
                     (qid,)).fetchone()
    import json
    ordens = json.loads(ap["letras_json"]) if ap else list(range(len(alts)))
    alternativas = [{"letra": chr(65 + i), "texto": alts[o] if o < len(alts) else "",
                     "correta": o == q["alt_correta_ordem"]} for i, o in enumerate(ordens)]
    nomes = {r[0]: (r[1] or r[0]) for r in con.execute("SELECT id, COALESCE(nome, sigla) FROM norma")}
    citadas = [{"id": r[0], "nome": nomes.get(r[0], r[0])}
               for r in con.execute("SELECT norma_id FROM questao_norma WHERE questao_id=? ORDER BY confianca DESC", (qid,))]
    funcoes = {}
    try:        # cobrado ou só contexto do caso (enrich/interpretacao.py)
        funcoes = {r[0]: (r[1], r[2]) for r in con.execute(
            "SELECT seq, funcao, motivo FROM questao_dispositivo_funcao WHERE questao_id=?", (qid,))}
    except sqlite3.OperationalError:
        pass
    citacoes = [{"norma": r[0], "nome": nomes.get(r[0], r[0]) if r[0] else None, "artigo": r[1], "papel": r[2],
                 "trecho": r[3], "status": r[4], "funcao": funcoes.get(r[5], (None, None))[0],
                 "motivo": funcoes.get(r[5], (None, None))[1]} for r in con.execute(
        """SELECT norma_id, artigo, papel, trecho, status, seq FROM questao_dispositivo WHERE questao_id=?
           ORDER BY seq""", (qid,))]
    decisoes = {(r[0], r[1]): r[2] for r in con.execute(
        "SELECT norma_id, artigo, decisao FROM questao_artigo_revisao WHERE questao_id=?", (qid,))}
    sugestoes, vistos = [], set()

    viz = con.execute("""SELECT v.norma_id, v.artigo, v.status, v.similaridade, v.vizinho_id, v.regra, q.enunciado
                         FROM questao_artigo_vizinho v JOIN questao q ON q.id = v.vizinho_id
                         WHERE v.questao_id=?""", (qid,)).fetchone()
    parecida = {"id": viz[4], "similaridade": viz[3], "regra": viz[5],
                "resumo": " ".join((viz[6] or "").split())[:220]} if viz else None

    def sugerir(norma, artigo, fonte, status, no_mapa, revisado=0):
        chave = (norma, str(artigo))
        if not norma or not artigo:
            return
        if chave in vistos:          # já sugerido por outra fonte: só registra que a questão parecida concorda
            if parecida and viz and chave == (viz[0], viz[1]):
                next(s for s in sugestoes if (s["norma"], s["artigo"]) == chave)["parecida"] = parecida
            return
        vistos.add(chave)
        sugestoes.append({"norma": norma, "nome": nomes.get(norma, norma), "artigo": str(artigo), "fonte": fonte,
                          "status": status, "no_mapa": no_mapa, "revisado": bool(revisado),
                          "decisao": decisoes.get(chave), **texto_do_artigo(con, norma, artigo),
                          "parecida": parecida if viz and chave == (viz[0], viz[1]) else None})

    for r in con.execute("""SELECT norma_id, artigo, fonte, status, revisado FROM questao_artigo WHERE questao_id=?
                            ORDER BY status = 'ok' DESC, confianca DESC""", (qid,)):
        sugerir(r[0], r[1], r[2], r[3], True, r[4])
    if viz:
        sugerir(viz[0], viz[1], "inferido_vizinho", viz[2], False)
    for r in con.execute("""SELECT norma_id, artigo, papel, status FROM questao_dispositivo
                            WHERE questao_id=? AND artigo IS NOT NULL ORDER BY seq""", (qid,)):
        sugerir(r[0], r[1], "citado" if r[2] != "distrator" else "citado_distrator", r[3], False)
    for r in con.execute("""SELECT norma_id, artigo, metodo, status FROM questao_artigo_inferido
                            WHERE questao_id=? ORDER BY rank LIMIT ?""", (qid, CANDIDATOS_EXTRAS + 1)):
        sugerir(r[0], r[1], f"inferido_{r[2]}", r[3], False)
    for (norma, artigo), d in decisoes.items():      # acrescentados por você
        if norma and d == "certo":
            sugerir(norma, artigo, "revisado", "ok", True, 1)
    disc = con.execute("""SELECT d.nome FROM questao_disciplina x JOIN disciplina d ON d.id = x.disciplina_id
                          WHERE x.questao_id=?""", (qid,)).fetchone()
    return {"id": qid, "enunciado": q["enunciado"], "texto_apoio": q["texto_apoio"], "alternativas": alternativas,
            "anulada": bool(ap and ap["gabarito_status"] == "anulada"), "disciplina": disc[0] if disc else None,
            "aplicacao": dict(ap) if ap else None, "normas_citadas": citadas, "citacoes": citacoes,
            "sugestoes": sugestoes, "sem_artigo": ("", "") in decisoes,
            "desatualizada": desatualizada.da_questao(con, qid)}


def _sugeridas(con, qid):
    """(norma, artigo) -> (fonte, status) de tudo que foi sugerido para a questão (para medir cada fonte)."""
    sugeridas = {(r[0], r[1]): (r[2], r[3]) for r in con.execute(
        "SELECT norma_id, artigo, fonte, status FROM questao_artigo WHERE questao_id=?", (qid,))}
    for r in con.execute("SELECT norma_id, artigo, metodo, status FROM questao_artigo_inferido WHERE questao_id=?", (qid,)):
        sugeridas.setdefault((r[0], r[1]), (f"inferido_{r[2]}", r[3]))
    for r in con.execute("SELECT norma_id, artigo, status FROM questao_artigo_vizinho WHERE questao_id=?", (qid,)):
        sugeridas.setdefault((r[0], r[1]), ("inferido_vizinho", r[2]))
    for r in con.execute("""SELECT norma_id, artigo, papel, status FROM questao_dispositivo
                            WHERE questao_id=? AND artigo IS NOT NULL""", (qid,)):
        sugeridas.setdefault((r[0], r[1]), ("citado" if r[2] != "distrator" else "citado_distrator", r[3]))
    return sugeridas


def _guardar_historico(con, qid):
    anteriores = [dict(zip(COLUNAS_REVISAO, r)) for r in con.execute(
        f"SELECT {', '.join(COLUNAS_REVISAO)} FROM questao_artigo_revisao WHERE questao_id=?", (qid,))]
    con.execute("INSERT INTO questao_artigo_revisao_historico (questao_id, anterior) VALUES (?, ?)",
                (qid, json.dumps(anteriores, ensure_ascii=False)))


def decidir(con, qid, corpo):
    """Grava as decisões de uma questão (substitui as anteriores) e refaz o mapa dela.
    corpo: {"decisoes": [{"norma", "artigo", "decisao": "certo"|"errado"}], "sem_artigo": bool, "aleatoria": bool}"""
    if con.execute("SELECT 1 FROM questao WHERE id=?", (qid,)).fetchone() is None:
        raise ValueError("questão não existe")
    sugeridas = _sugeridas(con, qid)
    normas = {r[0] for r in con.execute("SELECT id FROM norma")}
    aleatoria = int(bool(corpo.get("aleatoria")))
    linhas = []
    if corpo.get("sem_artigo"):
        linhas.append((qid, "", "", "sem_artigo", None, None, aleatoria))
    for d in corpo.get("decisoes") or []:
        norma, artigo = str(d.get("norma") or ""), normalizar_artigo(d.get("artigo"))
        if d.get("decisao") not in ("certo", "errado") or not artigo or norma not in normas:
            raise ValueError(f"decisão inválida: {d}")
        fonte, status = sugeridas.get((norma, artigo), (None, None))
        linhas.append((qid, norma, artigo, d["decisao"], fonte, status, aleatoria))
    with con:
        _guardar_historico(con, qid)
        con.execute("DELETE FROM questao_artigo_revisao WHERE questao_id=?", (qid,))
        con.executemany("""INSERT OR REPLACE INTO questao_artigo_revisao (questao_id, norma_id, artigo, decisao,
                           fonte_sugerida, status_sugerido, aleatoria) VALUES (?,?,?,?,?,?,?)""", linhas)
    return len(linhas)


def desfazer(con):
    """Volta a última gravação ainda não desfeita. Devolve o id da questão, ou None se não há o que desfazer."""
    r = con.execute("""SELECT id, questao_id, anterior FROM questao_artigo_revisao_historico
                       WHERE desfeito = 0 ORDER BY id DESC LIMIT 1""").fetchone()
    if not r:
        return None
    hid, qid, anterior = r
    with con:
        con.execute("DELETE FROM questao_artigo_revisao WHERE questao_id=?", (qid,))
        con.executemany(f"INSERT INTO questao_artigo_revisao ({', '.join(COLUNAS_REVISAO)}) VALUES "
                        f"({', '.join('?' * len(COLUNAS_REVISAO))})",
                        [tuple(x[c] for c in COLUNAS_REVISAO) for x in json.loads(anterior)])
        con.execute("UPDATE questao_artigo_revisao_historico SET desfeito = 1 WHERE id = ?", (hid,))
    return qid


# ---------------------------------------------------------------- em lote ---
def artigos_pendentes(con, limite=60):
    """Artigos com mais sugestões ainda não revisadas: revisar um artigo de uma vez (o texto da lei é o mesmo)."""
    return [{"norma": r[0], "nome": r[1], "artigo": r[2], "pendentes": r[3], "ok": r[4]} for r in con.execute(
        """SELECT x.norma_id, COALESCE(n.nome, x.norma_id), x.artigo,
                  SUM(x.status = 'revisar'), SUM(x.status = 'ok')
           FROM questao_artigo x LEFT JOIN norma n ON n.id = x.norma_id
           WHERE NOT EXISTS (SELECT 1 FROM questao_artigo_revisao r WHERE r.questao_id = x.questao_id)
             AND NOT EXISTS (SELECT 1 FROM questao_removida d WHERE d.questao_id = x.questao_id)
             AND NOT EXISTS (SELECT 1 FROM conferencia h WHERE h.questao_id = x.questao_id AND h.estado = 'erro')
           GROUP BY 1, 2, 3 HAVING SUM(x.status = 'revisar') > 0 ORDER BY 4 DESC, 5 DESC LIMIT ?""", (limite,))]


def lote(con, norma, artigo, limite=300):
    """As questões do mapa com esse artigo, com a alternativa certa e a decisão que já existir."""
    itens = []
    for qid, fonte, status, enun, correta in con.execute(
            """SELECT x.questao_id, x.fonte, x.status, q.enunciado, q.alt_correta_ordem FROM questao_artigo x
               JOIN questao q ON q.id = x.questao_id WHERE x.norma_id = ? AND x.artigo = ?
               AND NOT EXISTS (SELECT 1 FROM questao_removida d WHERE d.questao_id = x.questao_id)
             AND NOT EXISTS (SELECT 1 FROM conferencia h WHERE h.questao_id = x.questao_id AND h.estado = 'erro')
               ORDER BY x.confianca DESC, x.questao_id LIMIT ?""", (norma, artigo, limite)).fetchall():
        alt = con.execute("SELECT texto FROM alternativa WHERE questao_id=? AND ordem=?", (qid, correta)).fetchone()
        dec = con.execute("SELECT decisao FROM questao_artigo_revisao WHERE questao_id=? AND norma_id=? AND artigo=?",
                          (qid, norma, artigo)).fetchone()
        itens.append({"id": qid, "enunciado": " ".join((enun or "").split())[-700:],
                      "correta": (alt[0] if alt else "")[:400], "fonte": fonte, "status": status,
                      "decisao": dec[0] if dec else None})
    nome = con.execute("SELECT COALESCE(nome, id) FROM norma WHERE id=?", (norma,)).fetchone()
    return {**ler_artigo(con, norma, artigo), "nome": nome[0] if nome else norma, "itens": itens}


def decidir_um(con, qid, norma, artigo, decisao):
    """Decide um artigo de uma questão sem mexer nas outras decisões dela (revisão em lote). `decisao`: certo,
    errado ou None (apaga). Revisão em lote não é amostra aleatória: não mede as fontes."""
    if decisao not in ("certo", "errado", None):
        raise ValueError(f"decisão inválida: {decisao}")
    if con.execute("SELECT 1 FROM questao WHERE id=?", (qid,)).fetchone() is None:
        raise ValueError("questão não existe")
    fonte, status = _sugeridas(con, qid).get((norma, artigo), (None, None))
    with con:
        _guardar_historico(con, qid)
        con.execute("DELETE FROM questao_artigo_revisao WHERE questao_id=? AND norma_id=? AND artigo=?",
                    (qid, norma, artigo))
        if decisao:
            con.execute("""INSERT INTO questao_artigo_revisao (questao_id, norma_id, artigo, decisao, fonte_sugerida,
                           status_sugerido, aleatoria) VALUES (?,?,?,?,?,?,0)""",
                        (qid, norma, artigo, decisao, fonte, status))


# ---------------------------------------------------------------- backup ---
def exportar(con):
    """Todas as decisões, com o começo do enunciado (para conferir a questão se o id mudar)."""
    linhas = [dict(zip(COLUNAS_REVISAO, r)) for r in con.execute(
        f"SELECT {', '.join(COLUNAS_REVISAO)} FROM questao_artigo_revisao ORDER BY questao_id")]
    textos = {r[0]: r[1] for r in con.execute(
        "SELECT id, substr(enunciado, 1, 120) FROM questao WHERE id IN (SELECT questao_id FROM questao_artigo_revisao)")}
    for x in linhas:
        x["enunciado_inicio"] = " ".join((textos.get(x["questao_id"]) or "").split())
    from datetime import datetime
    return {"versao": 1, "exportado_em": datetime.now().isoformat(timespec="seconds"), "revisoes": linhas}


def importar(con, dados):
    """Grava as decisões de um backup (as que já existem são substituídas). Questão que não está no banco é
    pulada. Devolve {'importadas', 'puladas'}."""
    existe = {r[0] for r in con.execute("SELECT id FROM questao")}
    ok, pulado = [], 0
    for x in dados.get("revisoes", []):
        if x.get("questao_id") not in existe or x.get("decisao") not in ("certo", "errado", "sem_artigo"):
            pulado += 1
            continue
        ok.append(tuple(x.get(c) for c in COLUNAS_REVISAO))
    with con:
        con.executemany(f"INSERT OR REPLACE INTO questao_artigo_revisao ({', '.join(COLUNAS_REVISAO)}) VALUES "
                        f"(?,?,?,?,?,?,COALESCE(?,0),COALESCE(?,CURRENT_TIMESTAMP))", ok)
    return {"importadas": len(ok), "puladas": pulado}


def gravar_backup(con, caminho_db):
    """Cópia automática das decisões ao lado do banco (data/revisoes_backup.json), a cada gravação."""
    from pathlib import Path
    destino = Path(caminho_db).with_name("revisoes_backup.json")
    tmp = destino.with_suffix(".tmp")
    tmp.write_text(json.dumps(exportar(con), ensure_ascii=False, indent=0), encoding="utf-8")
    tmp.replace(destino)
    return destino


def normalizar_artigo(a):
    """'Art. 5º' -> '5'; '121-A' fica; '' -> ''."""
    t = normalizar(str(a or "")).replace(" ", "")
    t = t.removeprefix("artigo").removeprefix("arts").removeprefix("art")
    m = re.match(r"(\d+)(?:o|º)?(-?[a-z])?", t)
    return (m.group(1) + ("-" + m.group(2).strip("-").upper() if m.group(2) else "")) if m else ""


def metricas(con):
    """Precisão de cada fonte de sugestão segundo as suas revisões: total e só a amostra aleatória (a que mede
    sem viés: na ordem que você escolhe, você tende a revisar o duvidoso)."""
    saida = []
    for fonte, status, aleatoria, certo, errado in con.execute(
            """SELECT fonte_sugerida, status_sugerido, aleatoria, SUM(decisao='certo'), SUM(decisao='errado')
               FROM questao_artigo_revisao WHERE fonte_sugerida IS NOT NULL GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"""):
        n = certo + errado
        saida.append({"fonte": fonte, "status": status, "aleatoria": bool(aleatoria), "certas": certo, "erradas": errado,
                      "precisao": round(certo / n, 3) if n else None})
    resumo = con.execute("""SELECT COUNT(DISTINCT questao_id), SUM(decisao='sem_artigo'),
                                   SUM(decisao='certo' AND fonte_sugerida IS NULL) FROM questao_artigo_revisao""").fetchone()
    return {"por_fonte": saida, "questoes_revisadas": resumo[0] or 0, "sem_artigo": resumo[1] or 0,
            "acrescentados": resumo[2] or 0}


def opcoes(con):
    """Valores para os filtros da página."""
    return {
        "normas": [{"id": r[0], "nome": r[1], "n": r[2]} for r in con.execute(
            """SELECT x.norma_id, COALESCE(n.nome, x.norma_id), COUNT(DISTINCT x.questao_id) FROM questao_artigo x
               LEFT JOIN norma n ON n.id = x.norma_id GROUP BY 1 ORDER BY 3 DESC""")],
        "todas_normas": [{"id": r[0], "nome": r[1]} for r in con.execute(
            """SELECT n.id, COALESCE(n.nome, n.id) FROM norma n
               WHERE EXISTS (SELECT 1 FROM norma_dispositivo d WHERE d.norma_id = n.id) ORDER BY 2""")],
        "fontes": [r[0] for r in con.execute("SELECT DISTINCT fonte FROM questao_artigo ORDER BY 1")],
        "bancas": [r[0] for r in con.execute("SELECT id FROM banca ORDER BY 1")],
        "anos": [r[0] for r in con.execute("SELECT DISTINCT ano FROM v_mapa_artigos WHERE ano IS NOT NULL ORDER BY 1 DESC")],
    }


def api_get(con, rota, q):
    """Rotas GET /api/revisao/*; devolve (objeto, status)."""
    if rota == "/api/revisao/fila":
        return fila(con, q), 200
    if rota == "/api/revisao/questao":
        r = questao(con, q.get("id", ""))
        return (r, 200) if r else ({"erro": "questão não encontrada"}, 404)
    if rota == "/api/revisao/artigo":
        return ler_artigo(con, q.get("norma", ""), normalizar_artigo(q.get("artigo"))), 200
    if rota == "/api/revisao/buscar":
        qid = q.get("id", "")
        if q.get("norma") == "*":       # todas: ~8 s na 1ª vez (monta os índices), depois instantâneo
            normas = [r[0] for r in con.execute("SELECT DISTINCT norma_id FROM norma_dispositivo")]
        else:
            normas = [q["norma"]] if q.get("norma") else normas_da_questao(con, qid)
        if not normas:
            return {"termos": [], "resultados": [], "aviso": "escolha uma lei: a questão não cita nenhuma com texto baixado"}, 200
        texto = (q.get("q") or "").strip() or texto_da_questao(con, qid)
        return {**buscar(con, normas, texto), "normas": normas}, 200
    if rota == "/api/revisao/pendentes":
        return {"artigos": artigos_pendentes(con)}, 200
    if rota == "/api/revisao/lote":
        return lote(con, q.get("norma", ""), normalizar_artigo(q.get("artigo"))), 200
    if rota == "/api/revisao/metricas":
        return metricas(con), 200
    if rota == "/api/revisao/opcoes":
        return opcoes(con), 200
    return {"erro": "rota desconhecida"}, 404


def api_post(con, caminho_db, rota, corpo):
    from .enrich.mapa import construir
    try:
        if rota == "/api/revisao/decidir":
            resposta = {"gravadas": decidir(con, str(corpo.get("id") or ""), corpo), "id": str(corpo.get("id") or "")}
        elif rota == "/api/revisao/lote":
            norma, artigo = str(corpo.get("norma") or ""), normalizar_artigo(corpo.get("artigo"))
            for d in corpo.get("decisoes") or []:
                decidir_um(con, str(d.get("id") or ""), norma, artigo, d.get("decisao"))
            resposta = {"gravadas": len(corpo.get("decisoes") or [])}
        elif rota == "/api/revisao/desfazer":
            qid = desfazer(con)
            if qid is None:
                return {"erro": "nada para desfazer"}, 409
            resposta = {"id": qid}
        else:
            return {"erro": "rota desconhecida"}, 404
    except ValueError as exc:
        return {"erro": str(exc)}, 422
    construir(caminho_db)          # o mapa reflete a decisão na hora
    gravar_backup(con, caminho_db)
    qid = resposta.get("id")
    return {"ok": True, **resposta, "questao": questao(con, qid) if qid else None, "metricas": metricas(con)}, 200
