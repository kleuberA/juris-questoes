import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { apiConf, NOMES_FONTE } from './api'
import {
  apiRevisao, type ArtigoLido, type Busca, type Decisao, type ItemFila, type Metricas, type OpcoesRevisao,
  type QuestaoRevisao, type Sugestao,
} from './apiArtigos'
import { digitando, useAtrasado, useCarregar, useFaixa, useTecla } from './hooks'
import { Icone } from './icones'
import { useRota, type Params } from './rota'
import { Chip, comAno, Esqueletos, FaixaErro, fmt, Lateral, NOMES_BANCA, useAviso, Vazio } from './ui'

// Revisão de artigos — pattern "Split pane": fila à esquerda; à direita a questão e, ao lado dela, os artigos para decidir.
// As decisões mandam no mapa e, na ordem aleatória, medem a precisão de cada fonte (provas/revisao.py).

const PADRAO: Params = { situacao: 'pendentes', ordem: 'aleatoria' }
const CHAVES = ['situacao', 'ordem', 'status', 'fonte', 'norma', 'banca', 'ano', 'disciplina', 'cargo', 'desatualizada']
const MOTIVO_FUNCAO: Record<string, string> = {
  tipificacao: 'o artigo só dá nome ao fato do caso (o crime), e a pergunta não fala dele', outra_lei: 'o comando pergunta por outra lei',
  resposta_outro: 'a alternativa certa transcreve outro artigo', narrativa: 'citado no meio do caso narrado', parenteses: 'citado entre parênteses no caso',
  rank_fora: 'o texto do artigo não tem a ver com a pergunta', rank_1_9: 'outros artigos combinam mais com a pergunta',
  apresenta: 'só apresenta a lei ("regulamenta os arts.")', fundamento: 'fundamento de um ato do caso narrado', faixa: 'faixa de artigos sem um apontado',
}
const PAPEL: Record<string, string> = { apoio: 'no texto de apoio', enunciado: 'no enunciado', correta: 'na alternativa certa', distrator: 'numa alternativa errada', alternativa: 'numa alternativa' }
const nomeFonte = (f: string) => NOMES_FONTE[f] ?? f
const msg = (e: unknown) => (e instanceof Error ? e.message : String(e))
/** Clique do mouse não deixa o foco no botão: senão o Enter seguinte repetiria o botão em vez de salvar. */
const soltar = (e: React.MouseEvent<HTMLElement>) => { if (e.detail > 0) e.currentTarget.blur() }

function sementeSalva() {
  let s = Number(localStorage.getItem('rev-semente') || 0)
  if (!s) { s = 1 + Math.floor(Math.random() * 1e6); try { localStorage.setItem('rev-semente', String(s)) } catch { /* modo privado */ } }
  return s
}

const semAcento = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
/** Marca as palavras em comum pelo mesmo radical do servidor: sem acento, 7 primeiras letras. */
function realce(texto: string, termos?: string[]): ReactNode {
  if (!termos?.length) return texto
  const set = new Set(termos)
  return texto.split(/(\p{L}+)/u).map((p, i) => {
    const s = i % 2 ? semAcento(p) : ''
    return s.length > 2 && set.has(s.slice(0, 7)) ? <mark key={i}>{p}</mark> : p
  })
}

export function Revisao({ params }: { params: Params }) {
  const { mudar } = useRota()
  const faixa = useFaixa()
  const aviso = useAviso()
  const [semente] = useState(sementeSalva)
  const filtros = useMemo(() => Object.fromEntries(CHAVES.map((k) => [k, params[k] ?? PADRAO[k] ?? ''])) as Params, [params])
  const chave = JSON.stringify(filtros)
  const sel = params.id ?? ''
  const emLote = params.lote_norma && params.lote_artigo ? { norma: params.lote_norma, artigo: params.lote_artigo } : null
  const opcoes = useCarregar(() => apiRevisao.opcoes(), []).dados
  const [metricas, setMetricas] = useState<Metricas | null>(null)
  const [painel, setPainel] = useState<null | 'precisao' | 'lote' | 'ajuda'>(null)
  const [filtrosAbertos, setFiltrosAbertos] = useState(false)
  const [mais, setMais] = useState(false)
  useEffect(() => { apiRevisao.metricas().then(setMetricas, () => {}) }, [])

  // fila (acumula páginas de 100)
  const [fila, setFila] = useState<ItemFila[]>([])
  const [total, setTotal] = useState(0)
  const [carregando, setCarregando] = useState(true)
  const [erro, setErro] = useState<string | null>(null)
  const ordem = useRef(0)
  const buscarFila = useCallback(async (inicio: number, feitas = 0): Promise<ItemFila[]> => {
    const minha = ++ordem.current
    setCarregando(true); setErro(null)
    try {
      const f = JSON.parse(chave) as Params
      const r = await apiRevisao.fila({ ...f, situacao: f.situacao === 'todas' ? '' : f.situacao, semente, inicio, limite: 100 })
      if (minha !== ordem.current) return []
      setTotal(r.total + feitas)
      setFila((v) => (inicio ? [...v, ...r.itens.filter((n) => !v.some((o) => o.id === n.id))] : r.itens))
      return r.itens
    } catch (e) { if (minha === ordem.current) setErro(msg(e)); return [] }
    finally { if (minha === ordem.current) setCarregando(false) }
  }, [chave, semente])
  useEffect(() => { setFila([]); buscarFila(0) }, [buscarFila])

  const abrir = useCallback((id: string, empurrar = false) => mudar({ id, lote_norma: '', lote_artigo: '' }, !empurrar), [mudar])
  useEffect(() => { if (!sel && !emLote && fila.length && faixa !== 'estreito') abrir(fila[0].id) }, [sel, emLote, fila, faixa, abrir])
  useEffect(() => { if (sel) document.getElementById(`rev-${sel}`)?.scrollIntoView({ block: 'nearest' }) }, [sel])

  const filtrar = (p: Params) => mudar({ ...p, id: '', lote_norma: '', lote_artigo: '' })
  const [disciplina, setDisciplina] = useState(filtros.disciplina)
  const [cargo, setCargo] = useState(filtros.cargo)
  const disc = useAtrasado(disciplina.trim(), 350), carg = useAtrasado(cargo.trim(), 350)
  useEffect(() => { if (disc !== filtros.disciplina || carg !== filtros.cargo) filtrar({ disciplina: disc, cargo: carg }) }, [disc, carg]) // eslint-disable-line react-hooks/exhaustive-deps

  /** Próxima questão a decidir depois desta; `feitas` já conta a que acabou de ser salva. */
  async function proxima(feita?: string) {
    const serve = (x: ItemFila) => x.id !== feita && (!x.revisada || filtros.situacao !== 'pendentes')
    const i = fila.findIndex((x) => x.id === sel)
    let alvo = fila.slice(i + 1).find(serve)
    if (!alvo && fila.length < total) {
      // "a revisar" encolhe a cada gravação: a página seguinte começa depois das que ainda estão pendentes
      const jaFeitas = filtros.situacao === 'pendentes' ? fila.filter((x) => x.revisada || x.id === feita).length : 0
      const tidos = new Set(fila.map((x) => x.id))
      alvo = (await buscarFila(fila.length - jaFeitas, jaFeitas)).find((x) => !tidos.has(x.id) && serve(x))
    }
    if (alvo) abrir(alvo.id); else aviso('Fim da fila')
  }
  async function desfazer() {
    try {
      const r = await apiRevisao.desfazer()
      setMetricas(r.metricas)
      const revisada = !!r.questao && (r.questao.sem_artigo || r.questao.sugestoes.some((s) => s.decisao))
      setFila((v) => v.map((x) => (x.id === r.id ? { ...x, revisada } : x)))
      setVersao((v) => v + 1); abrir(r.id); aviso('Desfeito: a questão voltou como estava')
    } catch (e) { aviso(msg(e) === 'nada para desfazer' ? 'Nada para desfazer' : `Não consegui desfazer: ${msg(e)}`, { erro: msg(e) !== 'nada para desfazer' }) }
  }
  const [versao, setVersao] = useState(0)
  useTecla(!painel, (e) => {
    if (digitando(e)) return
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); desfazer() }
    else if (e.key === '?') { e.preventDefault(); setPainel('ajuda') }
  })

  const ativos = CHAVES.filter((k) => (params[k] ?? '') !== '' && params[k] !== PADRAO[k]).length
  const aberto = !!sel || !!emLote
  const feitas = filtros.situacao === 'pendentes' ? fila.filter((x) => x.revisada).length : 0
  const naFila = total - feitas
  const posicao = fila.findIndex((x) => x.id === sel)
  const seletor = (k: string, rotulo: string, itens: [string, string][]) => (
    <div className="campo"><label htmlFor={`r-${k}`}>{rotulo}</label>
      <select id={`r-${k}`} className="selecao" value={filtros[k]} onChange={(e) => filtrar({ [k]: e.target.value })}>
        {itens.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
      </select></div>
  )

  return (
    <div className="bancada" data-aberto={faixa === 'estreito' && aberto}>
      <div className="bancada-cab">
        <div className="bancada-linha1">
          <h1>Revisão de artigos</h1>
          {metricas && <span className="sec suave rev-resumo">{fmt(metricas.questoes_revisadas)} {metricas.questoes_revisadas === 1 ? 'questão revisada' : 'questões revisadas'}</span>}
          <span className="rev-acoes">
            <button className="btn filtros-alterna" aria-expanded={filtrosAbertos} onClick={() => setFiltrosAbertos((v) => !v)}><Icone nome="filtro" tamanho={16} /> Filtros{ativos ? ` (${ativos})` : ''}</button>
            <button className="btn" onClick={() => setPainel('lote')}>{faixa === 'estreito' ? 'Por artigo' : 'Revisar por artigo'}</button>
            <button className="btn" onClick={() => setPainel('precisao')}>{faixa === 'estreito' ? 'Precisão' : 'Ver precisão'}</button>
            <button className="btn btn-fantasma btn-icone" onClick={desfazer} aria-label="Desfazer a última gravação" title="Desfazer a última gravação (Ctrl+Z)"><Icone nome="desfazer" /></button>
            <button className="btn btn-fantasma btn-icone so-largo" onClick={() => setPainel('ajuda')} aria-label="Atalhos de teclado" title="Atalhos de teclado (?)"><Icone nome="teclado" /></button>
          </span>
        </div>
        <div className="filtros" data-aberto={filtrosAbertos || faixa !== 'estreito'}>
          {seletor('situacao', 'Situação', [['pendentes', 'A revisar'], ['revisadas', 'Já revisadas'], ['todas', 'Todas']])}
          {seletor('ordem', 'Ordem', [['aleatoria', 'Aleatória'], ['cobrados', 'Artigos mais cobrados']])}
          {seletor('norma', 'Lei', [['', 'Todas'], ...(opcoes?.normas ?? []).map((n) => [n.id, `${n.nome} (${fmt(n.n)})`] as [string, string])])}
          {seletor('status', 'Artigo no mapa', [['', 'Todos'], ['ok', 'Confiável'], ['revisar', 'Sugestão']])}
          {seletor('fonte', 'De onde veio', [['', 'Todas'], ...(opcoes?.fontes ?? []).map((f) => [f, nomeFonte(f)] as [string, string])])}
          <button className="btn btn-fantasma filtros-mais-botao" aria-expanded={mais} onClick={() => setMais((v) => !v)}><Icone nome="filtro" tamanho={16} /> {mais ? 'Menos filtros' : 'Mais filtros'}</button>
          {(mais || faixa === 'estreito') && <>
            {seletor('banca', 'Banca', [['', 'Todas'], ...(opcoes?.bancas ?? []).map((b) => [b, NOMES_BANCA[b] ?? b] as [string, string])])}
            {seletor('ano', 'Ano', [['', 'Todos'], ...(opcoes?.anos ?? []).map((a) => [String(a), String(a)] as [string, string])])}
            <div className="campo"><label htmlFor="r-disc">Disciplina</label><input id="r-disc" className="entrada" type="search" value={disciplina} onChange={(e) => setDisciplina(e.target.value)} placeholder="ex.: penal" /></div>
            <div className="campo"><label htmlFor="r-cargo">Cargo</label><input id="r-cargo" className="entrada" type="search" value={cargo} onChange={(e) => setCargo(e.target.value)} placeholder="ex.: delegado" /></div>
            {seletor('desatualizada', 'Lei mudou depois', [['', 'Tanto faz'], ['1', 'Só as que mudaram']])}
          </>}
        </div>
        {ativos > 0 && <div><button className="btn btn-fantasma" style={{ minHeight: 28, padding: '0 8px' }}
          onClick={() => { setDisciplina(''); setCargo(''); filtrar(Object.fromEntries(CHAVES.map((k) => [k, '']))) }}>Limpar filtros ({ativos})</button></div>}
      </div>

      <div className="mesa" data-aberto={aberto}>
        <section className="lista-col" aria-label="Fila de questões">
          <div className="lista-cab"><span>{carregando && !fila.length ? 'Carregando…' : <><b className="num">{fmt(naFila)}</b> {naFila === 1 ? 'questão na fila' : 'questões na fila'}</>}</span></div>
          <div className="lista">
            {erro && <div style={{ padding: 12 }}><FaixaErro aoTentar={() => buscarFila(0)}>Não consegui carregar a fila: {erro}</FaixaErro></div>}
            {carregando && !fila.length && !erro && <Esqueletos n={7} altura={68} />}
            {!carregando && !erro && !fila.length && <Vazio titulo="Nada nesta fila" centro
              acao={<button className="btn" onClick={() => filtrar({ ...Object.fromEntries(CHAVES.map((k) => [k, ''])), situacao: 'todas' })}>Ver todas as questões</button>}>Troque a situação ou tire algum filtro.</Vazio>}
            {fila.map((x) => (
              <button key={x.id} id={`rev-${x.id}`} className="item" aria-current={x.id === sel ? 'true' : undefined} onClick={(e) => { abrir(x.id, faixa === 'estreito'); soltar(e) }}>
                <span className="item-estado" aria-hidden="true">{x.revisada ? <span className="ok"><Icone nome="certo" tamanho={16} /></span> : <span className="ponto" style={{ marginTop: 5, color: 'var(--linha-forte)' }} />}</span>
                <span style={{ minWidth: 0 }}>
                  <span className="item-resumo" style={{ marginTop: 0 }}>{x.revisada && <span className="so-leitor">Revisada. </span>}{x.resumo || '(sem texto)'}</span>
                  <span className="item-rod">{x.artigos.slice(0, 3).map((a) => <Chip key={a.norma + a.artigo} tom={a.status === 'ok' ? 'ok' : 'aviso'} titulo={`Art. ${a.artigo} · ${a.nome}`}><span className="truncar" style={{ maxWidth: 220 }}>Art. {a.artigo} · {a.nome}</span></Chip>)}</span>
                </span>
              </button>
            ))}
            {fila.length < total && !erro && fila.length > 0 && <div className="mais"><button className="btn" disabled={carregando} onClick={() => buscarFila(fila.length - feitas, feitas)}>{carregando ? 'Carregando…' : 'Carregar mais'}</button></div>}
          </div>
        </section>
        <section className="detalhe-col" aria-label={emLote ? 'Revisão por artigo' : 'Questão'}>
          {emLote ? <TelaLote key={`${emLote.norma}|${emLote.artigo}|${versao}`} {...emLote} aoSair={() => { mudar({ lote_norma: '', lote_artigo: '' }); buscarFila(0) }} aoAbrir={abrir} aoSalvar={setMetricas} />
            : sel ? <Decidir key={`${sel}|${versao}`} id={sel} opcoes={opcoes} faixa={faixa} teclado={!painel}
              posicao={posicao >= 0 ? `${fmt(posicao + 1)} de ${fmt(total)}` : undefined}
              aleatoria={filtros.ordem === 'aleatoria' && posicao >= 0} aoVoltar={() => mudar({ id: '' }, false)} aoAbrir={abrir} aoPular={() => proxima()}
              aoLote={(n, a) => mudar({ lote_norma: n, lote_artigo: a, id: '' }, false)}
              aoSalvar={(m) => { setMetricas(m); setFila((v) => v.map((x) => (x.id === sel ? { ...x, revisada: true } : x))); proxima(sel) }} />
            : <div className="vazio-detalhe"><Icone nome="revisao" tamanho={32} /><h2>Escolha uma questão</h2><p className="sec">Você lê a questão, vê o texto da lei e diz se o artigo sugerido é mesmo o cobrado.</p></div>}
        </section>
      </div>

      {painel === 'precisao' && <Precisao m={metricas} aoFechar={() => setPainel(null)} />}
      {painel === 'lote' && <EscolherLote aoFechar={() => setPainel(null)} aoEscolher={(n, a) => { setPainel(null); mudar({ lote_norma: n, lote_artigo: a, id: '' }, false) }} />}
      {painel === 'ajuda' && <Lateral titulo="Atalhos de teclado" aoFechar={() => setPainel(null)}>
        <div className="atalhos" style={{ justifyContent: 'start' }}>{[['↑ ↓', 'escolher o artigo'], ['C', 'é este artigo (certo)'], ['X', 'não é este (errado)'], ['T', 'abrir ou fechar o texto da lei'],
          ['P', 'ver a página do PDF'], ['L', 'procurar na lei'], ['Enter', 'salvar e ir para a próxima'], ['→', 'pular'], ['Ctrl Z', 'desfazer a última gravação']].map(([k, t]) =>
          <div key={k} style={{ display: 'contents' }}><span>{k.split(' ').map((x) => <kbd key={x} style={{ marginRight: 4 }}>{x}</kbd>)}</span><span>{t}</span></div>)}</div></Lateral>}
    </div>
  )
}

// ───────────────────────────────────────────────────────── uma questão

type Marcada = Sugestao & { escolha: Decisao | null; aberto: boolean }

function Decidir({ id, opcoes, faixa, teclado, posicao, aleatoria, aoVoltar, aoAbrir, aoPular, aoLote, aoSalvar }: {
  id: string; opcoes: OpcoesRevisao | null; faixa: string; teclado: boolean; posicao?: string; aleatoria: boolean
  aoVoltar: () => void; aoAbrir: (id: string) => void; aoPular: () => void; aoLote: (norma: string, artigo: string) => void; aoSalvar: (m: Metricas) => void
}) {
  const aviso = useAviso()
  const { dados: q, erro, recarregar } = useCarregar(() => apiRevisao.questao(id), [id])
  const [marcas, setMarcas] = useState<Marcada[]>([])
  const [semArtigo, setSemArtigo] = useState(false)
  const [foco, setFoco] = useState(0)
  const [salvando, setSalvando] = useState(false)
  const [pdf, setPdf] = useState(false)
  const [busca, setBusca] = useState<{ texto: string; vez: number } | null>(null)
  const campo = useRef<HTMLInputElement>(null)
  const questaoRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!q) return
    setMarcas(q.sugestoes.map((s, i) => ({ ...s, escolha: s.decisao, aberto: i === 0 && s.tem_texto })))
    setSemArtigo(q.sem_artigo)
    if (!q.sugestoes.length) setBusca({ texto: '', vez: 1 })
  }, [q])
  useEffect(() => { document.getElementById(`sug-${foco}`)?.scrollIntoView({ block: 'nearest' }) }, [foco])

  const marcar = (i: number, d: Decisao) => { setFoco(i); if (d === 'certo') setSemArtigo(false); setMarcas((v) => v.map((s, k) => (k === i ? { ...s, escolha: s.escolha === d ? null : d } : s))) }
  const alternarTexto = (i: number) => { setFoco(i); setMarcas((v) => v.map((s, k) => (k === i ? { ...s, aberto: !s.aberto } : s))) }
  function esteArtigo(norma: string, nome: string, artigo: string, texto = '') {
    if (!artigo) return
    const i = marcas.findIndex((s) => s.norma === norma && s.artigo === artigo)
    setSemArtigo(false)
    if (i >= 0) { setMarcas((v) => v.map((s, k) => (k === i ? { ...s, escolha: 'certo' } : s))); setFoco(i) }
    else {
      setMarcas((v) => [...v, { norma, nome, artigo, fonte: 'revisado', status: 'ok', no_mapa: false, decisao: null, escolha: 'certo', aberto: false, texto, tem_texto: !!texto, rubrica: null, parecida: null }])
      setFoco(marcas.length)
    }
    aviso(`Art. ${artigo} marcado como certo. Salve para gravar.`)
  }
  const decisoes = marcas.filter((s) => s.escolha).map((s) => ({ norma: s.norma, artigo: s.artigo, decisao: s.escolha as Decisao }))
  const podeSalvar = decisoes.length > 0 || semArtigo
  async function salvar() {
    if (salvando || !q) return
    if (!podeSalvar) { aviso('Marque um artigo como certo ou errado, ou “Não cobra artigo de lei”.'); return }
    setSalvando(true)
    try { const r = await apiRevisao.decidir(id, decisoes, semArtigo, aleatoria); aoSalvar(r.metricas) }
    catch (e) { aviso(`Não consegui salvar: ${msg(e)}`, { erro: true }) }
    finally { setSalvando(false) }
  }
  useTecla(teclado && !!q, (e) => {
    if (digitando(e) || e.ctrlKey || e.metaKey || e.altKey) return
    const n = marcas.length, k = e.key.length === 1 ? e.key.toLowerCase() : e.key
    if (k === 'Enter') { if (!(e.target as HTMLElement).closest('button, a, summary')) { e.preventDefault(); salvar() } }
    else if (k === 'ArrowDown' && n) { e.preventDefault(); setFoco(Math.min(n - 1, foco + 1)) }
    else if (k === 'ArrowUp' && n) { e.preventDefault(); setFoco(Math.max(0, foco - 1)) }
    else if (k === 'c' && n) marcar(foco, 'certo')
    else if (k === 'x' && n) marcar(foco, 'errado')
    else if (k === 't' && n) alternarTexto(foco)
    else if (k === 'p') setPdf((v) => !v)
    else if (k === 'l') { e.preventDefault(); campo.current?.focus(); campo.current?.scrollIntoView({ block: 'center' }) }
    else if (k === 'ArrowRight') aoPular()
  })

  if (erro && !q) return <div style={{ padding: 16 }}><FaixaErro aoTentar={recarregar}>Não consegui abrir a questão: {erro}</FaixaErro></div>
  if (!q) return <div className="detalhe-rolagem"><Esqueletos n={3} altura={120} /></div>
  const ap = q.aplicacao
  const sub = [ap && comAno(ap.concurso, ap.ano), ap?.cargo, q.disciplina].filter(Boolean).join(' · ')
  return (
    <>
      <header className="detalhe-cab">
        <div className="detalhe-id">
          <button className="btn btn-fantasma voltar" onClick={aoVoltar}><Icone nome="esq" /> Fila</button>
          <h2>Questão {ap?.numero ?? ''}</h2>
          {q.anulada && <Chip tom="aviso">Anulada</Chip>}
          <span className="posicao meta num">{posicao}</span>
        </div>
        <div className="detalhe-sub truncar" title={sub}>{sub}</div>
      </header>
      <div className="acoes" role="toolbar" aria-label="Ações da revisão">
        <button className="btn btn-primario" onClick={(e) => { soltar(e); salvar() }} disabled={salvando || !podeSalvar}>{salvando ? 'Salvando…' : 'Salvar e ir à próxima'} <kbd>Enter</kbd></button>
        <button className="btn" onClick={(e) => { soltar(e); aoPular() }}>Pular <kbd>→</kbd></button>
        <label className="marca-linha"><input type="checkbox" checked={semArtigo} onChange={(e) => { setSemArtigo(e.target.checked); if (e.target.checked) setMarcas((v) => v.map((s) => (s.escolha === 'certo' ? { ...s, escolha: null } : s))) }} /> Não cobra artigo de lei</label>
        <span className="sep" />
        {ap && <button className="btn btn-fantasma so-medio" aria-pressed={pdf} onClick={(e) => { soltar(e); setPdf((v) => !v) }}><Icone nome="figura" tamanho={16} /> {pdf ? 'Ver o texto' : 'Ver no PDF'}</button>}
      </div>
      <div className="revisao-corpo">
        <div className="col-texto" ref={questaoRef}>
          {q.desatualizada?.map((x, i) => (
            <div className="sinais" key={i}><div className="sinal aviso"><Icone nome="aviso" tamanho={16} /><span><b style={{ fontWeight: 500 }}>Pode estar desatualizada.</b> O art. {x.artigo} ({x.nome}) {x.motivo === 'revogado' ? `foi revogado em ${x.ano_mudanca}`
              : `mudou em ${x.ano_mudanca}${x.alterado_por ? ` (${x.alterado_por})` : ''}: ${x.dispositivos}`}, depois da prova de {x.ano_prova}. Confira se o gabarito ainda vale.</span></div></div>))}
          {pdf && ap ? <PaginaPdf caderno={ap.caderno_id} numero={ap.numero} /> : <QuestaoTexto q={q} aoProcurar={(texto) => setBusca((b) => ({ texto, vez: (b?.vez ?? 0) + 1 }))} />}
        </div>
        <div className="col-texto">
          <section className="leitura" aria-labelledby="h-sug">
            <h3 id="h-sug">A questão cobra estes artigos?</h3>
            {marcas.length === 0 && <p className="sec suave">Nenhuma sugestão. Procure o artigo abaixo ou marque “Não cobra artigo de lei”.</p>}
            {marcas.map((s, i) => (
              <article key={s.norma + s.artigo} id={`sug-${i}`} className="sugestao" data-foco={i === foco} data-escolha={s.escolha ?? undefined}>
                <h4>Art. {s.artigo} · {s.nome}</h4>
                {s.rubrica && <div className="sec suave">{s.rubrica}</div>}
                <div className="item-rod"><Chip tom={s.status === 'ok' ? 'ok' : 'aviso'}>{s.status === 'ok' ? 'Confiável' : 'Sugestão'}</Chip><Chip>{nomeFonte(s.fonte)}</Chip>{s.no_mapa && <Chip tom="acento">No mapa</Chip>}{s.revisado && <Chip tom="ok">Revisado por você</Chip>}</div>
                {s.parecida && <p className="sec suave">Questão parecida já ligada a este artigo ({Math.round(100 * s.parecida.similaridade)}% igual): <button className="link-texto" onClick={() => aoAbrir(s.parecida!.id)}>{s.parecida.resumo}…</button></p>}
                {s.aberto && <div className="texto-prova texto-apoio texto-lei">{s.tem_texto ? s.texto : 'O texto desta lei ainda não foi baixado. A próxima busca de provas novas baixa.'}</div>}
                <div className="sugestao-acoes">
                  <button className="btn marca-certo" aria-pressed={s.escolha === 'certo'} onClick={(e) => { soltar(e); marcar(i, 'certo') }}><Icone nome="certo" tamanho={16} /> É este</button>
                  <button className="btn marca-errado" aria-pressed={s.escolha === 'errado'} onClick={(e) => { soltar(e); marcar(i, 'errado') }}><Icone nome="fechar" tamanho={16} /> Não é</button>
                  <button className="btn btn-fantasma" aria-expanded={s.aberto} onClick={(e) => { soltar(e); alternarTexto(i) }}>{s.aberto ? 'Fechar texto' : 'Ler o artigo'}</button>
                  <button className="btn btn-fantasma" onClick={() => aoLote(s.norma, s.artigo)} title="Decidir de uma vez todas as questões ligadas a este artigo">Ver todas deste artigo</button>
                </div>
              </article>
            ))}
          </section>
          <Procurar q={q} opcoes={opcoes} pedido={busca} campo={campo} escolhidos={marcas} aoEscolher={esteArtigo} estreito={faixa === 'estreito'} />
        </div>
      </div>
    </>
  )
}

function QuestaoTexto({ q, aoProcurar }: { q: QuestaoRevisao; aoProcurar: (t: string) => void }) {
  const ref = useRef<HTMLElement>(null)
  const [bolha, setBolha] = useState<{ texto: string; x: number; y: number } | null>(null)
  useEffect(() => {        // trecho selecionado -> "Procurar na lei"
    const ver = () => setTimeout(() => {
      const s = getSelection(), t = s?.toString().trim() ?? ''
      if (!s || !s.rangeCount || t.length < 8 || !ref.current?.contains(s.anchorNode)) { setBolha(null); return }
      const r = s.getRangeAt(0).getBoundingClientRect()
      setBolha({ texto: t, x: Math.max(8, Math.min(innerWidth - 180, r.left + r.width / 2 - 80)), y: Math.max(8, r.top - 44) })
    }, 0)
    const sumir = () => setBolha(null)
    document.addEventListener('mouseup', ver); document.addEventListener('touchend', ver); document.addEventListener('scroll', sumir, true)
    return () => { document.removeEventListener('mouseup', ver); document.removeEventListener('touchend', ver); document.removeEventListener('scroll', sumir, true) }
  }, [])
  return (
    <article className="leitura" ref={ref} aria-label="Texto da questão">
      {q.texto_apoio && <details><summary className="sec suave">Texto de apoio</summary><div className="texto-prova texto-apoio" style={{ marginTop: 6 }}>{q.texto_apoio}</div></details>}
      <div className="texto-prova">{q.enunciado}</div>
      <div className="alts">{q.alternativas.map((a) => <div key={a.letra} className={`alt ${a.correta ? 'correta' : ''}`}>
        <span className="letra" aria-label={`Alternativa ${a.letra}${a.correta ? ', gabarito' : ''}`}>{a.letra}</span><span className="texto-prova">{a.texto}</span></div>)}</div>
      {q.citacoes.length > 0 && <div><h3>Citado no texto</h3>
        <ul className="citados">{q.citacoes.map((c, i) => <li key={i}><q>{c.trecho}</q> {c.artigo ? `Art. ${c.artigo} · ` : ''}{c.nome ?? 'lei não identificada'}{PAPEL[c.papel] ? ` (${PAPEL[c.papel]})` : ''}
          {c.funcao && c.funcao !== 'cobrado' && <span className="suave"> ({c.funcao === 'faixa' ? 'artigo de uma faixa' : 'só contexto'}{c.motivo && MOTIVO_FUNCAO[c.motivo] ? `: ${MOTIVO_FUNCAO[c.motivo]}` : ''})</span>}</li>)}</ul></div>}
      <p className="meta">Selecione um trecho para procurar só por ele na lei.</p>
      {bolha && <button className="btn btn-primario bolha" style={{ left: bolha.x, top: bolha.y }} onMouseDown={(e) => e.preventDefault()}
        onClick={() => { aoProcurar(bolha.texto); getSelection()?.removeAllRanges(); setBolha(null) }}><Icone nome="busca" tamanho={16} /> Procurar na lei</button>}
    </article>
  )
}

function PaginaPdf({ caderno, numero }: { caderno: number; numero: number }) {
  const { dados, erro } = useCarregar(() => apiConf.localizar(caderno, numero), [caderno, numero])
  if (erro) return <FaixaErro>Não consegui mostrar a página: {erro}</FaixaErro>
  if (!dados) return <div className="pdf-quadro"><div className="esqueleto" /></div>
  return <a href={apiConf.urlPdf(caderno, dados.pagina)} target="_blank" rel="noreferrer" title="Abrir o PDF em outra aba">
    <img className="pagina-pdf" src={apiConf.urlPagina(caderno, dados.pagina, dados.rect)} alt={`Página ${dados.pagina + 1} do PDF com a questão ${numero} destacada`} /></a>
}

function Procurar({ q, opcoes, pedido, campo, escolhidos, aoEscolher, estreito }: {
  q: QuestaoRevisao; opcoes: OpcoesRevisao | null; pedido: { texto: string; vez: number } | null; campo: React.RefObject<HTMLInputElement | null>
  escolhidos: Marcada[]; aoEscolher: (norma: string, nome: string, artigo: string, texto?: string) => void; estreito: boolean
}) {
  const [norma, setNorma] = useState('')
  const [texto, setTexto] = useState('')
  const [r, setR] = useState<(Busca & { q: string; norma: string }) | null>(null)
  const [procurando, setProcurando] = useState(false)
  const [erro, setErro] = useState<string | null>(null)
  const [lido, setLido] = useState<ArtigoLido | null>(null)
  const caixa = useRef<HTMLElement>(null)
  const vez = useRef(0)
  const todas = opcoes?.todas_normas ?? []
  const nomeDe = (n: string) => todas.find((x) => x.id === n)?.nome ?? n
  const certo = (n: string, a: string) => escolhidos.some((s) => s.norma === n && s.artigo === a && s.escolha === 'certo')
  const procurar = useCallback(async (t: string, n: string) => {
    const minha = ++vez.current
    setProcurando(true); setErro(null); setLido(null)
    try { const b = await apiRevisao.buscar(q.id, n, t.trim()); if (minha === vez.current) setR({ ...b, q: t.trim(), norma: n }) }
    catch (e) { if (minha === vez.current) setErro(msg(e)) }
    finally { if (minha === vez.current) setProcurando(false) }
  }, [q.id])
  useEffect(() => {
    if (!pedido) return
    setTexto(pedido.texto); procurar(pedido.texto, norma)
    if (pedido.texto) caixa.current?.scrollIntoView({ block: 'start' })
  }, [pedido]) // eslint-disable-line react-hooks/exhaustive-deps
  const [erroLer, setErroLer] = useState<string | null>(null)
  async function ler(n: string, a: string) {
    setErroLer(null)
    try { setLido(await apiRevisao.artigo(n, a)) } catch (e) { setErroLer(msg(e)) }
  }
  const pediu = r && /^\s*art(igo)?s?\.?\s*\d/i.test(r.q) && r.norma && r.norma !== '*' && !r.resultados.some((x) => x.pedido)
  const numeroPedido = r ? r.q.replace(/^\s*art(igo)?s?\.?\s*/i, '').replace(/[ºo°]\s*$/i, '').trim().toUpperCase() : ''
  return (
    <section className="leitura" ref={caixa} aria-labelledby="h-proc">
      <h3 id="h-proc">Procurar o artigo certo na lei</h3>
      <form className="procurar" onSubmit={(e: FormEvent) => { e.preventDefault(); procurar(texto, norma) }}>
        <div className="campo"><label htmlFor="p-norma">Lei</label>
          <select id="p-norma" className="selecao" value={norma} onChange={(e) => setNorma(e.target.value)}>
            <option value="">Leis da questão</option>
            {q.normas_citadas.length > 0 && <optgroup label="Citadas na questão">{q.normas_citadas.map((n) => <option key={n.id} value={n.id}>{n.nome}</option>)}</optgroup>}
            <option value="*">Todas as leis (a 1ª busca demora)</option>
            <optgroup label="Uma lei">{todas.filter((n) => !q.normas_citadas.some((c) => c.id === n.id)).map((n) => <option key={n.id} value={n.id}>{n.nome}</option>)}</optgroup>
          </select></div>
        <div className="campo"><label htmlFor="p-texto">Trecho, palavras ou “art. 37”</label>
          <input id="p-texto" ref={campo} className="entrada" type="search" value={texto} onChange={(e) => setTexto(e.target.value)} placeholder={estreito ? '' : 'vazio: usa o texto da questão'}
            onKeyDown={(e) => { if (e.key === 'Escape') e.currentTarget.blur() }} /></div>
        <button className="btn" type="submit" disabled={procurando}>{procurando ? 'Procurando…' : 'Procurar na lei'}</button>
      </form>
      {erro && <FaixaErro aoTentar={() => procurar(texto, norma)}>Não consegui procurar: {erro}</FaixaErro>}
      {erroLer && <FaixaErro>Não consegui abrir o artigo: {erroLer}</FaixaErro>}
      {lido && (
        <div className="leitor">
          <div className="leitor-nav">
            <button className="btn" disabled={!lido.anterior} onClick={() => ler(lido.norma, lido.anterior!)} aria-label="Artigo anterior"><Icone nome="esq" tamanho={16} />{lido.anterior ? `Art. ${lido.anterior}` : ''}</button>
            <button className="btn" disabled={!lido.proximo} onClick={() => ler(lido.norma, lido.proximo!)} aria-label="Próximo artigo">{lido.proximo ? `Art. ${lido.proximo}` : ''}<Icone nome="dir" tamanho={16} /></button>
            {lido.url && <a className="btn btn-fantasma" href={lido.url} target="_blank" rel="noreferrer"><Icone nome="externo" tamanho={16} /> Planalto</a>}
            <button className="btn btn-fantasma btn-icone" style={{ marginLeft: 'auto' }} onClick={() => setLido(null)} aria-label="Fechar o artigo"><Icone nome="fechar" /></button>
          </div>
          <h4>Art. {lido.artigo} · {nomeDe(lido.norma)}</h4>
          {(lido.secao || lido.rubrica) && <div className="sec suave">{[lido.secao, lido.rubrica].filter(Boolean).join(' · ')}</div>}
          <div className="texto-prova texto-apoio">{lido.tem_texto ? realce(lido.texto, r?.termos) : 'Este artigo não está no texto baixado desta lei.'}</div>
          <div><button className="btn marca-certo" aria-pressed={certo(lido.norma, lido.artigo)} onClick={(e) => { soltar(e); aoEscolher(lido.norma, nomeDe(lido.norma), lido.artigo, lido.tem_texto ? lido.texto : '') }}><Icone nome="certo" tamanho={16} /> É este</button></div>
        </div>
      )}
      <div aria-live="polite" style={{ display: 'grid', gap: 8 }}>
        {r?.aviso && <p className="sec suave">{r.aviso[0].toUpperCase() + r.aviso.slice(1)}.</p>}
        {r && !r.aviso && !r.resultados.length && <p className="sec suave">Nada parecido. Tente outra lei, “Todas as leis” ou outras palavras.</p>}
        {!lido && r?.resultados.map((x) => (
          <article key={x.norma + x.artigo} className="sugestao" data-escolha={certo(x.norma, x.artigo) ? 'certo' : undefined}>
            <h4>Art. {x.artigo} · {x.nome}</h4>
            {(x.pedido || x.trincas >= 2 || x.rubrica) && <div className="item-rod">{x.pedido && <Chip tom="acento">O artigo pedido</Chip>}{x.trincas >= 2 && <Chip tom="ok">Trecho igual ao da lei</Chip>}{x.rubrica && <Chip>{x.rubrica}</Chip>}</div>}
            <p className="texto-prova trecho">{realce(x.trecho, r.termos)}</p>
            <div className="sugestao-acoes">
              <button className="btn marca-certo" aria-pressed={certo(x.norma, x.artigo)} onClick={(e) => { soltar(e); aoEscolher(x.norma, x.nome, x.artigo) }}><Icone nome="certo" tamanho={16} /> É este</button>
              <button className="btn btn-fantasma" onClick={() => ler(x.norma, x.artigo)}>Ler o artigo</button>
            </div>
          </article>
        ))}
        {pediu && <p className="sec suave">O art. {numeroPedido} não está no texto baixado desta lei. <button className="link-texto" onClick={() => aoEscolher(r!.norma, nomeDe(r!.norma), numeroPedido)}>Usar assim mesmo</button></p>}
      </div>
    </section>
  )
}

// ───────────────────────────────────────────────────────── por artigo, e a precisão

function TelaLote({ norma, artigo, aoSair, aoAbrir, aoSalvar }: { norma: string; artigo: string; aoSair: () => void; aoAbrir: (id: string, empurrar?: boolean) => void; aoSalvar: (m: Metricas) => void }) {
  const aviso = useAviso()
  const { dados: d, erro, recarregar } = useCarregar(() => apiRevisao.lote(norma, artigo), [norma, artigo])
  const [escolhas, setEscolhas] = useState<Record<string, Decisao | null>>({})
  const [salvando, setSalvando] = useState(false)
  useEffect(() => { if (d) setEscolhas(Object.fromEntries(d.itens.map((x) => [x.id, x.decisao]))) }, [d])
  if (erro) return <div style={{ padding: 16 }}><FaixaErro aoTentar={recarregar}>Não consegui abrir o artigo: {erro}</FaixaErro></div>
  if (!d) return <div className="detalhe-rolagem"><Esqueletos n={4} altura={100} /></div>
  const mudou = d.itens.filter((x) => (escolhas[x.id] ?? null) !== x.decisao)
  const semDecisao = d.itens.filter((x) => !escolhas[x.id]).length
  async function salvar() {
    setSalvando(true)
    try {
      const r = await apiRevisao.salvarLote(norma, artigo, mudou.map((x) => ({ id: x.id, decisao: escolhas[x.id] ?? null })))
      aoSalvar(r.metricas); aviso(`${fmt(mudou.length)} ${mudou.length === 1 ? 'decisão salva' : 'decisões salvas'}`); recarregar()
    } catch (e) { aviso(`Não consegui salvar: ${msg(e)}`, { erro: true }) } finally { setSalvando(false) }
  }
  return (
    <>
      <header className="detalhe-cab"><div className="detalhe-id"><button className="btn btn-fantasma" onClick={aoSair}><Icone nome="esq" /> Voltar à fila</button>
        <h2>Art. {d.artigo} · {d.nome}</h2><span className="posicao meta num">{fmt(d.itens.length)} questões</span></div></header>
      <div className="acoes">
        <button className="btn btn-primario" disabled={!mudou.length || salvando} onClick={salvar}>{salvando ? 'Salvando…' : mudou.length ? `Salvar ${fmt(mudou.length)} ${mudou.length === 1 ? 'decisão' : 'decisões'}` : 'Salvar decisões'}</button>
        <button className="btn" disabled={!semDecisao} onClick={() => setEscolhas((v) => Object.fromEntries(d.itens.map((x) => [x.id, v[x.id] ?? 'certo'])))}>Marcar as {fmt(semDecisao)} sem decisão como certas</button>
      </div>
      <div className="detalhe-rolagem">
        <section className="leitura"><h3>{[d.secao, d.rubrica].filter(Boolean).join(' · ') || 'Texto da lei'}</h3>
          <div className="texto-prova texto-lei">{d.tem_texto ? d.texto : 'O texto desta lei ainda não foi baixado.'}</div>
          {d.url && <div><a className="btn" href={d.url} target="_blank" rel="noreferrer"><Icone nome="externo" tamanho={16} /> Abrir no Planalto</a></div>}</section>
        <section className="leitura"><h3>Cada questão cobra este artigo?</h3>
          {d.itens.map((x) => {
            const e = escolhas[x.id] ?? null
            const por = (v: Decisao) => setEscolhas((a) => ({ ...a, [x.id]: e === v ? null : v }))
            return <article key={x.id} className="sugestao" data-escolha={e ?? undefined}>
              <p className="texto-prova trecho">{x.enunciado}</p>
              {x.correta && <p className="sec"><b style={{ fontWeight: 500 }}>Correta:</b> {x.correta}</p>}
              <div className="item-rod"><Chip tom={x.status === 'ok' ? 'ok' : 'aviso'}>{x.status === 'ok' ? 'Confiável' : 'Sugestão'}</Chip><Chip>{nomeFonte(x.fonte)}</Chip></div>
              <div className="sugestao-acoes">
                <button className="btn marca-certo" aria-pressed={e === 'certo'} onClick={() => por('certo')}><Icone nome="certo" tamanho={16} /> Cobra</button>
                <button className="btn marca-errado" aria-pressed={e === 'errado'} onClick={() => por('errado')}><Icone nome="fechar" tamanho={16} /> Não cobra</button>
                <button className="btn btn-fantasma" onClick={() => aoAbrir(x.id, true)}>Abrir a questão</button>
              </div></article>
          })}
          {!d.itens.length && <p className="sec suave">Nenhuma questão ligada a este artigo.</p>}
        </section>
      </div>
    </>
  )
}

function EscolherLote({ aoFechar, aoEscolher }: { aoFechar: () => void; aoEscolher: (norma: string, artigo: string) => void }) {
  const { dados, erro, recarregar } = useCarregar(() => apiRevisao.pendentes(), [])
  return (
    <Lateral larga titulo="Revisar por artigo" sub="Você lê o artigo uma vez e decide todas as questões dele. Estas decisões não entram na medição de precisão." aoFechar={aoFechar}>
      {erro && <FaixaErro aoTentar={recarregar}>Não consegui carregar: {erro}</FaixaErro>}
      {!dados && !erro && <Esqueletos n={6} altura={44} />}
      {dados && !dados.artigos.length && <Vazio titulo="Nenhum artigo com sugestões pendentes" centro />}
      {dados && dados.artigos.length > 0 && <div className="moldura"><div className="linhas">{dados.artigos.map((x) => (
        <button key={x.norma + x.artigo} className="linha-link" onClick={() => aoEscolher(x.norma, x.artigo)}>
          <span className="titulo">Art. {x.artigo} · {x.nome}</span><span className="valor">{fmt(x.pendentes)} a revisar{x.ok ? <span className="suave"> · {fmt(x.ok)} ok</span> : null}</span></button>))}</div></div>}
    </Lateral>
  )
}

function Precisao({ m, aoFechar }: { m: Metricas | null; aoFechar: () => void }) {
  const g = new Map<string, { fonte: string; status: string; a: [number, number]; t: [number, number] }>()
  for (const x of m?.por_fonte ?? []) {
    if (!(x.certas + x.erradas)) continue
    const k = `${x.fonte}|${x.status}`, v = g.get(k) ?? { fonte: x.fonte, status: x.status, a: [0, 0], t: [0, 0] }
    v.t[0] += x.certas; v.t[1] += x.erradas
    if (x.aleatoria) { v.a[0] += x.certas; v.a[1] += x.erradas }
    g.set(k, v)
  }
  const cel = ([c, e]: [number, number]) => (c + e ? <>{((100 * c) / (c + e)).toLocaleString('pt-BR', { maximumFractionDigits: 1 })}% <span className="meta">({c}/{c + e})</span></> : '–')
  return (
    <Lateral larga titulo="Precisão medida pelas suas revisões" sub="Vale como medição a coluna “Aleatória”: na ordem que você escolhe, a tendência é revisar o duvidoso. A meta é 90%." aoFechar={aoFechar}>
      {m && <p className="sec">Questões revisadas: {fmt(m.questoes_revisadas)}. Artigos acrescentados por você: {fmt(m.acrescentados)}. Questões sem artigo de lei: {fmt(m.sem_artigo)}.</p>}
      {!g.size ? <Vazio titulo="Nenhuma medição ainda" centro>Revise algumas questões na ordem aleatória para medir cada fonte.</Vazio>
        : <div className="moldura moldura-rolagem"><table className="tabela" style={{ minWidth: 0 }}><thead><tr><th scope="col">De onde veio o artigo</th><th scope="col" className="dir">Aleatória</th><th scope="col" className="dir">Todas</th></tr></thead>
          <tbody>{[...g.values()].map((x) => <tr key={x.fonte + x.status} style={{ cursor: 'default' }}><td>{nomeFonte(x.fonte)} <span className="meta">{x.status === 'ok' ? 'confiável' : 'sugestão'}</span></td><td className="dir">{cel(x.a)}</td><td className="dir">{cel(x.t)}</td></tr>)}</tbody></table></div>}
    </Lateral>
  )
}
