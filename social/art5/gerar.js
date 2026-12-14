// v2 — Carrossel "Art. 5º CF" (1080x1350), padrão Estuda Leges (alterna claro/escuro).
// Uso: node gerar.js  -> slide-01.png ... slide-13.png
const { chromium } = require('playwright');
const path = require('path');

const G = '#17a34a', GL = '#34d399', INK = '#14231c', MUTE = '#5f6f66', BG = '#f7f9f7';
const DBG = '#0c1612', DTX = '#eaf3ee', DMUTE = '#8fa89b';

const css = `
*{box-sizing:border-box;margin:0}
body{width:1080px;height:1350px;font-family:Inter,sans-serif;position:relative;overflow:hidden;background:${BG};color:${INK}}
body.dark{background:${DBG};color:${DTX}}
.wrap{position:absolute;left:0;right:0;top:70px;bottom:250px;padding:0 150px;display:flex;flex-direction:column;justify-content:center}
.tag{color:${G};font-weight:700;letter-spacing:.2em;font-size:25px;text-transform:uppercase}
.dark .tag{color:${GL}}
h1,h2{font-family:'Liberation Serif','FreeSerif',serif;font-weight:400;letter-spacing:-.02em;line-height:1.04}
h1{font-size:124px;margin-top:40px} h2{font-size:88px;margin-top:34px}
.sub{color:${MUTE};font-size:36px;margin-top:34px;line-height:1.4}
.dark .sub{color:${DMUTE}}
.cta{color:${G};font-weight:600;font-size:38px;margin-top:46px}
.dark .cta{color:${GL}}
.sec{position:absolute;right:-60px;top:90px;font-family:'Liberation Serif',serif;font-size:520px;color:#e8eeea;line-height:1}
.dark .sec{color:#14241c}
.body{font-size:40px;line-height:1.42;margin-top:36px}
.body b{color:${G}} .dark .body b{color:${GL}}
.card{background:#fff;border:2px solid ${G};border-radius:24px;padding:28px 34px;margin-top:20px;font-size:36px;line-height:1.3}
.card.fill{background:${G};color:#fff;border-color:${G}}
.card small{display:block;color:${MUTE};font-size:30px;margin-top:8px;line-height:1.3}
.card.fill small{color:#e3f7ea}
.dark .card{background:#12221b;border-color:#1f6b45;color:${DTX}}
.dark .card small{color:${DMUTE}}
.row{display:flex;gap:14px;margin-top:40px}
.l{flex:1;height:150px;border-radius:22px;background:${G};color:#fff;font-family:'Liberation Serif',serif;font-size:110px;display:flex;align-items:center;justify-content:center}
.l.o{background:#fff;color:${G};border:2px solid ${G}}
.big{font-family:'Liberation Serif',serif;font-size:104px;line-height:1.02;letter-spacing:-.02em;margin-top:30px}
.big em{color:${G};font-style:italic} .dark .big em{color:${GL}}
.law{font-family:'Liberation Serif',serif;font-size:48px;line-height:1.45;margin-top:40px}
mark{background:rgba(52,211,153,.30);color:inherit;padding:0 6px;border-radius:6px}
.warn{color:#d92d20;font-weight:700} .dark .warn{color:#ff8a80}
table{width:100%;border-collapse:collapse;margin-top:34px;font-size:34px}
td{padding:22px 10px;border-bottom:1.5px solid #dfe6e1;vertical-align:top;line-height:1.25}
td:first-child{font-family:'Liberation Serif',serif;font-size:42px;color:${G};width:42%;padding-right:20px}
.chip{background:#fff;border:2px solid ${G};border-radius:22px;padding:24px 34px;margin-top:16px;font-size:44px;font-family:'Liberation Serif',serif}
.foot{position:absolute;left:150px;right:150px;bottom:112px;border-top:1.5px solid #dfe6e1;padding-top:30px;display:flex;justify-content:space-between;align-items:center;font-weight:600;font-size:30px}
.dark .foot{border-color:#22352b}
.foot .lg{display:flex;align-items:center;gap:16px}
.foot .nx{color:${G};font-size:28px} .dark .foot .nx{color:${GL}}
`;

const logo = `<img src="file://${__dirname}/logo.png" style="width:44px;height:44px;border-radius:9px;display:block">`;
let total = 0;
const foot = (i, last) => `<div class="foot"><div class="lg">${logo}Estuda Leges</div><div class="nx">${last ? '@estudaleges' : i + '/' + total + ' · Deslize →'}</div></div>`;
const L = (s) => [...s].map((c, i) => `<div class="l ${i % 2 ? 'o' : ''}">${c}</div>`).join('');

const S = [
 { dark: true, h: `<div class="sec">§</div><div class="wrap"><div class="tag">§ Art. 5º · Constituição Federal</div>
  <h1 style="font-size:152px">O artigo que mais <em style="color:${GL}">cai</em>.</h1>
  <div class="sub">82 incisos. 7 pegadinhas que a banca adora.</div>
  <div class="cta" >Deslize e confira →</div></div>` },
 { h: `<div class="wrap"><div class="tag">§ Por que cai tanto</div>
  <h2>Quase todo direito começa aqui.</h2>
  <div class="body">Liberdade, propriedade, prisão, sigilo, devido processo.<br><br>O texto é <b>longo, literal e cheio de exceções</b>. Trocar uma palavra muda a resposta.</div>
  <div class="card fill">Não decore tudo. Decore as <b>exceções</b>.</div></div>` },
 { h: `<div class="wrap"><div class="tag">§ Pegadinha 1 · Caput</div>
  <h2>“Estrangeiros residentes no País”</h2>
  <div class="body">Na letra seca, o turista ficaria de fora.<br><br>Mas o <b>STF estende os direitos também ao estrangeiro não residente</b>.</div>
  <div class="card"><span class="warn">Cuidado:</span> veja se a questão pede a <b>letra da lei</b> ou o <b>entendimento do STF</b>.</div></div>` },
 { dark: true, h: `<div class="wrap"><div class="tag">§ Pegadinha 2 · Inciso XI</div>
  <div class="law">a casa é asilo inviolável do indivíduo, ninguém nela podendo penetrar sem consentimento do morador, salvo em caso de <mark>flagrante delito</mark> ou <mark>desastre</mark>, ou para <mark>prestar socorro</mark>, ou, <mark>durante o dia</mark>, por <mark>determinação judicial</mark>;</div>
  <div class="card fill" style="margin-top:36px">Ordem judicial? <b>Só de dia.</b></div></div>` },
 { h: `<div class="wrap"><div class="tag">§ Pegadinha 3 · Inciso XLIII</div>
  <h2>Inafiançáveis e sem graça ou anistia</h2>
  <div class="row">${L('TTTH')}</div>
  <div class="body" style="font-size:36px;margin-top:28px"><b>T</b>ortura · <b>T</b>ráfico · <b>T</b>errorismo · <b>H</b>ediondos</div>
  <div class="card"><span class="warn">Mas não são imprescritíveis.</span><small>Imprescritíveis: só racismo (XLII) e grupos armados (XLIV).</small></div></div>` },
 { h: `<div class="wrap"><div class="tag">§ Pegadinha 4 · Inciso XII</div>
  <h2>Sigilo: uma única quebra expressa.</h2>
  <div class="big" style="font-size:80px"><em>Comunicações telefônicas</em></div>
  <div class="body" style="font-size:36px">Por ordem judicial, para investigação criminal ou instrução processual penal.</div>
  <div class="card">Correspondência, telegráficas e dados: <b>sem exceção expressa</b> no texto.</div></div>` },
 { h: `<div class="wrap"><div class="tag">§ Pegadinha 5 · Inciso LXVII</div>
  <h2>Prisão civil por dívida?</h2>
  <div class="card fill">Só <b>alimentos</b><small>Inadimplemento voluntário e inescusável</small></div>
  <div class="card"><span class="warn">Depositário infiel: proibido.</span><small>Súmula Vinculante 25</small></div></div>` },
 { h: `<div class="wrap"><div class="tag">§ Pegadinha 6 · Remédios</div>
  <h2>Qual remédio usar?</h2>
  <table>
   <tr><td>Habeas corpus</td><td>Liberdade de locomoção</td></tr>
   <tr><td>Mandado de segurança</td><td>Direito líquido e certo</td></tr>
   <tr><td>Mandado de injunção</td><td>Falta de norma regulamentadora</td></tr>
   <tr><td>Habeas data</td><td>Dados pessoais: acesso e retificação</td></tr>
   <tr><td>Ação popular</td><td>Ato lesivo ao patrimônio público</td></tr>
  </table></div>` },
 { h: `<div class="wrap"><div class="tag">§ Pegadinha 7 · Inciso XLVII</div>
  <h2>Penas que não existem no Brasil.</h2>
  <div class="chip">Morte, salvo guerra declarada</div>
  <div class="chip">Caráter perpétuo</div>
  <div class="chip">Trabalhos forçados</div>
  <div class="chip">Banimento</div>
  <div class="chip">Cruéis</div></div>` },
 { h: `<div class="wrap"><div class="tag">§ Pegadinha da banca</div>
  <h2>Certo ou errado?</h2>
  <div class="sub" style="margin-top:20px">Constituição Federal · Art. 5º, XI</div>
  <div class="card" style="font-family:'Liberation Serif',serif;font-size:48px;line-height:1.35;padding:40px;margin-top:40px">A casa é asilo inviolável, e a ordem judicial autoriza a entrada sem consentimento do morador a qualquer hora do dia ou da noite.</div>
  <div class="body" style="font-size:36px">Comente <b>C</b> ou <b>E</b> antes de ver o gabarito.</div></div>` },
 { dark: true, h: `<div class="wrap"><div class="tag">§ Gabarito</div>
  <h1 style="font-size:150px"><span class="warn" style="font-family:inherit;font-weight:400">Errado.</span></h1>
  <div class="body">Ordem judicial só vale <b>durante o dia</b>.<br><br>Flagrante, desastre e socorro valem <b>dia e noite</b>.</div></div>` },
 { h: `<div class="wrap"><div class="tag">§ Novidade · EC 142/2026</div>
  <h2>O art. 5º mudou.</h2>
  <div class="card fill"><b>XLVI-A</b><small>Facções e milícias: regime penal mais rigoroso</small></div>
  <div class="card"><b>LXXX</b><small>Tutela judicial efetiva das vítimas</small></div>
  <div class="card"><b>LXXXI</b><small>Pena com rigor: justiça à vítima e proteção da sociedade</small></div></div>` },
 { dark: true, last: true, h: `<div class="sec">§</div><div class="wrap"><div class="tag">§ Fechando</div>
  <h2>Qual pegadinha você ainda errava?</h2>
  <div class="body">Comente o <b>número</b> dela. Eu faço o próximo post.</div>
  <div class="card fill">Salve este post e compartilhe com quem estuda para concursos<small>Siga @estudaleges · Vade Mecum online</small></div></div>` },
];
total = S.length;

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1080, height: 1350 } });
  await p.goto('file://' + __dirname + '/');
  for (let i = 0; i < S.length; i++) {
    const s = S[i];
    await p.setContent(`<html><head><meta charset="utf-8"><style>${css}</style></head><body class="${s.dark ? 'dark' : ''}">${s.h}${foot(i + 1, s.last)}</body></html>`);
    await p.screenshot({ path: path.join(__dirname, `slide-${String(i + 1).padStart(2, '0')}.png`) });
  }
  await b.close();
})();
