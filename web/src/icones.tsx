import type { ReactNode } from 'react'

// Ícones de traço (24x24), desenhados à mão para não depender de biblioteca.
const CAMINHOS = {
  painel: <><rect x="3" y="3" width="7" height="9" rx="1.5" /><rect x="14" y="3" width="7" height="5" rx="1.5" /><rect x="14" y="12" width="7" height="9" rx="1.5" /><rect x="3" y="16" width="7" height="5" rx="1.5" /></>,
  conferir: <><path d="M4 5h9M4 10h6M4 15h5" /><path d="m13 16 2.5 2.5L21 12" /></>,
  cadernos: <><path d="M6 3h11a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H6z" /><path d="M6 3v18M3.5 7H6M3.5 12H6M3.5 17H6M10 8h5" /></>,
  mapa: <><path d="M4 20V10M10 20V4M16 20v-7M22 20H2" /></>,
  revisao: <><path d="M12 3 4 6v6c0 4.5 3.3 7.5 8 9 4.7-1.5 8-4.5 8-9V6z" /><path d="m9 12 2 2 4-4" /></>,
  busca: <><circle cx="11" cy="11" r="6.5" /><path d="m20 20-4.2-4.2" /></>,
  filtro: <><path d="M4 6h16M7 12h10M10 18h4" /></>,
  menu: <><path d="M4 7h16M4 12h16M4 17h16" /></>,
  fechar: <><path d="m6 6 12 12M18 6 6 18" /></>,
  certo: <><path d="m5 12.5 4.5 4.5L19 7.5" /></>,
  erro: <><path d="m6 6 12 12M18 6 6 18" /></>,
  aviso: <><path d="M12 4 2.5 20h19z" /><path d="M12 10v4.5M12 17.4v.1" /></>,
  info: <><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8v.1" /></>,
  editar: <><path d="M4 20h4L19 9l-4-4L4 16z" /><path d="m13.5 6.5 4 4" /></>,
  lixeira: <><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6" /></>,
  desfazer: <><path d="M9 14 4 9l5-5" /><path d="M4 9h10a6 6 0 0 1 0 12h-3" /></>,
  baixar: <><path d="M12 4v11M7.5 11 12 15.5 16.5 11M5 20h14" /></>,
  atualizar: <><path d="M20 11a8 8 0 0 0-14.3-3.6L4 9M4 4v5h5M4 13a8 8 0 0 0 14.3 3.6L20 15M20 20v-5h-5" /></>,
  externo: <><path d="M14 4h6v6M20 4 10 14M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" /></>,
  esq: <><path d="m15 5-7 7 7 7" /></>,
  dir: <><path d="m9 5 7 7-7 7" /></>,
  teclado: <><rect x="2.5" y="6" width="19" height="12" rx="2" /><path d="M6 10h.1M10 10h.1M14 10h.1M18 10h.1M7 14h10" /></>,
  lua: <><path d="M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z" /></>,
  sol: <><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></>,
  bandeira: <><path d="M5 21V4M5 4h11l-2 4 2 4H5" /></>,
  figura: <><rect x="3" y="4" width="18" height="16" rx="2" /><circle cx="9" cy="10" r="1.6" /><path d="m21 16-5-5-9 9" /></>,
  lei: <><path d="M12 3v18M6 21h12M5 7h14M5 7l-2.5 7a3 3 0 0 0 5 0zM19 7l-2.5 7a3 3 0 0 0 5 0z" /></>,
} satisfies Record<string, ReactNode>

export type NomeIcone = keyof typeof CAMINHOS

export function Icone({ nome, tamanho = 18 }: { nome: NomeIcone; tamanho?: number }) {
  return (
    <svg width={tamanho} height={tamanho} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">{CAMINHOS[nome]}</svg>
  )
}
