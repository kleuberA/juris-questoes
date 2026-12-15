// COMPARATIVO · Lei 9.784/99, arts. 53 a 55 (anulação × revogação). Texto conferido no Planalto em 15/12/2026.
// Estilo livre: só paleta e logo da marca são fixas. Display em Inter 800, cantos retos, tabela e linha do tempo.
const { render } = require('../marca');
const G = '#17a34a', GL = '#34d399', INK = '#14231c', DK = '#0c1612';

const extra = `
body{font-family:Inter,sans-serif}
.X,h2.X{font-family:Inter,sans-serif;font-weight:800;text-transform:uppercase;letter-spacing:-.02em;line-height:.95}
/* capa dividida */
body.cover{background:${G};color:${INK}}
.cover .foot{border-color:rgba(20,35,28,.3)} .cover .foot .nx{color:${INK}}
.ct{position:absolute;left:0;right:0;top:0;height:675px;background:${DK};color:#fff}
.cv{position:absolute;left:100px;right:100px}
.vsb{position:absolute;left:455px;top:590px;width:170px;height:170px;border-radius:50%;background:#fff;border:10px solid ${G};color:${INK};display:flex;align-items:center;justify-content:center;font-weight:800;font-size:68px;z-index:3}
.k{font-size:34px;font-weight:600}
/* cola (tabela) */
.cola{margin-top:26px;width:100%;border-collapse:collapse;font-size:30px;line-height:1.22}
.cola th{padding:20px 16px;font-size:32px;font-weight:800;text-transform:uppercase;letter-spacing:.02em;text-align:left}
.cola th.a{background:${DK};color:#fff} .cola th.r{background:${G};color:#fff}
.cola td{padding:20px 16px;border-bottom:2px solid #d5e0d9;vertical-align:top}
.cola td.h{font-weight:800;text-transform:uppercase;font-size:25px;letter-spacing:.08em;color:#5f6f66;width:150px}
.cola td.a{background:#eef3f0} .cola td.r{background:#e3f6ea}
.nota{margin-top:22px;font-size:27px;color:#5f6f66;line-height:1.35}
/* dever x poder */
.huge{font-size:230px;line-height:.9;font-weight:800;letter-spacing:-.04em}
.outl{color:transparent;-webkit-text-stroke:4px #fff}
.cap{font-size:40px;line-height:1.25;margin-top:6px}
.cap b{color:${GL}}
/* linha do tempo / fluxo / casos */
.chk{display:flex;align-items:center;gap:26px;font-size:42px;font-weight:700;margin-top:26px;line-height:1.2}
.chk i{flex:0 0 84px;height:84px;background:#fff;color:${G};font-style:normal;font-size:56px;display:flex;align-items:center;justify-content:center}
.res{background:${DK};color:#fff;padding:34px 36px;margin-top:40px;font-size:40px;line-height:1.25;font-weight:700}
.res small{display:block;color:${GL};font-size:28px;font-weight:600;margin-top:10px;letter-spacing:.04em}
.caso{display:flex;gap:24px;align-items:flex-start;background:#fff;border-left:14px solid ${G};padding:26px 28px;margin-top:20px;font-size:36px;line-height:1.28}
.caso .n{flex:0 0 76px;height:76px;background:${DK};color:#fff;font-weight:800;font-size:44px;display:flex;align-items:center;justify-content:center}
.leg{display:flex;gap:14px;margin-top:26px;font-size:30px;font-weight:700}
.leg span{flex:1;padding:16px 14px;text-align:center;color:#fff}
.gab{display:flex;gap:24px;align-items:center;margin-top:22px;font-size:36px;line-height:1.25;color:#fff}
.gab .n{flex:0 0 100px;height:100px;background:#fff;color:${G};font-weight:800;font-size:60px;display:flex;align-items:center;justify-content:center}
.gab small{display:block;font-size:29px;font-weight:500;opacity:.9;margin-top:4px}
body.gr{background:${G};color:#fff} .gr .tag{color:#d6f5e1} .gr .foot{border-color:rgba(255,255,255,.4)} .gr .foot .nx{color:#fff}
.fonte{margin-top:24px;font-size:28px;color:#5f6f66} .fonte b{color:${INK}}
.dark .fonte{color:#8fa89b} .dark .fonte b{color:#eaf3ee}
`;

const timeline = `
<svg viewBox="0 0 880 330" xmlns="http://www.w3.org/2000/svg" font-family="Inter, sans-serif">
  <rect x="40" y="130" width="750" height="26" fill="${G}"/>
  ${[0, 1, 2, 3, 4, 5].map((i) => `<rect x="${40 + i * 150 - 2}" y="118" width="4" height="50" fill="${INK}"/><text x="${40 + i * 150}" y="205" text-anchor="middle" font-size="30" font-weight="700" fill="${INK}">${i === 0 ? 'ato' : i + (i === 1 ? ' ano' : ' anos')}</text>`).join('')}
  <circle cx="40" cy="143" r="26" fill="${INK}"/><text x="40" y="95" font-size="30" font-weight="800" fill="${INK}" text-anchor="start">PRATICADO</text>
  <rect x="790" y="100" width="82" height="86" fill="${INK}"/><text x="831" y="158" font-size="52" font-weight="800" fill="#fff" text-anchor="middle">✕</text>
  <text x="872" y="80" font-size="30" font-weight="800" fill="${INK}" text-anchor="end">DECAI</text>
  <text x="440" y="285" font-size="31" font-weight="600" fill="#5f6f66" text-anchor="middle">anular ato favorável ao destinatário</text>
</svg>`;

const slides = [
 { theme: 'cover', html: `<div class="ct"></div>
  <div class="cv" style="top:105px"><div class="k" style="color:${GL};letter-spacing:.14em;text-transform:uppercase;font-size:26px">§ Lei 9.784/99 · art. 53</div></div>
  <div class="cv X" style="top:300px;font-size:132px;color:#fff">Anulação</div>
  <div class="cv k" style="top:455px;color:#c8d6ce">o ato tem <b style="color:#fff">vício de legalidade</b></div>
  <div class="vsb">VS</div>
  <div class="cv X" style="top:790px;font-size:132px;color:#fff">Revogação</div>
  <div class="cv k" style="top:945px">o ato é legal, mas ficou <b style="color:${DK}">inconveniente</b></div>
  <div class="cv" style="top:1015px;font-size:44px;font-weight:800;line-height:1.1">A banca troca uma pela outra.<br>Você vai cair?</div>` },
 { theme: 'light', html: `<div class="wrap" style="padding:0 70px"><div class="tag">§ A cola · salve este slide</div>
  <h2 class="X" style="font-size:66px;margin-top:20px">Anulação × revogação</h2>
  <table class="cola"><tr><th></th><th class="a">Anulação</th><th class="r">Revogação</th></tr>
   <tr><td class="h">Motivo</td><td class="a">Ilegalidade (vício)</td><td class="r">Conveniência ou oportunidade</td></tr>
   <tr><td class="h">Ato atingido</td><td class="a">Ilegal</td><td class="r">Legal e válido</td></tr>
   <tr><td class="h">Quem faz</td><td class="a">Administração e Judiciário</td><td class="r">Só a Administração</td></tr>
   <tr><td class="h">Efeitos</td><td class="a">Retroagem (ex tunc)</td><td class="r">Não retroagem (ex nunc)</td></tr>
   <tr><td class="h">Prazo</td><td class="a">Decai em 5 anos, se favorável</td><td class="r">Sem prazo na lei</td></tr></table>
  <div class="nota">Lei: motivo e prazo (arts. 53 e 54). Efeitos, ato atingido e papel do Judiciário: doutrina majoritária.</div></div>` },
 { theme: 'dark', html: `<div class="wrap"><div class="tag">§ Art. 53 · dever × poder</div>
  <div class="huge" style="color:${GL};margin-top:34px">DEVE</div><div class="cap"><b>anular</b> os atos com vício de legalidade.</div>
  <div class="huge outl" style="margin-top:46px">PODE</div><div class="cap"><b>revogar</b> por conveniência ou oportunidade.</div>
  <div class="fonte" style="margin-top:36px">§ <b>A Administração deve anular [...] e pode revogá-los [...], respeitados os direitos adquiridos.</b> (Lei 9.784/99, art. 53)</div></div>` },
 { theme: 'light', html: `<div class="wrap" style="padding:0 100px"><div class="tag">§ Art. 54 · prazo</div>
  <h2 class="X" style="font-size:78px;margin-top:20px">Anular tem prazo. Revogar, não.</h2>
  <div style="margin-top:36px">${timeline}</div>
  <div class="body" style="font-size:36px;margin-top:20px"><b style="color:${INK}">5 anos</b> da prática do ato, <b style="color:${INK}">salvo comprovada má-fé</b>. Efeitos patrimoniais contínuos: conta do 1º pagamento (§ 1º).</div></div>` },
 { theme: 'gr', html: `<div class="wrap"><div class="tag">§ Art. 55 · convalidação</div>
  <h2 class="X" style="font-size:78px;margin-top:20px">Dá para consertar em vez de anular?</h2>
  <div class="chk"><i>✓</i>defeito sanável</div>
  <div class="chk"><i>✓</i>sem lesão ao interesse público</div>
  <div class="chk"><i>✓</i>sem prejuízo a terceiros</div>
  <div class="res">Pode ser convalidado pela própria Administração.<small>LEI 9.784/99, ART. 55</small></div></div>` },
 { theme: 'light', html: `<div class="wrap"><div class="tag">§ Teste rápido</div>
  <h2 class="X" style="font-size:80px;margin-top:20px">Anulou ou revogou?</h2>
  <div class="caso"><div class="n">1</div><div>Alvará concedido com documento falso é cancelado.</div></div>
  <div class="caso"><div class="n">2</div><div>Permissão de uso válida é cancelada porque a praça será reformada.</div></div>
  <div class="caso"><div class="n">3</div><div>Ato favorável e ilegal, de 6 anos atrás, destinatário de boa-fé.</div></div>
  <div class="leg"><span style="background:${DK}">A · Anulação</span><span style="background:${G}">R · Revogação</span><span style="background:#5f6f66">D · Decaiu</span></div>
  <div class="nota" style="font-size:31px">Comente suas respostas. Exemplo: 1-A, 2-R, 3-D.</div></div>` },
 { theme: 'gr', html: `<div class="wrap"><div class="tag">Gabarito</div>
  <div class="gab" style="margin-top:34px"><div class="n">A</div><div><b>1 · Anulação.</b><small>Ilegalidade. Má-fé afasta a proteção do prazo de 5 anos (art. 54).</small></div></div>
  <div class="gab"><div class="n">R</div><div><b>2 · Revogação.</b><small>Ato legal, cancelado por conveniência e oportunidade (art. 53).</small></div></div>
  <div class="gab"><div class="n">D</div><div><b>3 · Decaiu.</b><small>Efeito favorável, boa-fé e mais de 5 anos: não dá mais para anular (art. 54).</small></div></div></div>` },
 { theme: 'dark', last: true, html: `<div class="sec">§</div><div class="wrap"><div class="tag">§ Fechando</div>
  <h2 class="X" style="font-size:84px;margin-top:20px">Manda para quem sempre confunde.</h2>
  <div class="body">Salve este post: a cola do slide 2 resolve a dúvida na hora da prova.</div>
  <div class="card fill" style="background:${G};padding:28px 34px;margin-top:30px;font-size:36px;font-weight:700">Siga @estudaleges<small style="color:#e3f7ea;font-weight:500">Lei 9.784/99, arts. 53 a 55, conferida no Planalto em 15/12/2026</small></div></div>` },
];
render(slides, __dirname, extra);
