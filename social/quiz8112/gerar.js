// QUIZ v2 · Lei 8.112/90. Textos conferidos no consolidado do Planalto em 15/12/2026.
// Identidade da série QUIZ: pergunta em fundo ESCURO com botões CERTO/ERRADO; resposta em fundo CLARO "corrigida",
// com veredito, "Por quê", "Na lei" (trecho literal) e "Macete". Cartela de 5 quadrados: vazia na capa, preenchida no placar.
const { render } = require('../marca');
const G = '#17a34a', GL = '#34d399', INK = '#14231c', DK = '#0c1612';

const itens = [
  { n: 1, ok: 'C', txt: 'Abandono de cargo e inassiduidade habitual são hipóteses de aplicação da pena de demissão.',
    why: 'A demissão é aplicada nos casos listados no art. 132, e abandono de cargo (inciso II) e inassiduidade habitual (inciso III) estão nessa lista.',
    lei: 'Art. 132. A demissão será aplicada nos seguintes casos: [...] II - abandono de cargo; III - inassiduidade habitual; [...]',
    macete: '<b>Abandono:</b> mais de 30 dias consecutivos (art. 138). <b>Inassiduidade:</b> 60 dias, interpoladamente, em 12 meses (art. 139).' },
  { n: 2, ok: 'E', txt: 'Ascensão e transferência continuam sendo formas de vacância do cargo público.',
    why: 'A banca usa o texto antigo: ascensão e transferência foram revogadas pela Lei 9.527/97.',
    lei: 'Art. 33. A vacância do cargo público decorrerá de: I - exoneração; II - demissão; III - promoção; <s>IV - ascensão;</s> <s>V - transferência;</s> VI - readaptação; VII - aposentadoria; VIII - posse em outro cargo inacumulável; IX - falecimento.',
    macete: 'Restam <b>7 formas</b>. Promoção e readaptação também são formas de <b>provimento</b> (art. 8º).' },
  { n: 3, ok: 'C', txt: 'A licença à servidora gestante é de 120 dias consecutivos, sem prejuízo da remuneração.',
    why: 'É a redação literal do art. 207: 120 dias seguidos, com a remuneração mantida.',
    lei: 'Art. 207. Será concedida licença à servidora gestante por 120 (cento e vinte) dias consecutivos, sem prejuízo da remuneração.',
    macete: 'Pode começar no <b>1º dia do 9º mês</b> de gestação (§ 1º). Em parto prematuro, conta a partir do <b>parto</b> (§ 2º).' },
  { n: 4, ok: 'E', txt: 'O concurso público tem validade de até 2 anos e pode ser prorrogado quantas vezes a Administração entender necessário.',
    why: 'A prorrogação só pode acontecer uma vez, por período igual ao original. Ou seja, no máximo 2 + 2 anos.',
    lei: 'Art. 12. O concurso público terá validade de até 2 (dois) anos, podendo ser prorrogado uma única vez, por igual período.',
    macete: 'Extra que cai: <b>não se abre novo concurso</b> enquanto houver aprovado em concurso anterior dentro da validade (§ 2º).' },
  { n: 5, ok: 'E', txt: 'A multa é uma das penalidades disciplinares previstas na Lei 8.112/90.',
    why: 'O art. 127 lista seis penalidades, e multa não está entre elas.',
    lei: 'Art. 127. São penalidades disciplinares: I - advertência; II - suspensão; III - demissão; IV - cassação de aposentadoria ou disponibilidade; V - destituição de cargo em comissão; VI - destituição de função comissionada.',
    macete: 'A multa só surge como <b>conversão da suspensão</b>, por conveniência do serviço: 50% por dia, e o servidor continua trabalhando (art. 130, § 2º).' },
];

const extra = `
body.qd{background:${DK};color:#fff}
body.qa{background:#f7f9f7;color:${INK}}
body.cover2{background:${DK};color:#fff}
.qd .foot .nx,.cover2 .foot .nx{color:${GL}}
.prog{display:flex;align-items:center;gap:12px}
.prog i{width:34px;height:34px;border-radius:9px;border:4px solid ${GL};display:block}
.qa .prog i{border-color:${INK}}
.prog i.done{background:${GL}} .qa .prog i.done{background:${INK}}
.prog i.cur{background:transparent}
.prog em{font-style:normal;font-weight:800;font-size:26px;letter-spacing:.16em;margin-left:14px;text-transform:uppercase;color:${GL}} .qa .prog em{color:${G}}
.ghost{position:absolute;right:60px;top:150px;font-weight:800;font-size:420px;line-height:.8;letter-spacing:-.06em;color:transparent;-webkit-text-stroke:4px #1f3a2d}
.stmt2{position:relative;font-size:56px;font-weight:700;line-height:1.22;letter-spacing:-.015em;margin-top:70px}
.wrap.qt{top:100px;bottom:250px;justify-content:flex-start}
.btns2{position:absolute;left:150px;right:150px;bottom:30px;display:flex;gap:24px}
.btns2 div{flex:1;height:150px;display:flex;align-items:center;justify-content:center;gap:20px;font-weight:800;font-size:44px;letter-spacing:.04em;text-transform:uppercase}
.btns2 .c{background:${G};color:#fff} .btns2 .e{border:5px solid #fff;color:#fff}
.btns2 b{font-size:84px;font-weight:800}
.verd2{display:flex;align-items:center;justify-content:space-between;padding:26px 34px;margin-top:34px;color:#fff}
.verd2.c{background:${G}} .verd2.e{background:${INK}}
.verd2 b{font-size:84px;font-weight:800;letter-spacing:-.02em;text-transform:uppercase;line-height:1}
.verd2 span{font-size:26px;font-weight:700;letter-spacing:.16em;text-transform:uppercase;opacity:.85}
.lbl2{font-size:24px;font-weight:800;letter-spacing:.2em;text-transform:uppercase;color:${G};margin-top:30px}
.why2{font-size:36px;line-height:1.28;font-weight:600;margin-top:10px}
.lei2{background:#fff;border-left:12px solid ${G};padding:22px 28px;margin-top:10px;font-family:'Liberation Serif',serif;font-size:33px;line-height:1.28}
.lei2 s{color:#8a9a91;text-decoration-thickness:3px}
.mac2{background:${INK};color:#fff;padding:20px 28px;margin-top:10px;font-size:32px;line-height:1.3}
.mac2 b{color:${GL}}
.cart{display:flex;gap:16px;margin-top:44px}
.cart div{flex:1;aspect-ratio:1;border:5px solid ${GL};border-radius:20px;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:92px;color:#fff}
.cart div.f{background:${G};border-color:${G}}
.cart2{display:flex;gap:16px;margin-top:40px} .cart2 div{flex:1;text-align:center;font-weight:700;font-size:28px;color:#8fa89b}
.cart2 + .x{height:0}
.tier2{display:flex;gap:20px;align-items:center;font-size:36px;margin-top:18px;line-height:1.25}
.tier2 b{flex:0 0 150px;background:#12221b;border:2px solid #1f6b45;padding:12px 0;text-align:center;font-size:40px;color:${GL}}
`;

const prog = (i, done) => `<div class="prog">${[1, 2, 3, 4, 5].map((k) => `<i class="${k < i || (done && k === i) ? 'done' : ''}"></i>`).join('')}<em>Quiz · Lei 8.112</em></div>`;
const H = (s, size) => `style="font-family:Inter,sans-serif;font-weight:800;text-transform:uppercase;line-height:.98;font-size:${size}px"`;

const slides = [
  { theme: 'cover2', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Quiz · Lei 8.112/90</div>
    <h2 ${H('', 118)} style="margin-top:30px;font-family:Inter,sans-serif;font-weight:800;text-transform:uppercase;line-height:.95;font-size:118px;letter-spacing:-.03em">Você passa nesse quiz?</h2>
    <div class="cart">${[1, 2, 3, 4, 5].map(() => '<div></div>').join('')}</div>
    <div style="font-size:36px;color:#8fa89b;margin-top:34px;line-height:1.3;font-weight:500">5 itens, certo ou errado. Marque o seu palpite e deslize para ver a correção comentada.</div></div>` },
];
itens.forEach((it) => {
  slides.push({ theme: 'qd', html: `<div class="ghost">${it.n}</div><div class="wrap qt">${prog(it.n, false)}
    <div class="stmt2">${it.txt}</div>
    <div class="btns2"><div class="c"><b>C</b>Certo</div><div class="e"><b>E</b>Errado</div></div></div>` });
  slides.push({ theme: 'qa', html: `<div class="wrap qt">${prog(it.n, true)}
    <div class="verd2 ${it.ok.toLowerCase()}"><b>${it.ok === 'C' ? '✓ Certo' : '✗ Errado'}</b><span>Item ${it.n}</span></div>
    <div class="lbl2">Por quê</div><div class="why2">${it.why}</div>
    <div class="lbl2">Na lei</div><div class="lei2">${it.lei}</div>
    <div class="lbl2">Macete</div><div class="mac2">${it.macete}</div></div>` });
});
slides.push({ theme: 'cover2', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Placar</div>
  <h2 style="font-family:Inter,sans-serif;font-weight:800;text-transform:uppercase;line-height:.98;font-size:80px;margin-top:22px">Seu gabarito:</h2>
  <div class="cart">${itens.map((it) => `<div class="f">${it.ok}</div>`).join('')}</div>
  <div class="cart2">${[1, 2, 3, 4, 5].map((n) => `<div>${n}</div>`).join('')}</div>
  <div class="tier2" style="margin-top:34px"><b>5</b><span>Mandou muito. Hora de outra lei.</span></div>
  <div class="tier2"><b>3–4</b><span>Quase lá. Revise os erros.</span></div>
  <div class="tier2"><b>0–2</b><span>Volte à lei seca e refaça.</span></div></div>` });
slides.push({ theme: 'cover2', last: true, html: `<div class="sec">§</div><div class="wrap"><div class="tag" style="color:${GL}">§ Fechando</div>
  <h2 style="font-family:Inter,sans-serif;font-weight:800;text-transform:uppercase;line-height:.98;font-size:84px;margin-top:22px">Quanto você fez?</h2>
  <div class="body">Comente sua nota de <b style="color:${GL}">0 a 5</b> e marque um amigo que estuda para concurso.</div>
  <div style="background:${G};padding:28px 34px;margin-top:30px;font-size:36px;font-weight:700;line-height:1.3">Salve para refazer antes da prova<div style="font-size:28px;font-weight:500;color:#e3f7ea;margin-top:8px">Lei 8.112/90 conferida no Planalto em 15/12/2026 · @estudaleges</div></div></div>` });
render(slides, __dirname, extra);
