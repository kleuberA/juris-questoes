// SEMANA 1 (21 a 27/12/2026): 7 carrosséis enxutos (4 a 5 slides). Textos conferidos no Planalto em 19/12/2026.
const fs = require('fs'), path = require('path');
const { render } = require('../marca');
const G = '#17a34a', GL = '#34d399', INK = '#14231c', DK = '#0c1612', OR = '#f97316';

const base = `
.big2{font-family:Inter,sans-serif;font-weight:800;letter-spacing:-.03em;line-height:.98;text-transform:uppercase}
.src{margin-top:26px;font-size:30px;color:#5f6f66} .src b{color:${INK}} .dark .src{color:#8fa89b} .dark .src b{color:#eaf3ee}
.cta{margin-top:40px;background:${G};color:#fff;padding:30px 36px;font-size:40px;font-weight:700;line-height:1.3}
.cta small{display:block;font-size:28px;font-weight:500;color:#e3f7ea;margin-top:8px}
.note{background:${INK};color:#fff;padding:26px 32px;margin-top:30px;font-size:38px;line-height:1.3} .note b{color:${GL}}
mark{background:rgba(52,211,153,.32);color:inherit;padding:0 6px;border-radius:6px}
.key{display:inline-flex;align-items:center;justify-content:center;width:150px;height:130px;border-radius:24px;background:${G};color:#fff;font-weight:800;font-size:60px;letter-spacing:-.02em;box-shadow:0 10px 0 #0d6b30;flex:0 0 auto}
.key.o{background:#fff;color:${G};border:3px solid ${G};box-shadow:0 10px 0 #b8dcc6}
.keys{display:flex;gap:10px;margin-top:46px}
.vrow{display:flex;align-items:center;gap:26px;margin-top:20px}
.vrow .key{width:132px;height:100px;font-size:46px;border-radius:18px;box-shadow:0 8px 0 #0d6b30}
.vrow .key.o{box-shadow:0 8px 0 #b8dcc6}
.vrow>div>b{font-size:46px;font-weight:800;display:block;line-height:1.05}
.vrow>div>span{font-size:32px;color:#33433a;display:block;margin-top:4px}
.qt{font-size:58px;font-weight:700;line-height:1.22;letter-spacing:-.015em;margin-top:34px}
.legp{display:flex;gap:16px;margin-top:40px} .legp span{flex:1;text-align:center;padding:22px 12px;font-weight:800;font-size:38px}
.lei{background:#fff;border-left:12px solid ${G};padding:24px 30px;margin-top:22px;font-family:'Liberation Serif',serif;font-size:38px;line-height:1.3}
.gab{display:flex;gap:24px;align-items:flex-start;margin-top:26px}
.gab .n{flex:0 0 100px;height:100px;border-radius:20px;color:#fff;font-weight:800;font-size:58px;display:flex;align-items:center;justify-content:center}
.gab .n.c{background:${G}} .gab .n.e{background:#d92d20}
.gab b{font-size:40px;display:block;line-height:1.15} .gab span{font-size:31px;color:#33433a;display:block;margin-top:4px;line-height:1.25}
body.mac{background:#f7f9f7;color:${INK}} body.macd{background:${DK};color:#fff} .macd .foot .nx{color:${GL}}
.cola{margin-top:26px;width:100%;border-collapse:collapse;font-size:34px;line-height:1.25}
.cola th{padding:22px 18px;font-size:36px;font-weight:800;text-transform:uppercase;text-align:left}
.cola th.a{background:${DK};color:#fff} .cola th.r{background:${G};color:#fff}
.cola td{padding:22px 18px;border-bottom:2px solid #d5e0d9;vertical-align:top}
.cola td.a{background:#eef3f0} .cola td.r{background:#e3f6ea}
.rev{display:flex;gap:22px;align-items:flex-start;margin-top:22px}
.rev .n{flex:0 0 74px;height:74px;border-radius:18px;background:${G};color:#fff;font-weight:800;font-size:42px;display:flex;align-items:center;justify-content:center}
.rev b{font-size:38px;display:block;line-height:1.15} .rev span{font-size:30px;color:#33433a;display:block;margin-top:3px;line-height:1.25}
`;
const post = (dir, slides, extra = '') => { const o = path.join(__dirname, dir); fs.mkdirSync(o, { recursive: true }); return render(slides, o, base + extra); };
const src = (t) => `<div class="src">§ <b>${t}</b></div>`;
const key = (l, i) => `<span class="key ${i % 2 ? 'o' : ''}">${l}</span>`;
const closing = (txt, sm) => ({ theme: 'dark', last: true, html: `<div class="wrap"><div class="tag">§ Fechando</div><h2 class="big2" style="font-size:84px;margin-top:20px">Salve para revisar.</h2><div class="body">${txt}</div><div class="cta">Siga @estudaleges<small>${sm}</small></div></div>` });
const trap = (t) => `<div class="trap"><span class="lbl">✗ Você pensa</span>${t}</div>`;
const law = (t) => `<div class="law"><span class="lbl">✓ A lei diz</span>${t}</div>`;
const peg = (n, tot, titulo, t, l, f) => ({ theme: 'warm', html: `<div class="hazard"></div><div class="wrap"><div class="tag">⚠ Pegadinha ${n} de ${tot}</div><h2 style="font-size:78px">${titulo}</h2>${trap(t)}${law(l)}${src(f)}</div>` });
const pegCover = (n, lei, sub) => ({ theme: 'dark', html: `<div class="hazard"></div><div class="sec">§</div><div class="wrap"><div class="tag">⚠ Série Pegadinhas · ${lei}</div><h1><span style="color:${OR}">${n}</span> pegadinhas<br>${lei.split(' · ')[0]}</h1><div class="sub">${sub}</div><div class="sub" style="color:${OR};font-weight:600">Deslize →</div></div>` });

(async () => {
// ===== 1 · SEG 21/12 · ARTIGO DO DIA · CPC arts. 219 e 220 =====
await post('1-seg-artigo-cpc219', [
 { theme: 'dark', html: `<div class="sec">§</div><div class="wrap"><div class="tag">§ Artigo do dia · CPC</div><h1 style="font-size:150px;margin-top:24px">Art. 219</h1><div class="sub" style="font-size:44px;color:#eaf3ee">Prazo processual conta só dias úteis.</div></div>` },
 { theme: 'dark', html: `<div class="wrap"><div class="tag">§ CPC, art. 219</div><div style="font-family:'Liberation Serif',serif;font-size:58px;line-height:1.38;margin-top:36px">Na contagem de prazo em dias, estabelecido por lei ou pelo juiz, computar-se-ão <mark>somente os dias úteis</mark>.</div><div class="body" style="font-size:44px">Parágrafo único: vale <b>somente para prazos processuais</b>.</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Art. 220</div><h2 class="big2" style="font-size:74px;margin-top:18px">E no fim do ano?</h2><div style="background:${G};color:#fff;padding:36px 40px;margin-top:36px"><div style="font-size:30px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:#d6f5e1">Prazo suspenso</div><div class="big2" style="font-size:96px;margin-top:10px">20/12 a 20/01</div><div style="font-size:34px;margin-top:6px">inclusive</div></div><div class="body" style="font-size:42px">Nesse período, <b>não há audiências nem sessões de julgamento</b> (§ 2º).</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Cuidado</div><h2 class="big2" style="font-size:70px;margin-top:18px">Suspender não é parar tudo</h2><div class="body" style="font-size:44px">Juízes, Ministério Público, Defensoria, Advocacia Pública e auxiliares da Justiça <b>seguem exercendo suas atribuições</b> (§ 1º).</div>${src('CPC (Lei 13.105/2015), arts. 219 e 220')}</div>` },
 closing('Qual artigo do CPC você quer ver no próximo?', 'CPC conferido no Planalto em 19/12/2026'),
]);

// ===== 2 · TER 22/12 · PEGADINHA · Lei 14.133 =====
await post('2-ter-pegadinha-14133', [
 pegCover(3, 'Lei 14.133', 'Licitações e contratos: o que a banca troca.'),
 peg(1, 3, 'Convite ainda existe?', 'Convite e tomada de preços são modalidades da lei nova.', 'São <b>5</b>: pregão, concorrência, concurso, leilão e diálogo competitivo. É <b>vedado criar outras ou combiná-las</b>.', 'Lei 14.133/2021, art. 28 e § 2º'),
 peg(2, 3, 'A ordem das fases é rígida?', 'Julgamento sempre vem antes da habilitação.', 'É a <b>regra</b>. Mas a habilitação pode vir antes, com <b>ato motivado</b> e <b>previsão no edital</b>.', 'Lei 14.133/2021, art. 17 e § 1º'),
 peg(3, 3, 'A Lei 8.666 ainda vale?', 'A Lei 8.666 e a do Pregão (10.520) continuam em vigor.', '<b>Revogadas em 30/12/2023</b>, junto com os arts. 1º a 47-A da Lei 12.462 (RDC).', 'Lei 14.133/2021, art. 193, II'),
 closing('Qual dessas você já errou? Conta nos comentários.', 'Lei 14.133/2021 conferida no Planalto em 19/12/2026'),
]);

// ===== 3 · QUA 23/12 · QUIZ · Lei 8.213 art. 16 =====
const q = (n, txt) => ({ theme: 'macd', html: `<div class="wrap" style="justify-content:flex-start;top:150px"><div class="tag" style="color:${GL}">§ Quiz INSS · ${n} de 3</div><div class="qt">${txt}</div><div class="legp"><span style="background:${G}">C · Certo</span><span style="border:4px solid #fff">E · Errado</span></div><div class="sub" style="margin-top:26px;font-size:32px;color:#8fa89b">Comente sua resposta. Gabarito no último slide.</div></div>` });
await post('3-qua-quiz-8213', [
 { theme: 'macd', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Quiz · Lei 8.213</div><h1 class="big2" style="font-family:Inter,sans-serif;font-size:100px;margin-top:30px">Quem é dependente?</h1><div class="sub" style="color:#8fa89b">3 afirmações sobre o art. 16. Certo ou errado?</div><div class="cta" style="margin-top:44px">Deslize e responda →</div></div>` },
 q(1, 'Os pais do segurado estão na mesma classe de dependentes que o cônjuge e o filho.'),
 q(2, 'A dependência econômica do cônjuge, da companheira, do companheiro e do filho é presumida.'),
 q(3, 'Havendo dependente de uma classe, os das classes seguintes também têm direito às prestações.'),
 { theme: 'mac', last: true, html: `<div class="wrap"><div class="tag">§ Gabarito · Lei 8.213, art. 16</div>
  <div class="gab"><div class="n e">E</div><div><b>1. Errado</b><span>Pais são o <b style="display:inline">inciso II</b>. Cônjuge, companheiro e filho são o inciso I.</span></div></div>
  <div class="gab"><div class="n c">C</div><div><b>2. Certo</b><span>Inciso I: dependência <b style="display:inline">presumida</b>. As demais devem ser comprovadas (§ 4º).</span></div></div>
  <div class="gab"><div class="n e">E</div><div><b>3. Errado</b><span>A existência de dependente de uma classe <b style="display:inline">exclui</b> os das seguintes (§ 1º).</span></div></div>
  ${src('Lei 8.213/1991, art. 16, I, II e §§ 1º e 4º')}</div>` },
]);

// ===== 4 · QUI 24/12 · MACETE · SO-CI-DI-VA-PLU (CF art. 1º) =====
const fund = [['SO', 'Soberania'], ['CI', 'Cidadania'], ['DI', 'Dignidade da pessoa humana'], ['VA', 'Valores sociais do trabalho e da livre iniciativa'], ['PLU', 'Pluralismo político']];
await post('4-qui-macete-socidivaplu', [
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Macete · Constituição Federal</div><div class="keys">${fund.map((f, i) => key(f[0], i)).join('')}</div><h1 class="big2" style="font-size:90px;margin-top:50px">Fundamentos da República</h1><div class="sub">Art. 1º da CF. Deslize e grave →</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ O macete · SO-CI-DI-VA-PLU</div>${fund.map((f, i) => `<div class="vrow">${key(f[0], i)}<div><b style="font-size:${f[1].length > 30 ? 34 : 46}px">${f[1]}</b></div></div>`).join('')}${src('CF, art. 1º, I a V')}</div>` },
 { theme: 'macd', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Pegadinha</div><h2 class="big2" style="font-size:72px;margin-top:18px">Fundamento ≠ objetivo</h2><div style="display:flex;gap:18px;margin-top:34px"><div style="flex:1;background:${G};padding:28px 24px"><b style="font-size:36px;display:block">Art. 1º</b><span style="font-size:34px;line-height:1.25;display:block;margin-top:8px">Fundamentos: a base da República</span></div><div style="flex:1;border:4px solid #fff;padding:28px 24px"><b style="font-size:36px;display:block">Art. 3º</b><span style="font-size:34px;line-height:1.25;display:block;margin-top:8px">Objetivos: o que ela busca alcançar</span></div></div><div class="note" style="background:#16281f">Erradicar a pobreza é <b>objetivo</b> (art. 3º, III), não fundamento.</div></div>` },
 { theme: 'macd', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Teste rápido</div><div class="qt">Certo ou errado? A dignidade da pessoa humana é um dos fundamentos da República Federativa do Brasil.</div><div class="legp"><span style="background:${G}">C · Certo</span><span style="border:4px solid #fff">E · Errado</span></div></div>` },
 { theme: 'mac', last: true, html: `<div class="wrap"><div class="tag">§ Resposta</div><h2 class="big2" style="font-size:110px;margin-top:18px">✓ Certo.</h2><div class="body" style="font-size:42px">É o <b>DI</b> do macete: fundamento do art. 1º, III.</div><div class="cta">Siga @estudaleges<small>Macete difundido em cursos (ex.: Estratégia Concursos). CF conferida no Planalto em 19/12/2026</small></div></div>` },
]);

// ===== 5 · SEX 25/12 · COMPARATIVO · Exoneração × Demissão (Lei 8.112) =====
const kx = `
body.cover{background:${G};color:${INK}} .cover .foot{border-color:rgba(20,35,28,.3)} .cover .foot .nx{color:${INK}}
.ct{position:absolute;left:0;right:0;top:0;height:675px;background:${DK};color:#fff}
.cv{position:absolute;left:150px;right:150px}
.vsb{position:absolute;left:455px;top:590px;width:170px;height:170px;border-radius:50%;background:#fff;border:10px solid ${G};color:${INK};display:flex;align-items:center;justify-content:center;font-weight:800;font-size:68px;z-index:3}
.caso{background:#fff;border-left:14px solid ${G};padding:28px 30px;margin-top:22px;font-size:40px;line-height:1.28}
`;
await post('5-sex-comparativo-exoneracao', [
 { theme: 'cover', html: `<div class="ct"></div><div class="cv" style="top:190px;color:#fff"><div style="font-size:30px;font-weight:700;letter-spacing:.2em;text-transform:uppercase;color:${GL}">§ Comparativo · Lei 8.112</div><div class="big2" style="font-size:118px;margin-top:20px">Exoneração</div></div><div class="vsb">VS</div><div class="cv" style="top:830px"><div class="big2" style="font-size:118px">Demissão</div><div style="font-size:36px;font-weight:600;margin-top:16px">Parecem iguais. Não são.</div></div>` },
 { theme: 'mac', html: `<div class="wrap wide"><div class="tag">§ A cola</div><table class="cola"><tr><th style="width:60px"></th><th class="a">Exoneração</th><th class="r">Demissão</th></tr>
  <tr><td><b>É</b></td><td class="a">Forma de vacância</td><td class="r">Vacância <b>e</b> penalidade</td></tr>
  <tr><td><b>Pena?</b></td><td class="a"><b>Não</b></td><td class="r"><b>Sim</b></td></tr>
  <tr><td><b>Como</b></td><td class="a">A pedido ou de ofício</td><td class="r">Nos casos do art. 132</td></tr></table>${src('Lei 8.112/90, arts. 33, 34, 127 e 132')}</div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Exoneração de ofício · cargo efetivo</div><h2 class="big2" style="font-size:66px;margin-top:16px">Só em 2 casos</h2><div class="caso"><b>1.</b> Estágio probatório não satisfeito.</div><div class="caso"><b>2.</b> Tomou posse e não entrou em exercício no prazo.</div>${src('Lei 8.112/90, art. 34, parágrafo único')}</div>` },
 { theme: 'macd', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Teste rápido</div><div class="qt">Certo ou errado? A exoneração é uma das penalidades disciplinares da Lei 8.112/90.</div><div class="legp"><span style="background:${G}">C · Certo</span><span style="border:4px solid #fff">E · Errado</span></div></div>` },
 { theme: 'mac', last: true, html: `<div class="wrap"><div class="tag">§ Resposta</div><h2 class="big2" style="font-size:110px;margin-top:18px">✗ Errado.</h2><div class="body" style="font-size:40px">O art. 127 lista 6 penalidades: advertência, suspensão, <b>demissão</b>, cassação de aposentadoria ou disponibilidade e destituição de cargo em comissão ou de função comissionada. Exoneração não está lá.</div><div class="cta">Siga @estudaleges<small>Feliz Natal! Lei 8.112/90 conferida no Planalto em 19/12/2026</small></div></div>` },
], kx);

// ===== 6 · SAB 26/12 · REVISÃO DA SEMANA =====
await post('6-sab-revisao-semana', [
 { theme: 'dark', html: `<div class="sec">§</div><div class="wrap"><div class="tag">§ Revisão da semana</div><h1 class="big2" style="font-family:Inter,sans-serif;font-size:100px;margin-top:30px">5 coisas para salvar</h1><div class="sub">O essencial dos posts da semana em um slide.</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Para revisar</div>
  <div class="rev"><div class="n">1</div><div><b>CPC, arts. 219 e 220</b><span>Prazo processual em dias úteis. Suspenso de 20/12 a 20/01.</span></div></div>
  <div class="rev"><div class="n">2</div><div><b>Lei 14.133, art. 28</b><span>5 modalidades. Convite e tomada de preços saíram.</span></div></div>
  <div class="rev"><div class="n">3</div><div><b>Lei 8.213, art. 16</b><span>Dependência de cônjuge, companheiro e filho é presumida.</span></div></div>
  <div class="rev"><div class="n">4</div><div><b>CF, art. 1º</b><span>SO-CI-DI-VA-PLU: os 5 fundamentos.</span></div></div>
  <div class="rev"><div class="n">5</div><div><b>Lei 8.112, arts. 34 e 127</b><span>Exoneração não é penalidade. Demissão é.</span></div></div></div>` },
 closing('Qual desses você já tinha esquecido? Comente o número.', 'Textos conferidos no Planalto em 19/12/2026'),
]);

// ===== 7 · DOM 27/12 · PEGADINHA · CPC recursos e prazos =====
await post('7-dom-pegadinha-cpc', [
 pegCover(3, 'CPC (prazos)', 'Recursos e contagem: onde a banca derruba.'),
 peg(1, 3, 'Recurso: 15 dias para todos?', 'Todo recurso tem prazo de 15 dias.', '<b>15 dias</b>, exceto os <b>embargos de declaração</b>: <b>5 dias</b>.', 'CPC, art. 1.003, § 5º e art. 1.023'),
 peg(2, 3, 'Disponibilizou hoje, conta amanhã?', 'O prazo começa no dia seguinte à disponibilização no Diário.', 'Publicação é o <b>1º dia útil seguinte</b> à disponibilização. A contagem começa no <b>1º dia útil seguinte à publicação</b>.', 'CPC, art. 224, §§ 2º e 3º'),
 peg(3, 3, 'Recurso pelos Correios', 'Vale a data em que o recurso chegou ao tribunal.', 'Vale a <b>data de postagem</b>.', 'CPC, art. 1.003, § 4º'),
 closing('Marque quem estuda processo civil com você.', 'CPC conferido no Planalto em 19/12/2026'),
]);
})();
