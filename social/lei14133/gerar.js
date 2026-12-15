// MACETE · Lei 14.133/2021 (fases da licitação e modalidades). Conferido no Planalto em 15/12/2026.
// Identidade da série MACETE: letras como TECLAS (keycaps) que formam a palavra/sigla do macete.
const { render } = require('../marca');
const G = '#17a34a', GL = '#34d399', INK = '#14231c', DK = '#0c1612';

const extra = `
body.mac{background:#f7f9f7;color:${INK}}
body.macd{background:${DK};color:#fff}
.macd .foot .nx{color:${GL}}
.key{display:inline-flex;align-items:center;justify-content:center;width:100px;height:112px;border-radius:22px;background:${G};color:#fff;font-weight:800;font-size:66px;box-shadow:0 10px 0 #0d6b30;flex:0 0 auto}
.key.o{background:#fff;color:${G};border:3px solid ${G};box-shadow:0 10px 0 #b8dcc6}
.key.k{background:${INK};box-shadow:0 10px 0 #000}
.keys{display:flex;gap:11px;margin-top:46px}
.keys .key{width:102px}
.keys.sm{gap:9px;margin-top:30px} .keys.sm .key{width:92px;height:100px;font-size:58px}
.big2{font-weight:800;letter-spacing:-.03em;line-height:.96;text-transform:uppercase}
.vrow{display:flex;align-items:center;gap:26px;margin-top:20px}
.vrow .key{width:86px;height:94px;font-size:54px;border-radius:18px;box-shadow:0 8px 0 #0d6b30}
.vrow .key.o{box-shadow:0 8px 0 #b8dcc6}
.vrow>div>b{font-size:46px;font-weight:800;letter-spacing:-.01em;display:block;line-height:1.05}
.vrow>div>span{font-size:30px;color:#5f6f66;display:block;margin-top:4px}
.mrow{display:flex;align-items:flex-start;gap:24px;margin-top:22px}
.mrow .key{width:86px;height:94px;font-size:54px;border-radius:18px;box-shadow:0 8px 0 #0d6b30;margin-top:4px}
.mrow .key.o{box-shadow:0 8px 0 #b8dcc6}
.mrow>div>b{font-size:42px;font-weight:800;display:block;line-height:1.05}
.mrow>div>span{font-size:31px;line-height:1.25;color:#33433a;display:block;margin-top:6px}
.note{background:${INK};color:#fff;padding:24px 30px;margin-top:30px;font-size:34px;line-height:1.3}
.note b{color:${GL}}
.lbl{font-size:24px;font-weight:800;letter-spacing:.2em;text-transform:uppercase;color:${G}}
.strike{font-weight:800;font-size:76px;text-transform:uppercase;line-height:1.05;letter-spacing:-.02em;color:#8a9a91;text-decoration:line-through;text-decoration-thickness:8px;text-decoration-color:${INK}}
.qt{font-size:54px;font-weight:700;line-height:1.24;letter-spacing:-.015em;margin-top:36px}
.legp{display:flex;gap:16px;margin-top:34px}
.legp span{flex:1;text-align:center;padding:18px 12px;font-weight:800;font-size:34px}
.fonte{margin-top:22px;font-size:28px;color:#5f6f66} .fonte b{color:${INK}} .macd .fonte{color:#8fa89b} .macd .fonte b{color:#eaf3ee}
.lei{background:#fff;border-left:12px solid ${G};padding:22px 28px;margin-top:20px;font-family:'Liberation Serif',serif;font-size:34px;line-height:1.3}
`;

const key = (l, o) => `<span class="key ${o ? 'o' : ''}">${l}</span>`;
const fases = [
  ['P', 'Prepare', 'fase preparatória'],
  ['D', 'Divulgue', 'divulgação do edital'],
  ['A', 'Apresente', 'propostas e lances'],
  ['J', 'Julgue', 'julgamento'],
  ['H', 'Habilite', 'habilitação'],
  ['R', 'Recorra', 'fase recursal'],
  ['H', 'Homologue', 'homologação'],
];

const slides = [
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Macete Estuda Leges · art. 17</div>
  <div class="keys">${'PDAJHRH'.split('').map((l, i) => key(l, i % 2)).join('')}</div>
  <h1 class="big2" style="font-family:Inter,sans-serif;font-size:96px;margin-top:50px">Fases da licitação</h1>
  <div class="sub">Macete criado por nós: a ordem da lei em 7 verbos.</div>
  <div class="cta" style="color:${G};font-weight:700;font-size:38px;margin-top:34px">Deslize e grave →</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ O macete · em sequência</div>
  <h2 class="big2" style="font-family:Inter,sans-serif;font-size:62px;margin-top:18px">Prepare, divulgue, apresente, julgue...</h2>
  ${fases.map((f, i) => `<div class="vrow">${key(f[0], i % 2)}<div><b>${f[1]}</b><span>${f[2]}</span></div></div>`).join('')}</div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Pegadinha · art. 17, § 1º</div>
  <h2 class="big2" style="font-family:Inter,sans-serif;font-size:70px;margin-top:20px">A ordem pode mudar?</h2>
  <div class="lbl" style="margin-top:34px">Regra</div>
  <div class="keys sm" style="margin-top:12px">${'PDAJHRH'.split('').map((l, i) => key(l, i % 2)).join('')}</div>
  <div class="lbl" style="margin-top:34px">Com habilitação antecipada</div>
  <div class="keys sm" style="margin-top:12px">${[['P', 0], ['D', 1], ['H', 'k'], ['A', 1], ['J', 0], ['R', 1], ['H', 0]].map((x) => `<span class="key ${x[1] === 'k' ? 'k' : x[1] ? 'o' : ''}">${x[0]}</span>`).join('')}</div>
  <div class="note">Só a <b>habilitação</b> pode vir antes de propostas e julgamento, e só com <b>ato motivado</b> e <b>previsão no edital</b>.</div>
  <div class="fonte">§ <b>Lei 14.133/2021, art. 17, § 1º</b></div></div>` },
 { theme: 'macd', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Bônus · art. 28</div>
  <div class="keys">${'PCCLD'.split('').map((l, i) => key(l, i % 2)).join('')}</div>
  <h1 class="big2" style="font-family:Inter,sans-serif;font-size:100px;margin-top:50px">5 modalidades</h1>
  <div class="sub" style="color:#8fa89b">Cada uma serve para um tipo de compra.</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Qual usar? · art. 6º</div>
  <div class="mrow">${key('P')}<div><b>Pregão</b><span>bens e serviços <b style="color:${G}">comuns</b></span></div></div>
  <div class="mrow">${key('C', 1)}<div><b>Concorrência</b><span>bens e serviços <b style="color:${G}">especiais</b>; obras e serviços de engenharia</span></div></div>
  <div class="mrow">${key('C')}<div><b>Concurso</b><span>trabalho técnico, científico ou artístico</span></div></div>
  <div class="mrow">${key('L', 1)}<div><b>Leilão</b><span>vender bens: vence o maior lance</span></div></div>
  <div class="mrow">${key('D')}<div><b>Diálogo competitivo</b><span>a Administração dialoga com licitantes para achar a solução</span></div></div>
  <div class="note" style="margin-top:26px;font-size:33px">Pregão = <b>comum</b>. Concorrência = <b>especial e obras</b>.</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Pegadinha · modalidades</div>
  <div class="strike" style="margin-top:30px">Convite</div><div class="strike" style="margin-top:10px">Tomada de preços</div>
  <div class="body" style="font-size:36px;margin-top:30px">Eram modalidades da Lei 8.666/93. A Lei 14.133 lista só <b style="color:${G}">5</b> e <b style="color:${G}">veda criar outras ou combiná-las</b> (art. 28, § 2º).</div>
  <div class="note" style="font-size:31px">Lei 8.666, Lei 10.520 e arts. 1º a 47-A da Lei 12.462 foram revogadas em <b>30/12/2023</b> (art. 193, II).</div></div>` },
 { theme: 'macd', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Teste rápido</div>
  <div class="qt">Certo ou errado? Na regra geral da Lei 14.133, a fase de habilitação vem antes do julgamento das propostas.</div>
  <div class="legp"><span style="background:${G}">C · Certo</span><span style="border:4px solid #fff">E · Errado</span></div>
  <div class="sub" style="margin-top:28px;font-size:34px;color:#8fa89b">Comente C ou E. A resposta está no próximo slide.</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Resposta</div>
  <h2 class="big2" style="font-family:Inter,sans-serif;font-size:110px;margin-top:20px">✗ Errado.</h2>
  <div class="body" style="font-size:38px">Na regra, o <b style="color:${G}">julgamento (IV)</b> vem antes da <b style="color:${G}">habilitação (V)</b>. Só com ato motivado e previsão no edital a habilitação pode antecipar.</div>
  <div class="lei">Art. 17. O processo de licitação observará as seguintes fases, em sequência: [...] IV - de julgamento; V - de habilitação; [...]</div>
  <div class="fonte">§ <b>Lei 14.133/2021, art. 17, caput e § 1º</b></div></div>` },
 { theme: 'macd', last: true, html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Fechando</div>
  <h2 class="big2" style="font-family:Inter,sans-serif;font-size:80px;margin-top:20px">Salve o macete.</h2>
  <div class="body">Você usa outro macete para as fases? Conta nos comentários.</div>
  <div style="background:${G};padding:28px 34px;margin-top:30px;font-size:36px;font-weight:700;line-height:1.3">Siga @estudaleges<div style="font-size:28px;font-weight:500;color:#e3f7ea;margin-top:8px">Lei 14.133/2021 conferida no Planalto em 15/12/2026</div></div></div>` },
];
render(slides, __dirname, extra);
