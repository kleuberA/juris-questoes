import { useEffect, useState } from 'react'
import { apiConf, type CadernoLinha } from './api'
import { useAtrasado, useCarregar } from './hooks'
import { Icone } from './icones'
import { link, useRota, type Params } from './rota'
import { Chip, comAno, Esqueletos, FaixaErro, fmt, Lateral, NOMES_BANCA, Vazio } from './ui'

// Cadernos — pattern "List / Index": todas as provas lidas, com a saúde da leitura de cada uma.
const STATUS: Record<string, { rotulo: string; tom: 'ok' | 'aviso' | 'erro' }> = {
  ok: { rotulo: 'Sem alertas', tom: 'ok' }, revisar: { rotulo: 'Revisar', tom: 'aviso' }, falha: { rotulo: 'Falhou', tom: 'erro' },
}

export function Cadernos({ params }: { params: Params }) {
  const { mudar } = useRota()
  const [q, setQ] = useState(params.q ?? '')
  const qAtrasado = useAtrasado(q, 350)
  useEffect(() => { if (qAtrasado !== (params.q ?? '')) mudar({ q: qAtrasado, pagina: '' }) }, [qAtrasado]) // eslint-disable-line react-hooks/exhaustive-deps
  const pagina = Number(params.pagina || 1)
  const opcoes = useCarregar(() => apiConf.opcoes(), [])
  const lista = useCarregar(
    () => apiConf.cadernos({ banca: params.banca, concurso: params.concurso, status: params.status, q: params.q, pagina }),
    [params.banca, params.concurso, params.status, params.q, pagina])
  const [aberto, setAberto] = useState<CadernoLinha | null>(null)
  const d = lista.dados
  const paginas = d ? Math.max(1, Math.ceil(d.total / d.por_pagina)) : 1

  return (
    <div className="pagina">
      <div className="pagina-cab">
        <div><h1>Cadernos</h1><p>Cada PDF de prova lido, quantas questões saíram e o que o leitor estranhou.</p></div>
      </div>
      <div className="barra-filtros">
        <div className="busca">
          <Icone nome="busca" tamanho={16} />
          <input className="entrada" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Buscar concurso ou cargo" aria-label="Buscar cadernos" />
        </div>
        <div className="campo"><label htmlFor="f-banca">Banca</label>
          <select id="f-banca" className="selecao" value={params.banca ?? ''} onChange={(e) => mudar({ banca: e.target.value, concurso: '', pagina: '' })}>
            <option value="">Todas</option>{opcoes.dados?.bancas.map((b) => <option key={b.id} value={b.id}>{b.nome}</option>)}
          </select></div>
        <div className="campo"><label htmlFor="f-status">Leitura</label>
          <select id="f-status" className="selecao" value={params.status ?? ''} onChange={(e) => mudar({ status: e.target.value, pagina: '' })}>
            <option value="">Todas</option><option value="ok">Sem alertas</option><option value="revisar">Revisar</option><option value="falha">Falhou</option>
          </select></div>
        {params.concurso && <button className="btn" onClick={() => mudar({ concurso: '', pagina: '' })}>Tirar filtro de concurso <Icone nome="fechar" tamanho={14} /></button>}
      </div>

      {lista.erro && <FaixaErro aoTentar={lista.recarregar}>Não consegui carregar os cadernos: {lista.erro}</FaixaErro>}
      <div className="moldura">
        <div className="moldura-rolagem">
          <table className="tabela tabela-cartoes">
            <thead><tr>
              <th scope="col">Concurso e cargo</th><th scope="col">Banca</th><th scope="col">Leitura</th>
              <th scope="col" className="dir">Questões</th><th scope="col" className="dir">Sem gabarito</th><th scope="col">Vínculo do gabarito</th>
            </tr></thead>
            <tbody>
              {!d && !lista.erro && <tr><td colSpan={6}><Esqueletos n={6} altura={44} /></td></tr>}
              {d?.cadernos.map((c) => (
                <tr key={c.id} tabIndex={0} onClick={() => setAberto(c)} onKeyDown={(e) => { if (e.key === 'Enter') setAberto(c) }}>
                  <td><div className="celula-dupla"><b>{comAno(c.concurso_nome, c.ano)}</b><span>{c.cargo}{c.tipo ? ` · tipo ${c.tipo}` : ''}</span></div></td>
                  <td data-rot="Banca">{NOMES_BANCA[c.banca] ?? c.banca}</td>
                  <td data-rot="Leitura"><Chip tom={STATUS[c.status]?.tom}>{STATUS[c.status]?.rotulo ?? c.status}</Chip>{c.alertas.length > 0 && <span className="meta"> {c.alertas.length} alerta{c.alertas.length > 1 ? 's' : ''}</span>}</td>
                  <td className="dir" data-rot="Questões">{fmt(c.lidas)}{c.esperado ? <span className="meta"> / {fmt(c.esperado)}</span> : null}</td>
                  <td className="dir" data-rot="Sem gabarito">{c.sem_gabarito ? <Chip tom="erro">{fmt(c.sem_gabarito)}</Chip> : '–'}</td>
                  <td data-rot="Vínculo">{c.vinculo ? <Chip tom={c.vinculo === 'alta' ? 'ok' : 'aviso'}>{c.vinculo}</Chip> : '–'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {d && d.cadernos.length === 0 && <Vazio titulo="Nenhum caderno encontrado" centro>Mude a busca ou tire algum filtro.</Vazio>}
        </div>
        <div className="paginacao">
          <span>{d ? `${fmt(d.total)} cadernos · página ${pagina} de ${fmt(paginas)}` : 'Carregando…'}</span>
          <span style={{ display: 'flex', gap: 8 }}>
            <button className="btn" disabled={pagina <= 1} onClick={() => mudar({ pagina: String(pagina - 1) }, false)}>Anterior</button>
            <button className="btn" disabled={pagina >= paginas} onClick={() => mudar({ pagina: String(pagina + 1) }, false)}>Próxima</button>
          </span>
        </div>
      </div>

      {aberto && (
        <Lateral titulo={aberto.concurso_nome} sub={`${aberto.cargo}${aberto.tipo ? ` · tipo ${aberto.tipo}` : ''}`} aoFechar={() => setAberto(null)}
          rodape={<a className="btn btn-primario" style={{ textDecoration: 'none' }} href={link('conferir', { caderno: String(aberto.id), todas: '1' })} onClick={() => setAberto(null)}>Conferir as questões deste caderno</a>}>
          <div><Chip tom={STATUS[aberto.status]?.tom}>{STATUS[aberto.status]?.rotulo}</Chip></div>
          {aberto.alertas.length > 0 && (
            <div><h4 style={{ marginBottom: 8 }}>O que o leitor estranhou</h4>
              <ul className="alerta-lista">{aberto.alertas.map((a, i) => <li key={i}><Icone nome="aviso" tamanho={16} /><span>{a}</span></li>)}</ul></div>
          )}
          <dl className="def">
            <dt>Questões lidas</dt><dd>{fmt(aberto.lidas)}{aberto.esperado ? ` de ${fmt(aberto.esperado)} esperadas` : ''}</dd>
            <dt>Sem gabarito</dt><dd>{fmt(aberto.sem_gabarito)}</dd>
            <dt>Vínculo do gabarito</dt><dd>{aberto.vinculo ?? 'não se aplica'}</dd>
            {aberto.secao && <><dt>Seção usada</dt><dd>{aberto.secao}</dd></>}
            {aberto.situacao && <><dt>Situação</dt><dd>{aberto.situacao}</dd></>}
            <dt>Fase</dt><dd>{aberto.fase}</dd>
          </dl>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {aberto.pdf && <a className="btn" href={apiConf.urlPdf(aberto.id)} target="_blank" rel="noreferrer"><Icone nome="externo" tamanho={16} /> PDF da prova</a>}
            <a className="btn" href={aberto.url_prova} target="_blank" rel="noreferrer"><Icone nome="externo" tamanho={16} /> Origem da prova</a>
            {aberto.url_gabarito && <a className="btn" href={aberto.url_gabarito} target="_blank" rel="noreferrer"><Icone nome="externo" tamanho={16} /> Gabarito</a>}
          </div>
        </Lateral>
      )}
    </div>
  )
}
