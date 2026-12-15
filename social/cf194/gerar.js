// ARTIGO DO DIA · CF art. 194 (Seguridade Social). Texto conferido no Planalto em 15/12/2026.
// Redações vigentes: art. 194, par. único (EC 20/98 e EC 103/2019); art. 201 (EC 103/2019).
const { render } = require('../marca');
const { tripe, quadri, financia, disc } = require('../ilustracoes');

const extra = `
body.mint{background:#e9f5ee}
body.ok{background:#17a34a;color:#fff}
.mint .foot{border-color:#c9e3d3} .ok .foot{border-color:rgba(255,255,255,.4)}
.mint .foot .nx{color:#17a34a} .ok .foot .nx{color:#fff} .ok .tag{color:#d6f5e1}
.lei{font-family:'Liberation Serif',serif;font-size:56px;line-height:1.42}
mark{background:rgba(52,211,153,.32);color:inherit;padding:0 6px;border-radius:6px}
.ill{margin-top:34px;display:flex;justify-content:center} .ill svg{width:100%;height:auto}
.rows{margin-top:28px}
.row{display:flex;align-items:center;gap:26px;background:#fff;border:2px solid #17a34a;border-radius:26px;padding:22px 28px;margin-top:18px}
.row svg{flex:0 0 118px;width:118px;height:118px}
.row h3{font-family:'Liberation Serif',serif;font-weight:400;font-size:50px;line-height:1;color:#17a34a}
.row p{font-size:31px;line-height:1.3;margin-top:8px}
.obj{display:flex;gap:22px;align-items:flex-start;margin-top:20px;font-size:35px;line-height:1.3}
.obj .n{flex:0 0 92px;height:92px;border-radius:22px;background:#17a34a;color:#fff;font-family:'Liberation Serif',serif;font-size:42px;display:flex;align-items:center;justify-content:center}
.obj b{color:#17a34a;font-weight:700}
.opt{display:flex;align-items:center;gap:26px;background:#fff;border:2px solid #17a34a;border-radius:26px;padding:20px 28px;margin-top:18px}
.opt .l{flex:0 0 84px;height:84px;border-radius:22px;background:#17a34a;color:#fff;font-family:'Liberation Serif',serif;font-size:56px;display:flex;align-items:center;justify-content:center}
.opt svg{flex:0 0 84px;width:84px;height:84px} .opt span{font-size:42px;font-weight:600}
.fonte{margin-top:24px;font-size:30px;color:#5f6f66} .fonte b{color:#14231c} .dark .fonte{color:#8fa89b} .dark .fonte b{color:#eaf3ee}
.mini{width:118px;height:118px}
`;
const mini = (n) => `<svg viewBox="-70 -70 140 140" width="118" height="118">${disc(n, 0, 0, 62, '#d9efe1')}</svg>`;
const mini84 = (n) => `<svg viewBox="-70 -70 140 140">${disc(n, 0, 0, 62, '#d9efe1')}</svg>`;
const src = (t) => `<div class="fonte">§ <b>${t}</b></div>`;

const slides = [
 { theme: 'dark', html: `<div class="sec">§</div><div class="wrap"><div class="tag">§ Artigo do dia · Constituição Federal</div>
  <h1 style="font-size:150px;margin-top:24px">Art. 194</h1>
  <div class="sub" style="margin-top:8px">Seguridade Social: o tripé da Constituição.</div>
  <div class="ill" style="margin-top:20px"><div style="width:760px">${tripe()}</div></div></div>` },
 { theme: 'dark', html: `<div class="wrap"><div class="tag">§ Artigo do dia · CF, art. 194, caput</div>
  <div class="lei" style="margin-top:40px">A seguridade social compreende um <mark>conjunto integrado</mark> de ações de iniciativa dos <mark>Poderes Públicos e da sociedade</mark>, destinadas a assegurar os direitos relativos à <mark>saúde</mark>, à <mark>previdência</mark> e à <mark>assistência social</mark>.</div></div>` },
 { theme: 'light', html: `<div class="wrap"><div class="tag">§ Os 3 pilares</div><h2>Quem tem direito a quê?</h2>
  <div class="rows">
   <div class="row">${mini('saude')}<div><h3>Saúde</h3><p>Direito de <b>todos</b> e dever do Estado (art. 196).</p></div></div>
   <div class="row">${mini('previdencia')}<div><h3>Previdência</h3><p>Caráter <b>contributivo</b> e filiação obrigatória (art. 201).</p></div></div>
   <div class="row">${mini('assistencia')}<div><h3>Assistência</h3><p>A quem necessitar, <b>independentemente de contribuição</b> (art. 203).</p></div></div>
  </div></div>` },
 { theme: 'mint', html: `<div class="wrap"><div class="tag">§ Parágrafo único · Objetivos 1 de 2</div><h2 style="font-size:70px">Compete ao Poder Público organizar a seguridade com base em:</h2>
  <div class="obj"><div class="n">I</div><div><b>Universalidade</b> da cobertura e do atendimento</div></div>
  <div class="obj"><div class="n">II</div><div><b>Uniformidade e equivalência</b> dos benefícios e serviços às populações urbanas e rurais</div></div>
  <div class="obj"><div class="n">III</div><div><b>Seletividade e distributividade</b> na prestação dos benefícios e serviços</div></div>
  <div class="obj"><div class="n">IV</div><div><b>Irredutibilidade</b> do valor dos benefícios</div></div></div>` },
 { theme: 'mint', html: `<div class="wrap"><div class="tag">§ Parágrafo único · Objetivos 2 de 2</div><h2 style="font-size:70px">E mais três objetivos:</h2>
  <div class="obj"><div class="n">V</div><div><b>Equidade</b> na forma de participação no custeio</div></div>
  <div class="obj"><div class="n">VI</div><div><b>Diversidade da base de financiamento</b>, [...] preservado o caráter contributivo da previdência social</div></div>
  <div class="obj"><div class="n">VII</div><div><b>Caráter democrático e descentralizado</b> da administração, mediante <b>gestão quadripartite</b></div></div>
  ${src('CF, art. 194, parágrafo único, I a VII')}</div>` },
 { theme: 'light', html: `<div class="wrap"><div class="tag">§ Inciso VII · Atenção</div><h2>Gestão quadripartite: quem participa?</h2>
  <div class="ill" style="margin-top:20px"><div style="width:700px">${quadri()}</div></div>
  <div class="body" style="font-size:34px;margin-top:20px">Nos órgãos colegiados. Se a questão disser <b>“tripartite”</b>, <span class="warn">está errada</span>.</div></div>` },
 { theme: 'dark', html: `<div class="wrap"><div class="tag">§ Art. 195 · Quem paga a conta?</div><h2 style="font-size:70px">Financiada por toda a sociedade, de forma direta e indireta.</h2>
  <div class="ill" style="margin-top:20px"><div style="width:800px">${financia()}</div></div></div>` },
 { theme: 'light', html: `<div class="wrap"><div class="tag">§ Teste rápido</div><h2 style="font-size:72px">Qual pilar tem caráter contributivo?</h2>
  <div class="opt"><div class="l">A</div>${mini84('saude')}<span>Saúde</span></div>
  <div class="opt"><div class="l">B</div>${mini84('previdencia')}<span>Previdência</span></div>
  <div class="opt"><div class="l">C</div>${mini84('assistencia')}<span>Assistência</span></div>
  <div class="sub" style="margin-top:28px;font-size:34px">Comente <b style="color:#17a34a">A</b>, <b style="color:#17a34a">B</b> ou <b style="color:#17a34a">C</b> antes de ver a resposta.</div></div>` },
 { theme: 'ok', html: `<div class="wrap"><div class="tag">Resposta</div>
  <div class="big" style="font-size:150px">B. Previdência.</div>
  <div class="body" style="font-size:38px"><b style="color:#fff;text-decoration:underline">Previdência</b>: caráter contributivo e filiação obrigatória (art. 201).<br><br>Saúde é direito de todos (art. 196). Assistência independe de contribuição (art. 203).</div>
  <div class="fonte" style="color:#d6f5e1">§ <b style="color:#fff">CF, arts. 196, 201 e 203</b></div></div>` },
 { theme: 'dark', last: true, html: `<div class="sec">§</div><div class="wrap"><div class="tag">§ Fechando</div>
  <h2>Marque quem estuda para o INSS.</h2>
  <div class="body">Salve este post para revisar antes da prova.</div>
  <div class="card fill">Siga para ver um artigo explicado por vez<small>Texto conferido no consolidado do Planalto em 15/12/2026 · @estudaleges</small></div></div>` },
];
render(slides, __dirname, extra);
