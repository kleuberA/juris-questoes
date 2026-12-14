import { useEffect, useRef, useState } from 'react'
import { apiConf } from './api'
import { aoProgredir, ESTATICO } from './estatico'
import { useCarregar, useTecla, digitando } from './hooks'
import { Icone, type NomeIcone } from './icones'
import { Cadernos } from './Cadernos'
import { Conferir } from './Conferir'
import { Mapa } from './Mapa'
import { PainelGeral } from './PainelGeral'
import { link, useRota, type Vista } from './rota'
import { Avisos, fmt } from './ui'

type Tema = 'auto' | 'claro' | 'escuro'

function useTema() {
  const [tema, setTema] = useState<Tema>(() => (localStorage.getItem('tema') as Tema) || 'auto')
  useEffect(() => {
    const aplicar = () => {
      const escuro = tema === 'escuro' || (tema === 'auto' && matchMedia('(prefers-color-scheme: dark)').matches)
      document.documentElement.dataset.tema = escuro ? 'escuro' : 'claro'
    }
    aplicar()
    localStorage.setItem('tema', tema)
    const m = matchMedia('(prefers-color-scheme: dark)')
    m.addEventListener('change', aplicar)
    return () => m.removeEventListener('change', aplicar)
  }, [tema])
  const alternar = () => setTema((t) => (document.documentElement.dataset.tema === 'escuro' && t !== 'claro' ? 'claro' : 'escuro'))
  return { escuro: document.documentElement.dataset.tema === 'escuro', alternar }
}

const ITENS: { vista: Vista; nome: string; icone: NomeIcone; params?: Record<string, string> }[] = [
  { vista: 'painel', nome: 'Painel', icone: 'painel' },
  { vista: 'conferir', nome: 'Conferir questões', icone: 'conferir' },
  { vista: 'cadernos', nome: 'Cadernos', icone: 'cadernos' },
  { vista: 'mapa', nome: 'Mapa de artigos', icone: 'mapa' },
]

function Navegacao({ vista, fechar, pendentes }: { vista: Vista; fechar?: () => void; pendentes?: number }) {
  const tema = useTema()
  return (
    <>
      <div className="marca">
        <span className="marca-sinal"><Icone nome="certo" tamanho={18} /></span>
        <span>Mesa de conferência<small>provas e gabaritos</small></span>
      </div>
      <nav className="nav" aria-label="Seções">
        {ITENS.filter((i) => !ESTATICO || i.vista === 'painel' || i.vista === 'mapa').map((i) => (
          <a key={i.vista} href={link(i.vista, i.params ?? {})} aria-current={vista === i.vista ? 'page' : undefined} onClick={fechar}
            title={i.nome}>
            <Icone nome={i.icone} />
            <span className="texto">{i.nome}</span>
            {i.vista === 'conferir' && pendentes ? <span className="contagem">{fmt(pendentes)}</span> : null}
          </a>
        ))}
        {!ESTATICO && <div className="nav-grupo">Ferramentas</div>}
        {!ESTATICO && <a href="/revisao.html" target="_blank" rel="noreferrer" title="Revisão de artigos (abre em outra aba)">
          <Icone nome="revisao" /><span className="texto">Revisão de artigos</span>
        </a>}
        {!ESTATICO && <a href="/lei.html" target="_blank" rel="noreferrer" title="Mapa visual das leis (abre em outra aba)">
          <Icone nome="lei" /><span className="texto">Mapa das leis</span>
        </a>}
      </nav>
      <div className="trilho-fim nav">
        <button onClick={tema.alternar} title="Alternar tema claro/escuro">
          <Icone nome={tema.escuro ? 'sol' : 'lua'} /><span className="texto">{tema.escuro ? 'Tema claro' : 'Tema escuro'}</span>
        </button>
      </div>
    </>
  )
}

export default function App() {
  const { vista, params, ir } = useRota()
  const [gaveta, setGaveta] = useState(false)
  const resumo = useCarregar(() => apiConf.resumo(), [])
  const pendentes = resumo.dados ? Math.max(resumo.dados.revisar - resumo.dados.conferidas, 0) : undefined
  const nomeVista = ITENS.find((i) => i.vista === vista)?.nome ?? ''
  const botaoMenu = useRef<HTMLButtonElement>(null)

  // g + letra: atalhos entre seções (fora de campos de texto)
  const esperandoG = useRef(false)
  useTecla(true, (e) => {
    if (digitando(e) || e.ctrlKey || e.metaKey || e.altKey) return
    if (esperandoG.current) {
      esperandoG.current = false
      const alvo = ({ p: 'painel', c: 'conferir', d: 'cadernos', m: 'mapa' } as Record<string, Vista>)[e.key]
      if (alvo) { e.preventDefault(); ir(alvo) }
      return
    }
    if (e.key === 'g') { esperandoG.current = true; setTimeout(() => { esperandoG.current = false }, 900) }
  })
  const [progresso, setProgresso] = useState('')
  useEffect(() => (ESTATICO ? aoProgredir(setProgresso) : undefined), [])
  useEffect(() => { document.title = `${nomeVista} · Mesa de conferência` }, [nomeVista])

  return (
    <Avisos>
      <a className="pulo" href="#conteudo" onClick={(e) => { e.preventDefault(); document.getElementById('conteudo')?.focus() }}>Pular para o conteúdo</a>
      <div className="app">
        <aside className="trilho"><Navegacao vista={vista} pendentes={pendentes} /></aside>
        <div className="palco">
          <header className="topo-estreito">
            <button ref={botaoMenu} className="btn btn-fantasma btn-icone hit" aria-label="Abrir menu" onClick={() => setGaveta(true)}><Icone nome="menu" /></button>
            <span className="titulo">{nomeVista}</span>
          </header>
          {ESTATICO && (
            <div className="faixa-estatica" role="status">
              Versão publicada, somente leitura{!resumo.dados && !resumo.erro && progresso ? ` · ${progresso}` : ''}.
              Para conferir e corrigir questões, use o app local (<code>python -m provas app</code>).
            </div>
          )}
          <main id="conteudo" tabIndex={-1} style={{ display: 'flex', flexDirection: 'column', minHeight: 0, flex: 1, outline: 'none' }}>
            {vista === 'painel' && <PainelGeral resumo={resumo} />}
            {vista === 'conferir' && <Conferir params={params} />}
            {vista === 'cadernos' && <Cadernos params={params} />}
            {vista === 'mapa' && <Mapa />}
          </main>
        </div>
      </div>
      {gaveta && (
        <div className="gaveta" role="dialog" aria-modal="true" aria-label="Menu">
          <div className="gaveta-fundo" onClick={() => setGaveta(false)} />
          <div className="gaveta-corpo">
            <Navegacao vista={vista} pendentes={pendentes} fechar={() => { setGaveta(false); botaoMenu.current?.focus() }} />
          </div>
        </div>
      )}
    </Avisos>
  )
}
