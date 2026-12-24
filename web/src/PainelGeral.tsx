import { type ResumoConf, type Selo, NOMES_MOTIVO, NOMES_ERRO, NOMES_SELO } from './api'
import type { Estado } from './hooks'
import { link } from './rota'
import { AcoesPainel, Andamento, type Atualizacao } from './Tarefas'
import { comAno, Esqueletos, FaixaErro, fmt, NOMES_BANCA, pct } from './ui'

// Painel — pattern "Dashboard": um olhar para saber quanto falta e por onde continuar. Tudo leva a um recorte filtrado.
type Props = { resumo: Estado<ResumoConf> & { recarregar: () => void }; atualizacao: Atualizacao }

export function PainelGeral({ resumo, atualizacao }: Props) {
  const r = resumo.dados
  return (
    <div className="pagina">
      <div className="pagina-cab">
        <div>
          <h1>Painel</h1>
          <p>Quanto da base já foi conferida contra os PDFs e onde ainda há dúvida.</p>
        </div>
        <AcoesPainel atualizacao={atualizacao} />
      </div>
      <Andamento atualizacao={atualizacao} />
      {resumo.erro && <FaixaErro aoTentar={resumo.recarregar}>Não consegui carregar o painel: {resumo.erro}. O servidor está rodando (python -m provas app)?</FaixaErro>}
      {!r && !resumo.erro && <Esqueletos n={4} altura={110} />}
      {r && <Conteudo r={r} />}
    </div>
  )
}

function Conteudo({ r }: { r: ResumoConf }) {
  const pendentes = Math.max(r.revisar - r.conferidas, 0)
  const maiorMotivo = Math.max(1, ...r.motivos.map((m) => m.questoes))
  const erros = Object.entries(r.erros_por_tipo)
  const maiorErro = Math.max(1, ...erros.map(([, n]) => n))
  const maiorAtencao = Math.max(1, ...r.atencao.map((a) => a.revisar))
  return (
    <>
      {r.selos && <Confianca selos={r.selos} motivos={r.selo_motivos} />}
      <section className="painel fila" aria-label="Fila de conferência">
        <div className="fila-topo">
          <div>
            <div className="fila-numero">{fmt(pendentes)}</div>
            <div className="fila-legenda">questões que o leitor marcou para revisar e você ainda não conferiu</div>
          </div>
          <a className="btn btn-primario" href={link('conferir', {})} style={{ textDecoration: 'none', minHeight: 44 }}>Continuar conferindo</a>
        </div>
        <div className="barra" role="img" aria-label={`${fmt(r.conferidas)} conferidas de ${fmt(r.revisar)} para revisar`}>
          <span className="b-ok" style={{ width: pct(Math.max(r.conferidas - r.com_erro, 0), r.revisar) }} />
          <span className="b-erro" style={{ width: pct(r.com_erro, r.revisar) }} />
        </div>
        <div className="legenda">
          <span><i style={{ background: 'var(--ok)' }} />{fmt(Math.max(r.conferidas - r.com_erro, 0))} certas</span>
          <span><i style={{ background: 'var(--erro)' }} />{fmt(r.com_erro)} com erro marcado</span>
          <span><i style={{ background: 'var(--inset)', border: '1px solid var(--linha-forte)' }} />{fmt(pendentes)} pendentes</span>
          <span>{fmt(r.questoes)} questões no total</span>
        </div>
      </section>

      <div className="grade-painel">
        <section className="painel" aria-labelledby="h-bancas">
          <div className="painel-cab"><h3 id="h-bancas">Por banca</h3><span className="meta">questões para revisar</span></div>
          <div className="linhas" style={{ marginTop: 8 }}>
            {r.bancas.map((b) => (
              <div className="banca-linha" key={b.id}>
                <div className="banca-linha-topo">
                  <b className="sec" style={{ fontWeight: 500 }}>{NOMES_BANCA[b.id] ?? b.nome}</b>
                  <span className="sec suave num">{fmt(b.revisar)} de {fmt(b.questoes)} · {fmt(b.cadernos)} cadernos</span>
                </div>
                <div className="barra"><span className="b-aviso" style={{ width: pct(b.revisar, b.questoes) }} /></div>
                <a className="sec" href={link('conferir', { banca: b.id, status: 'revisar', conf: 'pendente' })}>Conferir {fmt(Math.max(b.revisar - b.conferidas, 0))} pendentes</a>
              </div>
            ))}
          </div>
        </section>

        <section className="painel" aria-labelledby="h-prov">
          <div className="painel-cab"><h3 id="h-prov">Provas que mais precisam de atenção</h3></div>
          <div className="linhas" style={{ marginTop: 8 }}>
            {r.atencao.slice(0, 8).map((a) => (
              <a key={a.id} className="linha-link" href={link('conferir', { concurso: a.id, status: 'revisar', conf: 'pendente' })}>
                <span className="titulo truncar">{comAno(a.nome, a.ano)}</span>
                <span className="valor">{fmt(a.revisar)}</span>
                <span className="trilha"><span style={{ width: `${(100 * a.revisar) / maiorAtencao}%` }} /></span>
              </a>
            ))}
            {r.atencao.length === 0 && <div className="vazio"><p>Nenhuma prova com questões para revisar.</p></div>}
          </div>
        </section>

        <section className="painel" aria-labelledby="h-mot">
          <div className="painel-cab"><h3 id="h-mot">Por que o leitor pediu revisão</h3></div>
          <div className="linhas" style={{ marginTop: 8 }}>
            {r.motivos.map((m) => (
              <a key={m.id} className="linha-link" href={link('conferir', { motivo: m.id, conf: 'pendente' })}>
                <span className="titulo">{NOMES_MOTIVO[m.id] ?? m.id}</span>
                <span className="valor">{fmt(m.questoes)}</span>
                <span className="trilha"><span style={{ width: `${(100 * m.questoes) / maiorMotivo}%` }} /></span>
              </a>
            ))}
          </div>
        </section>

        <section className="painel" aria-labelledby="h-cad">
          <div className="painel-cab"><h3 id="h-cad">Cadernos</h3><a className="sec" href={link('cadernos', {})}>Ver todos</a></div>
          <div className="linhas" style={{ marginTop: 8 }}>
            <a className="linha-link" href={link('cadernos', { status: 'ok' })}><span className="titulo">Lidos sem alertas</span><span className="valor">{fmt(r.cadernos.ok)}</span></a>
            <a className="linha-link" href={link('cadernos', { status: 'revisar' })}><span className="titulo">Com alertas para revisar</span><span className="valor">{fmt(r.cadernos.revisar)}</span></a>
            <a className="linha-link" href={link('cadernos', { status: 'falha' })}><span className="titulo">Leitura falhou</span><span className="valor">{fmt(r.cadernos.falha)}</span></a>
            <a className="linha-link" href={link('conferir', { gab: 'sem', todas: '1' })}><span className="titulo">Questões sem gabarito</span><span className="valor">{fmt(r.sem_gabarito)}</span></a>
          </div>
        </section>

        {erros.length > 0 && (
          <section className="painel largo" aria-labelledby="h-err">
            <div className="painel-cab"><h3 id="h-err">Erros que você marcou</h3><a className="sec" href={link('conferir', { conf: 'erro' })}>Abrir esses casos</a></div>
            <div className="linhas" style={{ marginTop: 8 }}>
              {erros.map(([t, n]) => (
                <a key={t} className="linha-link" href={link('conferir', { conf: 'erro' })}>
                  <span className="titulo">{NOMES_ERRO[t] ?? t}</span><span className="valor">{fmt(n)}</span>
                  <span className="trilha"><span style={{ width: `${(100 * n) / maiorErro}%`, background: 'var(--erro)' }} /></span>
                </a>
              ))}
            </div>
          </section>
        )}
      </div>
    </>
  )
}

const EXPLICA: Record<Selo, string> = {
  confirmada: 'entram na exportação',
  preliminar: 'a banca ainda pode mudar a resposta',
  conferir: 'falta prova nos PDFs; ficam de fora',
  anulada: 'a banca anulou; ficam de fora',
  sem_gabarito: 'a resposta não foi publicada ou não foi lida',
}

function Confianca({ selos, motivos }: { selos: Record<Selo, number>; motivos: ResumoConf['selo_motivos'] }) {
  const total = Object.values(selos).reduce((a, b) => a + b, 0)
  const maior = Math.max(1, ...motivos.map((m) => m.questoes))
  return (
    <section className="painel" aria-labelledby="h-conf" style={{ marginBottom: 16 }}>
      <div className="painel-cab"><h3 id="h-conf">Confiança das respostas</h3><span className="meta">{pct(selos.confirmada, total)} confirmadas</span></div>
      <div className="linhas" style={{ marginTop: 8 }}>
        {(Object.keys(NOMES_SELO) as Selo[]).filter((s) => selos[s] > 0).map((s) => (
          <a key={s} className="linha-link" href={link('conferir', { selo: s })}>
            <span className="titulo">{NOMES_SELO[s]} <span className="suave">· {EXPLICA[s]}</span></span>
            <span className="valor">{fmt(selos[s])}</span>
            <span className="trilha"><span style={{ width: pct(selos[s], total), background: s === 'confirmada' ? 'var(--ok)' : undefined }} /></span>
          </a>
        ))}
      </div>
      {motivos.length > 0 && <>
        <h4 style={{ margin: '16px 16px 0' }}>O que falta provar nas que estão a conferir</h4>
        <div className="linhas" style={{ marginTop: 8 }}>
          {motivos.map((m) => (
            <a key={m.id} className="linha-link" href={link('conferir', { selo: 'conferir', prova: m.id })}>
              <span className="titulo">{m.texto}</span><span className="valor">{fmt(m.questoes)}</span>
              <span className="trilha"><span style={{ width: `${(100 * m.questoes) / maior}%` }} /></span>
            </a>
          ))}
        </div>
      </>}
    </section>
  )
}
