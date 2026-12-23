import { useEffect, useState } from 'react'
import { api, NOMES_FONTE, type AreaInteresse, type Disciplina, type Filtros, type Previa } from './api'
import { Limpeza } from './Limpeza'
import { useAtrasado, useCarregar } from './hooks'
import { Icone } from './icones'
import { useRota, type Params } from './rota'
import { Chip, Confirmar, Esqueletos, FaixaErro, fmt, Lateral, pct, useAviso, Vazio } from './ui'

// Mapa de artigos — pattern "Analytics": filtra o recorte, vê o que mais cai e abre o artigo ou a questão.
type Aba = 'artigos' | 'leis' | 'disciplinas' | 'questoes' | 'limpeza'
const ABAS: [Aba, string][] = [['artigos', 'Artigos mais cobrados'], ['leis', 'Leis'], ['disciplinas', 'Disciplinas'], ['questoes', 'Questões'], ['limpeza', 'Limpeza']]
type Alvo = { norma: string; artigo?: string; titulo: string; sub: string }

const filtrosDe = (p: Params): Filtros => ({
  banca: p.banca ?? '', anos: p.anos ?? '', concurso: p.concurso ?? '', cargo: p.cargo ?? '',
  disciplina: p.disciplina ?? '', norma: p.norma ?? '', revisar: p.revisar === '1',
})

export function Mapa() {
  const { params, mudar } = useRota()
  const filtros = filtrosDe(params)
  const aba = (ABAS.find(([a]) => a === params.aba)?.[0] ?? 'artigos') as Aba
  const [versao, setVersao] = useState(0)
  const [alvo, setAlvo] = useState<Alvo | null>(null)
  const [questao, setQuestao] = useState<string | null>(null)
  const chave = JSON.stringify([filtros, versao])
  const f = (parcial: Partial<Filtros>) => {
    const novo: Params = {}
    for (const [k, v] of Object.entries(parcial)) novo[k] = v === true ? '1' : v === false ? '' : String(v)
    setAlvo(null)
    mudar(novo)
  }

  const opcoes = useCarregar(() => api.opcoes(), [versao])
  const resumo = useCarregar(() => api.resumo(filtros), [chave])
  const buscaA = useAtrasado('', 250)
  const provas = useCarregar(() => api.provas({ banca: filtros.banca, anos: filtros.anos, q: buscaA }), [filtros.banca, filtros.anos, buscaA])
  const r = resumo.dados
  const base = r?.juridicas ?? r?.questoes ?? 0
  const anosSel = new Set(filtros.anos.split(',').filter(Boolean))
  const alternarAno = (a: string) => { const s = new Set(anosSel); if (s.has(a)) s.delete(a); else s.add(a); f({ anos: [...s].sort().join(',') }) }

  return (
    <div className="pagina">
      <div className="pagina-cab">
        <div><h1>Mapa de artigos</h1><p>O que cada prova cobra da lei. Sem a opção de sugestões, só entra o que tem precisão medida de 90% ou mais.</p></div>
      </div>

      <div className="barra-filtros">
        <div className="campo"><label htmlFor="m-banca">Banca</label>
          <select id="m-banca" className="selecao" value={filtros.banca} onChange={(e) => f({ banca: e.target.value, concurso: '', cargo: '' })}>
            <option value="">Todas</option>{opcoes.dados?.bancas.map((b) => <option key={b.id} value={b.id}>{b.nome} ({b.concursos})</option>)}
          </select></div>
        <div className="campo" style={{ width: 260 }}><label htmlFor="m-prova">Prova</label>
          <select id="m-prova" className="selecao" value={filtros.concurso} onFocus={() => undefined} onChange={(e) => f({ concurso: e.target.value, cargo: '' })}>
            <option value="">Todas</option>
            {filtros.concurso && !provas.dados?.provas.some((p) => p.id === filtros.concurso) && <option value={filtros.concurso}>{filtros.concurso}</option>}
            {provas.dados?.provas.slice(0, 300).map((p) => <option key={p.id} value={p.id}>{p.nome.slice(0, 60)} ({p.ano ?? 's/ ano'})</option>)}
          </select></div>
        <div className="campo" style={{ width: 240 }}><label htmlFor="m-lei">Lei</label>
          <select id="m-lei" className="selecao" value={filtros.norma} onChange={(e) => f({ norma: e.target.value })}>
            <option value="">Todas</option>
            {opcoes.dados?.leis.slice(0, 150).map((l) => <option key={l.id} value={l.id}>{l.sigla ? `${l.sigla} — ` : ''}{l.nome.slice(0, 48)} ({fmt(l.questoes)})</option>)}
          </select></div>
        <div className="campo" style={{ width: 220 }}><label htmlFor="m-disc">Disciplina</label>
          <select id="m-disc" className="selecao" value={filtros.disciplina} onChange={(e) => f({ disciplina: e.target.value })}>
            <option value="">Todas</option>{opcoes.dados?.disciplinas.map((d) => <option key={d.nome} value={d.nome}>{d.nome} ({fmt(d.questoes)})</option>)}
          </select></div>
        <label style={{ display: 'flex', gap: 8, alignItems: 'center', minHeight: 44, fontSize: 'var(--t-sec)' }}>
          <input type="checkbox" checked={filtros.revisar} onChange={(e) => f({ revisar: e.target.checked })} /> Incluir sugestões não conferidas
        </label>
      </div>
      {opcoes.dados && opcoes.dados.anos.length > 0 && (
        <div className="anos-linha" role="group" aria-label="Ano">
          {opcoes.dados.anos.map((a) => (
            <button key={a} className="btn" aria-pressed={anosSel.has(String(a))} onClick={() => alternarAno(String(a))}
              style={anosSel.has(String(a)) ? { background: 'var(--acento-suave)', borderColor: 'var(--acento)', color: 'var(--acento)' } : undefined}>{a}</button>
          ))}
          {(anosSel.size > 0 || filtros.concurso || filtros.banca || filtros.norma || filtros.disciplina) && (
            <button className="btn btn-fantasma" onClick={() => { setAlvo(null); mudar({ banca: '', anos: '', concurso: '', cargo: '', disciplina: '', norma: '' }) }}>Limpar filtros</button>
          )}
        </div>
      )}

      {(resumo.erro || opcoes.erro) && <FaixaErro aoTentar={resumo.recarregar}>Não consegui ler os dados: {resumo.erro || opcoes.erro}</FaixaErro>}

      <div className="kpis" aria-busy={resumo.carregando}>
        <div className="painel kpi"><b>{r ? fmt(r.questoes) : '–'}</b><span>questões em {fmt(r?.cadernos ?? 0)} cadernos</span></div>
        <div className="painel kpi"><b>{r?.juridicas != null ? fmt(r.juridicas) : '–'}</b><span>jurídicas</span></div>
        <div className="painel kpi"><b>{r ? fmt(r.com_lei) : '–'}</b><span>com a lei identificada · {pct(r?.com_lei ?? 0, base)}</span></div>
        <div className="painel kpi"><b>{r ? fmt(r.com_artigo) : '–'}</b><span>com o artigo identificado · {pct(r?.com_artigo ?? 0, base)}</span></div>
        <div className="painel kpi"><b>{r ? fmt(r.artigos_distintos) : '–'}</b><span>artigos diferentes cobrados</span></div>
      </div>

      <div className="abas" role="tablist">
        {ABAS.map(([id, nome]) => <button key={id} role="tab" aria-selected={aba === id} onClick={() => { setAlvo(null); mudar({ aba: id }) }}>{nome}</button>)}
      </div>

      <div className={`mapa-grade ${alvo ? 'com-painel' : ''}`}>
        <div style={{ minWidth: 0 }}>
          {aba === 'artigos' && <Artigos filtros={filtros} chave={chave} alvo={alvo} escolher={setAlvo} />}
          {aba === 'leis' && <Leis filtros={filtros} chave={chave} alvo={alvo} escolher={setAlvo} />}
          {aba === 'disciplinas' && <Disciplinas filtros={filtros} chave={chave} escolher={(d) => f({ disciplina: d, aba: 'artigos' } as never)} aoMudar={() => setVersao((v) => v + 1)} />}
          {aba === 'questoes' && <Questoes filtros={filtros} chave={chave} abrir={setQuestao} />}
          {aba === 'limpeza' && <Limpeza filtros={filtros} versao={versao} abrir={setQuestao} aoMudar={() => setVersao((v) => v + 1)} />}
        </div>
        {alvo && <DetalheAlvo key={`${alvo.norma}|${alvo.artigo}|${chave}`} filtros={filtros} alvo={alvo} fechar={() => setAlvo(null)} abrirQuestao={setQuestao} />}
      </div>
      {questao && <JanelaQuestao id={questao} fechar={() => setQuestao(null)} />}
    </div>
  )
}

type PropsR = { filtros: Filtros; chave: string; alvo: Alvo | null; escolher: (a: Alvo) => void }

function Artigos({ filtros, chave, alvo, escolher }: PropsR) {
  const { dados, erro } = useCarregar(() => api.artigos(filtros), [chave])
  if (erro) return <FaixaErro>{erro}</FaixaErro>
  if (!dados) return <div className="moldura"><Esqueletos n={8} altura={52} /></div>
  if (!dados.artigos.length) return <div className="moldura"><Vazio titulo="Nada neste recorte" centro>{filtros.revisar ? 'Tente tirar algum filtro.' : 'Nenhum artigo confiável aqui. Marque “Incluir sugestões não conferidas” para ver os palpites.'}</Vazio></div>
  const maior = dados.artigos[0].questoes
  return (
    <div className="moldura rank">
      {dados.artigos.map((a) => {
        const lei = a.sigla || a.norma_nome
        return (
          <button key={a.norma + a.artigo} className="rank-linha" aria-pressed={alvo?.norma === a.norma && alvo?.artigo === a.artigo}
            onClick={() => escolher({ norma: a.norma, artigo: a.artigo, titulo: `Art. ${a.artigo} · ${lei}`, sub: a.norma_nome })}>
            <b>Art. {a.artigo} <span className="suave" style={{ fontWeight: 400 }}>{lei}</span></b>
            <span className="valor">{fmt(a.questoes)} <span className="meta">{pct(a.questoes, dados.total_questoes)}</span></span>
            <span className="fio"><span style={{ width: `${(100 * a.questoes) / maior}%` }} /></span>
            <span className="detalhe">{a.rubrica || a.texto || ''}{a.rubrica || a.texto ? ' · ' : ''}{a.concursos} provas · {a.de === a.ate ? a.de : `${a.de ?? '?'}–${a.ate ?? '?'}`}{a.questoes > a.ok ? ` · ${a.questoes - a.ok} sugestões` : ''}</span>
          </button>
        )
      })}
    </div>
  )
}

function Leis({ filtros, chave, alvo, escolher }: PropsR) {
  const { dados, erro } = useCarregar(() => api.leis(filtros), [chave])
  if (erro) return <FaixaErro>{erro}</FaixaErro>
  if (!dados) return <div className="moldura"><Esqueletos n={8} altura={52} /></div>
  if (!dados.leis.length) return <div className="moldura"><Vazio titulo="Nada neste recorte" centro>Tente tirar algum filtro.</Vazio></div>
  const maior = dados.leis[0].questoes
  return (
    <div className="moldura rank">
      {dados.leis.map((l) => (
        <button key={l.norma} className="rank-linha" aria-pressed={alvo?.norma === l.norma && !alvo.artigo} onClick={() => escolher({ norma: l.norma, titulo: l.sigla || l.nome, sub: l.nome })}>
          <b>{l.sigla || l.nome}{l.sigla && <span className="suave" style={{ fontWeight: 400 }}> {l.nome}</span>}</b>
          <span className="valor">{fmt(l.questoes)} <span className="meta">{pct(l.questoes, dados.total_questoes)}</span></span>
          <span className="fio"><span style={{ width: `${(100 * l.questoes) / maior}%` }} /></span>
          <span className="detalhe">{l.concursos} provas · {pct(l.com_artigo, l.questoes)} com o artigo identificado</span>
        </button>
      ))}
    </div>
  )
}

function Questoes({ filtros, chave, abrir }: { filtros: Filtros; chave: string; abrir: (id: string) => void }) {
  const [pagina, setPagina] = useState(1)
  useEffect(() => setPagina(1), [chave])
  const { dados, erro } = useCarregar(() => api.questoes(filtros, { pagina }), [chave, pagina])
  if (erro) return <FaixaErro>{erro}</FaixaErro>
  if (!dados) return <div className="moldura"><Esqueletos n={6} altura={72} /></div>
  const paginas = Math.max(1, Math.ceil(dados.total / dados.por_pagina))
  return (
    <div className="moldura">
      {dados.questoes.map((q) => (
        <button key={q.id} className="q-resumo" onClick={() => abrir(q.id)}>
          <span className="meta">{q.concurso} · {q.ano ?? 's/ ano'} · {q.cargo}{q.numero ? ` · questão ${q.numero}` : ''}</span>
          <p>{q.resumo}</p>
          <span style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>{q.artigos.map((a) => <Chip key={a.norma + a.artigo} tom={a.status === 'ok' ? 'ok' : 'aviso'}>art. {a.artigo} · {a.norma.split(':')[0].toUpperCase()} {a.norma.split(':')[1]}</Chip>)}</span>
        </button>
      ))}
      <div className="paginacao">
        <span>{fmt(dados.total)} questões · página {pagina} de {fmt(paginas)}</span>
        <span style={{ display: 'flex', gap: 8 }}>
          <button className="btn" disabled={pagina <= 1} onClick={() => setPagina(pagina - 1)}>Anterior</button>
          <button className="btn" disabled={pagina >= paginas} onClick={() => setPagina(pagina + 1)}>Próxima</button>
        </span>
      </div>
    </div>
  )
}

function DetalheAlvo({ filtros, alvo, fechar, abrirQuestao }: { filtros: Filtros; alvo: Alvo; fechar: () => void; abrirQuestao: (id: string) => void }) {
  const [pagina, setPagina] = useState(1)
  const chave = JSON.stringify([filtros, alvo.norma, alvo.artigo])
  const texto = useCarregar(() => (alvo.artigo ? api.textoArtigo(alvo.norma, alvo.artigo) : Promise.resolve(null)), [alvo.norma, alvo.artigo]).dados
  const evolucao = useCarregar(() => api.evolucao(filtros, alvo.norma, alvo.artigo), [chave]).dados?.anos ?? []
  const lista = useCarregar(() => api.questoes(filtros, { norma: alvo.norma, artigo: alvo.artigo, pagina }), [chave, pagina])
  const maior = Math.max(1, ...evolucao.map((a) => a.questoes))
  const total = lista.dados?.total ?? 0
  const paginas = Math.max(1, Math.ceil(total / (lista.dados?.por_pagina ?? 50)))
  return (
    <section className="painel" aria-label={`Detalhe: ${alvo.titulo}`} style={{ position: 'sticky', top: 0 }}>
      <div className="painel-cab">
        <div style={{ minWidth: 0 }}><h3>{alvo.titulo}</h3><div className="meta">{alvo.sub}</div></div>
        <button className="btn btn-fantasma btn-icone" onClick={fechar} aria-label="Fechar detalhe"><Icone nome="fechar" /></button>
      </div>
      <div className="painel-corpo" style={{ display: 'grid', gap: 16 }}>
        {texto?.tem_texto && <div>{texto.secao && <div className="meta" style={{ marginBottom: 4 }}>{texto.secao}</div>}<div className="texto-prova texto-apoio">{texto.texto}</div></div>}
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <a className="btn" href={`/lei.html?norma=${encodeURIComponent(alvo.norma)}`} target="_blank" rel="noreferrer"><Icone nome="externo" tamanho={16} /> Mapa da lei</a>
          {texto?.url && <a className="btn" href={texto.url} target="_blank" rel="noreferrer"><Icone nome="externo" tamanho={16} /> Planalto</a>}
        </div>
        {evolucao.length > 0 && (
          <div><h4 style={{ fontSize: 'var(--t-sec)' }}>Questões por ano</h4>
            <div className="ev" role="img" aria-label="Questões por ano">
              {evolucao.map((a) => <div key={String(a.ano)} title={`${a.ano ?? 's/ ano'}: ${a.questoes}`}><span className="num">{a.questoes}</span><i style={{ height: `${(100 * a.questoes) / maior}%` }} /><span>{a.ano ? String(a.ano).slice(2) : '?'}</span></div>)}
            </div></div>
        )}
        <div><h4 style={{ fontSize: 'var(--t-sec)', marginBottom: 4 }}>{fmt(total)} questões</h4>
          <div style={{ border: '1px solid var(--linha)', borderRadius: 'var(--raio-p)', overflow: 'hidden' }}>
            {lista.dados?.questoes.map((q) => (
              <button key={q.id} className="q-resumo" onClick={() => abrirQuestao(q.id)}>
                <span className="meta">{q.concurso} · {q.ano ?? 's/ ano'} · {q.cargo}</span><p>{q.resumo}</p></button>
            ))}
          </div>
          {paginas > 1 && <div className="paginacao" style={{ borderTop: 'none', padding: '12px 0 0' }}>
            <button className="btn" disabled={pagina <= 1} onClick={() => setPagina(pagina - 1)}>Anterior</button>
            <span>{pagina}/{paginas}</span>
            <button className="btn" disabled={pagina >= paginas} onClick={() => setPagina(pagina + 1)}>Próxima</button></div>}
        </div>
      </div>
    </section>
  )
}

function JanelaQuestao({ id, fechar }: { id: string; fechar: () => void }) {
  const { dados: q, erro } = useCarregar(() => api.questao(id), [id])
  const noMapa = q?.sugestoes.filter((s) => s.no_mapa) ?? []
  return (
    <Lateral larga titulo="Questão" aoFechar={fechar}
      sub={q?.aplicacao ? `${q.aplicacao.concurso} · ${q.aplicacao.ano ?? 's/ ano'} · ${q.aplicacao.cargo} · questão ${q.aplicacao.numero}${q.disciplina ? ` · ${q.disciplina}` : ''}` : 'Carregando…'}
      rodape={<a className="btn" href={`#/conferir?sel=${encodeURIComponent(id)}&todas=1`} onClick={fechar}>Conferir contra o PDF</a>}>
      {erro && <FaixaErro>{erro}</FaixaErro>}
      {q && (
        <>
          {q.anulada && <div><Chip tom="aviso">Anulada</Chip></div>}
          {q.texto_apoio && <div className="texto-prova texto-apoio">{q.texto_apoio}</div>}
          <div className="texto-prova">{q.enunciado}</div>
          <div className="alts">{q.alternativas.map((a) => <div key={a.letra} className={`alt ${a.correta ? 'correta' : ''}`}><span className="letra">{a.letra}</span><span className="texto-prova">{a.texto}</span></div>)}</div>
          <h4>Artigos ligados a esta questão</h4>
          {noMapa.length === 0 && <p className="sec suave">Nenhum artigo no mapa. Abra a revisão de artigos para indicar o artigo.</p>}
          {noMapa.map((s) => (
            <div className="citacao" key={s.norma + s.artigo}>
              <span style={{ display: 'flex', gap: 8, justifyContent: 'space-between', flexWrap: 'wrap' }}><b>Art. {s.artigo} · {s.nome}</b>
                <span style={{ display: 'flex', gap: 4 }}><Chip tom={s.status === 'ok' ? 'ok' : 'aviso'}>{s.status === 'ok' ? 'confiável' : 'sugestão'}</Chip><Chip>{NOMES_FONTE[s.fonte] ?? s.fonte}</Chip></span></span>
              {s.texto && <q>{s.texto}</q>}
            </div>
          ))}
          <a className="sec" href={`/revisao.html?id=${encodeURIComponent(id)}`} target="_blank" rel="noreferrer">Abrir na revisão de artigos</a>
        </>
      )}
    </Lateral>
  )
}

function Disciplinas({ filtros, chave, escolher, aoMudar }: { filtros: Filtros; chave: string; escolher: (d: string) => void; aoMudar: () => void }) {
  const { dados, erro } = useCarregar(() => api.disciplinas(filtros), [chave])
  const aviso = useAviso()
  const [remover, setRemover] = useState<Disciplina | null>(null)
  const [ocupado, setOcupado] = useState<string | null>(null)
  if (erro) return <FaixaErro>{erro}</FaixaErro>
  if (!dados) return <div className="moldura"><Esqueletos n={8} altura={52} /></div>
  const maior = Math.max(1, ...dados.disciplinas.map((d) => d.questoes))
  async function restaurar(nome: string) {
    setOcupado(nome)
    try { const r = await api.restaurarDisciplina(nome); aviso(`${nome}: ${fmt(r.restauradas)} questões voltaram para o mapa.`); aoMudar() }
    catch (e) { aviso(`Não consegui restaurar: ${(e as Error).message}`, { erro: true }) } finally { setOcupado(null) }
  }
  return (
    <>
      <AreasDeInteresse aoMudar={aoMudar} />
      <p className="sec suave" style={{ marginBottom: 12, maxWidth: '70ch' }}>A parte colorida da barra é legislação (questão jurídica ou com a lei identificada). Disciplinas quase sem cor (Medicina, TI, Português) são ruído e podem sair do mapa; as questões de legislação delas ficam.</p>
      <div className="moldura">
        {dados.disciplinas.map((d) => {
          const leg = Math.max(d.juridicas, d.com_lei)
          return (
            <div key={d.nome} className="cartao-disc">
              <div style={{ minWidth: 0 }}>
                <button className="btn btn-fantasma" style={{ padding: 0, minHeight: 28, fontWeight: 500 }} disabled={d.sem_disciplina} onClick={() => escolher(d.nome)}>{d.nome}</button>
                <div className="meta">{fmt(leg)} de legislação · {pct(leg, d.questoes)} · {fmt(d.questoes)} no total</div>
                <div className="barra" style={{ height: 6, marginTop: 6, width: `${(100 * d.questoes) / maior}%`, minWidth: 24 }}>
                  <span className="b-acento" style={{ width: pct(leg, d.questoes) }} /></div>
              </div>
              {!d.sem_disciplina && <button className="btn btn-perigo" onClick={() => setRemover(d)} aria-label={`Remover a disciplina ${d.nome} do mapa`}>Remover</button>}
            </div>
          )
        })}
      </div>
      {dados.excluidas.length > 0 && (
        <>
          <h3 style={{ margin: '24px 0 8px', fontSize: 'var(--t-corpo)' }}>Disciplinas fora do mapa</h3>
          <div className="moldura">
            {dados.excluidas.map((e) => (
              <div key={e.nome} className="cartao-disc">
                <div><b className="sec" style={{ fontWeight: 500 }}>{e.nome}</b>
                  <div className="meta">{fmt(e.removidas)} questões fora · {e.proteger ? 'as de legislação ficaram' : 'todas'} · desde {e.excluida_em.slice(0, 10)}</div></div>
                <button className="btn" disabled={ocupado === e.nome} onClick={() => restaurar(e.nome)}>{ocupado === e.nome ? 'Restaurando…' : 'Restaurar'}</button>
              </div>
            ))}
          </div>
        </>
      )}
      {remover && <ConfirmarRemocao disciplina={remover.nome} fechar={() => setRemover(null)} feito={(m) => { setRemover(null); aviso(m); aoMudar() }} />}
    </>
  )
}

function AreasDeInteresse({ aoMudar }: { aoMudar: () => void }) {
  const [versao, setVersao] = useState(0)
  const { dados, erro } = useCarregar(() => api.areas(), [versao])
  const aviso = useAviso()
  const [marcadas, setMarcadas] = useState<Set<string> | null>(null)      // null: painel fechado
  const [ocupado, setOcupado] = useState(false)
  if (erro) return <FaixaErro>{erro}</FaixaErro>
  if (!dados) return <div className="moldura" style={{ marginBottom: 20 }}><Esqueletos n={1} altura={52} /></div>
  const escolhidas = dados.disciplinas.filter((d) => d.escolhida)
  const direito = dados.disciplinas.filter((d) => d.grupo === 'direito' || d.id === 'legislacao_educacional')
  const resumo = !dados.filtro_ligado ? 'Todas as disciplinas' : dados.todo_o_direito ? 'Todo o Direito e a legislação' : escolhidas.map((d) => d.nome).join(', ')
  async function salvar(areas: string[] | null) {
    setOcupado(true)
    try {
      const r = await api.definirAreas(areas)
      aviso(`${fmt(r.dentro)} questões ficam; ${fmt(r.fora)} fora das suas áreas.`)
      setMarcadas(null); setVersao((v) => v + 1); aoMudar()
    } catch (e) { aviso(`Não consegui salvar as áreas: ${(e as Error).message}`, { erro: true }) } finally { setOcupado(false) }
  }
  function alternar(id: string) {
    setMarcadas((m) => { const n = new Set(m); if (n.has(id)) n.delete(id); else n.add(id); return n })
  }
  return (
    <section className="moldura" style={{ marginBottom: 20 }} aria-label="Áreas de interesse">
      <div className="cartao-disc">
        <div style={{ minWidth: 0 }}><b style={{ fontWeight: 500 }}>Áreas de interesse: {resumo}</b>
          <div className="meta">{fmt(dados.dentro)} questões ficam · {fmt(dados.fora)} fora das áreas (guardadas, não apagadas) · vale também para as próximas coletas</div></div>
        <button className="btn" aria-expanded={marcadas !== null} onClick={() => setMarcadas(marcadas ? null : new Set(escolhidas.map((d) => d.id)))}>{marcadas ? 'Cancelar' : 'Escolher áreas'}</button>
      </div>
      {marcadas && (
        <div style={{ padding: 16 }}>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
            <button className="btn" onClick={() => setMarcadas(new Set(direito.map((d) => d.id)))}>Marcar todo o Direito</button>
            <button className="btn" onClick={() => setMarcadas(new Set())}>Desmarcar tudo</button>
            <button className="btn" disabled={ocupado} onClick={() => salvar(null)}>Desligar o filtro</button>
          </div>
          {([['Direito e legislação', direito], ['Outras disciplinas', dados.disciplinas.filter((d) => !direito.includes(d))]] as [string, AreaInteresse[]][]).map(([titulo, lista]) => (
            <fieldset key={titulo} style={{ border: 0, padding: 0, margin: '0 0 16px' }}>
              <legend className="sec" style={{ fontWeight: 500, marginBottom: 8 }}>{titulo}</legend>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(230px, 1fr))', gap: 4 }}>
                {lista.map((d) => (
                  <label key={d.id} className="sec" style={{ display: 'flex', gap: 8, alignItems: 'center', minHeight: 32 }}>
                    <input type="checkbox" checked={marcadas.has(d.id)} onChange={() => alternar(d.id)} />{d.nome}</label>
                ))}
              </div>
            </fieldset>
          ))}
          <button className="btn btn-primario" disabled={ocupado || marcadas.size === 0} onClick={() => salvar([...marcadas])}>{ocupado ? 'Salvando…' : `Manter só ${fmt(marcadas.size)} áreas`}</button>
        </div>
      )}
    </section>
  )
}

function ConfirmarRemocao({ disciplina, fechar, feito }: { disciplina: string; fechar: () => void; feito: (msg: string) => void }) {
  const { dados: p, erro } = useCarregar<Previa>(() => api.previaExclusao(disciplina), [disciplina])
  const [proteger, setProteger] = useState(true)
  const [enviando, setEnviando] = useState(false)
  const [falha, setFalha] = useState<string | null>(null)
  const sairiam = p ? (proteger ? p.sairiam_protegendo : p.sairiam_todas) : 0
  async function confirmar() {
    setEnviando(true); setFalha(null)
    try { const r = await api.excluirDisciplina(disciplina, proteger); feito(`${disciplina}: ${fmt(r.removidas)} questões saíram do mapa. Questões novas dessa disciplina também saem a cada coleta.`) }
    catch (e) { setFalha((e as Error).message); setEnviando(false) }
  }
  return (
    <Confirmar titulo={`Remover “${disciplina}” do mapa?`} verbo={enviando ? 'Removendo…' : p ? `Remover ${fmt(sairiam)} questões` : 'Remover'} ocupado={!p || enviando || sairiam === 0}
      aoFechar={fechar} aoConfirmar={confirmar}
      corpo={<>
        {erro && <FaixaErro>{erro}</FaixaErro>}
        {!p && !erro && <p>Contando as questões…</p>}
        {p && <>
          <p>A disciplina tem <b>{fmt(p.questoes)}</b> questões; <b>{fmt(p.de_legislacao)}</b> são de legislação.</p>
          <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}><input type="checkbox" checked={proteger} onChange={(e) => setProteger(e.target.checked)} style={{ marginTop: 4 }} />
            <span>Manter as {fmt(p.de_legislacao)} de legislação<br /><span className="meta">Recomendado: a classificação de disciplina erra, e muita questão de lei cai em “Raciocínio Lógico” ou “Português”.</span></span></label>
          <p>Nada é apagado: as questões ficam marcadas como removidas e voltam com “Restaurar”.</p></>}
        {falha && <FaixaErro>{falha}</FaixaErro>}
      </>} />
  )
}
