import { useCallback, useEffect, useRef, useState } from 'react'

export type Estado<T> = { dados: T | null; carregando: boolean; erro: string | null }

/** Carrega dados quando as dependências mudam; descarta resposta de pedido antigo (corrida) e permite recarregar. */
export function useCarregar<T>(carregar: () => Promise<T>, deps: unknown[], ativo = true) {
  const [estado, setEstado] = useState<Estado<T>>({ dados: null, carregando: ativo, erro: null })
  const ordem = useRef(0)
  const [versao, setVersao] = useState(0)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const fn = useCallback(carregar, deps)

  useEffect(() => {
    if (!ativo) return
    const minha = ++ordem.current
    setEstado((e) => ({ ...e, carregando: true, erro: null }))
    fn().then(
      (dados) => { if (minha === ordem.current) setEstado({ dados, carregando: false, erro: null }) },
      (e: unknown) => { if (minha === ordem.current) setEstado((v) => ({ ...v, carregando: false, erro: e instanceof Error ? e.message : String(e) })) },
    )
  }, [fn, ativo, versao])

  const recarregar = useCallback(() => setVersao((v) => v + 1), [])
  const trocar = useCallback((f: (d: T | null) => T | null) => setEstado((e) => ({ ...e, dados: f(e.dados) })), [])
  return { ...estado, recarregar, trocar }
}

/** Valor que só muda depois de `ms` sem novas digitações (busca). */
export function useAtrasado<T>(valor: T, ms = 300) {
  const [v, setV] = useState(valor)
  useEffect(() => {
    const t = setTimeout(() => setV(valor), ms)
    return () => clearTimeout(t)
  }, [valor, ms])
  return v
}

/** Atalho global de teclado; ignora quando se digita num campo (a não ser que `emCampo`). */
export function useTecla(ativo: boolean, tratar: (e: KeyboardEvent) => void) {
  const ref = useRef(tratar)
  ref.current = tratar
  useEffect(() => {
    if (!ativo) return
    const f = (e: KeyboardEvent) => ref.current(e)
    window.addEventListener('keydown', f)
    return () => window.removeEventListener('keydown', f)
  }, [ativo])
}

export function digitando(e: KeyboardEvent) {
  const t = e.target as HTMLElement | null
  return !!t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)
}

/** Largura da janela em três faixas (as do contrato de viewports). */
export function useFaixa() {
  const calc = () => (window.innerWidth < 768 ? 'estreito' : window.innerWidth < 1280 ? 'medio' : 'largo')
  const [f, setF] = useState(calc)
  useEffect(() => {
    const r = () => setF(calc())
    window.addEventListener('resize', r)
    return () => window.removeEventListener('resize', r)
  }, [])
  return f as 'estreito' | 'medio' | 'largo'
}


/** Zoom lembrado entre visitas (localStorage): [valor, mudar(novo)], sempre dentro de [min, max]. */
export function useZoomSalvo(chave: string, padrao: number, min: number, max: number) {
  const [valor, setValor] = useState(() => {
    const n = Number(localStorage.getItem(chave))
    return n >= min && n <= max ? n : padrao
  })
  const mudar = useCallback((novo: number) => {
    const v = Math.round(Math.min(max, Math.max(min, novo)) * 100) / 100
    setValor(v)
    try { localStorage.setItem(chave, String(v)) } catch { /* modo privado: vale só nesta visita */ }
  }, [chave, min, max])
  return [valor, mudar] as const
}
