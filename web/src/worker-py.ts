/// <reference lib="webworker" />
// Worker: carrega o Pyodide, o código Python do projeto (zip) e o banco, e responde às requisições do app.
type Py = { runPythonAsync(c: string): Promise<unknown>; FS: { writeFile(p: string, d: Uint8Array): void }
  unpackArchive(d: ArrayBuffer, f: string, o?: { extractDir: string }): void; globals: { get(n: string): (...a: string[]) => string } }
let py: Py

const falar = (m: object) => postMessage(m)

async function baixar(url: string, rotulo: string) {
  falar({ tipo: 'progresso', texto: rotulo })
  const r = await fetch(url)
  if (!r.ok) throw new Error(`não consegui baixar ${url} (${r.status})`)
  return r.arrayBuffer()
}

async function iniciar(m: { pyodide: string; banco: string; codigo: string }) {
  falar({ tipo: 'progresso', texto: 'Carregando o motor de leitura…' })
  const mod = await import(/* @vite-ignore */ m.pyodide + 'pyodide.mjs')
  py = await mod.loadPyodide({ indexURL: m.pyodide })
  py.unpackArchive(await baixar(m.codigo, 'Carregando o código…'), 'zip', { extractDir: '/codigo' })
  py.FS.writeFile('/provas.db', new Uint8Array(await baixar(m.banco, 'Carregando o banco de questões…')))
  falar({ tipo: 'progresso', texto: 'Preparando…' })
  await py.runPythonAsync(`
import sys
sys.path.insert(0, '/codigo')
from provas import estatico
estatico.abrir()
`)
  await py.runPythonAsync('from provas.estatico import requisitar')
}

onmessage = async (e) => {
  const m = e.data
  try {
    if (m.tipo === 'iniciar') { await iniciar(m); falar({ tipo: 'pronto' }) }
    else if (m.tipo === 'requisitar') {
      const [status, obj] = JSON.parse(py.globals.get('requisitar')(m.metodo, m.url)) as [number, unknown]
      falar({ tipo: 'resposta', id: m.id, status, texto: JSON.stringify(obj) })
    }
  } catch (err) {
    if (m.tipo === 'requisitar') falar({ tipo: 'resposta', id: m.id, status: 500, texto: JSON.stringify({ erro: String(err) }) })
    else falar({ tipo: 'falha', texto: String(err) })
  }
}
