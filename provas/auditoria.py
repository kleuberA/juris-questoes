"""Auditoria dos dados já gravados: rode logo após a primeira coleta de uma fonte nova.

    python -m provas auditar

Conta, por banca, os defeitos que já apareceram na prática (texto cortado ou embaralhado, rodapé
vazando para dentro da questão, alternativa engolindo a questão seguinte, símbolos perdidos,
ligaduras, cadernos vazios ou escaneados). Um defeito só é aceitável se estiver marcado `revisar`:
a coluna "no export" mostra quantos chegam ao export padrão sem marca, e o certo é zero.
"""
import re
import sqlite3
from collections import defaultdict

from .core.models import alternativas_validas

CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f�]")
CABECALHO = re.compile(r"(?i)(?:EXAME\s+D[EO]\s+ORDEM\s+UNIFICADO[^.?!]{0,40}?(?:TIPO|P[áa]gina)|\bTipo\s+\w+\s*[–-]\s*P[áa]gina\s+\d+|PROVA\s+APLICADA\s+EM|"
                       r"P[áa]gina\s+\d+\s+de\s+\d+)")
LIGADURA = re.compile(r"\b[a-zà-ÿ]{2,}[V�][a-zà-ÿ]{2,}\b")     # mesmo critério de core.pdf.reparar_ligaduras
LIMITE_ALTERNATIVA = 1500

# nome do defeito -> função(questão) -> bool
CHECAGENS = {
    "enunciado vazio/curto": lambda q: len((q["enunciado"] or "").strip()) < 15,
    "nº de alternativas fora de 4-5": lambda q: not alternativas_validas(q["alts"]),
    "alternativa vazia": lambda q: any(not v.strip() for v in q["alts"]),
    "alternativas repetidas": lambda q: len({v.strip().lower() for v in q["alts"]}) < len(q["alts"]),
    f"alternativa > {LIMITE_ALTERNATIVA} caracteres": lambda q: any(len(v) > LIMITE_ALTERNATIVA for v in q["alts"]),
    "caractere de controle / U+FFFD": lambda q: bool(CONTROLE.search(q["texto"])),
    "cabeçalho/rodapé dentro do texto": lambda q: bool(CABECALHO.search(q["texto"])),
    "ligadura perdida (V no meio da palavra)": lambda q: bool(LIGADURA.search(q["texto"])),
    "gabarito válido sem letra": lambda q: q["status"] == "valido" and not q["letra"],
}


def auditar(caminho_db, log=print):
    """Devolve {defeito: {banca: (total, sem_marca)}} e imprime a tabela. `sem_marca` = defeitos em
    questão com qa 'ok' (chegariam ao export padrão sem aviso): o objetivo é zero."""
    con = sqlite3.connect(str(caminho_db))
    con.row_factory = sqlite3.Row
    alts = defaultdict(list)
    for r in con.execute("SELECT questao_id, texto FROM alternativa ORDER BY questao_id, ordem"):
        alts[r["questao_id"]].append(r["texto"])
    letras = {}
    for r in con.execute("SELECT questao_id, MIN(gabarito_status) st, MAX(letra) letra FROM aplicacao GROUP BY questao_id"):
        letras[r["questao_id"]] = (r["st"], r["letra"])
    bancas = {}
    for r in con.execute("""SELECT a.questao_id, c.banca_id FROM aplicacao a JOIN caderno k ON k.id = a.caderno_id
                            JOIN concurso c ON c.id = k.concurso_id"""):
        bancas.setdefault(r["questao_id"], r["banca_id"])
    resultado = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    totais = defaultdict(int)
    for r in con.execute("SELECT id, enunciado, texto_apoio, qa_status FROM questao"):
        b = bancas.get(r["id"])
        if b is None:
            continue
        totais[b] += 1
        a = alts.get(r["id"], [])
        st, letra = letras.get(r["id"], (None, None))
        q = {"enunciado": r["enunciado"], "alts": a, "status": st, "letra": letra,
             "texto": " ".join([r["enunciado"] or "", r["texto_apoio"] or "", *a])}
        for nome, falha in CHECAGENS.items():
            if falha(q):
                resultado[nome][b][0] += 1
                resultado[nome][b][1] += r["qa_status"] == "ok"
    # cadernos que não entraram de verdade
    vazios = con.execute("""SELECT c.banca_id, COUNT(*) FROM caderno k JOIN concurso c ON c.id = k.concurso_id
                            WHERE k.qa_status = 'falha' GROUP BY 1""").fetchall()
    con.close()
    log(f"Questões por banca: {dict(totais)}")
    log(f"{'defeito':44} {'banca':8} {'total':>6} {'no export':>10}")
    pior = 0
    for nome in CHECAGENS:
        for b, (n, solto) in sorted(resultado.get(nome, {}).items()):
            log(f"{nome:44} {b:8} {n:6} {solto:10}{'   <<< sem marca de revisão' if solto else ''}")
            pior += solto
    if not resultado:
        log("Nenhum defeito estrutural encontrado.")
    for b, n in vazios:
        log(f"ATENÇÃO: {n} caderno(s) de '{b}' com status 'falha' (nenhuma questão lida).")
    log("OK: todo defeito está marcado para revisão." if not pior else
        f"PROBLEMA: {pior} questão(ões) com defeito chegariam ao export padrão sem aviso.")
    return {n: dict(v) for n, v in resultado.items()}, pior
