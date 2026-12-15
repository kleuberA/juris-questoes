// Série PEGADINHAS · Lei 8.112/90. Redações conferidas no texto consolidado do Planalto (15/12/2026).
const { render } = require('../marca');
const trap = (t) => `<div class="trap"><span class="lbl">✗ Você pensa</span>${t}</div>`;
const law = (t) => `<div class="law"><span class="lbl">✓ A lei diz</span>${t}</div>`;
const fonte = (t) => `<div class="fonte">§ <b>${t}</b></div>`;
const peg = (n, titulo, t, l, f) => ({ theme: 'warm', html: `<div class="hazard"></div><div class="wrap"><div class="tag">⚠ Pegadinha ${n} de 6</div><h2>${titulo}</h2>${trap(t)}${law(l)}${fonte(f)}</div>` });

const slides = [
 { theme: 'dark', html: `<div class="hazard"></div><div class="sec">§</div><div class="wrap"><div class="tag">⚠ Série Pegadinhas · Lei 8.112/90</div>
  <h1><span style="color:#f97316">6</span> pegadinhas da Lei 8.112</h1>
  <div class="sub">Servidores federais. Para quem estuda tribunais, INSS e carreiras administrativas.</div>
  <div class="sub" style="color:#f97316;font-weight:600">Deslize e teste o que você sabe →</div></div>` },
 peg(1, 'Posse e exercício: 30 ou 15?',
   'Os dois prazos são de 30 dias.',
   '<b>Posse:</b> 30 dias da publicação do ato de provimento.<br><b>Exercício:</b> 15 dias da posse. Sem exercício no prazo, é exonerado.',
   'Lei 8.112/90, arts. 13, §1º e 15, §§1º e 2º'),
 peg(2, 'Estágio probatório: 24 meses ou 3 anos?',
   'Estágio probatório e estabilidade têm o mesmo prazo.',
   'A lei fixa <b>24 meses</b> de estágio (art. 20). Já a Constituição exige <b>3 anos de efetivo exercício</b> para a estabilidade (art. 41).',
   'Lei 8.112/90, art. 20 · CF, art. 41 · veja se a questão pede a lei seca ou a CF'),
 { theme: 'warm', html: `<div class="hazard"></div><div class="wrap wide"><div class="tag">⚠ Pegadinha 3 de 6</div><h2>Licença: com ou sem remuneração?</h2>
  <div class="cols">
   <div class="col"><h3>Assuntos particulares</h3><div class="art">art. 91</div><ul><li><b>Sem</b> remuneração</li><li>Até 3 anos</li><li>A critério da Administração</li><li>Não vale no estágio probatório</li></ul></div>
   <div class="col"><h3>Capacitação</h3><div class="art">art. 87</div><ul><li><b>Com</b> remuneração</li><li>Até 3 meses</li><li>A cada 5 anos de exercício</li><li>No interesse da Administração</li></ul></div>
  </div>${fonte('Lei 8.112/90, arts. 87 e 91')}</div>` },
 peg(4, 'Prescrição: 5 anos, 2 anos ou 180 dias?',
   'Toda infração disciplinar prescreve em 5 anos.',
   '<b>5 anos:</b> demissão, cassação e destituição de cargo em comissão.<br><b>2 anos:</b> suspensão.<br><b>180 dias:</b> advertência.',
   'Lei 8.112/90, art. 142 · conta da data em que o fato se tornou conhecido (§1º)'),
 peg(5, 'Sindicância × processo disciplinar',
   'Os dois têm o mesmo prazo de conclusão.',
   '<b>Sindicância:</b> 30 dias, prorrogável por igual período.<br><b>Processo disciplinar:</b> 60 dias, prorrogável por igual prazo.',
   'Lei 8.112/90, arts. 145, parágrafo único e 152'),
 peg(6, 'Suspensão: até quantos dias?',
   'Se a falta for grave, a suspensão pode passar de 90 dias.',
   'A suspensão <b>não pode exceder 90 dias</b> (art. 130). Havendo conveniência para o serviço, pode ser convertida em <b>multa de 50% por dia</b> de vencimento.',
   'Lei 8.112/90, art. 130 e §2º'),
 { theme: 'light', html: `<div class="wrap"><div class="tag">§ Teste rápido · Certo ou errado?</div>
  <div class="qcard">O servidor empossado tem 30 dias, contados da posse, para entrar em exercício.</div>
  <div class="btns"><div class="btn c"><i>C</i>Certo</div><div class="btn e"><i>E</i>Errado</div></div>
  <div class="sub" style="margin-top:28px;font-size:34px">Comente <b style="color:#17a34a">C</b> ou <b style="color:#d92d20">E</b> antes de ver o gabarito.</div></div>` },
 { theme: 'alert', html: `<div class="wrap"><div class="tag">Gabarito</div>
  <div class="big">Errado.</div>
  <div class="body" style="font-size:42px">Exercício: <b style="color:#fff;text-decoration:underline">15 dias</b> contados da posse.<br><br>Os 30 dias são o prazo da <b style="color:#fff;text-decoration:underline">posse</b>, contados da publicação do ato.</div>
  <div class="fonte" style="color:#ffd9d4">§ <b style="color:#fff">Lei 8.112/90, arts. 13, §1º e 15, §1º</b></div></div>` },
 { theme: 'dark', last: true, html: `<div class="sec">§</div><div class="wrap"><div class="tag">§ Fechando</div>
  <h2>Quer o quiz completo da Lei 8.112?</h2>
  <div class="body">Comente <b>QUERO</b> e eu publico as próximas questões.</div>
  <div class="card fill">Salve este post para revisar<small>Texto conferido no consolidado do Planalto em 15/12/2026</small></div></div>` },
];
render(slides, __dirname);
