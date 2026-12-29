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
     trecho, trecho_1o         nota do inciso ou parágrafo mais parecido (alinhamento.Indice.melhor_trecho): num artigo
                               de 78 incisos, como o 5º da CF, a nota do artigo inteiro se dilui
     cobre                     quanto da pergunta e da resposta certa está num dispositivo só do artigo
     cobre_contraste           idem, só com as palavras da resposta certa que nenhuma alternativa errada tem: é nelas que o
                               artigo cobrado se separa do vizinho que fala do mesmo assunto
3. Confiança no 1º colocado (`CONFIANCA`)
   A probabilidade de cada candidato é calculada sozinha: 0,8 com o 2º em 0,1 e 0,8 com o 2º em 0,75 dão a mesma nota,
   mas o segundo caso é quase um empate. Uma segunda regressão junta a probabilidade do 1º, a folga sobre o 2º, a parte
   dele no total, quantas leis a questão tem, se há transcrição e se a lei foi citada ou só provável.
   O 1º colocado vira `ok` quando essa confiança passa do limiar medido (precisão >= 95%, Wilson >= 0,90, >= 30
   casos) na validação cruzada: cada questão é reordenada por um modelo que não a viu.
4. A régua (`lidas_a_mao`)
   O limiar sai das questões de avaliacao/artigos.csv, lidas uma a uma, que não citam o artigo: é o uso real. Quem cita o artigo
   serve de treino, mas mede mal: em questão de vários itens a citação é a de um item só (`mede_direito` tira essas).

Avaliação (`avaliar`, comando `avaliar-artigos`): as questões que CITAM o artigo cobrado (interpretacao.py), com a
citação apagada, como em alinhamento.avaliar. Números em ARQUITETURA.md, seção 27.
"""
import csv
import json
import math
import random
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import numpy as np

from ..paralelo import mapear
from .alinhamento import Indice, _carregar, esconder_citacoes, palavras, trincas
from .vetores import Postos, ajustar_logistica

ESQUEMA = """
CREATE TABLE IF NOT EXISTS calibracao_reranker (   -- o modelo medido neste banco (refeito a cada rodada)
  id INTEGER PRIMARY KEY CHECK (id = 1), modelo TEXT NOT NULL, medido_em TEXT NOT NULL
);
"""
CANDIDATOS = 20
SEMENTES = (7, 11, 13)       # divisões da validação cruzada
K1, B = 1.2, 0.75
SINAIS = ("bm25", "bm25_1o", "bm25_pos", "exp", "exp_1o", "prior", "lit_enun", "lit_corr", "alternativas",
          "knn", "knn_1o", "rubrica", "trecho", "trecho_1o", "cobre", "cobre_contraste")
CONFIANCA = ("p", "folga", "parte", "leis", "literal", "citada")
META, WILSON_MIN, MINIMO = 0.95, 0.90, 30       # era 0,90 e 0,87 antes da confiança pela disputa
NA_BEIRA, META_NA_BEIRA = 40, 0.90   # os 40 casos logo acima do limiar também têm de acertar 90%: a média de 95% escondia uma faixa de 85%
PESO_A_MAO = 3.0             # no treino, uma questão lida à mão (o uso real) vale três das que citam o artigo
MINIMO_A_MAO = 100           # com menos lidas à mão que isto no banco, quem decide o limiar são as que citam o artigo
ROTULOS = Path(__file__).resolve().parents[2] / "avaliacao" / "artigos.csv"
FONTES_EXCLUIDAS = ("inferido_vizinho", "inferido_rerank", "inferido_apoio")    # rótulos que vêm de inferência por questões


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
        self.media, self.idf, self.postos = {}, {}, {}
        for n, labs in self.por_norma.items():
            self.media[n] = sum(self.tam[l] for l in labs) / len(labs)
            df = Counter(w for l in labs for w in self.tf[l])
            total = len(labs)
            self.idf[n] = {w: math.log(1 + (total - d + 0.5) / (d + 0.5)) for w, d in df.items()}
            postos = defaultdict(list)
            for i, l in enumerate(labs):
                for w, f in self.tf[l].items():
                    postos[w].append((i, self._nota(n, w, f, self.tam[l])))
            self.postos[n] = Postos(postos, total)

    def _nota(self, n, w, f, tam):
        return self.idf[n][w] * f * (K1 + 1) / (f + K1 * (1 - B + B * tam / self.media[n]))

    def pontuar(self, texto, normas, excluir_questao=None):
        """{(norma, artigo): nota} no campo expandido; sem a contribuição da própria questão."""
        q = sorted(set(palavras(texto)))
        tirar_labs, tirar = self.contrib.get(excluir_questao, (set(), Counter()))
        saida = {}
        for n in sorted(normas):
            notas = self.postos[n].somar(q) if n in self.postos else None
            if notas is None:
                continue
            labs = self.por_norma[n]
            for i in np.flatnonzero(notas):
                lab = labs[i]
                if not tirar or lab not in tirar_labs:
                    saida[lab] = float(notas[i])
                    continue
                tf, tam, s = self.tf[lab], self.tam[lab] - sum(tirar.values()), 0.0
                for w in q if tam > 0 else ():
                    f = tf.get(w, 0) - tirar.get(w, 0)
                    if f > 0:
                        s += self._nota(n, w, f, tam)
                if s:
                    saida[lab] = s
        return saida


def literal_por_artigo(indice, texto, normas):
    """{(norma, artigo): fração de trincas do dispositivo mais transcrito daquele artigo}."""
    qsh = trincas(palavras(texto))
    saida = {}
    if len(qsh) < 3:
        return saida
    chaves = indice.vocabulario.chaves(qsh)
    for nid in sorted(normas & indice.normas):
        for k, h in indice.trechos[nid].contar(chaves, 3):
            art, tam, _ = indice.unidades[nid][k]
            sc = h / min(len(qsh), tam)
            if sc > saida.get((nid, art), 0):
                saida[(nid, art)] = sc
    return saida


class Contexto:
    """Tudo que os sinais precisam, carregado uma vez."""

    def __init__(self, con, indice=None, qs=None):
        """`qs`: as questões que serão respondidas (sem isso, todas): só o texto delas fica na memória."""
        self.indice = indice or Indice(con)
        self.rot = rotulos(con)
        self.quest, self.normas_q = _carregar(con, so=None if qs is None else {*qs, *self.rot})
        self.alts = defaultdict(list)
        for q, t in con.execute("SELECT questao_id, texto FROM alternativa ORDER BY questao_id, ordem"):
            if qs is None or q in qs:
                self.alts[q].append(t or "")
        self.textos = {q: f"{e} {c}" for q, (e, c) in self.quest.items() if q in self.rot}
        self.exp = Expansao(self.textos, self.rot)
        from .vizinhos import Base
        self.knn = Base(self.textos, self.rot) if len(self.rot) >= 30 else None

    def so_os(self, qs):
        """Solta o texto das outras questões e o que não entra na conta: vai uma cópia para cada processo."""
        self.quest = {q: self.quest[q] for q in qs if q in self.quest}
        self.alts = {q: self.alts.get(q, []) for q in qs}
        self.textos = self.normas_q = self.rot = None

    def so_prever(self):
        """Idem, para questão nova: não há resposta própria a tirar das contas."""
        self.so_os(())
        self.exp.contrib, self.exp.tf, self.exp.tam = {}, {}, {}
        if self.knn is not None:
            self.knn.so_prever()

    def candidatos(self, q, normas, excluir=()):
        """[(rótulo, sinais)] dos candidatos de uma questão. `excluir`: os rótulos da própria questão (medição)."""
        ind = self.indice
        enun, corr = (esconder_citacoes(t) for t in self.quest[q])
        texto = f"{enun} {corr}"
        rank = ind.ranking(texto, normas, n=CANDIDATOS, excluir=excluir)
        exp = self.exp.pontuar(texto, normas, excluir_questao=q if excluir else None)
        top_exp = sorted(exp, key=lambda l: (-exp[l], l))[:CANDIDATOS // 2]
        trecho = ind.melhor_trecho(f"{pergunta(enun)} {corr}", normas)
        top_trecho = sorted(trecho, key=lambda l: (-trecho[l], l))[:CANDIDATOS // 3]
        cand = list(dict.fromkeys([(s.norma_id, s.artigo) for s in rank] + top_exp + top_trecho))
        if not cand:
            return []
        bm = {(s.norma_id, s.artigo): s.score for s in rank}
        pos = {l: i for i, l in enumerate((s.norma_id, s.artigo) for s in rank)}
        topo_bm = max(bm.values(), default=0) or 1
        topo_exp = max(exp.values(), default=0) or 1
        topo_trecho = max(trecho.values(), default=0) or 1
        exp_1o, trecho_1o = top_exp[0] if top_exp else None, top_trecho[0] if top_trecho else None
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
        da_certa = palavras(corr)
        das_erradas = {w for t in alts if t.strip() != self.quest[q][1].strip() for w in palavras(t)}
        cobre, contraste = ind.cobertura([palavras(pergunta(enun)) + da_certa, [w for w in da_certa if w not in das_erradas]], normas)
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
                 "trecho": trecho.get(lab, 0) / topo_trecho, "trecho_1o": float(lab == trecho_1o),
                 "cobre": cobre.get(lab, 0.0), "cobre_contraste": contraste.get(lab, 0.0),
                 "rubrica": float(bool(rub) and bool(set(palavras(rub)) & qpal and set(palavras(rub)) <= qpal))}
            saida.append((lab, x))
        return saida


def pergunta(enunciado):
    """As duas últimas frases: onde está o que se pergunta. O caso narrado antes delas fala de tudo."""
    return " ".join(re.split(r"(?<=[.?!:;])\s+", " ".join(enunciado.split()))[-2:])


def _termos(texto):
    ws = palavras(texto)
    return ws + [a + "_" + b for a, b in zip(ws, ws[1:])]


def ajustar(linhas, l2=1.0, iteracoes=25, nomes=None, vale=None):
    """[(sinais, 0/1)] -> {'vies', 'pesos'}: regressão logística."""
    nomes = list(nomes or SINAIS)
    w = ajustar_logistica(linhas, nomes, l2, iteracoes, vale)
    return {"vies": w[0], "pesos": dict(zip(nomes, w[1:]))}


def prob(x, m):
    z = m["vies"] + sum(v * x[k] for k, v in m["pesos"].items())
    return 1 / (1 + math.exp(-max(min(z, 35), -35)))


def _disputa(lista, n_leis, citada=0):
    """Sinais da confiança no 1º colocado de `lista` ([(rótulo, probabilidade, sinais)], do mais provável para o menos).
    `citada`: a questão cita o artigo e a citação foi escondida para medir. É mais difícil que a questão comum, que descreve o que cobra
    em vez de dar o número: sem este sinal, a medida nas citadas fazia o sistema duvidar de respostas certas nas outras."""
    probs, x = [p for _, p, _ in lista], lista[0][2]
    return {"p": probs[0], "folga": probs[0] - (probs[1] if len(probs) > 1 else 0.0), "parte": probs[0] / (sum(probs) or 1),
            "leis": 1 / max(n_leis, 1), "literal": max(x["lit_enun"], x["lit_corr"]), "citada": citada}


def confianca(lista, n_leis, m):
    """Confiança (0 a 1) no 1º colocado de `reordenar`."""
    return prob(_disputa(lista, n_leis), m["confianca"]) if lista else 0.0


def _wilson(a, n, z=1.96):
    if not n:
        return 0.0
    p = a / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def limiar(tops):
    """tops: [(prob do 1º, acertou)]. Menor limiar com precisão >= META e Wilson >= WILSON_MIN (>= MINIMO casos), e >= META_NA_BEIRA nos
    NA_BEIRA casos mais perto dele: são esses que o limiar acrescenta."""
    tops = sorted(tops)
    for t in sorted({round(p, 3) for p, _ in tops}):
        sel = [a for p, a in tops if p >= t]
        if len(sel) < MINIMO:
            return None
        beira = sel[:NA_BEIRA]
        if sum(beira) / len(beira) < META_NA_BEIRA:
            continue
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


def lidas_a_mao(con, indice):
    """{questão: {(norma, artigo)}} das lidas à mão (avaliacao/artigos.csv) que estão neste banco e não citam o artigo: a medida do uso
    real. Vazio = nenhum artigo de lei responde a questão."""
    from .interpretacao import questoes_com_cobrado
    rot = defaultdict(set)
    try:
        with open(ROTULOS, encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter=";"):
                rot[r["questao_id"]] |= {(r["norma_id"], r["artigo"])} if r["artigo"] else set()
    except OSError:
        return {}
    citam = questoes_com_cobrado(con)
    achadas = {}
    for comeco, g in rot.items():
        for (q,) in con.execute("SELECT id FROM questao WHERE id >= ? AND id < ?", (comeco, comeco + "g")):
            if q not in citam:
                achadas[q] = g
    return achadas


def mede_direito(quest):
    """A citação diz mesmo qual é o artigo da questão? Não, se há vários itens (ela é a de um deles; os outros cobram outros artigos) nem se
    pede a INCORRETA (o artigo citado na alternativa falsa pode ser o errado). Lidos os 60 erros mais convictos em 2026-12-27, uma boa parte era
    disso: o reordenador respondia o artigo de outro item, transcrito na questão."""
    from .alinhamento import _partir_itens
    from .interpretacao import negativa
    return not negativa(quest[0]) and _partir_itens(quest[0]) is None


def _de_ouro(ctx, alvo):
    q, normas, g = alvo
    return ctx.candidatos(q, normas, excluir=g)


def _ordenar(cands, m):
    return sorted(((l, prob(x, m), x) for l, x in cands), key=lambda t: (-t[1], t[0]))


def _leis_da_questao(con, ctx):
    """{questão: leis onde procurar o artigo}: as citadas e, se não cita nenhuma, a provável (como em alinhamento.classificar_banco)."""
    from .lei_provavel import normas_inferidas
    leis = {q: set(ns) for q, ns in ctx.normas_q.items()}
    for q, ns in normas_inferidas(con).items():
        leis.setdefault(q, set()).update(ns)
    return leis


def avaliar(caminho_db, log=print, dobras=5, gravar=True, indice=None):
    """Mede o BM25 e o reordenador (validação cruzada por questão) e grava o modelo e o limiar."""
    con = sqlite3.connect(str(caminho_db))
    indice = Indice.usar(con, indice)
    todas, a_mao = ouro(con, indice), lidas_a_mao(con, indice)
    ctx = Contexto(con, indice, {*todas, *a_mao})
    citadas = {q: g for q, g in todas.items() if q in ctx.quest and mede_direito(ctx.quest[q])}
    mao = {q: g for q, g in a_mao.items() if q not in todas}
    leis = _leis_da_questao(con, ctx)
    con.close()
    alvos = [(q, leis.get(q, set()) & ctx.indice.normas, g) for q, g in (*citadas.items(), *mao.items())]
    ctx.so_os([q for q, *_ in alvos])
    # (q, [(rótulo, sinais)], artigos certos, quantas leis, a questão cita o artigo?)
    dados = [(q, cands, g, len(normas), int(q in citadas))
             for (q, normas, g), cands in zip(alvos, mapear(_de_ouro, ctx, alvos, minimo=1000)) if cands or q in citadas]
    das_citadas = [d for d in dados if d[4]]
    n = len(das_citadas) or 1

    def topk(k):
        return round(sum(any(l in g for l, _ in sorted(c, key=lambda lx: -(lx[1]["bm25"] + 0.1 * lx[1]["prior"]))[:k])
                         for _, c, g, *_ in das_citadas) / n, 3)
    m = {"questoes": len(das_citadas), "fora_da_medicao": len(todas) - len(citadas), "lidas_a_mao": len(dados) - len(das_citadas),
         **{f"bm25_top{k}": topk(k) for k in (1, 3, 10)}}
    def treinar(ds):
        return ajustar([(x, int(l in d[2])) for d in ds for l, x in d[1]], vale=[1.0 if d[4] else PESO_A_MAO for d in ds for _ in d[1]])

    # validação cruzada repetida com 3 divisões; a certeza de cada questão é a média das 3 (uma divisão só oscila perto do limiar)
    top, certezas, disputas, errou = {1: 0, 3: 0, 10: 0}, defaultdict(list), [], []
    certo_no_topo = {}
    for semente in SEMENTES:
        ordem = list(range(len(dados)))
        random.Random(semente).shuffle(ordem)
        tops = []               # (dobra, questão, sinais da disputa, acertou)
        for d in range(dobras):
            teste = set(ordem[d::dobras])
            modelo_d = treinar([dado for i, dado in enumerate(dados) if i not in teste])
            for i in sorted(teste):
                q, cands, g, n_leis, citada = dados[i]
                lista = _ordenar(cands, modelo_d)
                for k in top:
                    top[k] += citada and any(l in g for l, _, _ in lista[:k])
                if lista:
                    if semente == SEMENTES[0] and lista[0][0] not in g:
                        errou.append((q, sorted(g), lista[0][:2], any(l in g for l, _ in cands), citada))
                    tops.append((d, q, _disputa(lista, n_leis, citada), lista[0][0] in g))
        disputas += [(x, int(certo)) for *_, x, certo in tops]
        # a certeza também é medida em quem ela não viu
        por_dobra = {d: ajustar([(x, int(certo)) for d2, _, x, certo in tops if d2 != d], nomes=CONFIANCA) for d in range(dobras)}
        for d, q, x, certo in tops:
            certezas[q].append(prob(x, por_dobra[d]))
            certo_no_topo[q] = certo_no_topo.get(q, 0) + certo
    for k, v in top.items():
        m[f"reordenado_top{k}"] = round(v / (n * len(SEMENTES)), 3)
    # acertou = acertou na maioria das divisões; quem decide o limiar são as lidas à mão, se há bastante delas neste banco
    medidas = {q: (sum(c) / len(c), certo_no_topo[q] * 2 > len(SEMENTES)) for q, c in certezas.items()}
    grupos = {"lidas_a_mao": [medidas[q] for q in mao if q in medidas], "citadas": [medidas[q] for q in citadas if q in medidas]}
    regua = "lidas_a_mao" if len(grupos["lidas_a_mao"]) >= MINIMO_A_MAO else "citadas"
    escolha = limiar(grupos[regua])
    m["ok"], m["regua"] = escolha, regua
    m["faixas"] = {nome: _faixas(g) for nome, g in grupos.items()}
    final = treinar(dados)
    segunda = ajustar(disputas, nomes=CONFIANCA)
    final = {"confianca": segunda, "erros": _erros([e[:4] for e in errou if e[4]], citadas), "vies": round(final["vies"], 4),
             "pesos": {k: round(v, 4) for k, v in final["pesos"].items()},
             "erros_a_mao": [[q, " ou ".join(f"{a} art. {b}" for a, b in g[:3]) or "nenhum artigo de lei", f"{l[0]} art. {l[1]}",
                              round(medidas[q][0], 2)] for q, g, (l, _), _, citada in sorted(errou, key=lambda e: (-medidas[e[0]][0], e[0]))
                             if not citada][:12],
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


def _faixas(medidas):
    """[[de, até, questões, certas]]: a certeza prometida confere com o acerto? É o que mostra se dá para afrouxar ou apertar."""
    cortes = (0.0, 0.5, 0.7, 0.8, 0.85, 0.9, 0.95, 1.01)
    return [[a, min(b, 1.0), len(sel), sum(sel)] for a, b in zip(cortes, cortes[1:]) if (sel := [c for p, c in medidas if a <= p < b])]


def _erros(errou, gold, n=12):
    """Resumo dos erros da medição para o diagnóstico: em que leis, se o certo estava na disputa, e os mais convictos."""
    por_lei = Counter(g[0][0] for _, g, _, _ in errou)
    total = Counter(sorted(g)[0][0] for g in gold.values())
    piores = sorted(errou, key=lambda e: (-e[2][1], e[0]))[:n]
    return {"total": len(errou), "fora": sum(not dentro for *_, dentro in errou),
            "por_lei": [[lei, k, total[lei]] for lei, k in sorted(por_lei.items(), key=lambda t: (-t[1], t[0]))[:n]],
            "exemplos": [[q, " ou ".join(f"{a} art. {b}" for a, b in g[:3]), f"{l[0]} art. {l[1]}", round(p, 2)]
                         for q, g, (l, p), _ in piores]}


def modelo(con):
    """O modelo calibrado neste banco, ou None (sem calibração: a inferência fica só no BM25)."""
    try:
        r = con.execute("SELECT modelo FROM calibracao_reranker WHERE id = 1").fetchone()
    except sqlite3.OperationalError:
        return None
    m = json.loads(r[0]) if r else None
    return m if m and set(m["pesos"]) == set(SINAIS) else None      # calibrado por outra versão: não serve


def reordenar(ctx, q, normas, m):
    """[(rótulo, probabilidade, sinais)] do mais provável para o menos."""
    return _ordenar(ctx.candidatos(q, normas), m)
