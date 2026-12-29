import { createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { Icone } from './icones'

// ───────────────────────── foco: sobreposições prendem o Tab e devolvem o foco a quem as abriu
const FOCAVEIS = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

function useArmadilha(ref: React.RefObject<HTMLElement | null>, aoFechar: () => void, inicial?: string) {
  const fechar = useRef(aoFechar)
  fechar.current = aoFechar
  useEffect(() => {
    const gatilho = document.activeElement as HTMLElement | null
    const raiz = ref.current
    const alvo = (inicial && raiz?.querySelector<HTMLElement>(inicial)) || raiz?.querySelector<HTMLElement>(FOCAVEIS)
    alvo?.focus()
    const tecla = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.stopPropagation(); fechar.current(); return }
      if (e.key !== 'Tab' || !raiz) return
      const itens = [...raiz.querySelectorAll<HTMLElement>(FOCAVEIS)].filter((x) => x.offsetParent !== null)
      if (!itens.length) return
      const primeiro = itens[0], ultimo = itens[itens.length - 1]
      if (e.shiftKey && document.activeElement === primeiro) { e.preventDefault(); ultimo.focus() }
      else if (!e.shiftKey && document.activeElement === ultimo) { e.preventDefault(); primeiro.focus() }
    }
    document.addEventListener('keydown', tecla, true)
    return () => { document.removeEventListener('keydown', tecla, true); gatilho?.focus?.() }
  }, [ref, inicial])
}

// ───────────────────────── superfícies
export function Lateral({ titulo, sub, aoFechar, children, rodape, larga, foco }: {
  foco?: string; titulo: string; sub?: ReactNode; aoFechar: () => void; children: ReactNode; rodape?: ReactNode; larga?: boolean
}) {
  const ref = useRef<HTMLDivElement>(null)
  const id = useId()
  useArmadilha(ref, aoFechar, foco)
  return (
    <>
      <div className="lateral-fundo" onClick={aoFechar} />
      <div className={`lateral ${larga ? 'larga' : ''}`} role="dialog" aria-modal="true" aria-labelledby={id} ref={ref}>
        <div className="lateral-cab">
          <div style={{ minWidth: 0 }}>
            <h2 id={id} style={{ fontSize: 'var(--t-h3)' }}>{titulo}</h2>
            {sub && <div className="sec suave" style={{ marginTop: 2 }}>{sub}</div>}
          </div>
          <button className="btn btn-fantasma btn-icone" onClick={aoFechar} aria-label="Fechar"><Icone nome="fechar" /></button>
        </div>
        <div className="lateral-corpo">{children}</div>
        {rodape && <div className="lateral-pe">{rodape}</div>}
      </div>
    </>
  )
}

/** Confirmação de ação destrutiva: nomeia o que será afetado e deixa "Cancelar" com o foco. */
export function Confirmar({ titulo, corpo, verbo, aoConfirmar, aoFechar, ocupado, primario }: {
  primario?: boolean; titulo: string; corpo: ReactNode; verbo: string; aoConfirmar: () => void; aoFechar: () => void; ocupado?: boolean
}) {
  const ref = useRef<HTMLDivElement>(null)
  const id = useId()
  useArmadilha(ref, aoFechar, '[data-cancelar]')
  return (
    <div className="dialogo-fundo" onMouseDown={(e) => { if (e.target === e.currentTarget) aoFechar() }}>
      <div className="dialogo" role="alertdialog" aria-modal="true" aria-labelledby={id} ref={ref}>
        <h2 id={id}>{titulo}</h2>
        <div className="sec suave" style={{ display: 'grid', gap: 'var(--e3)' }}>{corpo}</div>
        <div className="dialogo-acoes">
          <button className="btn" data-cancelar onClick={aoFechar}>Cancelar</button>
          <button className={`btn ${primario ? 'btn-primario' : 'btn-perigo-cheio'}`} onClick={aoConfirmar} disabled={ocupado}>{verbo}</button>
        </div>
      </div>
    </div>
  )
}

// ───────────────────────── avisos (toasts) com ação de desfazer
type Aviso = { id: number; texto: string; erro?: boolean; acao?: { rotulo: string; fazer: () => void } }
const ContextoAvisos = createContext<(texto: string, opcoes?: { erro?: boolean; acao?: Aviso['acao'] }) => void>(() => {})
export const useAviso = () => useContext(ContextoAvisos)

export function Avisos({ children }: { children: ReactNode }) {
  const [lista, setLista] = useState<Aviso[]>([])
  const prox = useRef(1)
  const tirar = useCallback((id: number) => setLista((l) => l.filter((a) => a.id !== id)), [])
  const mostrar = useCallback((texto: string, opcoes: { erro?: boolean; acao?: Aviso['acao'] } = {}) => {
    const id = prox.current++
    setLista((l) => [...l.slice(-2), { id, texto, ...opcoes }])
    setTimeout(() => tirar(id), opcoes.erro ? 7000 : opcoes.acao ? 6000 : 3200)
  }, [tirar])
  const valor = useMemo(() => mostrar, [mostrar])
  return (
    <ContextoAvisos.Provider value={valor}>
      {children}
      <div className="avisos" role="status" aria-live="polite">
        {lista.map((a) => (
          <div key={a.id} className={`aviso-toast ${a.erro ? 'erro' : ''}`}>
            <span>{a.texto}</span>
            {a.acao && <button className="btn" onClick={() => { a.acao!.fazer(); tirar(a.id) }}>{a.acao.rotulo}</button>}
          </div>
        ))}
      </div>
    </ContextoAvisos.Provider>
  )
}

// ───────────────────────── peças pequenas
export function Chip({ tom, children, titulo }: { tom?: 'ok' | 'aviso' | 'erro' | 'acento'; children: ReactNode; titulo?: string }) {
  return <span className={`chip ${tom ? `chip-${tom}` : ''}`} title={titulo}>{children}</span>
}

export function Vazio({ titulo, children, acao, centro }: { titulo: string; children?: ReactNode; acao?: ReactNode; centro?: boolean }) {
  return (
    <div className={`vazio ${centro ? 'vazio-centro' : ''}`}>
      <h3>{titulo}</h3>
      {children && <p>{children}</p>}
      {acao}
    </div>
  )
}

export function Esqueletos({ n = 6, altura = 64 }: { n?: number; altura?: number }) {
  return <div style={{ display: 'grid', gap: 8, padding: 12 }} aria-hidden="true">{Array.from({ length: n }, (_, i) => <div key={i} className="esqueleto" style={{ height: altura }} />)}</div>
}

export function FaixaErro({ children, aoTentar }: { children: ReactNode; aoTentar?: () => void }) {
  return (
    <div className="faixa-erro" role="alert">
      <Icone nome="aviso" />
      <div style={{ flex: 1 }}>{children}</div>
      {aoTentar && <button className="btn" onClick={aoTentar}>Tentar de novo</button>}
    </div>
  )
}

export const fmt = (n: number | null | undefined) => (n ?? 0).toLocaleString('pt-BR')
export const pct = (a: number, b: number) => (b ? `${Math.round((100 * a) / b)}%` : '0%')
export const NOMES_BANCA: Record<string, string> = {
  fgv: 'FGV', oab: 'OAB', cebraspe: 'Cebraspe', vunesp: 'Vunesp', aocp: 'Instituto AOCP', fundatec: 'Fundatec', ibgp: 'IBGP', cesgranrio: 'Cesgranrio', ibfc: 'IBFC', consulplan: 'Instituto Consulplan', fapec: 'FAPEC', funece: 'FUNECE',
  propria: 'Banca própria', fcc: 'FCC', ibfc: 'IBFC', quadrix: 'Quadrix', consulplan: 'Consulplan', idecan: 'Idecan',
}

/** Nome do concurso com o ano, sem repetir o ano quando o próprio nome já o traz. */
export const comAno = (nome: string, ano: number | null | undefined) => (ano && !nome.includes(String(ano)) ? `${nome} (${ano})` : nome)
