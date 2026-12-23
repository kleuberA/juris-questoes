import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { apiConf, NOMES_ERRO, NOMES_MOTIVO, NOMES_SELO, type FiltrosConf, type ItemLista, type QuestaoCompleta, type Selo } from './api'
import { digitando, useAtrasado, useCarregar, useFaixa, useTecla, useZoomSalvo } from './hooks'
import { Icone } from './icones'
import type { Params } from './rota'
import { useRota } from './rota'
import { Chip, comAno, Confirmar, Esqueletos, FaixaErro, fmt, Lateral, NOMES_BANCA, useAviso, Vazio } from './ui'

const CHAVES: (keyof FiltrosConf)[] = ['banca', 'concurso', 'caderno', 'status', 'motivo', 'disciplina', 'conf', 'selo', 'prova', 'gab', 'fig', 'corrigida', 'removidas', 'q']
const PADRAO: FiltrosConf = { status: 'revisar', conf: 'pendente' }

/** Filtros efetivos: sem nenhum na URL vale a fila de trabalho (para revisar, ainda não conferidas). */
function filtrosDe(params: Params): FiltrosConf {
  const f: FiltrosConf = {}
  for (const k of CHAVES) if (params[k]) f[k] = params[k]
  if (!Object.keys(f).length && params.todas !== '1') return { ...PADRAO }
  return f
}

const ROTULOS: Record<string, (v: string, ctx: Contexto) => string> = {
  banca: (v) => NOMES_BANCA[v] ?? v,
  concurso: (v, c) => nomeCurto(c.concursos.find((x) => x.id === v)?.nome ?? v),
  caderno: (v) => `caderno ${v}`,
  status: (v) => (v === 'revisar' ? 'Leitor: para revisar' : 'Leitor: sem alertas'),
  motivo: (v) => `Motivo: ${NOMES_MOTIVO[v] ?? v}`,
  disciplina: (v, c) => (v === '-' ? 'Sem disciplina' : c.disciplinas.find((d) => String(d.id) === v)?.nome ?? `Disciplina ${v}`),
  conf: (v) => ({ pendente: 'Ainda não conferidas', ok: 'Conferidas', erro: 'Com erro marcado' })[v] ?? v,
  selo: (v) => NOMES_SELO[v as Selo] ?? v,
  prova: (v, c) => `Falta provar: ${c.provas.find((x) => x.id === v)?.texto ?? v}`,
  gab: (v) => ({ sem: 'Sem gabarito', anulada: 'Anuladas', preliminar: 'Gabarito preliminar', duvida: 'Cargo do gabarito duvidoso' })[v] ?? v,
  fig: () => 'Com figura',
  corrigida: () => 'Corrigidas por você',
  removidas: (v) => (v === '1' ? 'Só removidas' : 'Com removidas'),
  q: (v) => `“${v}”`,
}
type Contexto = { concursos: { id: string; nome: string }[]; disciplinas: { id: string; nome: string }[]
  provas: { id: string; texto: string }[] }

export function Conferir({ params }: { params: Params }) {
  const { mudar } = useRota()
  const faixa = useFaixa()
  const aviso = useAviso()
  const filtros = useMemo(() => filtrosDe(params), [params])
  const chaveFiltros = JSON.stringify(filtros)
  const sel = params.sel || ''
  const cad = params.cad ? Number(params.cad) : undefined
  const aba = params.aba === 'pdf' ? 'pdf' : 'lido'
  const fonte = params.fonte === 'gabarito' ? 'gabarito' : 'prova'
  const [zoom, mudarZoom] = useZoomSalvo('mesa.zoomTexto', 1, 0.8, 2.4)
  const [zoomPdf, mudarZoomPdf] = useZoomSalvo('mesa.zoomPdf', 1, 0.6, 3)

  const opcoes = useCarregar(() => apiConf.opcoes(), [])
  const [busca, setBusca] = useState(filtros.q ?? '')
  const buscaAtrasada = useAtrasado(busca, 350)
  useEffect(() => { setBusca(filtros.q ?? '') }, [filtros.q])
  useEffect(() => {
    if (buscaAtrasada !== (filtros.q ?? '')) aplicar({ q: buscaAtrasada })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [buscaAtrasada])

  // lista (acumula páginas)
  const [itens, setItens] = useState<ItemLista[]>([])
  const [total, setTotal] = useState(0)
  const [pagina, setPagina] = useState(1)
  const [carregando, setCarregando] = useState(true)
  const [erroLista, setErroLista] = useState<string | null>(null)
  const ordem = useRef(0)

  const buscar = useCallback(async (p: number, substituir: boolean) => {
    const minha = ++ordem.current
    setCarregando(true)
    setErroLista(null)
    try {
      const r = await apiConf.questoes({ ...(JSON.parse(chaveFiltros) as FiltrosConf), pagina: p })
      if (minha !== ordem.current) return
      setItens((v) => (substituir ? r.questoes : [...v, ...r.questoes.filter((n) => !v.some((o) => o.id === n.id))]))
      setTotal(r.total)
      setPagina(p)
    } catch (e) {
      if (minha === ordem.current) setErroLista(e instanceof Error ? e.message : String(e))
    } finally {
      if (minha === ordem.current) setCarregando(false)
    }
  }, [chaveFiltros])

  useEffect(() => { setItens([]); buscar(1, true) }, [buscar])

  const restantes = total - itens.length
  const indice = itens.findIndex((i) => i.id === sel)
  const atual = indice >= 0 ? itens[indice] : undefined

  const selecionar = useCallback((id: string, empurrar = false) => {
    mudar({ sel: id, cad: '' }, !empurrar)
  }, [mudar])

  // sem seleção: abre o primeiro (menos no celular, onde o primeiro passo é a lista)
  useEffect(() => {
    if (!sel && itens.length && faixa !== 'estreito') selecionar(itens[0].id)
  }, [sel, itens, faixa, selecionar])

  useEffect(() => {
    if (sel) document.getElementById(`item-${sel}`)?.scrollIntoView({ block: 'nearest' })
  }, [sel, itens.length])

  const detalhe = useCarregar(() => apiConf.questao(sel, cad), [sel, cad], !!sel)
  const q = detalhe.dados?.id === sel ? detalhe.dados : null

  function aplicar(parcial: FiltrosConf) {
    const novo: Params = {}
    const efetivo = { ...filtros, ...parcial }
    for (const k of CHAVES) novo[k] = efetivo[k] ?? ''
    for (const [k, v] of Object.entries(parcial)) if (!v) novo[k as string] = ''
    const algum = CHAVES.some((k) => novo[k])
    mudar({ ...novo, todas: algum ? '' : '1', sel: '', cad: '' })
  }
  const limpar = (k: keyof FiltrosConf) => aplicar({ [k]: '' } as FiltrosConf)

  // ───────── ações
  const [sobre, setSobre] = useState<null | 'erro' | 'corrigir' | 'remover' | 'ajuda'>(null)
  const [filtrosAbertos, setFiltrosAbertos] = useState(false)
  const [maisAbertos, setMaisAbertos] = useState(false)
  const campoBusca = useRef<HTMLInputElement>(null)
  const [aplicando, setAplicando] = useState(false)
  // seleção em lote: marcar várias questões de uma vez (ex.: uma prova inteira que o leitor leu sem alertas)
  const [lote, setLote] = useState(false)
  const [marcadas, setMarcadas] = useState<Set<string>>(new Set())
  const [removendoFiltro, setRemovendoFiltro] = useState(false)
  const [confirmaLote, setConfirmaLote] = useState<null | 'ok' | 'pendente'>(null)
  const ultimaMarcada = useRef<number>(-1)
  useEffect(() => { setMarcadas(new Set()); ultimaMarcada.current = -1 }, [chaveFiltros])

  function marcar(i: number, intervalo: boolean) {
    const antes = ultimaMarcada.current
    const novo = new Set(marcadas)
    const alvo = !novo.has(itens[i].id)
    const de = intervalo && antes >= 0 ? Math.min(antes, i) : i
    const ate = intervalo && antes >= 0 ? Math.max(antes, i) : i
    for (let k = de; k <= ate; k++) { if (alvo) novo.add(itens[k].id); else novo.delete(itens[k].id) }
    ultimaMarcada.current = i
    setMarcadas(novo)
  }
  const alvosLote = itens.filter((i) => marcadas.has(i.id))
  const comErroNoLote = alvosLote.filter((i) => i.conferencia === 'erro').length

  const restringe = ['banca', 'concurso', 'caderno', 'status', 'motivo', 'disciplina', 'selo', 'prova', 'gab', 'fig', 'corrigida', 'q'].some((k) => filtros[k as keyof FiltrosConf])

  async function removerDoFiltro(motivo: string) {
    setAplicando(true)
    try {
      const r = await apiConf.removerFiltro(filtros, total, motivo)
      setRemovendoFiltro(false); setMarcadas(new Set()); setItens([]); setTotal(0); opcoes.recarregar()
      aviso(`${fmt(r.afetadas)} questões removidas`, { acao: { rotulo: 'Desfazer', fazer: async () => {
        await apiConf.restaurar(r.ids); buscar(1, true); opcoes.recarregar()
      } } })
      buscar(1, true)
    } catch (e) {
      aviso(`Não consegui remover: ${e instanceof Error ? e.message : e}`, { erro: true })
      setRemovendoFiltro(false)
    } finally { setAplicando(false) }
  }

  async function restaurarDoFiltro() {
    setAplicando(true)
    try {
      const r = await apiConf.removerFiltro(filtros, total, '', true)
      aviso(`${fmt(r.afetadas)} questões restauradas`)
      buscar(1, true); opcoes.recarregar()
    } catch (e) {
      aviso(`Não consegui restaurar: ${e instanceof Error ? e.message : e}`, { erro: true })
    } finally { setAplicando(false) }
  }

  async function aplicarLote(estado: 'ok' | 'pendente') {
    // "certas" não passa por cima de quem você marcou com erro: o tipo e a nota se perderiam
    const alvos = alvosLote.filter((i) => estado === 'pendente' || i.conferencia !== 'erro')
    if (!alvos.length) { setConfirmaLote(null); return }
    setAplicando(true)
    try {
      await apiConf.conferir(alvos.map((i) => i.id), estado)
      const antes = new Map(alvos.map((i) => [i.id, i.conferencia]))
      setItens((v) => v.map((i) => (antes.has(i.id) ? { ...i, conferencia: estado === 'pendente' ? null : estado, tipo_erro: null } : i)))
      setMarcadas(new Set()); setConfirmaLote(null); detalhe.recarregar()
      aviso(estado === 'ok' ? `${fmt(alvos.length)} questões marcadas como certas` : `${fmt(alvos.length)} questões voltaram a pendentes`, {
        acao: { rotulo: 'Desfazer', fazer: async () => {
          const voltarOk = alvos.filter((i) => antes.get(i.id) === 'ok').map((i) => i.id)
          const voltarPend = alvos.filter((i) => !antes.get(i.id)).map((i) => i.id)
          if (voltarOk.length) await apiConf.conferir(voltarOk, 'ok')
          if (voltarPend.length) await apiConf.conferir(voltarPend, 'pendente')
          setItens((v) => v.map((i) => (antes.has(i.id) && antes.get(i.id) !== 'erro' ? { ...i, conferencia: antes.get(i.id) ?? null } : i)))
          detalhe.recarregar()
        } },
      })
    } catch (e) {
      aviso(`Não consegui gravar o lote: ${e instanceof Error ? e.message : e}`, { erro: true })
    } finally { setAplicando(false) }
  }

  const atualizarItem = (id: string, parcial: Partial<ItemLista>) => setItens((v) => v.map((i) => (i.id === id ? { ...i, ...parcial } : i)))
  const vizinho = (delta: number) => itens[Math.min(Math.max(indice + delta, 0), itens.length - 1)]

  async function avancar() {
    if (indice >= 0 && indice < itens.length - 1) selecionar(itens[indice + 1].id)
    else if (restantes > 0 && !carregando) { await buscar(pagina + 1, false) }
  }

  async function conferir(estado: 'ok' | 'erro' | 'pendente', tipo = '', nota = '', seguir = true) {
    if (!atual || aplicando) return
    const id = atual.id
    const antes = atual.conferencia
    setAplicando(true)
    try {
      await apiConf.conferir([id], estado, tipo, nota)
      atualizarItem(id, { conferencia: estado === 'pendente' ? null : estado, tipo_erro: estado === 'erro' ? tipo : null })
      detalhe.recarregar()
      const texto = estado === 'ok' ? 'Questão marcada como certa' : estado === 'erro' ? 'Erro marcado' : 'Conferência desfeita'
      aviso(texto, estado === 'pendente' ? {} : {
        acao: { rotulo: 'Desfazer', fazer: async () => {
          await apiConf.conferir([id], antes ?? 'pendente', '', '')
          atualizarItem(id, { conferencia: antes, tipo_erro: null })
          detalhe.recarregar()
        } },
      })
      if (seguir && estado !== 'pendente') await avancar()
    } catch (e) {
      aviso(`Não consegui gravar: ${e instanceof Error ? e.message : e}`, { erro: true })
    } finally { setAplicando(false) }
  }

  async function remover(motivo: string) {
    if (!atual) return
    const id = atual.id
    setAplicando(true)
    try {
      await apiConf.remover([id], motivo)
      atualizarItem(id, { removida: true })
      detalhe.recarregar()
      setSobre(null)
      aviso('Questão removida', { acao: { rotulo: 'Restaurar', fazer: async () => {
        await apiConf.restaurar([id]); atualizarItem(id, { removida: false }); detalhe.recarregar()
      } } })
      await avancar()
    } catch (e) {
      aviso(`Não consegui remover: ${e instanceof Error ? e.message : e}`, { erro: true })
    } finally { setAplicando(false) }
  }

  // ───────── teclado
  useTecla(true, (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return
    if (e.key === '/' && !digitando(e)) { e.preventDefault(); campoBusca.current?.focus(); return }
    if (digitando(e) || sobre) return
    const alvo = e.target as HTMLElement
    if (alvo.closest('[role="dialog"], [role="alertdialog"]')) return
    switch (e.key) {
      case 'j': case 'ArrowDown': { if (alvo.closest('.col-texto, .col-pdf') && e.key === 'ArrowDown') return
        e.preventDefault(); if (indice >= itens.length - 1) void avancar(); else selecionar(vizinho(1).id); break }
      case 'k': case 'ArrowUp': { if (alvo.closest('.col-texto, .col-pdf') && e.key === 'ArrowUp') return
        e.preventDefault(); if (indice > 0) selecionar(vizinho(-1).id); break }
      case 'v': if (atual) { e.preventDefault(); void conferir('ok') } break
      case 'e': if (atual) { e.preventDefault(); setSobre('erro') } break
      case 'c': if (atual) { e.preventDefault(); setSobre('corrigir') } break
      case 'x': if (atual) { e.preventDefault(); setSobre('remover') } break
      case 'p': e.preventDefault(); mudar({ aba: aba === 'pdf' ? 'lido' : 'pdf' }); break
      case 't': e.preventDefault(); mudar({ fonte: fonte === 'gabarito' ? '' : 'gabarito', aba: faixa === 'largo' ? '' : 'pdf' }); break
      case '+': case '=': e.preventDefault(); mudarZoom(zoom + 0.1); break
      case '-': e.preventDefault(); mudarZoom(zoom - 0.1); break
      case '0': e.preventDefault(); mudarZoom(1); break
      case '?': e.preventDefault(); setSobre('ajuda'); break
    }
  })

  const ctx: Contexto = { concursos: opcoes.dados?.concursos ?? [], disciplinas: opcoes.dados?.disciplinas ?? [], provas: opcoes.dados?.provas ?? [] }
  const ativos = CHAVES.filter((k) => filtros[k] && k !== 'q')
  const descricaoFiltro = CHAVES.filter((k) => filtros[k]).filter((k) => k !== 'removidas').map((k) => ROTULOS[k](filtros[k] as string, ctx)).join(' · ')
  const concursosVisiveis = (opcoes.dados?.concursos ?? []).filter((c) => !filtros.banca || c.banca === filtros.banca)
  const aberto = faixa === 'estreito' ? !!sel : true

  return (
    <div className="bancada" data-aberto={faixa === 'estreito' && !!sel}>
      <div className="bancada-cab">
        <div className="bancada-linha1">
          <h1>Conferir questões</h1>
          <div className="busca">
            <Icone nome="busca" tamanho={16} />
            <input ref={campoBusca} className="entrada" type="search" value={busca} onChange={(e) => setBusca(e.target.value)}
              placeholder="Buscar no enunciado ou pelo código" aria-label="Buscar questões" />
            <kbd aria-hidden="true">/</kbd>
          </div>
          <button className="btn filtros-alterna" aria-expanded={filtrosAbertos} onClick={() => setFiltrosAbertos((v) => !v)}>
            <Icone nome="filtro" tamanho={16} /> Filtros{ativos.length ? ` (${ativos.length})` : ''}
          </button>
          <button className="btn btn-fantasma btn-icone" onClick={() => setSobre('ajuda')} aria-label="Atalhos de teclado" title="Atalhos de teclado (?)">
            <Icone nome="teclado" />
          </button>
        </div>
        <div className="filtros" data-aberto={filtrosAbertos || faixa !== 'estreito'}>
          <Seletor rotulo="Banca" valor={filtros.banca ?? ''} aoMudar={(v) => aplicar({ banca: v, concurso: '' })}
            opcoes={[['', 'Todas'], ...(opcoes.dados?.bancas ?? []).map((b) => [b.id, b.nome] as [string, string])]} />
          <Seletor rotulo="Concurso" valor={filtros.concurso ?? ''} aoMudar={(v) => aplicar({ concurso: v })}
            opcoes={[['', 'Todos'], ...concursosVisiveis.map((c) => [c.id, `${comAno(nomeCurto(c.nome), c.ano)}`] as [string, string])]} larga />
          <Seletor rotulo="Disciplina" valor={filtros.disciplina ?? ''} aoMudar={(v) => aplicar({ disciplina: v })}
            opcoes={[['', 'Todas'], ['-', 'Sem disciplina'], ...(opcoes.dados?.disciplinas ?? []).map((d) => [String(d.id), `${d.nome} (${fmt(d.questoes)})`] as [string, string])]} larga />
          <Seletor rotulo="Resposta" valor={filtros.selo ?? ''} aoMudar={(v) => aplicar({ selo: v })}
            opcoes={[['', 'Todas'], ...(Object.entries(NOMES_SELO) as [string, string][])]} />
          <Seletor rotulo="Sua conferência" valor={filtros.conf ?? ''} aoMudar={(v) => aplicar({ conf: v })}
            opcoes={[['', 'Todas'], ['pendente', 'Ainda não conferidas'], ['ok', 'Conferidas'], ['erro', 'Com erro marcado']]} />
          <button className="btn btn-fantasma filtros-mais-botao" aria-expanded={maisAbertos} onClick={() => setMaisAbertos((v) => !v)}>
            <Icone nome="filtro" tamanho={16} /> {maisAbertos ? 'Menos filtros' : 'Mais filtros'}
          </button>
          {(maisAbertos || faixa === 'estreito') && <>
            <Seletor rotulo="Leitor do PDF" valor={filtros.status ?? ''} aoMudar={(v) => aplicar({ status: v })}
              opcoes={[['', 'Todas'], ['revisar', 'Para revisar'], ['ok', 'Sem alertas']]} />
            <Seletor rotulo="Gabarito" valor={filtros.gab ?? ''} aoMudar={(v) => aplicar({ gab: v })}
              opcoes={[['', 'Todos'], ['sem', 'Sem gabarito'], ['anulada', 'Anuladas'], ['preliminar', 'Só preliminar'], ['duvida', 'Cargo duvidoso']]} />
            <Seletor rotulo="Motivo do alerta" valor={filtros.motivo ?? ''} aoMudar={(v) => aplicar({ motivo: v })}
              opcoes={[['', 'Qualquer'], ...(opcoes.dados?.motivos ?? []).map((m) => [m.id, `${NOMES_MOTIVO[m.id] ?? m.id} (${fmt(m.questoes)})`] as [string, string])]} />
            <Seletor rotulo="Removidas" valor={filtros.removidas ?? ''} aoMudar={(v) => aplicar({ removidas: v })}
              opcoes={[['', 'Escondidas'], ['1', 'Só as removidas'], ['todas', 'Mostrar junto']]} />
            <Seletor rotulo="Figura" valor={filtros.fig ?? ''} aoMudar={(v) => aplicar({ fig: v })} opcoes={[['', 'Tanto faz'], ['1', 'Com figura']]} curta />
          </>}
        </div>
        {ativos.length > 0 && (
          <div className="ativos" aria-label="Filtros ativos">
            {ativos.map((k) => (
              <span className="ativo" key={k}>{ROTULOS[k](filtros[k] as string, ctx)}
                <button onClick={() => limpar(k)} aria-label={`Remover filtro ${ROTULOS[k](filtros[k] as string, ctx)}`}><Icone nome="fechar" tamanho={13} /></button>
              </span>
            ))}
            <button className="btn btn-fantasma" style={{ minHeight: 26, padding: '0 8px' }} onClick={() => mudar({ ...Object.fromEntries(CHAVES.map((k) => [k, ''])), todas: '1', sel: '', cad: '' })}>Limpar tudo</button>
          </div>
        )}
      </div>

      <div className="mesa" data-aberto={aberto && !!sel}>
        <section className="lista-col" aria-label="Lista de questões">
          <div className="lista-cab">
            <span>{carregando && !itens.length ? 'Carregando…' : <><b className="num">{fmt(total)}</b> {total === 1 ? 'questão' : 'questões'}</>}</span>
            <span style={{ display: 'flex', gap: 4, alignItems: 'center', flexWrap: 'wrap', justifyContent: 'flex-end' }}>
              {itens.length > 0 && !lote && !restringe && <span className="meta">{fmt(itens.length)} na tela</span>}
              {total > 0 && restringe && !lote && filtros.removidas === '1' && (
                <button className="btn btn-fantasma" style={{ minHeight: 28, padding: '0 8px' }} disabled={aplicando} onClick={restaurarDoFiltro}
                  title="Devolve ao sistema todas as questões removidas que este filtro mostra">
                  <Icone nome="desfazer" tamanho={14} /> Restaurar as {fmt(total)}
                </button>
              )}
              {total > 0 && restringe && !lote && filtros.removidas !== '1' && (
                <button className="btn btn-fantasma btn-perigo" style={{ minHeight: 28, padding: '0 8px' }} onClick={() => setRemovendoFiltro(true)}
                  title="Remove todas as questões que este filtro mostra (dá para restaurar)">
                  <Icone nome="lixeira" tamanho={14} /> Remover as {fmt(total)}
                </button>
              )}
              {itens.length > 0 && (
                <button className="btn btn-fantasma" style={{ minHeight: 28, padding: '0 8px' }} aria-pressed={lote}
                  onClick={() => { setLote((v) => !v); setMarcadas(new Set()) }}>{lote ? 'Concluir' : 'Selecionar'}</button>
              )}
            </span>
          </div>
          {lote && (
            <div className="lote-barra" role="toolbar" aria-label="Ações em lote">
              <div className="lote-topo">
              <span className="sec"><b className="num">{fmt(marcadas.size)}</b> {marcadas.size === 1 ? 'selecionada' : 'selecionadas'}</span>
              <button className="btn btn-fantasma" style={{ minHeight: 32 }} onClick={() => setMarcadas(marcadas.size === itens.length ? new Set() : new Set(itens.map((i) => i.id)))}>
                {marcadas.size === itens.length ? 'Limpar' : `Todas as ${fmt(itens.length)}`}
              </button>
              </div>
              <button className="btn btn-ok" style={{ minHeight: 32 }} disabled={!marcadas.size || aplicando} onClick={() => setConfirmaLote('ok')}>
                <Icone nome="certo" tamanho={16} /> Estão certas
              </button>
              <button className="btn" style={{ minHeight: 32 }} disabled={!marcadas.size || aplicando} onClick={() => setConfirmaLote('pendente')}>A pendentes</button>
            </div>
          )}
          <div className="lista" role="listbox" aria-multiselectable={lote} aria-label="Questões" aria-activedescendant={sel ? `item-${sel}` : undefined}>
            {erroLista && <div style={{ padding: 12 }}><FaixaErro aoTentar={() => buscar(1, true)}>Não consegui carregar a lista: {erroLista}</FaixaErro></div>}
            {carregando && !itens.length && !erroLista && <Esqueletos n={7} altura={68} />}
            {!carregando && !erroLista && itens.length === 0 && (
              <Vazio titulo="Nenhuma questão neste recorte" centro
                acao={<button className="btn" onClick={() => mudar({ ...Object.fromEntries(CHAVES.map((k) => [k, ''])), todas: '1', sel: '' })}>Ver todas as questões</button>}>
                {filtros.conf === 'pendente' && filtros.status === 'revisar'
                  ? 'Você conferiu tudo o que o leitor marcou para revisão. Amplie o recorte para continuar.'
                  : 'Tente tirar algum filtro ou mudar a busca.'}
              </Vazio>
            )}
            {itens.map((i, n) => <Linha key={i.id} item={i} selecionado={i.id === sel} lote={lote} marcada={marcadas.has(i.id)}
              aoEscolher={(e) => (lote ? marcar(n, e.shiftKey) : selecionar(i.id, faixa === 'estreito' && !sel))} />)}
            {restantes > 0 && (
              <div className="mais">
                <button className="btn" disabled={carregando} onClick={() => buscar(pagina + 1, false)}>
                  {carregando ? 'Carregando…' : `Carregar mais ${fmt(Math.min(40, restantes))}`}
                </button>
                <span className="meta">Faltam {fmt(restantes)}</span>
              </div>
            )}
          </div>
        </section>

        <section className="detalhe-col" aria-label="Questão selecionada">
          {!sel ? <SemSelecao tem={itens.length > 0} /> : (
            <Detalhe q={q} carregando={detalhe.carregando} erro={detalhe.erro} aoTentar={detalhe.recarregar} item={atual}
              aba={aba} aoMudarAba={(a) => mudar({ aba: a })} fonte={fonte} aoMudarFonte={(f) => mudar({ fonte: f === 'gabarito' ? 'gabarito' : '' })}
              zoom={zoom} aoZoom={mudarZoom} zoomPdf={zoomPdf} aoZoomPdf={mudarZoomPdf} cad={cad} aoMudarCad={(c) => mudar({ cad: c ? String(c) : '' })}
              voltar={() => mudar({ sel: '', cad: '' }, false)} faixa={faixa}
              ocupado={aplicando} posicao={indice >= 0 ? `${indice + 1} de ${fmt(total)}` : undefined}
              aoConferir={() => conferir('ok')} aoErro={() => setSobre('erro')} aoCorrigir={() => setSobre('corrigir')}
              aoRemover={() => setSobre('remover')} aoDesfazer={() => conferir('pendente', '', '', false)}
              anterior={indice > 0 ? () => selecionar(vizinho(-1).id) : undefined}
              proxima={indice >= 0 && (indice < itens.length - 1 || restantes > 0) ? () => void (indice < itens.length - 1 ? selecionar(vizinho(1).id) : avancar()) : undefined} />
          )}
        </section>
      </div>

      {sobre === 'erro' && q && <MarcarErro q={q} aoFechar={() => setSobre(null)}
        aoSalvar={async (tipo, nota) => { setSobre(null); await conferir('erro', tipo, nota) }} />}
      {sobre === 'corrigir' && q && <Corrigir q={q} aoFechar={() => setSobre(null)} aoSalvar={() => {
        setSobre(null); atualizarItem(q.id, { corrigida: true }); detalhe.recarregar() }} />}
      {sobre === 'remover' && q && <RemoverDialogo q={q} ocupado={aplicando} aoFechar={() => setSobre(null)} aoConfirmar={remover} />}
      {removendoFiltro && <RemoverFiltroDialogo total={total} descricao={descricaoFiltro} ocupado={aplicando}
        aoFechar={() => setRemovendoFiltro(false)} aoConfirmar={removerDoFiltro} />}
      {confirmaLote && (
        <Confirmar titulo={confirmaLote === 'ok' ? `Marcar ${fmt(alvosLote.length - comErroNoLote)} questões como certas?` : `Voltar ${fmt(alvosLote.length)} questões a pendentes?`}
          verbo={confirmaLote === 'ok' ? 'Marcar como certas' : 'Voltar a pendentes'} primario ocupado={aplicando}
          aoFechar={() => setConfirmaLote(null)} aoConfirmar={() => aplicarLote(confirmaLote)}
          corpo={confirmaLote === 'ok' ? <>
            <p>Elas passam a entrar na exportação e no mapa de artigos, mesmo as que o leitor marcou para revisar. Marque assim só o que você conferiu contra o PDF.</p>
            {comErroNoLote > 0 && <p>{fmt(comErroNoLote)} com erro marcado ficam como estão; limpe o erro uma a uma.</p>}
          </> : <p>A sua conferência dessas questões é apagada; as que estavam com erro perdem o tipo e a anotação.</p>} />
      )}
      {sobre === 'ajuda' && <Atalhos aoFechar={() => setSobre(null)} />}
    </div>
  )
}

// ───────────────────────────────────────────────────────── peças

/** Tira o prefixo repetitivo dos editais para o que distingue um concurso do outro aparecer. */
function nomeCurto(n: string) {
  const c = n.replace(/^Concurso P[úu]blico\s+(para|da|do|de)?\s*(a|o|as|os)?\s+/i, '').replace(/^Processo Seletivo\s+(para|da|do|de)?\s*(a|o|as|os)?\s+/i, '')
  return (c.length > 60 ? `${c.slice(0, 59)}…` : c) || n
}

function Seletor({ rotulo, valor, aoMudar, opcoes, larga, curta }: {
  rotulo: string; valor: string; aoMudar: (v: string) => void; opcoes: [string, string][]; larga?: boolean; curta?: boolean
}) {
  return (
    <div className={`campo ${curta ? 'curto' : ''}`} style={larga ? { width: 232 } : undefined}>
      <label>{rotulo}</label>
      <select className="selecao" value={valor} onChange={(e) => aoMudar(e.target.value)} aria-label={rotulo}>
        {opcoes.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
      </select>
    </div>
  )
}

function Linha({ item, selecionado, aoEscolher, lote, marcada }: { item: ItemLista; selecionado: boolean; aoEscolher: (e: React.MouseEvent) => void; lote: boolean; marcada: boolean }) {
  const estado = item.conferencia
  const rotulo = estado === 'ok' ? 'conferida' : estado === 'erro' ? 'com erro' : 'não conferida'
  return (
    <button id={`item-${item.id}`} role="option" aria-selected={lote ? marcada : selecionado} className={`item ${item.removida ? 'removida' : ''}`} onClick={aoEscolher}
      aria-label={`Questão ${item.numero}, ${item.concurso_nome}, ${rotulo}`}>
      <span className="item-estado" aria-hidden="true">
        {lote ? <span className={`item-check ${marcada ? 'on' : ''}`}>{marcada && <Icone nome="certo" tamanho={14} />}</span> : estado === 'ok' ? <span className="ok"><Icone nome="certo" tamanho={16} /></span>
          : estado === 'erro' ? <span className="erro"><Icone nome="bandeira" tamanho={15} /></span>
          : <span className="ponto" style={{ marginTop: 5, color: item.qa === 'ok' ? 'var(--linha-forte)' : 'var(--aviso)' }} />}
      </span>
      <span style={{ minWidth: 0 }}>
        <span className="item-cab"><b className="num">Q{item.numero}</b><span className="truncar">{nomeCurto(item.concurso_nome)}</span></span>
        <span className="item-resumo">{item.resumo || '(sem texto)'}</span>
        <span className="item-rod">
          {item.motivos.map((m) => <Chip key={m} tom="aviso">{NOMES_MOTIVO[m] ?? m}</Chip>)}
          {item.letra === null && item.gabarito === 'anulada' && <Chip>Anulada</Chip>}
          {item.letra === null && item.gabarito !== 'anulada' && <Chip tom="erro">Sem gabarito</Chip>}
          {item.selo === 'conferir' && <Chip tom="aviso">Resposta a conferir</Chip>}
          {item.selo === 'preliminar' && <Chip>Preliminar</Chip>}
          {item.corrigida && <Chip tom="acento">Corrigida</Chip>}
          {item.removida && <Chip>Removida</Chip>}
          {item.tipo_erro && <Chip tom="erro">{NOMES_ERRO[item.tipo_erro]?.split(' ')[0] ?? 'Erro'}</Chip>}
        </span>
      </span>
    </button>
  )
}

function SemSelecao({ tem }: { tem: boolean }) {
  return (
    <div className="vazio-detalhe">
      <Icone nome="conferir" tamanho={32} />
      <h2>{tem ? 'Escolha uma questão' : 'Nada para conferir aqui'}</h2>
      <p className="sec">{tem ? 'Ela abre ao lado com a página do PDF de onde veio. Compare o texto lido com o original e marque o resultado.'
        : 'Ajuste os filtros acima para trazer questões à lista.'}</p>
      {tem && <div className="atalhos"><span><kbd>J</kbd> <kbd>K</kbd></span><span>anterior e próxima</span><span><kbd>V</kbd></span><span>está certa</span><span><kbd>E</kbd></span><span>tem erro</span></div>}
    </div>
  )
}

function Detalhe(p: {
  q: QuestaoCompleta | null; carregando: boolean; erro: string | null; aoTentar: () => void; item?: ItemLista
  aba: 'lido' | 'pdf'; aoMudarAba: (a: 'lido' | 'pdf') => void; fonte: 'prova' | 'gabarito'; aoMudarFonte: (f: 'prova' | 'gabarito') => void
  zoom: number; aoZoom: (z: number) => void; zoomPdf: number; aoZoomPdf: (z: number) => void; cad?: number; aoMudarCad: (c?: number) => void
  voltar: () => void; faixa: string; ocupado: boolean; posicao?: string
  aoConferir: () => void; aoErro: () => void; aoCorrigir: () => void; aoRemover: () => void; aoDesfazer: () => void
  anterior?: () => void; proxima?: () => void
}) {
  const { q } = p
  if (p.erro && !q) return <div style={{ padding: 16 }}><FaixaErro aoTentar={p.aoTentar}>Não consegui abrir a questão: {p.erro}</FaixaErro></div>
  if (!q) return <div className="detalhe-rolagem"><Esqueletos n={3} altura={120} /></div>
  const ap = q.aplicacao
  const conf = q.conferencia
  return (
    <>
      <header className="detalhe-cab">
        <div className="detalhe-id">
          <button className="btn btn-fantasma voltar" onClick={p.voltar}><Icone nome="esq" /> Lista</button>
          <Chip>{NOMES_BANCA[ap.banca] ?? ap.banca}</Chip>
          <h2>Questão {ap.numero}{ap.tipo ? ` · prova tipo ${ap.tipo}` : ''}</h2>
          {q.qa === 'revisar' && <Chip tom="aviso">Leitor pede revisão</Chip>}
          {conf?.estado === 'ok' && <Chip tom="ok">Você conferiu</Chip>}
          {conf?.estado === 'erro' && <Chip tom="erro">Erro: {NOMES_ERRO[conf.tipo] ?? conf.tipo}</Chip>}
          {q.corrigida && <Chip tom="acento">Corrigida por você</Chip>}
          {q.removida !== null && <Chip>Removida</Chip>}
          <span className="posicao">
            {p.faixa === 'estreito' && <button className="btn btn-fantasma btn-icone hit" onClick={p.anterior} disabled={!p.anterior} aria-label="Questão anterior"><Icone nome="esq" /></button>}
            {p.posicao && <span className="meta num">{p.posicao}</span>}
            {p.faixa === 'estreito' && <button className="btn btn-fantasma btn-icone hit" onClick={p.proxima} disabled={!p.proxima} aria-label="Próxima questão"><Icone nome="dir" /></button>}
          </span>
        </div>
        <div className="detalhe-sub truncar" title={`${ap.concurso_nome} · ${ap.cargo}`}>{comAno(nomeCurto(ap.concurso_nome), ap.ano)} · {ap.cargo}</div>
      </header>
      <div className="acoes" role="toolbar" aria-label="Ações da questão">
        {conf ? (
          <button className="btn" onClick={p.aoDesfazer} disabled={p.ocupado}><Icone nome="desfazer" tamanho={16} /> Desfazer conferência</button>
        ) : (
          <>
            <button className="btn btn-ok" title="Libera a questão para a exportação (V)" onClick={p.aoConferir} disabled={p.ocupado}><Icone nome="certo" tamanho={16} /> Está certa <kbd>V</kbd></button>
            <button className="btn btn-perigo" title="Segura a questão fora da exportação (E)" onClick={p.aoErro} disabled={p.ocupado}><Icone nome="bandeira" tamanho={16} /> Tem erro <kbd>E</kbd></button>
          </>
        )}
        <button className="btn" onClick={p.aoCorrigir} title="Corrigir (C)"><Icone nome="editar" tamanho={16} /> <span className="rot-longo">Corrigir</span></button>
        <button className="btn btn-fantasma" title="Remover (X)" onClick={p.aoRemover} disabled={q.removida !== null}><Icone nome="lixeira" tamanho={16} /> <span className="rot-longo">Remover</span></button>
        <span className="sep" />
        {p.faixa !== 'estreito' && <Zoom rotulo="Texto" valor={p.zoom} aoMudar={p.aoZoom} min={0.8} max={2.4} dica="+  −  0" />}
        <button className="btn btn-fantasma btn-icone nav-q" onClick={p.anterior} disabled={!p.anterior} aria-label="Questão anterior" title="Anterior (K)"><Icone nome="esq" /></button>
        <button className="btn btn-fantasma btn-icone nav-q" onClick={p.proxima} disabled={!p.proxima} aria-label="Próxima questão" title="Próxima (J)"><Icone nome="dir" /></button>
      </div>


      <div className="abas-detalhe" role="tablist" aria-label="Visão">
        <button role="tab" aria-selected={p.aba === 'lido'} onClick={() => p.aoMudarAba('lido')}>Como foi lido</button>
        <button role="tab" aria-selected={p.aba === 'pdf'} onClick={() => p.aoMudarAba('pdf')}>PDF <kbd>P</kbd></button>
      </div>
      <div className="detalhe-corpo">
        <div className="col-texto" data-painel="lido" data-oculto={p.aba !== 'lido'} style={{ '--zoom': p.zoom } as CSSProperties} tabIndex={-1}>
          {p.faixa === 'estreito' && <Zoom rotulo="Texto" valor={p.zoom} aoMudar={p.aoZoom} min={0.8} max={2.4} />}
          <Sinais q={q} />
          <Leitura q={q} />
        </div>
        <div className="col-pdf" data-painel="pdf" data-oculto={p.aba !== 'pdf'}>
          <Pdf q={q} cad={p.cad} aoMudarCad={p.aoMudarCad} visivel={p.faixa === 'largo' || p.aba === 'pdf'}
            fonte={p.fonte} aoMudarFonte={p.aoMudarFonte} zoom={p.zoomPdf} aoZoom={p.aoZoomPdf} />
        </div>
      </div>
    </>
  )
}

/** Botões − / % / + para ampliar o texto ou a página do PDF; o valor fica salvo entre visitas. */
function Zoom({ rotulo, valor, aoMudar, min, max, dica }: { rotulo: string; valor: number; aoMudar: (z: number) => void; min: number; max: number; dica?: string }) {
  return (
    <div className="zoom" role="group" aria-label={`Tamanho: ${rotulo}`}>
      <span className="meta">{rotulo}</span>
      <button className="btn btn-fantasma btn-icone" onClick={() => aoMudar(valor - 0.1)} disabled={valor <= min} aria-label={`Diminuir ${rotulo.toLowerCase()}`} title={dica ? `Diminuir (${dica})` : 'Diminuir'}>−</button>
      <button className="btn btn-fantasma zoom-valor" onClick={() => aoMudar(1)} aria-label={`${rotulo} em ${Math.round(valor * 100)}%. Voltar a 100%`} title="Voltar a 100%">{Math.round(valor * 100)}%</button>
      <button className="btn btn-fantasma btn-icone" onClick={() => aoMudar(valor + 0.1)} disabled={valor >= max} aria-label={`Aumentar ${rotulo.toLowerCase()}`} title={dica ? `Aumentar (${dica})` : 'Aumentar'}>+</button>
    </div>
  )
}

function Sinais({ q }: { q: QuestaoCompleta }) {
  const graves = q.sinais.filter((s) => s.nivel !== 'info')
  if (!q.sinais.length) {
    return <div className="sinais"><div className="sinais-ok"><Icone nome="certo" tamanho={16} /> O leitor não achou nada suspeito nesta questão. Compare com o PDF mesmo assim.</div></div>
  }
  return (
    <div className="sinais" role="region" aria-label="Sinais de problema">
      <h3>{graves.length ? `O que merece sua atenção (${graves.length})` : 'Observações'}</h3>
      {q.sinais.map((s, i) => (
        <div key={i} className={`sinal ${s.nivel}`}>
          <Icone nome={s.nivel === 'info' ? 'info' : 'aviso'} tamanho={16} />
          <span><span className="so-leitor">{s.nivel === 'erro' ? 'Problema: ' : s.nivel === 'aviso' ? 'Atenção: ' : 'Nota: '}</span>{s.texto}</span>
        </div>
      ))}
    </div>
  )
}

function Leitura({ q }: { q: QuestaoCompleta }) {
  const ap = q.aplicacao
  const anulada = ap.gabarito_status === 'anulada'
  return (
    <article className="leitura" aria-label="Texto extraído">
      {q.apoio && <div><h3>Texto de apoio</h3><div className="texto-prova texto-apoio" style={{ marginTop: 6 }}>{q.apoio}</div></div>}
      <div>
        <h3>Enunciado</h3>
        <div className="texto-prova" style={{ marginTop: 6 }}>{q.enunciado}</div>
      </div>
      {q.imagens.length > 0 && (
        <div className="imagens">{q.imagens.map((im) => <a key={im.arquivo} href={im.url} target="_blank" rel="noreferrer"><img src={im.url} alt="Figura extraída da questão" loading="lazy" /></a>)}</div>
      )}
      <div>
        <h3>Alternativas</h3>
        <div className="alts" style={{ marginTop: 6 }}>
          {q.alternativas.map((a) => (
            <div key={a.letra} className={`alt ${a.correta ? 'correta' : ''}`}>
              <span className="letra" aria-label={`Alternativa ${a.letra}${a.correta ? ', gabarito' : ''}`}>{a.letra}</span>
              {a.texto.trim() ? <span className="texto-prova">{a.texto}</span> : <span className="vazia">alternativa vazia</span>}
            </div>
          ))}
        </div>
      </div>
      {q.confianca && q.confianca.selo !== 'anulada' && q.confianca.selo !== 'sem_gabarito' && (
        <div className="gab-linha">
          <Chip tom={q.confianca.selo === 'confirmada' ? 'ok' : 'aviso'}>{NOMES_SELO[q.confianca.selo]}</Chip>
          <span>{q.confianca.selo === 'confirmada' ? 'O número, a alternativa e a letra foram achados de novo nos PDFs oficiais.' : q.confianca.motivos.join('; ')}</span>
        </div>
      )}
      <div className="gab-linha">
        <span>Gabarito: <b>{anulada ? 'anulada' : ap.letra ?? 'não encontrado'}</b>{ap.gabarito_situacao ? ` (${ap.gabarito_situacao})` : ''}</span>
        {ap.gabarito_secao && <span>Seção usada: “{ap.gabarito_secao}”</span>}
        {ap.gabarito_vinculo && ap.gabarito_vinculo !== 'alta' && <Chip tom="aviso">Cargo: confiança {ap.gabarito_vinculo}</Chip>}
        {q.disciplina && <span>Disciplina: {q.disciplina}</span>}
      </div>
    </article>
  )
}

function Pdf({ q, cad, aoMudarCad, visivel, fonte, aoMudarFonte, zoom, aoZoom }: {
  q: QuestaoCompleta; cad?: number; aoMudarCad: (c?: number) => void; visivel: boolean
  fonte: 'prova' | 'gabarito'; aoMudarFonte: (f: 'prova' | 'gabarito') => void; zoom: number; aoZoom: (z: number) => void
}) {
  const ap = q.aplicacao
  const caderno = ap.caderno
  const gab = fonte === 'gabarito' && !!ap.url_gabarito
  const [loc, setLoc] = useState<{ pagina: number; total: number; rect: number[] | null } | null>(null)
  const [pg, setPg] = useState<number | null>(null)
  const [erro, setErro] = useState<string | null>(null)
  const [pronta, setPronta] = useState(false)

  useEffect(() => {
    if (!visivel) return
    let vivo = true
    setLoc(null); setPg(null); setErro(null); setPronta(false)
    apiConf.localizar(caderno, ap.numero, gab).then((r) => { if (vivo) { setLoc(r); setPg(r.pagina) } },
      (e: unknown) => { if (vivo) setErro(e instanceof Error ? e.message : String(e)) })
    return () => { vivo = false }
  }, [caderno, ap.numero, visivel, gab])

  const naPaginaDaQuestao = loc && pg === loc.pagina
  const src = loc && pg !== null ? apiConf.urlPagina(caderno, pg, naPaginaDaQuestao ? loc.rect : null) : null
  const irPara = (n: number) => { if (loc) { setPronta(false); setPg(Math.min(Math.max(n, 0), loc.total - 1)) } }
  const original = gab ? ap.url_gabarito : ap.url_prova

  return (
    <section className="pdf" aria-label={gab ? 'PDF do gabarito' : 'Página do PDF da prova'}>
      <div className="pdf-barra">
        {ap.url_gabarito && (
          <div className="seg" role="tablist" aria-label="Qual PDF mostrar">
            <button role="tab" aria-selected={!gab} onClick={() => aoMudarFonte('prova')}>Prova</button>
            <button role="tab" aria-selected={gab} onClick={() => aoMudarFonte('gabarito')} title="PDF do gabarito, na página da seção deste cargo (T)">Gabarito <kbd>T</kbd></button>
          </div>
        )}
        {q.aplicacoes.length > 1 && !gab && (
          <select className="selecao" value={cad ?? caderno} onChange={(e) => aoMudarCad(Number(e.target.value) === q.aplicacoes[0].caderno ? undefined : Number(e.target.value))} aria-label="Caderno mostrado">
            {q.aplicacoes.map((a) => <option key={`${a.caderno}-${a.numero}`} value={a.caderno}>
              {`Tipo ${a.tipo ?? '–'} · ${a.cargo.slice(0, 32)} · Q${a.numero}`}</option>)}
          </select>
        )}
        {!gab && loc && pg !== null && (
          <span className="pdf-paginas">
            <button className="btn btn-fantasma btn-icone" onClick={() => irPara(pg - 1)} disabled={pg <= 0} aria-label="Página anterior"><Icone nome="esq" /></button>
            <span className="num" aria-label={`Página ${pg + 1} de ${loc.total}`}>{pg + 1}/{loc.total}</span>
            <button className="btn btn-fantasma btn-icone" onClick={() => irPara(pg + 1)} disabled={pg >= loc.total - 1} aria-label="Próxima página"><Icone nome="dir" /></button>
            {!naPaginaDaQuestao && <button className="btn btn-fantasma" onClick={() => irPara(loc.pagina)}>Voltar à questão</button>}
          </span>
        )}
        <span className="sep" />
        {!gab && <Zoom rotulo="Página" valor={zoom} aoMudar={aoZoom} min={0.6} max={3} />}
        <a className="btn btn-fantasma btn-icone" href={apiConf.urlPdf(caderno, (gab ? loc?.pagina : pg) ?? undefined, gab)} target="_blank" rel="noreferrer" aria-label="Abrir PDF em outra aba" title="Abrir PDF em outra aba"><Icone nome="externo" tamanho={16} /></a>
      </div>
      {gab && ap.gabarito_secao && <div className="pdf-nota">Seção usada: <b>{ap.gabarito_secao}</b>{ap.gabarito_vinculo && ap.gabarito_vinculo !== 'alta' ? ` · confiança ${ap.gabarito_vinculo}` : ''}</div>}
      {erro ? (
        <div className="pdf-aviso">
          <b>Não deu para mostrar {gab ? 'o PDF do gabarito' : 'a página'}.</b>
          <span>{erro}. Dá para conferir pelo PDF original:</span>
          <span>{original ? <a href={original} target="_blank" rel="noreferrer">{original}</a> : 'sem endereço guardado'}</span>
        </div>
      ) : gab ? (
        <div className="pdf-quadro pdf-iframe">
          {loc ? <iframe key={`${caderno}-${loc.pagina}`} title="PDF do gabarito" src={`${apiConf.urlPdf(caderno, undefined, true).replace('#', '')}#page=${loc.pagina + 1}&view=FitH`} />
            : <div className="esqueleto" aria-hidden="true" />}
        </div>
      ) : (
        <div className="pdf-quadro" style={{ '--zoom-pdf': zoom } as CSSProperties}>
          {(!src || !pronta) && <div className="esqueleto" aria-hidden="true" />}
          {src && <img key={src} src={src} alt={`Página ${(pg ?? 0) + 1} do PDF com a questão ${ap.numero} destacada`}
            style={pronta ? undefined : { position: 'absolute', opacity: 0, pointerEvents: 'none', width: 1 }} onLoad={() => setPronta(true)} onError={() => setErro('A imagem da página não carregou')} />}
        </div>
      )}
    </section>
  )
}

// ───────────────────────────────────────────────────────── sobreposições

function MarcarErro({ q, aoFechar, aoSalvar }: { q: QuestaoCompleta; aoFechar: () => void; aoSalvar: (tipo: string, nota: string) => void }) {
  const sugerido = useMemo(() => {
    const onde = q.sinais.find((s) => s.nivel !== 'info')?.onde
    return onde && onde in NOMES_ERRO ? onde : onde === 'simbolos' ? 'enunciado' : 'enunciado'
  }, [q])
  const [tipo, setTipo] = useState(q.conferencia?.estado === 'erro' ? q.conferencia.tipo : sugerido)
  const [nota, setNota] = useState(q.conferencia?.nota ?? '')
  return (
    <Lateral titulo="Marcar erro nesta questão" sub={`Questão ${q.aplicacao.numero} · ${q.aplicacao.concurso_nome}`} aoFechar={aoFechar} foco="input[type=radio]:checked"
      rodape={<><button className="btn" onClick={aoFechar}>Cancelar</button><button className="btn btn-perigo-cheio" onClick={() => aoSalvar(tipo, nota)}>Marcar erro</button></>}>
      <fieldset style={{ border: 'none', padding: 0, margin: 0, display: 'grid', gap: 8 }}>
        <legend className="rotulo" style={{ marginBottom: 8 }}>O que está errado?</legend>
        {Object.entries(NOMES_ERRO).map(([k, t]) => (
          <label key={k} className="alt" style={{ gridTemplateColumns: '24px 1fr', cursor: 'pointer', alignItems: 'center', background: tipo === k ? 'var(--acento-suave)' : undefined, borderColor: tipo === k ? 'var(--acento)' : undefined }}>
            <input type="radio" name="tipo-erro" value={k} checked={tipo === k} onChange={() => setTipo(k)} />
            <span className="sec">{t}</span>
          </label>
        ))}
      </fieldset>
      <div className="campo">
        <label htmlFor="nota-erro">Anotação (opcional)</label>
        <textarea id="nota-erro" className="area" value={nota} onChange={(e) => setNota(e.target.value)} placeholder="Ex.: a alternativa C aparece cortada no PDF" />
      </div>
      <p className="meta">A marcação fica salva. Depois use o filtro “Com erro marcado” para voltar a essas questões e corrigir.</p>
    </Lateral>
  )
}

function Corrigir({ q, aoFechar, aoSalvar }: { q: QuestaoCompleta; aoFechar: () => void; aoSalvar: () => void }) {
  const aviso = useAviso()
  const ed = q.edicao
  const [enunciado, setEnunciado] = useState(ed.en)
  const [apoio, setApoio] = useState(ed.apoio ?? '')
  const [alts, setAlts] = useState<Record<string, string>>({ ...ed.alt })
  const [resposta, setResposta] = useState(ed.ok ?? (ed.st === 'anulada' ? 'anulada' : 'ausente'))
  const [salvando, setSalvando] = useState(false)
  const [confirmaReverter, setConfirmaReverter] = useState(false)
  const letras = Object.keys(alts).sort()

  async function salvar() {
    setSalvando(true)
    try {
      await apiConf.corrigir(q.id, { enunciado, texto_apoio: apoio, alternativas: alts, resposta })
      aviso('Correção salva. Ela vale em todos os cadernos desta questão.')
      aoSalvar()
    } catch (e) { aviso(`Não consegui salvar: ${e instanceof Error ? e.message : e}`, { erro: true }) } finally { setSalvando(false) }
  }
  async function reverter() {
    setSalvando(true)
    try { await apiConf.reverter(q.id); aviso('Voltou para a leitura original.'); aoSalvar() }
    catch (e) { aviso(`Não consegui reverter: ${e instanceof Error ? e.message : e}`, { erro: true }) } finally { setSalvando(false) }
  }
  return (
    <Lateral titulo="Corrigir texto e gabarito" sub="Copie do PDF o que o leitor errou. A leitura original fica guardada." larga aoFechar={aoFechar} foco="textarea"
      rodape={<>
        {q.corrigida && (confirmaReverter
          ? <button className="btn btn-perigo-cheio" onClick={reverter} disabled={salvando} style={{ marginRight: 'auto' }}>Descartar minha correção</button>
          : <button className="btn btn-perigo" onClick={() => setConfirmaReverter(true)} style={{ marginRight: 'auto' }}><Icone nome="desfazer" tamanho={16} /> Voltar à leitura original</button>)}
        <button className="btn" onClick={aoFechar}>Cancelar</button>
        <button className="btn btn-primario" onClick={salvar} disabled={salvando}>Salvar correção</button>
      </>}>
      <div className="campo"><label htmlFor="c-apoio">Texto de apoio</label>
        <textarea id="c-apoio" className="area area-leitura" value={apoio} onChange={(e) => setApoio(e.target.value)} rows={4} /></div>
      <div className="campo"><label htmlFor="c-enun">Enunciado</label>
        <textarea id="c-enun" className="area area-leitura" value={enunciado} onChange={(e) => setEnunciado(e.target.value)} rows={6} /></div>
      {letras.map((l) => (
        <div className="campo" key={l}><label htmlFor={`c-${l}`}>Alternativa {l}</label>
          <textarea id={`c-${l}`} className="area area-leitura" style={{ minHeight: 56 }} value={alts[l]} onChange={(e) => setAlts({ ...alts, [l]: e.target.value })} rows={2} /></div>
      ))}
      <div className="campo"><label htmlFor="c-resp">Resposta certa</label>
        <select id="c-resp" className="selecao" value={resposta} onChange={(e) => setResposta(e.target.value)}>
          {letras.map((l) => <option key={l} value={l}>Alternativa {l}</option>)}
          <option value="anulada">Questão anulada</option><option value="ausente">Sem gabarito</option>
        </select></div>
    </Lateral>
  )
}

function RemoverDialogo({ q, aoFechar, aoConfirmar, ocupado }: { q: QuestaoCompleta; aoFechar: () => void; aoConfirmar: (motivo: string) => void; ocupado: boolean }) {
  const [motivo, setMotivo] = useState('')
  return (
    <Confirmar titulo={`Remover a questão ${q.aplicacao.numero} de “${q.aplicacao.concurso_nome.slice(0, 60)}”?`} verbo="Remover questão" ocupado={ocupado}
      aoFechar={aoFechar} aoConfirmar={() => aoConfirmar(motivo)}
      corpo={<>
        <p>Ela sai da lista, do mapa de artigos e da exportação. Nada é apagado: dá para restaurar depois.</p>
        <div className="campo"><label htmlFor="mot">Motivo (opcional)</label>
          <input id="mot" className="entrada" value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Ex.: questão repetida, prova discursiva" /></div>
      </>} />
  )
}

function RemoverFiltroDialogo({ total, descricao, aoFechar, aoConfirmar, ocupado }: { total: number; descricao: string; aoFechar: () => void; aoConfirmar: (motivo: string) => void; ocupado: boolean }) {
  const [motivo, setMotivo] = useState('')
  return (
    <Confirmar titulo={`Remover as ${fmt(total)} questões deste filtro?`} verbo={`Remover ${fmt(total)} questões`} ocupado={ocupado}
      aoFechar={aoFechar} aoConfirmar={() => aoConfirmar(motivo)}
      corpo={<>
        <p>Filtro: <b>{descricao}</b>.</p>
        <p>Elas saem da lista, do mapa de artigos e da exportação, inclusive as que você já marcou como certas. Nada é apagado: o aviso depois da remoção tem “Desfazer”, e depois dá para restaurar em “Mais filtros › Removidas › Só as removidas”.</p>
        <div className="campo"><label htmlFor="motfiltro">Motivo (opcional)</label>
          <input id="motfiltro" className="entrada" value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Ex.: Língua Portuguesa fora do escopo" /></div>
      </>} />
  )
}

function Atalhos({ aoFechar }: { aoFechar: () => void }) {
  const linhas: [string, string][] = [
    ['J  ou  ↓', 'Próxima questão'], ['K  ou  ↑', 'Questão anterior'], ['V', 'Marcar como certa e ir para a próxima'], ['E', 'Marcar erro'],
    ['C', 'Corrigir texto e gabarito'], ['X', 'Remover a questão'], ['P', 'Alternar entre texto lido e PDF (em telas estreitas)'], ['T', 'Trocar o PDF entre prova e gabarito'],
    ['+  −  0', 'Aumentar, diminuir ou voltar ao tamanho do texto'],
    ['/', 'Buscar'], ['G depois P, C, D ou M', 'Ir para Painel, Conferir, Cadernos ou Mapa'], ['?', 'Mostrar esta ajuda'], ['Esc', 'Fechar painéis'],
  ]
  return (
    <Lateral titulo="Atalhos de teclado" sub="Valem quando o cursor não está num campo de texto." aoFechar={aoFechar}>
      <dl className="def" style={{ gridTemplateColumns: 'auto 1fr', gap: '12px 20px' }}>
        {linhas.map(([t, d]) => <div key={t} style={{ display: 'contents' }}><dt><kbd>{t}</kbd></dt><dd>{d}</dd></div>)}
      </dl>
    </Lateral>
  )
}
