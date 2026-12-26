"""Diagnóstico: onde o sistema tem dificuldade e por quê (comando `diagnostico`; o autopilot gera no fim de cada rodada).

Os números do resumo dizem quanto falta; aqui sai a causa, o lugar e alguns exemplos de cada dificuldade, em ordem de
tamanho, mais a comparação com a rodada anterior. Vai para `diagnostico.txt`, curto o bastante para ser colado inteiro
numa conversa. Só lê o banco: não muda questão nenhuma (as medidas de cada rodada ficam em `rodada_historico`).
"""
import json
import os
import platform
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

ESQUEMA = """CREATE TABLE IF NOT EXISTS rodada_historico (
  id INTEGER PRIMARY KEY, medidas TEXT NOT NULL, tempos TEXT NOT NULL, em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);"""
ARQUIVO = "diagnostico.txt"
EXEMPLOS = 4
LUGARES = 8
VISIVEL = "NOT EXISTS (SELECT 1 FROM questao_removida rm WHERE rm.questao_id = {q})"
# medida -> (rótulo, +1 se subir é bom, -1 se é ruim, 0 se não diz nada)
MEDIDAS = {
    "questoes": ("questões no banco", 0), "visiveis": ("questões que ficam para estudo", 0),
    "confirmada": ("respostas confirmadas", 1), "conferir": ("respostas a conferir", -1),
    "sem_gabarito": ("questões sem gabarito", -1), "cadernos_revisar": ("cadernos em revisão", -1),
    "cadernos_falha": ("cadernos sem nenhuma questão lida", -1), "artigo_ok": ("questões com artigo confirmado", 1),
    "artigo_revisar": ("questões com artigo só sugerido", 0), "lei_sem_artigo": ("de Direito, sem artigo confirmado", -1),
    "sem_lei": ("de Direito, sem lei nenhuma", -1),
}


def _tem(con, tabela):
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tabela,)).fetchone())


def _um(con, sql, *args):
    return con.execute(sql, args).fetchone()[0]


def _curto(texto, n=110):
    texto = " ".join((texto or "").split())
    return texto if len(texto) <= n else texto[:n - 1] + "…"


def _causa(alerta):
    """O alerta sem os números e nomes do caso, para juntar os iguais."""
    alerta = re.sub(r"\(\[.*?\]\)|\[.*?\]|'[^']*'|\"[^\"]*\"", "", str(alerta))
    alerta = re.sub(r"^quest(?:ão|ões)\s+[\d, e]+:\s*", "", alerta)
    return _curto(re.sub(r"\d+(?:[.,]\d+)*", "N", alerta), 100).strip(" :;,()") or "sem descrição"


def _alertas(texto):
    try:
        lista = json.loads(texto or "[]")
    except ValueError:
        return [texto]
    return lista if isinstance(lista, list) else [lista]


def _preparar(con):
    """Garante as tabelas das etapas (banco novo ou que ainda não passou por alguma delas)."""
    from . import confianca, limpeza
    from .enrich import juridica, mapa, reranker
    con.executescript(mapa.ESQUEMA.split("DROP VIEW")[0])
    mapa._garantir_etapas(con)
    con.executescript(mapa.ESQUEMA + juridica.ESQUEMA)
    confianca.garantir(con)
    limpeza.garantir(con)
    con.executescript(ESQUEMA + reranker.ESQUEMA)


DE_DIREITO = f"""(SELECT j.questao_id AS id FROM questao_juridica j WHERE j.nivel = 'sim' AND {VISIVEL.format(q='j.questao_id')})"""


def medidas(con):
    selos = dict(con.execute("SELECT selo, COUNT(*) FROM questao_confianca GROUP BY 1"))
    cad = dict(con.execute("SELECT qa_status, COUNT(*) FROM caderno GROUP BY 1"))
    ok = _um(con, "SELECT COUNT(DISTINCT questao_id) FROM questao_artigo WHERE status='ok'")
    return {
        "questoes": _um(con, "SELECT COUNT(*) FROM questao"),
        "visiveis": _um(con, f"SELECT COUNT(*) FROM questao q WHERE {VISIVEL.format(q='q.id')}"),
        "confirmada": selos.get("confirmada", 0), "conferir": selos.get("conferir", 0), "sem_gabarito": selos.get("sem_gabarito", 0),
        "cadernos_revisar": cad.get("revisar", 0), "cadernos_falha": cad.get("falha", 0), "artigo_ok": ok,
        "artigo_revisar": _um(con, "SELECT COUNT(DISTINCT questao_id) FROM questao_artigo") - ok,
        "lei_sem_artigo": _um(con, f"SELECT COUNT(*) FROM {DE_DIREITO} d WHERE NOT EXISTS "
                                   "(SELECT 1 FROM questao_artigo a WHERE a.questao_id = d.id AND a.status='ok')"),
        "sem_lei": _um(con, f"SELECT COUNT(*) FROM {DE_DIREITO} d WHERE NOT EXISTS (SELECT 1 FROM questao_lei l WHERE l.questao_id = d.id)"),
    }


def _comparar(agora, antes):
    for k, (rotulo, bom) in MEDIDAS.items():
        linha = f"  {rotulo:40} {agora[k]:>8}"
        if antes and k in antes:
            d = agora[k] - antes[k]
            linha += f"  {d:+d}" + ("" if not d or not bom else "  melhorou" if d * bom > 0 else "  PIOROU") if d else "  igual"
        yield linha


def _lista(contagem, exemplos=None, n=LUGARES):
    for chave, k in sorted(contagem.items(), key=lambda t: (-t[1], str(t[0])))[:n]:
        yield f"  {k:7}  {chave}"
        for e in (exemplos or {}).get(chave, ())[:EXEMPLOS]:
            yield f"             ex.: {e}"
    if len(contagem) > n:
        yield f"           … e mais {len(contagem) - n} tipo(s), {sum(sorted(contagem.values())[:-n])} caso(s)"


def _cadernos(con):
    yield "\n== CADERNOS SEM NENHUMA QUESTÃO LIDA (todos)"
    sql = """SELECT k.id, k.concurso_id, g.nome, k.tipo, k.qa_alertas, k.url_prova FROM caderno k JOIN cargo g ON g.id = k.cargo_id
             WHERE k.qa_status = ? ORDER BY k.concurso_id, k.id"""
    linhas = con.execute(sql, ("falha",)).fetchall()
    for cad, conc, cargo, tipo, alertas, url in linhas[:40]:
        motivo = "; ".join(_curto(a, 90) for a in _alertas(alertas)[:2]) or "sem alerta gravado"
        yield f"  caderno {cad} {conc} | {_curto(cargo, 50)} | tipo {tipo} | {motivo}"
        yield f"             {url}"
    if not linhas:
        yield "  nenhum"
    yield "\n== CADERNOS EM REVISÃO, POR CAUSA (um caderno pode ter mais de uma)"
    causas, exemplos = Counter(), defaultdict(list)
    for cad, conc, cargo, _, alertas, _ in con.execute(sql, ("revisar",)):
        vistas = {}
        for a in _alertas(alertas):
            vistas.setdefault(_causa(a), a)
        for causa, a in vistas.items():
            causas[causa] += 1
            exemplos[causa].append(f"caderno {cad} {conc} | {_curto(cargo, 40)} | {_curto(a, 90)}")
    yield from _lista(causas, exemplos, 12)


def _respostas(con):
    from .confianca import MOTIVOS
    onde = defaultdict(lambda: (Counter(), []))
    sql = """SELECT c.selo, c.motivos, c.questao_id, MIN(k.concurso_id), MIN(k.id), MIN(a.numero) FROM questao_confianca c
             JOIN aplicacao a ON a.questao_id = c.questao_id JOIN caderno k ON k.id = a.caderno_id
             WHERE c.selo IN ('conferir', 'sem_gabarito') GROUP BY c.questao_id"""
    for selo, motivos, q, conc, cad, num in con.execute(sql):
        for m in _alertas(motivos) if selo == "conferir" else ["sem_gabarito"]:
            conta, ex = onde[m]
            conta[conc] += 1
            if len(ex) < EXEMPLOS:
                ex.append(f"questão {num} do caderno {cad} ({q[:12]})")
    yield "\n== RESPOSTAS SEM SELO, POR MOTIVO E ONDE SE CONCENTRAM"
    for m, (conta, ex) in sorted(onde.items(), key=lambda t: -sum(t[1][0].values())):
        yield f"  {sum(conta.values()):7}  {MOTIVOS.get(m, 'sem gabarito publicado ou encontrado' if m == 'sem_gabarito' else m)}"
        yield "             onde: " + ", ".join(f"{c} {k}" for c, k in conta.most_common(6)) + (f" … (+{len(conta) - 6})" if len(conta) > 6 else "")
        yield "             ex.: " + "; ".join(ex)
    if not onde:
        yield "  nenhuma"
    yield "\n== DEFEITOS DE LEITURA DO TEXTO (questões em revisão)"
    causas, exemplos = Counter(), defaultdict(list)
    for motivo, conc, cad, num in con.execute(
            """SELECT q.qa_motivo, MIN(k.concurso_id), MIN(k.id), MIN(a.numero) FROM questao q JOIN aplicacao a ON a.questao_id = q.id
               JOIN caderno k ON k.id = a.caderno_id WHERE q.qa_status != 'ok' GROUP BY q.id ORDER BY q.id"""):
        c = _causa(motivo or "")
        causas[c] += 1
        exemplos[c].append(f"questão {num} do caderno {cad} {conc}")
    yield from _lista(causas, exemplos, 12)


def _por_que_sem_artigo(con):
    """{questão de Direito visível sem artigo confirmado: motivo}, e a disciplina e a lei de cada uma."""
    com_texto = {r[0] for r in con.execute("SELECT DISTINCT norma_id FROM norma_dispositivo")} if _tem(con, "norma_dispositivo") else set()
    leis, notas = defaultdict(set), defaultdict(list)
    for q, n in con.execute("SELECT questao_id, norma_id FROM questao_lei"):
        leis[q].add(n)
    for q, n, s in con.execute("SELECT questao_id, norma_id, score FROM questao_artigo_inferido WHERE metodo='rerank' ORDER BY questao_id, rank"):
        notas[q].append((n, s))
    saida = {}
    for (q,) in con.execute(f"SELECT d.id FROM {DE_DIREITO} d WHERE NOT EXISTS "
                            "(SELECT 1 FROM questao_artigo a WHERE a.questao_id = d.id AND a.status='ok')"):
        if notas.get(q):
            p1, p2 = notas[q][0][1], notas[q][1][1] if len(notas[q]) > 1 else 0.0
            motivo = ("nenhum artigo da lei parece com a questão" if p1 < 0.3 else
                      "empate entre dois artigos" if p2 > p1 * 0.6 else "um artigo na frente, mas abaixo da certeza exigida")
        elif not leis.get(q):
            motivo = "nenhuma lei identificada (doutrina, jurisprudência ou lei não reconhecida)"
        elif not leis[q] & com_texto:
            motivo = "a lei foi identificada, mas o texto dela não foi baixado"
        else:
            motivo = "lei só provável, sem certeza para procurar o artigo"
        saida[q] = (motivo, notas[q][0][0] if notas.get(q) else None, leis.get(q, set()) - com_texto)
    return saida


def _artigos(con):
    sem = _por_que_sem_artigo(con)
    disc = dict(con.execute("SELECT qd.questao_id, d.nome FROM questao_disciplina qd JOIN disciplina d ON d.id = qd.disciplina_id"))
    nomes = {i: n or i for i, n in con.execute("SELECT id, COALESCE(sigla, nome) FROM norma")}
    yield "\n== QUESTÕES DE DIREITO SEM ARTIGO CONFIRMADO: POR QUÊ"
    exemplos = defaultdict(list)
    for q in sorted(sem):
        if len(exemplos[sem[q][0]]) < EXEMPLOS:
            texto = con.execute("SELECT enunciado FROM questao WHERE id=?", (q,)).fetchone()
            exemplos[sem[q][0]].append(f"{q[:12]} [{disc.get(q, '?')}] {_curto(texto[0], 130)}")
    yield from _lista(Counter(m for m, _, _ in sem.values()), exemplos)
    yield "  disciplinas com mais questões sem artigo (sem artigo / total de Direito):"
    total = Counter(disc.get(q, "?") for (q,) in con.execute(f"SELECT id FROM {DE_DIREITO}"))
    falta = Counter(disc.get(q, "?") for q in sem)
    for d, k in falta.most_common(12):
        yield f"  {k:7}  {d}  ({k / total[d]:.0%} de {total[d]})"
    yield "  leis em que mais questões ficaram sem artigo confirmado:"
    yield from _lista(Counter(f"{_curto(nomes.get(n, n), 60)} ({n})" for _, n, _ in sem.values() if n), n=12)
    sem_texto = Counter(n for _, _, ns in sem.values() for n in ns)
    if sem_texto:
        yield "  leis citadas cujo texto falta:"
        yield from _lista(sem_texto, n=12)


def _precisao(con):
    yield "\n== ACERTO MEDIDO DE CADA MÉTODO (a meta é 90%; a do reordenador, 95%)"
    r = con.execute("SELECT modelo FROM calibracao_reranker WHERE id=1").fetchone()
    modelo = json.loads(r[0]) if r else {}
    m = modelo.get("medicao") or {}
    if m:
        ok = m.get("ok") or {}
        yield f"  reordenador do artigo: acerta o 1º em {m.get('reordenado_top1')} e entre os 10 em {m.get('reordenado_top10')} de {m.get('questoes')} questões"
        yield (f"    confirma {ok['casos']} delas com acerto de {ok['precisao']} (Wilson {ok['wilson']}, certeza >= {ok['limiar']})" if ok else
               "    não confirma nenhuma: a certeza exigida não foi atingida em nenhuma divisão")
    for tabela, nome in (("calibracao_lei_provavel", "lei provável"), ("calibracao_vizinho", "questões parecidas")):
        if _tem(con, tabela):
            for regra, lim, casos, prec, wil in con.execute(f"SELECT regra, limiar, casos, precisao, wilson FROM {tabela} ORDER BY 1"):
                yield f"  {nome}, {regra}: {prec} em {casos} (Wilson {wil})" + ("" if lim is not None else "  DESLIGADA: não atinge a meta")
    linhas = con.execute("""SELECT fonte_sugerida, SUM(decisao='certo'), COUNT(*) FROM questao_artigo_revisao
                            WHERE fonte_sugerida IS NOT NULL AND status_sugerido='ok' GROUP BY 1 ORDER BY 3 DESC""").fetchall()
    for fonte, certas, n in linhas:
        yield f"  suas revisões, {fonte}: {certas} certas de {n}"
    e = modelo.get("erros")
    if e:
        yield "\n== ONDE O REORDENADOR ERRA O ARTIGO (questões que citam o artigo, com a citação escondida)"
        yield f"  {e['total']} erros: em {e['fora']} o artigo certo nem entrou na disputa, em {e['total'] - e['fora']} entrou e perdeu"
        for norma, erros, n in e["por_lei"]:
            yield f"  {erros:7}  {norma}  (de {n} questões)"
        for q, certo, dado, p in e["exemplos"]:
            texto = con.execute("SELECT enunciado FROM questao WHERE id=?", (q,)).fetchone()
            yield f"             ex.: certo {certo} | respondeu {dado} (nota {p}) | {_curto(texto[0] if texto else '', 160)}"


def _maquina():
    from .paralelo import nucleos
    return f"{platform.system()} {platform.release()}, Python {platform.python_version()}, {os.cpu_count()} núcleos ({nucleos(4)} usados nas contas)"


def gerar(caminho_db, destino=None, tempos=(), falhas_da_coleta=(), gravar=False, demorados=()):
    """(linhas do diagnóstico, linhas do resumo com a comparação). `tempos`: [(etapa, segundos)]; `gravar` guarda as medidas."""
    con = sqlite3.connect(str(caminho_db))
    try:
        _preparar(con)
        agora = medidas(con)
        r = con.execute("SELECT medidas, tempos, em FROM rodada_historico ORDER BY id DESC LIMIT 1").fetchone()
        antes = json.loads(r[0]) if r else None
        resumo = [f"  comparado com a rodada de {r[2][:16]}:" if r else "  primeira rodada com diagnóstico: a comparação começa na próxima",
                  *_comparar(agora, antes)]
        linhas = ["DIAGNÓSTICO DO SISTEMA (cole este arquivo inteiro na conversa)", _maquina(), "\n== NÚMEROS", *resumo]
        if tempos:
            velhos = dict(json.loads(r[1])) if r else {}
            linhas.append("\n== TEMPO DE CADA PARTE")
            linhas += [f"  {s:7.0f} s  {nome}" + (f"  (antes {velhos[nome]:.0f} s)" if nome in velhos else "") for nome, s in tempos]
        if demorados:
            linhas.append("\n== CONCURSOS MAIS DEMORADOS NA COLETA")
            linhas += [f"  {s:7.0f} s  {onde}" for onde, s in demorados]
        if falhas_da_coleta:
            linhas.append("\n== CONCURSOS QUE NÃO PUDERAM SER COLETADOS")
            linhas += [f"  {onde}: {_curto(por, 160)}" for onde, por in falhas_da_coleta[:30]]
        for parte in (_cadernos, _respostas, _artigos, _precisao):
            linhas += parte(con)
        if gravar:
            con.execute("INSERT INTO rodada_historico (medidas, tempos) VALUES (?, ?)", (json.dumps(agora), json.dumps(list(tempos))))
        con.commit()
    finally:
        con.close()
    if destino:
        Path(destino).write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return linhas, resumo
