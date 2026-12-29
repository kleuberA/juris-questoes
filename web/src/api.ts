// Chamadas à API de dados do servidor Python (provas/dados_api.py). Tudo é leitura.

export type Filtros = {
  banca: string
  anos: string // "2024,2025"
  concurso: string
  cargo: string
  disciplina: string
  norma: string
  revisar: boolean // incluir as sugestões ainda não conferidas
}

export const FILTROS_VAZIOS: Filtros = {
  banca: '', anos: '', concurso: '', cargo: '', disciplina: '', norma: '', revisar: false,
}

export type Opcoes = {
  bancas: { id: string; nome: string; concursos: number }[]
  anos: number[]
  leis: { id: string; nome: string; sigla: string | null; questoes: number }[]
  disciplinas: { nome: string; questoes: number }[]
}

export type Prova = {
  id: string; nome: string; banca: string; banca_nome: string; orgao: string | null; ano: number | null
  cadernos: number; questoes: number; com_artigo: number; com_lei: number
}

export type Resumo = {
  questoes: number; concursos: number; cadernos: number; juridicas: number | null
  com_lei: number; com_artigo: number; artigos_distintos: number; inclui_sugestoes: boolean
}

export type Artigo = {
  norma: string; norma_nome: string; sigla: string | null; artigo: string; questoes: number; ok: number
  concursos: number; cargos: number; de: number | null; ate: number | null; rubrica: string | null; texto: string | null
}

export type Lei = {
  norma: string; nome: string; sigla: string | null; questoes: number; com_artigo: number
  concursos: number; de: number | null; ate: number | null
}

export type QuestaoResumo = {
  id: string; resumo: string; concurso: string | null; banca: string | null; ano: number | null
  cargo: string | null; numero: number | null
  artigos: { norma: string; artigo: string; fonte: string; status: string }[]
}

export type QuestaoDetalhe = {
  id: string; enunciado: string; texto_apoio: string | null; disciplina: string | null; anulada: boolean
  alternativas: { letra: string; texto: string; correta: boolean }[]
  aplicacao: { concurso: string; ano: number | null; cargo: string | null; numero: number } | null
  citacoes: { norma: string | null; nome: string | null; artigo: string | null; papel: string; trecho: string
    funcao: string | null; motivo: string | null }[]
  sugestoes: { norma: string; nome: string; artigo: string; fonte: string; status: string; no_mapa: boolean
    texto?: string; rubrica?: string }[]
}

function query(f: Partial<Filtros> & Record<string, string | number | boolean | undefined>) {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(f)) {
    if (v === undefined || v === '' || v === false) continue
    p.set(k, v === true ? '1' : String(v))
  }
  return p.toString()
}

async function get<T>(rota: string, params: Record<string, string | number | boolean | undefined> = {}): Promise<T> {
  const r = await fetch(`/api/dados/${rota}?${query(params)}`)
  const corpo = await r.json().catch(() => ({ erro: `resposta inválida (${r.status})` }))
  if (!r.ok) throw new Error(corpo.erro ?? `erro ${r.status}`)
  return corpo as T
}

async function post<T>(rota: string, corpo: object): Promise<T> {
  const r = await fetch(`/api/dados/${rota}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpo),
  })
  const dados = await r.json().catch(() => ({ erro: `resposta inválida (${r.status})` }))
  if (!r.ok) throw new Error(dados.erro ?? `erro ${r.status}`)
  return dados as T
}

export type Disciplina = { nome: string; questoes: number; juridicas: number; com_lei: number; sem_disciplina: boolean }
export type Excluida = { nome: string; proteger: boolean; excluida_em: string; removidas: number }
export type AreaInteresse = { id: string; nome: string; grupo: string; escolhida: boolean }
export type Areas = { filtro_ligado: boolean; todo_o_direito: boolean; disciplinas: AreaInteresse[]; fora: number; dentro: number }
export type Previa = { disciplina: string; questoes: number; de_legislacao: number; ja_removidas: number
  sairiam_protegendo: number; sairiam_todas: number }

export type GrupoLimpeza = 'nao' | 'duvida' | 'juridica'
export type VerLimpeza = 'candidatas' | 'removidas' | 'mantidas'
export type ItemLimpeza = QuestaoResumo & { grupo: GrupoLimpeza; disciplina: string | null; automatica: boolean; figura: boolean }
export type Limpeza = {
  automatica: boolean; grupos: Record<GrupoLimpeza, number>; removidas: number; mantidas: number
  total: number; pagina: number; por_pagina: number; questoes: ItemLimpeza[]
}

export const api = {
  limpeza: (f: Filtros, ver: VerLimpeza, grupos: GrupoLimpeza[], pagina: number) =>
    get<Limpeza>('limpeza', { ...f, ver, grupos: grupos.join(','), pagina }),
  limpezaAutomatica: (ligada: boolean) => post<{ afetadas: number; ligada: boolean }>('limpeza', { acao: 'automatica', ligada }),
  limpar: (acao: 'remover' | 'desfazer_remover' | 'restaurar' | 'manter' | 'desfazer_manter', ids: string[]) =>
    post<{ afetadas: number }>('limpeza', { acao, ids }),
  /** Remove todas as do filtro; `esperadas` é a contagem vista na tela (o servidor recusa se mudou). */
  limparTodas: (filtros: Filtros, grupos: GrupoLimpeza[], esperadas: number) =>
    post<{ afetadas: number; ids: string[] }>('limpeza', { acao: 'remover', filtros, grupos, esperadas }),
  opcoes: () => get<Opcoes>('opcoes'),
  provas: (p: { banca?: string; anos?: string; q?: string; id?: string }) => get<{ provas: Prova[] }>('provas', p),
  cargos: (concurso: string) => get<{ cargos: { cargo: string; cadernos: number; questoes: number }[] }>('cargos', { concurso }),
  resumo: (f: Filtros) => get<Resumo>('resumo', f),
  artigos: (f: Filtros, top = 60) => get<{ total_questoes: number; artigos: Artigo[] }>('artigos', { ...f, top }),
  leis: (f: Filtros, top = 40) => get<{ total_questoes: number; leis: Lei[] }>('leis', { ...f, top }),
  disciplinas: (f: Filtros) => get<{ disciplinas: Disciplina[]; excluidas: Excluida[] }>('disciplinas', f),
  areas: () => get<Areas>('areas'),
  definirAreas: (areas: string[] | null) => post<{ fora: number; dentro: number }>('areas', { areas }),
  previaExclusao: (disciplina: string) => get<Previa>('previa_exclusao', { disciplina }),
  excluirDisciplina: (nome: string, proteger: boolean) => post<{ removidas: number }>('disciplina', { nome, acao: 'excluir', proteger }),
  restaurarDisciplina: (nome: string) => post<{ restauradas: number }>('disciplina', { nome, acao: 'restaurar' }),
  evolucao: (f: Filtros, norma: string, artigo?: string) =>
    get<{ anos: { ano: number | null; questoes: number }[] }>('evolucao', { ...f, norma, artigo }),
  questoes: (f: Filtros, extra: { norma?: string; artigo?: string; pagina?: number }) =>
    get<{ total: number; pagina: number; por_pagina: number; questoes: QuestaoResumo[] }>('questoes', { ...f, ...extra }),
  questao: (id: string) => get<QuestaoDetalhe>('questao', { id }),
  // texto do artigo (rota da página de revisão)
  textoArtigo: async (norma: string, artigo: string) => {
    const r = await fetch(`/api/revisao/artigo?${query({ norma, artigo })}`)
    if (!r.ok) throw new Error(`erro ${r.status}`)
    return (await r.json()) as { texto: string; rubrica: string | null; secao: string | null; url: string | null; tem_texto: boolean }
  },
}

// Os filtros ficam na URL: dá para recarregar, voltar e mandar o link de um recorte.
export function filtrosDaUrl(): Filtros {
  const p = new URLSearchParams(location.search)
  return {
    banca: p.get('banca') ?? '', anos: p.get('anos') ?? '', concurso: p.get('concurso') ?? '',
    cargo: p.get('cargo') ?? '', disciplina: p.get('disciplina') ?? '', norma: p.get('norma') ?? '',
    revisar: p.get('revisar') === '1',
  }
}

export function gravarNaUrl(f: Filtros, aba: string) {
  const q = query({ ...f, aba: aba === 'artigos' ? '' : aba })
  history.replaceState(null, '', q ? `?${q}` : location.pathname)
}

export const NOMES_FONTE: Record<string, string> = {
  citado: 'citado no texto', citado_distrator: 'citado numa alternativa errada',
  citado_contexto: 'citado só como contexto', citado_faixa: 'artigo de uma faixa citada',
  inferido_literal_enunciado: 'transcrição no enunciado', inferido_literal_correta: 'transcrição na alternativa certa',
  inferido_bm25: 'vocabulário (BM25)', inferido_rerank: 'reordenador (vários sinais)',
  inferido_copia: 'a questão copia o artigo', inferido_apoio: 'dois métodos apontam o mesmo artigo', inferido_vizinho: 'questão parecida já rotulada', revisado: 'revisado por você',
}

export const fmt = (n: number) => n.toLocaleString('pt-BR')
export const pct = (a: number, b: number) => (b ? `${Math.round((100 * a) / b)}%` : '–')
export const rotuloArtigo = (a: { sigla?: string | null; norma_nome?: string; norma: string; artigo: string }) =>
  `Art. ${a.artigo} · ${a.sigla || a.norma_nome || a.norma}`

// ───────────────────────── conferência (provas/conferencia.py)

export type FiltrosConf = {
  banca?: string; concurso?: string; caderno?: string; status?: string; motivo?: string; disciplina?: string; conf?: string
  selo?: string; prova?: string; gab?: string; fig?: string; corrigida?: string; removidas?: string; q?: string
}

/** Selo de confiança da resposta (provas/confianca.py). */
export type Selo = 'confirmada' | 'preliminar' | 'conferir' | 'anulada' | 'sem_gabarito'
export const NOMES_SELO: Record<Selo, string> = {
  confirmada: 'Resposta confirmada', preliminar: 'Gabarito preliminar', conferir: 'Resposta a conferir',
  anulada: 'Anulada', sem_gabarito: 'Sem gabarito',
}

export type Sinal = { nivel: 'erro' | 'aviso' | 'info'; texto: string; onde: string | null }

export type ItemLista = {
  id: string; caderno: number; numero: number; resumo: string; qa: string; motivos: string[]
  letra: string | null; gabarito: string; concurso: string; concurso_nome: string; banca: string; ano: number | null
  cargo: string; tipo: string | null; conferencia: 'ok' | 'erro' | null; tipo_erro: string | null
  corrigida: boolean; removida: boolean; cadernos: number; figura: boolean; caderno_qa: string; selo: Selo | null
}

export type Aplicacao = {
  caderno: number; numero: number; letra: string | null; gabarito: string; tipo: string | null; fase: string
  caderno_qa: string; vinculo: string | null; secao: string | null; concurso: string; concurso_nome: string; cargo: string
}

export type QuestaoCompleta = {
  id: string; enunciado: string; apoio: string | null
  alternativas: { letra: string; texto: string; correta: boolean }[]
  qa: string; motivos: string[]; disciplina: string | null
  imagens: { arquivo: string; url: string }[]
  aplicacao: {
    caderno: number; numero: number; letra: string | null; letra_preliminar: string | null; gabarito_status: string
    tipo: string | null; fase: string; caderno_qa: string; gabarito_vinculo: string | null; gabarito_secao: string | null
    gabarito_nota: number | null; gabarito_situacao: string | null; url_prova: string; url_gabarito: string | null
    concurso: string; concurso_nome: string; banca: string; ano: number | null; cargo: string
  }
  aplicacoes: Aplicacao[]
  sinais: Sinal[]
  edicao: { en: string; apoio: string | null; alt: Record<string, string>; ok: string | null; st: string }
  conferencia: { estado: 'ok' | 'erro'; tipo: string; nota: string; em: string } | null
  confianca: { selo: Selo; rotulo: string; motivos: string[] } | null
  removida: string | null; corrigida: boolean
}

export type ResumoConf = {
  selos: Record<Selo, number> | null; selo_motivos: { id: string; texto: string; questoes: number }[]
  questoes: number; revisar: number; conferidas: number; com_erro: number; sem_gabarito: number
  removidas: number; corrigidas: number
  cadernos: { total: number; ok: number; revisar: number; falha: number }
  bancas: { id: string; nome: string; questoes: number; revisar: number; conferidas: number; com_erro: number; cadernos: number; cadernos_revisar: number }[]
  atencao: { id: string; nome: string; banca: string; ano: number | null; revisar: number; questoes: number }[]
  erros_por_tipo: Record<string, number>
  motivos: { id: string; questoes: number }[]
}

export type OpcoesConf = {
  bancas: { id: string; nome: string }[]
  concursos: { id: string; banca: string; nome: string; ano: number | null; cadernos: number }[]
  disciplinas: { id: string; nome: string; grupo: string | null; questoes: number }[]
  tipos_de_erro: string[]
  provas: { id: string; texto: string }[]
  motivos: { id: string; questoes: number }[]
}

export type CadernoLinha = {
  id: number; concurso: string; concurso_nome: string; banca: string; ano: number | null; cargo: string; tipo: string | null
  fase: string; status: 'ok' | 'revisar' | 'falha'; alertas: string[]; esperado: number | null; vinculo: string | null
  secao: string | null; nota: number | null; situacao: string | null; url_prova: string; url_gabarito: string | null
  lidas: number; sem_gabarito: number; pdf: boolean
}

async function conf<T>(rota: string, params: Record<string, string | number | undefined> = {}): Promise<T> {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== '') p.set(k, String(v))
  const r = await fetch(`/api/conf/${rota}?${p}`)
  const corpo = await r.json().catch(() => ({ erro: `resposta inválida (${r.status})` }))
  if (!r.ok) throw new Error(corpo.erro ?? `erro ${r.status}`)
  return corpo as T
}

async function enviar<T>(rota: string, corpo: object): Promise<T> {
  const r = await fetch(rota, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpo) })
  const dados = await r.json().catch(() => ({ erro: `resposta inválida (${r.status})` }))
  if (!r.ok) throw new Error(dados.erro ?? `erro ${r.status}`)
  return dados as T
}

export type Exportacao = { questoes: number; arquivo: string; caminho: string }
export type EstadoAtualizacao = { situacao: 'parada' } | {
  situacao: 'rodando' | 'concluida' | 'falhou' | 'interrompida'
  etapa: number; etapas: number; nome: string; linhas: string[]; segundos: number; log: string
}

export const apiConf = {
  exportar: (o: { juridicas: boolean; preliminares: boolean; ano: number | null }) => enviar<Exportacao>('/api/exportar', o),
  urlExportado: (arquivo: string) => `/api/exportado?arquivo=${encodeURIComponent(arquivo)}`,
  atualizacao: async () => {
    const r = await fetch('/api/atualizacao')
    if (!r.ok) throw new Error(`erro ${r.status}`)
    return (await r.json()) as EstadoAtualizacao
  },
  iniciarAtualizacao: (anos: string) => enviar<EstadoAtualizacao>('/api/atualizacao/iniciar', { anos }),
  pararAtualizacao: () => enviar<EstadoAtualizacao>('/api/atualizacao/parar', {}),
  opcoes: () => conf<OpcoesConf>('opcoes'),
  resumo: () => conf<ResumoConf>('resumo'),
  cadernos: (f: Record<string, string | number | undefined>) =>
    conf<{ total: number; pagina: number; por_pagina: number; cadernos: CadernoLinha[] }>('cadernos', f),
  questoes: (f: FiltrosConf & { pagina?: number }) =>
    conf<{ total: number; pagina: number; por_pagina: number; questoes: ItemLista[] }>('questoes', f as Record<string, string | number | undefined>),
  questao: (id: string, caderno?: number) => conf<QuestaoCompleta>('questao', { id, caderno }),
  conferir: (ids: string[], estado: 'ok' | 'erro' | 'pendente', tipo = '', nota = '') =>
    enviar<{ ok: boolean }>('/api/conf/conferir', { ids, estado, tipo, nota }),
  remover: (ids: string[], motivo: string) => enviar<{ ok: boolean }>('/api/remover', { ids, motivo }),
  restaurar: (ids: string[]) => enviar<{ ok: boolean }>('/api/restaurar', { ids }),
  /** Remove todas as questões que o filtro mostra; `esperadas` é a contagem que o usuário viu (o servidor recusa se mudou). */
  removerFiltro: (filtros: FiltrosConf, esperadas: number, motivo: string, restaurar = false) =>
    enviar<{ ok: boolean; afetadas: number; ids: string[] }>('/api/conf/remover_filtro', { filtros, esperadas, motivo, restaurar }),
  corrigir: (id: string, c: { enunciado: string; texto_apoio: string; alternativas: Record<string, string>; resposta: string }) =>
    enviar<{ ok: boolean }>('/api/corrigir', { id, ...c }),
  reverter: (id: string) => enviar<{ ok: boolean }>('/api/reverter', { id }),
  localizar: (cad: number, n: number, gabarito = false) =>
    fetch(`/api/localizar?cad=${cad}&n=${n}${gabarito ? '&tipo=gabarito' : ''}`).then(async (r) => {
      const c = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(c.erro ?? `erro ${r.status}`)
      return c as { pagina: number; total: number; rect: number[] | null }
    }),
  urlPagina: (cad: number, pg: number, rect?: number[] | null) =>
    `/api/pagina?cad=${cad}&pg=${pg}${rect ? `&hl=${rect.join(',')}` : ''}`,
  urlPdf: (cad: number, pg?: number, gabarito = false) =>
    `/api/pdf?cad=${cad}${gabarito ? '&tipo=gabarito' : ''}${pg !== undefined ? `#page=${pg + 1}` : ''}`,
}

export const NOMES_MOTIVO: Record<string, string> = {
  alternativas: 'Alternativas', gabarito: 'Gabarito', enunciado: 'Enunciado', simbolos: 'Símbolos',
}
export const NOMES_ERRO: Record<string, string> = {
  enunciado: 'Enunciado errado ou incompleto', alternativas: 'Alternativas erradas', gabarito: 'Gabarito errado',
  figura: 'Figura ou tabela faltando', cargo: 'Gabarito de outro cargo', outro: 'Outro problema',
}
