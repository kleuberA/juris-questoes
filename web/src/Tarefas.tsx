import { useCallback, useEffect, useRef, useState } from 'react'
import { apiConf, type Exportacao, type EstadoAtualizacao } from './api'
import { Icone } from './icones'
import { Confirmar, FaixaErro, fmt, Lateral, useAviso } from './ui'

// Exportar e atualizar sem sair do app: os mesmos comandos do terminal (provas/tarefa.py).

const ANO = new Date().getFullYear()
const duracao = (s: number) => (s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`)

/** Acompanha a atualização: consulta ao abrir e a cada 3 s enquanto ela roda. */
export function useAtualizacao(aoTerminar: () => void) {
  const [estado, setEstado] = useState<EstadoAtualizacao>({ situacao: 'parada' })
  const terminar = useRef(aoTerminar)
  terminar.current = aoTerminar
  const rodava = useRef(false)
  const receber = useCallback((e: EstadoAtualizacao) => {
    setEstado(e)
    if (rodava.current && e.situacao !== 'rodando') terminar.current()
    rodava.current = e.situacao === 'rodando'
  }, [])
  useEffect(() => { apiConf.atualizacao().then(receber, () => {}) }, [receber])
  useEffect(() => {
    if (estado.situacao !== 'rodando') return
    const t = setInterval(() => { apiConf.atualizacao().then(receber, () => {}) }, 3000)
    return () => clearInterval(t)
  }, [estado.situacao, receber])
  return { estado, receber }
}
export type Atualizacao = ReturnType<typeof useAtualizacao>

export function AcoesPainel({ atualizacao }: { atualizacao: Atualizacao }) {
  const [aberto, setAberto] = useState<null | 'exportar' | 'atualizar'>(null)
  return (
    <>
      <div className="pagina-acoes">
        <button className="btn" onClick={() => setAberto('exportar')}><Icone nome="baixar" tamanho={16} /> Exportar questões</button>
        {atualizacao.estado.situacao !== 'rodando' &&
          <button className="btn" onClick={() => setAberto('atualizar')}><Icone nome="atualizar" tamanho={16} /> Buscar provas novas</button>}
      </div>
      {aberto === 'exportar' && <Exportar aoFechar={() => setAberto(null)} />}
      {aberto === 'atualizar' && <Atualizar atualizacao={atualizacao} aoFechar={() => setAberto(null)} />}
    </>
  )
}

function Exportar({ aoFechar }: { aoFechar: () => void }) {
  const [juridicas, setJuridicas] = useState(true)
  const [preliminares, setPreliminares] = useState(false)
  const [ano, setAno] = useState('')
  const [gravando, setGravando] = useState(false)
  const [erro, setErro] = useState<string | null>(null)
  const [feito, setFeito] = useState<Exportacao | null>(null)
  const mudou = (f: () => void) => { f(); setFeito(null); setErro(null) }

  async function exportar() {
    setGravando(true); setErro(null)
    try { setFeito(await apiConf.exportar({ juridicas, preliminares, ano: ano ? Number(ano) : null })) }
    catch (e) { setErro(e instanceof Error ? e.message : String(e)) }
    finally { setGravando(false) }
  }
  return (
    <Lateral titulo="Exportar questões" sub="Entram as de resposta confirmada nos PDFs. Anuladas, removidas e a conferir ficam de fora." aoFechar={aoFechar}
      rodape={<><button className="btn" onClick={aoFechar}>{feito ? 'Fechar' : 'Cancelar'}</button>
        {feito && feito.questoes > 0
          ? <a className="btn btn-primario" style={{ textDecoration: 'none' }} href={apiConf.urlExportado(feito.arquivo)} download={feito.arquivo}><Icone nome="baixar" tamanho={16} /> Baixar arquivo</a>
          : <button className="btn btn-primario" onClick={exportar} disabled={gravando}>{gravando ? 'Exportando…' : 'Exportar questões'}</button>}</>}>
      <label className="opcao"><input type="checkbox" checked={juridicas} onChange={(e) => mudou(() => setJuridicas(e.target.checked))} />
        <span><b>Só questões jurídicas</b><span className="suave">Deixa de fora português, matemática, informática e afins.</span></span></label>
      <label className="opcao"><input type="checkbox" checked={preliminares} onChange={(e) => mudou(() => setPreliminares(e.target.checked))} />
        <span><b>Incluir gabarito preliminar</b><span className="suave">A banca ainda pode trocar ou anular essas respostas.</span></span></label>
      <div className="campo"><label htmlFor="exp-ano">Ano da prova</label>
        <select id="exp-ano" className="selecao" value={ano} onChange={(e) => mudou(() => setAno(e.target.value))}>
          <option value="">Todos os anos</option>
          {Array.from({ length: ANO - 2018 }, (_, i) => ANO - i).map((a) => <option key={a} value={a}>{a}</option>)}
        </select></div>
      <div role="status">
        {feito && (feito.questoes > 0
          ? <div className="resultado"><b><span className="num">{fmt(feito.questoes)}</span> {feito.questoes === 1 ? 'questão exportada' : 'questões exportadas'}</b><span className="sec suave" style={{ overflowWrap: 'anywhere' }}>O arquivo também está em {feito.caminho}</span></div>
          : <div className="resultado"><b>Nenhuma questão com essas opções</b><span className="sec suave">Tente outro ano ou desmarque “Só questões jurídicas”.</span></div>)}
      </div>
      {erro && <FaixaErro aoTentar={exportar}>Não consegui exportar: {erro}</FaixaErro>}
    </Lateral>
  )
}

function Atualizar({ atualizacao, aoFechar }: { atualizacao: Atualizacao; aoFechar: () => void }) {
  const [anos, setAnos] = useState(`${ANO - 1}-${ANO}`)
  const [erro, setErro] = useState<string | null>(null)
  const [enviando, setEnviando] = useState(false)
  async function iniciar() {
    setEnviando(true); setErro(null)
    try { atualizacao.receber(await apiConf.iniciarAtualizacao(anos)); aoFechar() }
    catch (e) { setErro(e instanceof Error ? e.message : String(e)); setEnviando(false) }
  }
  return (
    <Lateral titulo="Buscar provas novas" sub="Coleta em todas as bancas, classifica, acha leis e artigos e confere as respostas." aoFechar={aoFechar} foco="#at-anos"
      rodape={<><button className="btn" onClick={aoFechar}>Cancelar</button><button className="btn btn-primario" onClick={iniciar} disabled={enviando}>Buscar provas</button></>}>
      <div className="campo"><label htmlFor="at-anos">Provas aplicadas em</label>
        <select id="at-anos" className="selecao" value={anos} onChange={(e) => setAnos(e.target.value)}>
          <option value={`${ANO - 1}-${ANO}`}>{ANO - 1} e {ANO}</option>
          <option value={String(ANO)}>Só {ANO}</option>
          <option value="2019-">2019 até hoje (mais demorado)</option>
        </select></div>
      <p className="sec suave">Pode levar de minutos a horas, conforme o período. Deixe o app aberto: fechar o programa interrompe a busca. Você pode continuar conferindo, mas algumas gravações podem pedir para tentar de novo.</p>
      <p className="sec suave">O que você removeu, corrigiu e conferiu fica como está.</p>
      {erro && <FaixaErro aoTentar={iniciar}>Não consegui começar: {erro}</FaixaErro>}
    </Lateral>
  )
}

/** Andamento no Painel; some só quando não há atualização para contar. */
export function Andamento({ atualizacao }: { atualizacao: Atualizacao }) {
  const { estado: e, receber } = atualizacao
  const [confirmar, setConfirmar] = useState(false)
  const [parando, setParando] = useState(false)
  const aviso = useAviso()
  if (e.situacao === 'parada') return null
  const rodando = e.situacao === 'rodando'
  async function parar() {
    setParando(true)
    try { receber(await apiConf.pararAtualizacao()) }
    catch (x) { aviso(`Não consegui interromper: ${x instanceof Error ? x.message : x}`, { erro: true }) }
    finally { setParando(false); setConfirmar(false) }
  }
  const titulo = { rodando: 'Buscando provas novas', concluida: 'Busca concluída', falhou: 'A busca parou por um erro', interrompida: 'Busca interrompida' }[e.situacao]
  return (
    <section className="painel andamento" aria-labelledby="h-and">
      <div className="andamento-topo">
        <div style={{ minWidth: 0 }}>
          <h3 id="h-and">{titulo}</h3>
          <p className="sec suave" role="status">{rodando ? `Etapa ${Math.max(e.etapa, 1)} de ${e.etapas}: ${e.nome}` : e.situacao === 'concluida' ? 'Os números abaixo já estão atualizados.'
            : 'O que já foi coletado está salvo. A próxima busca continua de onde parou.'}</p>
        </div>
        <span className="sec suave num">{duracao(e.segundos)}</span>
        {rodando && <button className="btn" onClick={() => setConfirmar(true)}>Interromper</button>}
      </div>
      {rodando && <div className="barra" role="progressbar" aria-label="Etapas da busca" aria-valuemin={0} aria-valuemax={e.etapas} aria-valuenow={e.etapa}>
        <span className="b-acento" style={{ width: `${(100 * Math.max(e.etapa - 0.5, 0.2)) / e.etapas}%` }} /></div>}
      <details open={e.situacao === 'falhou' || undefined}><summary className="sec">Ver detalhes</summary>
        <pre className="saida">{e.linhas.join('\n') || 'Começando…'}</pre><span className="meta" style={{ overflowWrap: 'anywhere' }}>Registro completo: {e.log}</span></details>
      {confirmar && <Confirmar titulo="Interromper a busca de provas?" verbo="Interromper busca" ocupado={parando} aoFechar={() => setConfirmar(false)} aoConfirmar={parar}
        corpo={<p>O que já foi coletado continua salvo. As provas que faltam entram na próxima busca.</p>} />}
    </section>
  )
}
