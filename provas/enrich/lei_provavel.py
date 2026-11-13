"""Lei provável das questões que não citam lei nenhuma, pelas questões parecidas que citam (kNN).

São ~6 mil questões jurídicas sem lei citada. Sem a lei, elas ficavam fora do mapa ("quais leis mais caem") e
fora da busca de artigo, que precisa saber em que lei procurar. Cada questão que cita UMA lei (no enunciado, no
texto de apoio ou na alternativa certa) é um exemplo rotulado. Uma questão sem lei recebe a lei dos vizinhos mais
parecidos (enrich/vizinhos.Base: TF-IDF de palavras e pares, cosseno, com as citações apagadas).

`ok` só com medição. A cada execução, `calibrar` deixa cada exemplo de fora, com o nome da lei apagado, e o prevê
pelos outros. Escolhe o menor limiar de VOTOS (soma das similaridades dos vizinhos com a lei) com precisão >= 90%,
limite inferior de Wilson >= 87% e pelo menos 30 casos. Medido em 2026-11-08 com 6.503 exemplos (todas as leis,
inclusive as sem texto): votos >= 0,5 dá 91,1% em 1.905; votos >= 0,8 dá 95,6% em 789.

Segunda regra, `disciplina` (2026-11-11): a lei dos vizinhos é também a lei mais comum da disciplina da questão
(Processo Civil -> CPC), com essa lei sendo pelo menos metade das questões rotuladas da disciplina. São duas pistas
independentes. Sozinha, a disciplina acerta só 74-84%, mas junto com os vizinhos o limiar de votos pode ser bem menor.
A calibração usa só os casos que a regra de votos ainda não cobre, então a soma das duas regras também fica medida.

A lei `ok` entra no mapa por lei (mapa.questao_lei, fonte `inferida`) e na busca do artigo (enrich/alinhamento:
o BM25 e a transcrição procuram nessa lei, sempre como sugestão `revisar`, salvo a transcrição longa).
"""
import sqlite3
from collections import Counter, defaultdict
from datetime import date

from .vizinhos import MIN_CASOS, MIN_SUGERIR, Base, _escolher, termos

VERSAO = 1
EXCLUIR = ("sv:", "sumula")       # súmula não é lei: não vira rótulo de "lei da questão"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_norma_inferida (
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  norma_id TEXT NOT NULL,
  similaridade REAL NOT NULL, votos REAL NOT NULL,
  vizinho_id TEXT NOT NULL,           -- a questão rotulada mais parecida com essa lei
  status TEXT NOT NULL CHECK (status IN ('ok','revisar')),
  versao INTEGER NOT NULL,
  regra TEXT                          -- votos | disciplina | NULL (sugestão)
);
CREATE TABLE IF NOT EXISTS calibracao_lei_provavel (
  regra TEXT PRIMARY KEY, limiar REAL,  -- NULL: não atingiu a meta, nada vira `ok`
  casos INTEGER, acertos INTEGER, precisao REAL, wilson REAL, exemplos INTEGER, medido_em TEXT
);
"""


def _rotulos(con):
    """Questões que citam exatamente uma lei onde ela é o assunto (o caso sem ambiguidade)."""
    por_q = defaultdict(set)
    for q, n in con.execute("""SELECT p.questao_id, p.norma_id FROM questao_norma_papel p
                               WHERE p.papel IN ('enunciado', 'apoio', 'correta') AND NOT EXISTS (SELECT 1 FROM
                               questao_norma_contexto c WHERE c.questao_id = p.questao_id AND c.norma_id = p.norma_id)"""):
        if not n.startswith(EXCLUIR):     # (lei citada só como contexto do caso não é o assunto: interpretacao.py)
            por_q[q].add(n)
    return {q: {(next(iter(ns)), "")} for q, ns in por_q.items() if len(ns) == 1}


GRADE_VOTOS = [round(0.3 + 0.05 * i, 2) for i in range(25)]     # 0,30 ... 1,50
GRADE_DISCIPLINA = [round(0.1 + 0.05 * i, 2) for i in range(9)]  # 0,10 ... 0,50
FRACAO_DISCIPLINA = 0.5        # a lei tem de ser ao menos metade das rotuladas da disciplina


class Disciplinas:
    """Lei mais comum de cada disciplina entre as questões rotuladas (sem contar a própria, na calibração)."""

    def __init__(self, con, rotulos):
        self.de = {q: d for q, d in con.execute("SELECT questao_id, disciplina_id FROM questao_disciplina")}
        self.conta = defaultdict(Counter)
        for q, labs in rotulos.items():
            if q in self.de:
                for lab in labs:
                    self.conta[self.de[q]][lab] += 1

    def lei(self, q, tirar=()):
        """(rótulo da lei dominante, fração) ou (None, 0)."""
        c = self.conta.get(self.de.get(q))
        if not c:
            return None, 0.0
        c = c.copy()
        for lab in tirar:
            c[lab] -= 1
        total = sum(v for v in c.values() if v > 0)
        if not total:
            return None, 0.0
        lab, n = c.most_common(1)[0]
        return lab, n / total


def concorda_disciplina(disc, q, rotulo, tirar=()):
    lab, frac = disc.lei(q, tirar)
    return lab == rotulo and frac >= FRACAO_DISCIPLINA


def calibrar(base, disc=None):
    """A confiança é a soma das similaridades dos vizinhos (entre os K) que têm a lei: vários vizinhos
    concordando valem mais que um só muito parecido. Medido 2026-11-08 (6.503 exemplos): votos >= 0,5 dá 91,1%
    em 1.905; a similaridade do melhor vizinho >= 0,35 dava 90,9% em só 618.
    Devolve {'votos': medição, 'disciplina': medição}; a de disciplina é só dos casos que a de votos não cobre."""
    casos = []          # (votos, disciplina concorda, acertou)
    for q, vet in base.vetores.items():
        p = base.prever(vet, excluir=q)
        if p and p[1] >= MIN_SUGERIR / 2:
            conc = bool(disc) and concorda_disciplina(disc, q, p[0], tirar=base.rotulos[q])
            casos.append((p[2], conc, p[0] in base.rotulos[q]))
    votos = _escolher(casos, lambda c: True, GRADE_VOTOS)
    lim = votos["limiar"] if votos["limiar"] is not None else float("inf")
    resto = [c for c in casos if c[0] < lim]
    return {"votos": votos, "disciplina": _escolher(resto, lambda c: c[1], GRADE_DISCIPLINA)}


def executar(caminho_db, log=print):
    con = sqlite3.connect(str(caminho_db))
    con.execute("PRAGMA foreign_keys = ON")
    from .mapa import _garantir_etapas
    _garantir_etapas(con)
    if "regra" not in {r[1] for r in con.execute("PRAGMA table_info(questao_norma_inferida)")}:
        con.execute("ALTER TABLE questao_norma_inferida ADD COLUMN regra TEXT")     # tabela de antes da regra 2
    rotulos = _rotulos(con)
    if len(rotulos) < MIN_CASOS:
        con.execute("DELETE FROM questao_norma_inferida")
        con.commit()
        con.close()
        return {"exemplos": len(rotulos), "sem_base": 1}
    textos = {}
    alts = defaultdict(dict)
    for q, o, t in con.execute("SELECT questao_id, ordem, texto FROM alternativa"):
        alts[q][o] = t
    for q, e, c in con.execute("SELECT id, enunciado, alt_correta_ordem FROM questao"):
        textos[q] = f"{e} {alts[q].get(c, '') if c is not None else ''}"
    base = Base(textos, rotulos)
    disc = Disciplinas(con, rotulos)
    regras = calibrar(base, disc)
    con.execute("DELETE FROM calibracao_lei_provavel")
    for nome, m in regras.items():
        con.execute("INSERT INTO calibracao_lei_provavel VALUES (?,?,?,?,?,?,?,?)",
                    (nome, m["limiar"], m["casos"], m["acertos"], m["precisao"], m["wilson"], base.n,
                     date.today().isoformat()))
        log(f"  lei provável, regra {nome:10}: votos >= {m['limiar']}  precisão {m['precisao']} em {m['casos']}"
            f" (Wilson {m['wilson']}), {base.n} exemplos")
    lim_votos, lim_disc = regras["votos"]["limiar"], regras["disciplina"]["limiar"]
    com_lei = {r[0] for r in con.execute("""SELECT DISTINCT questao_id FROM questao_norma_papel
                                            WHERE papel IN ('enunciado', 'apoio', 'correta')""")}
    candidatas = {r[0] for r in con.execute("SELECT questao_id FROM questao_juridica WHERE nivel != 'nao'")} - com_lei
    linhas, contagem = [], Counter()
    for q in candidatas:
        if q not in textos:
            continue
        p = base.prever(base.pesar(termos(textos[q])))
        if not p or p[1] < MIN_SUGERIR / 2:
            continue
        (norma, _), sim, votos, viz = p
        regra = None
        if lim_votos is not None and votos >= lim_votos:
            regra = "votos"
        elif lim_disc is not None and votos >= lim_disc and concorda_disciplina(disc, q, (norma, "")):
            regra = "disciplina"
        status = "ok" if regra else "revisar"
        linhas.append((q, norma, round(sim, 3), round(votos, 3), viz, status, VERSAO, regra))
        contagem[f"ok_{regra}" if regra else "revisar"] += 1
    with con:
        con.execute("DELETE FROM questao_norma_inferida")
        con.executemany("INSERT INTO questao_norma_inferida VALUES (?,?,?,?,?,?,?,?)", linhas)
    con.close()
    return {"exemplos": base.n, **dict(contagem)}


def normas_inferidas(con):
    """{questão: {norma}} com a lei provável `ok` (para a busca do artigo)."""
    try:
        return {q: {n} for q, n in con.execute(
            "SELECT questao_id, norma_id FROM questao_norma_inferida WHERE status = 'ok'")}
    except sqlite3.OperationalError:        # banco de antes desta etapa
        return {}
