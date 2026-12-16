// Série PEGADINHAS · Lei 8.213/91. Redações vigentes conferidas no texto consolidado do Planalto (16/12/2026).
const { render } = require('../marca');
const trap = (t) => `<div class="trap"><span class="lbl">✗ Você pensa</span>${t}</div>`;
const law = (t) => `<div class="law"><span class="lbl">✓ A lei diz</span>${t}</div>`;
const fonte = (t) => `<div class="fonte">§ <b>${t}</b></div>`;
const peg = (n, titulo, t, l, f) => ({ theme: 'warm', html: `<div class="hazard"></div><div class="wrap"><div class="tag">⚠ Pegadinha ${n} de 6</div><h2>${titulo}</h2>${trap(t)}${law(l)}${fonte(f)}</div>` });

const slides = [
 { theme: 'dark', html: `<div class="hazard"></div><div class="sec">§</div><div class="wrap"><div class="tag">⚠ Série Pegadinhas · Lei 8.213/91</div>
  <h1><span style="color:#f97316">6</span> pegadinhas da Lei 8.213</h1>
  <div class="sub">Lei de Benefícios da Previdência Social (RGPS): carência, qualidade de segurado e prazos.</div>
  <div class="sub" style="color:#f97316;font-weight:600">Deslize e teste o que você sabe →</div></div>` },
 peg(1, 'Período de graça: sempre 12 meses?',
   'Parou de contribuir? São 12 meses de qualidade de segurado, para todos.',
   '<b>12 meses</b> após cessar as contribuições (inciso II). Vai a <b>24</b> com mais de 120 contribuições sem interrupção, e ganha <b>+12</b> se desempregado comprovado. Facultativo: <b>6 meses</b>.',
   'Lei 8.213/91, art. 15, II, VI e §§ 1º e 2º'),
 { theme: 'warm', html: `<div class="hazard"></div><div class="wrap wide"><div class="tag">⚠ Pegadinha 2 de 6</div><h2>Carência: 12 ou 180?</h2>
  <div class="cols">
   <div class="col"><h3>Incapacidade</h3><div class="art">art. 25, I</div><ul><li>Auxílio-doença</li><li>Aposentadoria por invalidez</li><li><b>12</b> contribuições</li></ul></div>
   <div class="col"><h3>Aposentadorias</h3><div class="art">art. 25, II</div><ul><li>Idade</li><li>Tempo de serviço</li><li>Especial</li><li><b>180</b> contribuições</li></ul></div>
  </div><div class="fonte" style="margin-top:20px">A lei ainda usa os nomes "auxílio-doença" e "aposentadoria por invalidez".</div>${fonte('Lei 8.213/91, art. 25, I e II')}</div>` },
 peg(3, 'Aposentado que volta a trabalhar',
   'Quem se aposenta e continua trabalhando tem direito a todos os benefícios pela nova atividade.',
   'Não faz jus a prestação alguma por essa atividade, <b>exceto salário-família e reabilitação profissional</b>, quando empregado.',
   'Lei 8.213/91, art. 18, § 2º'),
 peg(4, 'Salário-maternidade: 10 contribuições?',
   'Toda segurada precisa de 10 contribuições mensais.',
   '<b>Empregada, avulsa e doméstica:</b> sem carência.<br><b>Contribuinte individual, segurada especial e facultativa:</b> 10 contribuições.',
   'Lei 8.213/91, art. 26, VI e art. 25, III'),
 peg(5, 'Auxílio-reclusão tem carência?',
   'Auxílio-reclusão não exige carência, como a pensão por morte.',
   '<b>Auxílio-reclusão:</b> 24 contribuições mensais.<br><b>Sem carência:</b> pensão por morte, salário-família e auxílio-acidente.',
   'Lei 8.213/91, art. 25, IV e art. 26, I'),
 peg(6, 'Decadência × prescrição',
   'Tudo no INSS prescreve em 5 anos.',
   '<b>Decadência de 10 anos</b> para revisar o ato de concessão (caput). <b>Prescrição de 5 anos</b> para cobrar prestações vencidas (parágrafo único).',
   'Lei 8.213/91, art. 103, caput e p. único'),
 { theme: 'light', html: `<div class="wrap"><div class="tag">§ Teste rápido · Certo ou errado?</div>
  <div class="qcard">O segurado facultativo mantém a qualidade de segurado por até 12 meses após a cessação das contribuições.</div>
  <div class="btns"><div class="btn c"><i>C</i>Certo</div><div class="btn e"><i>E</i>Errado</div></div>
  <div class="sub" style="margin-top:28px;font-size:34px">Comente <b style="color:#17a34a">C</b> ou <b style="color:#d92d20">E</b> antes de ver o gabarito.</div></div>` },
 { theme: 'alert', html: `<div class="wrap"><div class="tag">Gabarito</div>
  <div class="big">Errado.</div>
  <div class="body" style="font-size:42px">O facultativo mantém a qualidade por até <b style="color:#fff;text-decoration:underline">6 meses</b>.<br><br>Os 12 meses são a regra do inciso II, para quem deixa de exercer atividade remunerada.</div>
  <div class="fonte" style="color:#ffd9d4">§ <b style="color:#fff">Lei 8.213/91, art. 15, II e VI</b></div></div>` },
 { theme: 'dark', last: true, html: `<div class="sec">§</div><div class="wrap"><div class="tag">§ Fechando</div>
  <h2>Quer o quiz da Lei 8.213?</h2>
  <div class="body">Comente <b>QUERO</b> e eu publico as próximas questões.</div>
  <div class="card fill">Salve este post para revisar<small>Texto conferido no consolidado do Planalto em 16/12/2026</small></div></div>` },
];
render(slides, __dirname);
