"""Regressão de extração: relê os PDFs já baixados e compara com uma linha de base.

    python -m provas regressao                # mostra o que mudou desde a última linha de base
    python -m provas regressao --atualizar    # grava o estado atual como nova linha de base

Mexer num parser muda, sem querer, questões que já estavam certas. Esta é a rede de segurança:
para cada caderno do banco, reparseia o PDF em cache (sem rede) e guarda uma impressão digital
por questão (hash do conteúdo + gabarito lido). Diferença = alguém mudou a leitura; vale olhar
antes de aceitar. Nada aqui grava no banco de produção.
"""
import json
import tempfile
from pathlib import Path

from .bancas import adapter as obter_adapter
from .bancas.base import Documento
from .core.db import Banco
from .core.normalize import hash_questao
from .pipeline import destino_pdf

BASE_PADRAO = Path("tests") / "baseline" / "questoes.json"


def _documento(linha):
    return Documento("prova_objetiva", linha["url_prova"], linha["url_prova"], cargo=linha["cargo"],
                     caderno_tipo=linha["tipo"], fase=linha["fase"])


def impressoes(db: Banco, data_dir, log=print):
    """{chave_do_caderno: {numero: hash_da_questao}} lido dos PDFs em cache."""
    saida = {}
    linhas = db.con.execute(
        """SELECT k.id, k.concurso_id, k.url_prova, k.tipo, k.fase, c.nome AS cargo, co.banca_id, co.slug
           FROM caderno k JOIN cargo c ON c.id = k.cargo_id JOIN concurso co ON co.id = k.concurso_id
           ORDER BY k.id""").fetchall()
    adapters = {}
    for linha in linhas:
        banca = linha["banca_id"]
        adapters.setdefault(banca, obter_adapter(banca))
        pdf = destino_pdf(Path(data_dir) / "raw" / banca / linha["slug"] / "pdfs", linha["url_prova"])
        if not pdf.exists():
            continue
        chave = f"{linha['concurso_id']}|{linha['cargo']}|{linha['fase']}|{linha['tipo']}"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                lido = adapters[banca].ler_caderno(_documento(linha), pdf, Path(tmp))
        except Exception as exc:     # um PDF ilegível não derruba a regressão: vira diferença visível
            saida[chave] = {"erro": f"{type(exc).__name__}: {exc}"[:200]}
            continue
        saida[chave] = {str(q.numero): hash_questao(q.enunciado, q.alternativas, q.texto_apoio, q.imagens_sha)
                        for q in lido.questoes}
    log(f"{len(saida)} cadernos relidos")
    return saida


def comparar(antes, depois):
    """Lista de diferenças legíveis entre duas linhas de base."""
    difs = []
    for chave in sorted(set(antes) | set(depois)):
        a, d = antes.get(chave), depois.get(chave)
        if a is None:
            difs.append(f"{chave}: caderno novo ({len(d)} questões)")
        elif d is None:
            difs.append(f"{chave}: caderno sumiu da base")
        elif a != d:
            if "erro" in d:
                difs.append(f"{chave}: passou a falhar ao ler ({d['erro']})")
                continue
            mudou = sorted((n for n in set(a) & set(d) if a[n] != d[n]), key=int)
            faltam = sorted(set(a) - set(d), key=int)
            novas = sorted(set(d) - set(a), key=int)
            partes = []
            if mudou:
                partes.append(f"{len(mudou)} questões com texto diferente (nº {', '.join(mudou[:8])}{'...' if len(mudou) > 8 else ''})")
            if faltam:
                partes.append(f"{len(faltam)} deixaram de ser lidas (nº {', '.join(faltam[:8])})")
            if novas:
                partes.append(f"{len(novas)} passaram a ser lidas (nº {', '.join(novas[:8])})")
            difs.append(f"{chave}: " + "; ".join(partes))
    return difs


def executar(data_dir, base=BASE_PADRAO, atualizar=False, log=print):
    base = Path(base)
    db = Banco(Path(data_dir) / "provas.db")
    atual = impressoes(db, data_dir, log)
    if atualizar or not base.exists():
        base.parent.mkdir(parents=True, exist_ok=True)
        base.write_text(json.dumps(atual, ensure_ascii=False, sort_keys=True, indent=0), encoding="utf-8")
        log(f"linha de base gravada em {base} ({len(atual)} cadernos)")
        return []
    difs = comparar(json.loads(base.read_text(encoding="utf-8")), atual)
    if not difs:
        log("sem diferenças: a leitura é idêntica à linha de base")
    for d in difs:
        log("  " + d)
    if difs:
        log(f"{len(difs)} caderno(s) mudaram. Se a mudança é intencional: python -m provas regressao --atualizar")
    return difs
