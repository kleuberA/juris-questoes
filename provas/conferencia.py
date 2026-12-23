"""API da tela de conferência (GET /api/conf/*, POST /api/conf/*).

A tela serve para um trabalho só: abrir cada questão que o leitor de PDF extraiu, comparar com a página do PDF
e dizer "está certa" ou "tem erro". O que ela precisa do banco:

  resumo     saúde da base por banca/concurso e andamento da conferência
  opcoes     bancas e concursos para os filtros
  cadernos   uma linha por caderno lido, com os alertas do leitor
  questoes   a lista filtrável (uma linha por questão, no caderno em que ela aparece primeiro)
  questao    a questão inteira + os sinais de que algo pode estar errado
  conferir   grava "conferida" ou "com erro" (e o tipo do erro)

A unidade da lista é a questão, não a aplicação: a mesma questão cai nos tipos 1-4 e em vários cargos, e conferir
quatro vezes o mesmo texto é perda de tempo. O PDF mostrado é o do primeiro caderno (ou o que você escolher).
"""
import json
import re
import sqlite3
from pathlib import Path

from . import confianca, correcao, limpeza

POR_PAGINA = 40
TIPOS_DE_ERRO = ("enunciado", "alternativas", "gabarito", "figura", "cargo", "outro")
ESTADOS = ("ok", "erro", "pendente")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS conferencia (
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  estado TEXT NOT NULL,                    -- ok | erro
  tipo TEXT NOT NULL DEFAULT '',           -- enunciado | alternativas | gabarito | figura | cargo | outro
  nota TEXT NOT NULL DEFAULT '',
  conferida_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_caderno_concurso ON caderno(concurso_id);
CREATE INDEX IF NOT EXISTS ix_questao_qa ON questao(qa_status);
"""


def garantir(con):
    con.executescript(ESQUEMA)
    confianca.garantir(con)


# ---------------------------------------------------------------- filtros

def _inteiro(valor, padrao=None):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return padrao


def _filtros(q):
    """(cláusulas, argumentos, tabelas usadas). Só entram no SQL as junções que algum filtro pede: a lista sem
    filtro varre 106 mil aplicações e cada junção a mais custa segundos."""
    w, args, usa = ["1=1"], [], set()

    def pede(*tabelas):
        usa.update(tabelas)
    if q.get("banca"):
        pede("d", "o"); w.append("o.banca_id = ?"); args.append(q["banca"])
    if q.get("concurso"):
        pede("d"); w.append("d.concurso_id = ?"); args.append(q["concurso"])
    if _inteiro(q.get("caderno")) is not None:
        w.append("a.caderno_id = ?"); args.append(_inteiro(q["caderno"]))
    if q.get("status") in ("ok", "revisar"):
        pede("qs"); w.append("qs.qa_status = ?"); args.append(q["status"])
    if q.get("motivo"):
        pede("qs"); w.append("(',' || qs.qa_motivo || ',') LIKE ?"); args.append(f"%,{q['motivo']},%")
    if q.get("disciplina") == "-":
        pede("qs"); w.append("qs.disciplina_id IS NULL")
    elif q.get("disciplina"):
        pede("qs"); w.append("qs.disciplina_id = ?"); args.append(q["disciplina"])
    conf = q.get("conf")
    if conf == "pendente":
        pede("cf"); w.append("cf.questao_id IS NULL")
    elif conf in ("ok", "erro"):
        pede("cf"); w.append("cf.estado = ?"); args.append(conf)
    if q.get("selo") in confianca.SELOS:
        w.append("a.questao_id IN (SELECT questao_id FROM questao_confianca WHERE selo = ?)"); args.append(q["selo"])
    if q.get("prova") in confianca.MOTIVOS:
        w.append("a.questao_id IN (SELECT questao_id FROM questao_confianca WHERE motivos LIKE ?)")
        args.append(f'%"{q["prova"]}"%')
    gab = q.get("gab")
    if gab == "sem":
        w.append("a.letra IS NULL AND a.gabarito_status != 'anulada'")
    elif gab == "anulada":
        w.append("a.gabarito_status = 'anulada'")
    elif gab == "preliminar":
        w.append("a.letra IS NOT NULL AND a.caderno_id IN (SELECT id FROM caderno WHERE gabarito_situacao = 'preliminar')")
    elif gab == "duvida":
        w.append("a.caderno_id IN (SELECT id FROM caderno WHERE gabarito_vinculo IN ('media', 'baixa'))")
    if q.get("fig") == "1":
        w.append("a.questao_id IN (SELECT questao_id FROM imagem)")
    if q.get("corrigida") == "1":
        w.append("a.questao_id IN (SELECT questao_id FROM questao_corrigida)")
    if q.get("removidas") == "1":
        w.append("a.questao_id IN (SELECT questao_id FROM questao_removida)")
    elif q.get("removidas") != "todas":
        w.append("a.questao_id NOT IN (SELECT questao_id FROM questao_removida)")
    texto = (q.get("q") or "").strip()
    if texto:
        w.append("a.questao_id IN (SELECT id FROM questao WHERE enunciado LIKE ? OR id LIKE ?)")
        args += [f"%{texto}%", f"{texto}%"]
    return " AND ".join(w), args, usa


def _base(usa):
    partes = ["FROM aplicacao a"]
    if "qs" in usa:
        partes.append("JOIN questao qs ON qs.id = a.questao_id")
    if "d" in usa or "o" in usa:
        partes.append("JOIN caderno d ON d.id = a.caderno_id")
    if "o" in usa:
        partes.append("JOIN concurso o ON o.id = d.concurso_id")
    if "cf" in usa:
        partes.append("LEFT JOIN conferencia cf ON cf.questao_id = a.questao_id")
    return " ".join(partes)


def _motivos(texto):
    return [m for m in (texto or "").split(",") if m]


# ---------------------------------------------------------------- listas

def opcoes(con, q=None):
    bancas = [{"id": r[0], "nome": r[1]} for r in con.execute("SELECT id, nome FROM banca ORDER BY nome")]
    concursos = [{"id": r[0], "banca": r[1], "nome": r[2], "ano": r[3], "cadernos": r[4]} for r in con.execute(
        """SELECT o.id, o.banca_id, o.nome, o.ano, COUNT(d.id) FROM concurso o JOIN caderno d ON d.concurso_id = o.id
           GROUP BY o.id ORDER BY COALESCE(o.ano, 0) DESC, o.nome""")]
    motivos = {}
    for (m,) in con.execute("SELECT qa_motivo FROM questao WHERE qa_status != 'ok'"):
        for x in _motivos(m):
            motivos[x] = motivos.get(x, 0) + 1
    disciplinas = [{"id": r[0], "nome": r[1], "grupo": r[2], "questoes": r[3]} for r in con.execute(
        """SELECT d.id, d.nome, d.grupo, COUNT(*) FROM questao qs JOIN disciplina d ON d.id = qs.disciplina_id
           WHERE qs.id NOT IN (SELECT questao_id FROM questao_removida) GROUP BY d.id ORDER BY COUNT(*) DESC""")]
    return {"bancas": bancas, "concursos": concursos, "disciplinas": disciplinas, "tipos_de_erro": list(TIPOS_DE_ERRO),
            "provas": [{"id": m, "texto": t} for m, t in confianca.MOTIVOS.items()],
            "motivos": [{"id": k, "questoes": v} for k, v in sorted(motivos.items(), key=lambda kv: -kv[1])]}


_CACHE = {}


def resumo(con, q=None):
    """Cálculo pesado (~1-3 s): fica 60 s em memória e é descartado quando uma conferência é gravada."""
    import time
    agora = time.time()
    if _CACHE.get("t", 0) + 60 > agora and "v" in _CACHE:
        return _CACHE["v"]
    _CACHE["v"], _CACHE["t"] = _resumo(con), agora
    return _CACHE["v"]


def _resumo(con):
    total = con.execute("SELECT COUNT(*) FROM questao WHERE id NOT IN (SELECT questao_id FROM questao_removida)").fetchone()[0]
    por_qa = {r[0]: r[1] for r in con.execute(
        "SELECT qa_status, COUNT(*) FROM questao WHERE id NOT IN (SELECT questao_id FROM questao_removida) GROUP BY 1")}
    conf = {r[0]: r[1] for r in con.execute(
        """SELECT estado, COUNT(*) FROM conferencia WHERE questao_id NOT IN (SELECT questao_id FROM questao_removida)
           GROUP BY 1""")}
    cad = {r[0]: r[1] for r in con.execute("SELECT qa_status, COUNT(*) FROM caderno GROUP BY 1")}
    sem_gab = con.execute("""SELECT COUNT(DISTINCT questao_id) FROM aplicacao
                             WHERE letra IS NULL AND gabarito_status != 'anulada'""").fetchone()[0]
    bancas = []
    for b in con.execute("SELECT id, nome FROM banca ORDER BY nome"):
        n = con.execute("""SELECT COUNT(DISTINCT a.questao_id), COUNT(DISTINCT CASE WHEN qs.qa_status != 'ok' THEN a.questao_id END),
                                  COUNT(DISTINCT CASE WHEN cf.estado = 'ok' THEN a.questao_id END),
                                  COUNT(DISTINCT CASE WHEN cf.estado = 'erro' THEN a.questao_id END),
                                  COUNT(DISTINCT d.id), COUNT(DISTINCT CASE WHEN d.qa_status != 'ok' THEN d.id END)
                           FROM aplicacao a JOIN questao qs ON qs.id = a.questao_id JOIN caderno d ON d.id = a.caderno_id
                           JOIN concurso o ON o.id = d.concurso_id LEFT JOIN conferencia cf ON cf.questao_id = a.questao_id
                           WHERE o.banca_id = ?""", (b[0],)).fetchone()
        bancas.append({"id": b[0], "nome": b[1], "questoes": n[0], "revisar": n[1], "conferidas": n[2], "com_erro": n[3],
                       "cadernos": n[4], "cadernos_revisar": n[5]})
    atencao = [{"id": r[0], "nome": r[1], "banca": r[2], "ano": r[3], "revisar": r[4], "questoes": r[5]} for r in con.execute(
        """SELECT o.id, o.nome, o.banca_id, o.ano,
                  COUNT(DISTINCT CASE WHEN qs.qa_status != 'ok' AND cf.questao_id IS NULL THEN a.questao_id END) AS rev,
                  COUNT(DISTINCT a.questao_id)
           FROM aplicacao a JOIN questao qs ON qs.id = a.questao_id JOIN caderno d ON d.id = a.caderno_id
           JOIN concurso o ON o.id = d.concurso_id LEFT JOIN conferencia cf ON cf.questao_id = a.questao_id
           GROUP BY o.id HAVING rev > 0 ORDER BY rev DESC LIMIT 8""")]
    motivos = {}
    for (m,) in con.execute("""SELECT qa_motivo FROM questao WHERE qa_status != 'ok'
                               AND id NOT IN (SELECT questao_id FROM questao_removida)"""):
        for x in _motivos(m):
            motivos[x] = motivos.get(x, 0) + 1
    erros = {r[0] or "outro": r[1] for r in con.execute(
        "SELECT tipo, COUNT(*) FROM conferencia WHERE estado = 'erro' GROUP BY 1")}
    selos = {r[0]: r[1] for r in con.execute(
        """SELECT selo, COUNT(*) FROM questao_confianca WHERE questao_id NOT IN (SELECT questao_id FROM questao_removida)
           GROUP BY 1""")}
    por_que = {}
    for (ms,) in con.execute("""SELECT motivos FROM questao_confianca WHERE selo = 'conferir'
                                AND questao_id NOT IN (SELECT questao_id FROM questao_removida)"""):
        for m in json.loads(ms):
            por_que[m] = por_que.get(m, 0) + 1
    return {"selos": {s: selos.get(s, 0) for s in confianca.SELOS} if selos else None,
            "selo_motivos": [{"id": m, "texto": confianca.MOTIVOS.get(m, m), "questoes": n}
                             for m, n in sorted(por_que.items(), key=lambda kv: -kv[1])],
            "questoes": total, "revisar": por_qa.get("revisar", 0), "conferidas": conf.get("ok", 0),
            "com_erro": conf.get("erro", 0), "sem_gabarito": sem_gab,
            "removidas": con.execute("SELECT COUNT(*) FROM questao_removida").fetchone()[0],
            "corrigidas": con.execute("SELECT COUNT(*) FROM questao_corrigida").fetchone()[0],
            "cadernos": {"total": sum(cad.values()), "ok": cad.get("ok", 0), "revisar": cad.get("revisar", 0),
                         "falha": cad.get("falha", 0)},
            "bancas": bancas, "atencao": atencao, "erros_por_tipo": erros,
            "motivos": [{"id": k, "questoes": v} for k, v in sorted(motivos.items(), key=lambda kv: -kv[1])]}


def cadernos(con, q, data_dir="data"):
    from .pagina import pdf_local
    w, args = ["1=1"], []
    if q.get("banca"):
        w.append("o.banca_id = ?"); args.append(q["banca"])
    if q.get("concurso"):
        w.append("o.id = ?"); args.append(q["concurso"])
    if q.get("status") in ("ok", "revisar", "falha"):
        w.append("d.qa_status = ?"); args.append(q["status"])
    texto = (q.get("q") or "").strip()
    if texto:
        w.append("(g.nome LIKE ? OR o.nome LIKE ?)"); args += [f"%{texto}%", f"%{texto}%"]
    pagina = max(_inteiro(q.get("pagina"), 1), 1)
    where = " AND ".join(w)
    juncao = "FROM caderno d JOIN concurso o ON o.id = d.concurso_id JOIN cargo g ON g.id = d.cargo_id"
    total = con.execute(f"SELECT COUNT(*) {juncao} WHERE {where}", args).fetchone()[0]
    ordem = "CASE d.qa_status WHEN 'falha' THEN 0 WHEN 'revisar' THEN 1 ELSE 2 END, o.nome, g.nome, d.tipo, d.id"
    linhas = con.execute(
        f"""SELECT d.id, d.concurso_id, o.nome, o.banca_id, o.ano, g.nome, d.tipo, d.fase, d.qa_status, d.qa_alertas,
                   d.n_questoes_esperado, d.gabarito_vinculo, d.gabarito_secao, d.gabarito_nota, d.gabarito_situacao,
                   d.url_prova, d.url_gabarito,
                   (SELECT COUNT(*) FROM aplicacao a WHERE a.caderno_id = d.id),
                   (SELECT COUNT(*) FROM aplicacao a WHERE a.caderno_id = d.id AND a.letra IS NULL
                      AND a.gabarito_status != 'anulada')
            {juncao} WHERE {where} ORDER BY {ordem} LIMIT ? OFFSET ?""",
        (*args, POR_PAGINA, (pagina - 1) * POR_PAGINA)).fetchall()
    itens = []
    for r in linhas:
        try:
            alertas = json.loads(r[9] or "[]")
        except ValueError:
            alertas = []
        itens.append({"id": r[0], "concurso": r[1], "concurso_nome": r[2], "banca": r[3], "ano": r[4], "cargo": r[5],
                      "tipo": r[6], "fase": r[7], "status": r[8], "alertas": alertas, "esperado": r[10],
                      "vinculo": r[11], "secao": r[12], "nota": r[13], "situacao": r[14], "url_prova": r[15],
                      "url_gabarito": r[16], "lidas": r[17], "sem_gabarito": r[18],
                      "pdf": pdf_local(con, r[0], data_dir) is not None})
    return {"total": total, "pagina": pagina, "por_pagina": POR_PAGINA, "cadernos": itens}


_LISTAS = {}


def invalidar():
    """Descarta o que está em memória (chame depois de qualquer gravação no banco)."""
    _CACHE.clear()
    _LISTAS.clear()


def _ordenadas(con, interno, args, chave):
    """[(questão, chave)] de todo o filtro, em ordem. Montar isso custa até ~3 s sem filtro; as páginas seguintes e
    o "carregar mais" saem da memória (guarda os 6 últimos filtros, por 5 minutos)."""
    import time
    agora = time.time()
    achado = _LISTAS.get(chave)
    if achado and achado[0] + 300 > agora:
        return achado[1]
    linhas = con.execute(f"SELECT qid, chave FROM ({interno}) ORDER BY chave, qid", args).fetchall()
    _LISTAS[chave] = (agora, linhas)
    while len(_LISTAS) > 6:
        _LISTAS.pop(min(_LISTAS, key=lambda k: _LISTAS[k][0]))
    return linhas


def questoes(con, q):
    w, args, usa = _filtros(q)
    pagina = max(_inteiro(q.get("pagina"), 1), 1)
    # uma linha por questão: a aplicação de menor (caderno, número) dentro do filtro
    interno = f"SELECT a.questao_id AS qid, MIN(a.caderno_id * 1000 + a.numero) AS chave {_base(usa)} WHERE {w} GROUP BY a.questao_id"
    ordenadas = _ordenadas(con, interno, args, tuple(sorted((k, v) for k, v in q.items() if k != "pagina")))
    total = len(ordenadas)
    chaves = ordenadas[(pagina - 1) * POR_PAGINA: pagina * POR_PAGINA]
    itens = []
    for qid, chave in chaves:
        cad, numero = divmod(chave, 1000)
        r = con.execute(
            """SELECT qs.enunciado, qs.qa_status, qs.qa_motivo, a.letra, a.gabarito_status, o.id, o.nome, o.banca_id, o.ano,
                      g.nome, d.tipo, cf.estado, cf.tipo,
                      EXISTS (SELECT 1 FROM questao_corrigida qc WHERE qc.questao_id = qs.id),
                      EXISTS (SELECT 1 FROM questao_removida rm WHERE rm.questao_id = qs.id),
                      (SELECT COUNT(*) FROM aplicacao x WHERE x.questao_id = qs.id),
                      EXISTS (SELECT 1 FROM imagem im WHERE im.questao_id = qs.id), d.qa_status,
                      (SELECT selo FROM questao_confianca cq WHERE cq.questao_id = qs.id)
               FROM questao qs JOIN aplicacao a ON a.questao_id = qs.id AND a.caderno_id = ? AND a.numero = ?
               JOIN caderno d ON d.id = a.caderno_id JOIN concurso o ON o.id = d.concurso_id
               JOIN cargo g ON g.id = d.cargo_id LEFT JOIN conferencia cf ON cf.questao_id = qs.id
               WHERE qs.id = ?""", (cad, numero, qid)).fetchone()
        if r is None:
            continue
        itens.append({"id": qid, "caderno": cad, "numero": numero, "resumo": " ".join((r[0] or "").split())[:220],
                      "qa": r[1], "motivos": _motivos(r[2]), "letra": r[3], "gabarito": r[4], "concurso": r[5],
                      "concurso_nome": r[6], "banca": r[7], "ano": r[8], "cargo": r[9], "tipo": r[10],
                      "conferencia": r[11], "tipo_erro": r[12] or None, "corrigida": bool(r[13]), "removida": bool(r[14]),
                      "cadernos": r[15], "figura": bool(r[16]), "caderno_qa": r[17], "selo": r[18]})
    return {"total": total, "pagina": pagina, "por_pagina": POR_PAGINA, "questoes": itens}


# ---------------------------------------------------------------- uma questão

REGEX_PRIVADO = re.compile(r"[-]")
REGEX_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f�]")
REGEX_FORMULA_VAZIA = re.compile(r"\(\s*,\s*\)|\s,\s+,\s|[=<>≤≥]\s*[,;]\s|\{\s*(?:\d+\s+)+,\s*,")
REGEX_FIGURA = re.compile(r"\b(figura|gr[áa]fico|imagem|tabela|quadro|ilustra[çc][ãa]o|mapa|charge|tirinha)\b", re.I)


def _sinais(q, alts, ap, caderno, imagens):
    """Motivos concretos para desconfiar da leitura, do mais grave ao menos grave."""
    saida = []

    def add(nivel, texto, onde=None):
        saida.append({"nivel": nivel, "texto": texto, "onde": onde})
    enun = q["enunciado"] or ""
    apoio = q["texto_apoio"] or ""
    todo = " ".join([enun, apoio, *(a["texto"] for a in alts)])
    for m in _motivos(q["qa_motivo"]):
        add("erro", {"alternativas": "As alternativas não formam um conjunto válido (faltam, sobram ou estão vazias).",
                     "gabarito": "O gabarito não fecha com as alternativas lidas.",
                     "enunciado": "O enunciado ficou quase vazio: o texto pode ter sido perdido.",
                     "simbolos": "Há símbolo ou fórmula que o leitor não conseguiu ler."}.get(m, f"Marcada para revisão: {m}."), m)
    if len(enun.strip()) < 15 and not imagens:
        add("erro", "Enunciado muito curto.", "enunciado")
    vazias = [a["letra"] for a in alts if not (a["texto"] or "").strip()]
    if vazias:
        add("erro", f"Alternativa(s) vazia(s): {', '.join(vazias)}.", "alternativas")
    textos = [" ".join((a["texto"] or "").split()).lower() for a in alts]
    if len(set(textos)) < len(textos):
        add("aviso", "Duas alternativas têm o mesmo texto.", "alternativas")
    certo_errado = {t for t in textos} == {"certo", "errado"}
    if not certo_errado and len(alts) not in (4, 5):
        add("aviso", f"{len(alts)} alternativas (o normal é 4 ou 5).", "alternativas")
    if REGEX_PRIVADO.search(todo) or REGEX_CONTROLE.search(todo):
        add("erro", "Caractere ilegível no texto (fonte sem mapa para Unicode).", "enunciado")
    if REGEX_FORMULA_VAZIA.search(todo) or re.search(r"(?<!\S)[#$](?!\S)", todo):
        add("aviso", "Fórmula com partes que sumiram (por exemplo \"( , )\").", "enunciado")
    if REGEX_FIGURA.search(enun) and not imagens:
        add("aviso", "O enunciado fala de figura, gráfico ou tabela, mas nenhuma imagem foi extraída.", "figura")
    if ap:
        if ap["gabarito_status"] == "anulada":
            add("info", "Questão anulada pela banca.", "gabarito")
        elif ap["letra"] is None:
            add("erro", "Sem gabarito neste caderno.", "gabarito")
        elif ap.get("gabarito_situacao") == "preliminar":
            add("aviso", "Só há o gabarito preliminar: a resposta ainda pode mudar com os recursos.", "gabarito")
    if caderno:
        # sem seção escolhida e vínculo médio é prova de cargo único (OAB): não há outro cargo com que confundir
        if caderno["gabarito_vinculo"] == "baixa" or (caderno["gabarito_vinculo"] == "media" and caderno["gabarito_secao"]):
            add("aviso", f"O gabarito do cargo foi escolhido por semelhança (confiança {caderno['gabarito_vinculo']}): "
                         f"seção \"{caderno['gabarito_secao'] or '?'}\". Confira se é o cargo certo.", "cargo")
        try:
            alertas = json.loads(caderno["qa_alertas"] or "[]")
        except ValueError:
            alertas = []
        for a in alertas:
            doc = re.match(r"quest[ãa]o\s+(\d+)\s*:", a)
            if doc and ap and int(doc.group(1)) != ap["numero"]:
                continue
            add("aviso", f"Alerta do leitor: {a}", "caderno")
    ordem = {"erro": 0, "aviso": 1, "info": 2}
    vistos, unicos = set(), []
    for s in sorted(saida, key=lambda s: ordem[s["nivel"]]):
        if s["texto"] not in vistos:
            vistos.add(s["texto"]); unicos.append(s)
    return unicos


def _da_confianca(selo):
    """O que falta provar na resposta, no topo da questão."""
    if not selo or selo[0] != "conferir":
        return []
    return [{"nivel": "erro" if m.endswith("_diverge") or m == "divergem" else "aviso",
             "texto": confianca.MOTIVOS.get(m, m).capitalize() + ".", "onde": "gabarito"}
            for m in json.loads(selo[1]) if m not in ("leitura", "voce_erro")]


def questao(con, qid, cad=None):
    q = con.execute("SELECT * FROM questao WHERE id = ?", (qid,)).fetchone()
    if q is None:
        return None
    aps = con.execute(
        """SELECT a.caderno_id, a.numero, a.letra, a.letra_preliminar, a.gabarito_status, a.letras_json,
                  d.tipo, d.fase, d.qa_status, d.qa_alertas, d.gabarito_vinculo, d.gabarito_secao, d.gabarito_nota,
                  d.gabarito_situacao, d.url_prova, d.url_gabarito, o.id, o.nome, o.banca_id, o.ano, g.nome
           FROM aplicacao a JOIN caderno d ON d.id = a.caderno_id JOIN concurso o ON o.id = d.concurso_id
           JOIN cargo g ON g.id = d.cargo_id WHERE a.questao_id = ? ORDER BY a.caderno_id, a.numero""", (qid,)).fetchall()
    if not aps:
        return None
    escolhida = next((a for a in aps if a[0] == _inteiro(cad)), aps[0])
    chaves = ["caderno", "numero", "letra", "letra_preliminar", "gabarito_status", "letras_json", "tipo", "fase",
              "caderno_qa", "qa_alertas", "gabarito_vinculo", "gabarito_secao", "gabarito_nota", "gabarito_situacao",
              "url_prova", "url_gabarito", "concurso", "concurso_nome", "banca", "ano", "cargo"]
    ap = dict(zip(chaves, escolhida))
    textos = [r[0] for r in con.execute("SELECT texto FROM alternativa WHERE questao_id = ? ORDER BY ordem", (qid,))]
    ordens = json.loads(ap["letras_json"]) or list(range(len(textos)))
    alts = [{"letra": chr(65 + i), "texto": textos[o] if o < len(textos) else "",
             "correta": ap["letra"] == chr(65 + i)} for i, o in enumerate(ordens)]
    imagens = [{"arquivo": r[0], "url": "/api/conf/imagem?arquivo=" + r[0]} for r in con.execute(
        "SELECT arquivo FROM imagem WHERE questao_id = ? ORDER BY arquivo", (qid,))]
    caderno = con.execute("SELECT qa_alertas, gabarito_vinculo, gabarito_secao FROM caderno WHERE id = ?",
                          (ap["caderno"],)).fetchone()
    cf = con.execute("SELECT estado, tipo, nota, conferida_em FROM conferencia WHERE questao_id = ?", (qid,)).fetchone()
    removida = con.execute("SELECT motivo FROM questao_removida WHERE questao_id = ?", (qid,)).fetchone()
    selo = con.execute("SELECT selo, motivos FROM questao_confianca WHERE questao_id = ?", (qid,)).fetchone()
    corrigida = con.execute("SELECT corrigida_em FROM questao_corrigida WHERE questao_id = ?", (qid,)).fetchone()
    aplicacoes = [{"caderno": a[0], "numero": a[1], "letra": a[2], "gabarito": a[4], "tipo": a[6], "fase": a[7],
                   "caderno_qa": a[8], "vinculo": a[10], "secao": a[11], "concurso": a[16], "concurso_nome": a[17],
                   "cargo": a[20]} for a in aps]
    return {"id": qid, "enunciado": q["enunciado"], "apoio": q["texto_apoio"], "alternativas": alts,
            "qa": q["qa_status"], "motivos": _motivos(q["qa_motivo"]), "disciplina": q["disciplina_raw"],
            "imagens": imagens, "aplicacao": {k: v for k, v in ap.items() if k not in ("letras_json", "qa_alertas")},
            "aplicacoes": aplicacoes, "sinais": _da_confianca(selo) + _sinais(q, alts, ap, caderno, imagens),
            "edicao": correcao.estado(con, qid),      # o que o editor mostra: letras do primeiro caderno da correção
            "conferencia": dict(zip(("estado", "tipo", "nota", "em"), cf)) if cf else None,
            "confianca": {"selo": selo[0], "rotulo": confianca.ROTULOS.get(selo[0], selo[0]),
                          "motivos": [confianca.MOTIVOS.get(m, m) for m in json.loads(selo[1])]} if selo else None,
            "removida": removida[0] if removida else None, "corrigida": bool(corrigida)}


# ---------------------------------------------------------------- escrita

def conferir(con, corpo):
    ids = [str(i) for i in corpo.get("ids", []) if i]
    estado = corpo.get("estado")
    if estado not in ESTADOS:
        raise ValueError("estado deve ser ok, erro ou pendente")
    if not ids:
        raise ValueError("nenhuma questão informada")
    existentes = [r[0] for r in con.execute(f"SELECT id FROM questao WHERE id IN ({','.join('?' * len(ids))})", ids)]
    if estado == "pendente":
        con.executemany("DELETE FROM conferencia WHERE questao_id = ?", [(i,) for i in existentes])
    else:
        tipo = str(corpo.get("tipo") or "")[:30] if estado == "erro" else ""
        if estado == "erro" and tipo not in TIPOS_DE_ERRO:
            raise ValueError("diga o tipo do erro: " + ", ".join(TIPOS_DE_ERRO))
        nota = str(corpo.get("nota") or "")[:500]
        con.executemany(
            """INSERT INTO conferencia (questao_id, estado, tipo, nota) VALUES (?,?,?,?)
               ON CONFLICT(questao_id) DO UPDATE SET estado = excluded.estado, tipo = excluded.tipo,
               nota = excluded.nota, conferida_em = CURRENT_TIMESTAMP""", [(i, estado, tipo, nota) for i in existentes])
    con.commit()
    confianca.reselar(con, existentes)
    invalidar()
    return {"ok": True, "afetadas": len(existentes)}


# ---------------------------------------------------------------- rotas

FILTROS_QUE_RESTRINGEM = ("banca", "concurso", "caderno", "status", "motivo", "disciplina", "gab", "fig", "corrigida", "selo", "prova", "q")


def remover_filtro(con, corpo):
    """Remove (sem apagar) todas as questões que o filtro mostra; com `restaurar`, devolve as removidas que ele mostra. `esperadas` é a contagem que o
    usuário viu: se o banco mudou desde então, nada é removido. Exige algum filtro que restrinja (não vale remover o
    banco inteiro de uma vez) e ignora as que já estão removidas."""
    filtros = {k: str(v) for k, v in (corpo.get("filtros") or {}).items() if v not in (None, "")}
    if not any(filtros.get(k) for k in FILTROS_QUE_RESTRINGEM):
        raise ValueError("escolha ao menos um filtro (disciplina, banca, concurso...) antes de remover em massa")
    restaurar = bool(corpo.get("restaurar"))
    filtros["removidas"] = "1" if restaurar else ""      # remover: só as ainda não removidas; restaurar: só as removidas
    w, args, usa = _filtros(filtros)
    ids = [r[0] for r in con.execute(f"SELECT DISTINCT a.questao_id {_base(usa)} WHERE {w}", args)]
    esperadas = corpo.get("esperadas")
    if esperadas is not None and int(esperadas) != len(ids):
        raise ConflitoDeContagem(f"o filtro agora tem {len(ids)} questões, não {int(esperadas)}; recarregue a lista e confira")
    motivo = str(corpo.get("motivo") or "")[:200]
    if restaurar:
        con.executemany("DELETE FROM questao_removida WHERE questao_id = ?", [(i,) for i in ids])
        limpeza.marcar_mantidas(con, ids)        # a próxima coleta não tira de novo
    else:
        con.executemany("INSERT OR REPLACE INTO questao_removida (questao_id, motivo) VALUES (?,?)", [(i, motivo) for i in ids])
    con.commit()
    invalidar()
    return {"ok": True, "afetadas": len(ids), "ids": ids}


class ConflitoDeContagem(ValueError):
    pass


def caminho_da_imagem(data_dir, arquivo):
    """Caminho seguro de uma imagem extraída (sempre dentro de data/raw)."""
    base = (Path(data_dir) / "raw").resolve()
    alvo = (base / arquivo).resolve()
    if base not in alvo.parents or not alvo.is_file() or alvo.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif"):
        return None
    return alvo


def api_get(con, rota, q, data_dir="data"):
    nome = rota.rsplit("/", 1)[-1]
    try:
        if nome == "opcoes":
            return opcoes(con), 200
        if nome == "resumo":
            return resumo(con), 200
        if nome == "cadernos":
            return cadernos(con, q, data_dir), 200
        if nome == "questoes":
            return questoes(con, q), 200
        if nome == "questao":
            d = questao(con, q.get("id", ""), q.get("caderno"))
            return (d, 200) if d else ({"erro": "questão não encontrada"}, 404)
    except sqlite3.OperationalError as exc:
        return {"erro": f"erro no banco: {exc}"}, 500
    return {"erro": "rota desconhecida"}, 404


def api_post(con, rota, corpo):
    if rota == "/api/conf/conferir":
        try:
            return conferir(con, corpo), 200
        except ValueError as exc:
            return {"erro": str(exc)}, 422
    if rota == "/api/conf/remover_filtro":
        try:
            return remover_filtro(con, corpo), 200
        except ConflitoDeContagem as exc:
            return {"erro": str(exc)}, 409
        except ValueError as exc:
            return {"erro": str(exc)}, 422
    return {"erro": "rota desconhecida"}, 404
