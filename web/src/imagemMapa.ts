import type { Estrutura } from './apiArtigos'
import type { Contas } from './Leis'

// Desenha o mapa da lei num canvas, para publicar (Instagram, Stories, vídeo).

export type OpcoesImagem = {
  formato: string; quais: string; ordem: 'lei' | 'qtd'; tema: 'claro' | 'escuro'; numeros: boolean; posicao: boolean
  titulo: string; subtitulo: string; rodape: string
}
export const FORMATOS: [string, string][] = [
  ['1080x1350', 'Instagram feed (4:5)'], ['1080x1080', 'Instagram quadrado'], ['1080x1920', 'Stories, Reels e TikTok'],
  ['1920x1080', 'Vídeo do YouTube (16:9)'], ['3840x2160', 'Vídeo em 4K (16:9)'],
]
const PALETA = {
  escuro: { bg: '#0f1218', ink: '#eef1f6', muted: '#97a1ad', vazio: '#1d232c', borda: '#2b3139',
    niveis: ['#1f2a45', '#2a3d6e', '#3a5599', '#5576c8', '#86a3f2'], tinta: ['#eef1f6', '#eef1f6', '#ffffff', '#ffffff', '#0f1218'] },
  claro: { bg: '#ffffff', ink: '#1b1f24', muted: '#5d6673', vazio: '#eef1f5', borda: '#dfe3e8',
    niveis: ['#dfe7fb', '#b9cbf5', '#8eaaee', '#5f84e3', '#2f5bd3'], tinta: ['#1b1f24', '#1b1f24', '#1b1f24', '#ffffff', '#ffffff'] },
}

/** 0 (nunca cobrado) a 5, em escala logarítmica: um artigo muito cobrado não apaga os outros. */
export function nivel(n: number, max: number) {
  return n ? Math.min(5, 1 + Math.floor((Math.log(1 + n) / Math.log(1 + max)) * 4.999)) : 0
}
export const nomeArquivo = (N: Estrutura, formato: string) => `mapa-${(N.sigla || N.norma).replace(/[^\w.-]+/g, '-')}-${formato}.png`

function quebrar(ctx: CanvasRenderingContext2D, texto: string, largura: number) {
  const linhas: string[] = []
  for (const par of texto.split('\n')) {
    let linha = ''
    for (const p of par.split(/\s+/)) {
      const t = linha ? `${linha} ${p}` : p
      if (ctx.measureText(t).width > largura && linha) { linhas.push(linha); linha = p } else linha = t
    }
    if (linha) linhas.push(linha)
  }
  return linhas
}
function retangulo(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r)
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath()
}

/** Devolve o nº de artigos quando os quadrados ficaram pequenos demais para ler no celular (senão 0). */
export function desenharMapa(cv: HTMLCanvasElement, N: Estrutura, C: Contas, o: OpcoesImagem): number {
  const [W, H] = o.formato.split('x').map(Number), P = PALETA[o.tema]
  cv.width = W; cv.height = H
  const ctx = cv.getContext('2d')!, u = Math.min(W, H) / 1080 // unidade: 1 px num lado de 1080
  const fonte = (peso: number, tam: number) => `${peso} ${Math.round(tam)}px "IBM Plex Sans", system-ui, sans-serif`
  ctx.fillStyle = P.bg; ctx.fillRect(0, 0, W, H)
  const M = 64 * u, n = (i: number) => C.porArt.get(i) ?? 0
  let idxs = N.artigos.map((_, i) => i)
  if (o.quais !== 'todos') idxs = idxs.filter((i) => n(i) > 0)
  const porQtd = [...idxs].sort((x, y) => n(y) - n(x))
  if (o.quais.startsWith('top')) { const fica = new Set(porQtd.slice(0, +o.quais.slice(3))); idxs = idxs.filter((i) => fica.has(i)) }
  const posicao = new Map(porQtd.map((i, k) => [i, k + 1]))
  if (o.ordem === 'qtd') idxs.sort((x, y) => n(y) - n(x))
  const max = Math.max(1, ...idxs.map(n))

  let y = M
  ctx.textAlign = 'left'; ctx.textBaseline = 'top'
  ctx.fillStyle = P.ink; ctx.font = fonte(600, 58 * u)
  for (const l of quebrar(ctx, o.titulo, W - 2 * M)) { ctx.fillText(l, M, y); y += 68 * u }
  ctx.fillStyle = P.muted; ctx.font = fonte(400, 30 * u); y += 6 * u
  for (const l of quebrar(ctx, o.subtitulo, W - 2 * M)) { ctx.fillText(l, M, y); y += 40 * u }
  y += 26 * u

  // grade: o maior quadrado que cabe entre o título e o rodapé
  const yRod = H - M - 96 * u, areaW = W - 2 * M, areaH = yRod - y - 24 * u, g = 12 * u, total = idxs.length
  let lado = 10, cols = Math.max(1, Math.floor((areaW + g) / (10 + g)))
  for (let s = Math.min(areaW, areaH); s >= 10; s -= 1) {
    const c = Math.max(1, Math.floor((areaW + g) / (s + g)))
    if (Math.ceil(total / c) * (s + g) - g <= areaH) { lado = s; cols = c; break }
  }
  const x0 = M + (areaW - (cols * (lado + g) - g)) / 2, y0 = y + Math.max(0, (areaH - (Math.ceil(total / cols) * (lado + g) - g)) / 2)
  // um tamanho de letra só, o que cabe no rótulo mais largo ("Art. 103-A")
  let tam = lado * 0.26
  ctx.font = fonte(600, tam)
  const largura = Math.max(1, ...idxs.map((i) => ctx.measureText(`Art. ${N.artigos[i].a}`).width))
  tam = Math.max(6, tam * Math.min(1, (lado * 0.86) / largura))
  idxs.forEach((i, k) => {
    const q = n(i), nv = nivel(q, max), x = x0 + (k % cols) * (lado + g), yy = y0 + Math.floor(k / cols) * (lado + g)
    retangulo(ctx, x, yy, lado, lado, Math.max(4, lado * 0.12))
    ctx.fillStyle = nv ? P.niveis[nv - 1] : P.vazio; ctx.fill()
    if (!nv) { ctx.strokeStyle = P.borda; ctx.lineWidth = Math.max(1, 2 * u); ctx.stroke() }
    ctx.fillStyle = nv ? P.tinta[nv - 1] : P.muted; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'
    const comNumero = o.numeros && lado >= 60 * u
    ctx.font = fonte(600, tam); ctx.fillText(`Art. ${N.artigos[i].a}`, x + lado / 2, yy + lado * (comNumero ? 0.42 : 0.5))
    if (comNumero) {
      ctx.font = fonte(400, Math.min(tam * 0.62, lado * 0.15)); ctx.globalAlpha = 0.85
      ctx.fillText(`${q} ${q === 1 ? 'questão' : 'questões'}`, x + lado / 2, yy + lado * 0.68); ctx.globalAlpha = 1
    }
    if (o.posicao && posicao.has(i) && lado >= 50 * u) {
      ctx.font = fonte(600, lado * 0.12); ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.globalAlpha = 0.8
      ctx.fillText(`${posicao.get(i)}º`, x + lado * 0.08, yy + lado * 0.06); ctx.globalAlpha = 1
    }
  })

  // legenda e crédito
  ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.font = fonte(400, 24 * u); ctx.fillStyle = P.muted
  let lx = M; const ly = yRod + 28 * u
  if (idxs.some((i) => !n(i))) {
    retangulo(ctx, lx, ly - 14 * u, 40 * u, 28 * u, 5 * u); ctx.fillStyle = P.vazio; ctx.fill()
    ctx.strokeStyle = P.borda; ctx.lineWidth = Math.max(1, 2 * u); ctx.stroke()
    lx += 50 * u; ctx.fillStyle = P.muted; ctx.fillText('nunca cobrado', lx, ly); lx += ctx.measureText('nunca cobrado').width + 36 * u
  }
  ctx.fillText('menos cobrado', lx, ly); lx += ctx.measureText('menos cobrado').width + 14 * u
  P.niveis.forEach((c) => { retangulo(ctx, lx, ly - 14 * u, 40 * u, 28 * u, 5 * u); ctx.fillStyle = c; ctx.fill(); lx += 46 * u })
  ctx.fillStyle = P.muted; ctx.fillText('mais cobrado', lx + 8 * u, ly)
  if (o.rodape.trim()) { ctx.font = fonte(600, 26 * u); ctx.fillStyle = P.ink; ctx.fillText(o.rodape.trim(), M, yRod + 76 * u) }
  ctx.font = fonte(400, 22 * u); ctx.fillStyle = P.muted; ctx.textAlign = 'right'
  ctx.fillText('Nº de questões distintas por artigo', W - M, yRod + 76 * u); ctx.textAlign = 'left'
  return lado < 70 * u ? total : 0
}
