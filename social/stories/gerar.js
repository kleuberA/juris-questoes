// KIT DE DESTAQUES E STORIES · 1080x1920. Zonas seguras: topo 250px e base 340px livres.
const { chromium } = require('playwright');
const fs = require('fs'), path = require('path');
const G = '#17a34a', GL = '#34d399', INK = '#14231c', DK = '#0c1612', OR = '#f97316';
const logo = `<img src="data:image/png;base64,${fs.readFileSync(path.join(__dirname,'logo.png')).toString('base64')}" style="width:56px;height:56px;border-radius:12px">`;
const css = `
*{box-sizing:border-box;margin:0;padding:0}
body{width:1080px;height:1920px;font-family:Inter,sans-serif;position:relative;overflow:hidden}
.d,.l,.w,.g{position:absolute;left:0;top:0;width:1080px;height:1920px}
.d{background:${DK};color:#fff} .l{background:#f7f9f7;color:${INK}} .w{background:#fff7ec;color:${INK}} .g{background:${G};color:#fff}
.safe{position:absolute;left:90px;right:90px;top:260px;bottom:360px;display:flex;flex-direction:column;justify-content:center}
.tag{font-size:30px;font-weight:800;letter-spacing:.2em;text-transform:uppercase;color:${GL};margin-bottom:28px}
.l .tag{color:${G}} .w .tag{color:${OR}} .g .tag{color:#d9f7e4}
h1{font-size:104px;font-weight:800;letter-spacing:-.035em;line-height:.98}
h2{font-size:76px;font-weight:800;letter-spacing:-.03em;line-height:1.02}
.p{font-size:44px;line-height:1.3;margin-top:34px;opacity:.9}
.mark{position:absolute;left:90px;bottom:240px;display:flex;align-items:center;gap:16px;font-weight:700;font-size:32px}
.hz{position:absolute;left:0;right:0;top:0;height:22px;background:repeating-linear-gradient(135deg,${OR} 0 28px,#111 28px 56px)}
.item{display:flex;align-items:center;gap:30px;margin-top:30px}
.ic{width:120px;height:120px;border-radius:30px;background:${G};display:flex;align-items:center;justify-content:center;flex:0 0 auto}
.item b{font-size:50px;font-weight:800;display:block;line-height:1.05} .item span{font-size:34px;opacity:.8;display:block;margin-top:6px}
.key{display:inline-flex;align-items:center;justify-content:center;width:150px;height:150px;border-radius:30px;background:${G};color:#fff;font-weight:800;font-size:72px;box-shadow:0 12px 0 #0d6b30}
.key.o{background:#fff;color:${G};border:4px solid ${G};box-shadow:0 12px 0 #b8dcc6}
.keys{display:flex;gap:12px;margin:10px 0 40px}
.slot{margin-top:50px;height:230px;border:5px dashed rgba(255,255,255,.45);border-radius:40px;display:flex;align-items:center;justify-content:center;font-size:34px;font-weight:700;color:rgba(255,255,255,.7);letter-spacing:.08em;text-transform:uppercase}
.l .slot,.w .slot{border-color:rgba(20,35,28,.35);color:rgba(20,35,28,.55)}
.cta{margin-top:50px;background:${G};color:#fff;font-weight:800;font-size:44px;padding:34px 44px;border-radius:26px;text-align:center}
.pill{display:inline-block;background:${G};color:#fff;font-weight:800;font-size:34px;padding:14px 30px;border-radius:40px}
`;
// ---- ícones (SVG brancos) ----
const S = (inner, c = '#fff') => `<svg width="64%" height="64%" viewBox="0 0 100 100" fill="none" stroke="${c}" stroke-width="7" stroke-linecap="round" stroke-linejoin="round">${inner}</svg>`;
const I = {
 start: (c) => S('<path d="M50 12 L61 38 L90 41 L68 60 L75 88 L50 73 L25 88 L32 60 L10 41 L39 38 Z"/>', c),
 warn: (c) => S('<path d="M50 14 L90 84 H10 Z"/><path d="M50 40 V62"/><circle cx="50" cy="73" r="2" fill="' + (c || '#fff') + '"/>', c),
 key: (c) => S('<rect x="14" y="24" width="72" height="52" rx="12"/><path d="M34 60 L50 36 L66 60"/><path d="M40 52 H60"/>', c),
 quiz: (c) => S('<circle cx="50" cy="50" r="38"/><path d="M36 40 Q38 26 50 26 Q64 26 64 40 Q64 48 54 53 Q50 56 50 62"/><circle cx="50" cy="74" r="2" fill="' + (c || '#fff') + '"/>', c),
 book: (c) => S('<path d="M50 24 Q30 14 10 22 V80 Q30 72 50 82 Q70 72 90 80 V22 Q70 14 50 24 Z"/><path d="M50 24 V82"/>', c),
 cards: (c) => S('<rect x="14" y="30" width="52" height="42" rx="8"/><rect x="34" y="20" width="52" height="42" rx="8"/>', c),
 scale: (c) => S('<path d="M50 14 V86 M30 86 H70 M20 30 H80"/><path d="M20 30 L8 56 H32 Z"/><path d="M80 30 L68 56 H92 Z"/>', c),
 check: (c) => S('<path d="M18 54 L40 74 L82 26"/>', c),
};
const cover = (bg, ico, ring, extra = '') => `<div class="${bg}" style="width:1080px;height:1920px;position:relative;${extra}">
 <div style="position:absolute;left:240px;top:660px;width:600px;height:600px;border-radius:50%;background:${ring};display:flex;align-items:center;justify-content:center">
  <div style="width:100%;height:100%;display:flex;align-items:center;justify-content:center">${ico}</div></div></div>`;
const capas = {
 'capa-comece-aqui': cover('d', I.start(GL), '#16281f'),
 'capa-pegadinhas': cover('w', I.warn('#fff'), OR, '') ,
 'capa-macetes': cover('l', I.key('#fff'), G),
 'capa-quiz': cover('d', I.quiz('#fff'), G),
 'capa-app': cover('g', I.book('#fff'), '#0d6b30'),
};
const st = (cls, body, mark = true, hz = false) => `<div class="${cls}">${hz ? '<div class="hz"></div>' : ''}<div class="safe">${body}</div>${mark ? `<div class="mark">${logo}<span>@estudaleges</span></div>` : ''}</div>`;
const item = (ic, t, s) => `<div class="item"><div class="ic">${ic}</div><div><b>${t}</b><span>${s}</span></div></div>`;
const small = (f) => (c) => f(c);
const stories = {
 '01-comece-aqui-quem-somos': st('d', `<div class="tag">Comece aqui</div><h1>Estude Direito de um jeito diferente.</h1><div class="p">Vade Mecum online, leis, súmulas e flashcards num só lugar. Feito para quem estuda para concursos.</div>`),
 '02-comece-aqui-o-que-tem': st('l', `<div class="tag">O que você vai ver aqui</div><h2>Conteúdo para concursos de tribunais, INSS e área administrativa</h2>
  ${item(I.warn('#fff'), 'Pegadinhas', 'o que a banca explora na lei')}${item(I.key('#fff'), 'Macetes', 'mnemônicos para decorar')}${item(I.quiz('#fff'), 'Quiz', 'certo ou errado com gabarito')}${item(I.scale('#fff'), 'Artigo do dia', 'um artigo, explicado')}`),
 '03-comece-aqui-fonte': st('d', `<div class="tag">Nosso compromisso</div><h1>Toda lei citada tem fonte.</h1><div class="p">Conferimos o texto no Planalto e dizemos quando algo é doutrina, e não lei.</div><div class="cta">Ative as notificações e acompanhe</div>`),
 '04-app-vademecum': st('g', `<div class="tag">Aplicativo</div><h1>Vade Mecum digital</h1><div class="p">Leia as leis de forma estruturada, artigo por artigo, no celular ou no computador.</div>`),
 '05-app-sumulas': st('d', `<div class="tag">Aplicativo</div><h1>Súmulas ligadas aos artigos</h1><div class="p">Veja a súmula junto do artigo de lei que ela cita. Menos abas abertas, mais estudo.</div>`),
 '06-app-flashcards': st('l', `<div class="tag">Aplicativo</div><h1>Flashcards e metas</h1><div class="p">Flashcards com repetição espaçada, sequência de dias, XP e metas diárias para manter o ritmo.</div>`),
 '07-app-acesse': st('d', `<div class="tag">Aplicativo</div><h2>Conheça o Estuda Leges</h2><div class="cta">estudaleges.com.br</div><div class="slot">Adicione aqui o adesivo de link</div>`),
 '08-pegadinha-enquete': st('w', `<div class="tag">Pegadinha da semana</div><h2>Posse e exercício: qual prazo é de 15 dias?</h2><div class="slot">Adicione aqui a enquete: Posse / Exercício</div><div class="p" style="font-size:36px">Resposta no próximo story. Lei 8.112/90, arts. 13 e 15.</div>`, true, true),
 '08b-pegadinha-resposta': st('w', `<div class="tag">Resposta</div><h2>Exercício: 15 dias.</h2><div class="p">A posse é em 30 dias da publicação do ato. O exercício é em 15 dias contados da posse.</div><div class="p" style="font-size:34px">Lei 8.112/90, arts. 13, § 1º e 15, § 1º</div>`, true, true),
 '09-quiz-certo-errado': st('d', `<div class="tag">Certo ou errado?</div><h2>A pena de suspensão pode ultrapassar 90 dias, se a falta for grave.</h2><div class="slot">Adicione aqui a enquete: Certo / Errado</div>`),
 '09b-quiz-resposta': st('d', `<div class="tag">Gabarito</div><h1 style="color:${GL}">Errado.</h1><div class="p">A suspensão não pode exceder 90 dias. Havendo conveniência para o serviço, pode ser convertida em multa.</div><div class="p" style="font-size:34px">Lei 8.112/90, art. 130 e § 2º</div>`),
 '10-macete-ato': st('l', `<div class="tag">Macete</div><div class="keys">${['CO', 'FI', 'FO', 'MO', 'OB'].map((k, i) => `<span class="key ${i % 2 ? 'o' : ''}" style="width:146px;height:146px;font-size:62px">${k}</span>`).join('')}</div><h2>Elementos do ato administrativo</h2><div class="p">Competência, Finalidade, Forma, Motivo e Objeto. Veja o carrossel no feed.</div>`),
 '11-caixinha-pergunta': st('g', `<div class="tag">Você escolhe</div><h2>Qual lei você quer ver no próximo post?</h2><div class="slot" style="border-color:#fff;color:#fff">Adicione aqui a caixinha de perguntas</div>`),
};
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1080, height: 1920 } });
  for (const [dir, set] of [['capas', capas], ['stories', stories]]) {
    fs.mkdirSync(path.join(__dirname, dir), { recursive: true });
    for (const [n, html] of Object.entries(set)) {
      await p.setContent(`<html><head><meta charset="utf-8"><style>${css}</style></head><body>${html}</body></html>`);
      await p.waitForTimeout(150);
      await p.screenshot({ path: path.join(__dirname, dir, n + '.png') });
    }
  }
  await b.close();
})();
