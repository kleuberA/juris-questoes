"""Painel HTML (comando `painel`): mapa de artigos com filtros, confiança medida de cada etapa e qualidade da coleta.

Um arquivo só, sem servidor e sem internet: os dados vão embutidos e os filtros rodam no navegador. Gere de
novo depois de cada coleta (o `autopilot` já gera). A seção "Confiança medida" lê as medições gravadas por
`avaliar-artigos` (data/avaliacao_artigos.json) e refaz na hora o teste de concordância do gabarito entre cargos.
"""
import json
import sqlite3
from datetime import datetime
from pathlib import Path

from .enrich.mapa import construir
from .vinculo import concordancia

META = 0.90
# medição feita à mão e registrada no ARQUITETURA.md (seção 14): leitura cega de 90 citações explícitas
LEITURA_CEGA_CITADOS = {"n": 90, "acertos": 90, "quando": "2026-10-31"}


def _validacao(con, caminho_db, data_dir):
    itens = []
    conc, discord = concordancia(caminho_db)
    cad = sum(v["cadernos"] for v in conc.values())
    ok = sum(v["concordam"] for v in conc.values())
    itens.append({"etapa": "Gabarito do cargo certo",
                  "como": f"mesma questão em cargos diferentes tem a mesma resposta ({sum(v['questoes'] for v in conc.values())} "
                          "questões compartilhadas)", "n": cad, "precisao": ok / cad if cad else None,
                  "uso": "todas as respostas", "detalhe": f"{len(discord)} caderno(s) discordante(s)"})
    itens.append({"etapa": "Artigo citado no texto", "como": "leitura cega das citações detectadas",
                  "n": LEITURA_CEGA_CITADOS["n"], "precisao": LEITURA_CEGA_CITADOS["acertos"] / LEITURA_CEGA_CITADOS["n"],
                  "uso": "entra no mapa como ok", "detalhe": f"medido em {LEITURA_CEGA_CITADOS['quando']}"})
    av = Path(data_dir) / "avaliacao_artigos.json"
    if av.exists():
        m = json.loads(av.read_text(encoding="utf-8"))
        n = m["questoes_avaliadas"]
        itens.append({"etapa": "Artigo inferido por transcrição", "como": "citação apagada de questões que citam o artigo",
                      "n": m["literal_ok_previsoes"], "precisao": m["literal_ok_precisao"],
                      "uso": "entra no mapa como ok", "detalhe": f"medido em {m.get('medido_em', '?')}"})
        itens.append({"etapa": "Artigo sugerido pelo BM25 (1º lugar)", "como": "idem; o certo está no top-10 em "
                      f"{m['bm25_top10']:.0%}", "n": n, "precisao": m["bm25_top1"],
                      "uso": "só como sugestão (revisar)", "detalhe": "abaixo da meta: não entra como ok"})
    else:
        itens.append({"etapa": "Artigo inferido", "como": "rode: python -m provas avaliar-artigos", "n": 0,
                      "precisao": None, "uso": "-", "detalhe": "sem medição gravada"})
    itens += _vizinhos(con)
    itens += _lei_provavel(con)
    itens += _revisoes(con)
    return itens


GRUPOS_VIZINHO = {"com_lei": "questão cita a lei", "sem_lei": "questão não cita lei"}
REGRAS_VIZINHO = {"concorda": "vizinho e BM25 concordam"}


def _lei_provavel(con):
    """Calibração da lei provável de quem não cita lei (enrich/lei_provavel.py, deixando um de fora)."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='calibracao_lei_provavel'").fetchone():
        return []
    nomes = {"votos": "vizinhos concordam (votos)", "disciplina": "vizinhos + disciplina concordam (casos a mais)",
             "comparacao": "comparação com o texto de todas as leis"}
    linhas = con.execute("SELECT regra, limiar, casos, precisao, exemplos, medido_em FROM calibracao_lei_provavel "
                         "ORDER BY regra DESC").fetchall()
    ativa = any(r[0] == "comparacao" and r[1] is not None for r in linhas)       # substitui as outras duas

    def uso(regra, lim):
        if lim is None:
            return "só sugestão"
        return "substituída pela comparação com o texto" if ativa and regra != "comparacao" else "entra no mapa por lei como ok"

    return [{"etapa": f"Lei provável de quem não cita lei: {nomes.get(regra, regra)}",
             "como": f"deixando um de fora entre {ex} questões que citam uma lei; nota ≥ {lim}"
                     if lim is not None else f"deixando um de fora entre {ex} questões que citam uma lei",
             "n": casos, "precisao": prec, "uso": uso(regra, lim),
             "detalhe": f"medido em {quando}"}
            for regra, lim, casos, prec, ex, quando in linhas]


def _vizinhos(con):
    """Calibração das questões parecidas já rotuladas (enrich/vizinhos.py, deixando um de fora)."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='calibracao_vizinho'").fetchone():
        return []
    itens = []
    for regra, limiar, casos, precisao, exemplos, quando in con.execute(
            "SELECT regra, limiar, casos, precisao, exemplos, medido_em FROM calibracao_vizinho ORDER BY regra"):
        grupo, tipo = (regra.split(":") + [""])[:2]
        itens.append({"etapa": f"Questão parecida já rotulada: {REGRAS_VIZINHO.get(tipo, tipo)} ({GRUPOS_VIZINHO.get(grupo, grupo)})",
                      "como": f"deixando um de fora entre {exemplos} questões rotuladas; similaridade ≥ {limiar}"
                              if limiar is not None else f"deixando um de fora entre {exemplos} questões rotuladas",
                      "n": casos, "precisao": precisao,
                      "uso": "entra no mapa como ok" if limiar is not None else "só como sugestão (revisar)",
                      "detalhe": f"medido em {quando}; aprende com cada revisão (python -m provas aprender)"})
    return itens


NOMES_FONTE = {"citado": "citado no texto", "citado_distrator": "citado numa alternativa errada",
               "citado_contexto": "citado só como contexto do caso", "citado_faixa": "artigo de uma faixa citada", "inferido_rerank": "reordenador (vários sinais)",
               "inferido_literal_enunciado": "transcrição no enunciado", "inferido_literal_correta": "transcrição na alternativa certa",
               "inferido_bm25": "BM25 (vocabulário)", "inferido_vizinho": "questão parecida já rotulada",
               "inferido_copia": "a questão copia o artigo", "inferido_apoio": "reordenador e texto da lei no mesmo artigo"}


def _revisoes(con):
    """Precisão de cada fonte segundo a revisão humana em ordem aleatória (provas/revisao.py)."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_artigo_revisao'").fetchone():
        return []
    itens = []
    for fonte, status, certas, erradas in con.execute(
            """SELECT fonte_sugerida, status_sugerido, SUM(decisao='certo'), SUM(decisao='errado')
               FROM questao_artigo_revisao WHERE fonte_sugerida IS NOT NULL AND aleatoria = 1
               GROUP BY 1, 2 ORDER BY 1, 2"""):
        n = certas + erradas
        if n:
            itens.append({"etapa": f"Sua revisão: {NOMES_FONTE.get(fonte, fonte)} ({'confiável' if status == 'ok' else 'sugestão'})",
                          "como": "revisão humana em ordem aleatória (python -m provas revisar)", "n": n,
                          "precisao": certas / n, "uso": "suas decisões já valem no mapa",
                          "detalhe": "amostra pequena: pouco confiável" if n < 30 else "amostra suficiente"})
    return itens


def _dados(caminho_db, data_dir):
    construir(caminho_db)
    con = sqlite3.connect(str(caminho_db))
    con.row_factory = sqlite3.Row
    dic = {k: [] for k in ("normas", "fontes", "bancas", "concursos", "cargos", "disciplinas")}
    pos = {k: {} for k in dic}

    def idx(tipo, valor):
        valor = valor if valor is not None else "(sem)"
        if valor not in pos[tipo]:
            pos[tipo][valor] = len(dic[tipo])
            dic[tipo].append(valor)
        return pos[tipo][valor]

    nomes_norma = {r[0]: r[1] for r in con.execute("SELECT id, nome FROM norma")}
    questoes, qpos, linhas = [], {}, []
    for r in con.execute("""SELECT DISTINCT questao_id, norma_id, artigo, status, fonte, banca_id, concurso_nome, ano,
                                   cargo, disciplina FROM v_mapa_artigos WHERE removida IS NULL"""):
        if r["questao_id"] not in qpos:
            qpos[r["questao_id"]] = len(questoes)
            questoes.append(r["questao_id"])
        linhas.append([qpos[r["questao_id"]], idx("normas", r["norma_id"]), r["artigo"], int(r["status"] == "ok"),
                       idx("fontes", r["fonte"]), idx("bancas", r["banca_id"]), idx("concursos", r["concurso_nome"]),
                       r["ano"], idx("cargos", r["cargo"]), idx("disciplinas", r["disciplina"])])
    leis = []           # mapa por lei: conta também quem cita a lei sem artigo e a lei provável
    for r in con.execute("""SELECT DISTINCT questao_id, norma_id, status, fonte, banca_id, concurso_nome, ano,
                                   cargo, disciplina FROM v_mapa_leis WHERE removida IS NULL"""):
        if r["questao_id"] not in qpos:
            qpos[r["questao_id"]] = len(questoes)
            questoes.append(r["questao_id"])
        leis.append([qpos[r["questao_id"]], idx("normas", r["norma_id"]), "", int(r["status"] == "ok"),
                     idx("fontes", f"lei_{r['fonte']}"), idx("bancas", r["banca_id"]), idx("concursos", r["concurso_nome"]),
                     r["ano"], idx("cargos", r["cargo"]), idx("disciplinas", r["disciplina"])])
    texto = {r[0]: r[1] for r in con.execute("SELECT id, enunciado FROM questao")}
    det_questoes = [[q[:12], " ".join((texto.get(q) or "").split())[:260]] for q in questoes]
    resumo = {
        "questoes": con.execute("SELECT COUNT(*) FROM questao").fetchone()[0],
        "questoes_ok": con.execute("SELECT COUNT(*) FROM questao WHERE qa_status='ok'").fetchone()[0],
        "concursos": con.execute("SELECT COUNT(*) FROM concurso").fetchone()[0],
        "cadernos": con.execute("SELECT COUNT(*) FROM caderno").fetchone()[0],
        "com_artigo_ok": con.execute("SELECT COUNT(DISTINCT questao_id) FROM questao_artigo WHERE status='ok'").fetchone()[0],
        "com_artigo": con.execute("SELECT COUNT(DISTINCT questao_id) FROM questao_artigo").fetchone()[0],
        "com_lei_ok": con.execute("SELECT COUNT(DISTINCT questao_id) FROM questao_lei WHERE status='ok'").fetchone()[0],
        "desatualizadas": con.execute("SELECT COUNT(DISTINCT questao_id) FROM questao_desatualizada").fetchone()[0],
        "vinculo": dict(con.execute("SELECT CASE WHEN k.url_gabarito IS NULL THEN 'sem gabarito' ELSE COALESCE(k.gabarito_vinculo, 'não conferido') END, COUNT(*) FROM caderno k GROUP BY 1")),
        "qa": dict(con.execute("SELECT qa_status, COUNT(*) FROM caderno GROUP BY 1")),
        "fontes": dict(con.execute("SELECT fonte || ' (' || status || ')', COUNT(*) FROM questao_artigo GROUP BY 1")),
        "por_ano": dict(con.execute("""SELECT CAST(COALESCE(substr(c.data_aplicacao,1,4), k.ano) AS INTEGER), COUNT(DISTINCT a.questao_id)
                                       FROM aplicacao a JOIN caderno c ON c.id=a.caderno_id JOIN concurso k ON k.id=c.concurso_id
                                       GROUP BY 1""")),
    }
    revisar = [dict(r) for r in con.execute(
        """SELECT k.concurso_id AS concurso, COALESCE(g.nome_oficial, g.nome) AS cargo, k.tipo,
                  CASE WHEN k.url_gabarito IS NULL THEN 'sem gabarito' ELSE COALESCE(k.gabarito_vinculo, 'não conferido') END AS vinculo, k.gabarito_secao AS secao,
                  k.gabarito_nota AS nota, k.qa_status AS qa, k.qa_alertas AS alertas
           FROM caderno k JOIN cargo g ON g.id = k.cargo_id
           WHERE k.qa_status != 'ok' OR k.url_gabarito IS NULL OR k.gabarito_vinculo = 'baixa'
           ORDER BY (k.url_gabarito IS NULL) DESC, k.gabarito_vinculo = 'baixa' DESC, k.concurso_id LIMIT 300""")]
    for r in revisar:
        alertas = json.loads(r.pop("alertas") or "[]")
        r["alerta"] = (alertas[0][:120] if alertas else "") + (f" (+{len(alertas) - 1})" if len(alertas) > 1 else "")
    validacao = _validacao(con, caminho_db, data_dir)
    con.close()
    return {"gerado_em": datetime.now().strftime("%d/%m/%Y %H:%M"), "meta": META, "resumo": resumo,
            "validacao": validacao, "dic": dic, "nomes_norma": nomes_norma, "linhas": linhas, "leis": leis,
            "questoes": det_questoes, "revisar": revisar}


def gerar(caminho_db, data_dir, destino="painel.html"):
    dados = json.dumps(_dados(caminho_db, data_dir), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    destino = Path(destino)
    destino.write_text(MODELO_HTML.replace("__DADOS__", dados), encoding="utf-8")
    return destino


MODELO_HTML = r"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mapa de artigos</title>
<style>
:root {
  --bg: #f6f7f9; --card: #ffffff; --ink: #1b1f24; --muted: #5d6673; --line: #e2e5ea;
  --accent: #2f5bd3; --accent-soft: #e6ecfb; --ok: #1f7a4d; --ok-soft: #e3f3ea; --warn: #9a5b00; --warn-soft: #fbefd9;
  --bad: #b3261e; --bad-soft: #fbe4e2; --bar: #2f5bd3; --bar2: #9db3ee;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #111418; --card: #1a1e24; --ink: #e8ebef; --muted: #9aa3ae; --line: #2b3139;
    --accent: #7c9cf0; --accent-soft: #233052; --ok: #5fc48f; --ok-soft: #173326; --warn: #e3a64a; --warn-soft: #3a2c14;
    --bad: #f08a83; --bad-soft: #3d1c1a; --bar: #7c9cf0; --bar2: #3d4f80;
  }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 14px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
header { padding: 20px 24px 8px; max-width: 1240px; margin: 0 auto; }
header h1 { margin: 0; font-size: 22px; letter-spacing: -.01em; }
header p { margin: 4px 0 0; color: var(--muted); }
main { max-width: 1240px; margin: 0 auto; padding: 8px 24px 48px; }
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 12px 0 16px; }
.kpi { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; }
.kpi b { display: block; font-size: 22px; font-variant-numeric: tabular-nums; }
.kpi span { color: var(--muted); font-size: 12.5px; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 16px; margin-bottom: 16px; }
.card h2 { margin: 0 0 4px; font-size: 16px; }
.card .sub { margin: 0 0 12px; color: var(--muted); font-size: 12.5px; }
.filtros { display: flex; flex-wrap: wrap; gap: 10px 14px; align-items: end; position: sticky; top: 0; z-index: 5; }
.filtros label { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: var(--muted); }
.filtros select, .filtros input[type=search] { font: inherit; color: var(--ink); background: var(--bg); border: 1px solid var(--line);
  border-radius: 7px; padding: 6px 8px; min-width: 120px; max-width: 260px; }
.filtros .chk { flex-direction: row; align-items: center; gap: 6px; color: var(--ink); font-size: 13px; padding-bottom: 6px; }
.filtros button { font: inherit; border: 1px solid var(--line); background: var(--bg); color: var(--ink); border-radius: 7px; padding: 6px 10px; cursor: pointer; }
.grid2 { display: grid; grid-template-columns: 1.6fr 1fr; gap: 16px; }
@media (max-width: 900px) { .grid2 { grid-template-columns: 1fr; } }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 7px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
th { font-size: 12px; color: var(--muted); font-weight: 600; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
tr.clic { cursor: pointer; }
tr.clic:hover td { background: var(--accent-soft); }
.barra { position: relative; height: 18px; min-width: 80px; background: transparent; }
.barra i { position: absolute; left: 0; top: 3px; height: 12px; border-radius: 3px; background: var(--bar); }
.barra i.rev { background: var(--bar2); }
.tag { display: inline-block; font-size: 11.5px; padding: 1px 7px; border-radius: 99px; background: var(--accent-soft); color: var(--accent); white-space: nowrap; }
.tag.ok { background: var(--ok-soft); color: var(--ok); }
.tag.warn { background: var(--warn-soft); color: var(--warn); }
.tag.bad { background: var(--bad-soft); color: var(--bad); }
.det td { background: var(--bg); }
.det ul { margin: 4px 0; padding-left: 18px; }
.det li { margin: 4px 0; }
.det small { color: var(--muted); }
.anos { display: flex; align-items: end; gap: 6px; height: 170px; padding-top: 10px; overflow-x: auto; }
.anos div { flex: 1 0 28px; display: flex; flex-direction: column; align-items: center; justify-content: end; height: 100%; }
.anos i { width: 70%; background: var(--bar); border-radius: 3px 3px 0 0; min-height: 1px; }
.anos span { font-size: 11px; color: var(--muted); margin-top: 4px; }
.anos b { font-size: 11px; font-weight: 600; margin-bottom: 2px; }
.legenda { display: flex; gap: 14px; color: var(--muted); font-size: 12px; margin-top: 6px; }
.legenda i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 4px; vertical-align: -1px; }
.vazio { color: var(--muted); padding: 16px 4px; }
.rolagem { max-height: 520px; overflow: auto; }
@media (max-width: 640px) { header, main { padding-left: 16px; padding-right: 16px; } .esconde-m { display: none; } }
</style>
</head>
<body>
<header>
  <h1>Mapa de artigos</h1>
  <p id="gerado"></p>
</header>
<main>
  <section class="kpis" id="kpis"></section>

  <section class="card filtros" aria-label="Filtros">
    <label>Banca<select id="f-banca"></select></label>
    <label>Ano de<select id="f-de"></select></label>
    <label>até<select id="f-ate"></select></label>
    <label>Lei<select id="f-norma"></select></label>
    <label>Disciplina<select id="f-disc"></select></label>
    <label>Cargo<input type="search" id="f-cargo" placeholder="ex.: delegado" list="l-cargos"></label>
    <datalist id="l-cargos"></datalist>
    <label class="chk"><input type="checkbox" id="f-rev"> incluir sugestões (revisar)</label>
    <button id="f-limpar" type="button">Limpar filtros</button>
  </section>

  <div class="grid2">
    <section class="card">
      <h2>Artigos mais cobrados</h2>
      <p class="sub" id="sub-art"></p>
      <div class="rolagem"><table id="t-art"></table></div>
    </section>
    <div>
      <section class="card">
        <h2>Leis mais cobradas</h2>
        <p class="sub">Questões distintas que cobram a lei: citada no enunciado ou na alternativa certa, pelo artigo ou pela lei provável (medida). Clique para filtrar.</p>
        <div class="rolagem" style="max-height:300px"><table id="t-norma"></table></div>
      </section>
      <section class="card">
        <h2>Questões com artigo, por ano</h2>
        <p class="sub" id="sub-ano"></p>
        <div class="anos" id="g-anos"></div>
      </section>
    </div>
  </div>

  <section class="card">
    <h2>Confiança medida</h2>
    <p class="sub">Cada etapa só marca <span class="tag ok">ok</span> quando a medição passa da meta de 90%. O resto entra como sugestão.
      Para conferir questão por questão (e medir com as suas revisões): <code>python -m provas revisar</code>, que abre
      <a href="http://127.0.0.1:8765/#/revisao">a revisão de artigos</a>.</p>
    <table id="t-valid"></table>
  </section>

  <section class="card">
    <h2>Qualidade da coleta</h2>
    <p class="sub" id="sub-qual"></p>
    <div class="rolagem" style="max-height:420px"><table id="t-rev"></table></div>
  </section>
</main>
<script>
const D = __DADOS__;
const $ = (s) => document.querySelector(s);
const fmt = (n) => n == null ? "–" : n.toLocaleString("pt-BR");
const pct = (p) => p == null ? "–" : (p * 100).toLocaleString("pt-BR", {maximumFractionDigits: 1}) + "%";
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const nomeNorma = (i) => D.nomes_norma[D.dic.normas[i]] || D.dic.normas[i];
const F = {QI: 0, NORMA: 1, ART: 2, OK: 3, FONTE: 4, BANCA: 5, CONC: 6, ANO: 7, CARGO: 8, DISC: 9};

$("#gerado").textContent = `Gerado em ${D.gerado_em} a partir do banco local. Conta questões distintas: a mesma questão nos 4 tipos de caderno conta uma vez.`;
const R = D.resumo;
$("#kpis").innerHTML = [
  [fmt(R.questoes), "questões coletadas"], [fmt(R.concursos), "concursos"],
  [fmt(R.com_lei_ok || 0), "questões com lei confiável (ok)"],
  [fmt(R.com_artigo_ok), "questões com artigo confiável (ok)"], [fmt(R.com_artigo), "com artigo, incluindo sugestões"],
  [fmt(R.desatualizadas || 0), "com artigo alterado depois da prova (veja em revisar)"],
  [fmt(R.vinculo.alta || 0) + " / " + fmt(R.cadernos), "cadernos com gabarito de confiança alta"],
].map(([v, t]) => `<div class="kpi"><b>${v}</b><span>${t}</span></div>`).join("");

function opcoes(sel, itens, todos) {
  sel.innerHTML = `<option value="">${todos}</option>` + itens.map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join("");
}
const anos = [...new Set(D.linhas.map((l) => l[F.ANO]).filter(Boolean))].sort();
opcoes($("#f-banca"), D.dic.bancas.map((b, i) => [i, b.toUpperCase()]), "todas");
opcoes($("#f-de"), anos.map((a) => [a, a]), "início");
opcoes($("#f-ate"), anos.map((a) => [a, a]), "fim");
const contaNorma = {};
(D.leis || D.linhas).forEach((l) => contaNorma[l[F.NORMA]] = (contaNorma[l[F.NORMA]] || 0) + 1);
opcoes($("#f-norma"), Object.keys(contaNorma).sort((a, b) => contaNorma[b] - contaNorma[a]).map((i) => [i, nomeNorma(i)]), "todas");
opcoes($("#f-disc"), D.dic.disciplinas.map((d, i) => [i, d]).sort((a, b) => a[1].localeCompare(b[1])), "todas");
$("#l-cargos").innerHTML = D.dic.cargos.slice(0, 2000).map((c) => `<option value="${esc(c)}">`).join("");

let aberto = null;
function filtradas(fonte) {
  const banca = $("#f-banca").value, de = +$("#f-de").value || 0, ate = +$("#f-ate").value || 9999;
  const norma = $("#f-norma").value, disc = $("#f-disc").value, rev = $("#f-rev").checked;
  const cargo = $("#f-cargo").value.trim().toLowerCase();
  const cargosOk = cargo ? new Set(D.dic.cargos.map((c, i) => c.toLowerCase().includes(cargo) ? i : -1).filter((i) => i >= 0)) : null;
  return (fonte || D.linhas).filter((l) => (rev || l[F.OK]) && (!banca || l[F.BANCA] == banca) && l[F.ANO] >= de && l[F.ANO] <= ate
    && (!norma || l[F.NORMA] == norma) && (!disc || l[F.DISC] == disc) && (!cargosOk || cargosOk.has(l[F.CARGO])));
}
function agrupa(ls, chave) {
  const g = new Map();
  for (const l of ls) {
    const k = chave(l);
    let e = g.get(k);
    if (!e) g.set(k, e = {qs: new Set(), qsOk: new Set(), conc: new Set(), anos: new Set(), linhas: []});
    e.qs.add(l[F.QI]); if (l[F.OK]) e.qsOk.add(l[F.QI]); e.conc.add(l[F.CONC]); if (l[F.ANO]) e.anos.add(l[F.ANO]); e.linhas.push(l);
  }
  return [...g.entries()].sort((a, b) => b[1].qs.size - a[1].qs.size || b[1].conc.size - a[1].conc.size);
}
function barra(e, max) {
  const w = (n) => (100 * n / max).toFixed(1);
  return `<div class="barra"><i class="rev" style="width:${w(e.qs.size)}%"></i><i style="width:${w(e.qsOk.size)}%"></i></div>`;
}
function intervalo(anos) { const a = [...anos].sort(); return a.length ? (a[0] === a[a.length - 1] ? a[0] : `${a[0]}–${a[a.length - 1]}`) : "–"; }

function detalhe(e) {
  const porQ = new Map();
  e.linhas.forEach((l) => { if (!porQ.has(l[F.QI])) porQ.set(l[F.QI], []); porQ.get(l[F.QI]).push(l); });
  const itens = [...porQ.entries()].slice(0, 40).map(([qi, ls]) => {
    const [id, txt] = D.questoes[qi];
    const l = ls[0];
    const fonte = D.dic.fontes[l[F.FONTE]];
    const cargos = [...new Set(ls.map((x) => D.dic.cargos[x[F.CARGO]]))].slice(0, 3).join("; ");
    return `<li>${esc(txt)}${txt.length >= 260 ? "…" : ""}<br><small>${esc(D.dic.concursos[l[F.CONC]])} · ${l[F.ANO] || "?"} · ${esc(cargos)} ·
      <span class="tag ${l[F.OK] ? "ok" : "warn"}">${esc(fonte)}</span> · id ${esc(id)}</small></li>`;
  }).join("");
  const mais = porQ.size > 40 ? `<small>… e mais ${porQ.size - 40} questões</small>` : "";
  return `<tr class="det"><td colspan="6"><ul>${itens}</ul>${mais}</td></tr>`;
}

function desenha() {
  const ls = filtradas();
  const arts = agrupa(ls, (l) => l[F.NORMA] + "|" + l[F.ART]).slice(0, 60);
  const max = arts.length ? arts[0][1].qs.size : 1;
  $("#sub-art").innerHTML = `Top ${arts.length} por questões distintas. Barra escura: confiável (ok); clara: com sugestões. Clique numa linha para ver as questões.`;
  $("#t-art").innerHTML = arts.length ? `<tr><th>#</th><th>Artigo</th><th class="esconde-m" style="width:28%"></th><th class="num">Questões</th><th class="num">Concursos</th><th class="num">Anos</th></tr>` +
    arts.map(([k, e], i) => {
      const [n, a] = k.split("|");
      const linha = `<tr class="clic" data-k="${esc(k)}"><td class="num">${i + 1}</td><td><b>art. ${esc(a)}</b> <small>${esc(nomeNorma(n))}</small></td>
        <td class="esconde-m">${barra(e, max)}</td><td class="num">${e.qs.size}${e.qsOk.size < e.qs.size ? ` <small>(${e.qsOk.size} ok)</small>` : ""}</td>
        <td class="num">${e.conc.size}</td><td class="num">${intervalo(e.anos)}</td></tr>`;
      return linha + (aberto === k ? detalhe(e) : "");
    }).join("") : `<tr><td class="vazio">Nenhum artigo com estes filtros. Marque "incluir sugestões" ou afrouxe os filtros.</td></tr>`;
  document.querySelectorAll("#t-art tr.clic").forEach((tr) => tr.onclick = () => { aberto = aberto === tr.dataset.k ? null : tr.dataset.k; desenha(); });

  const normas = agrupa(D.leis ? filtradas(D.leis) : ls, (l) => l[F.NORMA]).slice(0, 25);
  const maxN = normas.length ? normas[0][1].qs.size : 1;
  $("#t-norma").innerHTML = normas.map(([n, e]) => `<tr class="clic" data-n="${n}"><td>${esc(nomeNorma(n))}</td><td style="width:35%">${barra(e, maxN)}</td><td class="num">${e.qs.size}</td></tr>`).join("")
    || `<tr><td class="vazio">–</td></tr>`;
  document.querySelectorAll("#t-norma tr.clic").forEach((tr) => tr.onclick = () => { $("#f-norma").value = tr.dataset.n; aberto = null; desenha(); });

  const porAno = agrupa(ls.filter((l) => l[F.ANO]), (l) => l[F.ANO]).sort((a, b) => a[0] - b[0]);
  const maxA = Math.max(1, ...porAno.map(([, e]) => e.qs.size));
  $("#g-anos").innerHTML = porAno.map(([a, e]) => `<div title="${a}: ${e.qs.size} questões com artigo de ${fmt(R.por_ano[a] || 0)} coletadas">
    <b>${e.qs.size}</b><i style="height:${(100 * e.qs.size / maxA).toFixed(1)}%"></i><span>${String(a).slice(2)}</span></div>`).join("") || `<p class="vazio">–</p>`;
  $("#sub-ano").textContent = "Questões distintas com artigo (filtros aplicados). Passe o mouse para ver o total coletado no ano.";
}
["#f-banca", "#f-de", "#f-ate", "#f-norma", "#f-disc", "#f-rev"].forEach((s) => $(s).addEventListener("change", () => { aberto = null; desenha(); }));
$("#f-cargo").addEventListener("input", () => { aberto = null; desenha(); });
$("#f-limpar").onclick = () => { document.querySelectorAll(".filtros select").forEach((s) => s.value = ""); $("#f-cargo").value = ""; $("#f-rev").checked = false; aberto = null; desenha(); };
desenha();

$("#t-valid").innerHTML = `<tr><th>Etapa</th><th>Como foi medido</th><th class="num">Casos</th><th class="num">Precisão</th><th>Uso no mapa</th></tr>` +
  D.validacao.map((v) => {
    const cls = v.precisao == null ? "" : v.precisao >= D.meta ? "ok" : v.precisao >= 0.7 ? "warn" : "bad";
    return `<tr><td><b>${esc(v.etapa)}</b><br><small>${esc(v.detalhe)}</small></td><td>${esc(v.como)}</td><td class="num">${fmt(v.n)}</td>
      <td class="num"><span class="tag ${cls}">${pct(v.precisao)}</span></td><td>${esc(v.uso)}</td></tr>`;
  }).join("");

const vin = Object.entries(R.vinculo).map(([k, n]) => `<span class="tag ${k === "alta" ? "ok" : k === "media" ? "" : k === "baixa" ? "warn" : "bad"}">${esc(k)}: ${fmt(n)}</span>`).join(" ");
const qa = Object.entries(R.qa).map(([k, n]) => `<span class="tag ${k === "ok" ? "ok" : k === "revisar" ? "warn" : "bad"}">${esc(k)}: ${fmt(n)}</span>`).join(" ");
$("#sub-qual").innerHTML = `Vínculo do gabarito com o cargo: ${vin}<br>Status dos cadernos: ${qa}<br>Abaixo, os cadernos que pedem atenção (sem gabarito, vínculo baixo ou alerta de leitura).`;
$("#t-rev").innerHTML = D.revisar.length ? `<tr><th>Concurso</th><th>Cargo</th><th>Gabarito</th><th class="num">Nota</th><th>Alerta</th></tr>` +
  D.revisar.map((r) => `<tr><td>${esc(r.concurso)}</td><td>${esc(r.cargo)} <small>tipo ${esc(r.tipo || "-")}</small></td>
    <td><span class="tag ${r.vinculo === "baixa" ? "warn" : r.vinculo === "sem gabarito" ? "bad" : r.vinculo === "não conferido" ? "" : "ok"}">${esc(r.vinculo)}</span>${r.secao ? `<br><small>${esc(r.secao)}</small>` : ""}</td>
    <td class="num">${r.nota == null ? "–" : r.nota.toFixed(2)}</td><td><small>${esc(r.alerta)}</small></td></tr>`).join("")
  : `<tr><td class="vazio">Nenhum caderno pendente.</td></tr>`;
</script>
</body>
</html>
"""
