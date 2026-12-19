// SEMANA 2 (28/12 a 03/01): 7 carrosséis enxutos (4 a 5 slides). Textos conferidos no Planalto em 19/12/2026.
const fs = require('fs'), path = require('path');
const { render } = require('../marca');
const G = '#17a34a', GL = '#34d399', INK = '#14231c', DK = '#0c1612', OR = '#f97316';

const base = `
.big2{font-family:Inter,sans-serif;font-weight:800;letter-spacing:-.03em;line-height:.98;text-transform:uppercase}
.src{margin-top:26px;font-size:30px;color:#5f6f66} .src b{color:${INK}} .dark .src{color:#8fa89b} .dark .src b{color:#eaf3ee}
.cta{margin-top:40px;background:${G};color:#fff;padding:30px 36px;font-size:40px;font-weight:700;line-height:1.3}
.cta small{display:block;font-size:28px;font-weight:500;color:#e3f7ea;margin-top:8px}
.note{background:${INK};color:#fff;padding:26px 32px;margin-top:30px;font-size:38px;line-height:1.3} .note b{color:${GL}}
mark{background:rgba(52,211,153,.32);color:inherit;padding:0 6px;border-radius:6px}
.key{display:inline-flex;align-items:center;justify-content:center;width:150px;height:130px;border-radius:24px;background:${G};color:#fff;font-weight:800;font-size:60px;letter-spacing:-.02em;box-shadow:0 10px 0 #0d6b30;flex:0 0 auto}
.key.o{background:#fff;color:${G};border:3px solid ${G};box-shadow:0 10px 0 #b8dcc6}
.keys{display:flex;gap:10px;margin-top:46px}
.vrow{display:flex;align-items:center;gap:26px;margin-top:20px}
.vrow .key{width:132px;height:100px;font-size:46px;border-radius:18px;box-shadow:0 8px 0 #0d6b30}
.vrow .key.o{box-shadow:0 8px 0 #b8dcc6}
.vrow>div>b{font-size:46px;font-weight:800;display:block;line-height:1.05}
.vrow>div>span{font-size:32px;color:#33433a;display:block;margin-top:4px}
.qt{font-size:58px;font-weight:700;line-height:1.22;letter-spacing:-.015em;margin-top:34px}
.legp{display:flex;gap:16px;margin-top:40px} .legp span{flex:1;text-align:center;padding:22px 12px;font-weight:800;font-size:38px}
.lei{background:#fff;border-left:12px solid ${G};padding:24px 30px;margin-top:22px;font-family:'Liberation Serif',serif;font-size:38px;line-height:1.3}
.gab{display:flex;gap:24px;align-items:flex-start;margin-top:26px}
.gab .n{flex:0 0 100px;height:100px;border-radius:20px;color:#fff;font-weight:800;font-size:58px;display:flex;align-items:center;justify-content:center}
.gab .n.c{background:${G}} .gab .n.e{background:#d92d20}
.gab b{font-size:40px;display:block;line-height:1.15} .gab span{font-size:31px;color:#33433a;display:block;margin-top:4px;line-height:1.25}
body.mac{background:#f7f9f7;color:${INK}} .macd .src{color:#8fa89b} .macd .src b{color:#eaf3ee} body.macd{background:${DK};color:#fff} .macd .foot .nx{color:${GL}}
.cola{margin-top:26px;width:100%;border-collapse:collapse;font-size:34px;line-height:1.25}
.cola th{padding:22px 18px;font-size:36px;font-weight:800;text-transform:uppercase;text-align:left}
.cola th.a{background:${DK};color:#fff} .cola th.r{background:${G};color:#fff}
.cola td{padding:22px 18px;border-bottom:2px solid #d5e0d9;vertical-align:top}
.cola td.a{background:#eef3f0} .cola td.r{background:#e3f6ea}
.rev{display:flex;gap:22px;align-items:flex-start;margin-top:22px}
.rev .n{flex:0 0 74px;height:74px;border-radius:18px;background:${G};color:#fff;font-weight:800;font-size:42px;display:flex;align-items:center;justify-content:center}
.rev b{font-size:38px;display:block;line-height:1.15} .rev span{font-size:30px;color:#33433a;display:block;margin-top:3px;line-height:1.25}
`;
const post = (dir, slides, extra = '') => { const o = path.join(__dirname, dir); fs.mkdirSync(o, { recursive: true }); return render(slides, o, base + extra); };
const src = (t) => `<div class="src">§ <b>${t}</b></div>`;
const key = (l, i) => `<span class="key ${i % 2 ? 'o' : ''}">${l}</span>`;
const closing = (txt, sm) => ({ theme: 'dark', last: true, html: `<div class="wrap"><div class="tag">§ Fechando</div><h2 class="big2" style="font-size:84px;margin-top:20px">Salve para revisar.</h2><div class="body">${txt}</div><div class="cta">Siga @estudaleges<small>${sm}</small></div></div>` });
const trap = (t) => `<div class="trap"><span class="lbl">✗ Você pensa</span>${t}</div>`;
const law = (t) => `<div class="law"><span class="lbl">✓ A lei diz</span>${t}</div>`;
const peg = (n, tot, titulo, t, l, f) => ({ theme: 'warm', html: `<div class="hazard"></div><div class="wrap"><div class="tag">⚠ Pegadinha ${n} de ${tot}</div><h2 style="font-size:78px">${titulo}</h2>${trap(t)}${law(l)}${src(f)}</div>` });
const pegCover = (n, lei, sub) => ({ theme: 'dark', html: `<div class="hazard"></div><div class="sec">§</div><div class="wrap"><div class="tag">⚠ Série Pegadinhas · ${lei}</div><h1><span style="color:${OR}">${n}</span> pegadinhas<br>${lei.split(' · ')[0]}</h1><div class="sub">${sub}</div><div class="sub" style="color:${OR};font-weight:600">Deslize →</div></div>` });


(async () => {
const q = (n, tag, txt) => ({ theme: 'macd', html: `<div class="wrap" style="justify-content:flex-start;top:150px"><div class="tag" style="color:${GL}">§ ${tag} · ${n} de 3</div><div class="qt">${txt}</div><div class="legp"><span style="background:${G}">C · Certo</span><span style="border:4px solid #fff">E · Errado</span></div><div class="sub" style="margin-top:26px;font-size:32px;color:#8fa89b">Comente sua resposta. Gabarito no último slide.</div></div>` });

// ===== 1 · SEG 28/12 · ARTIGO DO DIA · CF art. 37, II a IV =====
await post('1-seg-artigo-cf37', [
 { theme: 'dark', html: `<div class="sec">§</div><div class="wrap"><div class="tag">§ Artigo do dia · Constituição Federal</div><h1 style="font-size:130px;margin-top:24px">Art. 37, II a IV</h1><div class="sub" style="font-size:44px;color:#eaf3ee">Concurso público: o que a Constituição exige.</div></div>` },
 { theme: 'dark', html: `<div class="wrap"><div class="tag">§ CF, art. 37, II</div><div style="font-family:'Liberation Serif',serif;font-size:54px;line-height:1.36;margin-top:34px">A investidura em cargo ou emprego público depende de <mark>aprovação prévia em concurso público</mark> de provas ou de provas e títulos, [...] ressalvadas as nomeações para <mark>cargo em comissão</mark> declarado em lei de livre nomeação e exoneração.</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Art. 37, III e IV</div><h2 class="big2" style="font-size:70px;margin-top:16px">Validade e convocação</h2><div style="background:${G};color:#fff;padding:34px 38px;margin-top:30px"><div style="font-size:28px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:#d6f5e1">Validade do concurso</div><div class="big2" style="font-size:84px;margin-top:8px">Até 2 anos</div><div style="font-size:36px;margin-top:6px">prorrogável <b>uma vez</b>, por igual período</div></div><div class="body" style="font-size:40px">No prazo improrrogável do edital, o aprovado é convocado <b>com prioridade</b> sobre novos concursados (inciso IV).</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Pegadinha</div><h2 class="big2" style="font-size:70px;margin-top:16px">Prorrogável quantas vezes?</h2><div class="strike" style="margin-top:34px;font-weight:800;font-size:64px;text-transform:uppercase;color:#8a9a91;text-decoration:line-through;text-decoration-thickness:7px;text-decoration-color:${INK}">Quantas a banca quiser</div><div class="note">Só <b>uma vez</b>, por igual período. No máximo, 2 + 2 anos.</div>${src('CF, art. 37, III e IV')}</div>` },
 closing('Qual artigo da Constituição você quer ver no próximo?', 'CF conferida no Planalto em 19/12/2026'),
]);

// ===== 2 · TER 29/12 · QUIZ · Lei 9.784 =====
await post('2-ter-quiz-9784', [
 { theme: 'macd', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Quiz · Lei 9.784</div><h1 class="big2" style="font-size:96px;margin-top:30px">Prazos do processo administrativo</h1><div class="sub" style="color:#8fa89b">3 afirmações. Certo ou errado?</div><div class="cta" style="margin-top:44px">Deslize e responda →</div></div>` },
 q(1, 'Quiz', 'Inexistindo disposição específica, os atos do processo devem ser praticados no prazo de dez dias.'),
 q(2, 'Quiz', 'Concluída a instrução, a Administração tem até trinta dias para decidir, salvo prorrogação por igual período expressamente motivada.'),
 q(3, 'Quiz', 'Salvo disposição legal específica, o prazo para interpor recurso administrativo é de trinta dias.'),
 { theme: 'mac', last: true, html: `<div class="wrap"><div class="tag">§ Gabarito · Lei 9.784/99</div>
  <div class="gab"><div class="n e">E</div><div><b>1. Errado</b><span>São <b style="display:inline">5 dias</b>, que podem ser dilatados até o dobro, com justificativa (art. 24).</span></div></div>
  <div class="gab"><div class="n c">C</div><div><b>2. Certo</b><span>Até <b style="display:inline">30 dias</b> para decidir, prorrogáveis por igual período, com motivação (art. 49).</span></div></div>
  <div class="gab"><div class="n e">E</div><div><b>3. Errado</b><span>O recurso tem prazo de <b style="display:inline">10 dias</b>, contados da ciência ou divulgação oficial (art. 59).</span></div></div>
  ${src('Lei 9.784/1999, arts. 24, 49 e 59')}</div>` },
]);

// ===== 3 · QUA 30/12 · COMPARATIVO · Pregão x Concorrência (Lei 14.133) =====
const kx = `
body.cover{background:${G};color:${INK}} .cover .foot{border-color:rgba(20,35,28,.3)} .cover .foot .nx{color:${INK}}
.ct{position:absolute;left:0;right:0;top:0;height:675px;background:${DK};color:#fff}
.cv{position:absolute;left:150px;right:150px}
.vsb{position:absolute;left:455px;top:590px;width:170px;height:170px;border-radius:50%;background:#fff;border:10px solid ${G};color:${INK};display:flex;align-items:center;justify-content:center;font-weight:800;font-size:68px;z-index:3}
`;
await post('3-qua-comparativo-pregao-concorrencia', [
 { theme: 'cover', html: `<div class="ct"></div><div class="cv" style="top:190px;color:#fff"><div style="font-size:30px;font-weight:700;letter-spacing:.2em;text-transform:uppercase;color:${GL}">§ Comparativo · Lei 14.133</div><div class="big2" style="font-size:124px;margin-top:20px">Pregão</div></div><div class="vsb">VS</div><div class="cv" style="top:830px"><div class="big2" style="font-size:100px">Concorrência</div><div style="font-size:36px;font-weight:600;margin-top:16px">Qual usar em cada compra?</div></div>` },
 { theme: 'mac', html: `<div class="wrap wide"><div class="tag">§ A cola · art. 6º</div><table class="cola"><tr><th style="width:60px"></th><th class="a">Pregão</th><th class="r">Concorrência</th></tr>
  <tr><td><b>Serve para</b></td><td class="a">Bens e serviços <b>comuns</b></td><td class="r">Bens e serviços <b>especiais</b>; obras e serviços de engenharia</td></tr>
  <tr><td><b>Critério</b></td><td class="a">Menor preço ou maior desconto</td><td class="r">5 critérios, como técnica e preço</td></tr></table>${src('Lei 14.133/2021, art. 6º, XXXVIII e XLI')}</div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Os 5 critérios da concorrência</div><h2 class="big2" style="font-size:62px;margin-top:16px">Só a concorrência tem todos</h2><div class="caso" style="font-size:36px"><b>a)</b> menor preço<br><b>b)</b> melhor técnica ou conteúdo artístico<br><b>c)</b> técnica e preço<br><b>d)</b> maior retorno econômico<br><b>e)</b> maior desconto</div>${src('Lei 14.133/2021, art. 6º, XXXVIII')}</div>` },
 { theme: 'macd', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Teste rápido</div><div class="qt">Certo ou errado? No pregão, o critério de julgamento pode ser o de técnica e preço.</div><div class="legp"><span style="background:${G}">C · Certo</span><span style="border:4px solid #fff">E · Errado</span></div></div>` },
 { theme: 'mac', last: true, html: `<div class="wrap"><div class="tag">§ Resposta</div><h2 class="big2" style="font-size:110px;margin-top:18px">✗ Errado.</h2><div class="body" style="font-size:40px">No pregão o critério é <b>menor preço</b> ou <b>maior desconto</b> (art. 6º, XLI). Técnica e preço é critério da concorrência.</div><div class="cta">Siga @estudaleges<small>Lei 14.133/2021 conferida no Planalto em 19/12/2026</small></div></div>` },
], kx + '.caso{background:#fff;border-left:14px solid ' + G + ';padding:28px 30px;margin-top:22px;line-height:1.5}');

// ===== 4 · QUI 31/12 · MACETE · CON-GAR-ERRA-PRO (CF art. 3º) =====
const obj = [['CON', 'Construir', 'uma sociedade livre, justa e solidária'], ['GAR', 'Garantir', 'o desenvolvimento nacional'], ['ERRA', 'Erradicar', 'a pobreza e a marginalização e reduzir as desigualdades'], ['PRO', 'Promover', 'o bem de todos, sem preconceitos']];
await post('4-qui-macete-congarerrapro', [
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Macete · Constituição Federal</div><div class="keys">${obj.map((f, i) => `<span class="key ${i % 2 ? 'o' : ''}" style="width:${f[0].length > 3 ? 220 : 190}px">${f[0]}</span>`).join('')}</div><h1 class="big2" style="font-size:88px;margin-top:50px">Objetivos da República</h1><div class="sub">Art. 3º da CF. Bons objetivos para 2027 também. Deslize →</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ O macete · CON-GAR-ERRA-PRO</div>${obj.map((f, i) => `<div class="vrow">${key(f[0], i).replace('class="key', 'class="key" style="width:150px;font-size:40px;" data-x="').replace('data-x=" ', '')}<div><b style="font-size:40px">${f[1]}</b><span style="font-size:30px">${f[2]}</span></div></div>`).join('')}${src('CF, art. 3º, I a IV')}</div>` },
 { theme: 'macd', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Pegadinha · o verbo importa</div><h2 class="big2" style="font-size:66px;margin-top:18px">Erradicar ou reduzir?</h2><div style="display:flex;gap:18px;margin-top:34px"><div style="flex:1;background:${G};padding:28px 24px"><b style="font-size:38px;display:block">ERRADICAR</b><span style="font-size:33px;line-height:1.25;display:block;margin-top:8px">a pobreza e a marginalização</span></div><div style="flex:1;border:4px solid #fff;padding:28px 24px"><b style="font-size:38px;display:block">REDUZIR</b><span style="font-size:33px;line-height:1.25;display:block;margin-top:8px">as desigualdades sociais e regionais</span></div></div>${src('CF, art. 3º, III').replace('class="src"', 'class="src"')}</div>` },
 { theme: 'macd', html: `<div class="wrap"><div class="tag" style="color:${GL}">§ Teste rápido</div><div class="qt">Certo ou errado? Constitui objetivo fundamental da República erradicar as desigualdades sociais e regionais.</div><div class="legp"><span style="background:${G}">C · Certo</span><span style="border:4px solid #fff">E · Errado</span></div></div>` },
 { theme: 'mac', last: true, html: `<div class="wrap"><div class="tag">§ Resposta</div><h2 class="big2" style="font-size:110px;margin-top:18px">✗ Errado.</h2><div class="body" style="font-size:40px">A Constituição manda <b>reduzir</b> as desigualdades. <b>Erradicar</b> é para a pobreza e a marginalização (art. 3º, III).</div><div class="cta">Siga @estudaleges<small>Macete difundido em cursos; a grafia varia (ex.: CONGA ERRA PRO). CF conferida no Planalto em 19/12/2026</small></div></div>` },
]);

// ===== 5 · SEX 01/01 · DICA DE ESTUDO · plano para 2027 =====
await post('5-sex-dica-plano-2027', [
 { theme: 'dark', html: `<div class="sec">§</div><div class="wrap"><div class="tag">§ Dica de estudo · Feliz 2027</div><h1 class="big2" style="font-family:Inter,sans-serif;font-size:96px;margin-top:30px">Plano para 2027 em 3 passos</h1><div class="sub">Simples o bastante para você cumprir.</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Passo 1</div><h2 class="big2" style="font-size:80px;margin-top:18px">Uma lei por semana</h2><div class="body" style="font-size:46px">Escolha <b>um tema</b> e fique nele. Foco costuma render mais do que pular de assunto.</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Passos 2 e 3</div><div class="rev"><div class="n">2</div><div><b style="font-size:48px">Todo dia, 10 minutos</b><span style="font-size:36px">Releia o artigo e responda 1 pergunta. Constância vence maratona.</span></div></div><div class="rev" style="margin-top:44px"><div class="n">3</div><div><b style="font-size:48px">Domingo, revisão</b><span style="font-size:36px">Volte ao que errou na semana e refaça. É aí que fixa.</span></div></div></div>` },
 closing('Qual é a sua meta de estudo para 2027? Conta nos comentários.', 'Feliz Ano Novo! Sugestões de método, não regra'),
]);

// ===== 6 · SAB 02/01 · REVISÃO DA SEMANA =====
await post('6-sab-revisao-semana', [
 { theme: 'dark', html: `<div class="sec">§</div><div class="wrap"><div class="tag">§ Revisão da semana</div><h1 class="big2" style="font-family:Inter,sans-serif;font-size:100px;margin-top:30px">5 coisas para salvar</h1><div class="sub">O essencial dos posts da semana em um slide.</div></div>` },
 { theme: 'mac', html: `<div class="wrap"><div class="tag">§ Para revisar</div>
  <div class="rev"><div class="n">1</div><div><b>CF, art. 37, III</b><span>Concurso: validade de até 2 anos, prorrogável uma vez.</span></div></div>
  <div class="rev"><div class="n">2</div><div><b>Lei 9.784, art. 59</b><span>Recurso administrativo: 10 dias. Decidir (art. 49): 30 dias.</span></div></div>
  <div class="rev"><div class="n">3</div><div><b>Lei 14.133, art. 6º</b><span>Pregão: bens e serviços comuns, menor preço ou maior desconto.</span></div></div>
  <div class="rev"><div class="n">4</div><div><b>CF, art. 3º</b><span>CON-GAR-ERRA-PRO: construir, garantir, erradicar, promover.</span></div></div>
  <div class="rev"><div class="n">5</div><div><b>Lei 9.784, art. 24</b><span>Sem prazo específico: 5 dias, dilatáveis até o dobro.</span></div></div></div>` },
 closing('Qual desses você já tinha esquecido? Comente o número.', 'Textos conferidos no Planalto em 19/12/2026'),
]);

// ===== 7 · DOM 03/01 · PEGADINHA · LOAS (Lei 8.742, art. 20) =====
await post('7-dom-pegadinha-loas', [
 pegCover(3, 'LOAS (BPC)', 'Benefício de Prestação Continuada, Lei 8.742/93.'),
 peg(1, 3, 'BPC exige contribuição?', 'Só tem BPC quem contribuiu para o INSS.', 'É <b>assistência social</b>: prestada a quem necessitar, <b>independentemente de contribuição</b>.', 'CF, art. 203, caput e V · Lei 8.742/93, art. 20'),
 peg(2, 3, 'Idade e renda do idoso', 'Idoso é 60 anos, e a renda tem de ser inferior a 1/4 do salário mínimo.', '<b>65 anos ou mais</b> e renda familiar per capita <b>igual ou inferior a 1/4</b> do salário mínimo.', 'Lei 8.742/93, art. 20, caput e § 3º'),
 peg(3, 3, 'BPC pode acumular?', 'Pode receber o BPC junto com aposentadoria.', '<b>Não</b> acumula com outro benefício da seguridade social ou de outro regime, salvo assistência médica e pensão especial indenizatória.', 'Lei 8.742/93, art. 20, § 4º'),
 closing('Marque quem estuda para INSS com você.', 'Lei conferida no Planalto em 19/12/2026. Confira se a questão pede lei seca ou jurisprudência'),
]);
})();
