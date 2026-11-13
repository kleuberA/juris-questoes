"""HTML do mapa da lei (servido em /lei.html pelo servidor local; ver provas/lei_mapa.py)."""

HTML = r"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mapa da lei</title>
<style>
:root {
  --bg: #f5f6f8; --card: #fff; --ink: #1b1f24; --muted: #5d6673; --line: #e1e4e9; --soft: #eef1f5;
  --accent: #2f5bd3; --accent-soft: #e6ecfb; --ok: #1f7a4d; --ok-soft: #e2f3e9; --bad: #b3261e;
  --warn: #8a5300; --warn-soft: #fbefd9; --focus: #2f5bd3;
  --h1: #dfe7fb; --h2: #b9cbf5; --h3: #8eaaee; --h4: #5f84e3; --h5: #2f5bd3; --h5-ink: #fff; --h4-ink: #fff;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #111418; --card: #1a1e24; --ink: #e8ebef; --muted: #9aa3ae; --line: #2b3139; --soft: #20262e;
    --accent: #7c9cf0; --accent-soft: #233052; --ok: #5fc48f; --ok-soft: #173326; --bad: #f08a83;
    --warn: #e3a64a; --warn-soft: #3a2c14; --focus: #7c9cf0;
    --h1: #1f2a45; --h2: #2a3d6e; --h3: #3a5599; --h4: #5576c8; --h5: #86a3f2; --h5-ink: #10131a; --h4-ink: #fff;
  }
}
* { box-sizing: border-box; }
html, body { height: 100%; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 14px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
button, select, input { font: inherit; color: inherit; }
:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
header { display: flex; align-items: center; gap: 12px; padding: 10px 16px; border-bottom: 1px solid var(--line); background: var(--card); flex-wrap: wrap; }
header h1 { font-size: 16px; margin: 0; white-space: nowrap; }
header .direita { margin-left: auto; display: flex; gap: 8px; }
.filtros { display: flex; gap: 8px; flex-wrap: wrap; align-items: end; }
.filtros label { display: flex; flex-direction: column; font-size: 11.5px; color: var(--muted); gap: 2px; }
.filtros .lei { min-width: 320px; }
.filtros .marca { flex-direction: row; align-items: center; gap: 6px; font-size: 13px; color: var(--ink); }
select, input[type=text], input[type=search] { background: var(--bg); border: 1px solid var(--line); border-radius: 6px; padding: 5px 7px; width: 100%; }
.btn { border: 1px solid var(--line); background: var(--card); border-radius: 7px; padding: 5px 11px; cursor: pointer; text-decoration: none; color: var(--ink); display: inline-block; }
.btn:hover { background: var(--soft); }
.btn[disabled] { opacity: .45; cursor: default; }
a.btn.link-ext { color: var(--accent); }
.app { display: grid; grid-template-columns: minmax(0, 1fr) 520px; height: calc(100% - 62px); }
main { overflow: auto; padding: 16px 20px 60px; }
aside { border-left: 1px solid var(--line); background: var(--card); overflow: auto; padding: 16px 18px 60px; }
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 14px; }
.kpi { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }
.kpi b { display: block; font-size: 22px; font-variant-numeric: tabular-nums; }
.kpi span { color: var(--muted); font-size: 12.5px; }
.bloco { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; margin: 12px 0; }
.bloco h2 { font-size: 13px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin: 0 0 8px; }
.legenda { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--muted); flex-wrap: wrap; }
.legenda i { width: 18px; height: 14px; border-radius: 3px; display: inline-block; border: 1px solid var(--line); }
.secao { border-top: 1px solid var(--line); padding: 8px 0; }
.secao:first-child { border-top: 0; }
.secao > button.cab { all: unset; cursor: pointer; display: flex; gap: 10px; align-items: baseline; width: 100%; font-size: 13px; }
.secao > button.cab:focus-visible { outline: 2px solid var(--focus); }
.cab .nome { font-weight: 600; }
.cab .conta { color: var(--muted); font-size: 12px; margin-left: auto; white-space: nowrap; }
.cab .seta { color: var(--muted); width: 12px; }
.grade { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
.cel { position: relative; min-width: 42px; height: 30px; padding: 0 5px; border-radius: 5px; border: 1px solid var(--line); background: var(--card);
       font-size: 11.5px; font-variant-numeric: tabular-nums; cursor: pointer; display: flex; align-items: center; justify-content: center; }
.cel:hover { border-color: var(--accent); }
.cel.n1 { background: var(--h1); } .cel.n2 { background: var(--h2); } .cel.n3 { background: var(--h3); }
.cel.n4 { background: var(--h4); color: var(--h4-ink); } .cel.n5 { background: var(--h5); color: var(--h5-ink); border-color: var(--h5); }
.cel.revog { background-image: repeating-linear-gradient(135deg, transparent 0 4px, var(--line) 4px 6px); color: var(--muted); }
.cel.sel { outline: 2px solid var(--ink); outline-offset: 1px; }
.quadrados { display: grid; grid-template-columns: repeat(auto-fill, minmax(78px, 1fr)); gap: 6px; margin-top: 10px; }
.quadrados .cel { height: 62px; flex-direction: column; font-size: 14px; font-weight: 600; border-radius: 8px; }
.quadrados .cel small { font-size: 11px; font-weight: 400; opacity: .85; }
.opcoes-q { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; font-size: 13px; margin-top: 8px; }
.opcoes-q label { display: flex; gap: 6px; align-items: center; }
dialog { border: 1px solid var(--line); border-radius: 12px; background: var(--card); color: var(--ink); width: min(1100px, 96vw); max-height: 94vh; padding: 0; }
dialog::backdrop { background: rgba(0,0,0,.5); }
.exp { display: grid; grid-template-columns: 300px 1fr; min-height: 0; }
.exp .ops { padding: 16px; border-right: 1px solid var(--line); display: flex; flex-direction: column; gap: 10px; overflow: auto; max-height: 90vh; }
.exp .ops label { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: var(--muted); }
.exp .ops label.marca { flex-direction: row; align-items: center; gap: 6px; color: var(--ink); font-size: 13px; }
.exp .ops textarea { background: var(--bg); border: 1px solid var(--line); border-radius: 6px; padding: 5px 7px; font: inherit; color: inherit; resize: vertical; }
.exp .previa { padding: 16px; display: flex; align-items: center; justify-content: center; background: var(--soft); overflow: auto; max-height: 90vh; }
.exp canvas { max-width: 100%; max-height: 82vh; box-shadow: 0 2px 12px rgba(0,0,0,.25); border-radius: 4px; }
.exp .acoes { display: flex; gap: 8px; flex-wrap: wrap; margin-top: auto; }
.exp .aviso-exp { color: var(--warn); font-size: 12.5px; }
.btn.primario { background: var(--accent); border-color: var(--accent); color: #fff; }
@media (max-width: 800px) { .exp { grid-template-columns: 1fr; } .exp .ops { border-right: 0; border-bottom: 1px solid var(--line); } }
.cel .pt { position: absolute; top: 2px; right: 2px; width: 6px; height: 6px; border-radius: 50%; background: var(--warn); }
.top li { display: grid; grid-template-columns: 110px 1fr 40px; gap: 8px; align-items: center; padding: 3px 0; cursor: pointer; font-size: 13px; }
.top li:hover { color: var(--accent); }
.top ol { list-style: none; padding: 0; margin: 0; }
.barra { height: 10px; background: var(--soft); border-radius: 99px; overflow: hidden; display: flex; }
.barra i { display: block; height: 100%; background: var(--h5); }
.barra i.rev { background: var(--h2); }
.num { text-align: right; font-variant-numeric: tabular-nums; }
.vazio { color: var(--muted); padding: 24px; text-align: center; }
.tag { display: inline-block; font-size: 11.5px; padding: 1px 7px; border-radius: 99px; background: var(--soft); color: var(--muted); white-space: nowrap; }
.tag.ok { background: var(--ok-soft); color: var(--ok); }
.tag.rev { background: var(--warn-soft); color: var(--warn); }
aside h2 { margin: 0; font-size: 18px; }
.nav { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin: 6px 0 10px; }
.sub { color: var(--muted); font-size: 12.5px; }
.disp { font-size: 13.5px; margin: 4px 0; white-space: pre-wrap; }
.disp.morto { color: var(--muted); text-decoration: line-through; }
.disp small { display: block; color: var(--muted); font-size: 11.5px; text-decoration: none; }
.texto-art { max-height: 320px; overflow: auto; border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; background: var(--bg); }
.q { border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; margin: 10px 0; }
.q .apl { font-size: 12px; color: var(--muted); margin-bottom: 4px; }
.q .en { white-space: pre-wrap; font-size: 13.5px; display: -webkit-box; -webkit-line-clamp: 5; -webkit-box-orient: vertical; overflow: hidden; }
.q.aberta .en { -webkit-line-clamp: unset; display: block; }
.q .certa { background: var(--ok-soft); border-radius: 6px; padding: 6px 8px; margin-top: 6px; font-size: 13px; }
.q .aviso { background: var(--warn-soft); color: var(--warn); border-radius: 6px; padding: 6px 8px; margin-top: 6px; font-size: 12.5px; }
.q .pe { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin-top: 8px; }
.linkbt { border: 0; background: none; padding: 0; color: var(--accent); cursor: pointer; text-decoration: underline; font-size: 12.5px; }
.abas { display: flex; gap: 6px; margin: 12px 0 4px; }
.abas .btn[aria-pressed="true"] { background: var(--accent); color: #fff; border-color: var(--accent); }
@media (max-width: 1000px) {
  .app { grid-template-columns: 1fr; height: auto; }
  aside { border-left: 0; border-top: 1px solid var(--line); }
  .filtros .lei { min-width: 0; width: 100%; }
}
</style>
</head>
<body>
<header>
  <h1>Mapa da lei</h1>
  <div class="filtros">
    <label class="lei">Lei<input type="search" id="f-lei" list="l-leis" placeholder="digite: constituição, CPC, 8.112…" autocomplete="off"></label>
    <datalist id="l-leis"></datalist>
    <label>Banca<select id="f-banca"><option value="">todas</option></select></label>
    <label>De<select id="f-de"></select></label>
    <label>Até<select id="f-ate"></select></label>
    <label>Cargo<input type="search" id="f-cargo" placeholder="ex.: juiz"></label>
    <label class="marca"><input type="checkbox" id="f-rev"> incluir sugestões (não confirmadas)</label>
  </div>
  <div class="direita"><a class="btn" href="/revisao.html">Revisão</a></div>
</header>
<dialog id="d-exp" aria-label="Exportar imagem">
  <div class="exp">
    <div class="ops">
      <strong>Exportar imagem</strong>
      <label>Formato<select id="e-formato">
        <option value="1080x1350">Instagram feed (4:5) — 1080×1350</option>
        <option value="1080x1080">Instagram quadrado — 1080×1080</option>
        <option value="1080x1920">Stories / Reels / TikTok — 1080×1920</option>
        <option value="1920x1080">Vídeo YouTube (16:9) — 1920×1080</option>
        <option value="3840x2160">Vídeo 4K (16:9) — 3840×2160</option>
      </select></label>
      <label>Artigos<select id="e-quais">
        <option value="todos" selected>todos os artigos da lei (os nunca cobrados ficam apagados)</option>
        <option value="top20">os 20 mais cobrados</option>
        <option value="top30">os 30 mais cobrados</option>
        <option value="top50">os 50 mais cobrados</option>
        <option value="cobrados">só os já cobrados</option>
      </select></label>
      <label>Ordem<select id="e-ordem">
        <option value="lei" selected>na ordem da lei</option>
        <option value="qtd">mais cobrados primeiro</option>
      </select></label>
      <label>Tema<select id="e-tema"><option value="escuro">escuro</option><option value="claro">claro</option></select></label>
      <label class="marca"><input type="checkbox" id="e-num" checked> mostrar o nº de questões no quadrado</label>
      <label class="marca"><input type="checkbox" id="e-rank"> mostrar a posição (1º, 2º...)</label>
      <label>Título<textarea id="e-titulo" rows="2"></textarea></label>
      <label>Subtítulo<textarea id="e-sub" rows="2"></textarea></label>
      <label>Rodapé (seu @, site...)<input type="text" id="e-rodape" placeholder="@seuperfil"></label>
      <p class="aviso-exp" id="e-aviso"></p>
      <div class="acoes"><button class="btn primario" type="button" id="e-baixar">Baixar PNG</button>
        <button class="btn" type="button" id="e-copiar">Copiar imagem</button>
        <button class="btn" type="button" id="e-fechar">Fechar</button></div>
    </div>
    <div class="previa"><canvas id="e-canvas" width="1080" height="1350"></canvas></div>
  </div>
</dialog>
<div class="app">
  <main id="principal"><p class="vazio">Escolha uma lei no campo acima.</p></main>
  <aside id="painel" aria-live="polite"><p class="vazio">Clique num artigo do mapa para ver o texto e as questões que o cobram.</p></aside>
</div>
<script>
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const fmt = (n) => Number(n || 0).toLocaleString("pt-BR");
const FONTE = {citado: "citado no texto", citado_distrator: "citado numa alternativa errada", citado_contexto: "citado só como contexto do caso", citado_faixa: "artigo de uma faixa citada", inferido_rerank: "reordenador (vários sinais)", inferido_literal_enunciado: "transcrição no enunciado",
  inferido_literal_correta: "transcrição na alternativa certa", inferido_bm25: "BM25 (vocabulário)", inferido_vizinho: "questão parecida já rotulada",
  revisado: "acrescentado por você"};
let NORMAS = [], N = null, sel = null, aba = "artigo", fechadas = new Set();

async function api(rota) {
  const r = await fetch(rota); const j = await r.json();
  if (!r.ok) throw new Error(j.erro || r.statusText);
  return j;
}
function rotuloNorma(n) { return `${n.sigla ? n.sigla + " — " : ""}${n.nome} (${fmt(n.questoes)} questões)`; }
function filtros() {
  const cargo = $("#f-cargo").value.trim().toLowerCase();
  return {banca: $("#f-banca").value, de: +$("#f-de").value || 0, ate: +$("#f-ate").value || 9999, rev: $("#f-rev").checked,
          cargos: cargo && N ? new Set(N.dic.cargos.map((c, i) => c.toLowerCase().includes(cargo) ? i : -1).filter((i) => i >= 0)) : null};
}
function passa(f, ok, banca, ano, cargo) {
  return (f.rev || ok) && (!f.banca || N.dic.bancas[banca] === f.banca) && (ano == null || (ano >= f.de && ano <= f.ate))
    && (!f.cargos || f.cargos.has(cargo));
}
function calcular() {
  const f = filtros(), porArt = new Map(), okArt = new Map(), desat = new Set(), qArt = new Set(), qLei = new Set();
  for (const [a, q, ok, b, ano, c, d] of N.linhas_art) {
    if (!passa(f, ok, b, ano, c)) continue;
    if (!porArt.has(a)) { porArt.set(a, new Set()); okArt.set(a, new Set()); }
    porArt.get(a).add(q); if (ok) okArt.get(a).add(q); qArt.add(q); if (d) desat.add(a);
  }
  for (const [q, ok, b, ano, c] of N.linhas_lei) if (passa(f, ok, b, ano, c)) qLei.add(q);
  qArt.forEach((q) => qLei.add(q));
  return {porArt, okArt, desat, qArt, qLei};
}
function nivel(n, max) {
  if (!n) return 0;
  const r = Math.log(1 + n) / Math.log(1 + max);
  return Math.min(5, 1 + Math.floor(r * 4.999));
}
let soQuadrados = false, quadSoCobrados = false, quadOrdem = "lei";
try { const p = JSON.parse(localStorage.getItem("lei-quadrados-v2") || "{}"); soQuadrados = !!p.on; quadSoCobrados = p.cob === true; quadOrdem = p.ordem || "lei"; } catch (e) {}
function guardar() { try { localStorage.setItem("lei-quadrados-v2", JSON.stringify({on: soQuadrados, cob: quadSoCobrados, ordem: quadOrdem})); } catch (e) {} }
function quadrados(C, max) {
  let idxs = N.artigos.map((a, i) => i).filter((i) => !quadSoCobrados || C.porArt.has(i));
  const n = (i) => C.porArt.has(i) ? C.porArt.get(i).size : 0;
  if (quadOrdem === "qtd") idxs.sort((x, y) => n(y) - n(x));
  if (!idxs.length) return `<p class="vazio">Nenhum artigo cobrado com estes filtros.</p>`;
  return `<div class="quadrados">${idxs.map((i) => {
    const a = N.artigos[i];
    return `<button class="cel n${nivel(n(i), max)} ${a.v ? "" : "revog"} ${sel === a.a ? "sel" : ""}" type="button" data-i="${i}"
      title="art. ${esc(a.a)}${a.r ? " — " + esc(a.r) : ""}: ${n(i)} questão(ões)">Art. ${esc(a.a)}<small>${n(i)} ${n(i) === 1 ? "questão" : "questões"}</small>${C.desat.has(i) ? `<span class="pt"></span>` : ""}</button>`;
  }).join("")}</div>`;
}

// ------------------------------------------------------------------ exportar imagem
const PALETA = {
  escuro: {bg: "#0f1218", ink: "#eef1f6", muted: "#97a1ad", vazio: "#1d232c", borda: "#2b3139",
           niveis: ["#1f2a45", "#2a3d6e", "#3a5599", "#5576c8", "#86a3f2"], tinta: ["#eef1f6", "#eef1f6", "#ffffff", "#ffffff", "#0f1218"]},
  claro: {bg: "#ffffff", ink: "#1b1f24", muted: "#5d6673", vazio: "#eef1f5", borda: "#dfe3e8",
          niveis: ["#dfe7fb", "#b9cbf5", "#8eaaee", "#5f84e3", "#2f5bd3"], tinta: ["#1b1f24", "#1b1f24", "#1b1f24", "#ffffff", "#ffffff"]},
};
function textoFiltros(C) {
  const f = filtros(), partes = [];
  if (f.banca) partes.push(f.banca.toUpperCase());
  const de = $("#f-de").value, ate = $("#f-ate").value;
  if (de || ate) partes.push(de && ate ? (de === ate ? de : `${de}–${ate}`) : de ? `desde ${de}` : `até ${ate}`);
  if ($("#f-cargo").value.trim()) partes.push($("#f-cargo").value.trim());
  partes.push(`${fmt(C.qArt.size)} questões com artigo identificado`);
  return partes.join(" · ");
}
function abrirExportar() {
  const C = calcular();
  if (!$("#e-titulo").dataset.editado) $("#e-titulo").value = `Mapa dos artigos cobrados — ${N.sigla || N.nome}`;
  if (!$("#e-sub").dataset.editado) $("#e-sub").value = textoFiltros(C);
  if (!$("#e-ordem").dataset.editado) $("#e-ordem").value = $("#e-quais").value.startsWith("top") ? "qtd" : "lei";
  $("#d-exp").showModal(); desenharExport();
}
function quebrar(ctx, texto, largura) {
  const linhas = [];
  for (const par of String(texto || "").split("\n")) {
    let linha = "";
    for (const p of par.split(/\s+/)) {
      const t = linha ? linha + " " + p : p;
      if (ctx.measureText(t).width > largura && linha) { linhas.push(linha); linha = p; } else linha = t;
    }
    if (linha) linhas.push(linha);
  }
  return linhas;
}
function retangulo(ctx, x, y, w, h, r) {
  ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}
function desenharExport() {
  const C = calcular(), [W, H] = $("#e-formato").value.split("x").map(Number), P = PALETA[$("#e-tema").value];
  const cv = $("#e-canvas"); cv.width = W; cv.height = H;
  const ctx = cv.getContext("2d"), u = Math.min(W, H) / 1080;      // unidade: 1 px num lado de 1080
  const fonte = (peso, tam) => `${peso} ${Math.round(tam)}px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`;
  ctx.fillStyle = P.bg; ctx.fillRect(0, 0, W, H);
  const M = 64 * u;
  // itens
  const n = (i) => C.porArt.has(i) ? C.porArt.get(i).size : 0;
  let idxs = N.artigos.map((a, i) => i);
  const quais = $("#e-quais").value;
  if (quais !== "todos") idxs = idxs.filter((i) => n(i) > 0);
  const porQtd = [...idxs].sort((x, y) => n(y) - n(x));
  if (quais.startsWith("top")) { const k = +quais.slice(3); const keep = new Set(porQtd.slice(0, k)); idxs = idxs.filter((i) => keep.has(i)); }
  const rank = new Map(porQtd.map((i, k) => [i, k + 1]));
  if ($("#e-ordem").value === "qtd") idxs.sort((x, y) => n(y) - n(x));
  const max = Math.max(1, ...idxs.map(n));
  // título e subtítulo
  let y = M;
  ctx.fillStyle = P.ink; ctx.textBaseline = "top";
  ctx.font = fonte(700, 58 * u);
  for (const l of quebrar(ctx, $("#e-titulo").value, W - 2 * M)) { ctx.fillText(l, M, y); y += 68 * u; }
  ctx.fillStyle = P.muted; ctx.font = fonte(400, 30 * u);
  y += 6 * u;
  for (const l of quebrar(ctx, $("#e-sub").value, W - 2 * M)) { ctx.fillText(l, M, y); y += 40 * u; }
  y += 26 * u;
  // rodapé: legenda + crédito
  const rodapeH = 96 * u, yRod = H - M - rodapeH;
  // grade
  const areaW = W - 2 * M, areaH = yRod - y - 24 * u, g = 12 * u, total = idxs.length;
  let lado = 10, cols = 1;
  for (let s = Math.min(areaW, areaH); s >= 10; s -= 1) {
    const c = Math.max(1, Math.floor((areaW + g) / (s + g))), r = Math.ceil(total / c);
    if (r * (s + g) - g <= areaH) { lado = s; cols = c; break; }
  }
  const rows = Math.ceil(total / cols), gradeW = cols * (lado + g) - g, gradeH = rows * (lado + g) - g;
  const x0 = M + (areaW - gradeW) / 2, y0 = y + Math.max(0, (areaH - gradeH) / 2);
  const mostrarNum = $("#e-num").checked, mostrarRank = $("#e-rank").checked;
  let tam = 10;
  idxs.forEach((i, k) => {
    const a = N.artigos[i], q = n(i), nv = nivel(q, max);
    if (k === 0) {        // um tamanho de letra só, o que cabe no rótulo mais largo ("Art. 103-A")
      tam = lado * 0.26; ctx.font = fonte(700, tam);
      const largura = Math.max(...idxs.map((j) => ctx.measureText(`Art. ${N.artigos[j].a}`).width));
      tam = Math.max(6, tam * Math.min(1, lado * 0.86 / largura));
    }
    const x = x0 + (k % cols) * (lado + g), yy = y0 + Math.floor(k / cols) * (lado + g);
    retangulo(ctx, x, yy, lado, lado, Math.max(4, lado * 0.12));
    ctx.fillStyle = nv ? P.niveis[nv - 1] : P.vazio; ctx.fill();
    if (!nv) { ctx.strokeStyle = P.borda; ctx.lineWidth = Math.max(1, 2 * u); ctx.stroke(); }
    const tinta = nv ? P.tinta[nv - 1] : P.muted;
    ctx.fillStyle = tinta; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    const rotulo = `Art. ${a.a}`;
    ctx.font = fonte(700, tam);
    const temSub = mostrarNum && lado >= 60 * u;
    ctx.fillText(rotulo, x + lado / 2, yy + lado * (temSub ? 0.42 : 0.5));
    if (temSub) {
      ctx.font = fonte(400, Math.min(tam * 0.62, lado * 0.15));
      ctx.globalAlpha = 0.85; ctx.fillText(`${q} ${q === 1 ? "questão" : "questões"}`, x + lado / 2, yy + lado * 0.68); ctx.globalAlpha = 1;
    }
    if (mostrarRank && rank.has(i) && lado >= 50 * u) {
      ctx.font = fonte(700, lado * 0.12); ctx.textAlign = "left"; ctx.textBaseline = "top";
      ctx.globalAlpha = 0.8; ctx.fillText(`${rank.get(i)}º`, x + lado * 0.08, yy + lado * 0.06); ctx.globalAlpha = 1;
    }
    ctx.textAlign = "left"; ctx.textBaseline = "top";
  });
  // legenda
  ctx.font = fonte(400, 24 * u); ctx.fillStyle = P.muted; ctx.textBaseline = "middle";
  let lx = M; const ly = yRod + 28 * u;
  if (idxs.some((i) => !n(i))) {        // há artigo nunca cobrado na imagem: explica o quadrado apagado
    retangulo(ctx, lx, ly - 14 * u, 40 * u, 28 * u, 5 * u); ctx.fillStyle = P.vazio; ctx.fill();
    ctx.strokeStyle = P.borda; ctx.lineWidth = Math.max(1, 2 * u); ctx.stroke();
    lx += 50 * u; ctx.fillStyle = P.muted; ctx.fillText("nunca cobrado", lx, ly);
    lx += ctx.measureText("nunca cobrado").width + 36 * u;
  }
  ctx.fillText("menos cobrado", lx, ly); lx += ctx.measureText("menos cobrado").width + 14 * u;
  P.niveis.forEach((c) => { retangulo(ctx, lx, ly - 14 * u, 40 * u, 28 * u, 5 * u); ctx.fillStyle = c; ctx.fill(); lx += 46 * u; });
  ctx.fillStyle = P.muted; ctx.fillText("mais cobrado", lx + 8 * u, ly);
  // crédito
  ctx.font = fonte(600, 26 * u); ctx.fillStyle = P.ink;
  const rod = $("#e-rodape").value.trim();
  if (rod) ctx.fillText(rod, M, yRod + 76 * u);
  ctx.font = fonte(400, 22 * u); ctx.fillStyle = P.muted; ctx.textAlign = "right";
  ctx.fillText("Nº de questões distintas por artigo", W - M, yRod + 76 * u); ctx.textAlign = "left";
  $("#e-aviso").textContent = lado < 70 * u ? `São ${total} artigos: os quadrados ficaram pequenos. No celular (Instagram), o texto pode não dar para ler; para mostrar a lei inteira, prefira o vídeo em 4K (dá para dar zoom na edição) ou escolha "os 20/30/50 mais cobrados".` : "";
}
function nomeArquivo() {
  const [W, H] = $("#e-formato").value.split("x");
  return `mapa-${(N.sigla || N.norma).replace(/[^\w.-]+/g, "-")}-${W}x${H}.png`;
}
$("#e-baixar").onclick = () => $("#e-canvas").toBlob((b) => {
  const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = nomeArquivo();
  document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
}, "image/png");
$("#e-copiar").onclick = () => $("#e-canvas").toBlob(async (b) => {
  try { await navigator.clipboard.write([new ClipboardItem({"image/png": b})]); $("#e-aviso").textContent = "Imagem copiada: cole no app ou no editor de vídeo."; }
  catch (e) { $("#e-aviso").textContent = "O navegador não deixou copiar; use Baixar PNG."; }
}, "image/png");
$("#e-fechar").onclick = () => $("#d-exp").close();
$("#e-quais").addEventListener("change", () => {
  if (!$("#e-ordem").dataset.editado) $("#e-ordem").value = $("#e-quais").value.startsWith("top") ? "qtd" : "lei";
});
["#e-formato", "#e-quais", "#e-ordem", "#e-tema", "#e-num", "#e-rank"].forEach((sel) => $(sel).addEventListener("change", () => { $(sel).dataset.editado = 1; desenharExport(); }));
["#e-titulo", "#e-sub", "#e-rodape"].forEach((sel) => $(sel).addEventListener("input", () => { $(sel).dataset.editado = 1; desenharExport(); }));

function desenharMapa() {
  const C = calcular(), max = Math.max(1, ...[...C.porArt.values()].map((s) => s.size));
  const cobrados = [...C.porArt.keys()].length, total = N.artigos.length;
  const nDesat = [...C.desat].length;
  const grupos = new Map();
  N.artigos.forEach((a, i) => { if (!grupos.has(a.s)) grupos.set(a.s, []); grupos.get(a.s).push(i); });
  const ordem = [...grupos.keys()].sort((x, y) => (x < 0) - (y < 0) || x - y);
  const top = [...C.porArt.entries()].sort((x, y) => y[1].size - x[1].size).slice(0, 15);
  const maxTop = top.length ? top[0][1].size : 1;
  $("#principal").innerHTML = `
    <div class="kpis">
      <div class="kpi"><b>${fmt(C.qLei.size)}</b><span>questões cobram a lei</span></div>
      <div class="kpi"><b>${fmt(C.qArt.size)}</b><span>com artigo identificado</span></div>
      <div class="kpi"><b>${fmt(cobrados)} <small style="font-size:13px;color:var(--muted)">de ${fmt(total)}</small></b><span>artigos cobrados</span></div>
      <div class="kpi"><b>${fmt(nDesat)}</b><span>artigos com questão alterada depois da prova</span></div>
    </div>
    <section class="bloco"><h2>${esc(N.sigla ? N.sigla + " — " : "")}${esc(N.nome)}</h2>
      <div class="legenda">Questões por artigo:
        <i style="background:var(--card)"></i>0 <i style="background:var(--h1)"></i><i style="background:var(--h2)"></i><i style="background:var(--h3)"></i><i style="background:var(--h4)"></i><i style="background:var(--h5)"></i> ${fmt(max)}
        · <i class="cel revog" style="min-width:18px;height:14px"></i> revogado · <span style="color:var(--warn)">●</span> questão com artigo alterado depois da prova
        ${N.url ? ` · <a class="btn link-ext" href="${esc(N.url)}" target="_blank" rel="noopener">Planalto ↗</a>` : ""}
        ${soQuadrados ? "" : `<button class="btn" type="button" id="b-tudo">${fechadas.size ? "Abrir todas as seções" : "Fechar todas as seções"}</button>`}</div>
      <div class="opcoes-q"><label><input type="checkbox" id="b-quad" ${soQuadrados ? "checked" : ""}> só os quadrados (Art. N + cor)</label>
        ${soQuadrados ? `<label><input type="checkbox" id="b-quad-cob" ${quadSoCobrados ? "checked" : ""}> esconder os nunca cobrados</label>
          <label>Ordem <select id="b-quad-ordem"><option value="lei" ${quadOrdem === "lei" ? "selected" : ""}>da lei</option><option value="qtd" ${quadOrdem === "qtd" ? "selected" : ""}>mais cobrados</option></select></label>` : ""}
        <button class="btn primario" type="button" id="b-exportar">🖼 Exportar imagem (Instagram / vídeo)</button></div>
      ${soQuadrados ? quadrados(C, max) : `<div id="mapa">${ordem.map((s) => {
        const idxs = grupos.get(s), qs = new Set();
        idxs.forEach((i) => (C.porArt.get(i) || []).forEach((q) => qs.add(q)));
        const nome = s < 0 ? "Fora do texto baixado (artigo citado que não aparece na lei atual)" : N.secoes[s];
        const fechada = fechadas.has(s);
        return `<div class="secao"><button class="cab" type="button" data-s="${s}" aria-expanded="${!fechada}">
            <span class="seta">${fechada ? "▸" : "▾"}</span><span class="nome">${esc(nome)}</span>
            <span class="conta">${fmt(qs.size)} questões · ${idxs.filter((i) => C.porArt.has(i)).length}/${idxs.length} artigos</span></button>
          ${fechada ? "" : `<div class="grade">${idxs.map((i) => {
            const a = N.artigos[i], n = C.porArt.has(i) ? C.porArt.get(i).size : 0;
            return `<button class="cel n${nivel(n, max)} ${a.v ? "" : "revog"} ${sel === a.a ? "sel" : ""}" type="button" data-i="${i}"
              title="art. ${esc(a.a)}${a.r ? " — " + esc(a.r) : ""}: ${n} questão(ões)${a.v ? "" : " (revogado)"}">${esc(a.a)}${C.desat.has(i) ? `<span class="pt"></span>` : ""}</button>`;
          }).join("")}</div>`}</div>`;
      }).join("")}</div>`}</section>
    <section class="bloco top"><h2>Artigos mais cobrados</h2>${top.length ? `<ol>${top.map(([i, s]) => {
      const a = N.artigos[i], ok = C.okArt.get(i).size;
      return `<li data-i="${i}"><span>art. ${esc(a.a)}</span><div class="barra" title="${ok} confiáveis de ${s.size}"><i style="width:${100 * ok / maxTop}%"></i><i class="rev" style="width:${100 * (s.size - ok) / maxTop}%"></i></div><span class="num">${s.size}</span></li>`;
    }).join("")}</ol>` : `<p class="vazio">Nenhum artigo com estes filtros.</p>`}</section>
    <section class="bloco"><h2>Sem artigo identificado</h2>
      <p style="margin:0">${fmt(C.qLei.size - C.qArt.size)} questões cobram esta lei, mas o artigo ainda não foi identificado.
      <button class="btn" type="button" id="b-sem">Ver essas questões</button></p></section>`;
  document.querySelectorAll(".grade .cel, .quadrados .cel").forEach((b) => b.onclick = () => abrirArtigo(N.artigos[+b.dataset.i].a));
  document.querySelectorAll(".top li").forEach((li) => li.onclick = () => abrirArtigo(N.artigos[+li.dataset.i].a));
  document.querySelectorAll(".secao .cab").forEach((b) => b.onclick = () => { const s = +b.dataset.s; fechadas.has(s) ? fechadas.delete(s) : fechadas.add(s); desenharMapa(); });
  if ($("#b-tudo")) $("#b-tudo").onclick = () => { if (fechadas.size) fechadas.clear(); else N.artigos.forEach((a) => fechadas.add(a.s)); desenharMapa(); };
  $("#b-quad").onchange = () => { soQuadrados = $("#b-quad").checked; guardar(); desenharMapa(); };
  if ($("#b-quad-cob")) $("#b-quad-cob").onchange = () => { quadSoCobrados = $("#b-quad-cob").checked; guardar(); desenharMapa(); };
  if ($("#b-quad-ordem")) $("#b-quad-ordem").onchange = () => { quadOrdem = $("#b-quad-ordem").value; guardar(); desenharMapa(); };
  $("#b-exportar").onclick = abrirExportar;
  $("#b-sem").onclick = semArtigo;
}
function passaQuestao(q) {
  const f = filtros();
  if (!f.rev && q.status && q.status !== "ok") return false;
  if (!q.aplicacoes || !q.aplicacoes.length) return true;
  return q.aplicacoes.some((a) => (!f.banca || a.banca === f.banca) && (a.ano == null || (a.ano >= f.de && a.ano <= f.ate))
    && (!f.cargos || (a.cargo || "").toLowerCase().includes($("#f-cargo").value.trim().toLowerCase())));
}
function cartaoQuestao(q) {
  const apl = q.aplicacoes.map((a) => `${(a.banca || "").toUpperCase()} ${a.ano || ""} · ${esc(a.cargo)} <span title="${esc(a.concurso)}">(${esc((a.concurso || "").slice(0, 50))})</span>`).join("<br>");
  const d = q.desatualizada;
  return `<article class="q"><div class="apl">${apl}</div>
    ${q.apoio ? `<details><summary class="sub">texto de apoio</summary><div class="en" style="-webkit-line-clamp:unset;display:block;color:var(--muted)">${esc(q.apoio)}</div></details>` : ""}
    <div class="en">${esc(q.enunciado)}</div>
    ${q.correta ? `<div class="certa"><b>Correta:</b> ${esc(q.correta)}</div>` : ""}
    ${d ? `<div class="aviso">⚠ Artigo ${d.motivo === "revogado" ? "revogado" : "alterado"} em ${d.ano_mudanca}${d.alterado_por ? ` (${esc(d.alterado_por)})` : ""}${d.dispositivos ? ": " + esc(d.dispositivos) : ""} — prova de ${d.ano_prova}. Confira se o gabarito ainda vale.</div>` : ""}
    <div class="pe"><span class="tag ${q.status === "ok" ? "ok" : "rev"}">${q.status === "ok" ? "confiável" : "sugestão"}</span>
      <span class="tag">${esc(FONTE[q.fonte] || q.fonte)}</span>${q.revisado ? `<span class="tag ok">revisado por você</span>` : ""}
      <button class="linkbt" type="button" data-mais>ver tudo</button>
      <a class="btn" href="/revisao.html?id=${encodeURIComponent(q.id)}" target="_blank" rel="noopener" style="margin-left:auto">Abrir na revisão ↗</a></div></article>`;
}
function ligarCartoes() {
  document.querySelectorAll(".q [data-mais]").forEach((b) => b.onclick = () => { const q = b.closest(".q"); q.classList.toggle("aberta"); b.textContent = q.classList.contains("aberta") ? "ver menos" : "ver tudo"; });
}
async function abrirArtigo(art) {
  sel = art; aba = "artigo";
  document.querySelectorAll(".grade .cel.sel, .quadrados .cel.sel").forEach((c) => c.classList.remove("sel"));
  document.querySelectorAll(".grade .cel, .quadrados .cel").forEach((c) => { if (N.artigos[+c.dataset.i].a === art) c.classList.add("sel"); });
  const p = new URLSearchParams(location.search); p.set("art", art); history.replaceState(null, "", "?" + p);
  $("#painel").innerHTML = `<p class="vazio">carregando…</p>`;
  const r = await api(`/api/lei/artigo?norma=${encodeURIComponent(N.norma)}&artigo=${encodeURIComponent(art)}`);
  const qs = r.questoes.filter(passaQuestao);
  const sugest = $("#f-rev").checked ? 0 : r.questoes.filter((q) => q.status !== "ok").length;
  const foraFiltro = r.questoes.length - qs.length - sugest;
  const ocultas = [sugest ? `${sugest} sugestões não confirmadas ocultas — marque "incluir sugestões"` : "",
                   foraFiltro > 0 ? `${foraFiltro} fora dos filtros` : ""].filter(Boolean).join("; ");
  $("#painel").innerHTML = `<h2>art. ${esc(art)} <small class="sub">${esc(N.sigla || N.nome)}</small></h2>
    ${r.secao || r.rubrica ? `<div class="sub">${esc([r.secao, r.rubrica].filter(Boolean).join(" · "))}</div>` : ""}
    <div class="nav"><button class="btn" type="button" id="p-ant" ${r.anterior ? "" : "disabled"}>◀ ${r.anterior ? "art. " + esc(r.anterior) : ""}</button>
      <button class="btn" type="button" id="p-prox" ${r.proximo ? "" : "disabled"}>${r.proximo ? "art. " + esc(r.proximo) : ""} ▶</button>
      ${r.url ? `<a class="btn link-ext" href="${esc(r.url)}" target="_blank" rel="noopener">Planalto ↗</a>` : ""}</div>
    <div class="texto-art">${r.dispositivos.length ? r.dispositivos.map((d) => `<div class="disp ${d.vigente ? "" : "morto"}">${esc(d.texto)}${d.nota ? `<small>${esc(d.nota)}</small>` : ""}</div>`).join("") : `<p class="sub">Artigo não está no texto baixado desta lei.</p>`}</div>
    <h3 style="margin:16px 0 0;font-size:14px">${qs.length} questão(ões) cobram este artigo${ocultas ? ` <small class="sub">(${ocultas})</small>` : ""}</h3>
    ${qs.map(cartaoQuestao).join("") || `<p class="vazio">Nenhuma questão com estes filtros. Marque "incluir sugestões" para ver as não confirmadas.</p>`}
    ${r.questoes.length >= 200 ? `<p class="sub">Mostrando as 200 primeiras.</p>` : ""}`;
  if (r.anterior) $("#p-ant").onclick = () => abrirArtigo(r.anterior);
  if (r.proximo) $("#p-prox").onclick = () => abrirArtigo(r.proximo);
  ligarCartoes(); $("#painel").scrollTop = 0;
  if (window.innerWidth < 1000) $("#painel").scrollIntoView({block: "start"});     // no celular o painel fica embaixo
}
async function semArtigo() {
  sel = null; desenharMapa();
  $("#painel").innerHTML = `<p class="vazio">carregando…</p>`;
  const r = await api(`/api/lei/sem_artigo?norma=${encodeURIComponent(N.norma)}`);
  const qs = r.questoes.filter(passaQuestao);
  const FL = {citada: "lei citada", artigo: "pelo artigo", inferida: "lei provável (questões parecidas)"};
  $("#painel").innerHTML = `<h2>Sem artigo identificado</h2>
    <p class="sub">Questões que cobram ${esc(N.sigla || N.nome)} sem artigo identificado. Abra na revisão e use "Procurar o artigo certo na lei" para achá-lo: cada artigo que você confirmar ensina o sistema (python -m provas aprender).</p>
    ${qs.map((q) => cartaoQuestao({...q, fonte: FL[q.fonte] || q.fonte})).join("") || `<p class="vazio">Nenhuma com estes filtros.</p>`}
    ${r.total > r.questoes.length ? `<p class="sub">Mostrando ${r.questoes.length} de ${fmt(r.total)}.</p>` : ""}`;
  ligarCartoes(); $("#painel").scrollTop = 0;
}
async function carregarLei(id) {
  $("#principal").innerHTML = `<p class="vazio">carregando a lei…</p>`;
  $("#painel").innerHTML = `<p class="vazio">Clique num artigo do mapa para ver o texto e as questões que o cobram.</p>`;
  try { N = await api(`/api/lei/estrutura?norma=${encodeURIComponent(id)}`); }
  catch (e) { $("#principal").innerHTML = `<p class="vazio">${esc(e.message)}</p>`; return; }
  sel = null; fechadas = new Set();
  const n = NORMAS.find((x) => x.id === id); $("#f-lei").value = n ? rotuloNorma(n) : id;
  const bancas = [...new Set(N.dic.bancas)].sort();
  const atualB = $("#f-banca").value;
  $("#f-banca").innerHTML = `<option value="">todas</option>` + bancas.map((b) => `<option value="${esc(b)}">${esc(b.toUpperCase())}</option>`).join("");
  $("#f-banca").value = bancas.includes(atualB) ? atualB : "";
  const anos = [...new Set([...N.linhas_art.map((l) => l[4]), ...N.linhas_lei.map((l) => l[3])].filter(Boolean))].sort();
  const de = $("#f-de").value, ate = $("#f-ate").value;
  $("#f-de").innerHTML = `<option value="">início</option>` + anos.map((a) => `<option>${a}</option>`).join("");
  $("#f-ate").innerHTML = `<option value="">fim</option>` + anos.map((a) => `<option>${a}</option>`).join("");
  if (anos.includes(+de)) $("#f-de").value = de; if (anos.includes(+ate)) $("#f-ate").value = ate;
  const p = new URLSearchParams(location.search); const art = p.get("art");
  p.set("norma", id); history.replaceState(null, "", "?" + p);
  desenharMapa();
  if (art && N.artigos.some((a) => a.a === art)) abrirArtigo(art);
}
function escolherLei() {
  const v = $("#f-lei").value.trim(); if (!v) return;
  const n = NORMAS.find((x) => rotuloNorma(x) === v || x.id === v)
    || NORMAS.find((x) => (x.nome + " " + (x.sigla || "") + " " + x.id).toLowerCase().includes(v.toLowerCase()));
  if (n && (!N || n.id !== N.norma)) { const p = new URLSearchParams(location.search); p.delete("art"); history.replaceState(null, "", "?" + p); carregarLei(n.id); }
}
$("#f-lei").addEventListener("change", escolherLei);
$("#f-lei").addEventListener("keydown", (e) => { if (e.key === "Enter") escolherLei(); });
["#f-banca", "#f-de", "#f-ate", "#f-rev"].forEach((s) => $(s).addEventListener("change", () => { if (N) { desenharMapa(); if (sel) abrirArtigo(sel); } }));
let t; $("#f-cargo").addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { if (N) { desenharMapa(); if (sel) abrirArtigo(sel); } }, 350); });
document.addEventListener("keydown", (e) => {
  if (e.target.matches("input, select, textarea") || !sel) return;
  if (e.key === "ArrowRight") $("#p-prox")?.click(); else if (e.key === "ArrowLeft") $("#p-ant")?.click();
});
(async () => {
  try {
    NORMAS = (await api("/api/lei/normas")).normas;
    $("#l-leis").innerHTML = NORMAS.filter((n) => n.questoes || n.artigos_texto).map((n) => `<option value="${esc(rotuloNorma(n))}">`).join("");
    const id = new URLSearchParams(location.search).get("norma") || (NORMAS[0] && NORMAS[0].id);
    if (id) carregarLei(id);
  } catch (e) { $("#principal").innerHTML = `<p class="vazio">Erro: ${esc(e.message)}</p>`; }
})();
</script>
</body>
</html>
"""
