"""Busca por ano: todas as provas objetivas aplicadas num ano, de todos os concursos e cargos da banca.

O ano vem da DATA DE APLICAÇÃO de cada prova na página do concurso, não do nome: o nome engana
nos dois sentidos ("dnit23" teve prova em 2026; a página do CPNU 2 está cheia de editais de 2026,
mas as provas foram em 2025). O nome só serve para descartar de antemão o que é antigo demais.
"""
from dataclasses import replace

from .core.http import Cliente
from .lote import ResumoConcurso, ano_do_concurso, coletar_e_resumir
from .pipeline import VERSAO_EXTRATOR, Politica, selecionar

# um concurso costuma aplicar a prova até ~3 anos depois do ano do slug ('dnit23' -> 2026),
# e processos seletivos usam o ano de ingresso ('fempar27' faz prova em 2026)
FOLGA_ANTES, FOLGA_DEPOIS = 4, 1


def _conjunto(anos):
    return {anos} if isinstance(anos, int) else set(anos)


def candidato(ref, ano):
    """Vale abrir a página? Ano desconhecido sempre vale."""
    palpite = ano_do_concurso(ref)
    return palpite is None or ano - FOLGA_ANTES <= palpite <= ano + FOLGA_DEPOIS


def anos_das_provas(docs):
    """Anos de aplicação das provas objetivas listadas na página (as sem data ficam de fora)."""
    return {d.data.year for d in docs if d.tipo_doc == "prova_objetiva" and d.data}


def classificar_concurso(ref, docs, anos):
    """('sim' | 'nao' | 'sem_prova' | 'sem_data', detalhe). `anos`: um ano ou um conjunto deles."""
    anos = _conjunto(anos)
    provas = [d for d in docs if d.tipo_doc == "prova_objetiva"]
    if not provas:
        return "sem_prova", "nenhuma prova objetiva publicada na página"
    das_provas = anos_das_provas(docs)
    no_periodo = das_provas & anos
    if no_periodo:
        n = sum(1 for d in provas if d.data and d.data.year in anos)
        return "sim", f"{n} caderno(s) aplicados em {', '.join(map(str, sorted(no_periodo)))}"
    if das_provas:
        return "nao", f"provas de {', '.join(map(str, sorted(das_provas)))}"
    if ano_do_concurso(ref) in anos:     # página sem datas: só o nome sustenta, e o relatório avisa
        return "sem_data", "provas sem data na página; ano deduzido do nome"
    return "nao", "provas sem data e nome de outro ano"


def pendente(db, concurso_id, ano):
    """Concurso já no banco precisa ser revisitado? Sim se algum caderno do ano está sem gabarito, só com o
    preliminar (a banca publica o definitivo semanas depois) ou foi lido por uma versão anterior do leitor: quem
    atualiza o programa recebe as correções sem precisar de --refazer (os PDFs já baixados são reaproveitados)."""
    linhas = db.con.execute(
        "SELECT gabarito_situacao, extrator_versao FROM caderno WHERE concurso_id=? "
        "AND (data_aplicacao IS NULL OR substr(data_aplicacao, 1, 4)=?)", (concurso_id, str(ano))).fetchall()
    return not linhas or any(r["gabarito_situacao"] != "definitivo"
                             or not (r["extrator_versao"] or "").startswith(f"{VERSAO_EXTRATOR}-") for r in linhas)


def faltam_cargos(db, concurso_id, docs, politica):
    """Algum cargo publicado na página não entrou no banco e vale tentar de novo? Sem isto, bastava um cargo dar certo
    para o concurso contar como completo, e o que falhou por rede nunca mais era tentado. Falha definitiva (o arquivo
    não existe mais) não conta; cargo sem anotação (coleta de versão anterior) conta se a prova dele não está no banco."""
    anotado = {(r[0], r[1]): r[2] for r in db.con.execute(
        "SELECT cargo, fase, situacao FROM coleta_cargo WHERE concurso_id=?", (concurso_id,))}
    lidas = {r[0] for r in db.con.execute("SELECT url_prova FROM caderno WHERE concurso_id=?", (concurso_id,))}
    return any(anotado.get(chave) == "temporaria" or (chave not in anotado and not any(d.url in lidas for d in candidatos))
               for chave, candidatos in selecionar(docs, politica).items())


def buscar_ano(adapter, db, data_dir, ano, politica=None, cliente=None, refazer=False,
               so_listar=False, log=print):
    """Descobre e coleta os concursos com prova aplicada em `ano`. Devolve os resumos."""
    if not getattr(adapter, "busca_por_ano", True):
        raise SystemExit(f"A banca '{adapter.id}' não participa da busca por ano.")
    return buscar_periodo(adapter, db, data_dir, {ano}, politica, cliente, refazer, so_listar, log)


def buscar_periodo(adapter, db, data_dir, anos, politica=None, cliente=None, refazer=False,
                   so_listar=False, log=print):
    """Como `buscar_ano`, para vários anos de uma vez: abre a página de cada concurso UMA vez só (buscar ano a
    ano relê centenas de páginas por ano pedido). Serve a qualquer banca, inclusive a OAB: o ano vem da data da
    prova na página do exame."""
    anos = _conjunto(anos)
    cliente = cliente or Cliente()
    politica = replace(politica or Politica(), ano=None, anos=frozenset(anos))
    refs = adapter.listar_concursos(cliente)
    candidatos = [r for r in refs if any(candidato(r, a) for a in anos)]
    periodo = str(min(anos)) if len(anos) == 1 else f"{min(anos)}-{max(anos)}"
    log(f"[{adapter.id}] {len(refs)} concursos no site; {len(candidatos)} podem ter prova em {periodo} "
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
        situacao, detalhe = classificar_concurso(ref, docs, anos)
        if situacao in ("sim", "sem_data"):
            log(f"  ({i}/{len(candidatos)}) {ref.slug}: {detalhe}")
            achados.append((ref, detalhe if situacao == "sem_data" else "",
                            anos_das_provas(docs) & anos or anos,
                            not so_listar and faltam_cargos(db, f"{adapter.id}:{ref.slug}", docs, politica)))
        elif situacao == "sem_prova" and ano_do_concurso(ref) in anos:
            # concurso do período cuja prova ainda não saiu: entra no relatório para não sumir em silêncio
            resumos.append(ResumoConcurso(adapter.id, ref.slug, ref.nome, "vazio", detalhe=detalhe))

    log(f"[{adapter.id}] {len(achados)} concurso(s) com prova em {periodo}: "
        f"{', '.join(r.slug for r, *_ in achados) or 'nenhum'}")
    if so_listar:
        return [ResumoConcurso(adapter.id, r.slug, r.nome, "listado", detalhe=d) for r, d, *_ in achados] + resumos

    for i, (ref, aviso, anos_ref, incompleto) in enumerate(achados, 1):
        cid = f"{adapter.id}:{ref.slug}"
        # sem data na página não dá para saber de que ano são os cadernos: basta um ano resolvido
        falta = incompleto or (all if aviso else any)(pendente(db, cid, a) for a in anos_ref)
        if not refazer and not falta:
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
