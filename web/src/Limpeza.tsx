import { useEffect, useState } from 'react'
import { api, type Filtros, type GrupoLimpeza, type VerLimpeza } from './api'
import { useCarregar } from './hooks'
import { Chip, Confirmar, Esqueletos, FaixaErro, fmt, useAviso, Vazio } from './ui'

// Questões sem nenhuma lei nem artigo: ler, escolher e tirar do mapa. Nada é apagado (provas/limpeza.py).
const GRUPOS: { id: GrupoLimpeza; nome: string; um: string; dica: string; tom?: 'erro' | 'aviso' | 'ok' }[] = [
  { id: 'nao', nome: 'Não jurídicas', um: 'Não jurídica', dica: 'Português, informática, medicina e outros assuntos.', tom: 'erro' },
  { id: 'duvida', nome: 'Em dúvida', um: 'Em dúvida', dica: 'O sistema não conseguiu decidir. Vale olhar antes.', tom: 'aviso' },
  { id: 'juridica', nome: 'Jurídicas sem lei', um: 'Jurídica sem lei', dica: 'São de Direito: doutrina, jurisprudência ou lei não reconhecida. Cuidado ao remover.', tom: 'ok' },
]
const plural = (n: number) => `${fmt(n)} ${n === 1 ? 'questão' : 'questões'}`

export function Limpeza({ filtros, versao, abrir, aoMudar }: { filtros: Filtros; versao: number; abrir: (id: string) => void; aoMudar: () => void }) {
  const aviso = useAviso()
  const [ver, setVer] = useState<VerLimpeza>('candidatas')
  const [grupos, setGrupos] = useState<GrupoLimpeza[]>(['nao', 'duvida'])
  const [pagina, setPagina] = useState(1)
  const [marcadas, setMarcadas] = useState<Set<string>>(new Set())
  const [confirmar, setConfirmar] = useState(false)
  const [ocupado, setOcupado] = useState(false)
  const recorte = JSON.stringify([filtros, ver, grupos])
  useEffect(() => { setPagina(1); setMarcadas(new Set()) }, [recorte])
  const { dados, erro, carregando, recarregar } = useCarregar(() => api.limpeza(filtros, ver, grupos, pagina), [recorte, pagina, versao])

  if (erro && !dados) return <FaixaErro aoTentar={recarregar}>{erro}</FaixaErro>
  if (!dados) return <div className="moldura"><Esqueletos n={6} altura={72} /></div>
  const paginas = Math.max(1, Math.ceil(dados.total / dados.por_pagina))
  const daPagina = dados.questoes.map((q) => q.id)
  const todasMarcadas = daPagina.length > 0 && daPagina.every((i) => marcadas.has(i))

  async function executar(fazer: () => Promise<string | { texto: string; desfazer: () => Promise<unknown> }>) {
    setOcupado(true)
    try {
      const r = await fazer()
      if (typeof r === 'string') aviso(r)
      else aviso(r.texto, { acao: { rotulo: 'Desfazer', fazer: () => { void executar(async () => { await r.desfazer(); return 'Desfeito.' }) } } })
      setMarcadas(new Set())
      setConfirmar(false)
      aoMudar()
    } catch (e) {
      setConfirmar(false)
      aviso(`Não consegui concluir: ${(e as Error).message}`, { erro: true })
      recarregar()
    } finally { setOcupado(false) }
  }
  const remover = (ids: string[]) => executar(async () => {
    const r = await api.limpar('remover', ids)
    return { texto: `${plural(r.afetadas)} fora do mapa.`, desfazer: () => api.limpar('desfazer_remover', ids) }
  })
  const removerTodas = () => executar(async () => {
    const r = await api.limparTodas(filtros, grupos, dados!.total)
    return { texto: `${plural(r.afetadas)} fora do mapa.`, desfazer: () => api.limpar('desfazer_remover', r.ids) }
  })
  const manter = (ids: string[]) => executar(async () => {
    const r = await api.limpar('manter', ids)
    return { texto: `${plural(r.afetadas)} ${r.afetadas === 1 ? 'fica' : 'ficam'} no mapa e ${r.afetadas === 1 ? 'sai' : 'saem'} desta lista.`, desfazer: () => api.limpar('desfazer_manter', ids) }
  })
  const devolver = (ids: string[]) => executar(async () => {
    const r = await api.limpar(ver === 'removidas' ? 'restaurar' : 'desfazer_manter', ids)
    return ver === 'removidas' ? `${plural(r.afetadas)} de volta no mapa. A próxima coleta não tira de novo.` : `${plural(r.afetadas)} de volta na lista de limpeza.`
  })
  const mudarAutomatica = (ligada: boolean) => executar(async () => {
    const r = await api.limpezaAutomatica(ligada)
    return ligada ? `Ligada: ${plural(r.afetadas)} fora do mapa.` : 'Desligada: as que saíram sozinhas voltaram para a lista.'
  })
  const alternar = (id: string) => setMarcadas((m) => { const n = new Set(m); if (n.has(id)) n.delete(id); else n.add(id); return n })
  const alternarPagina = () => setMarcadas((m) => { const n = new Set(m); for (const i of daPagina) if (todasMarcadas) n.delete(i); else n.add(i); return n })
  const comJuridicas = grupos.includes('juridica') && dados.grupos.juridica > 0
  const lista = [...marcadas]

  return (
    <>
      <p className="sec suave" style={{ marginBottom: 12, maxWidth: '70ch' }}>Questões sem nenhuma lei ou artigo ligado a elas. Remover tira do mapa, da conferência e da exportação, mas nada é apagado: dá para restaurar aqui mesmo. O que você remover continua fora nas próximas coletas.{filtros.norma ? ' O filtro de lei não se aplica a esta aba.' : ''}</p>
      <label className="painel limpeza-auto">
        <input type="checkbox" checked={dados.automatica} disabled={ocupado} onChange={(e) => mudarAutomatica(e.target.checked)} />
        <span><b>Remover automaticamente as não jurídicas e as com imagem ou fórmula</b><span className="meta">A cada coleta. Quem cita uma lei não sai, nem com imagem. As em dúvida e as jurídicas sem lei esperam você. As que saem ficam em “Removidas”.</span></span>
      </label>
      <div className="limpeza-ver" role="group" aria-label="O que mostrar">
        {([['candidatas', 'Para limpar', dados.grupos.nao + dados.grupos.duvida + dados.grupos.juridica], ['removidas', 'Removidas', dados.removidas], ['mantidas', 'Mantidas', dados.mantidas]] as [VerLimpeza, string, number][]).map(([id, nome, n]) => (
          <button key={id} className="btn" aria-pressed={ver === id} onClick={() => setVer(id)}>{nome} ({fmt(n)})</button>
        ))}
      </div>

      {ver === 'candidatas' && (
        <fieldset className="limpeza-grupos">
          <legend className="so-leitor">Grupos que entram na lista</legend>
          {GRUPOS.map((g) => (
            <label key={g.id} className="painel limpeza-grupo">
              <input type="checkbox" checked={grupos.includes(g.id)} onChange={() => setGrupos((a) => (a.includes(g.id) ? a.filter((x) => x !== g.id) : [...a, g.id]))} />
              <span><b>{g.nome} · {fmt(dados.grupos[g.id])}</b><span className="meta">{g.dica}</span></span>
            </label>
          ))}
        </fieldset>
      )}

      <div className="moldura" aria-busy={carregando}>
        {dados.questoes.length > 0 && (
          <div className="limpeza-acoes">
            <label className="sec"><input type="checkbox" checked={todasMarcadas} onChange={alternarPagina} /> {marcadas.size ? `${fmt(marcadas.size)} ${marcadas.size === 1 ? 'marcada' : 'marcadas'}` : 'Marcar a página'}</label>
            <span className="limpeza-botoes">
              {ver === 'candidatas' ? (<>
                <button className="btn" disabled={ocupado || !marcadas.size} onClick={() => manter(lista)}>Manter marcadas</button>
                <button className="btn btn-perigo" disabled={ocupado || !marcadas.size} onClick={() => remover(lista)}>Remover marcadas</button>
                <button className="btn btn-perigo" disabled={ocupado || carregando} onClick={() => setConfirmar(true)}>Remover todas as {fmt(dados.total)}</button>
              </>) : (
                <button className="btn" disabled={ocupado || !marcadas.size} onClick={() => devolver(lista)}>{ver === 'removidas' ? 'Restaurar marcadas' : 'Devolver à lista de limpeza'}</button>
              )}
            </span>
          </div>
        )}
        {dados.questoes.map((q) => {
          const g = GRUPOS.find((x) => x.id === q.grupo)!
          return (
            <div key={q.id} className="limpeza-linha">
              <input type="checkbox" checked={marcadas.has(q.id)} onChange={() => alternar(q.id)} aria-label={`Marcar: ${q.resumo.slice(0, 80)}`} />
              <button className="q-resumo" onClick={() => abrir(q.id)}>
                <span className="meta">{q.concurso} · {q.ano ?? 's/ ano'} · {q.cargo}{q.numero ? ` · questão ${q.numero}` : ''}</span>
                <p>{q.resumo}</p>
                <span style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}><Chip tom={g.tom}>{g.um}</Chip>{ver === 'removidas' && <Chip>{q.figura ? 'Saiu sozinha: imagem ou fórmula' : q.automatica ? 'Saiu sozinha' : 'Você removeu'}</Chip>}{q.disciplina && <Chip>{q.disciplina}</Chip>}</span>
              </button>
            </div>
          )
        })}
        {!dados.questoes.length && (
          <Vazio titulo={ver === 'candidatas' ? (grupos.length ? 'Nada para limpar aqui' : 'Nenhum grupo marcado') : ver === 'removidas' ? 'Nenhuma questão removida por esta tela' : 'Nenhuma questão mantida'} centro>
            {ver === 'candidatas' ? (grupos.length ? 'Marque outro grupo acima ou tire algum filtro.' : 'Marque ao menos um grupo acima.') : 'O que você escolher na lista “Para limpar” aparece aqui.'}</Vazio>
        )}
        {dados.total > 0 && (
          <div className="paginacao">
            <span>{plural(dados.total)} · página {dados.pagina} de {fmt(paginas)}</span>
            <span style={{ display: 'flex', gap: 8 }}>
              <button className="btn" disabled={dados.pagina <= 1} onClick={() => setPagina(dados.pagina - 1)}>Anterior</button>
              <button className="btn" disabled={dados.pagina >= paginas} onClick={() => setPagina(dados.pagina + 1)}>Próxima</button>
            </span>
          </div>
        )}
      </div>

      {confirmar && (
        <Confirmar titulo={`Remover ${plural(dados.total)} do mapa?`} verbo={ocupado ? 'Removendo…' : `Remover ${plural(dados.total)}`} ocupado={ocupado}
          aoFechar={() => setConfirmar(false)} aoConfirmar={removerTodas}
          corpo={<>
            <ul style={{ margin: 0, paddingLeft: 20 }}>{GRUPOS.filter((g) => grupos.includes(g.id) && dados.grupos[g.id] > 0).map((g) => <li key={g.id}>{g.nome}: <b>{fmt(dados.grupos[g.id])}</b></li>)}</ul>
            {comJuridicas && <FaixaErro>{plural(dados.grupos.juridica)} {dados.grupos.juridica === 1 ? 'é' : 'são'} de Direito, só sem lei identificada. Desmarque “Jurídicas sem lei” se quiser ficar com elas.</FaixaErro>}
            <p>Vale para todas as páginas da lista, com os filtros atuais. Nada é apagado: elas ficam em “Removidas”.</p>
          </>} />
      )}
    </>
  )
}
