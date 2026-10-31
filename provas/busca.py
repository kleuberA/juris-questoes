"""Busca por ano: todas as provas objetivas aplicadas num ano, de todos os concursos e cargos da banca.

O ano vem da DATA DE APLICAÇÃO de cada prova na página do concurso, não do nome: o nome engana
nos dois sentidos ("dnit23" teve prova em 2026; a página do CPNU 2 está cheia de editais de 2026,
mas as provas foram em 2025). O nome só serve para descartar de antemão o que é antigo demais.
"""
from dataclasses import replace

from .core.http import Cliente
from .lote import ResumoConcurso, ano_do_concurso, coletar_e_resumir
from .pipeline import Politica

# um concurso costuma aplicar a prova até ~3 anos depois do ano do slug ('dnit23' -> 2026),
# e processos seletivos usam o ano de ingresso ('fempar27' faz prova em 2026)
FOLGA_ANTES, FOLGA_DEPOIS = 4, 1


def candidato(ref, ano):
    """Vale abrir a página? Ano desconhecido sempre vale."""
    palpite = ano_do_concurso(ref)
    return palpite is None or ano - FOLGA_ANTES <= palpite <= ano + FOLGA_DEPOIS


def anos_das_provas(docs):
    """Anos de aplicação das provas objetivas listadas na página (as sem data ficam de fora)."""
    return {d.data.year for d in docs if d.tipo_doc == "prova_objetiva" and d.data}


def classificar_concurso(ref, docs, ano):
    """('sim' | 'nao' | 'sem_prova' | 'sem_data', detalhe)."""
    provas = [d for d in docs if d.tipo_doc == "prova_objetiva"]
    if not provas:
        return "sem_prova", "nenhuma prova objetiva publicada na página"
    anos = anos_das_provas(docs)
    if ano in anos:
        n = sum(1 for d in provas if d.data and d.data.year == ano)
        return "sim", f"{n} caderno(s) aplicados em {ano}"
    if anos:
        return "nao", f"provas de {', '.join(map(str, sorted(anos)))}"
    if ano_do_concurso(ref) == ano:     # página sem datas: só o nome sustenta, e o relatório avisa
        return "sem_data", "provas sem data na página; ano deduzido do nome"
    return "nao", "provas sem data e nome de outro ano"


def pendente(db, concurso_id, ano):
    """Concurso já no banco precisa ser revisitado? Sim se algum caderno do ano está sem gabarito
    ou só com o preliminar (a banca publica o definitivo semanas depois)."""
    linhas = db.con.execute(
        "SELECT gabarito_situacao FROM caderno WHERE concurso_id=? "
        "AND (data_aplicacao IS NULL OR substr(data_aplicacao, 1, 4)=?)", (concurso_id, str(ano))).fetchall()
    return not linhas or any(r["gabarito_situacao"] != "definitivo" for r in linhas)


def buscar_ano(adapter, db, data_dir, ano, politica=None, cliente=None, refazer=False,
               so_listar=False, log=print):
    """Descobre e coleta os concursos com prova aplicada em `ano`. Devolve os resumos."""
    if not getattr(adapter, "busca_por_ano", True):
        raise SystemExit(f"A banca '{adapter.id}' não participa da busca por ano.")
    cliente = cliente or Cliente()
    politica = replace(politica or Politica(), ano=ano)
    refs = adapter.listar_concursos(cliente)
    candidatos = [r for r in refs if candidato(r, ano)]
    log(f"[{adapter.id}] {len(refs)} concursos no site; {len(candidatos)} podem ter prova em {ano} "
        "(conferindo a data de aplicação na página de cada um)")

    achados, resumos = [], []
    for i, ref in enumerate(candidatos, 1):
        try:
            docs = adapter.listar_documentos(cliente, ref)
        except Exception as exc:
            log(f"  ({i}/{len(candidatos)}) {ref.slug}: página ilegível ({type(exc).__name__}: {exc})")
            resumos.append(ResumoConcurso(adapter.id, ref.slug, ref.nome, "erro",
                                          detalhe=f"página: {type(exc).__name__}: {exc}"))
            continue
        situacao, detalhe = classificar_concurso(ref, docs, ano)
        if situacao in ("sim", "sem_data"):
            log(f"  ({i}/{len(candidatos)}) {ref.slug}: {detalhe}")
            achados.append((ref, detalhe if situacao == "sem_data" else ""))
        elif situacao == "sem_prova" and ano_do_concurso(ref) == ano:
            # concurso do ano cuja prova ainda não saiu: entra no relatório para não sumir em silêncio
            resumos.append(ResumoConcurso(adapter.id, ref.slug, ref.nome, "vazio", detalhe=detalhe))

    log(f"[{adapter.id}] {len(achados)} concurso(s) com prova em {ano}: "
        f"{', '.join(r.slug for r, _ in achados) or 'nenhum'}")
    if so_listar:
        return [ResumoConcurso(adapter.id, r.slug, r.nome, "listado", detalhe=d) for r, d in achados] + resumos

    for i, (ref, aviso) in enumerate(achados, 1):
        cid = f"{adapter.id}:{ref.slug}"
        if not refazer and not pendente(db, cid, ano):
            log(f"\n[{adapter.id}] ({i}/{len(achados)}) {ref.slug}: já no banco, com gabarito definitivo")
            resumos.append(ResumoConcurso(adapter.id, ref.slug, ref.nome, "pulado", detalhe="já coletado"))
            continue
        log(f"\n[{adapter.id}] ({i}/{len(achados)}) {ref.slug}")
        r = coletar_e_resumir(adapter, ref, db, data_dir, politica, cliente, log)
        if aviso:
            r.detalhe = f"{r.detalhe} {aviso}".strip()
        resumos.append(r)
        db.con.commit()
    return resumos
