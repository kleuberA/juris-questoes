// Gera o carrossel "Art. 5º CF" (1080x1350) no padrão visual Estuda Leges.
// Uso: node gerar.js  -> escreve slide-01.png ... em ./
const { chromium } = require('playwright');
const path = require('path');

const G = '#17a34a', INK = '#14231c', MUTE = '#5f6f66', BG = '#f7f9f7';
const total = 10;

const css = `
*{box-sizing:border-box;margin:0}
body{width:1080px;height:1350px;background:${BG};font-family:Inter,sans-serif;color:${INK};position:relative;overflow:hidden}
.wrap{position:absolute;left:0;right:0;top:70px;bottom:250px;padding:0 155px;display:flex;flex-direction:column;justify-content:center}
.tag{color:${G};font-weight:700;letter-spacing:.2em;font-size:23px;text-transform:uppercase}
h1,h2{font-family:'Liberation Serif','FreeSerif',serif;font-weight:400;letter-spacing:-.02em;line-height:1.04}
h1{font-size:112px;margin-top:40px} h2{font-size:78px;margin-top:34px}
.sub{color:${MUTE};font-size:31px;margin-top:30px;line-height:1.4}
.cta{color:${G};font-weight:600;font-size:34px;margin-top:44px}
.sec{position:absolute;right:-60px;top:90px;font-family:'Liberation Serif',serif;font-size:520px;color:#e8eeea;line-height:1;z-index:0}
.wrap>*{position:relative;z-index:1}
.body{font-size:35px;line-height:1.45;margin-top:34px}
.body b{color:${G}}
.card{background:#fff;border:2px solid ${G};border-radius:22px;padding:22px 32px;margin-top:16px;font-size:32px;line-height:1.35}
.card.fill{background:${G};color:#fff}
.card small{display:block;color:${MUTE};font-size:25px;margin-top:6px}
.card.fill small{color:#d6f2e0}
.row{display:flex;gap:14px;margin-top:34px}
.l{width:118px;height:132px;border-radius:20px;background:${G};color:#fff;font-family:'Liberation Serif',serif;font-size:96px;display:flex;align-items:center;justify-content:center}
.l.o{background:#fff;color:${G};border:2px solid ${G}}
.pill{display:inline-block;background:#fff;border:2px solid ${G};color:${G};border-radius:99px;padding:6px 22px;font-size:26px;font-weight:600;margin:10px 10px 0 0}
.warn{color:#b42318;font-weight:700}
.foot{position:absolute;left:155px;right:155px;bottom:112px;border-top:1.5px solid #dfe6e1;padding-top:30px;display:flex;justify-content:space-between;align-items:center;font-weight:600;font-size:30px}
.foot .lg{display:flex;align-items:center;gap:16px}
.foot .nx{color:${G};font-size:28px}
.mk{width:38px;height:38px;border-radius:7px;background:#34d399;display:flex;align-items:flex-end;justify-content:center}
`;

const logo = `<img src="file://${__dirname}/logo.png" style="width:44px;height:44px;border-radius:9px;display:block">`;
const foot = (i) => `<div class="foot"><div class="lg">${logo}Estuda Leges</div><div class="nx">${i === total ? 'Salve para revisar' : i + '/' + total + ' · Deslize →'}</div></div>`;
const L = (s) => [...s].map((c, i) => `<div class="l ${i % 2 ? 'o' : ''}">${c}</div>`).join('');

const slides = [
 // 1 capa
 `<div class="sec">§</div><div class="wrap"><div class="tag">§ Art. 5º · Constituição Federal</div>
  <h1>O artigo que<br>mais cai na<br>prova.</h1>
  <div class="sub">81 incisos. 4 parágrafos. E as pegadinhas que a banca adora.</div>
  <div class="cta">Veja o que mais cai →</div></div>${foot(1)}`,
 // 2 por que cai
 `<div class="wrap"><div class="tag">§ Por que cai tanto?</div>
  <h2>É o coração dos direitos fundamentais.</h2>
  <div class="body">Quase todo direito que você conhece começa aqui: <b>liberdade, propriedade, devido processo, prisão, sigilo, remédios constitucionais</b>.<br><br>
  A banca ama porque o texto é <b>longo, literal e cheio de exceções</b>. Trocar uma palavra já muda a resposta.</div>
  <div class="card fill">Dica: não decore tudo. Decore as <b>exceções</b>.<small>É nelas que mora a pegadinha.</small></div></div>${foot(2)}`,
 // 3 caput
 `<div class="wrap"><div class="tag">§ Pegadinha 1 · Caput</div>
  <h2>“Estrangeiros residentes no País”</h2>
  <div class="body">Lendo a letra seca, o turista ficaria de fora.<br><br>
  Mas o <b>STF entende que os direitos valem também para o estrangeiro não residente</b> (interpretação sistemática).</div>
  <div class="card"><span class="warn">Cuidado:</span> a questão pode pedir a <b>letra da lei</b> ou o <b>entendimento do STF</b>. Leia o comando!</div></div>${foot(3)}`,
 // 4 inafiançáveis
 `<div class="wrap"><div class="tag">§ Pegadinha 2 · Incisos XLII, XLIII e XLIV</div>
  <h2>Inafiançável não é tudo igual.</h2>
  <div class="card fill">Inafiançável + <b>imprescritível</b><small>Racismo (XLII) · Ação de grupos armados contra a ordem constitucional (XLIV)</small></div>
  <div class="card">Inafiançável + <b>sem graça ou anistia</b><small>Tortura · Tráfico · Terrorismo · Crimes hediondos (XLIII)</small></div>
  <div class="body" style="font-size:31px">Macete: <b>TTTH</b> = Tortura, Tráfico, Terrorismo e Hediondos.<br><span class="warn">Eles NÃO são imprescritíveis.</span> Só racismo e grupos armados são.</div></div>${foot(4)}`,
 // 5 domicílio
 `<div class="wrap"><div class="tag">§ Pegadinha 3 · Inciso XI</div>
  <h2>A casa é asilo inviolável.</h2>
  <div class="body">Quem pode entrar <b>sem consentimento</b> do morador?</div>
  <div class="card fill">☀ + 🌙 Dia ou noite<small>Flagrante delito · Desastre · Prestar socorro</small></div>
  <div class="card">☀ Só durante o dia<small>Por determinação judicial</small></div>
  <div class="body" style="font-size:31px"><span class="warn">Erro clássico:</span> “ordem judicial a qualquer hora”. Não: <b>só de dia</b>.</div></div>${foot(5)}`,
 // 6 sigilo + prisao
 `<div class="wrap"><div class="tag">§ Pegadinha 4 · Incisos XII e LXVII</div>
  <h2>Sigilo e prisão: onde a banca erra você.</h2>
  <div class="card"><b>Sigilo (XII):</b> por ordem judicial, a Constituição só excepciona as <b>comunicações telefônicas</b>, para investigação criminal ou instrução processual penal.<small>Lei 9.296/96 regulamenta</small></div>
  <div class="card"><b>Prisão civil (LXVII):</b> só o devedor de <b>alimentos</b> (inadimplemento voluntário e inescusável).<small>Depositário infiel: vedada pela Súmula Vinculante 25</small></div></div>${foot(6)}`,
 // 7 remédios
 `<div class="wrap"><div class="tag">§ Pegadinha 5 · Remédios constitucionais</div>
  <h2>Qual remédio usar?</h2>
  <div class="card" style="margin-top:14px"><b>Habeas corpus</b> · liberdade de locomoção (LXVIII)</div>
  <div class="card"><b>Mandado de segurança</b> · direito líquido e certo (LXIX)</div>
  <div class="card"><b>Mandado de injunção</b> · falta de norma regulamentadora (LXXI)</div>
  <div class="card"><b>Habeas data</b> · informações e retificação de dados (LXXII)</div>
  <div class="card"><b>Ação popular</b> · ato lesivo ao patrimônio público (LXXIII)</div>
  <div class="body" style="font-size:28px;margin-top:14px">Gratuitos por inciso: só <b>HC e HD</b> (LXXVII).</div></div>${foot(7)}`,
 // 8 penas vedadas
 `<div class="wrap"><div class="tag">§ Pegadinha 6 · Inciso XLVII</div>
  <h2>Penas que não existem no Brasil.</h2>
  <div class="card">☠ <b>Morte</b>, salvo guerra declarada</div>
  <div class="card"><b>Caráter perpétuo</b></div>
  <div class="card"><b>Trabalhos forçados</b></div>
  <div class="card"><b>Banimento</b></div>
  <div class="card"><b>Cruéis</b></div>
  <div class="body" style="font-size:31px">Atenção: a exceção da pena de morte é <b>só</b> em guerra declarada (art. 84, XIX).</div></div>${foot(8)}`,
 // 9 novidade EC 142
 `<div class="wrap"><div class="tag">§ Novidade · EC 142/2026</div>
  <h2>O art. 5º mudou. A prova pode cobrar.</h2>
  <div class="card fill"><b>XLVI-A</b><small>Facções, milícias e organizações criminosas de alta periculosidade: regime mais rigoroso</small></div>
  <div class="card"><b>LXXX</b><small>Tutela judicial efetiva das vítimas de infração penal</small></div>
  <div class="card"><b>LXXXI</b><small>Pena com rigor necessário: justiça à vítima, reparação e proteção da sociedade</small></div>
  <div class="body" style="font-size:29px">Texto novo cai como <b>inédito</b>. Quem viu primeiro, leva a questão.</div></div>${foot(9)}`,
 // 10 cta
 `<div class="sec">§</div><div class="wrap"><div class="tag">§ Fechando</div>
  <h2>Qual pegadinha você ainda errava?</h2>
  <div class="body">Comenta o <b>número</b> do slide.<br>Eu monto o próximo post sobre ela.</div>
  <div class="card fill">Salve este post · Compartilhe com quem estuda pra OAB<small>Siga @estudaleges para acompanhar a série completa do art. 5º</small></div></div>${foot(10)}`,
];

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1080, height: 1350 } });
  for (let i = 0; i < slides.length; i++) {
    await p.goto('file://'+__dirname+'/'); await p.setContent(`<html><head><meta charset="utf-8"><style>${css}</style></head><body>${slides[i]}</body></html>`);
    await p.screenshot({ path: path.join(__dirname, `slide-${String(i + 1).padStart(2, '0')}.png`) });
  }
  await b.close();
})();
