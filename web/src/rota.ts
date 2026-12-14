import { useCallback, useSyncExternalStore } from 'react'

// Rotas no hash (#/conferir?banca=fgv&sel=abc): o servidor só entrega arquivos estáticos, e o recorte
// (filtros, questão aberta) fica no endereço — dá para recarregar, voltar e mandar o link.
export type Vista = 'painel' | 'conferir' | 'cadernos' | 'mapa'
import { ESTATICO } from './estatico'
export const VISTAS: Vista[] = ESTATICO ? ['painel', 'mapa'] : ['painel', 'conferir', 'cadernos', 'mapa']

function lerHash() {
  const bruto = location.hash.replace(/^#\/?/, '')
  const [caminho, consulta = ''] = bruto.split('?')
  const vista = (VISTAS as string[]).includes(caminho) ? (caminho as Vista) : 'painel'
  return { vista, consulta }
}

function assinar(fn: () => void) {
  window.addEventListener('hashchange', fn)
  return () => window.removeEventListener('hashchange', fn)
}

export type Params = Record<string, string>

function montar(vista: Vista, params: Params) {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== '' && v != null) p.set(k, v)
  const s = p.toString()
  return `#/${vista}${s ? `?${s}` : ''}`
}

export function useRota() {
  const bruto = useSyncExternalStore(assinar, () => location.hash)
  const { vista, consulta } = lerHash()
  void bruto
  const params: Params = Object.fromEntries(new URLSearchParams(consulta))

  const ir = useCallback((v: Vista, p: Params = {}, substituir = false) => {
    const alvo = montar(v, p)
    if (substituir) history.replaceState(null, '', alvo)
    else history.pushState(null, '', alvo)
    window.dispatchEvent(new HashChangeEvent('hashchange'))
  }, [])

  /** Muda só alguns parâmetros da vista atual (valor '' remove). */
  const mudar = useCallback((parcial: Params, substituir = true) => {
    const { vista: v, consulta: c } = lerHash()
    const atual = Object.fromEntries(new URLSearchParams(c))
    ir(v, { ...atual, ...parcial }, substituir)
  }, [ir])

  return { vista, params, ir, mudar }
}

export const link = montar
