import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { NOMES_FONTE } from './api'
import { apiLeis, type Estrutura, type NormaMapa, type QuestaoLei } from './apiArtigos'
import { desenharMapa, FORMATOS, nivel, nomeArquivo, type OpcoesImagem } from './imagemMapa'
import { digitando, useCarregar, useFaixa, useTecla } from './hooks'
import { Icone } from './icones'
import { link, useRota, type Params } from './rota'
import { Chip, comAno, Esqueletos, FaixaErro, fmt, Lateral, NOMES_BANCA, useAviso, Vazio } from './ui'

// Mapa das leis — pattern "Split pane": a lei inteira à esquerda, cada artigo pintado pelas questões que o cobram;
// à direita o texto do artigo e as questões (em tela média e no celular, num painel lateral).

const rotulo = (n: NormaMapa) => `${n.sigla ? `${n.sigla} · ` : ''}${n.nome} (${fmt(n.questoes)} questões)`
const plural = (n: number) => `${fmt(n)} ${n === 1 ? 'questão' : 'questões'}`
const FONTE_LEI: Record<string, string> = { citada: 'lei citada', artigo: 'pelo artigo', inferida: 'lei provável (questões parecidas)' }

type Filtro = { banca: string; de: number; ate: number; cargo: string; sugestoes: boolean }
export type Contas = { porArt: Map<number, number>; okArt: Map<number, number>; desat: Set<number>; qSecao: Map<number, number>; comArtigo: number; daLei: number; max: number }

function contar(N: Estrutura, f: Filtro): Contas {
  const cargos = f.cargo ? new Set(N.dic.cargos.flatMap((c, i) => ((c ?? '').toLowerCase().includes(f.cargo) ? [i] : []))) : null
  const passa = (ok: number, b: number, ano: number | null, c: number) => (f.sugestoes || !!ok) && (!f.banca || N.dic.bancas[b] === f.banca)
    && (ano == null || (ano >= f.de && ano <= f.ate)) && (!cargos || cargos.has(c))
  const art = new Map<number, Set<number>>(), okA = new Map<number, Set<number>>(), sec = new Map<number, Set<number>>()
  const desat = new Set<number>(), qArt = new Set<number>(), qLei = new Set<number>()
  const por = (m: Map<number, Set<number>>, k: number, q: number) => { const s = m.get(k); if (s) s.add(q); else m.set(k, new Set([q])) }
  for (const [a, q, ok, b, ano, c, d] of N.linhas_art) {
    if (!passa(ok, b, ano, c)) continue
    por(art, a, q); por(sec, N.artigos[a].s, q); qArt.add(q); qLei.add(q)
    if (ok) por(okA, a, q)
    if (d) desat.add(a)
  }
  for (const [q, ok, b, ano, c] of N.linhas_lei) if (passa(ok, b, ano, c)) qLei.add(q)
  const n = (m: Map<number, Set<number>>) => new Map([...m].map(([k, s]) => [k, s.size]))
  const porArt = n(art)
  return { porArt, okArt: n(okA), desat, qSecao: n(sec), comArtigo: qArt.size, daLei: qLei.size, max: Math.max(1, ...porArt.values()) }
}

function lerVista(): { quadrados: boolean; cobrados: boolean; ordem: 'lei' | 'qtd' } {
  try { const p = JSON.parse(localStorage.getItem('lei-quadrados-v2') || '{}'); return { quadrados: !!p.on, cobrados: p.cob === true, ordem: p.ordem === 'qtd' ? 'qtd' : 'lei' } }
  catch { return { quadrados: false, cobrados: false, ordem: 'lei' } }
}

export function Leis({ params }: { params: Params }) {
  const { mudar } = useRota()
  const faixa = useFaixa()
  const [filtrosAbertos, setFiltrosAbertos] = useState(false)
  const normas = useCarregar(() => apiLeis.normas(), [])
  const lista = useMemo(() => (normas.dados?.normas ?? []).filter((n) => n.questoes || n.artigos_texto), [normas.dados])
  const id = params.norma || lista[0]?.id || ''
  const lei = useCarregar(() => apiLeis.estrutura(id), [id], !!id)
  const N = lei.dados?.norma === id ? lei.dados : null
  const bancas = useMemo(() => [...new Set(N?.dic.bancas ?? [])].filter(Boolean).sort(), [N])
  const anos = useMemo(() => [...new Set([...(N?.linhas_art.map((l) => l[4]) ?? []), ...(N?.linhas_lei.map((l) => l[3]) ?? [])].filter((a): a is number => !!a))].sort(), [N])
  const banca = bancas.includes(params.banca) ? params.banca : ''
  const de = anos.includes(+params.de) ? params.de : '', ate = anos.includes(+params.ate) ? params.ate : ''
  const cargoUrl = params.cargo ?? ''
  const filtro = useMemo<Filtro>(() => ({ banca, de: +de || 0, ate: +ate || 9999, cargo: cargoUrl.trim().toLowerCase(), sugestoes: params.revisar === '1' }), [banca, de, ate, cargoUrl, params.revisar])
  const C = useMemo(() => (N ? contar(N, filtro) : null), [N, filtro])
  const art = params.art ?? '', semArtigo = params.sem === '1'
  const abrir = useCallback((a: string) => mudar({ art: a, sem: '' }), [mudar])
  const fechar = () => mudar({ art: '', sem: '' })

  const [fechadas, setFechadas] = useState<Set<number>>(new Set())
  useEffect(() => { setFechadas(new Set()) }, [id])
  const [vista, setVista] = useState(lerVista)
  const verComo = (p: Partial<typeof vista>) => setVista((v) => {
    const n = { ...v, ...p }
    try { localStorage.setItem('lei-quadrados-v2', JSON.stringify({ on: n.quadrados, cob: n.cobrados, ordem: n.ordem })) } catch { /* modo privado */ }
    return n
  })
  const [exportando, setExportando] = useState(false)
  const nFiltros = [banca, de, ate, cargoUrl, params.revisar].filter(Boolean).length
  const nomeCurto = N ? N.sigla || N.nome : ''
  const resumoFiltros = [banca && (NOMES_BANCA[banca] ?? banca), de && ate ? (de === ate ? de : `${de}–${ate}`) : de ? `desde ${de}` : ate ? `até ${ate}` : '', cargoUrl.trim(),
    C && `${fmt(C.comArtigo)} questões com artigo identificado`].filter(Boolean).join(' · ')

  const painel = N && (art || semArtigo) ? (art ? <PainelArtigo norma={id} artigo={art} filtro={filtro} aoAbrir={abrir} teclado={!exportando} /> : <PainelSemArtigo norma={id} nome={nomeCurto} filtro={filtro} />) : null
  const tituloPainel = art ? `Art. ${art} · ${nomeCurto}` : 'Sem artigo identificado'

  return (
    <div className="bancada">
      <div className="bancada-cab">
        <div className="bancada-linha1">
          <h1>Mapa das leis</h1>
          <EscolherLei lista={lista} atual={lista.find((n) => n.id === id)} aoEscolher={(n) => mudar({ norma: n, art: '', sem: '' }, false)} />
          <button className="btn filtros-alterna" aria-expanded={filtrosAbertos} onClick={() => setFiltrosAbertos((v) => !v)}><Icone nome="filtro" tamanho={16} /> Filtros{nFiltros ? ` (${nFiltros})` : ''}</button>
        </div>
        <div className="filtros" data-aberto={filtrosAbertos || faixa !== 'estreito'}>
          <div className="campo"><label htmlFor="l-banca">Banca</label><select id="l-banca" className="selecao" value={banca} onChange={(e) => mudar({ banca: e.target.value })}>
            <option value="">Todas</option>{bancas.map((b) => <option key={b} value={b}>{NOMES_BANCA[b] ?? b}</option>)}</select></div>
          <div className="campo curto"><label htmlFor="l-de">De</label><select id="l-de" className="selecao" value={de} onChange={(e) => mudar({ de: e.target.value })}><option value="">Início</option>{anos.map((a) => <option key={a}>{a}</option>)}</select></div>
          <div className="campo curto"><label htmlFor="l-ate">Até</label><select id="l-ate" className="selecao" value={ate} onChange={(e) => mudar({ ate: e.target.value })}><option value="">Hoje</option>{anos.map((a) => <option key={a}>{a}</option>)}</select></div>
          <div className="campo"><label htmlFor="l-cargo">Cargo</label><input id="l-cargo" className="entrada" type="search" value={cargoUrl} onChange={(e) => mudar({ cargo: e.target.value })} placeholder="ex.: juiz" /></div>
          <label className="marca-linha"><input type="checkbox" checked={filtro.sugestoes} onChange={(e) => mudar({ revisar: e.target.checked ? '1' : '' })} /> Incluir sugestões</label>
          {nFiltros > 0 && <button className="btn btn-fantasma" onClick={() => mudar({ banca: '', de: '', ate: '', cargo: '', revisar: '' })}>Limpar filtros</button>}
        </div>
      </div>

      <div className="lei-mesa">
        <div className="lei-mapa" tabIndex={-1}>
          {normas.erro && <FaixaErro aoTentar={normas.recarregar}>Não consegui ler as leis: {normas.erro}</FaixaErro>}
          {lei.erro && <FaixaErro aoTentar={lei.recarregar}>Não consegui abrir esta lei: {lei.erro}</FaixaErro>}
          {normas.dados && !lista.length && <Vazio titulo="Nenhuma lei no banco ainda" centro acao={<a className="btn" href={link('painel', {})}>Ir para o Painel</a>}>Busque provas novas: as leis citadas são baixadas junto.</Vazio>}
          {!N && !lei.erro && !normas.erro && (!normas.dados || lista.length > 0) && <Esqueletos n={5} altura={110} />}
          {N && C && <>
            <div className="kpis">
              <div className="painel kpi"><b>{fmt(C.daLei)}</b><span>questões cobram a lei</span></div>
              <div className="painel kpi"><b>{fmt(C.comArtigo)}</b><span>com artigo identificado</span></div>
              <div className="painel kpi"><b>{fmt(C.porArt.size)}</b><span>de {fmt(N.artigos.length)} artigos já cobrados</span></div>
              <div className="painel kpi"><b>{fmt(C.desat.size)}</b><span>artigos que mudaram depois de alguma prova</span></div>
            </div>
            <section className="painel lei-bloco" aria-labelledby="lei-nome">
              <div className="lei-topo"><h2 id="lei-nome">{N.sigla ? `${N.sigla} · ` : ''}{N.nome}</h2>
                <span className="lei-botoes">
                  {N.url && <a className="btn btn-fantasma" href={N.url} target="_blank" rel="noreferrer"><Icone nome="externo" tamanho={16} /> Planalto</a>}
                  <button className="btn" onClick={() => setExportando(true)}><Icone nome="baixar" tamanho={16} /> Exportar imagem</button></span></div>
              <div className="lei-legenda">
                <span>Questões por artigo</span><span className="rampa"><span>0</span><i className="n0" />{[1, 2, 3, 4, 5].map((n) => <i key={n} className={`n${n}`} />)}<span>{fmt(C.max)}</span></span>
                <span><i className="revogado">1</i> revogado</span><span><i className="ponto-desat" /> mudou depois da prova</span>
              </div>
              <div className="lei-vista">
                <div className="seg" role="tablist" aria-label="Como ver a lei">
                  <button role="tab" aria-selected={!vista.quadrados} onClick={() => verComo({ quadrados: false })}>Por seção</button>
                  <button role="tab" aria-selected={vista.quadrados} onClick={() => verComo({ quadrados: true })}>Só os quadrados</button></div>
                {vista.quadrados ? <>
                  <label className="marca-linha"><input type="checkbox" checked={vista.cobrados} onChange={(e) => verComo({ cobrados: e.target.checked })} /> Esconder os nunca cobrados</label>
                  <label className="marca-linha"><input type="checkbox" checked={vista.ordem === 'qtd'} onChange={(e) => verComo({ ordem: e.target.checked ? 'qtd' : 'lei' })} /> Mais cobrados primeiro</label></>
                  : <button className="btn btn-fantasma" onClick={() => setFechadas(fechadas.size ? new Set() : new Set(N.artigos.map((a) => a.s)))}>{fechadas.size ? 'Abrir todas as seções' : 'Fechar todas as seções'}</button>}
              </div>
              {vista.quadrados ? <Quadrados N={N} C={C} vista={vista} sel={art} aoAbrir={abrir} />
                : <Secoes N={N} C={C} fechadas={fechadas} sel={art} aoAbrir={abrir} alternar={(s) => setFechadas((v) => { const n = new Set(v); if (n.has(s)) n.delete(s); else n.add(s); return n })} />}
            </section>
            <MaisCobrados N={N} C={C} sel={art} aoAbrir={abrir} sugestoes={filtro.sugestoes} />
            {C.daLei > C.comArtigo && <section className="painel lei-bloco"><h3>Sem artigo identificado</h3>
              <p className="sec suave">{plural(C.daLei - C.comArtigo)} {C.daLei - C.comArtigo === 1 ? 'cobra' : 'cobram'} esta lei, mas o artigo ainda não foi identificado.</p>
              <div><button className="btn" onClick={() => mudar({ sem: '1', art: '' })}>Ver estas questões</button></div></section>}
          </>}
        </div>
        {faixa === 'largo' && <aside className="lei-painel" aria-label={painel ? tituloPainel : 'Artigo'}>
          {painel ? <><div className="lei-painel-cab"><h2>{tituloPainel}</h2><button className="btn btn-fantasma btn-icone" onClick={fechar} aria-label="Fechar o artigo"><Icone nome="fechar" /></button></div><div className="lei-painel-corpo">{painel}</div></>
            : <div className="vazio-detalhe"><Icone nome="lei" tamanho={32} /><h2>Escolha um artigo</h2><p className="sec">Aqui aparecem o texto do artigo e as questões que o cobram.</p></div>}
        </aside>}
      </div>
      {faixa !== 'largo' && painel && !exportando && <Lateral larga titulo={tituloPainel} aoFechar={fechar}>{painel}</Lateral>}
      {exportando && N && C && <Exportar N={N} C={C} subtitulo={resumoFiltros} aoFechar={() => setExportando(false)} />}
    </div>
  )
}

function EscolherLei({ lista, atual, aoEscolher }: { lista: NormaMapa[]; atual?: NormaMapa; aoEscolher: (id: string) => void }) {
  const nome = atual ? rotulo(atual) : ''
  const [texto, setTexto] = useState(nome)
  const [erro, setErro] = useState(false)
  useEffect(() => { setTexto(nome); setErro(false) }, [nome])
  function escolher(v: string, final: boolean) {
    const t = v.trim(); if (!t) { if (final) setTexto(nome); return }
    const exata = lista.find((n) => rotulo(n) === t || n.id === t)
    const n = exata ?? (final ? lista.find((x) => `${x.nome} ${x.sigla ?? ''} ${x.id}`.toLowerCase().includes(t.toLowerCase())) : undefined)
    if (n) { setErro(false); if (n.id !== atual?.id) aoEscolher(n.id); else if (final) setTexto(nome) } else if (final) setErro(true)
  }
  return (
    <div className="campo escolher-lei"><label htmlFor="l-lei" className="so-leitor">Lei</label>
      <div className="busca"><Icone nome="busca" tamanho={16} />
        <input id="l-lei" className="entrada" list="l-leis" autoComplete="off" value={texto} placeholder="Lei: constituição, CPC, 8.112…" aria-invalid={erro} aria-describedby={erro ? 'l-lei-erro' : undefined}
          onFocus={(e) => e.currentTarget.select()} onChange={(e) => { setTexto(e.target.value); setErro(false); escolher(e.target.value, false) }}
          onBlur={() => escolher(texto, true)} onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); if (e.key === 'Escape') setTexto(nome) }} />
        <datalist id="l-leis">{lista.map((n) => <option key={n.id} value={rotulo(n)} />)}</datalist></div>
      {erro && <span id="l-lei-erro" className="meta" role="alert" style={{ color: 'var(--erro)' }}>Nenhuma lei com esse nome. Tente a sigla ou o número.</span>}
    </div>
  )
}

function Celula({ N, C, i, sel, aoAbrir, grande }: { N: Estrutura; C: Contas; i: number; sel: boolean; aoAbrir: (a: string) => void; grande?: boolean }) {
  const a = N.artigos[i], n = C.porArt.get(i) ?? 0, d = C.desat.has(i)
  const nome = `Art. ${a.a}${a.r ? ` (${a.r})` : ''}: ${plural(n)}${a.v ? '' : ', revogado'}${d ? ', mudou depois da prova' : ''}`
  return <button type="button" className={`cel n${nivel(n, C.max)} ${a.v ? '' : 'revogado'}`} aria-pressed={sel} aria-label={nome} title={nome} onClick={() => aoAbrir(a.a)}>
    {grande ? <>Art. {a.a}<small>{plural(n)}</small></> : a.a}{d && <i className="ponto-desat" />}</button>
}

function Quadrados({ N, C, vista, sel, aoAbrir }: { N: Estrutura; C: Contas; vista: ReturnType<typeof lerVista>; sel: string; aoAbrir: (a: string) => void }) {
  const n = (i: number) => C.porArt.get(i) ?? 0
  const idxs = N.artigos.map((_, i) => i).filter((i) => !vista.cobrados || n(i))
  if (vista.ordem === 'qtd') idxs.sort((x, y) => n(y) - n(x))
  if (!idxs.length) return <Vazio titulo="Nenhum artigo cobrado com estes filtros">Tire algum filtro ou inclua as sugestões.</Vazio>
  return <div className="quadrados">{idxs.map((i) => <Celula key={i} {...{ N, C, i, aoAbrir }} sel={sel === N.artigos[i].a} grande />)}</div>
}

function Secoes({ N, C, fechadas, sel, aoAbrir, alternar }: { N: Estrutura; C: Contas; fechadas: Set<number>; sel: string; aoAbrir: (a: string) => void; alternar: (s: number) => void }) {
  const grupos = useMemo(() => {
    const g = new Map<number, number[]>()
    N.artigos.forEach((a, i) => { const l = g.get(a.s); if (l) l.push(i); else g.set(a.s, [i]) })
    return [...g].sort(([x], [y]) => +(x < 0) - +(y < 0) || x - y)
  }, [N])
  return <div className="lei-secoes">{grupos.map(([s, idxs]) => {
    const fechada = fechadas.has(s)
    return <div key={s} className="lei-secao">
      <button type="button" className="lei-secao-cab" aria-expanded={!fechada} onClick={() => alternar(s)}>
        <span className="seta" aria-hidden="true"><Icone nome="dir" tamanho={16} /></span>
        <span className="nome">{s < 0 ? 'Fora do texto baixado (artigo citado que não aparece na lei atual)' : N.secoes[s] || 'Início da lei'}</span>
        <span className="meta num">{plural(C.qSecao.get(s) ?? 0)} · {idxs.filter((i) => C.porArt.has(i)).length} de {idxs.length} artigos</span></button>
      {!fechada && <div className="celulas">{idxs.map((i) => <Celula key={i} {...{ N, C, i, aoAbrir }} sel={sel === N.artigos[i].a} />)}</div>}
    </div>
  })}</div>
}

function MaisCobrados({ N, C, sel, aoAbrir, sugestoes }: { N: Estrutura; C: Contas; sel: string; aoAbrir: (a: string) => void; sugestoes: boolean }) {
  const top = [...C.porArt].sort((x, y) => y[1] - x[1]).slice(0, 15)
  return (
    <section className="painel" aria-labelledby="h-top"><div className="painel-cab"><h3 id="h-top">Artigos mais cobrados</h3>{sugestoes && top.length > 0 && <span className="meta">parte clara: sugestões</span>}</div>
      {!top.length ? <Vazio titulo="Nenhum artigo com estes filtros" /> : <div className="rank" style={{ marginTop: 8 }}>{top.map(([i, n]) => {
        const ok = C.okArt.get(i) ?? 0, a = N.artigos[i]
        return <button key={i} className="rank-linha" aria-pressed={sel === a.a} onClick={() => aoAbrir(a.a)}><b>Art. {a.a}{a.r ? <span className="suave" style={{ fontWeight: 400 }}> · {a.r}</span> : null}</b><span className="valor">{fmt(n)}</span>
          <span className="fio" style={{ display: 'flex' }}><span style={{ width: `${(100 * ok) / C.max}%` }} /><span style={{ width: `${(100 * (n - ok)) / C.max}%`, opacity: 0.4 }} /></span></button>
      })}</div>}
    </section>
  )
}

// ───────────────────────────────────────────────────────── painel do artigo

function passaQuestao(q: QuestaoLei, f: Filtro) {
  if (!f.sugestoes && q.status && q.status !== 'ok') return false
  return !q.aplicacoes.length || q.aplicacoes.some((a) => (!f.banca || a.banca === f.banca) && (a.ano == null || (a.ano >= f.de && a.ano <= f.ate)) && (!f.cargo || (a.cargo ?? '').toLowerCase().includes(f.cargo)))
}

function PainelArtigo({ norma, artigo, filtro, aoAbrir, teclado }: { norma: string; artigo: string; filtro: Filtro; aoAbrir: (a: string) => void; teclado: boolean }) {
  const { dados: r, erro, recarregar } = useCarregar(() => apiLeis.artigo(norma, artigo), [norma, artigo])
  const topo = useRef<HTMLDivElement>(null)
  const [antigas, setAntigas] = useState(false)
  useEffect(() => { topo.current?.closest('.lateral-corpo, .lei-painel-corpo')?.scrollTo(0, 0) }, [norma, artigo])
  useTecla(teclado && !!r, (e) => {
    if (digitando(e) || e.ctrlKey || e.metaKey || e.altKey) return
    if (e.key === 'ArrowRight' && r?.proximo) aoAbrir(r.proximo)
    else if (e.key === 'ArrowLeft' && r?.anterior) aoAbrir(r.anterior)
  })
  if (erro) return <div ref={topo}><FaixaErro aoTentar={recarregar}>Não consegui abrir o artigo: {erro}</FaixaErro></div>
  if (!r) return <div ref={topo}><Esqueletos n={3} altura={90} /></div>
  const nAntigas = r.dispositivos.some((d) => d.vigente) ? r.dispositivos.filter((d) => !d.vigente).length : 0 // tudo revogado: mostra tudo
  const texto = r.dispositivos.filter((d) => d.vigente || antigas || !nAntigas)
  const qs = r.questoes.filter((q) => passaQuestao(q, filtro))
  const sugestoes = filtro.sugestoes ? 0 : r.questoes.filter((q) => q.status !== 'ok').length
  const fora = r.questoes.length - qs.length - sugestoes
  return (
    <>
      <div className="leitor-nav" ref={topo}>
        <button className="btn" disabled={!r.anterior} onClick={() => aoAbrir(r.anterior!)} aria-label={`Artigo anterior${r.anterior ? `: ${r.anterior}` : ''}`} title="Artigo anterior (←)"><Icone nome="esq" tamanho={16} />{r.anterior ? `Art. ${r.anterior}` : ''}</button>
        <button className="btn" disabled={!r.proximo} onClick={() => aoAbrir(r.proximo!)} aria-label={`Próximo artigo${r.proximo ? `: ${r.proximo}` : ''}`} title="Próximo artigo (→)">{r.proximo ? `Art. ${r.proximo}` : ''}<Icone nome="dir" tamanho={16} /></button>
        {r.url && <a className="btn btn-fantasma" href={r.url} target="_blank" rel="noreferrer"><Icone nome="externo" tamanho={16} /> Planalto</a>}
      </div>
      {(r.secao || r.rubrica) && <p className="sec suave">{[r.secao, r.rubrica].filter(Boolean).join(' · ')}</p>}
      <div className="texto-prova texto-apoio dispositivos">{texto.length ? texto.map((d, i) => <div key={i}>{d.vigente ? d.texto : <s>{d.texto}</s>}{d.nota && <small>{d.nota}</small>}</div>) : 'Este artigo não está no texto baixado desta lei.'}</div>
      {nAntigas > 0 && <div><button className="btn btn-fantasma" aria-expanded={antigas} onClick={() => setAntigas((v) => !v)}>{antigas ? 'Esconder a redação antiga' : `Mostrar a redação antiga (${fmt(nAntigas)} ${nAntigas === 1 ? 'trecho' : 'trechos'})`}</button></div>}
      <h3>{plural(qs.length)} {qs.length === 1 ? 'cobra' : 'cobram'} este artigo</h3>
      {(sugestoes > 0 || fora > 0) && <p className="sec suave" style={{ marginTop: -8 }}>{[sugestoes ? `${plural(sugestoes)} ainda não ${sugestoes === 1 ? 'confirmada' : 'confirmadas'}: marque “Incluir sugestões” para ver` : '', fora > 0 ? `${fmt(fora)} fora dos filtros` : ''].filter(Boolean).join('; ')}.</p>}
      {qs.map((q) => <CartaoQuestao key={q.id} q={q} />)}
      {r.questoes.length >= 200 && <p className="meta">Mostrando as 200 primeiras.</p>}
    </>
  )
}

function PainelSemArtigo({ norma, nome, filtro }: { norma: string; nome: string; filtro: Filtro }) {
  const { dados: r, erro, recarregar } = useCarregar(() => apiLeis.semArtigo(norma), [norma])
  if (erro) return <FaixaErro aoTentar={recarregar}>Não consegui abrir a lista: {erro}</FaixaErro>
  if (!r) return <Esqueletos n={4} altura={110} />
  const qs = r.questoes.filter((q) => passaQuestao(q, filtro))
  return (
    <>
      <p className="sec suave">Estas questões cobram {nome}, mas falta o artigo. Abra na revisão e use “Procurar o artigo certo na lei”: cada artigo confirmado também ensina o sistema.</p>
      {qs.map((q) => <CartaoQuestao key={q.id} q={{ ...q, fonte: FONTE_LEI[q.fonte] ?? q.fonte }} />)}
      {!qs.length && <Vazio titulo="Nenhuma com estes filtros" />}
      {r.total > r.questoes.length && <p className="meta">Mostrando {fmt(r.questoes.length)} de {fmt(r.total)}.</p>}
    </>
  )
}

function CartaoQuestao({ q }: { q: QuestaoLei }) {
  const [tudo, setTudo] = useState(false)
  const d = q.desatualizada
  return (
    <article className="sugestao">
      <div className="meta">{q.aplicacoes.map((a, i) => <div key={i}>{comAno(a.concurso, a.ano)}{a.cargo ? ` · ${a.cargo}` : ''}</div>)}</div>
      {tudo && q.apoio && <div className="texto-prova texto-apoio">{q.apoio}</div>}
      <p className={`texto-prova ${tudo ? '' : 'trecho'}`}>{q.enunciado}</p>
      {q.correta && <p className={`sec ${tudo ? '' : 'trecho'}`}><b style={{ fontWeight: 500 }}>Correta:</b> {q.correta}</p>}
      {d && <div className="sinal aviso"><Icone nome="aviso" tamanho={16} /><span>Artigo {d.motivo === 'revogado' ? 'revogado' : 'alterado'} em {d.ano_mudanca}{d.alterado_por ? ` (${d.alterado_por})` : ''}{d.dispositivos ? `: ${d.dispositivos}` : ''}. A prova é de {d.ano_prova}: confira se o gabarito ainda vale.</span></div>}
      <div className="item-rod"><Chip tom={q.status === 'ok' ? 'ok' : 'aviso'}>{q.status === 'ok' ? 'Confiável' : 'Sugestão'}</Chip><Chip>{NOMES_FONTE[q.fonte] ?? q.fonte}</Chip>{q.revisado && <Chip tom="ok">Revisado por você</Chip>}</div>
      <div className="sugestao-acoes"><button className="btn btn-fantasma" aria-expanded={tudo} onClick={() => setTudo((v) => !v)}>{tudo ? 'Ver menos' : 'Ver tudo'}</button>
        <a className="btn btn-fantasma" href={link('revisao', { id: q.id })}>Abrir na revisão</a></div>
    </article>
  )
}

// ───────────────────────────────────────────────────────── exportar imagem

function Exportar({ N, C, subtitulo, aoFechar }: { N: Estrutura; C: Contas; subtitulo: string; aoFechar: () => void }) {
  const aviso = useAviso()
  const tela = useRef<HTMLCanvasElement>(null)
  const [ordemEscolhida, setOrdemEscolhida] = useState(false)
  const [o, setO] = useState<OpcoesImagem>(() => ({ formato: '1080x1350', quais: 'todos', ordem: 'lei', tema: 'escuro', numeros: true, posicao: false,
    titulo: `Mapa dos artigos cobrados — ${N.sigla || N.nome}`, subtitulo, rodape: localStorage.getItem('lei-rodape') ?? '' }))
  const [pequenos, setPequenos] = useState(0)
  const por = (p: Partial<OpcoesImagem>) => setO((v) => ({ ...v, ...p }))
  useEffect(() => {
    let vivo = true
    const pintar = () => { if (vivo && tela.current) setPequenos(desenharMapa(tela.current, N, C, o)) }
    pintar(); document.fonts?.load('600 20px "IBM Plex Sans"').then(pintar, () => {})
    return () => { vivo = false }
  }, [N, C, o])
  const imagem = () => new Promise<Blob>((ok, falha) => tela.current!.toBlob((b) => (b ? ok(b) : falha(new Error('o navegador não gerou a imagem'))), 'image/png'))
  async function baixar() {
    try {
      const a = document.createElement('a'); a.href = URL.createObjectURL(await imagem()); a.download = nomeArquivo(N, o.formato)
      document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove() }, 1000)
      aviso('Imagem salva na pasta de downloads')
    } catch (e) { aviso(`Não consegui gerar a imagem: ${(e as Error).message}`, { erro: true }) }
  }
  async function copiar() {
    try { await navigator.clipboard.write([new ClipboardItem({ 'image/png': await imagem() })]); aviso('Imagem copiada: cole no app ou no editor de vídeo') }
    catch { aviso('O navegador não deixou copiar. Use “Baixar imagem”.', { erro: true }) }
  }
  return (
    <Lateral larga titulo="Exportar imagem do mapa" sub={N.sigla || N.nome} aoFechar={aoFechar}
      rodape={<><button className="btn" onClick={copiar}>Copiar imagem</button><button className="btn btn-primario" onClick={baixar}><Icone nome="baixar" tamanho={16} /> Baixar imagem</button></>}>
      <div className="exp-previa"><canvas ref={tela} role="img" aria-label={`Prévia: ${o.titulo}`} /></div>
      {pequenos > 0 && <div className="sinal aviso"><Icone nome="aviso" tamanho={16} /><span>São {fmt(pequenos)} artigos e os quadrados ficaram pequenos: no celular pode não dar para ler. Prefira o vídeo em 4K ou só os mais cobrados.</span></div>}
      <div className="exp-campos">
        <div className="campo"><label htmlFor="e-formato">Formato</label><select id="e-formato" className="selecao" value={o.formato} onChange={(e) => por({ formato: e.target.value })}>{FORMATOS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></div>
        <div className="campo"><label htmlFor="e-quais">Artigos</label><select id="e-quais" className="selecao" value={o.quais}
          onChange={(e) => por({ quais: e.target.value, ...(ordemEscolhida ? {} : { ordem: e.target.value.startsWith('top') ? 'qtd' : 'lei' }) })}>
          <option value="todos">Todos os artigos da lei</option><option value="top20">Os 20 mais cobrados</option><option value="top30">Os 30 mais cobrados</option><option value="top50">Os 50 mais cobrados</option><option value="cobrados">Só os já cobrados</option></select></div>
        <div className="campo"><label htmlFor="e-ordem">Ordem</label><select id="e-ordem" className="selecao" value={o.ordem} onChange={(e) => { setOrdemEscolhida(true); por({ ordem: e.target.value as 'lei' | 'qtd' }) }}><option value="lei">Na ordem da lei</option><option value="qtd">Mais cobrados primeiro</option></select></div>
        <div className="campo"><label htmlFor="e-tema">Tema</label><select id="e-tema" className="selecao" value={o.tema} onChange={(e) => por({ tema: e.target.value as 'claro' | 'escuro' })}><option value="escuro">Escuro</option><option value="claro">Claro</option></select></div>
        <label className="marca-linha"><input type="checkbox" checked={o.numeros} onChange={(e) => por({ numeros: e.target.checked })} /> Mostrar o nº de questões</label>
        <label className="marca-linha"><input type="checkbox" checked={o.posicao} onChange={(e) => por({ posicao: e.target.checked })} /> Mostrar a posição (1º, 2º…)</label>
        <div className="campo largo"><label htmlFor="e-titulo">Título</label><textarea id="e-titulo" className="area" style={{ minHeight: 60 }} value={o.titulo} onChange={(e) => por({ titulo: e.target.value })} /></div>
        <div className="campo largo"><label htmlFor="e-sub">Subtítulo</label><textarea id="e-sub" className="area" style={{ minHeight: 60 }} value={o.subtitulo} onChange={(e) => por({ subtitulo: e.target.value })} /></div>
        <div className="campo largo"><label htmlFor="e-rodape">Rodapé (seu @ ou site)</label><input id="e-rodape" className="entrada" value={o.rodape} placeholder="@seuperfil" onChange={(e) => { por({ rodape: e.target.value }); try { localStorage.setItem('lei-rodape', e.target.value) } catch { /* modo privado */ } }} /></div>
      </div>
    </Lateral>
  )
}
