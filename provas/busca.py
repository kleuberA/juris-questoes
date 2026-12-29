"""Busca por ano: todas as provas objetivas aplicadas num ano, de todos os concursos e cargos da banca.

O ano vem da DATA DE APLICAÇÃO de cada prova na página do concurso, não do nome: o nome engana
nos dois sentidos ("dnit23" teve prova em 2026; a página do CPNU 2 está cheia de editais de 2026,
mas as provas foram em 2025). O nome só serve para descartar de antemão o que é antigo demais.

Repetir a busca é barato: a tabela coleta_vista guarda como cada página estava na última vez (`_o_que_falta`).
  completo   tudo no banco com gabarito definitivo: a página só é reaberta depois de DIAS_COMPLETO
  fora       só tem prova de outros anos: depois de DIAS_FORA
  esperando  falta algo que o site não publicou ou que não dá para ler: a página é aberta toda vez, mas os cadernos só
             são relidos se a lista de documentos mudou, o leitor melhorou (VERSAO_LEITURA) ou um download falhou
  parado     como o anterior, mas a última prova tem mais de DIAS_PARADO: a banca não vai publicar mais nada de um dia
             para o outro, e a página espera DIAS_COMPLETO como a dos completos
"""
import hashlib
import time
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta

import requests

from .adiantar import JANELA, Adiantador, PaginasGuardadas
from .core.http import Cliente
from .lote import ResumoConcurso, ano_do_concurso, coletar_e_resumir
from .pipeline import ROTULO_COMUM, VERSAO_EXTRATOR, Politica, adiantar, pasta_do_concurso, selecionar

# um concurso costuma aplicar a prova até ~3 anos depois do ano do slug ('dnit23' -> 2026),
# e processos seletivos usam o ano de ingresso ('fempar27' faz prova em 2026)
FOLGA_ANTES, FOLGA_DEPOIS = 4, 1
DIAS_COMPLETO, DIAS_FORA = 7, 30
DIAS_PARADO = 365
HORAS_ARQUIVO = 24      # o arquivo da web não respondeu: nova tentativa só depois disto (ele bloqueia quem insiste)
# Some 1 quando uma correção pode salvar caderno com problema: só os que têm problema são relidos (mudar o
# VERSAO_EXTRATOR relê TODOS). 1: capa de 2026 da FGV, gabarito de outra função, partes do gabarito no MP-CE 2019.
# 2: gabarito da Cebraspe conferido pelo código do arquivo. 3: prova em "ITEM 1 / GABARITO: CERTO" (AGSUS), seções
# Masculino/Feminino com as mesmas respostas (PM-CE), lista de resultados e discursiva deixam de contar como prova.
VERSAO_LEITURA = 3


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
    preliminar (a banca publica o definitivo semanas depois), com defeito de leitura ou foi lido por uma versão anterior
    do leitor: quem atualiza o programa recebe as correções sem precisar de --refazer (os PDFs já baixados são
    reaproveitados). `coleta_vista` evita reler à toa o que segue pendente com a página igual."""
    linhas = db.con.execute(
        "SELECT gabarito_situacao, extrator_versao, qa_status FROM caderno WHERE concurso_id=? "
        "AND (data_aplicacao IS NULL OR substr(data_aplicacao, 1, 4)=?)", (concurso_id, str(ano))).fetchall()
    return not linhas or _leitura_suspeita(db, concurso_id) or any(r["gabarito_situacao"] != "definitivo" or r["qa_status"] != "ok"
                             or not (r["extrator_versao"] or "").startswith(f"{VERSAO_EXTRATOR}-") for r in linhas)


def _leitura_suspeita(db, concurso_id):
    """Algo que um leitor mais novo já sabe ler melhor: vale reler dos PDFs guardados."""
    return _nada_provado(db, concurso_id) or _alternativa_sumiu(db, concurso_id) or _resposta_no_enunciado(db, concurso_id)


def _resposta_no_enunciado(db, concurso_id):
    """A leitura antiga da AGSUS 2026 guardava "CORRETO | texto do item": o enunciado entregava a resposta."""
    return db.con.execute(
        """SELECT 1 FROM caderno k JOIN aplicacao a ON a.caderno_id = k.id JOIN questao q ON q.id = a.questao_id
           WHERE k.concurso_id=? AND (substr(q.enunciado, 1, 40) LIKE '%CORRETO%|%' OR substr(q.enunciado, 1, 40) LIKE '%ERRADO%|%')""",
        (concurso_id,)).fetchone() is not None


def _alternativa_sumiu(db, concurso_id):
    """Questão dada como boa com menos alternativas do que as outras do caderno ("A)" sem o parêntese inicial)."""
    por_caderno = {}
    for cad, n, qa in db.con.execute(
            """SELECT k.id, json_array_length(a.letras_json), q.qa_status FROM caderno k JOIN aplicacao a ON a.caderno_id = k.id
               JOIN questao q ON q.id = a.questao_id WHERE k.concurso_id=?""", (concurso_id,)):
        por_caderno.setdefault(cad, []).append((n, qa))
    for lista in por_caderno.values():
        usual, vezes = Counter(n for n, _ in lista).most_common(1)[0]
        if vezes >= 10 and vezes >= 0.9 * len(lista) and any(0 < n < usual and qa == "ok" for n, qa in lista):
            return True
    return False


def _nada_provado(db, concurso_id):
    """Caderno em que a segunda leitura não achou no PDF nenhuma das respostas guardadas: quase sempre foi uma versão
    antiga do leitor que errou o gabarito inteiro (PC-PE 2023, SEPLAD-DF 2022)."""
    if not db.con.execute("SELECT 1 FROM sqlite_master WHERE name='caderno_conferencia'").fetchone():
        return False
    return db.con.execute(
        """SELECT 1 FROM caderno k JOIN caderno_conferencia c ON c.caderno_id = k.id WHERE k.concurso_id=?
           AND json_extract(c.resultado, '$.confirmadas') = '[]' AND json_extract(c.resultado, '$.falta') = '[]'
           AND (SELECT COUNT(*) FROM aplicacao a WHERE a.caderno_id = k.id AND a.letra IS NOT NULL) >= 10""",
        (concurso_id,)).fetchone() is not None


def faltam_cargos(db, concurso_id, docs, politica):
    """Algum cargo publicado na página não entrou no banco e vale tentar de novo? Sem isto, bastava um cargo dar certo
    para o concurso contar como completo, e o que falhou por rede nunca mais era tentado. Falha definitiva (o arquivo
    não existe mais) não conta; cargo sem anotação (coleta de versão anterior) conta se a prova dele não está no banco."""
    anotado = {(r[0], r[1]): r[2] for r in db.con.execute(
        "SELECT cargo, fase, situacao FROM coleta_cargo WHERE concurso_id=?", (concurso_id,))}
    lidas = {r[0] for r in db.con.execute("SELECT url_prova FROM caderno WHERE concurso_id=?", (concurso_id,))}
    return any(anotado.get(chave) in ("temporaria", "arquivo") or (chave not in anotado and not any(d.url in lidas for d in candidatos))
               for chave, candidatos in selecionar(docs, politica).items())


def gabarito_trocado(db, concurso_id, docs):
    """Algum caderno do banco usa um gabarito que hoje se sabe ser de outro (adapters que dizem os `donos` de cada um) ou
    de outra aplicação da mesma página (a prova de 2023 com o gabarito do curso de formação de 2026)?"""
    aplicacao = {d.url: d.aplicacao for d in docs}
    if any(aplicacao[prova] != aplicacao[gab] and not {aplicacao[prova], aplicacao[gab]} <= set(ROTULO_COMUM)
           for prova, gab in db.con.execute("SELECT url_prova, url_gabarito FROM caderno WHERE concurso_id=?", (concurso_id,))
           if prova in aplicacao and gab in aplicacao):
        return True
    provas = {d.url: (d.cargo, d.capa) for d in docs if d.tipo_doc == "prova_objetiva"}
    donos = {}
    for g in docs:
        for dono in getattr(g, "donos", ()):
            donos.setdefault(dono, set()).add(g.url)
    return any(gab not in donos[provas[prova]] for prova, gab in db.con.execute(
        "SELECT url_prova, url_gabarito FROM caderno WHERE concurso_id=? AND url_gabarito IS NOT NULL "
        "AND COALESCE(gabarito_origem, '') != 'preliminar'", (concurso_id,)) if donos.get(provas.get(prova)))


def _pedido(anos, politica, adapter):
    """Identifica o que foi pedido: mudar os anos, os cargos ou o leitor (o geral ou só o daquela banca) invalida o que se viu
    antes."""
    base = repr((sorted(_conjunto(anos)), replace(politica or Politica(), ano=None, anos=None), VERSAO_EXTRATOR, VERSAO_LEITURA))
    if versao := getattr(adapter, "versao_leitura", 0):
        base += str(versao)
    return hashlib.sha256(base.encode()).hexdigest()[:12]


def _assinatura(docs):
    return hashlib.sha256(repr(sorted((d.tipo_doc, d.url, d.cargo or "", d.caderno_tipo or "", str(d.data or ""),
                                       *([d.aplicacao] if d.aplicacao not in ROTULO_COMUM else [])) for d in docs))
                          .encode()).hexdigest()[:24]


def paginas_dispensadas(db, adapter, anos, politica, refazer=False):
    """{slug: situação} dos concursos cuja página não precisa ser aberta desta vez."""
    if refazer:
        return {}
    return {r[0].split(":", 1)[1]: r[1] for r in db.con.execute(
        """SELECT concurso_id, situacao FROM coleta_vista WHERE concurso_id LIKE ? AND pedido = ? AND
           (situacao IN ('completo', 'parado') AND em > datetime('now', ?) OR situacao = 'fora' AND em > datetime('now', ?))""",
        (f"{adapter.id}:%", _pedido(anos, politica, adapter), f"-{DIAS_COMPLETO} days", f"-{DIAS_FORA} days"))}


def _anotar(db, cid, anos, politica, docs, situacao, adapter):
    with db.con:
        db.con.execute("INSERT OR REPLACE INTO coleta_vista (concurso_id, pedido, assinatura, situacao) VALUES (?,?,?,?)",
                       (cid, _pedido(anos, politica, adapter), _assinatura(docs), situacao))


def _parado(db, cid, docs):
    """Falta algo, mas a última prova é antiga e nada falhou por rede: não adianta reabrir a página toda vez."""
    datas = [d.data for d in docs if d.tipo_doc == "prova_objetiva" and d.data]
    return bool(datas) and max(datas) < date.today() - timedelta(days=DIAS_PARADO) and not db.con.execute(
        "SELECT 1 FROM coleta_cargo WHERE concurso_id=? AND situacao='temporaria'", (cid,)).fetchone()


def _gabarito_diverge(db, cid):
    return db.con.execute(
        """SELECT 1 FROM caderno k JOIN aplicacao a ON a.caderno_id = k.id JOIN questao q ON q.id = a.questao_id
           WHERE k.concurso_id=? AND q.qa_motivo LIKE '%gabarito%'""", (cid,)).fetchone() is not None


def _igual_a_ultima(db, cid, anos, politica, docs, adapter):
    """A página está como na última coleta, que terminou sem falha de rede?"""
    return db.con.execute(
        "SELECT 1 FROM coleta_vista WHERE concurso_id=? AND pedido=? AND assinatura=? "
        "AND NOT EXISTS (SELECT 1 FROM coleta_cargo c WHERE c.concurso_id = coleta_vista.concurso_id "
        "AND (c.situacao = 'temporaria' OR c.situacao = 'arquivo' AND coleta_vista.em <= datetime('now', ?)))",
        (cid, _pedido(anos, politica, adapter), _assinatura(docs), f"-{HORAS_ARQUIVO} hours")).fetchone() is not None


def _falta(db, cid, docs, anos, politica, sem_data):
    # sem data na página não dá para saber de que ano são os cadernos: basta um ano resolvido
    return faltam_cargos(db, cid, docs, politica) or gabarito_trocado(db, cid, docs) or (all if sem_data else any)(
        pendente(db, cid, a) for a in anos_das_provas(docs) & anos or anos)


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
    descoberta = descobrir(adapter, cliente or Cliente(), _conjunto(anos),
                           dispensadas=paginas_dispensadas(db, adapter, anos, politica, refazer or so_listar))
    return coletar_achados([descoberta], db, data_dir, anos, politica, cliente, refazer, so_listar, log)


def buscar_bancas(adapters, db, data_dir, anos, politica=None, cliente=None, refazer=False, so_listar=False,
                  log=print, conexoes=4, processos=None):
    """`buscar_periodo` de várias bancas com o trabalho adiantado em paralelo (provas/adiantar.py). Mesmo resultado."""
    cliente = cliente or Cliente()
    with Adiantador(cliente, conexoes, processos, log) as adi:
        bancas = [(a, adi.na_rede(f"//lista-{a.id}", descobrir, a, cliente, _conjunto(anos), adi,
                                 paginas_dispensadas(db, a, anos, politica, refazer or so_listar))) for a in adapters]
        return coletar_achados((_esperar_banca(adi, a, f, log) for a, f in bancas), db, data_dir, anos, politica,
                               cliente, refazer, so_listar, log, adi)


def _esperar_banca(adi, adapter, futuro, log):
    log(f"[{adapter.id}] abrindo as páginas dos concursos...")
    try:
        return adi.esperar(futuro)
    except Exception as exc:        # uma banca fora do ar não impede as outras
        log(f"[{adapter.id}] coleta interrompida: {type(exc).__name__}: {exc}")
        return adapter, [], []


def descobrir(adapter, cliente, anos, adiantador=None, dispensadas=None):
    """(banca, concursos do site, [(concurso, documentos ou o erro, páginas já abertas)]) dos que podem ser do período.
    Só rede, sem banco: pode rodar em outra thread."""
    refs = adapter.listar_concursos(cliente)
    candidatos = [r for r in refs if any(candidato(r, a) for a in anos) and r.slug not in (dispensadas or ())]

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
        cid, inicio = f"{adapter.id}:{ref.slug}", time.monotonic()
        trocado = gabarito_trocado(db, cid, docs)
        r = coletar_e_resumir(adapter, ref, db, data_dir, politica, paginas, log, adiantador=adiantador, docs=docs)
        if trocado and r.status != "erro" and (_gabarito_diverge(db, cid) or gabarito_trocado(db, cid, docs)):
            # as respostas erradas ainda contradisseram os outros cadernos: relê sem elas
            r = coletar_e_resumir(adapter, ref, db, data_dir, politica, paginas, log, docs=docs)
        if aviso:
            r.detalhe = f"{r.detalhe} {aviso}".strip()
        resumos.append(r)
        db.con.commit()
        if r.status != "erro":
            _anotar(db, cid, anos, politica, docs, "completo" if not _falta(db, cid, docs, anos, politica, aviso)
                    else "parado" if _parado(db, cid, docs) else "esperando", adapter)
        r.segundos = time.monotonic() - inicio
        fila[i] = None
        if adiantador:
            adiantador.esquecer(pasta_do_concurso(data_dir, adapter, ref))
    return resumos


def _o_que_falta(adapter, refs, abertos, db, anos, politica, refazer, so_listar, periodo, log):
    """(resumos do que não precisa de coleta, [(banca, concurso, aviso, documentos, (páginas, posição))] do que precisa)."""
    log(f"[{adapter.id}] {len(refs)} concursos no site; {len(abertos)} podem ter prova em {periodo} "
        "(conferindo a data de aplicação na página de cada um)")
    achados, resumos, vistos = [], [], paginas_dispensadas(db, adapter, anos, politica, refazer or so_listar)
    abertas = {r.slug for r, *_ in abertos}
    completos = [r for r in refs if vistos.get(r.slug) == "completo" and r.slug not in abertas]
    if completos:
        log(f"[{adapter.id}] {len(completos)} concurso(s) já completos, conferidos há menos de {DIAS_COMPLETO} dias: "
            "páginas não reabertas")
        resumos += [ResumoConcurso(adapter.id, r.slug, r.nome, "pulado", detalhe="já coletado") for r in completos]
    parados = [r for r in refs if vistos.get(r.slug) == "parado" and r.slug not in abertas]
    if parados:
        log(f"[{adapter.id}] {len(parados)} concurso(s) antigos em que falta algo que o site não publicou, conferidos há menos de "
            f"{DIAS_COMPLETO} dias: páginas não reabertas")
        resumos += [ResumoConcurso(adapter.id, r.slug, r.nome, "pulado", detalhe="nada novo na página") for r in parados]
    boas = sum(not isinstance(docs, Exception) for _, docs, _ in abertos)
    sem_pagina = []
    for i, (ref, docs, paginas) in enumerate(abertos, 1):
        if isinstance(docs, Exception):
            # concurso anterior ao período cuja página o site não abre mais (Cebraspe de 2015: erro 500 sempre), com o
            # resto do site respondendo: não é falha da coleta, e volta a ser olhado como qualquer página "fora"
            palpite = ano_do_concurso(ref)
            if palpite and palpite < min(anos) and boas > len(abertos) / 2 and isinstance(docs, requests.HTTPError) and not so_listar:
                sem_pagina.append(ref.slug)
                _anotar(db, f"{adapter.id}:{ref.slug}", anos, politica, [], "fora", adapter)
                continue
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
            if ref.encerrado and not so_listar:
                _anotar(db, f"{adapter.id}:{ref.slug}", anos, politica, docs, "fora", adapter)
        elif (situacao == "nao" or ref.encerrado) and not so_listar:
            _anotar(db, f"{adapter.id}:{ref.slug}", anos, politica, docs, "fora", adapter)
    if sem_pagina:
        log(f"[{adapter.id}] {len(sem_pagina)} concurso(s) anteriores a {min(anos)} sem página no site; nova olhada em {DIAS_FORA} dias")
    log(f"[{adapter.id}] {len(achados)} concurso(s) com prova em {periodo}: "
        f"{', '.join(r.slug for r, *_ in achados) or 'nenhum'}")
    if so_listar:
        return [ResumoConcurso(adapter.id, r.slug, r.nome, "listado", detalhe=d) for r, d, *_ in achados] + resumos, []

    fila = []
    for i, (ref, aviso, docs, paginas) in enumerate(achados, 1):
        cid = f"{adapter.id}:{ref.slug}"
        falta = refazer or _falta(db, cid, docs, anos, politica, aviso)
        if falta and not refazer and _igual_a_ultima(db, cid, anos, politica, docs, adapter):
            log(f"[{adapter.id}] ({i}/{len(achados)}) {ref.slug}: nada novo na página desde a última coleta")
            if not so_listar and _parado(db, cid, docs) and not db.con.execute(
                    "SELECT 1 FROM coleta_cargo WHERE concurso_id=? AND situacao='arquivo'", (cid,)).fetchone():
                _anotar(db, cid, anos, politica, docs, "parado", adapter)
            resumos.append(ResumoConcurso(adapter.id, ref.slug, ref.nome, "pulado", detalhe="nada novo na página"))
        elif falta:
            fila.append((adapter, ref, aviso, docs, (paginas, f"{i}/{len(achados)}")))
        else:
            log(f"[{adapter.id}] ({i}/{len(achados)}) {ref.slug}: já no banco, com gabarito definitivo")
            resumos.append(ResumoConcurso(adapter.id, ref.slug, ref.nome, "pulado", detalhe="já coletado"))
            _anotar(db, cid, anos, politica, docs, "completo", adapter)
    return resumos, fila
