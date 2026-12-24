// Revisão de artigos (provas/revisao.py) e Mapa das leis (provas/lei_mapa.py)

async function pedir<T>(rota: string, params: Record<string, string | number | undefined> = {}): Promise<T> {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== '') p.set(k, String(v))
  return ler<T>(await fetch(`/api/${rota}?${p}`))
}
async function enviar<T>(rota: string, corpo: object): Promise<T> {
  return ler<T>(await fetch(`/api/${rota}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpo) }))
}
async function ler<T>(r: Response): Promise<T> {
  const dados = await r.json().catch(() => ({ erro: `resposta inválida (${r.status})` }))
  if (!r.ok) throw new Error(dados.erro ?? `erro ${r.status}`)
  return dados as T
}

export type Decisao = 'certo' | 'errado'
export type ItemFila = { id: string; resumo: string; revisada: boolean; artigos: { norma: string; nome: string; artigo: string; status: string }[] }
export type Sugestao = {
  norma: string; nome: string; artigo: string; fonte: string; status: string; no_mapa: boolean; revisado?: boolean
  decisao: Decisao | null; texto: string; rubrica: string | null; tem_texto: boolean
  parecida: { id: string; similaridade: number; regra: string | null; resumo: string } | null
}
export type Desatualizada = { artigo: string; nome: string; motivo: string; ano_mudanca: number; ano_prova: number; alterado_por: string | null; dispositivos: string }
export type QuestaoRevisao = {
  id: string; enunciado: string; texto_apoio: string | null; anulada: boolean; disciplina: string | null
  alternativas: { letra: string; texto: string; correta: boolean }[]
  aplicacao: { caderno_id: number; numero: number; concurso: string; ano: number | null; cargo: string | null } | null
  normas_citadas: { id: string; nome: string }[]
  citacoes: { nome: string | null; artigo: string | null; papel: string; trecho: string; funcao: string | null; motivo: string | null }[]
  sugestoes: Sugestao[]; sem_artigo: boolean; desatualizada: Desatualizada[] | null
}
export type ArtigoLido = {
  norma: string; artigo: string; texto: string; rubrica: string | null; tem_texto: boolean; secao: string | null
  anterior: string | null; proximo: string | null; url: string | null
}
export type Achado = { norma: string; nome: string; artigo: string; rubrica: string | null; nota: number; trincas: number; trecho: string; pedido: boolean }
export type Busca = { termos: string[]; resultados: Achado[]; aviso?: string }
export type Metricas = {
  questoes_revisadas: number; sem_artigo: number; acrescentados: number
  por_fonte: { fonte: string; status: string; aleatoria: boolean; certas: number; erradas: number }[]
}
export type OpcoesRevisao = {
  normas: { id: string; nome: string; n: number }[]; todas_normas: { id: string; nome: string }[]
  fontes: string[]; bancas: string[]; anos: number[]
}
export type ItemLote = { id: string; enunciado: string; correta: string; fonte: string; status: string; decisao: Decisao | null }
export type Lote = ArtigoLido & { nome: string; itens: ItemLote[] }
type Gravado = { ok: boolean; id?: string; questao: QuestaoRevisao | null; metricas: Metricas }

export const apiRevisao = {
  opcoes: () => pedir<OpcoesRevisao>('revisao/opcoes'),
  metricas: () => pedir<Metricas>('revisao/metricas'),
  fila: (f: Record<string, string | number | undefined>) => pedir<{ total: number; itens: ItemFila[] }>('revisao/fila', f),
  questao: (id: string) => pedir<QuestaoRevisao>('revisao/questao', { id }),
  artigo: (norma: string, artigo: string) => pedir<ArtigoLido>('revisao/artigo', { norma, artigo }),
  buscar: (id: string, norma: string, q: string) => pedir<Busca>('revisao/buscar', { id, norma, q }),
  pendentes: () => pedir<{ artigos: { norma: string; nome: string; artigo: string; pendentes: number; ok: number }[] }>('revisao/pendentes'),
  lote: (norma: string, artigo: string) => pedir<Lote>('revisao/lote', { norma, artigo }),
  decidir: (id: string, decisoes: { norma: string; artigo: string; decisao: Decisao }[], sem_artigo: boolean, aleatoria: boolean) =>
    enviar<Gravado>('revisao/decidir', { id, decisoes, sem_artigo, aleatoria }),
  salvarLote: (norma: string, artigo: string, decisoes: { id: string; decisao: Decisao | null }[]) =>
    enviar<Gravado>('revisao/lote', { norma, artigo, decisoes }),
  desfazer: () => enviar<Gravado & { id: string }>('revisao/desfazer', {}),
}

export type NormaMapa = { id: string; nome: string; sigla: string | null; artigos_texto: number; questoes: number; com_artigo: number }
export type Estrutura = {
  norma: string; nome: string; sigla: string | null; url: string | null; secoes: string[]
  artigos: { a: string; s: number; r: string | null; v: number }[]
  dic: { bancas: string[]; cargos: string[] }
  linhas_art: [number, number, number, number, number | null, number, number][] // artigo, questão, ok, banca, ano, cargo, desatualizada
  linhas_lei: [number, number, number, number | null, number, number][] // questão, ok, banca, ano, cargo, fonte
}
export type QuestaoLei = {
  id: string; enunciado: string; apoio: string; correta: string | null; fonte: string; status: string; revisado?: boolean
  aplicacoes: { concurso: string; ano: number | null; cargo: string | null; banca: string }[]
  desatualizada?: { motivo: string; ano_prova: number; ano_mudanca: number; alterado_por: string | null; dispositivos: string | null } | null
}
export type ArtigoLei = ArtigoLido & { dispositivos: { rotulo: string; texto: string; vigente: boolean; nota: string | null }[]; questoes: QuestaoLei[] }

export const apiLeis = {
  normas: () => pedir<{ normas: NormaMapa[] }>('lei/normas'),
  estrutura: (norma: string) => pedir<Estrutura>('lei/estrutura', { norma }),
  artigo: (norma: string, artigo: string) => pedir<ArtigoLei>('lei/artigo', { norma, artigo }),
  semArtigo: (norma: string) => pedir<{ total: number; questoes: QuestaoLei[] }>('lei/sem_artigo', { norma }),
}
