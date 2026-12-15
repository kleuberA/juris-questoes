// MACETE · CO-FI-FO-MO-OB (elementos do ato administrativo). Base: Lei 4.717/65 art. 2º e Lei 9.784/99 art. 55 (Planalto, 15/12/2026).
// Mnemônico difundido em materiais de concursos (ex.: Estratégia Concursos); a grafia varia (COFIFOMOOB, COFIMOB...).
const { render } = require('../marca');
const G = '#17a34a', GL = '#34d399', INK = '#14231c', DK = '#0c1612';
const extra = `
body.mac{background:#f7f9f7;color:${INK}} body.macd{background:${DK};color:#fff}
.macd .foot .nx{color:${GL}}
.key{display:inline-flex;align-items:center;justify-content:center;width:150px;height:130px;border-radius:24px;background:${G};color:#fff;font-weight:800;font-size:64px;letter-spacing:-.02em;box-shadow:0 10px 0 #0d6b30;flex:0 0 auto}
.key.o{background:#fff;color:${G};border:3px solid ${G};box-shadow:0 10px 0 #b8dcc6}
.key.k{background:${INK};box-shadow:0 10px 0 #000}
.keys{display:flex;gap:10px;margin-top:46px}
.big2{font-family:Inter,sans-serif;font-weight:800;letter-spacing:-.03em;line-height:.96;text-transform:uppercase}
.vrow{display:flex;align-items:center;gap:24px;margin-top:18px}
.vrow .key{width:112px;height:92px;font-size:46px;border-radius:18px;box-shadow:0 8px 0 #0d6b30}
.vrow .key.o{box-shadow:0 8px 0 #b8dcc6}
.vrow>div>b{font-size:42px;font-weight:800;display:block;line-height:1.05}
.vrow>div>span{font-size:29px;line-height:1.22;color:#33433a;display:block;margin-top:5px}
.note{background:${INK};color:#fff;padding:24px 30px;margin-top:28px;font-size:33px;line-height:1.3} .note b{color:${GL}}
.lbl{font-size:24px;font-weight:800;letter-spacing:.2em;text-transform:uppercase;color:${G}}
.fonte{margin-top:22px;font-size:28px;color:#5f6f66} .fonte b{color:${INK}} .macd .fonte{color:#8fa89b} .macd .fonte b{color:#eaf3ee}
.lei{background:#fff;border-left:12px solid ${G};padding:22px 28px;margin-top:20px;font-family:'Liberation Serif',serif;font-size:33px;line-height:1.3}
.qt{font-size:52px;font-weight:700;line-height:1.24;letter-spacing:-.015em;margin-top:36px}
.legp{display:flex;gap:16px;margin-top:34px} .legp span{flex:1;text-align:center;padding:18px 12px;font-weight:800;font-size:34px}
.two{display:flex;gap:18px;margin-top:26px} .two>div{flex:1;padding:24px 22px} .two b{display:block;font-size:34px;font-weight:800;margin-bottom:10px} .two span{font-size:29px;line-height:1.25;display:block}
`;
const key = (l, i) => `<span class="key ${i % 2 ? 'o' : ''}">${l}</span>`;
const el = [
 ['CO','Competência','Quem pode: o agente age dentro das atribuições legais.'],
 ['FI','Finalidade','Para quê: o fim previsto na regra de competência (interesse público).'],
 ['FO','Forma','Como: as formalidades indispensáveis do ato.'],
 ['MO','Motivo','Por quê: a situação de fato ou de direito que fundamenta o ato.'],
 ['OB','Objeto','O quê: o resultado, aquilo que o ato produz.'],
];
const keysAll = el.map((e, i) => key(e[0], i)).join('');
const slides = [
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Macete · ato administrativo</div>
  <div class="keys">${keysAll}</div>
  <h1 class="big2" style="font-size:92px;margin-top:50px">Elementos do ato administrativo</h1>
  <div class="sub">Um dos mnemônicos mais usados em Direito Administrativo.</div>
  <div class="cta" style="color:${G};font-weight:700;font-size:38px;margin-top:34px">Deslize e grave →</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ O macete · CO-FI-FO-MO-OB</div>
  <h2 class="big2" style="font-size:58px;margin-top:16px">Cada sílaba é um elemento</h2>
  ${el.map((e, i) => `<div class="vrow">${key(e[0], i)}<div><b>${e[1]}</b><span>${e[2]}</span></div></div>`).join('')}</div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Na lei · Lei 4.717/65, art. 2º</div>
  <h2 class="big2" style="font-size:60px;margin-top:16px">Cada elemento tem um vício</h2>
  <div class="lei" style="font-size:31px;margin-top:22px"><b>CO</b> → incompetência: ato fora das atribuições legais do agente.</div>
  <div class="lei" style="font-size:31px;margin-top:12px"><b>FO</b> → vício de forma: omissão ou observância incompleta ou irregular de formalidades indispensáveis.</div>
  <div class="lei" style="font-size:31px;margin-top:12px"><b>OB</b> → ilegalidade do objeto: resultado que viola lei, regulamento ou outro ato normativo.</div>
  <div class="lei" style="font-size:31px;margin-top:12px"><b>MO</b> → inexistência dos motivos: fato ou direito materialmente inexistente ou juridicamente inadequado.</div>
  <div class="lei" style="font-size:31px;margin-top:12px"><b>FI</b> → desvio de finalidade: fim diverso do previsto na regra de competência.</div>
  <div class="fonte">§ <b>Lei 4.717/1965, art. 2º, caput e parágrafo único</b></div></div>` },
 { theme: 'macd', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Pegadinha · Motivo × Finalidade</div>
  <h2 class="big2" style="font-size:66px;margin-top:18px">Não confunda os dois</h2>
  <div class="two"><div style="background:${G}"><b>MOTIVO</b><span>O que levou ao ato: o fato ou a base legal que o fundamenta. Vem antes.</span></div>
  <div style="border:4px solid #fff"><b>FINALIDADE</b><span>O fim que a lei quer alcançar com o ato. Vem depois.</span></div></div>
  <div class="note" style="background:#16281f;font-size:31px">Servidor removido para punir um desafeto, e não por necessidade do serviço: <b>desvio de finalidade</b>.</div>
  <div class="fonte" style="margin-top:18px">Exemplo ilustrativo nosso. Conceitos: art. 2º, parágrafo único, d e e.</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Pegadinha · vício sanável?</div>
  <h2 class="big2" style="font-size:66px;margin-top:18px">CO e FO: via de regra, sanáveis</h2>
  <div class="keys" style="gap:10px;margin-top:30px"><span class="key">CO</span><span class="key o" style="opacity:.45">FI</span><span class="key">FO</span><span class="key o" style="opacity:.45">MO</span><span class="key o" style="opacity:.45">OB</span></div>
  <div class="body" style="font-size:35px;margin-top:34px">Pela doutrina majoritária, competência e forma, via de regra, admitem <b style="color:${G}">convalidação</b>. Finalidade, motivo e objeto, não.</div>
  <div class="lei" style="font-size:30px">Art. 55. Em decisão na qual se evidencie não acarretarem lesão ao interesse público nem prejuízo a terceiros, os atos que apresentarem defeitos sanáveis poderão ser convalidados pela própria Administração.</div>
  <div class="fonte">§ <b>Lei 9.784/1999, art. 55</b>. Quais vícios são sanáveis é doutrina.</div></div>` },
 { theme: 'macd', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Teste rápido</div>
  <div class="qt">Certo ou errado? Segundo a Lei da Ação Popular, o desvio de finalidade ocorre quando o agente pratica ato fora de suas atribuições legais.</div>
  <div class="legp"><span style="background:${G}">C · Certo</span><span style="border:4px solid #fff">E · Errado</span></div>
  <div class="sub" style="margin-top:28px;font-size:34px;color:#8fa89b">Comente C ou E. A resposta está no próximo slide.</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Resposta</div>
  <h2 class="big2" style="font-size:110px;margin-top:20px">✗ Errado.</h2>
  <div class="body" style="font-size:37px">Ato fora das atribuições é <b style="color:${G}">incompetência (CO)</b>. Desvio de finalidade (FI) é praticar o ato visando <b style="color:${G}">fim diverso</b> do previsto na regra de competência.</div>
  <div class="lei">a) a incompetência fica caracterizada quando o ato não se incluir nas atribuições legais do agente que o praticou; [...] e) o desvio de finalidade se verifica quando o agente pratica o ato visando a fim diverso daquele previsto, explícita ou implicitamente, na regra de competência.</div>
  <div class="fonte">§ <b>Lei 4.717/1965, art. 2º, parágrafo único, a e e</b></div></div>` },
 { theme: 'macd', last: true, html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Fechando</div>
  <h2 class="big2" style="font-size:80px;margin-top:20px">Salve o macete.</h2>
  <div class="body">Qual mnemônico você usa para os elementos do ato? Conta nos comentários.</div>
  <div style="background:${G};padding:28px 34px;margin-top:30px;font-size:36px;font-weight:700;line-height:1.3">Siga @estudaleges<div style="font-size:28px;font-weight:500;color:#e3f7ea;margin-top:8px">Lei 4.717/1965 e Lei 9.784/1999 conferidas no Planalto em 15/12/2026</div></div></div>` },
];
render(slides, __dirname, extra);
