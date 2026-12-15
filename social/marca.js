// Sistema visual Estuda Leges: base da marca + temas por série.
// Cada série muda o fundo e o elemento de destaque; logo, rodapé e tipografia são iguais.
//   light  -> ensino (fundo claro)         warm  -> PEGADINHA (creme + faixa de alerta)
//   dark   -> capas, artigo do dia, CTA     alert -> gabarito ERRADO (vermelho)
const { chromium } = require('playwright');
const path = require('path');

const C = { G: '#17a34a', GL: '#34d399', INK: '#14231c', MUTE: '#5f6f66', BG: '#f7f9f7',
  DBG: '#0c1612', DTX: '#eaf3ee', DMUTE: '#8fa89b', RED: '#d92d20', ORG: '#f97316', WARM: '#fffaf3' };

const css = `
*{box-sizing:border-box;margin:0}
body{width:1080px;height:1350px;font-family:Inter,sans-serif;position:relative;overflow:hidden;background:${C.BG};color:${C.INK}}
body.dark{background:${C.DBG};color:${C.DTX}}
body.warm{background:${C.WARM}}
body.alert{background:${C.RED};color:#fff}
.wrap{position:absolute;left:0;right:0;top:70px;bottom:250px;padding:0 150px;display:flex;flex-direction:column;justify-content:center}
.wrap.wide{padding:0 110px}
.tag{color:${C.G};font-weight:700;letter-spacing:.2em;font-size:25px;text-transform:uppercase}
.dark .tag{color:${C.GL}} .warm .tag{color:${C.ORG}} .alert .tag{color:#ffd9d4}
h1,h2{font-family:'Liberation Serif','FreeSerif',serif;font-weight:400;letter-spacing:-.02em;line-height:1.04}
h1{font-size:124px;margin-top:40px} h2{font-size:84px;margin-top:30px}
.sub{color:${C.MUTE};font-size:36px;margin-top:34px;line-height:1.4}
.dark .sub{color:${C.DMUTE}}
.body{font-size:40px;line-height:1.42;margin-top:36px}
.body b{color:${C.G}} .dark .body b{color:${C.GL}}
.sec{position:absolute;right:-60px;top:90px;font-family:'Liberation Serif',serif;font-size:520px;color:#e8eeea;line-height:1}
.dark .sec{color:#14241c}
/* faixa de alerta da série Pegadinha */
.hazard{position:absolute;left:0;right:0;top:0;height:30px;background:repeating-linear-gradient(135deg,${C.ORG} 0 22px,#1b1b1b 22px 44px)}
/* cartões da série Pegadinha */
.trap,.law{border-radius:24px;padding:28px 34px;margin-top:22px;font-size:38px;line-height:1.32}
.trap{background:#fff1ef;border-left:12px solid ${C.RED}}
.law{background:${C.G};color:#fff}
.lbl{display:block;font-size:26px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;margin-bottom:10px}
.trap .lbl{color:${C.RED}} .law .lbl{color:#c9f2d8}
.law b{color:#fff;border-bottom:3px solid rgba(255,255,255,.55)}
.fonte{margin-top:26px;font-size:30px;color:${C.MUTE}}
.fonte b{color:${C.INK}}
/* comparativo em colunas */
.cols{display:flex;gap:22px;margin-top:30px}
.col ul{padding:0;margin:0}
.cols{align-items:stretch}
.col{flex:1;background:#fff;border:2px solid ${C.G};border-radius:24px;padding:28px 26px}
.col h3{font-family:'Liberation Serif',serif;font-weight:400;font-size:44px;line-height:1.05;color:${C.G}}
.col .art{font-size:28px;color:${C.MUTE};margin:6px 0 16px}
.col li{list-style:none;font-size:32px;line-height:1.25;padding:12px 0;border-top:1.5px solid #e3e9e5}
/* quiz */
.qcard{background:#fff;border:2px solid ${C.G};border-radius:26px;padding:42px;margin-top:34px;font-family:'Liberation Serif',serif;font-size:50px;line-height:1.35}
.btns{display:flex;gap:26px;margin-top:40px}
.btn{flex:1;height:170px;border-radius:26px;display:flex;align-items:center;justify-content:center;gap:20px;color:#fff;font-weight:700;font-size:34px}
.btn i{font-style:normal;font-family:'Liberation Serif',serif;font-size:104px;font-weight:400}
.btn.c{background:${C.G}} .btn.e{background:${C.RED}}
.card{background:#12221b;border:2px solid #1f6b45;border-radius:24px;padding:28px 34px;margin-top:22px;font-size:36px;line-height:1.3}
.card.fill{background:${C.G};border-color:${C.G};color:#fff}
.card small{display:block;color:${C.DMUTE};font-size:30px;margin-top:8px}
.card.fill small{color:#e3f7ea}
.big{font-family:'Liberation Serif',serif;font-size:200px;line-height:1;letter-spacing:-.03em}
.foot{position:absolute;left:150px;right:150px;bottom:112px;border-top:1.5px solid #dfe6e1;padding-top:30px;display:flex;justify-content:space-between;align-items:center;font-weight:600;font-size:30px}
.dark .foot{border-color:#22352b} .alert .foot{border-color:rgba(255,255,255,.35)}
.foot .lg{display:flex;align-items:center;gap:16px}
.foot .nx{color:${C.G};font-size:28px} .dark .foot .nx{color:${C.GL}} .warm .foot .nx{color:${C.ORG}} .alert .foot .nx{color:#fff}
`;

const logo = `<img src="file://${__dirname}/logo.png" style="width:44px;height:44px;border-radius:9px;display:block">`;
const foot = (i, n, last) => `<div class="foot"><div class="lg">${logo}Estuda Leges</div><div class="nx">${last ? '@estudaleges' : i + '/' + n + ' · Deslize →'}</div></div>`;

async function render(slides, outDir, extraCss = '') {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1080, height: 1350 } });
  await p.goto('file://' + outDir + '/');
  for (let i = 0; i < slides.length; i++) {
    const s = slides[i];
    await p.setContent(`<html><head><meta charset="utf-8"><style>${css}${extraCss}</style></head><body class="${s.theme || 'light'}">${s.html}${foot(i + 1, slides.length, s.last)}</body></html>`);
    await p.screenshot({ path: path.join(outDir, `slide-${String(i + 1).padStart(2, '0')}.png`) });
  }
  await b.close();
}
module.exports = { render, C };
