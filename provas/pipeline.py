"""Orquestra: descobrir → classificar → baixar → ler → importar. Independe da banca."""
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse

from .bancas.base import BancaAdapter
from .core.db import Banco
from .core.http import Cliente
from .core.models import CARGO_UNICO, Caderno, Relatorio
from .core.normalize import normalizar, slug

VERSAO_EXTRATOR = "fase2"


@dataclass
class Politica:
    fases: tuple = ("objetiva",)
    todos_tipos: bool = False        # False: um tipo por cargo (os demais só embaralham)
    tipo: str | None = None          # força um tipo específico
    cargos: tuple = ()               # filtro por trecho do nome; vazio = todos
    gabarito: str = "definitivo"     # 'definitivo' (cai para preliminar, marcado) | 'preliminar'
    ano: int | None = None           # só cadernos aplicados neste ano (os sem data passam)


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
    return Path(pasta) / f"{hashlib.md5(url.encode()).hexdigest()[:8]}_{nome}"


def _baixar(cliente, doc, pasta):
    destino = destino_pdf(pasta, doc.url)
    return destino, cliente.baixar_pdf(doc.url, destino)


ROTULO_APLICACAO = {"reaplicacao": "Reaplicação"}


def gabaritos_da_aplicacao(gabaritos, doc):
    """Gabaritos da mesma aplicação da prova (prova e reaplicação têm respostas diferentes)."""
    mesmos = [g for g in gabaritos if g.aplicacao == doc.aplicacao]
    return mesmos or gabaritos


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


def escolher_gabarito(adapter, doc, questoes, gabaritos, pdf_gabarito, falhas=None, log=print):
    """((respostas, situação, url, vínculo), alertas) do melhor gabarito do caderno entre TODOS os da
    aplicação, em vez do primeiro que tiver uma seção do tipo: um PDF só com "Delegado" não serve ao
    Oficial Investigador só porque veio antes na página. Vence, nesta ordem: compatível com as
    questões, vínculo mais seguro, definitivo, nota. Seção que contradiz a capa nunca é usada."""
    falhas = set() if falhas is None else falhas
    opcoes, recusas = [], []
    for g in gabaritos:
        try:
            v = adapter.vincular_gabarito(doc, doc.cargo or CARGO_UNICO, [(g, pdf_gabarito(g))])
        except Exception as exc:    # link morto/PDF ilegível: tenta o próximo gabarito
            if g.url not in falhas:
                falhas.add(g.url)
                log(f"  [aviso  ] gabarito indisponível ({type(exc).__name__}): {g.url}")
            continue
        if v is None:
            continue
        if not v.respostas:
            recusas.append((g, v))
            continue
        compativel = gabarito_compativel(v.respostas, questoes)
        opcoes.append(((compativel, ORDEM_CONFIANCA[v.confianca], g.tipo_doc == "gabarito_def", v.nota or 0),
                       (v.respostas, _situacao(g), g.url, v)))
        if compativel and v.confianca == "alta" and g.tipo_doc == "gabarito_def":
            break           # não precisa abrir os outros PDFs
    alertas = []
    if opcoes:
        chave, escolha = max(opcoes, key=lambda o: o[0])
        v = escolha[3]
        if v.motivo:
            alertas.append(f"gabarito: {v.motivo}")
        elif v.confianca == "baixa" and v.n_cargos > 1:
            alertas.append(f"gabarito: seção '{v.rotulo}' escolhida com nota baixa ({v.nota})")
        return escolha, alertas
    for g, v in sorted(recusas, key=lambda r: not r[1].conflito)[:1]:
        alertas.append(f"gabarito: {v.motivo} ({g.url.rsplit('/', 1)[-1]})")
    return ({}, None, None, recusas[0][1] if recusas else None), alertas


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
            cliente: Cliente | None = None, log=print) -> list[Resultado]:
    cliente = cliente or Cliente()
    ref = adapter.obter_concurso(cliente, slug_concurso)
    concurso = adapter.montar_concurso(ref)
    db.upsert_banca(adapter.id, adapter.nome)
    db.upsert_concurso(concurso)
    pasta = Path(data_dir) / "raw" / adapter.id / ref.slug
    (pasta / "pdfs").mkdir(parents=True, exist_ok=True)

    docs = adapter.listar_documentos(cliente, ref)
    grupos = selecionar(docs, politica)
    log(f"{ref.nome}: {len(docs)} documentos, {len(grupos)} cargo(s)/fase(s) a coletar")

    ordem_gab = ["gabarito_def", "gabarito_prelim"]
    if politica.gabarito == "preliminar":
        ordem_gab.reverse()
    gabaritos = [d for t in ordem_gab for d in docs if d.tipo_doc == t]
    gab_pdf, gab_falhas = {}, set()

    def pdf_gabarito(g):
        if g.url not in gab_pdf:
            gab_pdf[g.url] = _baixar(cliente, g, pasta / "pdfs")[0]
        return gab_pdf[g.url]

    resultados, anos = [], set()
    for (cargo, fase), candidatos in grupos.items():
        try:
            lotes = [[c] for c in candidatos] if politica.todos_tipos else [candidatos]
            for lote in lotes:
                escolhido = None
                for doc in lote:
                    caminho, sha = _baixar(cliente, doc, pasta / "pdfs")
                    nome_pasta = f"{slug(cargo)}_{fase}_t{doc.caderno_tipo or 'x'}"
                    saida = pasta / "cadernos" / nome_pasta
                    saida.mkdir(parents=True, exist_ok=True)
                    lido = adapter.ler_caderno(doc, caminho, saida)
                    _descartar_se_nao_for_objetiva(lido)
                    completo = len(lido.questoes) > 0 and (
                        lido.n_esperado is None or len(lido.questoes) == lido.n_esperado)
                    if escolhido is None or completo or len(lido.questoes) > len(escolhido[2].questoes):
                        escolhido = (doc, sha, lido, nome_pasta, caminho)
                    if completo:
                        break
                doc, sha, lido, nome_pasta, caminho_pdf = escolhido
                rel_img = f"{adapter.id}/{ref.slug}/cadernos/{nome_pasta}/imagens"
                for q in lido.questoes:
                    q.imagens = [f"{rel_img}/{n}" for n in q.imagens]

                escolha, alertas_gab = escolher_gabarito(
                    adapter, doc, lido.questoes, gabaritos_da_aplicacao(gabaritos, doc), pdf_gabarito,
                    gab_falhas, log)
                gab, situacao, url_gab, vinculo = escolha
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
                    cargo_oficial=cargo_oficial(vinculo, cargo), capa=doc.capa)
                rel = db.importar_caderno(caderno, lido.questoes, gab,
                                          [*lido.alertas, *alertas_gab,
                                           *_alertas_de_fidelidade(caminho_pdf, lido.questoes)])
                resultados.append(Resultado(cargo, doc.caderno_tipo, rel))
                alerta = f" | {len(rel.alertas)} alerta(s): {rel.alertas[0]}" if rel.alertas else ""
                secao = (f" [seção '{vinculo.rotulo[:50]}', {vinculo.confianca}]"
                         if vinculo and vinculo.respostas and vinculo.rotulo else "")
                log(f"  [{rel.status:7}] {cargo} tipo {doc.caderno_tipo}: {rel.lidas} questões "
                    f"({rel.novas} novas, {rel.reaproveitadas} já existiam, {rel.fundidas} por similaridade), "
                    f"gabarito {situacao or 'AUSENTE'}{secao}{alerta}")
        except Exception as exc:    # um cargo ruim não derruba o concurso inteiro
            resultados.append(Resultado(cargo, None, erro=f"{type(exc).__name__}: {exc}"))
            log(f"  [erro   ] {cargo}: {type(exc).__name__}: {exc}")

    if anos and concurso.ano is None:
        concurso.ano = min(anos)
        db.upsert_concurso(concurso)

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
