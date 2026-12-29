"""Orquestra: descobrir → classificar → baixar → ler → importar. Independe da banca."""
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import disco
from .bancas.base import BancaAdapter
from .core.db import Banco
from .core.http import ArquivoForaDoAr, Cliente, temporario
from .core.models import CARGO_UNICO, Caderno, GabaritoItem, Relatorio
from .core.normalize import normalizar, slug

VERSAO_EXTRATOR = "v3"      # caderno lido por versão anterior é relido na próxima coleta (ver busca.pendente)


@dataclass
class Politica:
    fases: tuple = ("objetiva",)
    todos_tipos: bool = False        # False: um tipo por cargo (os demais só embaralham)
    tipo: str | None = None          # força um tipo específico
    cargos: tuple = ()               # filtro por trecho do nome; vazio = todos
    gabarito: str = "definitivo"     # 'definitivo' (cai para preliminar, marcado) | 'preliminar'
    ano: int | None = None           # só cadernos aplicados neste ano (os sem data passam)
    anos: frozenset | None = None    # o mesmo para vários anos (busca por período)


@dataclass
class Resultado:
    cargo: str
    tipo: str | None
    relatorio: Relatorio | None = None
    erro: str | None = None

    @property
    def ok(self):
        return self.erro is None and self.relatorio is not None and self.relatorio.ok


def _ordem_tipo(t):
    return (0, int(t), "") if t and t.isdigit() else (1, 0, t or "")


def destino_pdf(pasta, url):
    """Caminho do PDF no cache local (o mesmo para qualquer execução)."""
    nome = re.sub(r"[^\w.\-]+", "_", unquote(urlparse(url).path.rsplit("/", 1)[-1]))[-70:]
    url = url.split("#")[0]     # "#provimento" distingue cadernos do MESMO PDF: baixa uma vez só
    return Path(pasta) / f"{hashlib.md5(url.encode()).hexdigest()[:8]}_{nome}"


def _baixar(cliente, doc, pasta):
    destino = destino_pdf(pasta, doc.url)
    return destino, cliente.baixar_pdf(doc.url, destino)


ROTULO_APLICACAO = {"reaplicacao": "Reaplicação"}
DIAS_ANTES = 20
ROTULO_COMUM = (None, "reaplicacao")    # as demais (bancas/fgv.separar_aplicacoes) nunca trocam gabarito entre si


def gabaritos_da_aplicacao(gabaritos, doc):
    """Gabaritos da mesma aplicação da prova (prova e reaplicação têm respostas diferentes). O publicado semanas antes do
    caderno é de outra prova (SEFAZ-AM: a de 2024 recebia respostas do gabarito de 2022)."""
    if doc.data:
        gabaritos = [g for g in gabaritos if not g.data or g.data >= doc.data - timedelta(days=DIAS_ANTES)] or gabaritos
    mesmos = [g for g in gabaritos if g.aplicacao == doc.aplicacao]
    if mesmos or doc.aplicacao not in ROTULO_COMUM:
        return mesmos       # aplicação separada pela data: sem gabarito próprio é melhor que com o de outra prova
    return [g for g in gabaritos if g.aplicacao in ROTULO_COMUM]


LIMIAR_COBERTURA = 0.60     # abaixo disso a leitura do PDF perdeu texto (ver core/pdf.cobertura)


def _alertas_de_fidelidade(caminho, questoes):
    """Alerta genérico, valendo para qualquer banca: o PDF tem muito mais texto do que as questões."""
    from .core.pdf import cobertura
    try:
        c = cobertura(caminho, [" ".join([q.enunciado or "", q.texto_apoio or "", *q.alternativas.values()])
                                for q in questoes])
    except Exception:       # PDF sem leitor: o adapter já falha por conta própria
        return []
    if c is None:
        return ["PDF sem camada de texto (escaneado?): conferir a leitura"] if questoes else []
    if c < LIMIAR_COBERTURA:
        return [f"as questões cobrem só {c:.0%} das palavras do PDF (leitura perdeu ou embaralhou texto?)"]
    return []


def _descartar_se_nao_for_objetiva(lido, minimo=0.5):
    """Caderno em que menos da metade das questões tem alternativas não é de múltipla escolha
    (questões abertas, discursiva classificada como objetiva): importar geraria questões sem
    alternativas e sem gabarito. Fica com zero questões e um alerta, e o QA marca o caderno."""
    if not lido.questoes:
        return
    com_alternativas = sum(1 for q in lido.questoes if len(q.alternativas) >= 2)
    if com_alternativas / len(lido.questoes) < minimo:
        lido.alertas.append(f"só {com_alternativas} de {len(lido.questoes)} itens têm alternativas: "
                            "caderno sem questões de múltipla escolha (discursivo?), nada importado")
        lido.questoes = []


REGEX_OUTRO_DOCUMENTO = re.compile(
    r"(?i)^\s*(resultado\s+(?:preliminar\s+|definitivo\s+|final\s+)?da\s+prova\s+objetiva)\b")
REGEX_CAPA_DISCURSIVA = re.compile(r"(?im)^\s*prova\s+(?:escrita\s+)?discursiva\b[^\n]{0,30}$")


def outro_documento(caminho):
    """O que é o PDF, quando não é prova objetiva: lista de resultados (cpnu2: 6 mil páginas de inscritos) ou caderno só
    discursivo publicado entre as objetivas. None na dúvida: caderno vazio continua aparecendo no diagnóstico."""
    import pymupdf
    try:
        with pymupdf.open(str(caminho)) as d:
            capa = d[0].get_text()
    except Exception:
        return None
    if REGEX_OUTRO_DOCUMENTO.match(capa) and re.search(r"(?i)inscri[çc][ãa]o", capa):
        return "lista de resultados"
    if REGEX_CAPA_DISCURSIVA.search(capa) and not re.search(r"(?i)objetiv|m[úu]ltipla", capa):
        return "prova discursiva"
    return None


def ler(adapter, doc, caminho, saida):
    """(CadernoLido, alertas de fidelidade) de um caderno."""
    lido = adapter.ler_caderno(doc, caminho, saida)
    _descartar_se_nao_for_objetiva(lido)
    return lido, [] if lido.texto_extra else _alertas_de_fidelidade(caminho, lido.questoes)


def pasta_do_concurso(data_dir, adapter, ref):
    return Path(data_dir) / "raw" / adapter.id / ref.slug


def pasta_do_caderno(pasta, cargo, fase, doc):
    """Nome cortado leva um código do cargo: "Consultor Legislativo Área I", "Área II"... ficavam todos na mesma pasta, e as
    figuras de um caderno podiam cair por cima das do outro."""
    nome = slug(cargo)
    if len(slug(cargo, None)) > len(nome):
        nome += "_" + hashlib.sha256(cargo.encode()).hexdigest()[:8]
    return pasta / "cadernos" / f"{nome}_{fase}_t{doc.caderno_tipo or 'x'}"


def lotes_de_cadernos(candidatos, politica):
    return [[c] for c in candidatos] if politica.todos_tipos else [candidatos]


def adiantar(adiantador, adapter, ref, docs, data_dir, politica, com_leitura):
    """Põe para baixar (e, com `com_leitura`, para ler) o que `coletar` vai pedir deste concurso com certeza: o 1º
    caderno de cada cargo e os gabaritos dele. O resto (outro tipo, comunicados) continua sob demanda."""
    pasta = pasta_do_concurso(data_dir, adapter, ref)
    gabaritos = [d for d in docs if d.tipo_doc in ("gabarito_def", "gabarito_prelim")]
    for (cargo, fase), candidatos in selecionar(docs, politica).items():
        for doc, *_ in lotes_de_cadernos(candidatos, politica):
            adiantador.baixar(doc, pasta / "pdfs")
            if com_leitura:
                adiantador.ler_depois(adapter, doc, pasta / "pdfs", pasta_do_caderno(pasta, cargo, fase, doc))
            for grupo in adapter.gabaritos_do_caderno(doc, gabaritos_da_aplicacao(gabaritos, doc)):
                for g in grupo:
                    adiantador.baixar(g, pasta / "pdfs")


def _situacao(g):
    return "definitivo" if g.tipo_doc == "gabarito_def" else "preliminar"


def gabarito_compativel(gab, questoes):
    """O gabarito é deste caderno? Mesmos números e toda letra existe nas alternativas.

    Uma página pode reunir várias provas do mesmo cargo/tipo (ex.: prova e curso de formação),
    e só o cargo+tipo não distingue."""
    if {q.numero for q in questoes} != set(gab):
        return False
    # tolera uns poucos erros de extração (alternativa perdida); prova errada erra em ~20%+
    erradas = sum(1 for q in questoes
                  if gab[q.numero].letra is not None and gab[q.numero].letra not in q.alternativas)
    return erradas <= len(questoes) * 0.05


ORDEM_CONFIANCA = {"alta": 2, "media": 1, "baixa": 0}
MINIMO_CONHECIDAS = 8       # questões com resposta já conhecida (de outros cargos) para o veto valer
CONCORDANCIA_MINIMA = 0.5   # gabarito de outro cargo concorda ~20-25% por acaso; o certo, ~100%
FAIXA_NOTA = 0.1            # notas tão próximas são o mesmo cargo com outra grafia


def concordancia(respostas, questoes, conhecidas):
    """(iguais, comparadas): nas questões deste caderno cuja resposta certa já é conhecida (de cadernos de
    outros cargos com gabarito definitivo), quantas o gabarito candidato acerta. É a "impressão digital"
    do gabarito: um gabarito de outro cargo ou de outra prova concorda só por acaso."""
    iguais = comparadas = 0
    for q in questoes:
        certo, item = conhecidas.get(q.numero), respostas.get(q.numero)
        if certo is None or item is None or not item.letra or item.letra not in q.alternativas:
            continue
        comparadas += 1
        iguais += normalizar(q.alternativas[item.letra]) == certo
    return iguais, comparadas


def _discordam(a, b):
    """As duas listas de respostas são de provas diferentes? (Uma retificação muda poucas letras.)"""
    comuns = [n for n in a if n in b and a[n].letra and b[n].letra]
    return len(comuns) >= 10 and sum(a[n].letra == b[n].letra for n in comuns) < 0.7 * len(comuns)


def _rival(escolha, opcoes):
    """URL de outro gabarito tão bom quanto o escolhido (mesma situação, confiança e nota) mas com respostas diferentes: nada
    no título separa os dois (outro turno, outra aplicação) e um deles é de outra prova. None se não há, ou se as respostas
    já conhecidas confirmam o escolhido. Uma retificação muda poucas letras e não conta."""
    respostas, situacao, _, v = escolha
    if any(o[3][3] is v and o[2][2] >= 0.9 for o in opcoes):
        return None
    for *_, (outras, sit, url, w) in opcoes:
        if w is not v and (sit, w.confianca) == (situacao, v.confianca) and abs((w.nota or 0) - v.nota) < 0.02 \
                and _discordam(respostas, outras):
            return url
    return None


def escolher_gabarito(adapter, doc, questoes, gabaritos, pdf_gabarito, falhas=None, log=print, conhecidas=None):
    """((respostas, situação, url, vínculo), alertas) do melhor gabarito do caderno entre TODOS os PDFs da
    aplicação (nunca o primeiro que serve: o PDF dos médicos tem "Radioterapia" e o certo para o caderno de
    Físicos era o da área assistencial). Vence, nesta ordem: compatível com as questões, nota do cargo,
    vínculo mais seguro, definitivo e, no empate, quem concorda com as respostas já conhecidas. Seção que
    contradiz a capa nunca é usada; discordar das respostas conhecidas vira alerta (para revisar)."""
    falhas = set() if falhas is None else falhas
    conhecidas = conhecidas or {}
    opcoes, recusas = [], []
    grupos = (adapter.gabaritos_do_caderno(doc, gabaritos) if hasattr(adapter, "gabaritos_do_caderno")
              else [[g] for g in gabaritos])
    for grupo in grupos:
        g = grupo[0]
        try:
            v = adapter.vincular_gabarito(doc, doc.cargo or CARGO_UNICO, [(x, pdf_gabarito(x)) for x in grupo])
        except Exception as exc:    # link morto/PDF ilegível: tenta o próximo gabarito
            if disco.motivo(exc):
                raise
            if g.url not in falhas:
                falhas.add(g.url)
                log(f"  [aviso  ] gabarito indisponível ({type(exc).__name__}): {g.url}")
            continue
        if v is None:
            continue
        if not v.respostas:
            recusas.append((g, v))
            continue
        iguais, comparadas = concordancia(v.respostas, questoes, conhecidas)
        taxa = iguais / comparadas if comparadas else None
        if comparadas >= MINIMO_CONHECIDAS and taxa < CONCORDANCIA_MINIMA:
            # só aviso: as respostas guardadas podem ter vindo de um vínculo errado antigo (MPRJ: o Técnico tinha
            # as do Analista), e vetar por elas perpetuaria o erro. A nota do cargo manda; isto só desempata.
            v.motivo = (f"a seção '{v.rotulo}' acerta só {iguais} de {comparadas} questões cuja resposta já estava "
                        "no banco por outros cargos")
        compativel = gabarito_compativel(v.respostas, questoes)
        chave = (ORDEM_CONFIANCA[v.confianca], g.tipo_doc == "gabarito_def", taxa if taxa is not None else 0.5,
                 v.nota or 0)
        v.urls = [x.url for x in grupo]
        opcoes.append((compativel, v.nota or 0, chave, (v.respostas, _situacao(g), g.url, v)))
    alertas = []
    if opcoes:
        # notas a menos de 0,1 da melhor são o mesmo cargo escrito de outro jeito ("ACUPUNTURA" no preliminar,
        # "Grupo - Acupuntura" no definitivo): entre elas decide confiança, definitivo e concordância
        compativeis = [o for o in opcoes if o[0]] or opcoes
        melhor_nota = max(o[1] for o in compativeis)
        topo = max(compativeis, key=lambda o: (o[1], o[2]))
        # ...desde que as respostas também sejam as mesmas (ou já confirmadas): nota perto com respostas bem diferentes é
        # outro cargo, e a nota maior manda
        *_, escolha = max((o for o in compativeis if o[1] >= melhor_nota - FAIXA_NOTA and (
            o[1] >= melhor_nota - 0.02 or o[2][2] >= 0.9 or not _discordam(o[3][0], topo[3][0]))), key=lambda o: o[2])
        v = escolha[3]
        if v.motivo:
            alertas.append(f"gabarito: {v.motivo}")
        elif v.confianca == "baixa" and v.n_cargos > 1:
            alertas.append(f"gabarito: seção '{v.rotulo}' escolhida com nota baixa ({v.nota})")
        elif v.nota and (rival := _rival(escolha, compativeis)):
            alertas.append(f"gabarito: outro PDF serve igualmente a este cargo com respostas diferentes ({rival.rsplit('/', 1)[-1]})")
        return escolha, alertas
    for g, v in sorted(recusas, key=lambda r: not r[1].conflito)[:1]:
        alertas.append(f"gabarito: {v.motivo} ({g.url.rsplit('/', 1)[-1]})")
    return ({}, None, None, None), alertas


PROMOVER_MINIMO = 0.85      # o definitivo muda poucas respostas; o de outro cargo concorda em ~20% (até ~55% com parte comum)
PROMOVER_VANTAGEM = 0.10


def promover_definitivo(adapter, doc, gab, vinculo, gabaritos, baixar):
    """A escolha caiu no gabarito preliminar, mas a página tem o definitivo com o cargo escrito de outro jeito ("Prova 1"
    em vez de "Manhã", "Contador" em vez do nome do exame). A seção do definitivo que repete quase todas as respostas do
    preliminar só pode ser a do mesmo caderno. Devolve (respostas, url, título) ou None."""
    if not gab or not vinculo or vinculo.confianca == "baixa" or len(gab) < 20:
        return None
    notas = []
    for g in gabaritos:
        if g.tipo_doc != "gabarito_def":
            continue
        try:
            secoes = adapter.secoes_de_gabarito(doc, [(g, baixar(g))])
        except Exception:
            continue
        for rotulo, respostas in secoes:
            if set(respostas) != set(gab):
                continue
            pares = [(respostas[n].letra, gab[n].letra) for n in gab if respostas[n].letra and gab[n].letra]
            if len(pares) >= 0.8 * len(gab):
                notas.append((sum(a == b for a, b in pares) / len(pares), respostas, g.url, rotulo))
    alvo = set(normalizar(doc.cargo or "").split())      # cargos com a mesma prova: fica o título mais parecido
    notas.sort(key=lambda x: (-x[0], -len(alvo & set(normalizar(x[3] or "").split()))))
    if not notas or notas[0][0] < PROMOVER_MINIMO:
        return None
    marcas = {n: i.letra for n, i in notas[0][1].items()}
    rival = next((x for x in notas[1:] if {n: i.letra for n, i in x[1].items()} != marcas), None)
    if rival and notas[0][0] - rival[0] < PROMOVER_VANTAGEM:
        return None
    novas = {}
    for n, item in notas[0][1].items():         # com os dois em mãos, dá para dizer o que mudou nos recursos
        antes = gab[n].letra
        mudou = item.letra and antes and item.letra != antes
        novas[n] = GabaritoItem(item.letra, "alterada" if mudou else item.status, antes if antes != item.letra else None)
    return novas, notas[0][2], notas[0][3]


def aplicar_atos(adapter, doc, docs, gab, situacao, baixar):
    """Anulações publicadas fora do gabarito (ver BancaAdapter.atos_posteriores). (respostas, situação, alertas)."""
    if not gab:
        return gab, situacao, []
    atos = adapter.atos_posteriores(doc, docs, baixar)
    faltam = sorted(n for n in atos.anuladas if n not in gab)
    alertas = atos.alertas + ([f"gabarito: questões anuladas {faltam} não estão no gabarito"] if faltam else [])
    gab = dict(gab)
    for n in atos.anuladas - set(faltam):
        if gab[n].status != "anulada":
            gab[n] = GabaritoItem(None, "anulada", gab[n].letra)
    if atos.definitivo and not alertas:
        situacao = "definitivo"
    return gab, situacao, alertas


def cargo_oficial(vinculo, cargo):
    """Nome do cargo como a banca escreve no gabarito ("Analista Judiciário - Assistente Social") quando
    o vínculo é seguro; o nome da página é às vezes o slug do arquivo ("analista-judiciario-...-ns-a02")."""
    if not (vinculo and vinculo.respostas and vinculo.rotulo) or vinculo.confianca == "baixa":
        return None
    if re.fullmatch(r"[a-z0-9\-]+", cargo or ""):
        return vinculo.rotulo       # nome da página é o slug do arquivo: qualquer título seguro é melhor
    if set(normalizar(vinculo.rotulo).split()) < set(normalizar(cargo or "").split()):
        return None     # seção comum a várias especialidades: o nome da página é mais específico
    # gabarito de um cargo só: o título pode ser o nome do exame ("CFC - Exame de Suficiência")
    return vinculo.rotulo if vinculo.confianca == "alta" and vinculo.n_cargos > 1 else None


def selecionar(docs, politica):
    """{(cargo, fase): cadernos candidatos} já na ordem de tentativa."""
    grupos = {}
    for d in docs:
        if d.tipo_doc != "prova_objetiva" or d.fase not in politica.fases:
            continue
        if politica.ano and d.data and d.data.year != politica.ano:
            continue
        if politica.anos and d.data and d.data.year not in politica.anos:
            continue
        cargo = d.cargo or CARGO_UNICO
        if politica.cargos and not any(normalizar(c) in normalizar(cargo) for c in politica.cargos):
            continue
        if d.aplicacao:     # 2ª aplicação do mesmo cargo/tipo: caderno próprio, não funde com a 1ª
            cargo = f"{cargo} ({ROTULO_APLICACAO.get(d.aplicacao, d.aplicacao)})"
        grupos.setdefault((cargo, d.fase), []).append(d)
    for chave, lista in grupos.items():
        lista.sort(key=lambda d: _ordem_tipo(d.caderno_tipo))
        if politica.tipo:
            grupos[chave] = [d for d in lista if d.caderno_tipo == politica.tipo]
    return {k: v for k, v in grupos.items() if v}


def coletar(adapter: BancaAdapter, slug_concurso: str, db: Banco, data_dir, politica=Politica(),
            cliente: Cliente | None = None, log=print, adiantador=None, docs=None) -> list[Resultado]:
    """`adiantador` (provas/adiantar.py) já tem PDFs e leituras prontos; `docs`, a lista de documentos já aberta."""
    cliente = cliente or Cliente()
    ref = adapter.obter_concurso(cliente, slug_concurso)
    concurso = adapter.montar_concurso(ref)
    db.upsert_banca(adapter.id, adapter.nome)
    db.upsert_concurso(concurso)
    pasta = pasta_do_concurso(data_dir, adapter, ref)
    (pasta / "pdfs").mkdir(parents=True, exist_ok=True)

    if docs is None:
        docs = adapter.listar_documentos(cliente, ref)
    grupos = selecionar(docs, politica)
    log(f"{ref.nome}: {len(docs)} documentos, {len(grupos)} cargo(s)/fase(s) a coletar")

    ordem_gab = ["gabarito_def", "gabarito_prelim"]
    if politica.gabarito == "preliminar":
        ordem_gab.reverse()
    gabaritos = [d for t in ordem_gab for d in docs if d.tipo_doc == t]
    gab_pdf, gab_falhas = {}, set()

    def baixar(doc):
        if adiantador:
            return adiantador.esperar(adiantador.baixar(doc, pasta / "pdfs"))
        return _baixar(cliente, doc, pasta / "pdfs")

    def pdf_gabarito(g):
        if g.url not in gab_pdf:
            gab_pdf[g.url] = baixar(g)[0]
        return gab_pdf[g.url]

    resultados, anos = [], set()
    for (cargo, fase), candidatos in grupos.items():
        try:
            for lote in lotes_de_cadernos(candidatos, politica):
                escolhido = None
                for doc in lote:
                    caminho, sha = baixar(doc)
                    saida = pasta_do_caderno(pasta, cargo, fase, doc)
                    saida.mkdir(parents=True, exist_ok=True)
                    lido, fidelidade = (adiantador.ler if adiantador else ler)(adapter, doc, caminho, saida)
                    completo = len(lido.questoes) > 0 and (
                        lido.n_esperado is None or len(lido.questoes) == lido.n_esperado)
                    if escolhido is None or completo or len(lido.questoes) > len(escolhido[2].questoes):
                        escolhido = (doc, sha, lido, saida.name, fidelidade)
                    if completo:
                        break
                doc, sha, lido, nome_pasta, fidelidade = escolhido
                outro = None if lido.questoes else outro_documento(baixar(doc)[0])
                if outro:
                    db.tirar_vazio(concurso.id, doc.url)
                    log(f"  [fora   ] {cargo}: o PDF é {outro}, não prova objetiva")
                    continue
                rel_img = f"{adapter.id}/{ref.slug}/cadernos/{nome_pasta}/imagens"
                for q in lido.questoes:
                    q.imagens = [f"{rel_img}/{n}" for n in q.imagens]

                escolha, alertas_gab = escolher_gabarito(
                    adapter, doc, lido.questoes, gabaritos_da_aplicacao(gabaritos, doc), pdf_gabarito,
                    gab_falhas, log, db.respostas_conhecidas(lido.questoes, doc.url))
                gab, situacao, url_gab, vinculo = escolha
                nome_oficial, origem = cargo_oficial(vinculo, cargo), None
                if situacao == "preliminar" and politica.gabarito == "definitivo":
                    achado = promover_definitivo(adapter, doc, gab, vinculo, gabaritos_da_aplicacao(gabaritos, doc),
                                                 pdf_gabarito)
                    if achado:
                        gab, url_gab, vinculo.rotulo = achado[0], achado[1], achado[2] or vinculo.rotulo
                        situacao, origem, vinculo.urls = "definitivo", "preliminar", [url_gab]
                gab, situacao, alertas_atos = aplicar_atos(adapter, doc, docs, gab, situacao, pdf_gabarito)
                alertas_gab += alertas_atos
                data = lido.data or doc.data
                if data:
                    anos.add(data.year)
                caderno = Caderno(
                    concurso_id=concurso.id, url_prova=doc.url, pdf_sha256=sha, cargo=cargo,
                    nivel=lido.nivel or doc.nivel, fase=fase, tipo=doc.caderno_tipo,
                    data_aplicacao=data, n_questoes_esperado=lido.n_esperado,
                    url_gabarito=url_gab, gabarito_situacao=situacao,
                    extrator_versao=f"{VERSAO_EXTRATOR}-{adapter.id}",
                    gabarito_secao=vinculo.rotulo if vinculo else None,
                    gabarito_nota=vinculo.nota if vinculo else None,
                    gabarito_vinculo=vinculo.confianca if vinculo and vinculo.respostas else None,
                    gabarito_urls=vinculo.urls if vinculo else [], gabarito_origem=origem,
                    cargo_oficial=nome_oficial, capa=doc.capa)
                rel = db.importar_caderno(caderno, lido.questoes, gab,
                                          [*lido.alertas, *alertas_gab, *fidelidade])
                resultados.append(Resultado(cargo, doc.caderno_tipo, rel))
                alerta = f" | {len(rel.alertas)} alerta(s): {rel.alertas[0]}" if rel.alertas else ""
                secao = (f" [seção '{vinculo.rotulo[:50]}', {vinculo.confianca}]"
                         if vinculo and vinculo.respostas and vinculo.rotulo else "")
                log(f"  [{rel.status:7}] {cargo} tipo {doc.caderno_tipo}: {rel.lidas} questões "
                    f"({rel.novas} novas, {rel.reaproveitadas} já existiam, {rel.fundidas} por similaridade), "
                    f"gabarito {situacao or 'AUSENTE'}{secao}{alerta}")
            db.anotar_coleta(concurso.id, cargo, fase, "ok")
        except Exception as exc:    # um cargo ruim não derruba o concurso inteiro
            if disco.motivo(exc):
                raise
            depois = temporario(exc)
            db.anotar_coleta(concurso.id, cargo, fase, "arquivo" if isinstance(exc, ArquivoForaDoAr) else
                             "temporaria" if depois else "definitiva")
            resultados.append(Resultado(cargo, None, erro=f"{type(exc).__name__}: {exc}"))
            log(f"  [{'depois ' if depois else 'erro   '}] {cargo}: "
                + (f"{exc} (a próxima coleta tenta de novo)" if depois else f"{type(exc).__name__}: {exc}"))

    db.tirar_renomeados(concurso.id, {d.url for d in docs if d.tipo_doc == "prova_objetiva"},
                        {c for c, _ in selecionar(docs, Politica(anos=politica.anos))}, [r.relatorio.caderno_id for r in resultados if r.relatorio])
    if anos and concurso.ano is None:
        concurso.ano = min(anos)
        db.upsert_concurso(concurso)

    db.completar_metadados(concurso.id)     # ano/nível que faltam, pela capa das provas

    for v in db.verificar_cruzado(concurso.id):
        div = f", divergências {v['divergentes']}" if v["divergentes"] else ""
        log(f"  [cruzada] {v['cargo']}: tipos {v['tipos']} -> {v['comuns']} questões em comum{div}")
    db.limpar_orfas()       # leituras antigas que esta coleta substituiu
    for r in resultados:    # a verificação pode ter curado (ou acusado) cadernos
        if r.relatorio:
            linha = db.con.execute("SELECT qa_status, qa_alertas FROM caderno WHERE id=?",
                                   (r.relatorio.caderno_id,)).fetchone()
            r.relatorio.status = linha["qa_status"]
            r.relatorio.alertas = json.loads(linha["qa_alertas"])
    return resultados
