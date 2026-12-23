"""Artigo provável pelo vocabulário das questões já rotuladas + reordenação aprendida (top-20).

Duas técnicas de recuperação de artigos de lei (a mesma tarefa da competição COLIEE, com o Código Civil japonês):

1. Expansão dos artigos com as questões que já os cobram (`Expansao`)
   O artigo fala "erro substancial"; a questão fala "o comprador se enganou sobre o quadro". O BM25 só no texto da
   lei não liga as duas coisas. Cada artigo ganha um segundo campo com as palavras das questões rotuladas com ele
   (citação cobrada, transcrição ok, revisão sua: o que está `ok` no mapa, menos o que veio das questões parecidas e
   deste módulo, para não se reforçar sozinho). Na medição, as palavras da própria questão saem do campo
   (`excluir_questao`): ela não pode achar o artigo pela própria resposta.

2. Reordenação aprendida (`Reordenador`)
   O BM25 acerta o 1º lugar em ~53% e põe o certo entre os 10 primeiros em ~83%. Os 20 primeiros candidatos (texto da
   lei + campo expandido) são reordenados por uma regressão logística (Newton/IRLS em Python puro) que junta os
   sinais que antes ficavam soltos:
     bm25, bm25_1o, bm25_pos    nota do texto da lei (relativa ao 1º), se é o 1º e a posição
     exp, exp_1o               nota no campo das questões rotuladas
     prior                     quantas questões já cobram o artigo (ln(1 + vezes))
     lit_enun, lit_corr        transcrição (trincas) no enunciado / na alternativa certa
     alternativas              em quantas alternativas o artigo fica entre os 3 primeiros: os distratores costumam
                               ser o mesmo artigo com uma palavra trocada
     knn, knn_1o               votos das questões parecidas já rotuladas (TF-IDF, ver vizinhos.py)
     rubrica                   o nome do artigo ("Roubo", "Da prescrição") aparece na questão
   O 1º colocado vira `ok` quando a probabilidade passa do limiar medido (precisão >= 90%, Wilson >= 0,87, >= 30
   casos) na validação cruzada por questão: cada questão é reordenada por um modelo que não a viu.

Avaliação (`avaliar`, comando `avaliar-artigos`): as questões que CITAM o artigo cobrado (interpretacao.py), com a
citação apagada, como em alinhamento.avaliar. Números em ARQUITETURA.md, seção 27.
"""
import json
import math
import random
import sqlite3
from collections import Counter, defaultdict
from datetime import date

from .alinhamento import Indice, _carregar, esconder_citacoes, palavras, trincas

ESQUEMA = """
CREATE TABLE IF NOT EXISTS calibracao_reranker (   -- o modelo medido neste banco (refeito a cada rodada)
  id INTEGER PRIMARY KEY CHECK (id = 1), modelo TEXT NOT NULL, medido_em TEXT NOT NULL
);
"""
CANDIDATOS = 20
SEMENTES = (7, 11, 13)       # divisões da validação cruzada
K1, B = 1.2, 0.75
SINAIS = ("bm25", "bm25_1o", "bm25_pos", "exp", "exp_1o", "prior", "lit_enun", "lit_corr", "alternativas",
          "knn", "knn_1o", "rubrica")
META, WILSON_MIN, MINIMO = 0.90, 0.87, 30
FONTES_EXCLUIDAS = ("inferido_vizinho", "inferido_rerank")    # rótulos que vêm de inferência por questões


def rotulos(con):
    """{questão: {(norma, artigo)}} do que está `ok` no mapa e não veio de questões parecidas nem daqui."""
    rot = defaultdict(set)
    try:
        for q, n, a in con.execute(f"""SELECT questao_id, norma_id, artigo FROM questao_artigo WHERE status='ok'
                                       AND fonte NOT IN ({','.join('?' * len(FONTES_EXCLUIDAS))})""",
                                   FONTES_EXCLUIDAS):
            rot[q].add((n, a))
    except sqlite3.OperationalError:
        pass
    return rot


class Expansao:
    """Campo BM25 por artigo com as palavras das questões rotuladas com ele."""

    def __init__(self, textos, rot):
        self.contrib = {}                                   # q -> Counter (o que a questão pôs no campo)
        self.tf = defaultdict(Counter)                      # (norma, artigo) -> Counter
        for q, labs in rot.items():
            if q not in textos:
                continue
            c = Counter(palavras(esconder_citacoes(textos[q])))
            self.contrib[q] = (labs, c)
            for lab in labs:
                self.tf[lab].update(c)
        self.por_norma = defaultdict(list)
        for lab in self.tf:
            self.por_norma[lab[0]].append(lab)
        self.tam = {lab: sum(c.values()) for lab, c in self.tf.items()}
        self.media, self.idf = {}, {}
        for n, labs in self.por_norma.items():
            self.media[n] = sum(self.tam[l] for l in labs) / len(labs)
            df = Counter(w for l in labs for w in self.tf[l])
            total = len(labs)
            self.idf[n] = {w: math.log(1 + (total - d + 0.5) / (d + 0.5)) for w, d in df.items()}

    def pontuar(self, texto, normas, excluir_questao=None):
        """{(norma, artigo): nota} no campo expandido; sem a contribuição da própria questão."""
        q = sorted(set(palavras(texto)))
        tirar_labs, tirar = self.contrib.get(excluir_questao, (set(), Counter()))
        saida = {}
        for n in sorted(normas):
            idf = self.idf.get(n)
            if not idf:
                continue
            for lab in self.por_norma[n]:
                tf = self.tf[lab]
                menos = tirar if lab in tirar_labs else None
                tam = self.tam[lab] - (sum(tirar.values()) if menos else 0)
                if tam <= 0:
                    continue
                s = 0.0
                for w in q:
                    f = tf.get(w, 0) - (menos.get(w, 0) if menos else 0)
                    if f > 0 and w in idf:
                        s += idf[w] * f * (K1 + 1) / (f + K1 * (1 - B + B * tam / self.media[n]))
                if s:
                    saida[lab] = s
        return saida


def literal_por_artigo(indice, texto, normas):
    """{(norma, artigo): fração de trincas do dispositivo mais transcrito daquele artigo}."""
    qsh = trincas(palavras(texto))
    saida = {}
    if len(qsh) < 3:
        return saida
    for nid in sorted(normas & indice.normas):
        hits = Counter(k for s in qsh for k in indice.por_trinca[nid].get(s, ()))
        for k, h in hits.items():
            if h < 3:
                continue
            art, ush, _ = indice.unidades[nid][k]
            sc = h / min(len(qsh), len(ush))
            if sc > saida.get((nid, art), 0):
                saida[(nid, art)] = sc
    return saida


class Contexto:
    """Tudo que os sinais precisam, carregado uma vez."""

    def __init__(self, con, indice=None):
        self.indice = indice or Indice(con)
        self.quest, self.normas_q = _carregar(con)
        self.alts = defaultdict(list)
        for q, t in con.execute("SELECT questao_id, texto FROM alternativa ORDER BY questao_id, ordem"):
            self.alts[q].append(t or "")
        self.textos = {q: f"{e} {c}" for q, (e, c) in self.quest.items()}
        self.rot = rotulos(con)
        self.exp = Expansao(self.textos, self.rot)
        from .vizinhos import Base
        self.knn = Base(self.textos, self.rot) if len(self.rot) >= 30 else None

    def candidatos(self, q, normas, excluir=()):
        """[(rótulo, sinais)] dos candidatos de uma questão. `excluir`: os rótulos da própria questão (medição)."""
        ind = self.indice
        enun, corr = (esconder_citacoes(t) for t in self.quest[q])
        texto = f"{enun} {corr}"
        rank = ind.ranking(texto, normas, n=CANDIDATOS, excluir=excluir)
        exp = self.exp.pontuar(texto, normas, excluir_questao=q if excluir else None)
        top_exp = sorted(exp, key=lambda l: (-exp[l], l))[:CANDIDATOS // 2]
        cand = list(dict.fromkeys([(s.norma_id, s.artigo) for s in rank] + top_exp))
        if not cand:
            return []
        bm = {(s.norma_id, s.artigo): s.score for s in rank}
        pos = {l: i for i, l in enumerate((s.norma_id, s.artigo) for s in rank)}
        topo_bm = max(bm.values(), default=0) or 1
        topo_exp = max(exp.values(), default=0) or 1
        exp_1o = top_exp[0] if top_exp else None
        lit_e, lit_c = literal_por_artigo(ind, enun, normas), literal_por_artigo(ind, corr, normas)
        nas_alts = Counter()
        alts = self.alts.get(q, [])
        for t in alts:
            for s in ind.ranking(esconder_citacoes(t), normas, n=3):
                nas_alts[(s.norma_id, s.artigo)] += 1
        votos = defaultdict(float)
        if self.knn is not None:
            for q2, sim in self.knn.vizinhos(self.knn.pesar(Counter(_termos(texto))), excluir=q):
                for lab in self.knn.rotulos[q2]:
                    if lab[0] in normas:
                        votos[lab] += sim
        knn_1o = min(votos, key=lambda l: (-votos[l], l)) if votos else None
        qpal = set(palavras(texto))
        saida = []
        for lab in cand:
            vezes = ind.prior.get(lab, 0) - (lab in excluir)
            rub = ind.rubrica.get(lab)
            x = {"bm25": bm.get(lab, 0) / topo_bm, "bm25_1o": float(pos.get(lab) == 0),
                 "bm25_pos": 1 / (1 + pos[lab]) if lab in pos else 0.0,
                 "exp": exp.get(lab, 0) / topo_exp, "exp_1o": float(lab == exp_1o),
                 "prior": math.log1p(max(vezes, 0)), "lit_enun": lit_e.get(lab, 0.0), "lit_corr": lit_c.get(lab, 0.0),
                 "alternativas": nas_alts[lab] / max(len(alts), 1), "knn": votos.get(lab, 0.0),
                 "knn_1o": float(lab == knn_1o),
                 "rubrica": float(bool(rub) and bool(set(palavras(rub)) & qpal and set(palavras(rub)) <= qpal))}
            saida.append((lab, x))
        return saida


def _termos(texto):
    ws = palavras(texto)
    return ws + [a + "_" + b for a, b in zip(ws, ws[1:])]


# ------------------------------------------------------------------ regressão logística (Newton / IRLS) ---
def _resolver(a, b):
    """Resolve a·x = b (eliminação de Gauss com pivô)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        if abs(m[c][c]) < 1e-12:
            continue
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                for k in range(c, n + 1):
                    m[r][k] -= f * m[c][k]
    return [m[i][n] / m[i][i] if abs(m[i][i]) > 1e-12 else 0.0 for i in range(n)]


def ajustar(linhas, l2=1.0, iteracoes=25, nomes=None):
    """[(sinais, 0/1)] -> {'vies', 'pesos'}. Newton com regularização L2 (rápido: 12 sinais)."""
    nomes = list(nomes or SINAIS)
    d = len(nomes) + 1
    w = [0.0] * d
    xs = [[1.0] + [x[k] for k in nomes] for x, _ in linhas]
    ys = [y for _, y in linhas]
    for _ in range(iteracoes):
        g = [0.0] * d
        h = [[0.0] * d for _ in range(d)]
        for x, y in zip(xs, ys):
            z = sum(wi * xi for wi, xi in zip(w, x))
            p = 1 / (1 + math.exp(-max(min(z, 35), -35)))
            r = p * (1 - p)
            for i in range(d):
                if x[i]:
                    g[i] += (p - y) * x[i]
                    hi = h[i]
                    for j in range(i, d):
                        if x[j]:
                            hi[j] += r * x[i] * x[j]
        for i in range(d):
            for j in range(i):
                h[i][j] = h[j][i]
            if i:
                g[i] += l2 * w[i]
                h[i][i] += l2
        passo = _resolver(h, g)
        w = [wi - si for wi, si in zip(w, passo)]
        if max(abs(s) for s in passo) < 1e-6:
            break
    return {"vies": w[0], "pesos": dict(zip(nomes, w[1:]))}


def prob(x, m):
    z = m["vies"] + sum(v * x[k] for k, v in m["pesos"].items())
    return 1 / (1 + math.exp(-max(min(z, 35), -35)))


def _wilson(a, n, z=1.96):
    if not n:
        return 0.0
    p = a / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def limiar(tops):
    """tops: [(prob do 1º, acertou)]. Menor limiar com precisão >= META e Wilson >= WILSON_MIN (>= MINIMO casos)."""
    for t in sorted({round(p, 3) for p, _ in tops}):
        sel = [a for p, a in tops if p >= t]
        if len(sel) < MINIMO:
            return None
        if sum(sel) / len(sel) >= META and _wilson(sum(sel), len(sel)) >= WILSON_MIN:
            return {"limiar": t, "casos": len(sel), "precisao": round(sum(sel) / len(sel), 3),
                    "wilson": round(_wilson(sum(sel), len(sel)), 3)}
    return None


def ouro(con, indice):
    """{questão: {(norma, artigo)}} das citações COBRADAS (o gabarito da medição)."""
    from .alinhamento import _so_cobrado
    g = defaultdict(set)
    for q, n, a in con.execute(f"""SELECT d.questao_id, d.norma_id, d.artigo FROM questao_dispositivo d
                                   WHERE d.status='ok' AND d.artigo IS NOT NULL AND d.papel IN ('enunciado','correta')
                                   {_so_cobrado(con)}"""):
        if n in indice.normas:
            g[q].add((n, a))
    return g


def avaliar(caminho_db, log=print, dobras=5, gravar=True):
    """Mede BM25, BM25 + expansão e o reordenador (validação cruzada por questão) e grava o modelo e o limiar."""
    con = sqlite3.connect(str(caminho_db))
    ctx = Contexto(con)
    gold = ouro(con, ctx.indice)
    con.close()
    dados = []                       # (q, [(rótulo, sinais)], gold)
    for q, g in gold.items():
        normas = ctx.normas_q.get(q, set()) & ctx.indice.normas
        cands = ctx.candidatos(q, normas, excluir=g)
        dados.append((q, cands, g))
    n = len(dados) or 1

    def topk(ordenar, k):
        return round(sum(any(l in g for l, _ in ordenar(c)[:k]) for _, c, g in dados) / n, 3)

    def por(chave):
        return lambda c: sorted(c, key=lambda lx: -chave(lx[1]))
    m = {"questoes": len(dados)}
    for nome, chave in (("bm25", lambda x: x["bm25"] + 0.1 * x["prior"]),
                        ("expansao", lambda x: x["bm25"] + 0.1 * x["prior"] + PESO_EXP * x["exp"])):
        for k in (1, 3, 10):
            m[f"{nome}_top{k}"] = topk(por(chave), k)
    # validação cruzada repetida com 3 divisões: o limiar do `ok` é o mais exigente entre elas (perto de 90% a
    # escolha oscila de uma divisão para outra; medido 2026-11-12: 0,75 a 0,85)
    escolhas, top = [], {1: 0, 3: 0, 10: 0}
    for semente in SEMENTES:
        ordem = list(range(len(dados)))
        random.Random(semente).shuffle(ordem)
        probs_q = {}
        for d in range(dobras):
            teste = {i for j, i in enumerate(ordem) if j % dobras == d}
            linhas = [(x, int(l in g)) for i, (_, c, g) in enumerate(dados) if i not in teste for l, x in c]
            modelo_d = ajustar(linhas)
            for i in teste:
                probs_q[i] = [(l, prob(x, modelo_d)) for l, x in dados[i][1]]
        tops = []
        for i, (_, c, g) in enumerate(dados):
            lista = sorted(probs_q.get(i, []), key=lambda lp: (-lp[1], lp[0]))
            for k in top:
                top[k] += any(l in g for l, _ in lista[:k])
            if lista:
                tops.append((lista[0][1], lista[0][0] in g))
        escolhas.append(limiar(tops))
    for k, v in top.items():
        m[f"reordenado_top{k}"] = round(v / (n * len(SEMENTES)), 3)
    escolha = None if any(e is None for e in escolhas) else max(escolhas, key=lambda e: e["limiar"])
    m["ok"] = escolha
    m["limiares_por_divisao"] = [e and e["limiar"] for e in escolhas]
    final = ajustar([(x, int(l in g)) for _, c, g in dados for l, x in c])
    final = {"vies": round(final["vies"], 4), "pesos": {k: round(v, 4) for k, v in final["pesos"].items()},
             "limiar": escolha["limiar"] if escolha else None, "medicao": m}
    for k, v in m.items():
        log(f"  {k:22} {v}")
    if gravar:
        con = sqlite3.connect(str(caminho_db))
        with con:
            con.executescript(ESQUEMA)
            con.execute("INSERT OR REPLACE INTO calibracao_reranker VALUES (1, ?, ?)",
                        (json.dumps(final, ensure_ascii=False), date.today().isoformat()))
        con.close()
    return final


PESO_EXP = 0.5        # só para a linha de base "expansao" da medição; o reordenador aprende o peso


def modelo(con):
    """O modelo calibrado neste banco, ou None (sem calibração: a inferência fica só no BM25)."""
    try:
        r = con.execute("SELECT modelo FROM calibracao_reranker WHERE id = 1").fetchone()
    except sqlite3.OperationalError:
        return None
    return json.loads(r[0]) if r else None


def reordenar(ctx, q, normas, m):
    """[(rótulo, prob)] do mais provável para o menos."""
    return sorted(((l, prob(x, m)) for l, x in ctx.candidatos(q, normas)), key=lambda lp: (-lp[1], lp[0]))
