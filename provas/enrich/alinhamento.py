"""Artigo provável de uma questão que cita a norma mas não o artigo (etapa 2 do detector de artigos).

Compara a questão com o texto das normas que ela cita (norma_dispositivo, ver enrich/leis.py):

  literal_enunciado  o enunciado transcreve um dispositivo (sequências de 3 palavras de conteúdo em comum).
                     Dá `ok` com transcrição longa: medido 46/47 certas (ARQUITETURA.md, seção 15).
  literal_correta    a alternativa correta transcreve um dispositivo. Sempre `revisar`: medido ~70% de acerto
                     (a alternativa certa costuma parafrasear um artigo vizinho do cobrado).
  bm25      ranking dos artigos das normas citadas pelo vocabulário (texto + rubrica + seção). Sempre
            `revisar`: é sugestão para quem revisa e candidato para as etapas seguintes (embeddings, reranking).

Avaliação (`avaliar`, comando `avaliar-artigos`): nas questões que CITAM o artigo, a citação é apagada do texto
e mede-se se o método a recupera. É a mesma ideia do teste de regressão: um número que qualquer mudança pode
conferir. Os limiares de `ok` vêm dessa medição (ver ARQUITETURA.md, seção 15).
"""
import math
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass

from .normas import REGEX_ARTIGO, mencoes_de_normas

VERSAO = 1
LIMIAR_LITERAL = 0.5           # sobreposição mínima (fração das trincas do lado menor) para `ok`
TRINCAS_OK = 6                 # e pelo menos tantas trincas em comum: com 3-4, frase comum casa por acaso
MIN_TRINCAS = 3                # mínimo para sugerir (revisar)
PESO_RUBRICA = 3               # o nome do artigo ("Roubo") vale por 3 ocorrências no BM25

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_artigo_inferido (
  questao_id TEXT NOT NULL REFERENCES questao(id) ON DELETE CASCADE,
  rank INTEGER NOT NULL,
  norma_id TEXT NOT NULL, artigo TEXT NOT NULL,
  metodo TEXT NOT NULL,               -- literal_enunciado | literal_correta | bm25
  score REAL NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('ok','revisar')),
  evidencia TEXT,                     -- trecho do dispositivo que casou (literal) ou rubrica (bm25)
  versao INTEGER NOT NULL,
  PRIMARY KEY (questao_id, rank)
);
"""

_VAZIAS = """a o e é de da do das dos em no na nos nas um uma uns umas que se ou por para com sem ao aos à às
pelo pela pelos pelas sua seu suas seus como mais mas não ser são ter tem foi será este esta esse essa isso
aquele aquela lhe lhes já quando onde qual quais sobre entre até também art artigo lei caput inciso parágrafo
único alínea assinale afirmativa afirmativas correta incorreta opção alternativa seguir acordo termos
considerando caso situação hipotética respeito analise""".split()


def _sem_acento(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


VAZIAS = {_sem_acento(w) for w in _VAZIAS}


def palavras(texto):
    """Palavras de conteúdo, sem acento, cortadas em 7 letras (radical grosseiro: 'falsificados' ~ 'falsifica')."""
    return [w[:7] for w in re.findall(r"[a-z]+", _sem_acento(texto or "")) if len(w) > 2 and w not in VAZIAS]


def trincas(ws):
    return {tuple(ws[i:i + 3]) for i in range(len(ws) - 2)}


def esconder_citacoes(texto):
    """Apaga "art. 5º" e os nomes de normas (para avaliar sem dar a resposta ao método)."""
    t = REGEX_ARTIGO.sub(" ", texto or "")
    for m in reversed(mencoes_de_normas(t)):
        t = t[:m.inicio] + " " + t[m.fim:]
    return t


@dataclass
class Sugestao:
    norma_id: str
    artigo: str
    metodo: str
    score: float
    evidencia: str | None = None
    trincas: int = 0

    @property
    def status(self):
        return ("ok" if self.metodo == "literal_enunciado" and self.score >= LIMIAR_LITERAL
                and self.trincas >= TRINCAS_OK else "revisar")


class Indice:
    """Texto das normas em memória: trincas por dispositivo (literal) e BM25 por artigo."""

    def __init__(self, con, normas=None, k1=1.2, b=0.75):
        filtro = f"WHERE norma_id IN ({','.join('?' * len(normas))})" if normas else ""
        self.unidades = defaultdict(list)                     # norma -> [(artigo, trincas, texto)]
        self.por_trinca = defaultdict(lambda: defaultdict(list))
        docs = defaultdict(lambda: defaultdict(list))          # norma -> artigo -> palavras
        self.rubrica = {}
        vistos = set()
        for nid, art, texto, rubrica, secao in con.execute(
                f"SELECT norma_id, artigo, texto, rubrica, secao FROM norma_dispositivo {filtro} "
                "ORDER BY norma_id, seq",
                list(normas or ())):
            ws = palavras(texto)
            k = len(self.unidades[nid])
            sh = trincas(ws)
            self.unidades[nid].append((art, sh, texto))
            for s in sh:
                self.por_trinca[nid][s].append(k)
            docs[nid][art] += ws
            if (nid, art) not in vistos:            # rubrica e seção entram uma vez por artigo
                vistos.add((nid, art))
                docs[nid][art] += palavras(rubrica) * PESO_RUBRICA + palavras(secao)
                if rubrica:
                    self.rubrica[(nid, art)] = rubrica
        self.bm25 = {}
        for nid, arts in docs.items():
            nomes = list(arts)
            tf = [Counter(arts[a]) for a in nomes]
            tam = [len(arts[a]) for a in nomes]
            media = sum(tam) / max(len(tam), 1)
            df = Counter(w for t in tf for w in t)
            n = len(nomes)
            idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}
            self.bm25[nid] = (nomes, tf, tam, media, idf)
        self.k1, self.b = k1, b

    @property
    def normas(self):
        return set(self.unidades)

    def literal(self, texto, normas, fonte="enunciado"):
        """Melhor dispositivo transcrito no texto: Sugestao ou None."""
        qsh = trincas(palavras(texto))
        if len(qsh) < MIN_TRINCAS:
            return None
        melhor, chave = None, (0, 0)
        for nid in normas & self.normas:
            hits = Counter(k for s in qsh for k in self.por_trinca[nid].get(s, ()))
            for k, h in hits.items():
                if h < MIN_TRINCAS:
                    continue
                art, ush, txt = self.unidades[nid][k]
                score = h / min(len(qsh), len(ush))
                if (score, h) > chave:
                    melhor = Sugestao(nid, art, f"literal_{fonte}", round(score, 3), txt[:200], h)
                    chave = (score, h)
        return melhor

    def ranking(self, texto, normas, n=5):
        q = set(palavras(texto))
        out = []
        for nid in normas & self.normas:
            nomes, tf, tam, media, idf = self.bm25[nid]
            for i, t in enumerate(tf):
                s = 0.0
                for w in q:
                    f = t.get(w)
                    if f:
                        s += idf[w] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * tam[i] / media))
                if s:
                    out.append(Sugestao(nid, nomes[i], "bm25", round(s, 2), self.rubrica.get((nid, nomes[i]))))
        out.sort(key=lambda x: -x.score)
        return out[:n]


def inferir(indice, enunciado, correta, normas, n=3):
    """Sugestões de artigo para uma questão: a melhor transcrição (se houver) e o top-n do BM25."""
    sugestoes = []
    for s in (indice.literal(enunciado, normas), indice.literal(correta, normas, "correta")):
        if s and not any((x.norma_id, x.artigo) == (s.norma_id, s.artigo) for x in sugestoes):
            sugestoes.append(s)
    for s in indice.ranking(f"{enunciado} {correta}", normas, n):
        if not any((x.norma_id, x.artigo) == (s.norma_id, s.artigo) for x in sugestoes):
            sugestoes.append(s)
    return sugestoes[:n + 2]


def _carregar(con):
    alts = defaultdict(dict)
    for q, o, t in con.execute("SELECT questao_id, ordem, texto FROM alternativa"):
        alts[q][o] = t
    quest = {r[0]: (r[1], alts[r[0]].get(r[2], "") if r[2] is not None else "")
             for r in con.execute("SELECT id, enunciado, alt_correta_ordem FROM questao")}
    normas_q = defaultdict(set)
    for q, n in con.execute("SELECT questao_id, norma_id FROM questao_norma"):
        normas_q[q].add(n)
    return quest, normas_q


def classificar_banco(caminho_db, log=print):
    """Sugere o artigo das questões que citam norma com texto baixado mas não citam (ok) o artigo."""
    con = sqlite3.connect(str(caminho_db))
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(ESQUEMA)
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='norma_dispositivo'").fetchone():
        con.close()
        return {"sem_texto_de_lei": 1}
    indice = Indice(con)
    quest, normas_q = _carregar(con)
    com_artigo = {r[0] for r in con.execute(
        "SELECT DISTINCT questao_id FROM questao_dispositivo WHERE status='ok' AND artigo IS NOT NULL")}
    con.execute("DELETE FROM questao_artigo_inferido")
    contagem = Counter()
    for q, (enun, correta) in quest.items():
        normas = normas_q.get(q, set()) & indice.normas
        if not normas or q in com_artigo:
            continue
        sugestoes = inferir(indice, enun, correta, normas)
        con.executemany("INSERT INTO questao_artigo_inferido VALUES (?,?,?,?,?,?,?,?,?)",
                        [(q, k, s.norma_id, s.artigo, s.metodo, s.score, s.status, s.evidencia, VERSAO)
                         for k, s in enumerate(sugestoes)])
        contagem["questoes_com_sugestao"] += bool(sugestoes)
        contagem["questoes_com_artigo_literal_ok"] += any(s.status == "ok" for s in sugestoes)
    con.commit()
    con.close()
    return dict(contagem)


def avaliar(caminho_db, log=print):
    """Esconde as citações explícitas e mede quanto cada método recupera. Devolve as métricas."""
    con = sqlite3.connect(str(caminho_db))
    indice = Indice(con)
    quest, normas_q = _carregar(con)
    ouro = defaultdict(set)
    for q, n, a in con.execute("""SELECT questao_id, norma_id, artigo FROM questao_dispositivo
                                  WHERE status='ok' AND artigo IS NOT NULL AND papel IN ('enunciado','correta')"""):
        if n in indice.normas:
            ouro[q].add((n, a))
    con.close()
    lit = {"previsoes": 0, "acertos": 0}
    pos = []
    for q, gold in ouro.items():
        enun, correta = (esconder_citacoes(t) for t in quest[q])
        normas = normas_q[q] & indice.normas
        s = indice.literal(enun, normas)
        if s and s.status == "ok":
            lit["previsoes"] += 1
            lit["acertos"] += (s.norma_id, s.artigo) in gold
        rank = indice.ranking(f"{enun} {correta}", normas, 10)
        pos.append(next((i for i, s in enumerate(rank) if (s.norma_id, s.artigo) in gold), None))
    n = len(pos) or 1
    m = {"questoes_avaliadas": len(pos),
         "literal_ok_previsoes": lit["previsoes"],
         "literal_ok_precisao": round(lit["acertos"] / max(lit["previsoes"], 1), 3),
         **{f"bm25_top{k}": round(sum(p is not None and p < k for p in pos) / n, 3) for k in (1, 3, 5, 10)}}
    for k, v in m.items():
        log(f"  {k:24} {v}")
    return m
