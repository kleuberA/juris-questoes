"""HTML da página de revisão de artigos (servida em /revisao.html pelo servidor local; ver provas/revisao.py)."""

HTML = r"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Revisão de artigos</title>
<style>
:root {
  --bg: #f5f6f8; --card: #fff; --ink: #1b1f24; --muted: #5d6673; --line: #e1e4e9; --soft: #eef1f5;
  --accent: #2f5bd3; --accent-soft: #e6ecfb; --ok: #1f7a4d; --ok-soft: #e2f3e9; --bad: #b3261e; --bad-soft: #fbe4e2;
  --warn: #8a5300; --warn-soft: #fbefd9; --focus: #2f5bd3;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #111418; --card: #1a1e24; --ink: #e8ebef; --muted: #9aa3ae; --line: #2b3139; --soft: #20262e;
    --accent: #7c9cf0; --accent-soft: #233052; --ok: #5fc48f; --ok-soft: #173326; --bad: #f08a83; --bad-soft: #3d1c1a;
    --warn: #e3a64a; --warn-soft: #3a2c14; --focus: #7c9cf0;
  }
}
* { box-sizing: border-box; }
html, body { height: 100%; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 14px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
button, select, input { font: inherit; color: inherit; }
:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
header { display: flex; align-items: center; gap: 16px; padding: 10px 16px; border-bottom: 1px solid var(--line); background: var(--card); }
header h1 { font-size: 16px; margin: 0; }
header .resumo { color: var(--muted); font-size: 13px; }
header .direita { margin-left: auto; display: flex; gap: 8px; }
.app { display: grid; grid-template-columns: 360px 1fr; height: calc(100% - 49px); }
aside { border-right: 1px solid var(--line); display: flex; flex-direction: column; min-height: 0; background: var(--card); }
.filtros { padding: 12px; display: grid; grid-template-columns: 1fr 1fr; gap: 8px; border-bottom: 1px solid var(--line); }
.filtros label { display: flex; flex-direction: column; gap: 2px; font-size: 12px; color: var(--muted); }
.filtros .largo { grid-column: 1 / -1; }
select, input[type=text], input[type=search] { background: var(--bg); border: 1px solid var(--line); border-radius: 6px; padding: 5px 7px; width: 100%; }
.contagem { padding: 8px 12px; font-size: 12px; color: var(--muted); border-bottom: 1px solid var(--line); }
.lista { overflow: auto; flex: 1; }
.item { display: block; width: 100%; text-align: left; border: 0; border-bottom: 1px solid var(--line); background: transparent; padding: 9px 12px; cursor: pointer; }
.item:hover { background: var(--soft); }
.item.atual { background: var(--accent-soft); }
.item .r { font-size: 13px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.item .a { margin-top: 4px; display: flex; flex-wrap: wrap; gap: 4px; }
.item.feita .r::before { content: "✓ "; color: var(--ok); font-weight: 700; }
.mais { margin: 10px 12px; }
main { overflow: auto; padding: 18px 24px 120px; }
.vazio { color: var(--muted); padding: 40px; text-align: center; }
.meta { color: var(--muted); font-size: 12.5px; display: flex; flex-wrap: wrap; gap: 6px 14px; align-items: center; }
.bloco { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; margin: 12px 0; }
.bloco h2 { font-size: 13px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin: 0 0 8px; }
.enunciado { white-space: pre-wrap; font-size: 15px; }
.apoio { white-space: pre-wrap; color: var(--muted); max-height: 220px; overflow: auto; font-size: 13.5px; border-left: 3px solid var(--line); padding-left: 10px; margin-bottom: 10px; }
.alts { list-style: none; margin: 10px 0 0; padding: 0; }
.alts li { padding: 6px 8px; border-radius: 6px; display: grid; grid-template-columns: 26px 1fr; }
.alts li.certa { background: var(--ok-soft); }
.alts li.certa b { color: var(--ok); }
.tag { display: inline-block; font-size: 11.5px; padding: 1px 7px; border-radius: 99px; background: var(--soft); color: var(--muted); white-space: nowrap; }
.tag.ok { background: var(--ok-soft); color: var(--ok); }
.tag.rev { background: var(--warn-soft); color: var(--warn); }
.tag.mapa { background: var(--accent-soft); color: var(--accent); }
.cit { font-size: 13px; margin: 3px 0; }
.cit code { background: var(--soft); padding: 1px 5px; border-radius: 4px; }
.sug { border: 1px solid var(--line); border-radius: 10px; margin: 10px 0; background: var(--card); }
.sug.foco { border-color: var(--focus); box-shadow: 0 0 0 1px var(--focus); }
.sug.d-certo { border-color: var(--ok); }
.sug.d-errado { border-color: var(--bad); opacity: .8; }
.sug .topo { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 10px 12px; }
.sug .titulo { font-weight: 600; font-size: 15px; }
.sug .acoes { margin-left: auto; display: flex; gap: 6px; }
.sug .texto { white-space: pre-wrap; font-size: 13.5px; padding: 0 12px 12px; max-height: 260px; overflow: auto; color: var(--ink); }
.sug .texto.fechado { display: none; }
.sug .rubrica { color: var(--muted); font-style: italic; padding: 0 12px 6px; font-size: 13px; }
.btn { border: 1px solid var(--line); background: var(--card); border-radius: 7px; padding: 5px 11px; cursor: pointer; }
.btn:hover { background: var(--soft); }
.btn.certo[aria-pressed="true"] { background: var(--ok); border-color: var(--ok); color: #fff; }
.btn.errado[aria-pressed="true"] { background: var(--bad); border-color: var(--bad); color: #fff; }
.btn.primario { background: var(--accent); border-color: var(--accent); color: #fff; }
.btn.primario:hover { filter: brightness(1.05); }
.add { display: grid; grid-template-columns: 2fr 110px auto auto; gap: 8px; align-items: end; }
.add label { display: flex; flex-direction: column; gap: 2px; font-size: 12px; color: var(--muted); }
.previa { white-space: pre-wrap; font-size: 13px; color: var(--muted); max-height: 160px; overflow: auto; margin-top: 8px; }
.barra { position: fixed; left: 360px; right: 0; bottom: 0; background: var(--card); border-top: 1px solid var(--line); padding: 10px 24px; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.barra .dica { color: var(--muted); font-size: 12px; margin-left: auto; }
kbd { border: 1px solid var(--line); border-bottom-width: 2px; border-radius: 4px; padding: 0 4px; font-size: 11px; background: var(--soft); }
.pdf img { max-width: 100%; border: 1px solid var(--line); border-radius: 6px; }
.toast { position: fixed; right: 20px; bottom: 76px; background: var(--ink); color: var(--bg); padding: 8px 14px; border-radius: 8px; opacity: 0; transition: opacity .2s; pointer-events: none; }
.toast.on { opacity: .95; }
dialog { border: 1px solid var(--line); border-radius: 12px; background: var(--card); color: var(--ink); max-width: 720px; width: 92vw; }
dialog table { width: 100%; border-collapse: collapse; font-size: 13px; }
dialog th, dialog td { text-align: left; padding: 5px 6px; border-bottom: 1px solid var(--line); }
td.n { text-align: right; font-variant-numeric: tabular-nums; }
.sug .parecida { font-size: 12.5px; color: var(--muted); padding: 0 12px 8px; }
.link { border: 0; background: none; padding: 0; color: var(--accent); cursor: pointer; text-align: left; font-size: 12.5px; text-decoration: underline; }
.aviso { background: var(--warn-soft); color: var(--warn); border-radius: 10px; padding: 10px 14px; margin: 12px 0; font-size: 13.5px; }
.marca { flex-direction: row !important; align-items: center; gap: 6px !important; }
.lote-lista { max-height: 60vh; overflow: auto; }
tr.clic { cursor: pointer; }
tr.clic:hover { background: var(--soft); }
.texto-lote { white-space: pre-wrap; font-size: 14px; max-height: 320px; overflow: auto; }
.rub-lote { color: var(--muted); font-size: 12.5px; margin-bottom: 6px; }
.acoes-lote { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-bottom: 8px; }
.item-lote { display: grid; grid-template-columns: 1fr auto; gap: 12px; border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; margin: 8px 0; }
.item-lote.d-certo { border-color: var(--ok); }
.item-lote.d-errado { border-color: var(--bad); opacity: .85; }
.item-lote .txt { font-size: 13.5px; }
.item-lote .certa-lote { margin: 6px 0; padding: 6px 8px; background: var(--ok-soft); border-radius: 6px; }
.item-lote .bts { display: flex; flex-direction: column; gap: 6px; }
mark { background: #ffe58a; color: inherit; border-radius: 2px; padding: 0 1px; }
.add { grid-template-columns: 2fr 3fr auto; }
.dica-b { color: var(--muted); font-size: 12.5px; margin: 6px 0 0; }
.res { border: 1px solid var(--line); border-radius: 10px; margin: 8px 0; }
.res.d-certo { border-color: var(--ok); }
.res .topo, .leitor .topo { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 8px 12px; }
.res .titulo, .leitor .titulo { font-weight: 600; }
.res .rub { color: var(--muted); font-style: italic; font-size: 13px; }
.res .acoes, .leitor .acoes { margin-left: auto; display: flex; gap: 6px; }
.res .trecho { padding: 0 12px 10px; font-size: 13.5px; white-space: pre-wrap; color: var(--ink); }
.medidor { width: 70px; height: 6px; background: var(--soft); border-radius: 99px; overflow: hidden; display: inline-block; }
.medidor span { display: block; height: 100%; background: var(--accent); }
.leitor { border: 2px solid var(--accent); border-radius: 10px; margin-top: 12px; background: var(--card); }
.leitor .rubrica { color: var(--muted); font-size: 12.5px; padding: 0 12px 6px; }
.leitor .texto { white-space: pre-wrap; font-size: 14px; padding: 0 12px 12px; max-height: 420px; overflow: auto; }
a.btn { text-decoration: none; display: inline-block; color: var(--accent); }
.btn[disabled] { opacity: .45; cursor: default; }
.flutua { position: fixed; z-index: 5; box-shadow: 0 2px 8px rgba(0,0,0,.2); }
@media (max-width: 900px) {
  .app { grid-template-columns: 1fr; height: auto; }
  aside { max-height: 45vh; }
  .barra { left: 0; }
  .add { grid-template-columns: 1fr; }
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) mark { background: #6b5a12; } }
@media (prefers-reduced-motion: reduce) { .toast { transition: none; } }
</style>
</head>
<body>
<header>
  <h1>Revisão de artigos</h1>
  <span class="resumo" id="resumo"></span>
  <div class="direita">
    <a class="btn" href="/lei.html" style="text-decoration:none;color:inherit">Mapa da lei</a>
    <button class="btn" id="b-desfazer" type="button" title="volta a última gravação (Ctrl+Z)">↶ Desfazer</button>
    <button class="btn" id="b-lote" type="button" title="todas as questões de um artigo numa lista só">Lote por artigo</button>
    <button class="btn" id="b-metricas" type="button">Precisão medida</button>
  </div>
</header>
<div class="app">
  <aside aria-label="Fila de questões">
    <div class="filtros">
      <label>Situação<select id="f-situacao"><option value="pendentes">a revisar</option><option value="revisadas">já revisadas</option><option value="">todas</option></select></label>
      <label>Ordem<select id="f-ordem"><option value="aleatoria">aleatória (mede)</option><option value="cobrados">mais cobrados</option></select></label>
      <label>Status<select id="f-status"><option value="">todos</option><option value="ok">ok (confiável)</option><option value="revisar">sugestão (revisar)</option></select></label>
      <label>Fonte<select id="f-fonte"><option value="">todas</option></select></label>
      <label class="largo">Lei<select id="f-norma"><option value="">todas</option></select></label>
      <label>Banca<select id="f-banca"><option value="">todas</option></select></label>
      <label>Ano<select id="f-ano"><option value="">todos</option></select></label>
      <label>Disciplina<input type="search" id="f-disciplina" placeholder="ex.: penal"></label>
      <label>Cargo<input type="search" id="f-cargo" placeholder="ex.: delegado"></label>
      <label class="largo marca"><input type="checkbox" id="f-desat"> só com artigo alterado depois da prova</label>
    </div>
    <div class="contagem" id="contagem">carregando…</div>
    <div class="lista" id="lista" role="list"></div>
  </aside>
  <main id="principal"><p class="vazio">Escolha uma questão na fila.</p></main>
</div>
<div class="barra" id="barra" hidden>
  <button class="btn primario" id="b-salvar" type="button">Salvar e próxima</button>
  <button class="btn" id="b-pular" type="button">Pular</button>
  <label><input type="checkbox" id="c-sem"> questão não cobra artigo de lei</label>
  <span class="dica"><kbd>↑</kbd><kbd>↓</kbd> escolhe o artigo · <kbd>C</kbd> certo · <kbd>X</kbd> errado · <kbd>T</kbd> texto · <kbd>P</kbd> PDF · <kbd>L</kbd> procurar na lei · <kbd>Ctrl</kbd>+<kbd>Z</kbd> desfazer · <kbd>Enter</kbd> salvar · <kbd>→</kbd> pular</span>
</div>
<button class="btn primario flutua" id="flutua" type="button" hidden>Procurar na lei</button>
<div class="toast" id="toast" role="status" aria-live="polite"></div>
<dialog id="d-lote"><h2 style="margin-top:0">Revisar um artigo de uma vez</h2>
  <p style="color:var(--muted);font-size:12.5px;margin-top:0">Artigos com mais sugestões ainda não revisadas. Você lê o texto da lei uma vez e marca todas as questões. Não vale como amostra para medir a precisão (use a ordem aleatória para isso).</p>
  <div id="lote-lista" class="lote-lista"></div>
  <form method="dialog"><button class="btn">Fechar</button></form></dialog>
<dialog id="d-metricas"><h2 style="margin-top:0">Precisão medida pelas suas revisões</h2><div id="metricas"></div>
  <p style="color:var(--muted);font-size:12.5px">Vale como medição a coluna "amostra aleatória": na ordem que você escolhe, a tendência é revisar o duvidoso. A meta do projeto é 90% para algo entrar no mapa como confiável.</p>
  <form method="dialog"><button class="btn">Fechar</button></form></dialog>
<script>
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const MOTIVO_FUNCAO = {tipificacao: "o artigo só dá nome ao fato do caso (o crime), e a pergunta não fala dele",
  outra_lei: "o comando pergunta por outra lei", resposta_outro: "a alternativa certa transcreve outro artigo",
  narrativa: "citado no meio do caso narrado", parenteses: "citado entre parênteses no caso",
  rank_fora: "o texto do artigo não tem a ver com a pergunta", rank_1_9: "outros artigos combinam mais com a pergunta",
  apresenta: "só apresenta a lei (\"regulamenta os arts.\")", fundamento: "fundamento de um ato do caso narrado", faixa: "faixa de artigos sem um apontado"};
const NOMES_FONTE = {citado: "citado no texto", citado_distrator: "citado numa alternativa errada", citado_contexto: "citado só como contexto do caso", citado_faixa: "artigo de uma faixa citada", inferido_rerank: "reordenador (vários sinais)", inferido_literal_enunciado: "transcrição no enunciado",
  inferido_literal_correta: "transcrição na alternativa certa", inferido_bm25: "BM25 (vocabulário)", inferido_vizinho: "questão parecida já rotulada", revisado: "acrescentado por você"};
const fonte = (f) => NOMES_FONTE[f] || f;
let fila = [], total = 0, atual = null, dados = null, foco = 0, opcoesG = null, semente = Number(localStorage.getItem("rev-semente") || 0);
if (!semente) { semente = 1 + Math.floor(Math.random() * 1e6); try { localStorage.setItem("rev-semente", semente); } catch (e) {} }

async function api(rota, corpo) {
  const r = await fetch(rota, corpo ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(corpo)} : {});
  const j = await r.json();
  if (!r.ok) throw new Error(j.erro || r.statusText);
  return j;
}
function toast(t) { const el = $("#toast"); el.textContent = t; el.classList.add("on"); clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove("on"), 1800); }
function filtros() {
  const f = {situacao: $("#f-situacao").value, ordem: $("#f-ordem").value, status: $("#f-status").value, fonte: $("#f-fonte").value,
             norma: $("#f-norma").value, banca: $("#f-banca").value, ano: $("#f-ano").value, disciplina: $("#f-disciplina").value.trim(),
             cargo: $("#f-cargo").value.trim(), desatualizada: $("#f-desat").checked ? 1 : "", semente};
  return Object.entries(f).filter(([, v]) => v !== "" && v != null).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
}
async function carregarOpcoes() {
  opcoesG = await api("/api/revisao/opcoes");
  const add = (sel, itens) => sel.insertAdjacentHTML("beforeend", itens.map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join(""));
  add($("#f-fonte"), opcoesG.fontes.map((f) => [f, fonte(f)]));
  add($("#f-norma"), opcoesG.normas.map((n) => [n.id, `${n.nome} (${n.n})`]));
  add($("#f-banca"), opcoesG.bancas.map((b) => [b, b.toUpperCase()]));
  add($("#f-ano"), opcoesG.anos.map((a) => [a, a]));
}
async function carregarFila(mais) {
  const ini = mais ? fila.length : 0;
  const r = await api(`/api/revisao/fila?${filtros()}&inicio=${ini}&limite=100`);
  fila = mais ? fila.concat(r.itens) : r.itens; total = r.total;
  $("#contagem").textContent = `${total.toLocaleString("pt-BR")} questões nesta fila`;
  desenharFila();
}
function chipArtigo(a) { return `<span class="tag ${a.status === "ok" ? "ok" : "rev"}">art. ${esc(a.artigo)} ${esc(a.nome)}</span>`; }
function desenharFila() {
  $("#lista").innerHTML = fila.map((it, i) => `<button class="item ${it.revisada ? "feita" : ""} ${atual === it.id ? "atual" : ""}" data-i="${i}" role="listitem" type="button">
      <div class="r">${esc(it.resumo)}</div><div class="a">${it.artigos.slice(0, 3).map(chipArtigo).join("")}</div></button>`).join("")
    + (fila.length < total ? `<button class="btn mais" id="b-mais" type="button">Carregar mais</button>` : "")
    + (!fila.length ? `<p class="vazio">Nada nesta fila. Troque a situação para "todas" ou afrouxe os filtros.</p>` : "");
  document.querySelectorAll(".item").forEach((b) => b.onclick = () => abrir(fila[+b.dataset.i].id));
  const m = $("#b-mais"); if (m) m.onclick = () => carregarFila(true);
}
async function abrir(id) {
  lote = null; atual = id; desenharFila();
  dados = await api(`/api/revisao/questao?id=${encodeURIComponent(id)}`);
  dados.sugestoes.forEach((s) => s.escolha = s.decisao || null);
  foco = 0; desenharQuestao();
  $("#barra").hidden = false; $("#c-sem").checked = dados.sem_artigo;
  $("#principal").scrollTop = 0;
}
function desenharQuestao() {
  const d = dados, a = d.aplicacao || {};
  const citadas = d.normas_citadas.map((n) => `<option value="${esc(n.id)}">${esc(n.nome)}</option>`).join("");
  const todas = (opcoesG?.todas_normas || []).map((n) => `<option value="${esc(n.id)}">${esc(n.nome)}</option>`).join("");
  $("#principal").innerHTML = `
    <div class="meta"><span>${esc(a.concurso || "")}</span><span>${esc(a.ano || "")}</span><span>${esc(a.cargo || "")}</span>
      ${d.disciplina ? `<span>${esc(d.disciplina)}</span>` : ""}<span>questão ${esc(a.numero || "?")}</span><span>id ${esc(d.id.slice(0, 12))}</span>
      ${a.caderno_id ? `<button class="btn" id="b-pdf" type="button">Ver no PDF</button>` : ""}</div>
    <div class="pdf" id="pdf"></div>
    ${(d.desatualizada || []).map((x) => `<div class="aviso">⚠ <b>Pode estar desatualizada:</b> o art. ${esc(x.artigo)} (${esc(x.nome)}) ${x.motivo === "revogado"
        ? `foi revogado em ${x.ano_mudanca}` : `mudou em ${x.ano_mudanca}${x.alterado_por ? ` (${esc(x.alterado_por)})` : ""}: ${esc(x.dispositivos)}`}, depois da prova de ${x.ano_prova}. Confira se o gabarito ainda vale.</div>`).join("")}
    <section class="bloco">
      ${d.texto_apoio ? `<div class="apoio">${esc(d.texto_apoio)}</div>` : ""}
      <div class="enunciado">${esc(d.enunciado)}</div>
      <ul class="alts">${d.alternativas.map((x) => `<li class="${x.correta ? "certa" : ""}"><b>${x.letra})</b><span>${esc(x.texto)}${x.correta ? ` <span class="tag ok">correta</span>` : ""}</span></li>`).join("")}</ul>
      ${d.anulada ? `<p class="tag rev">questão anulada</p>` : ""}
    </section>
    ${d.citacoes.length ? `<section class="bloco"><h2>Citado no texto</h2>${d.citacoes.map((c) => `<div class="cit"><code>${esc(c.trecho)}</code> → ${c.artigo ? `art. ${esc(c.artigo)} ` : ""}${esc(c.nome || "lei não identificada")} <span class="tag">${esc(c.papel)}</span>${c.funcao && c.funcao !== "cobrado" ? ` <span class="tag" title="${esc(MOTIVO_FUNCAO[c.motivo] || c.motivo || "")}">${c.funcao === "faixa" ? "artigo de uma faixa" : "só contexto"}</span>` : ""}</div>`).join("")}</section>` : ""}
    <section class="bloco"><h2>Artigos sugeridos — marque cada um</h2>
      <div id="sugestoes">${d.sugestoes.length ? "" : `<p class="vazio">Nenhuma sugestão. Acrescente o artigo abaixo ou marque "não cobra artigo de lei".</p>`}</div>
    </section>
    <section class="bloco" id="busca"><h2>Procurar o artigo certo na lei</h2>
      <form class="add" id="b-form">
        <label>Lei<select id="b-norma"><option value="">leis da questão</option>${citadas ? `<optgroup label="Citadas na questão">${citadas}</optgroup>` : ""}
          <option value="*">todas as leis (a 1ª busca demora ~10 s)</option><optgroup label="Uma lei">${todas}</optgroup></select></label>
        <label>Procurar<input type="search" id="b-q" placeholder="trecho, palavras ou “art. 37” — vazio: o texto da questão"></label>
        <button class="btn primario" type="submit">Procurar</button>
      </form>
      <p class="dica-b">Selecione um trecho do enunciado ou de uma alternativa para procurar só por ele. As palavras em comum ficam <mark>marcadas</mark>.</p>
      <div id="b-res"></div>
      <div id="leitor"></div>
    </section>`;
  desenharSugestoes();
  const bp = $("#b-pdf"); if (bp) bp.onclick = verPdf;
  $("#b-form").onsubmit = (e) => { e.preventDefault(); procurar(); };
  if (!d.sugestoes.length) procurar();
}
const semAcento = (s) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
function realce(texto, termos) {          // o mesmo radical do servidor: sem acento, 7 primeiras letras
  const set = new Set(termos || []);
  return String(texto ?? "").split(/(\p{L}+)/u).map((p, i) => {
    if (i % 2 === 0) return esc(p);
    const s = semAcento(p);
    return s.length > 2 && set.has(s.slice(0, 7)) ? `<mark>${esc(p)}</mark>` : esc(p);
  }).join("");
}
let busca = null;
async function procurar(texto) {
  if (texto != null) $("#b-q").value = texto;
  const norma = $("#b-norma").value, q = $("#b-q").value.trim();
  $("#b-res").innerHTML = `<p class="vazio">procurando…</p>`; $("#leitor").innerHTML = "";
  try {
    busca = await api(`/api/revisao/buscar?id=${encodeURIComponent(dados.id)}&norma=${encodeURIComponent(norma)}&q=${encodeURIComponent(q)}`);
    busca.q = q; busca.normaEscolhida = norma; desenharBusca();
  } catch (e) { $("#b-res").innerHTML = `<p class="vazio">${esc(e.message)}</p>`; }
}
function jaNaLista(norma, artigo) { return dados.sugestoes.find((s) => s.norma === norma && s.artigo === artigo); }
function desenharBusca() {
  const b = busca;
  if (b.aviso) { $("#b-res").innerHTML = `<p class="vazio">${esc(b.aviso)}</p>`; return; }
  const pedeArt = /^\s*art(igo)?s?\.?\s*\d/i.test(b.q || "");
  const semTexto = pedeArt && b.normaEscolhida && b.normaEscolhida !== "*" && !b.resultados.some((r) => r.pedido);
  $("#b-res").innerHTML = (b.resultados.length ? b.resultados.map((r, i) => {
      const s = jaNaLista(r.norma, r.artigo);
      return `<article class="res ${s && s.escolha === "certo" ? "d-certo" : ""}" data-i="${i}">
        <div class="topo"><span class="titulo">art. ${esc(r.artigo)} — ${esc(r.nome)}</span>
          ${r.rubrica ? `<span class="rub">${esc(r.rubrica)}</span>` : ""}
          <span class="medidor" title="semelhança com o texto procurado"><span style="width:${Math.round(100 * r.nota)}%"></span></span>
          ${r.trincas >= 2 ? `<span class="tag ok" title="sequências de 3 palavras iguais às da lei">trecho igual: ${r.trincas}</span>` : ""}
          ${r.pedido ? `<span class="tag mapa">o artigo pedido</span>` : ""}
          <span class="acoes"><button class="btn" type="button" data-ler>Ler artigo</button>
            <button class="btn certo" type="button" data-este aria-pressed="${!!(s && s.escolha === "certo")}">✓ É este</button></span></div>
        <div class="trecho">${realce(r.trecho, b.termos)}</div></article>`; }).join("")
    : `<p class="vazio">Nada parecido nesta lei. Tente outra lei, "todas as leis" ou outras palavras.</p>`)
    + (semTexto ? `<p class="vazio">Esse artigo não está no texto baixado desta lei. <button class="btn" id="b-forcar" type="button">Acrescentar assim mesmo</button></p>` : "");
  document.querySelectorAll(".res").forEach((el) => {
    const r = busca.resultados[+el.dataset.i];
    el.querySelector("[data-ler]").onclick = () => ler(r.norma, r.artigo);
    el.querySelector("[data-este]").onclick = () => esteArtigo(r.norma, r.nome, r.artigo);
  });
  const f = $("#b-forcar");
  if (f) f.onclick = () => esteArtigo(b.normaEscolhida, $("#b-norma").selectedOptions[0].textContent,
                                      b.q.replace(/^\s*art(igo)?s?\.?\s*/i, "").replace(/[ºo°]\s*$/i, "").trim().toUpperCase());
}
async function ler(norma, artigo) {
  const r = await api(`/api/revisao/artigo?norma=${encodeURIComponent(norma)}&artigo=${encodeURIComponent(artigo)}`);
  const nome = (opcoesG?.todas_normas || []).find((n) => n.id === norma)?.nome || norma;
  const s = jaNaLista(norma, artigo);
  $("#leitor").innerHTML = `<div class="leitor">
    <div class="topo"><button class="btn" type="button" id="l-ant" ${r.anterior ? "" : "disabled"} aria-label="artigo anterior">◀ ${r.anterior ? "art. " + esc(r.anterior) : ""}</button>
      <span class="titulo">art. ${esc(artigo)} — ${esc(nome)}</span>
      <button class="btn" type="button" id="l-prox" ${r.proximo ? "" : "disabled"} aria-label="próximo artigo">${r.proximo ? "art. " + esc(r.proximo) : ""} ▶</button>
      <span class="acoes">${r.url ? `<a class="btn" href="${esc(r.url)}" target="_blank" rel="noopener">Abrir no Planalto ↗</a>` : ""}
        <button class="btn certo" type="button" id="l-este" aria-pressed="${!!(s && s.escolha === "certo")}">✓ É este</button>
        <button class="btn" type="button" id="l-fechar" aria-label="fechar o artigo">✕</button></span></div>
    ${r.secao || r.rubrica ? `<div class="rubrica">${esc([r.secao, r.rubrica].filter(Boolean).join(" · "))}</div>` : ""}
    <div class="texto">${r.tem_texto ? realce(r.texto, busca?.termos) : "(artigo não encontrado no texto baixado)"}</div></div>`;
  if (r.anterior) $("#l-ant").onclick = () => ler(norma, r.anterior);
  if (r.proximo) $("#l-prox").onclick = () => ler(norma, r.proximo);
  $("#l-este").onclick = () => { esteArtigo(norma, nome, artigo, r.texto); ler(norma, artigo); };
  $("#l-fechar").onclick = () => { $("#leitor").innerHTML = ""; };
  $("#leitor").scrollIntoView({block: "nearest"});
}
function esteArtigo(norma, nome, artigo, texto) {
  if (!artigo) return;
  const s = jaNaLista(norma, artigo);
  if (s) { s.escolha = "certo"; foco = dados.sugestoes.indexOf(s); }
  else {
    dados.sugestoes.push({norma, nome, artigo, fonte: "revisado", status: "ok", no_mapa: false, escolha: "certo",
      texto: texto || "", tem_texto: !!texto, aberto: false});
    foco = dados.sugestoes.length - 1;
  }
  desenharSugestoes(); if (busca) desenharBusca(); toast(`art. ${artigo} marcado como certo — salve com Enter`);
}
document.addEventListener("mouseup", () => {        // seleção no enunciado/alternativas -> botão "Procurar na lei"
  setTimeout(() => {
    const sel = window.getSelection(), bt = $("#flutua");
    const t = sel && sel.toString().trim();
    const dentro = t && sel.anchorNode && sel.anchorNode.parentElement?.closest(".enunciado, .alts, .apoio");
    if (!dentro || t.length < 8) { bt.hidden = true; return; }
    const rc = sel.getRangeAt(0).getBoundingClientRect();
    bt.style.left = `${Math.max(8, Math.min(window.innerWidth - 170, rc.left + rc.width / 2 - 80))}px`;
    bt.style.top = `${Math.max(8, rc.top - 40)}px`; bt.hidden = false; bt.dataset.texto = t;
  }, 0);
});
function desenharSugestoes() {
  $("#sugestoes").innerHTML = dados.sugestoes.map((s, i) => `
    <article class="sug ${i === foco ? "foco" : ""} ${s.escolha ? "d-" + s.escolha : ""}" data-i="${i}">
      <div class="topo"><span class="titulo">art. ${esc(s.artigo)} — ${esc(s.nome)}</span>
        <span class="tag ${s.status === "ok" ? "ok" : "rev"}">${s.status === "ok" ? "confiável" : "sugestão"}</span>
        <span class="tag">${esc(fonte(s.fonte))}</span>${s.no_mapa ? `<span class="tag mapa">no mapa</span>` : `<span class="tag">candidato</span>`}
        ${s.revisado ? `<span class="tag ok">revisado</span>` : ""}
        <span class="acoes"><button class="btn certo" type="button" aria-pressed="${s.escolha === "certo"}" data-d="certo">✓ Certo</button>
          <button class="btn errado" type="button" aria-pressed="${s.escolha === "errado"}" data-d="errado">✗ Errado</button>
          <button class="btn" type="button" data-t="1">${s.aberto ? "Ocultar texto" : "Texto da lei"}</button>
          <button class="btn" type="button" data-l="1" title="abre o artigo com os vizinhos ◀ ▶ e o link do Planalto">Ler na lei ↓</button>
          <button class="btn" type="button" data-lote="1" title="todas as questões com este artigo, numa lista">Lote</button></span></div>
      ${s.rubrica ? `<div class="rubrica">${esc(s.rubrica)}</div>` : ""}
      ${s.parecida ? `<div class="parecida">Questão parecida já rotulada com este artigo (similaridade ${Math.round(100 * s.parecida.similaridade)}%${s.parecida.regra ? ", regra medida " + esc(s.parecida.regra) : ""}):
        <button class="link" type="button" data-p="${esc(s.parecida.id)}">${esc(s.parecida.resumo)}…</button></div>` : ""}
      <div class="texto ${s.aberto ? "" : "fechado"}">${s.tem_texto ? esc(s.texto) : "(texto desta lei não baixado: rode coletar-leis)"}</div>
    </article>`).join("") || $("#sugestoes").innerHTML;
  document.querySelectorAll(".sug").forEach((el) => {
    const i = +el.dataset.i;
    el.querySelectorAll("[data-d]").forEach((b) => b.onclick = () => marcar(i, b.dataset.d));
    el.querySelector("[data-t]").onclick = () => { dados.sugestoes[i].aberto = !dados.sugestoes[i].aberto; foco = i; desenharSugestoes(); };
    const bp = el.querySelector("[data-p]"); if (bp) bp.onclick = () => abrir(bp.dataset.p);
    el.querySelector("[data-l]").onclick = () => { foco = i; ler(dados.sugestoes[i].norma, dados.sugestoes[i].artigo); };
    el.querySelector("[data-lote]").onclick = () => abrirLote(dados.sugestoes[i].norma, dados.sugestoes[i].artigo);
  });
}
function marcar(i, d) { const s = dados.sugestoes[i]; s.escolha = s.escolha === d ? null : d; foco = i; desenharSugestoes(); }
async function verPdf() {
  const a = dados.aplicacao, alvo = $("#pdf");
  if (alvo.innerHTML) { alvo.innerHTML = ""; return; }
  alvo.innerHTML = `<p class="vazio">carregando a página…</p>`;
  try {
    const v = await api(`/api/localizar?cad=${a.caderno_id}&n=${a.numero}`);
    const hl = v.rect ? `&hl=${v.rect.join(",")}` : "";
    alvo.innerHTML = `<img alt="página ${v.pagina + 1} do caderno" src="/api/pagina?cad=${a.caderno_id}&pg=${v.pagina}${hl}">`;
  } catch (e) { alvo.innerHTML = `<p class="vazio">${esc(e.message)}</p>`; }
}
async function salvar() {
  if (!dados) return;
  const decisoes = dados.sugestoes.filter((s) => s.escolha).map((s) => ({norma: s.norma, artigo: s.artigo, decisao: s.escolha}));
  const sem = $("#c-sem").checked;
  if (!decisoes.length && !sem) return toast("Marque ao menos um artigo como certo ou errado (ou 'não cobra artigo de lei')");
  try {
    const r = await api("/api/revisao/decidir", {id: dados.id, decisoes, sem_artigo: sem, aleatoria: $("#f-ordem").value === "aleatoria"});
    const it = fila.find((x) => x.id === dados.id); if (it) it.revisada = true;
    resumo(r.metricas); toast("Salvo"); proxima();
  } catch (e) { toast("Erro: " + e.message); }
}
function proxima() {
  const i = fila.findIndex((x) => x.id === atual);
  const prox = fila.slice(i + 1).find((x) => !x.revisada || $("#f-situacao").value !== "pendentes");
  if (prox) abrir(prox.id); else if (fila.length < total) carregarFila(true).then(proxima); else toast("Fim da fila");
}
function resumo(m) {
  $("#resumo").textContent = `${m.questoes_revisadas.toLocaleString("pt-BR")} questões revisadas · ${m.acrescentados} artigos acrescentados · ${m.sem_artigo} sem artigo`;
  const linhas = m.por_fonte.filter((x) => x.certas + x.erradas > 0);
  const agrup = {};
  linhas.forEach((x) => { const k = `${x.fonte}|${x.status}`; agrup[k] = agrup[k] || {fonte: x.fonte, status: x.status, a: [0, 0], t: [0, 0]};
    agrup[k].t[0] += x.certas; agrup[k].t[1] += x.erradas; if (x.aleatoria) { agrup[k].a[0] += x.certas; agrup[k].a[1] += x.erradas; } });
  const pct = ([c, e]) => c + e ? `${(100 * c / (c + e)).toFixed(1)}% <small>(${c}/${c + e})</small>` : "–";
  $("#metricas").innerHTML = Object.keys(agrup).length ? `<table><tr><th>Fonte</th><th>Status</th><th class="n">Amostra aleatória</th><th class="n">Todas</th></tr>` +
    Object.values(agrup).map((g) => `<tr><td>${esc(fonte(g.fonte))}</td><td>${g.status === "ok" ? "confiável" : "sugestão"}</td><td class="n">${pct(g.a)}</td><td class="n">${pct(g.t)}</td></tr>`).join("") + `</table>`
    : `<p class="vazio">Nenhuma revisão ainda.</p>`;
}
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && (e.key === "z" || e.key === "Z") && !e.target.matches("input, textarea")) {
    e.preventDefault(); desfazer(); return;
  }
  if (lote) return;
  if (!dados || e.target.matches("input, select, textarea") || e.ctrlKey || e.metaKey || e.altKey) return;
  const n = dados.sugestoes.length;
  if (e.key === "ArrowDown" && n) { foco = Math.min(n - 1, foco + 1); desenharSugestoes(); e.preventDefault(); }
  else if (e.key === "ArrowUp" && n) { foco = Math.max(0, foco - 1); desenharSugestoes(); e.preventDefault(); }
  else if ((e.key === "c" || e.key === "C") && n) marcar(foco, "certo");
  else if ((e.key === "x" || e.key === "X") && n) marcar(foco, "errado");
  else if ((e.key === "t" || e.key === "T") && n) { dados.sugestoes[foco].aberto = !dados.sugestoes[foco].aberto; desenharSugestoes(); }
  else if (e.key === "p" || e.key === "P") verPdf();
  else if (e.key === "l" || e.key === "L") { $("#b-q").focus(); $("#busca").scrollIntoView({block: "start"}); e.preventDefault(); }
  else if (e.key === "Enter") { salvar(); e.preventDefault(); }
  else if (e.key === "ArrowRight") proxima();
});
$("#flutua").onclick = () => { const t = $("#flutua").dataset.texto; $("#flutua").hidden = true; window.getSelection().removeAllRanges();
  $("#busca").scrollIntoView({block: "start"}); procurar(t); };
$("#b-salvar").onclick = salvar; $("#b-pular").onclick = proxima;
$("#b-metricas").onclick = () => $("#d-metricas").showModal();
$("#b-desfazer").onclick = desfazer;
$("#b-lote").onclick = async () => {
  $("#lote-lista").innerHTML = `<p class="vazio">carregando…</p>`; $("#d-lote").showModal();
  const r = await api("/api/revisao/pendentes");
  $("#lote-lista").innerHTML = r.artigos.length ? `<table><tr><th>Artigo</th><th class="n">A revisar</th><th class="n">Já ok</th></tr>` +
    r.artigos.map((x, i) => `<tr class="clic" data-i="${i}" tabindex="0"><td><b>art. ${esc(x.artigo)}</b> ${esc(x.nome)}</td><td class="n">${x.pendentes}</td><td class="n">${x.ok}</td></tr>`).join("") + `</table>`
    : `<p class="vazio">Nenhum artigo com sugestões pendentes.</p>`;
  document.querySelectorAll("#lote-lista tr.clic").forEach((tr) => {
    const x = r.artigos[+tr.dataset.i];
    tr.onclick = () => { $("#d-lote").close(); abrirLote(x.norma, x.artigo); };
    tr.onkeydown = (e) => { if (e.key === "Enter") tr.onclick(); };
  });
};
async function desfazer() {
  try {
    const r = await api("/api/revisao/desfazer", {});
    resumo(r.metricas); toast("Desfeito: a questão voltou como estava");
    fila.forEach((it) => { if (it.id === r.id) it.revisada = !!(r.questao && r.questao.sugestoes.some((s) => s.decisao)) || (r.questao && r.questao.sem_artigo); });
    lote = null; $("#barra").hidden = false; abrir(r.id);
  } catch (e) { toast(e.message === "nada para desfazer" ? "Nada para desfazer" : "Erro: " + e.message); }
}
let lote = null;
async function abrirLote(norma, artigo) {
  $("#principal").innerHTML = `<p class="vazio">carregando o lote…</p>`; $("#barra").hidden = true;
  lote = await api(`/api/revisao/lote?norma=${encodeURIComponent(norma)}&artigo=${encodeURIComponent(artigo)}`);
  lote.itens.forEach((x) => x.escolha = x.decisao);
  dados = null; atual = null; desenharFila(); desenharLote(); $("#principal").scrollTop = 0;
}
function desenharLote() {
  const L = lote, marcadas = L.itens.filter((x) => x.escolha !== x.decisao).length;
  $("#barra").hidden = true;          // a barra é da revisão de uma questão; o lote salva pelo próprio botão
  $("#principal").innerHTML = `
    <div class="meta"><button class="btn" id="l-voltar" type="button">← Voltar à fila</button>
      <span>${L.itens.length} questões com este artigo no mapa</span>${L.url ? `<a class="btn" href="${esc(L.url)}" target="_blank" rel="noopener">Abrir no Planalto ↗</a>` : ""}</div>
    <section class="bloco"><h2>art. ${esc(L.artigo)} — ${esc(L.nome)}</h2>
      ${L.secao || L.rubrica ? `<div class="rub-lote">${esc([L.secao, L.rubrica].filter(Boolean).join(" · "))}</div>` : ""}
      <div class="texto-lote">${L.tem_texto ? esc(L.texto) : "(texto desta lei não baixado)"}</div></section>
    <section class="bloco"><h2>Esta questão cobra este artigo?</h2>
      <div class="acoes-lote"><button class="btn" type="button" id="l-todas">✓ Marcar as não decididas como certas</button>
        <span class="dica-b">${marcadas} mudança(s) a salvar</span>
        <button class="btn primario" type="button" id="l-salvar" ${marcadas ? "" : "disabled"}>Salvar lote</button></div>
      ${L.itens.map((x, i) => `<article class="item-lote ${x.escolha ? "d-" + x.escolha : ""}" data-i="${i}">
        <div class="txt">${esc(x.enunciado)}<div class="certa-lote"><b>Correta:</b> ${esc(x.correta)}</div>
          <small><span class="tag ${x.status === "ok" ? "ok" : "rev"}">${x.status === "ok" ? "confiável" : "sugestão"}</span> <span class="tag">${esc(fonte(x.fonte))}</span>
          <button class="link" type="button" data-abrir="1">abrir a questão inteira</button></small></div>
        <div class="bts"><button class="btn certo" type="button" data-d="certo" aria-pressed="${x.escolha === "certo"}">✓ Certo</button>
          <button class="btn errado" type="button" data-d="errado" aria-pressed="${x.escolha === "errado"}">✗ Errado</button></div></article>`).join("")}
    </section>`;
  $("#l-voltar").onclick = () => { lote = null; $("#principal").innerHTML = `<p class="vazio">Escolha uma questão na fila.</p>`; carregarFila(); };
  $("#l-todas").onclick = () => { L.itens.forEach((x) => { if (!x.escolha) x.escolha = "certo"; }); desenharLote(); };
  $("#l-salvar").onclick = salvarLote;
  document.querySelectorAll(".item-lote").forEach((el) => {
    const x = L.itens[+el.dataset.i];
    el.querySelectorAll("[data-d]").forEach((b) => b.onclick = () => { x.escolha = x.escolha === b.dataset.d ? null : b.dataset.d; desenharLote(); });
    el.querySelector("[data-abrir]").onclick = () => { lote = null; $("#barra").hidden = false; abrir(x.id); };
  });
}
async function salvarLote() {
  const mudou = lote.itens.filter((x) => x.escolha !== x.decisao);
  try {
    const r = await api("/api/revisao/lote", {norma: lote.norma, artigo: lote.artigo, decisoes: mudou.map((x) => ({id: x.id, decisao: x.escolha}))});
    resumo(r.metricas); toast(`${mudou.length} questão(ões) salvas`);
    mudou.forEach((x) => x.decisao = x.escolha); desenharLote();
  } catch (e) { toast("Erro: " + e.message); }
}
["#f-situacao", "#f-ordem", "#f-status", "#f-fonte", "#f-norma", "#f-banca", "#f-ano", "#f-desat"].forEach((s) => $(s).addEventListener("change", () => carregarFila()));
let t; ["#f-disciplina", "#f-cargo"].forEach((s) => $(s).addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => carregarFila(), 350); }));
(async () => {
  try { await carregarOpcoes();
    // filtros pela URL (?fonte=inferido_rerank&status=ok&ordem=aleatoria): a amostra para medir uma fonte
    const pre = new URLSearchParams(location.search);
    [["situacao", "#f-situacao"], ["ordem", "#f-ordem"], ["status", "#f-status"], ["fonte", "#f-fonte"],
     ["norma", "#f-norma"], ["banca", "#f-banca"]].forEach(([k, s]) => { if (pre.has(k)) $(s).value = pre.get(k); });
    await carregarFila(); resumo(await api("/api/revisao/metricas")); const pedido = new URLSearchParams(location.search).get("id");
    if (pedido) abrir(pedido); else if (fila.length) abrir(fila[0].id); }
  catch (e) { $("#contagem").textContent = "Erro: " + e.message; }
})();
</script>
</body>
</html>
"""
