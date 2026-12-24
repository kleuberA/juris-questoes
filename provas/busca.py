"""Busca por ano: todas as provas objetivas aplicadas num ano, de todos os concursos e cargos da banca.

O ano vem da DATA DE APLICAÇÃO de cada prova na página do concurso, não do nome: o nome engana
nos dois sentidos ("dnit23" teve prova em 2026; a página do CPNU 2 está cheia de editais de 2026,
mas as provas foram em 2025). O nome só serve para descartar de antemão o que é antigo demais.
"""
from dataclasses import replace

from .adiantar import JANELA, Adiantador, PaginasGuardadas
from .core.http import Cliente
from .lote import ResumoConcurso, ano_do_concurso, coletar_e_resumir
from .pipeline import VERSAO_EXTRATOR, Politica, adiantar, pasta_do_concurso, selecionar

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
    descoberta = descobrir(adapter, cliente or Cliente(), _conjunto(anos))
    return coletar_achados([descoberta], db, data_dir, anos, politica, cliente, refazer, so_listar, log)


def buscar_bancas(adapters, db, data_dir, anos, politica=None, cliente=None, refazer=False, so_listar=False,
                  log=print, conexoes=4, processos=None):
    """`buscar_periodo` de várias bancas com o trabalho adiantado em paralelo (provas/adiantar.py). Mesmo resultado."""
    cliente = cliente or Cliente()
    with Adiantador(cliente, conexoes, processos, log) as adi:
        bancas = [(a, adi.na_rede(f"//lista-{a.id}", descobrir, a, cliente, _conjunto(anos), adi)) for a in adapters]
        return coletar_achados((_esperar_banca(adi, a, f, log) for a, f in bancas), db, data_dir, anos, politica,
                               cliente, refazer, so_listar, log, adi)


def _esperar_banca(adi, adapter, futuro, log):
    log(f"[{adapter.id}] abrindo as páginas dos concursos...")
    try:
        return adi.esperar(futuro)
    except Exception as exc:        # uma banca fora do ar não impede as outras
        log(f"[{adapter.id}] coleta interrompida: {type(exc).__name__}: {exc}")
        return adapter, [], []


def descobrir(adapter, cliente, anos, adiantador=None):
    """(banca, concursos do site, [(concurso, documentos ou o erro, páginas já abertas)]) dos que podem ser do período.
    Só rede, sem banco: pode rodar em outra thread."""
    refs = adapter.listar_concursos(cliente)
    candidatos = [r for r in refs if any(candidato(r, a) for a in anos)]

    def abrir(ref):
        paginas = PaginasGuardadas(cliente)
        try:
            return ref, adapter.listar_documentos(paginas, ref), paginas
        except Exception as exc:
            return ref, exc, paginas
    if adiantador is None:
        return adapter, refs, [abrir(r) for r in candidatos]
    return adapter, refs, [f.result() for f in [adiantador.na_rede(r.url, abrir, r, conta=f"páginas {adapter.id}") for r in candidatos]]


def coletar_achados(descobertas, db, data_dir, anos, politica=None, cliente=None, refazer=False, so_listar=False,
                    log=print, adiantador=None):
    anos = _conjunto(anos)
    cliente = cliente or Cliente()
    politica = replace(politica or Politica(), ano=None, anos=frozenset(anos))
    periodo = str(min(anos)) if len(anos) == 1 else f"{min(anos)}-{max(anos)}"
    resumos, fila = [], []
    for adapter, refs, abertos in descobertas:      # em `buscar_bancas`, cada uma chega quando as páginas dela abriram
        r, f = _o_que_falta(adapter, refs, abertos, db, anos, politica, refazer, so_listar, periodo, log)
        resumos += r
        fila += f
        for _, ref, _, docs, _ in f if adiantador else ():     # os downloads desta banca já andam enquanto as outras abrem
            adiantar(adiantador, adapter, ref, docs, data_dir, politica, com_leitura=False)
    for i, (adapter, ref, aviso, docs, (paginas, posicao)) in enumerate(fila):
        proximos = fila[:JANELA] if i == 0 else fila[i + JANELA - 1:i + JANELA]
        for a, r, _, d, _ in proximos if adiantador else ():
            adiantar(adiantador, a, r, d, data_dir, politica, com_leitura=True)
        log(f"\n[{adapter.id}] ({posicao}) {ref.slug}")
        r = coletar_e_resumir(adapter, ref, db, data_dir, politica, paginas, log, adiantador=adiantador, docs=docs)
        if aviso:
            r.detalhe = f"{r.detalhe} {aviso}".strip()
        resumos.append(r)
        db.con.commit()
        fila[i] = None
        if adiantador:
            adiantador.esquecer(pasta_do_concurso(data_dir, adapter, ref))
    return resumos


def _o_que_falta(adapter, refs, abertos, db, anos, politica, refazer, so_listar, periodo, log):
    """(resumos do que não precisa de coleta, [(banca, concurso, aviso, documentos, (páginas, posição))] do que precisa)."""
    log(f"[{adapter.id}] {len(refs)} concursos no site; {len(abertos)} podem ter prova em {periodo} "
        "(conferindo a data de aplicação na página de cada um)")
    achados, resumos = [], []
    for i, (ref, docs, paginas) in enumerate(abertos, 1):
        if isinstance(docs, Exception):
            erro = f"{type(docs).__name__}: {docs}"
            log(f"  ({i}/{len(abertos)}) {ref.slug}: página ilegível ({erro})")
            resumos.append(ResumoConcurso(adapter.id, ref.slug, ref.nome, "erro", detalhe=f"página: {erro}"))
            continue
        situacao, detalhe = classificar_concurso(ref, docs, anos)
        if situacao in ("sim", "sem_data"):
            log(f"  ({i}/{len(abertos)}) {ref.slug}: {detalhe}")
            achados.append((ref, detalhe if situacao == "sem_data" else "", docs, paginas))
        elif situacao == "sem_prova" and ano_do_concurso(ref) in anos:
            # concurso do período cuja prova ainda não saiu: entra no relatório para não sumir em silêncio
            resumos.append(ResumoConcurso(adapter.id, ref.slug, ref.nome, "vazio", detalhe=detalhe))
    log(f"[{adapter.id}] {len(achados)} concurso(s) com prova em {periodo}: "
        f"{', '.join(r.slug for r, *_ in achados) or 'nenhum'}")
    if so_listar:
        return [ResumoConcurso(adapter.id, r.slug, r.nome, "listado", detalhe=d) for r, d, *_ in achados] + resumos, []

    fila = []
    for i, (ref, aviso, docs, paginas) in enumerate(achados, 1):
        cid = f"{adapter.id}:{ref.slug}"
        # sem data na página não dá para saber de que ano são os cadernos: basta um ano resolvido
        falta = faltam_cargos(db, cid, docs, politica) or (all if aviso else any)(
            pendente(db, cid, a) for a in anos_das_provas(docs) & anos or anos)
        if refazer or falta:
            fila.append((adapter, ref, aviso, docs, (paginas, f"{i}/{len(achados)}")))
        else:
            log(f"[{adapter.id}] ({i}/{len(achados)}) {ref.slug}: já no banco, com gabarito definitivo")
            resumos.append(ResumoConcurso(adapter.id, ref.slug, ref.nome, "pulado", detalhe="já coletado"))
    return resumos, fila
