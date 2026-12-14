// Versão publicada (GitHub Pages): não há servidor. O mesmo código Python do app roda no navegador (Pyodide, num worker)
// sobre uma cópia somente leitura do banco; `buscar` responde como o fetch faria, então o resto do app não muda.
export const ESTATICO = import.meta.env.VITE_ESTATICO === '1'

let worker: Worker | undefined
let proximo = 0
const pendentes = new Map<number, { ok: (r: Response) => void; erro: (e: Error) => void }>()
let pronto: Promise<void> | undefined

export type Progresso = (texto: string) => void
const ouvintes = new Set<Progresso>()
export function aoProgredir(fn: Progresso) { ouvintes.add(fn); return () => { ouvintes.delete(fn) } }

function iniciar() {
  pronto ??= new Promise<void>((ok, erro) => {
    worker = new Worker(new URL('./worker-py.ts', import.meta.url), { type: 'module' })
    worker.onmessage = (e) => {
      const m = e.data
      if (m.tipo === 'progresso') ouvintes.forEach((f) => f(m.texto))
      else if (m.tipo === 'pronto') ok()
      else if (m.tipo === 'falha') erro(new Error(m.texto))
      else if (m.tipo === 'resposta') {
        const p = pendentes.get(m.id)
        pendentes.delete(m.id)
        p?.ok(new Response(m.texto, { status: m.status, headers: { 'Content-Type': 'application/json' } }))
      }
    }
    worker.onerror = (e) => erro(new Error(e.message))
    const base = (p: string) => new URL(import.meta.env.BASE_URL + p, document.baseURI).href
    worker.postMessage({ tipo: 'iniciar', pyodide: base('pyodide/'), banco: base('dados/provas.db'), codigo: base('dados/provas-py.zip') })
  })
  return pronto
}

export async function buscar(url: string, init?: RequestInit): Promise<Response> {
  await iniciar()
  return new Promise((ok, erro) => {
    const id = ++proximo
    pendentes.set(id, { ok, erro })
    worker!.postMessage({ tipo: 'requisitar', id, metodo: init?.method ?? 'GET', url })
  })
}
