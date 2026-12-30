"""Matéria de cada questão jurídica (Direito Penal, Tributário...) para o app: `materias(con)`.

`disciplinas.py` só confirma a matéria pelo título da seção ou pelo cargo. Onde o título é "Conhecimentos Específicos" sobrava uma
sugestão por vocabulário, errada em 1 de cada 5, ou nada. Aqui um modelo aprendido (regressão logística de várias classes sobre palavras,
pares de palavras e números de lei) dá a probabilidade de cada matéria, e as questões vizinhas na prova reforçam ou contestam, porque a
banca agrupa por matéria. Sem certeza, a questão fica sem matéria.

Só o envio usa isto: `questao_disciplina`, a classificação jurídica e a busca de artigos não mudam. Medidas: ARQUITETURA.md, seção 65.

Exemplos de treino, sem rótulo manual: questão com matéria confirmada pelo título, questão com artigo confirmado de uma lei que é de uma
matéria só, e o texto das próprias leis. Treinar de novo:  python -m provas.enrich.materia BANCO.db [OUTRO.db ...]
"""
import base64
import json
import random
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..areas import JURIDICAS
from ..core.normalize import normalizar
from ..core.paralelo import mapear
from .disciplinas import _normas_citadas, _ranking, pontuar
from .texto_juridico import contexto

ARQUIVO = Path(__file__).with_name("modelo_materia.json")
FORA = "fora"                    # assunto de fora do Direito: não vira matéria
CERTEZA = 0.80                   # daqui para cima a matéria vale
CERTEZA_COM_VOCABULARIO = 0.70   # ou daqui, se o vocabulário de `disciplinas.py` aponta a mesma
FORA_DEMAIS = 0.50
ALCANCE = 3                      # questões de cada lado que contam como vizinhas
FORCA_DA_LEI = 3                 # o artigo confirmado multiplica por isto a matéria da lei dele
PISO = 0.03                      # a vizinhança reforça, mas não zera uma matéria
TAMANHO, MIN_DOCS = 16000, 3

# lei -> matéria, só a lei que é de uma matéria só
_LEIS = {
    "direito_civil": "lei:10406:2002 dl:4657:1942 lei:8245:1991 lei:9610:1998 lei:4591:1964 lei:9514:1997",
    "direito_processual_civil": "lei:13105:2015 lei:12016:2009 lei:13300:2016 lei:7347:1985 lei:4717:1965 lei:13140:2015 lei:9307:1996 lei:12153:2009",
    "direito_penal": "dl:2848:1940 lei:7210:1984 lei:11343:2006 lei:11340:2006 lei:13869:2019 lei:8072:1990 lei:9455:1997 lei:7716:1989 lei:8137:1990 "
                     "lei:9613:1998 dl:3688:1941 dl:1001:1969 lei:7492:1986",
    "direito_processual_penal": "dl:3689:1941 lei:12850:2013 lei:9296:1996 lei:7960:1989 lei:12830:2013 dl:1002:1969 lei:9807:1999",
    "direito_administrativo": "lei:14133:2021 lei:8666:1993 lei:10520:2002 lei:8429:1992 lei:8112:1990 lei:9784:1999 lei:12527:2011 lei:12846:2013 "
                              "lei:13303:2016 lei:8987:1995 lei:11079:2004 lei:11107:2005 dl:3365:1941 lei:13019:2014 lei:13460:2017 dl:200:1967",
    "direito_tributario": "lei:5172:1966 lc:87:1996 lc:116:2003 lei:6830:1980 lc:214:2025 lc:24:1975 lc:105:2001 decreto:70235:1972 lei:9430:1996",
    "direito_financeiro": "lc:101:2000 lei:4320:1964",
    "direito_trabalho": "dl:5452:1943 lei:8036:1990 lc:150:2015 lei:6019:1974 lei:7783:1989 lei:605:1949 lei:7998:1990 lei:11788:2008",
    "direito_crianca_adolescente": "lei:8069:1990 lei:12594:2012 lei:13431:2017 lei:14344:2022 lei:13257:2016",
    "direito_consumidor": "lei:8078:1990",
    "etica_filosofia_direito": "lei:8906:1994",
    "direito_digital": "lei:13709:2018 lei:12965:2014",
    "direito_empresarial": "lei:11101:2005 lei:6404:1976 lei:9279:1996 lei:7357:1985 lei:5474:1968 lei:8934:1994",
    "direito_notarial_registral": "lei:6015:1973 lei:8935:1994 lei:9492:1997",
    "direitos_humanos": "lei:13146:2015 lei:10741:2003 lei:12288:2010 decreto:678:1992 dec:678:1992 decreto:6949:2009 decreto:592:1992 decreto:591:1992",
    "direito_eleitoral": "lei:9504:1997 lei:4737:1965 lc:64:1990 lei:9096:1995",
    "direito_previdenciario": "lei:8213:1991 lei:8212:1991 decreto:3048:1999 lc:108:2001 lc:109:2001 lei:9717:1998",
    "direito_ambiental": "lei:12651:2012 lei:9605:1998 lei:6938:1981 lei:9985:2000 lei:9433:1997 lei:12305:2010 lc:140:2011 lei:11428:2006 lei:11445:2007",
    "legislacao_educacional": "lei:9394:1996 lei:13005:2014 lei:14113:2020",
    "seguranca_publica": "lei:9503:1997 lei:10826:2003 lei:13675:2018 lei:13022:2014",
    "direito_constitucional": "lei:9868:1999 lei:9882:1999 lei:1579:1952",
    "direito_internacional": "lei:13445:2017 lei:9474:1997 decreto:7030:2009",
}
MATERIA_DA_LEI = {lei: m for m, leis in _LEIS.items() for lei in leis.split()}
_CONSTITUICAO = [(145, 162, "direito_tributario"), (163, 169, "direito_financeiro"), (225, 225, "direito_ambiental"), (194, 195, "direito_previdenciario"),
                 (201, 202, "direito_previdenciario"), (1, 36, "direito_constitucional"), (44, 110, "direito_constitucional"),
                 (118, 144, "direito_constitucional"), (170, 181, "direito_constitucional")]


def materia_do_artigo(norma, artigo):
    """A matéria de um artigo, ou None se a lei serve a mais de uma (art. 37 da Constituição: Constitucional e Administrativo)."""
    m = re.match(r"\D*(\d+)", str(artigo).replace(".", ""))
    n = int(m[1]) if m else 0
    if norma == "cf:1988":
        return next((d for a, b, d in _CONSTITUICAO if a <= n <= b), None)
    if norma == "lei:10406:2002" and (887 <= n <= 926 or 966 <= n <= 1195):       # títulos de crédito e direito de empresa
        return "direito_empresarial"
    return MATERIA_DA_LEI.get(norma)


def sinais(texto):
    """Palavras, pares de palavras e números de lei (4 algarismos ou mais, sem os anos) do texto."""
    saida, anterior = set(), None
    for p in normalizar((texto or "").replace(".", "")).split():
        if len(p) < 2:
            continue
        if p.isdecimal():
            if len(p) > 4 or len(p) == 4 and not 1900 < int(p) < 2050:
                saida.add("n" + p)
            continue
        saida.add(p)
        if anterior:
            saida.add(f"{anterior} {p}")
        anterior = p
    return saida


# ------------------------------------------------------------------ modelo ---
class Modelo:
    def __init__(self, classes, vies, palavras, pesos):
        self.classes, self.vies, self.palavras = classes, np.asarray(vies, np.float32), palavras
        self.pesos, self.indice = np.asarray(pesos, np.float32), {w: i for i, w in enumerate(palavras)}

    def prever(self, sinais_da_questao):
        """Probabilidade de cada classe, na ordem de `classes`."""
        ids = sorted(self.indice[w] for w in sinais_da_questao if w in self.indice)
        z = self.vies + (self.pesos[ids].sum(0) / len(ids) ** 0.5 if ids else 0)
        e = np.exp(z - z.max())
        return e / e.sum()

    def gravar(self, arquivo, **mais):
        """Cada peso num byte: o modelo cabe em meio megabyte e a conta não muda."""
        escala = float(np.abs(self.pesos).max()) / 127
        bytes_ = np.round(self.pesos / escala).astype(np.int8).tobytes()
        arquivo.write_text(json.dumps({"classes": self.classes, "vies": [round(float(v), 4) for v in self.vies], "escala": escala, **mais,
                                       "palavras": self.palavras, "pesos": base64.b64encode(bytes_).decode()}, ensure_ascii=False, separators=(",", ":")),
                           encoding="utf-8")


@lru_cache(maxsize=1)
def _modelo():
    m = json.loads(ARQUIVO.read_text(encoding="utf-8"))
    pesos = np.frombuffer(base64.b64decode(m["pesos"]), np.int8).reshape(len(m["palavras"]), -1) * m["escala"]
    return Modelo(m["classes"], m["vies"], m["palavras"], pesos)


def _prever_texto(texto):
    return _modelo().prever(sinais(texto))


def com_vizinhas(probabilidades, cadernos, classes):
    """{questão: probabilidades} -> {questão: probabilidades com o reforço das vizinhas}, sem a classe de fora do Direito.
    `cadernos`: listas de (número, questão)."""
    direito = np.array([c != FORA for c in classes])
    so_direito = {q: p * direito / max(float((p * direito).sum()), 1e-9) for q, p in probabilidades.items()}
    soma, peso = {}, Counter()
    for linhas in cadernos:
        na_posicao = {n: q for n, q in linhas if q in so_direito}
        for n, q in na_posicao.items():
            for d in range(1, ALCANCE + 1):
                for vizinha in (na_posicao.get(n - d), na_posicao.get(n + d)):
                    if vizinha is not None and vizinha != q:
                        soma[q] = soma.get(q, 0) + so_direito[vizinha] / d
                        peso[q] += 1 / d
    saida = {}
    for q, p in so_direito.items():
        z = p * (soma[q] / peso[q] + PISO) if q in soma else p
        saida[q] = z / max(float(z.sum()), 1e-9)
    return saida


def escolher(p, p_fora, classes, vocabulario):
    """A matéria, ou None na dúvida. `vocabulario`: função que diz a matéria pelo vocabulário (só é chamada se fizer diferença)."""
    k = int(p.argmax())
    if p_fora >= FORA_DEMAIS or p[k] < CERTEZA_COM_VOCABULARIO:
        return None
    return classes[k] if p[k] >= CERTEZA or vocabulario() == classes[k] else None


def _pelo_vocabulario(enunciado, alternativas, apoio):
    alts = dict(enumerate(alternativas))
    return _ranking(pontuar(enunciado, alts, apoio, _normas_citadas(enunciado, alts)), JURIDICAS)[1]


def _texto(enunciado, alternativas, apoio):
    return " ".join([contexto(apoio), enunciado or "", *(a or "" for a in alternativas)])


def materias(con):
    """{questão: matéria} das questões jurídicas que o título da prova não resolveu e o modelo resolve com certeza."""
    alvo = "SELECT questao_id FROM questao_juridica WHERE nivel = 'sim'"
    alts = defaultdict(list)
    for q, t in con.execute(f"SELECT questao_id, texto FROM alternativa WHERE questao_id IN ({alvo}) ORDER BY questao_id, ordem"):
        alts[q].append(t or "")
    dados = {q: (e, alts[q], a) for q, e, a in con.execute(f"SELECT id, enunciado, texto_apoio FROM questao WHERE id IN ({alvo})")}
    classes = _modelo().classes
    probabilidades = dict(zip(dados, mapear(_prever_texto, [_texto(*d) for d in dados.values()])))
    cadernos = defaultdict(list)
    for k, n, q in con.execute(f"SELECT caderno_id, numero, questao_id FROM aplicacao WHERE questao_id IN ({alvo})"):
        cadernos[k].append((n, q))
    fora = classes.index(FORA)
    de_fora = {q: float(p[fora]) for q, p in probabilidades.items()}
    da_lei = defaultdict(set)
    for q, n, a in con.execute("SELECT questao_id, norma_id, artigo FROM questao_artigo WHERE status = 'ok'"):
        da_lei[q].add(materia_do_artigo(n, a))
    for q, achadas in da_lei.items():
        if q in probabilidades and len(achadas) == 1 and (m := achadas.pop()) in classes:
            probabilidades[q] = probabilidades[q] * np.where(np.array(classes) == m, FORCA_DA_LEI, 1)
    certas = {q: d for q, d in con.execute("SELECT questao_id, disciplina_id FROM questao_disciplina WHERE status = 'ok'") if d in JURIDICAS}
    for q, d in certas.items():                          # o título confirmado vale como certeza para as vizinhas
        if q in probabilidades and d in classes:
            probabilidades[q] = np.array([float(c == d) for c in classes])
    saida = {}
    for q, p in com_vizinhas(probabilidades, cadernos.values(), classes).items():
        if q not in certas and (m := escolher(p, de_fora[q], classes, lambda q=q: _pelo_vocabulario(*dados[q]))):
            saida[q] = m
    return saida


# ------------------------------------------------------------------ treino ---
def exemplos(caminho_db):
    """{texto normalizado: (sinais, matéria, peso, concurso)} das questões, e [(sinais, matéria, lei)] dos artigos das leis."""
    con = sqlite3.connect(f"file:{caminho_db}?mode=ro", uri=True)
    alts, artigos, leis = defaultdict(list), defaultdict(set), defaultdict(list)
    for q, t in con.execute("SELECT questao_id, texto FROM alternativa ORDER BY questao_id, ordem"):
        alts[q].append(t or "")
    for q, n, a in con.execute("SELECT questao_id, norma_id, artigo FROM questao_artigo WHERE status = 'ok'"):
        artigos[q].add(materia_do_artigo(n, a))
    for n, a, t in con.execute("SELECT norma_id, artigo, texto FROM norma_dispositivo WHERE vigente = 1 ORDER BY norma_id, seq"):
        if m := materia_do_artigo(n, a):
            leis[n, a, m].append(t)
    questoes = {}
    for q, enun, apoio, disc, status, origem, conf, nivel, conc in con.execute(
            """SELECT q.id, q.enunciado, q.texto_apoio, x.disciplina_id, x.status, x.origem, x.confianca, j.nivel, MIN(k.concurso_id)
               FROM questao q JOIN aplicacao a ON a.questao_id = q.id JOIN caderno k ON k.id = a.caderno_id
               JOIN questao_disciplina x ON x.questao_id = q.id JOIN questao_juridica j ON j.questao_id = q.id GROUP BY q.id ORDER BY q.id"""):
        if status == "ok" and (origem != "cabecalho" or conf >= 0.97):
            m, peso = (disc, 1.0) if disc in JURIDICAS else (FORA, 0.05)
            if disc in JURIDICAS and nivel == "nao":
                continue
        elif len(artigos[q]) == 1 and None not in artigos[q]:
            m, peso = next(iter(artigos[q])), 0.3
        else:
            continue
        texto = _texto(enun, alts[q], apoio)
        questoes[normalizar(f"{enun} {' '.join(alts[q])}")] = (sinais(texto), m, peso, conc, disc)
    con.close()
    return questoes, {(n, a): (sinais(" ".join(t)[:2500]), m, n) for (n, a, m), t in leis.items() if sum(map(len, t)) > 60}


def juntar(bancos):
    """Junta os bancos, sem repetir questão nem lei: [(sinais, matéria, peso, concurso ou None)]."""
    questoes, leis = {}, {}
    for b in bancos:
        q, d = exemplos(b)
        questoes, leis = q | questoes, d | leis
    por_lei, por_fora, saida = Counter(n for _, _, n in leis.values()), Counter(), []
    for chave in sorted(questoes, key=lambda k: (hash_estavel(k), k)):
        s, m, peso, conc, disc = questoes[chave]
        por_fora[disc] += m == FORA
        if m != FORA or por_fora[disc] <= 80:            # de fora do Direito bastam alguns de cada
            saida.append((s, m, peso, conc))
    return saida + [(s, m, 0.3 * min(1, 250 / por_lei[n]), None) for _, (s, m, n) in sorted(leis.items())]


def hash_estavel(texto):
    return random.Random(texto).random()


def _vocabulario(docs, y, n_classes, tamanho):
    total, por_classe = Counter(), [Counter() for _ in range(n_classes)]
    for d, k in zip(docs, y):
        total.update(d)
        por_classe[k].update(d)
    palavras = sorted(w for w, n in total.items() if n >= MIN_DOCS)
    tabela = np.array([[c.get(w, 0) for c in por_classe] for w in palavras], float)
    esperado = tabela.sum(1, keepdims=True) * (np.bincount(y, minlength=n_classes) / len(y))
    nota = ((tabela - esperado) ** 2 / (esperado + 0.5)).max(1)
    return [palavras[i] for i in np.argsort(-nota, kind="stable")[:tamanho]]


def _soma_por_grupo(valores, grupos, n):
    """Soma as linhas de `valores` por grupo (`grupos` em ordem crescente)."""
    saida = np.zeros((n, valores.shape[1]), np.float32)
    onde = np.flatnonzero(np.r_[True, grupos[1:] != grupos[:-1]])
    saida[grupos[onde]] = np.add.reduceat(valores, onde, axis=0)
    return saida


def treinar(linhas, tamanho=TAMANHO, passos=120, taxa=0.15, l2=2e-5):
    """Regressão logística de várias classes (Adam, todos os exemplos a cada passo). Mesmos exemplos, mesmo modelo."""
    classes = sorted({m for _, m, *_ in linhas} | {FORA})
    y = np.array([classes.index(m) for _, m, *_ in linhas])
    palavras = _vocabulario([s for s, *_ in linhas], y, len(classes), tamanho)
    indice = {w: i for i, w in enumerate(palavras)}
    ids = [sorted(indice[w] for w in s if w in indice) for s, *_ in linhas]
    linha = np.repeat(np.arange(len(ids)), [len(i) for i in ids])
    coluna = np.array([k for i in ids for k in i], np.int64)
    x = np.repeat([1 / max(len(i), 1) ** 0.5 for i in ids], [len(i) for i in ids]).astype(np.float32)[:, None]
    ordem = np.argsort(coluna, kind="stable")
    col_o, lin_o, x_o = coluna[ordem], linha[ordem], x[ordem]
    peso = np.array([p for _, _, p, _ in linhas], np.float32)
    peso = (peso / peso.sum())[:, None]
    alvo = np.eye(len(classes), dtype=np.float32)[y]
    w, b = np.zeros((len(palavras), len(classes)), np.float32), np.zeros(len(classes), np.float32)
    mw, vw, mb, vb = np.zeros_like(w), np.zeros_like(w), np.zeros_like(b), np.zeros_like(b)
    for t in range(1, passos + 1):
        z = _soma_por_grupo(x * w[coluna], linha, len(linhas)) + b
        e = np.exp(z - z.max(1, keepdims=True))
        r = (e / e.sum(1, keepdims=True) - alvo) * peso
        gw, gb = _soma_por_grupo(x_o * r[lin_o], col_o, len(palavras)) + l2 * w, r.sum(0)
        mw, vw, mb, vb = 0.9 * mw + 0.1 * gw, 0.99 * vw + 0.01 * gw * gw, 0.9 * mb + 0.1 * gb, 0.99 * vb + 0.01 * gb * gb
        passo, c1, c2 = taxa * (1 - 0.9 * t / passos), 1 - 0.9 ** t, 1 - 0.99 ** t
        w -= passo * (mw / c1) / (np.sqrt(vw / c2) + 1e-8)
        b -= passo * (mb / c1) / (np.sqrt(vb / c2) + 1e-8)
    return Modelo(classes, b, palavras, w)


def main(bancos):
    linhas = juntar(bancos)
    concursos = sorted({c for *_, c in linhas if c})
    random.Random(1).shuffle(concursos)
    fora = set(concursos[::4])                           # concurso inteiro de um lado só: não vaza prova
    m = treinar([e for e in linhas if e[3] not in fora])
    teste = [(m.prever(s), y) for s, y, p, c in linhas if c in fora and p == 1]
    print(f"{len(linhas)} exemplos; em {len(teste)} questões de concursos que o modelo não viu (sem as vizinhas):")
    for corte in (0, 0.5, 0.7, 0.8, 0.9):
        certas = [m.classes[int(p.argmax())] == y for p, y in teste if p.max() >= corte]
        print(f"  certeza a partir de {corte}: {len(certas) / max(len(teste), 1):.0%} das questões, {sum(certas) / max(len(certas), 1):.1%} certas")
    treinar(linhas).gravar(ARQUIVO, exemplos=len(linhas))
    _modelo.cache_clear()


if __name__ == "__main__":
    main(sys.argv[1:])
