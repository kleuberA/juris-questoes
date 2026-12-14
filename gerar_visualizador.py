"""Gera visualizador.html (arquivo único, dados embutidos) com as questões de TODAS as bancas.

Lê o export (`python -m provas exportar --out data/questoes.jsonl`) e completa com os metadados
de caderno/concurso/banca de data/provas.db. Nada aqui é específico de uma banca: uma banca nova
aparece sozinha nos filtros e no cabeçalho.

Uso: python gerar_visualizador.py [export.jsonl] [saida.html]
As imagens das questões são referenciadas em data/raw/ (abra o HTML a partir da pasta do projeto).
"""
import json
import sqlite3
import sys
from pathlib import Path

entrada = Path(sys.argv[1] if len(sys.argv) > 1 else "data/questoes.jsonl")
saida = Path(sys.argv[2] if len(sys.argv) > 2 else "visualizador.html")

rows = [json.loads(linha) for linha in entrada.read_text(encoding="utf-8").splitlines() if linha.strip()]
con = sqlite3.connect("data/provas.db")
con.row_factory = sqlite3.Row
bancas = {r["id"]: r["nome"] for r in con.execute("SELECT id, nome FROM banca")}
concursos = {r["id"]: dict(r) for r in con.execute("SELECT * FROM concurso")}
cadernos = {}
for r in con.execute("""SELECT k.*, g.nome AS cargo_nome FROM caderno k LEFT JOIN cargo g ON g.id = k.cargo_id"""):
    cadernos[(r["concurso_id"], r["cargo_nome"], r["fase"], r["tipo"])] = dict(r)
CAMPOS_CAD = ("data_aplicacao", "url_prova", "url_gabarito", "gabarito_situacao", "n_questoes_esperado",
              "extrator_versao", "coletado_em", "pdf_sha256", "qa_status", "qa_alertas")


def aplicacao(a):
    cad = cadernos.get((a["concurso"], a["cargo"], a["fase"], a["tipo"])) or {}
    conc = concursos.get(a["concurso"], {})
    banca_id = conc.get("banca_id") or a["concurso"].split(":")[0]
    return {**a, "banca": bancas.get(banca_id, banca_id.upper()), "banca_id": banca_id,
            "exame": conc.get("nome"), "ano": conc.get("ano"), "orgao": conc.get("orgao"),
            "esfera": conc.get("esfera"), "pagina": conc.get("url_pagina"), "edital": conc.get("url_edital"),
            "caderno_id": cad.get("id"),
            **{k: cad.get(k) for k in CAMPOS_CAD}}


MOTIVOS = {"alternativas": "leitura das alternativas suspeita (vazia, repetida, gigante ou fora de 4-5)",
           "gabarito": "gabarito inconsistente (letra inexistente ou diverge de outro caderno)",
           "enunciado": "enunciado quase vazio (texto perdido na leitura, sem figura que o explique)",
           "legado": "veio do formato antigo, sem revisão"}
motivos_q = {r["id"]: r["qa_motivo"] for r in con.execute("SELECT id, qa_motivo FROM questao")}


def motivos_do_servidor(r, aps):
    """Por que o banco marcou a questão: motivos do QA + alertas dos cadernos que citam este número
    + alertas do caderno inteiro que afetam a leitura (cobertura baixa, PDF escaneado)."""
    saida = [MOTIVOS.get(m, m) for m in (motivos_q.get(r["id"]) or "").split(",") if m]
    for a in aps:
        try:
            alertas = json.loads(a.get("qa_alertas") or "[]")
        except ValueError:
            alertas = []
        for al in alertas:
            if al.startswith(f"questão {a['numero']}:"):
                saida.append(al.split(":", 1)[1].strip())
            elif "cobrem só" in al or "escaneado" in al:
                saida.append("Caderno inteiro: " + al)
    return list(dict.fromkeys(saida))


dados = [{
    "dq": motivos_do_servidor(r, [aplicacao(a) for a in r["aplicacoes"]]), "cor": bool(r.get("corrigida")),
    "id": r["id"], "ap": [aplicacao(a) for a in r["aplicacoes"]],
    "en": r["enunciado"], "apoio": r["texto_apoio"], "alt": r["alternativas"],
    "ok": r["resposta_correta"], "st": r["resposta_status"], "alt_ok": r["alt_correta_texto"],
    "qa": r["qa_status"], "disc": r["disciplina"], "jur": r["juridica"], "img": r["imagens"],
    "jn": r.get("juridica_nivel"), "jr": r.get("juridica_regra"),
} for r in rows]

HTML = r"""<!doctype html><html lang="pt-br"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Visualizador de questões</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--tx:#1d2330;--mut:#667085;--bd:#dfe3ea;--ok:#12805c;--okbg:#e6f6ef;--ac:#2f5bea;--warn:#b54708;--warnbg:#fff3e0}
@media(prefers-color-scheme:dark){:root{--bg:#12151c;--card:#1b202b;--tx:#e8ebf2;--mut:#98a2b3;--bd:#2c3342;--ok:#4cc79b;--okbg:#14352b;--ac:#7f9cff;--warn:#f5a45c;--warnbg:#3a2a14}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:15px/1.55 system-ui,Segoe UI,sans-serif}
header{position:sticky;top:0;z-index:5;background:var(--card);border-bottom:1px solid var(--bd);padding:10px 16px}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;max-width:980px;margin:0 auto}
input,select,button{font:inherit;color:var(--tx);background:var(--bg);border:1px solid var(--bd);border-radius:8px;padding:6px 10px;max-width:100%}
input[type=search]{flex:1 1 240px;min-width:0}button{cursor:pointer}button:disabled{opacity:.4;cursor:default}
select{max-width:260px}
main{max-width:980px;margin:0 auto;padding:16px}
.info{color:var(--mut);font-size:13px;margin:0 0 12px}
.q{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:16px;margin-bottom:14px}
.tag{background:var(--bg);border:1px solid var(--bd);border-radius:99px;padding:1px 9px;color:var(--mut);font-size:12px}
.tag.w{background:var(--warnbg);color:var(--warn);border-color:transparent}
.qh{margin:-4px 0 12px;padding-bottom:10px;border-bottom:1px solid var(--bd)}
.qt{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:6px}
.qid{font-weight:700;color:var(--ac)}.qn{background:var(--ac);color:#fff;border-radius:6px;padding:0 8px;font-size:13px;font-weight:600}
.qd{color:var(--mut);font-size:12px}
.qi{display:flex;flex-wrap:wrap;gap:2px 18px;font-size:13px;margin:2px 0}.qi span{color:var(--mut)}.qi b{color:var(--tx);font-weight:600}
a{color:var(--ac);text-decoration:none}a:hover{text-decoration:underline}
.also{font-size:12px;color:var(--mut);margin-top:4px}
.en{white-space:pre-wrap;margin:0 0 12px}.apoio{border-left:3px solid var(--bd);padding-left:10px;color:var(--mut);margin-bottom:12px;white-space:pre-wrap}
.inl{display:block;max-width:100%;background:#fff;border:1px solid var(--bd);border-radius:6px;margin:8px 0}
.imgs{margin:0 0 12px}.imgs img{max-width:100%;background:#fff;border:1px solid var(--bd);border-radius:6px;margin:0 8px 8px 0}
.alt{display:flex;gap:10px;padding:8px 10px;border:1px solid var(--bd);border-radius:8px;margin-bottom:6px}
.alt b{flex:none;width:1.4em}.alt.c{background:var(--okbg);border-color:var(--ok)}.alt.c b{color:var(--ok)}
details.md{margin-top:10px;border-top:1px dashed var(--bd);padding-top:8px;font-size:13px}details.md summary{cursor:pointer;color:var(--ac)}
.ap{border:1px solid var(--bd);border-radius:8px;margin:8px 0;overflow:hidden}.ap h4{margin:0;padding:6px 10px;background:var(--bg);font-size:13px}
table.m{width:100%;border-collapse:collapse}table.m td{padding:3px 10px;border-top:1px solid var(--bd);vertical-align:top;word-break:break-word}table.m td:first-child{width:34%;color:var(--mut);white-space:nowrap}
.pg{display:flex;gap:8px;justify-content:center;align-items:center;margin:18px 0}
button.perigo{border-color:var(--warn);color:var(--warn)}button.rm{font-size:12px;padding:2px 10px;margin-left:auto}
.q.removida{opacity:.55;border-style:dashed}.q.removida .en{text-decoration:line-through}
.q.defeito{border-left:6px solid #d92d20;background:linear-gradient(90deg,rgba(217,45,32,.07),transparent 40%),var(--card)}
.q.corrigida{border-left:6px solid var(--ok)}
.aviso-def{background:#fef3f2;border:1px solid #fda29b;color:#912018;border-radius:8px;padding:8px 12px;margin:0 0 12px;font-size:13px}
@media(prefers-color-scheme:dark){.aviso-def{background:#3b1a17;border-color:#7a2e26;color:#fda29b}}
.pdfv{border:1px solid var(--bd);border-radius:8px;margin:0 0 12px;overflow:hidden}
.pdfbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:6px 10px;border-bottom:1px solid var(--bd);font-size:13px}
.pdfbar a{margin-left:auto}
.pdfv .pdfimg{max-height:80vh;overflow:auto;background:#fff}
.pdfv img{display:block;width:100%;height:auto}
.pdfv .info{padding:10px;font-size:13px}
.aviso-def ul{margin:4px 0 6px 18px;padding:0}.aviso-def .acoes{display:flex;gap:8px;flex-wrap:wrap}
.tag.d{background:#d92d20;color:#fff;border-color:transparent;font-weight:600}.tag.ok{background:var(--okbg);color:var(--ok);border-color:transparent}
button.prim{background:var(--ac);color:#fff;border-color:transparent}
.ed{border:2px solid var(--ac);border-radius:10px;padding:12px;margin:0 0 12px;background:var(--bg)}
.ed label{display:block;font-size:12px;color:var(--mut);margin:8px 0 3px}.ed textarea{width:100%;font:inherit;color:var(--tx);background:var(--card);border:1px solid var(--bd);border-radius:8px;padding:6px 8px;resize:vertical}
.ed .linha-alt{display:flex;gap:8px;align-items:flex-start;margin-bottom:6px}.ed .linha-alt b{width:1.6em;padding-top:6px}.ed .linha-alt input[type=radio]{margin-top:9px}
.ed .acoes{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;align-items:center}.ed .msg{color:#d92d20;font-size:13px}
mark{background:#ffe58a;color:#000;border-radius:3px}
@media(max-width:600px){main{padding:12px}}
</style></head><body>
<header><div class="row">
<input id="busca" type="search" placeholder="Buscar no enunciado ou nas alternativas…">
<select id="banca"></select><select id="exame"></select><select id="ano"></select><select id="cargo"></select><select id="disc"></select>
<select id="tipo"></select>
<select id="leg"><option value="sim">Legislação (sugestão: sim)</option><option value="sim+revisar">Legislação + duvidosas</option><option value="revisar">Só duvidosas (revisar)</option><option value="nao">Sugestão: não jurídicas</option><option value="" selected>Todas as questões</option></select>
<select id="status"><option value="">Todos os gabaritos</option><option value="valido">Com gabarito</option><option value="alterada">Alterada</option><option value="anulada">Anuladas</option><option value="ausente">Sem gabarito</option></select>
<select id="qa"><option value="" selected>QA: todos</option><option value="ok">QA ok</option><option value="revisar">QA revisar</option></select>
<select id="def"><option value="">Defeitos: todas</option><option value="com">Só com defeito</option><option value="leit">Defeito de leitura (sem contar “sem gabarito”)</option><option value="sem">Sem defeito</option><option value="cor">Corrigidas por mim</option></select>
<label style="font-size:13px"><input type="checkbox" id="ocultar"> ocultar resposta</label>
<label style="font-size:13px"><input type="checkbox" id="abrir"> abrir metadados</label>
<select id="sit"><option value="ativas">Ativas</option><option value="removidas">Removidas</option><option value="todas">Ativas + removidas</option></select>
<button id="lote" class="perigo" disabled></button><span id="aviso" style="font-size:12px;color:var(--warn)"></span>
</div></header>
<main><p class="info" id="info"></p><div id="lista"></div><div class="pg"><button id="ant">← Anterior</button><span id="pag"></span><button id="prox">Próxima →</button></div></main>
<script>
const DADOS=__DADOS__;
/* ---- página do PDF ao lado da questão (servidor local; o PDF vem do cache, sem baixar) ---- */
const PDFV={};          // id da questão -> {cad, n, pg, total, rect, carregando, erro}
async function alternarPdf(id){
  if(PDFV[id]){delete PDFV[id];render(true);return}
  const q=DADOS.find(x=>x.id===id),a=A(q);
  PDFV[id]={cad:a.caderno_id,n:a.numero,pg:0,total:1,rect:null,carregando:true};render(true);
  try{const r=await fetch(`/api/localizar?cad=${a.caderno_id}&n=${a.numero}`);const j=await r.json();
    if(!r.ok)throw new Error(j.erro||r.status);
    Object.assign(PDFV[id],{pg:j.pagina,achada:j.pagina,total:j.total,rect:j.rect,carregando:false})}
  catch(e){if(PDFV[id])Object.assign(PDFV[id],{carregando:false,erro:String(e.message||e)})}
  render(true)}
function painelPdf(q){
  const v=PDFV[q.id];if(!v)return "";
  if(v.carregando)return `<div class="pdfv"><div class="info">Localizando a questão no PDF…</div></div>`;
  if(v.erro)return `<div class="pdfv"><div class="info">Não deu para abrir o PDF: ${esc(v.erro)}</div></div>`;
  const hl=v.rect&&v.pg===v.achada?"&hl="+v.rect.join(","):"";
  const aviso=v.rect?"":` · <b>questão não localizada automaticamente</b>, navegue pelas páginas`;
  return `<div class="pdfv"><div class="pdfbar"><button data-q="${esc(q.id)}" data-pdfpg="-1" ${v.pg?"":"disabled"}>‹</button>
    Página ${v.pg+1} de ${v.total}<button data-q="${esc(q.id)}" data-pdfpg="1" ${v.pg<v.total-1?"":"disabled"}>›</button>${aviso}
    <a href="/api/pdf?cad=${v.cad}#page=${v.pg+1}" target="_blank" rel="noopener">Abrir PDF inteiro</a></div>
    <div class="pdfimg"><img loading="lazy" src="/api/pagina?cad=${v.cad}&pg=${v.pg}${hl}" alt="página ${v.pg+1} do caderno"></div></div>`}
const POR=25;let pagina=0,vis=[];
const $=i=>document.getElementById(i);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const norm=s=>s.normalize("NFD").replace(/[̀-ͯ]/g,"").toLowerCase();
const fd=d=>d?d.split("-").reverse().join("/"):null;
const link2=(u,t)=>u?`<a href="${esc(u)}" target="_blank" rel="noopener">${t}</a>`:t;
const link=u=>u?link2(u,esc(u)):null;
const UNICO=c=>!c||norm(c)==="unico";
const uniq=a=>[...new Set(a)];
const A=q=>q.ap[0]||{};
let REM={},servidor=false;                       // REM: id -> motivo (questões removidas, vindas do banco)
async function api(rota,corpo){
  const r=await fetch(rota,corpo?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(corpo)}:undefined);
  if(!r.ok){let m="HTTP "+r.status;try{m=(await r.json()).erro||m}catch(_){}throw new Error(m)}
  return r.json();
}
let COR={};                                       // COR: id -> data da correção (questões que você corrigiu)
async function carregarRemovidas(){
  try{REM=await api("/api/removidas");COR=await api("/api/corrigidas");servidor=true;$("aviso").textContent=""}
  catch(_){servidor=false;$("aviso").textContent="sem servidor: rode  python -m provas visualizar  para poder remover e corrigir"}
  DADOS.forEach(q=>{if(q.cor&&COR[q.id]===undefined)COR[q.id]="";});
}
/* ---- defeitos: o que o banco marcou + checagens sobre o texto como está agora ---- */
const BS=String.fromCharCode(92);
const REGEX_LIGADURA=new RegExp(BS+"b[a-zà-ÿ]{2,}V[a-zà-ÿ]{2,}"+BS+"b");
function temControle(t){for(const c of t){const n=c.charCodeAt(0);if(n===65533||(n<32&&n!==9&&n!==10&&n!==13)||n===127)return true}return false}
function defeitos(q){
  const d=[];
  if(COR[q.id]===undefined)(q.dq||[]).forEach(m=>d.push(m));           // motivos do banco valem até você corrigir
  const alts=Object.values(q.alt),n=alts.length,todo=q.en+" "+(q.apoio||"")+" "+alts.join(" ");
  if((q.en||"").trim().length<15)d.push("enunciado vazio ou curto demais");
  if(n<4||n>5)d.push("tem "+n+" alternativa(s); o normal é 4 ou 5");
  if(alts.some(a=>!a.trim()))d.push("há alternativa vazia");
  if(new Set(alts.map(a=>a.trim().toLowerCase())).size<n)d.push("alternativas repetidas (símbolos perdidos na leitura?)");
  if(alts.some(a=>a.length>1500))d.push("alternativa com mais de 1500 caracteres (texto da questão seguinte engolido?)");
  if(temControle(todo))d.push("caractere ilegível no texto");
  if(REGEX_LIGADURA.test(todo))d.push("ligadura perdida (ex.: 'invesVgação')");
  if(q.st==="valido"&&!q.ok)d.push("gabarito válido, mas sem letra correspondente");
  if(q.st==="ausente")d.push("sem gabarito");
  return [...new Set(d)];
}
function recalcular(q){q.t=norm(q.en+" "+Object.values(q.alt).join(" "));q.d=defeitos(q)}
async function remover(ids,motivo){
  if(!servidor||!ids.length)return;
  await api("/api/remover",{ids,motivo:motivo||""});ids.forEach(i=>REM[i]=motivo||"");filtrar(true);
}
async function restaurar(ids){
  if(!servidor||!ids.length)return;
  await api("/api/restaurar",{ids});ids.forEach(i=>delete REM[i]);filtrar(true);
}
function descreverFiltro(){
  const p=[];[["banca","banca"],["exame","concurso"],["ano","ano"],["cargo","cargo"],["disc","disciplina"],["tipo","tipo"]].forEach(([i,r])=>{if($(i).value)p.push(r+": "+$(i).value)});
  if($("busca").value.trim())p.push("busca: "+$("busca").value.trim());return p.join("; ")||"todas";
}

/* ---- filtros: as opções saem dos próprios dados ---- */
function opcoes(id,rotulo,valores,fmt){
  const v=uniq(valores.filter(x=>x!==null&&x!==undefined&&x!=="")).sort((a,b)=>String(a).localeCompare(String(b),"pt-BR",{numeric:true}));
  $(id).innerHTML=`<option value="">${rotulo}</option>`+v.map(x=>`<option value="${esc(x)}">${esc(fmt?fmt(x):x)}</option>`).join("");
}
DADOS.forEach(q=>{q.t=norm(q.en+" "+Object.values(q.alt).join(" "))});
const todas=DADOS.flatMap(q=>q.ap);
opcoes("banca","Todas as bancas",todas.map(a=>a.banca));
opcoes("ano","Todos os anos",todas.map(a=>a.ano));
opcoes("tipo","Todos os cadernos",todas.map(a=>a.tipo),x=>"Tipo "+x);
const contDisc={};DADOS.forEach(q=>{const d=q.disc&&q.disc.raw;if(d)contDisc[d]=(contDisc[d]||0)+1});
opcoes("disc","Todas as disciplinas",DADOS.map(q=>q.disc&&q.disc.raw),x=>x+" ("+contDisc[x]+")");
let selAnterior="";
function atualizarDependentes(){   // concursos e cargos dependem da banca escolhida
  const b=$("banca").value, doBanca=a=>!b||a.banca===b;
  const ex=$("exame").value, cg=$("cargo").value;
  opcoes("exame","Todos os concursos",todas.filter(doBanca).map(a=>a.exame));
  opcoes("cargo","Todos os cargos",todas.filter(a=>doBanca(a)&&(!$("exame").value||a.exame===$("exame").value)).map(a=>a.cargo).filter(c=>!UNICO(c)));
  if([...$("exame").options].some(o=>o.value===ex))$("exame").value=ex;
  if([...$("cargo").options].some(o=>o.value===cg))$("cargo").value=cg;
}
atualizarDependentes();

function filtrar(manterPagina){
  const b=norm($("busca").value.trim()),f={banca:$("banca").value,exame:$("exame").value,ano:$("ano").value,cargo:$("cargo").value,
    tipo:$("tipo").value,disc:$("disc").value,sit:$("sit").value,leg:$("leg").value,st:$("status").value,qa:$("qa").value,def:$("def").value};
  vis=DADOS.filter(q=>{
    if(f.sit==="ativas"&&REM[q.id]!==undefined)return false;
    if(f.sit==="removidas"&&REM[q.id]===undefined)return false;
    if(f.st&&q.st!==f.st)return false;
    if(f.def==="com"&&!(q.d||[]).length)return false;
    if(f.def==="sem"&&(q.d||[]).length)return false;
    if(f.def==="leit"&&!(q.d||[]).some(m=>m!=="sem gabarito"))return false;
    if(f.def==="cor"&&COR[q.id]===undefined)return false;
    if(f.leg){const n=q.jn||"nao";if(f.leg==="sim+revisar"?!(n==="sim"||n==="revisar"):n!==f.leg)return false}
    if(f.qa){const bom=q.qa==="ok"&&q.ap.every(a=>a.qa_status==="ok");if(f.qa==="ok"?!bom:bom)return false}
    if(f.disc&&!(q.disc&&q.disc.raw===f.disc))return false;
    if(b&&!q.t.includes(b))return false;
    return q.ap.some(a=>(!f.banca||a.banca===f.banca)&&(!f.exame||a.exame===f.exame)&&(!f.ano||String(a.ano)===f.ano)
      &&(!f.cargo||a.cargo===f.cargo)&&(!f.tipo||a.tipo===f.tipo));
  });
  const maxp=Math.max(0,Math.ceil(vis.length/POR)-1);pagina=manterPagina===true?Math.min(pagina,maxp):0;render(manterPagina===true);
}

/* ---- cabeçalho no estilo QConcursos ---- */
function cabecalho(a,q,ocultar){
  const it=(k,v)=>v?`<div><span>${k}:</span> <b>${v}</b></div>`:"";
  const disc=q.disc&&q.disc.raw?esc(q.disc.raw):null;
  return `<div class="qi">${it("Ano",a.ano||"?")}${it("Banca",esc(a.banca))}${it("Órgão",a.orgao&&esc(a.orgao))}
    ${it("Concurso",link2(a.pagina,esc(a.exame)))}${it("Cargo",!UNICO(a.cargo)&&esc(a.cargo))}${it("Disciplina",disc)}
    ${it("Fase",esc(a.fase))}${it("Caderno","Tipo "+esc(a.tipo))}${it("Aplicação",fd(a.data_aplicacao))}${it("Nº na prova",a.numero)}
    <div><span>Gabarito:</span> <b>${esc(a.gabarito_situacao||"—")}</b> ${link2(a.url_gabarito,"(PDF)")}</div>
    <div><span>Arquivo:</span> ${servidor&&a.caderno_id?`<a href="/api/pdf?cad=${a.caderno_id}" target="_blank" rel="noopener">caderno em PDF</a> · ${link2(a.url_prova,"original no site")}`:link2(a.url_prova,"caderno em PDF")}${a.edital?" · "+link2(a.edital,"edital"):""}</div></div>`;
}
const linha=(k,v)=>v===null||v===undefined||v===""?`<tr><td>${k}</td><td style="color:var(--mut)">—</td></tr>`:`<tr><td>${k}</td><td>${v}</td></tr>`;
function meta(q){
  const aps=q.ap.map(a=>{
    let al="";try{const x=JSON.parse(a.qa_alertas||"[]");al=x.length?x.map(esc).join("<br>"):"nenhum"}catch(_){al=esc(a.qa_alertas)}
    return `<div class="ap"><h4>${esc(a.banca)} · ${esc(a.exame)} · ${esc(a.cargo)} · tipo ${esc(a.tipo)} · questão ${a.numero}</h4><table class="m">`+
    linha("Concurso (id)",esc(a.concurso)+" · ano "+(a.ano||"?"))+linha("Página do concurso",link(a.pagina))+linha("Edital",link(a.edital))+
    linha("Órgão / esfera",[a.orgao,a.esfera].filter(Boolean).map(esc).join(" / "))+linha("Data de aplicação",a.data_aplicacao)+
    linha("Cargo / fase",esc(a.cargo)+" / "+esc(a.fase))+linha("Tipo do caderno",esc(a.tipo))+linha("Nº na prova",a.numero)+
    linha("Gabarito neste caderno",esc(a.letra)+" ("+esc(a.gabarito_status)+")")+linha("Letra preliminar",a.letra_preliminar)+
    linha("Situação do gabarito",a.gabarito_situacao)+linha("PDF da prova",link(a.url_prova))+linha("PDF do gabarito",link(a.url_gabarito))+
    linha("Questões esperadas",a.n_questoes_esperado)+linha("QA do caderno",a.qa_status)+linha("Alertas do caderno",al)+
    linha("Extrator",a.extrator_versao)+linha("Coletado em",a.coletado_em)+linha("SHA-256 do PDF",a.pdf_sha256)+`</table></div>`}).join("");
  const geral=`<div class="ap"><h4>Questão</h4><table class="m">`+linha("ID",q.id)+linha("Resposta correta",q.ok)+linha("Status da resposta",q.st)+
    linha("Texto da alternativa correta",q.alt_ok?esc(q.alt_ok):null)+linha("Nº de alternativas",Object.keys(q.alt).length)+linha("Aparece em",q.ap.length+" caderno(s)")+
    linha("Disciplina",q.disc&&(q.disc.raw||q.disc.id)&&esc(q.disc.raw||q.disc.id))+linha("Legislação (classificação)",q.jn&&esc(q.jn+" — regra: "+q.jr))+linha("Jurídica (cabeçalho do PDF)",q.jur)+linha("Imagens",q.img&&q.img.length?esc(q.img.join(", ")):null)+linha("QA da questão",q.qa)+`</table></div>`;
  const bruto=esc(JSON.stringify(q,(k,v)=>k==="t"?undefined:v,2));
  return `<details class="md"${$("abrir").checked?" open":""}><summary>Metadados</summary>${geral}${aps}<details><summary>JSON bruto</summary><pre style="white-space:pre-wrap;font-size:12px">${bruto}</pre></details></details>`;
}

/* ---- edição de uma questão ---- */
let EDIT={};                                      // ids em edição
function linhaAlt(id,l,t,marcada){
  return `<div class="linha-alt" data-l="${l}"><input type="radio" name="r-${esc(id)}" value="${l}"${marcada?" checked":""}><b>${l})</b><textarea rows="2">${esc(t)}</textarea></div>`;
}
function editorHtml(q){
  const letras=Object.keys(q.alt),resp=q.st==="anulada"?"anulada":q.st==="ausente"?"ausente":(q.ok||"ausente");
  const radio=(v,t)=>`<label style="display:inline-flex;gap:4px;margin:0;align-items:center"><input type="radio" name="r-${esc(q.id)}" value="${v}"${resp===v?" checked":""}> ${t}</label>`;
  return `<div class="ed" data-edit="${esc(q.id)}">
    <label>Enunciado</label><textarea class="ed-en" rows="6">${esc(q.en)}</textarea>
    ${q.apoio!==null&&q.apoio!==undefined?`<label>Texto de apoio</label><textarea class="ed-ap" rows="4">${esc(q.apoio)}</textarea>`:""}
    <label>Alternativas — marque a correta</label><div class="ed-alts">${letras.map(l=>linhaAlt(q.id,l,q.alt[l],resp===l)).join("")}</div>
    <div class="acoes"><button data-addalt>+ alternativa</button>${radio("anulada","questão anulada")}${radio("ausente","sem resposta")}</div>
    <div class="acoes"><button class="prim" data-salvar>Salvar correção</button><button data-cancelar>Cancelar</button>${COR[q.id]!==undefined?'<button class="perigo" data-reverter>Reverter para a leitura original</button>':""}<span class="msg"></span></div>
    <div class="info" style="margin:8px 0 0">Figuras aparecem como [[IMG:arquivo.png]] no texto: mantenha o marcador para a imagem ficar no lugar. Compare com o PDF do caderno (link no cabeçalho).</div></div>`;
}
function aplicarEstado(estado,corrigidas){
  const q=DADOS.find(x=>x.id===estado.id);if(!q)return;
  q.en=estado.en;q.apoio=estado.apoio;q.alt=estado.alt;q.ok=estado.ok;q.st=estado.st;q.alt_ok=estado.alt_ok;q.qa=estado.qa;
  COR=corrigidas;recalcular(q);delete EDIT[q.id];filtrar(true);
}
async function enviarCorrecao(rota,corpo,msg){
  try{const r=await api(rota,corpo);aplicarEstado(r.questao,r.corrigidas)}
  catch(e){if(msg)msg.textContent=e.message;else alert(e.message)}
}
function corpoDeCorrecao(box){
  const alternativas={};box.querySelectorAll(".linha-alt").forEach(r=>{alternativas[r.dataset.l]=r.querySelector("textarea").value});
  const sel=box.querySelector("input[type=radio]:checked"),ap=box.querySelector(".ed-ap");
  return {id:box.dataset.edit,enunciado:box.querySelector(".ed-en").value,texto_apoio:ap?ap.value:null,alternativas,resposta:sel?sel.value:"ausente"};
}

function render(manter){
  const b=$("busca").value.trim(),ocultar=$("ocultar").checked,ini=pagina*POR,fatia=vis.slice(ini,ini+POR);
  const BS=String.fromCharCode(92),rx=b?new RegExp(Array.from(b).map(c=>(".*+?^${}()|[]"+BS).includes(c)?BS+c:c).join(""),"gi"):null;
  $("lista").innerHTML=fatia.map(q=>{
    const a0=A(q);
    const usadas=new Set();
    const dest=t=>{                      // [[IMG:arquivo.png]] vira a imagem no ponto do texto
      const partes=String(t).split("[[IMG:");
      return partes.map((p,i)=>{
        let img="",resto=p;
        if(i>0){const f=p.indexOf("]]");const nome=f<0?"":p.slice(0,f);const cam=(q.img||[]).find(x=>x.endsWith("/"+nome));
          if(cam){usadas.add(cam);img=`<img class="inl" loading="lazy" src="data/raw/${esc(cam)}" alt="imagem da questão">`;resto=p.slice(f+2)}else{resto="[[IMG:"+p}}
        let h=esc(resto);if(rx)h=h.replace(rx,m=>`<mark>${m}</mark>`);return img+h}).join("")};
    const outras=q.ap.slice(1);
    const lista=outras.slice(0,6).map(a=>`${esc(a.exame)}${UNICO(a.cargo)?"":" – "+esc(a.cargo)} (Q${a.numero}, tipo ${esc(a.tipo)})`).join(" · ")+(outras.length>6?` · e mais ${outras.length-6}`:"");
    const st=q.st==="anulada"?'<span class="tag w">anulada</span>':q.st==="ausente"?'<span class="tag w">sem gabarito</span>':q.st==="alterada"?'<span class="tag w">resposta alterada</span>':"";
    const NJ={sim:"legislação",revisar:"legislação? (revisar)",nao:"não jurídica"};
    const jT=q.jn?`<span class="tag${q.jn==="sim"?"":" w"}" title="${esc(q.jr||"")}">${NJ[q.jn]}</span>`:"";
    const qaT=q.qa!=="ok"?`<span class="tag w">QA: ${esc(q.qa)}</span>`:"";
    const rem=REM[q.id]!==undefined,cor=COR[q.id]!==undefined,defs=q.d||[],editando=!!EDIT[q.id];
    const btn=servidor?`<button class="rm${rem?"":" perigo"}" data-id="${esc(q.id)}" data-acao="${rem?"restaurar":"remover"}">${rem?"Restaurar":"Remover"}</button>`:"";
    const btnEd=servidor&&!editando?`<button class="rm" data-ed="${esc(q.id)}">Editar</button>`:"";
    const btnPdf=servidor&&a0.caderno_id?`<button class="rm" data-pdf="${esc(q.id)}">${PDFV[q.id]?"Fechar PDF":"Ver no PDF"}</button>`:"";
    const tagDef=defs.length?'<span class="tag d">⚠ defeito</span>':(cor?'<span class="tag ok">corrigida por você</span>':"");
    const topo=`<div class="qh"><div class="qt"><span class="qn">Q${a0.numero}</span><span class="qid">${esc(a0.banca)} · ${a0.ano||"?"}</span><span class="qd">id ${esc(q.id)}</span>${tagDef}${cor&&defs.length?'<span class="tag ok">corrigida</span>':""}${jT}${st}${qaT}${!ocultar&&q.ok?`<span class="tag">resposta: ${esc(q.ok)}</span>`:""}${rem?'<span class="tag w">removida</span>':""}<span style="margin-left:auto;display:flex;gap:6px">${btnPdf}${btnEd}${btn}</span></div>
      ${cabecalho(a0,q,ocultar)}${lista?`<div class="also">Também aparece em: ${lista}</div>`:""}</div>`;
    const banner=defs.length&&!editando?`<div class="aviso-def"><b>⚠ Esta questão tem ${defs.length} problema(s):</b><ul>${defs.map(m=>`<li>${esc(m)}</li>`).join("")}</ul>
      <div>Confira com a página do PDF (botão “Ver no PDF”).</div>
      ${servidor?`<div class="acoes" style="margin-top:8px"><button class="prim" data-ed="${esc(q.id)}">Corrigir…</button><button data-certa="${esc(q.id)}">Está certa — marcar como revisada</button></div>`:""}</div>`:"";
    let corpo;
    if(editando){corpo=editorHtml(q)}
    else{
      const apoioH=q.apoio?`<div class="apoio">${dest(q.apoio)}</div>`:"";
      const enH=dest(q.en);
      const altsH=Object.entries(q.alt).map(([l,t])=>`<div class="alt${!ocultar&&l===q.ok?" c":""}"><b>${l})</b><span>${dest(t)}</span></div>`).join("");
      const soltas=(q.img||[]).filter(i=>!usadas.has(i));   // imagens sem marcador no texto
      const imgs=soltas.length?`<div class="imgs">${soltas.map(i=>`<img loading="lazy" src="data/raw/${esc(i)}" alt="imagem da questão">`).join("")}</div>`:"";
      corpo=`${apoioH}${imgs}<p class="en">${enH}</p>${altsH}`;
    }
    return `<article class="q${rem?" removida":""}${defs.length?" defeito":cor?" corrigida":""}">${topo}${banner}${painelPdf(q)}${corpo}${meta(q)}</article>`}).join("")||'<p class="info">Nenhuma questão encontrada.</p>';
  const lote=$("lote"),modoRest=$("sit").value==="removidas";
  lote.textContent=(modoRest?"Restaurar":"Remover")+" todas as filtradas ("+vis.length+")";
  lote.disabled=!servidor||!vis.length;lote.className=modoRest?"":"perigo";
  const tp=Math.max(1,Math.ceil(vis.length/POR));
  $("info").textContent=`${vis.length} de ${DADOS.length} questões · ${vis.filter(q=>(q.d||[]).length).length} com defeito neste filtro · ${Object.keys(COR).length} corrigida(s) · ${Object.keys(REM).length} removida(s)`;$("pag").textContent=`${pagina+1} / ${tp}`;
  $("ant").disabled=pagina===0;$("prox").disabled=pagina>=tp-1;if(manter!==true)scrollTo(0,0);
}
$("busca").addEventListener("input",filtrar);
["exame","ano","cargo","disc","tipo","status","qa","leg","sit","def"].forEach(i=>$(i).onchange=filtrar);
$("banca").onchange=()=>{atualizarDependentes();filtrar()};
$("exame").addEventListener("change",()=>{const c=$("cargo").value;opcoes("cargo","Todos os cargos",todas.filter(a=>(!$("banca").value||a.banca===$("banca").value)&&(!$("exame").value||a.exame===$("exame").value)).map(a=>a.cargo).filter(x=>!UNICO(x)));if([...$("cargo").options].some(o=>o.value===c))$("cargo").value=c});
$("abrir").onchange=render;$("ocultar").onchange=render;
$("ant").onclick=()=>{pagina--;render()};$("prox").onclick=()=>{pagina++;render()};
$("lista").addEventListener("click",e=>{
  const t=e.target,box=t.closest(".ed");
  const bp=t.closest("[data-pdf]");if(bp){alternarPdf(bp.dataset.pdf);return}
  const pp=t.closest("[data-pdfpg]");if(pp){const v=PDFV[pp.dataset.q];v.pg=Math.max(0,Math.min(v.total-1,v.pg+Number(pp.dataset.pdfpg)));render(true);return}
  const ed=t.closest("[data-ed]");if(ed){EDIT[ed.dataset.ed]=true;if(!PDFV[ed.dataset.ed])alternarPdf(ed.dataset.ed);render(true);return}
  const certa=t.closest("[data-certa]");
  if(certa){                                      // revisei e está certa: grava a questão como está
    const q=DADOS.find(x=>x.id===certa.dataset.certa);
    enviarCorrecao("/api/corrigir",{id:q.id,enunciado:q.en,texto_apoio:q.apoio,alternativas:q.alt,
      resposta:q.st==="anulada"?"anulada":q.st==="ausente"?"ausente":(q.ok||"ausente")},null);return}
  if(box){
    const msg=box.querySelector(".msg"),id=box.dataset.edit;
    if(t.closest("[data-cancelar]")){delete EDIT[id];render(true);return}
    if(t.closest("[data-addalt]")){
      const n=box.querySelectorAll(".linha-alt").length;
      if(n>=5){msg.textContent="no máximo 5 alternativas";return}
      box.querySelector(".ed-alts").insertAdjacentHTML("beforeend",linhaAlt(id,String.fromCharCode(65+n),"",false));return}
    if(t.closest("[data-salvar]")){msg.textContent="salvando…";enviarCorrecao("/api/corrigir",corpoDeCorrecao(box),msg);return}
    if(t.closest("[data-reverter]")){
      if(confirm("Voltar esta questão para a leitura original (descarta a sua correção)?"))enviarCorrecao("/api/reverter",{id},msg);return}
    return;
  }
  const b=t.closest("button[data-id]");if(!b)return;
  b.dataset.acao==="remover"?remover([b.dataset.id],"manual"):restaurar([b.dataset.id]);
});
$("lote").onclick=()=>{
  const ids=vis.map(q=>q.id),desc=descreverFiltro();
  if($("sit").value==="removidas"){if(confirm("Restaurar "+ids.length+" questão(ões) ("+desc+")?"))restaurar(ids);return}
  if(confirm("Remover "+ids.length+" questão(ões)? Filtro: "+desc+" — vale para TODAS as páginas do resultado. Dá para restaurar depois (Situação: Removidas)."))remover(ids,desc);
};
carregarRemovidas().then(()=>{DADOS.forEach(recalcular);filtrar()});
</script></body></html>"""
saida.write_text(HTML.replace("__DADOS__", json.dumps(dados, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")), encoding="utf-8")
print(f"{saida} ({saida.stat().st_size/1e6:.1f} MB, {len(dados)} questões)")
