// QUIZ · Lei 8.112/90 (5 itens Certo/Errado). Textos conferidos no consolidado do Planalto em 15/12/2026.
// Identidade da série QUIZ: folha de respostas (bolinhas C/E), barra de progresso, pergunta e resposta em slides separados.
const { render } = require('../marca');
const G = '#17a34a', GL = '#34d399', INK = '#14231c', DK = '#0c1612';

const itens = [
  { n: 1, ok: 'C', txt: 'Abandono de cargo e inassiduidade habitual são hipóteses de aplicação da pena de demissão.',
    why: 'Ambos estão no rol do art. 132 (incisos II e III), que lista os casos de demissão.', fonte: 'Lei 8.112/90, art. 132, II e III' },
  { n: 2, ok: 'E', txt: 'Ascensão e transferência continuam sendo formas de vacância do cargo público.',
    why: 'Foram revogadas pela Lei 9.527/97. Hoje: exoneração, demissão, promoção, readaptação, aposentadoria, posse em outro cargo inacumulável e falecimento.', fonte: 'Lei 8.112/90, art. 33' },
  { n: 3, ok: 'C', txt: 'A licença à servidora gestante é de 120 dias consecutivos, sem prejuízo da remuneração.',
    why: 'É o que diz o art. 207, caput.', fonte: 'Lei 8.112/90, art. 207' },
  { n: 4, ok: 'E', txt: 'O concurso público tem validade de até 2 anos e pode ser prorrogado quantas vezes a Administração entender necessário.',
    why: 'A prorrogação é possível uma única vez, por igual período.', fonte: 'Lei 8.112/90, art. 12' },
  { n: 5, ok: 'E', txt: 'A multa é uma das penalidades disciplinares previstas na Lei 8.112/90.',
    why: 'O art. 127 lista seis penalidades, e multa não é uma delas. A suspensão é que pode ser convertida em multa (art. 130, § 2º).', fonte: 'Lei 8.112/90, arts. 127 e 130, § 2º' },
];

const extra = `
body.cover{background:${DK};color:#fff}
body.q{background:#f7f9f7;color:${INK}}
body.a{background:${G};color:#fff}
.a .foot{border-color:rgba(255,255,255,.4)} .a .foot .nx{color:#fff}
.cover .foot .nx{color:${GL}}
.dots{display:flex;align-items:center;gap:14px}
.dots span{width:26px;height:26px;border-radius:50%;border:4px solid ${INK}}
.dots span.on{background:${G};border-color:${G}} .dots span.done{background:${INK}}
.a .dots span{border-color:#fff} .a .dots span.on,.a .dots span.done{background:#fff}
.dots em{font-style:normal;font-weight:800;letter-spacing:.14em;font-size:26px;margin-left:12px;text-transform:uppercase}
.item{font-size:25px;font-weight:800;letter-spacing:.18em;color:${G};text-transform:uppercase;margin-top:56px}
.wrap.top{top:100px;bottom:250px;justify-content:flex-start}
.bubs.fix{position:absolute;left:0;right:0;bottom:50px;margin:0}
.stmt{font-size:52px;font-weight:700;line-height:1.24;letter-spacing:-.01em;margin-top:18px}
.bub{width:200px;height:200px;border-radius:50%;border:8px solid ${INK};display:flex;align-items:center;justify-content:center;font-weight:800;font-size:96px}
.bubs{display:flex;gap:50px;margin-top:50px;justify-content:center}
.bubc{display:flex;flex-direction:column;align-items:center;gap:14px;font-size:30px;font-weight:700;text-transform:uppercase;letter-spacing:.1em}
.a .bub{border-color:rgba(255,255,255,.55);color:rgba(255,255,255,.7)}
.a .bub.ok{background:${DK};border-color:${DK};color:#fff}
.verd{font-weight:800;font-size:150px;line-height:.95;letter-spacing:-.03em;text-transform:uppercase;margin-top:28px}
.why{font-size:38px;line-height:1.32;margin-top:26px;font-weight:500}
.src{margin-top:24px;font-size:30px;font-weight:600;color:#d6f5e1}
.bigq{font-weight:800;font-size:340px;line-height:.82;letter-spacing:-.05em;color:#fff}
.bigq span{color:${GL}}
.sheet{position:absolute;left:150px;bottom:300px;display:flex;gap:20px}
.sheet i{width:84px;height:84px;border-radius:50%;border:5px solid #1f6b45;display:block} .sheet i.f{background:${G};border-color:${G}}
.res{display:flex;justify-content:center;gap:22px;margin-top:40px}
.res div{display:flex;flex-direction:column;align-items:center;gap:12px;font-weight:700;font-size:28px;color:#8fa89b}
.res b{width:124px;height:124px;border-radius:50%;background:${G};color:#fff;display:flex;align-items:center;justify-content:center;font-size:66px;font-weight:800}
.tier{display:flex;gap:20px;align-items:center;font-size:36px;margin-top:18px;line-height:1.25}
.tier b{flex:0 0 150px;background:#12221b;border:2px solid #1f6b45;padding:12px 0;text-align:center;font-size:40px;color:${GL}}
`;

const bubs = (okLetter) => ['C', 'E'].map((l) => `<div class="bubc"><div class="bub ${okLetter === l ? 'ok' : ''}">${l}</div>${l === 'C' ? 'Certo' : 'Errado'}</div>`).join('');
const dots = (i, ans) => `<div class="dots">${[1, 2, 3, 4, 5].map((k) => `<span class="${k < i || (ans && k === i) ? 'done' : k === i ? 'on' : ''}"></span>`).join('')}<em>Quiz · Lei 8.112</em></div>`;

const slides = [
  { theme: 'cover', html: `<div class="sheet">${Array.from({ length: 7 }, (_, k) => `<i class="${[1, 3, 4].includes(k) ? 'f' : ''}"></i>`).join('')}</div>
   <div class="wrap" style="bottom:420px"><div class="tag" style="color:${GL}">§ Quiz · Lei 8.112/90</div>
   <div class="bigq" style="margin-top:30px">QUIZ<span>.</span></div>
   <div style="font-size:50px;font-weight:800;line-height:1.1;margin-top:34px">5 itens. Certo ou errado.<br>Quantos você acerta?</div>
   <div style="font-size:34px;color:#8fa89b;margin-top:26px;font-weight:500">Marque no papel. A resposta vem no slide seguinte.</div></div>` },
];
itens.forEach((it) => {
  slides.push({ theme: 'q', html: `<div class="wrap top">${dots(it.n, false)}
    <div class="item">Item ${it.n} de 5</div><div class="stmt">${it.txt}</div>
    <div class="bubs fix">${bubs(null)}</div></div>` });
  slides.push({ theme: 'a', html: `<div class="wrap top">${dots(it.n, true)}
    <div class="verd">${it.ok === 'C' ? 'Certo.' : 'Errado.'}</div>
    <div class="why">${it.why}</div><div class="src">§ ${it.fonte}</div>
    <div class="bubs fix">${bubs(it.ok)}</div></div>` });
});
slides.push({ theme: 'dark', html: `<div class="wrap"><div class="tag">§ Placar</div>
  <h2 style="font-family:Inter,sans-serif;font-weight:800;font-size:76px;text-transform:uppercase;line-height:.98;margin-top:22px">Seu gabarito:</h2>
  <div class="res">${itens.map((it) => `<div><b>${it.ok}</b>${it.n}</div>`).join('')}</div>
  <div class="tier"><b>5</b><span>Mandou muito. Hora de outra lei.</span></div>
  <div class="tier"><b>3–4</b><span>Quase lá. Revise os erros.</span></div>
  <div class="tier"><b>0–2</b><span>Volte à lei seca e refaça.</span></div></div>` });
slides.push({ theme: 'dark', last: true, html: `<div class="sec">§</div><div class="wrap"><div class="tag">§ Fechando</div>
  <h2 style="font-family:Inter,sans-serif;font-weight:800;font-size:80px;text-transform:uppercase;line-height:.98;margin-top:22px">Quanto você fez?</h2>
  <div class="body">Comente sua nota de <b>0 a 5</b> e desafie um amigo a fazer melhor.</div>
  <div class="card fill" style="background:${G};padding:28px 34px;margin-top:30px;font-size:36px;font-weight:700">Salve para treinar de novo<small style="color:#e3f7ea;font-weight:500">Lei 8.112/90 conferida no Planalto em 15/12/2026 · @estudaleges</small></div></div>` });
render(slides, __dirname, extra);
