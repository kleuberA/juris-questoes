"""Artigo provável de uma questão que cita a norma mas não o artigo (etapa 2 do detector de artigos).

Compara a questão com o texto das normas que ela cita (norma_dispositivo, ver enrich/leis.py):

  literal_enunciado  o enunciado transcreve um dispositivo (sequências de 3 palavras de conteúdo em comum).
                     Dá `ok` com transcrição longa: medido 46/47 certas (ARQUITETURA.md, seção 15).
                     Também dá `ok` quando a transcrição (>= 4 trincas) e o BM25 apontam o mesmo artigo. Nunca
                     para o art. 1º, que casa com a apresentação da lei. As duas regras juntas: 92,0% em 137
                     questões de teste (ARQUITETURA.md, seções 17 e 18).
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
from functools import lru_cache
from pathlib import Path

import numpy as np

from ..core.normalize import _SemMarcas
from ..paralelo import mapear
from .normas import REGEX_ARTIGO, mencoes_de_normas
from .vetores import Postos, Trechos, Vocabulario

VERSAO = 6
LIMIAR_LITERAL = 0.5           # sobreposição mínima (fração das trincas do lado menor) para `ok`
TRINCAS_OK = 6                 # e pelo menos tantas trincas em comum: com 3-4, frase comum casa por acaso
TRINCAS_CONFIRMADA = 4         # transcrição mais curta vale se o BM25 escolhe o mesmo artigo (duas evidências)
MIN_TRINCAS = 3                # mínimo para sugerir (revisar)
PESO_RUBRICA = 3               # o nome do artigo ("Roubo") vale por 3 ocorrências no BM25
PESO_PRIOR = 0.1               # quanto vale ser artigo muito cobrado: nota = bm25/maior + 0,1 * ln(1 + vezes).
                               # Medido 2026-11-08: 1º lugar 48,0% -> 52,8% (798 questões; 0,05: 50,5%; 0,2: 49,5%)
PESO_CAPUT = 0.4               # quanto da nota do caput vai para os incisos dele (Indice.melhor_trecho)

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
  certeza REAL,                       -- rerank em 1º: a confiança comparada com o limiar (o diagnóstico mostra os que quase passaram)
  PRIMARY KEY (questao_id, rank)
);
"""


def garantir(con):
    con.executescript(ESQUEMA)
    if "certeza" not in {r[1] for r in con.execute("PRAGMA table_info(questao_artigo_inferido)")}:      # tabela de versão anterior
        con.execute("ALTER TABLE questao_artigo_inferido ADD COLUMN certeza REAL")


_VAZIAS = """a o e é de da do das dos em no na nos nas um uma uns umas que se ou por para com sem ao aos à às
pelo pela pelos pelas sua seu suas seus como mais mas não ser são ter tem foi será este esta esse essa isso
aquele aquela lhe lhes já quando onde qual quais sobre entre até também art artigo lei caput inciso parágrafo
único alínea assinale afirmativa afirmativas correta incorreta opção alternativa seguir acordo termos
considerando caso situação hipotética respeito analise certo errado julgue item itens seguir seguintes
subsequentes próximos""".split()


_ACENTOS = _SemMarcas(lambda c: unicodedata.category(c) == "Mn")


def _sem_acento(s):
    return unicodedata.normalize("NFD", s.lower()).translate(_ACENTOS)


VAZIAS = {_sem_acento(w) for w in _VAZIAS}


def palavras(texto):
    """Palavras de conteúdo, sem acento, cortadas em 7 letras (radical grosseiro: 'falsificados' ~ 'falsifica')."""
    return [w[:7] for w in re.findall(r"[a-z]+", _sem_acento(texto or "")) if len(w) > 2 and w not in VAZIAS]


def trincas(ws):
    return {tuple(ws[i:i + 3]) for i in range(len(ws) - 2)}


@lru_cache(maxsize=100_000)       # as etapas de lei e de artigo perguntam a mesma questão várias vezes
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
    confirmada: bool = False     # o BM25 escolheu o mesmo artigo em 1º lugar
    contestada: bool = False     # a própria questão aponta para outro artigo (ver `contestar`): não confirma
    certeza: float | None = None # rerank em 1º: a confiança que se comparou com o limiar
    cobre: float = 0.0           # quanto da questão está num dispositivo só do artigo (reranker, sinal `cobre`)
    aprovado: bool = False       # rerank: a probabilidade passou do limiar medido (enrich/reranker.py)

    @property
    def status(self):
        if self.metodo == "rerank":
            return "ok" if self.aprovado else "revisar"
        if self.metodo != "literal_enunciado" or self.artigo == "1" or self.contestada:
            return "revisar"    # art. 1º ("Esta Lei dispõe sobre...") casa com a apresentação da lei no enunciado,
                                # não com o que se cobra: 4 de 9 certas na medição de 2026-11-07
        forte = self.score >= LIMIAR_LITERAL and self.trincas >= TRINCAS_OK
        return "ok" if forte or (self.confirmada and self.trincas >= TRINCAS_CONFIRMADA) else "revisar"


TRECHO = 200


class Indice:
    """Texto das normas em memória: trincas por dispositivo (literal) e BM25 por artigo."""

    def __init__(self, con, normas=None, k1=1.2, b=0.75):
        filtro = f"WHERE norma_id IN ({','.join('?' * len(normas))})" if normas else ""
        self.unidades = defaultdict(list)                     # norma -> [(artigo, quantas trincas, texto)]
        self.vocabulario = Vocabulario()
        chaves = defaultdict(lambda: ([], []))                # norma -> (trincas, dispositivo de cada uma)
        docs = defaultdict(lambda: defaultdict(list))          # norma -> artigo -> palavras
        self.rubrica = {}
        self.em_quantos = Counter()                           # palavra -> em quantos dispositivos de todas as leis
        vistos = set()
        for nid, art, texto, rubrica, secao in con.execute(
                f"SELECT norma_id, artigo, texto, rubrica, secao FROM norma_dispositivo {filtro} "
                "ORDER BY norma_id, seq",
                list(normas or ())):
            ws, nums = self.vocabulario.aprender(palavras(texto))
            self.em_quantos.update(set(ws))
            k = len(self.unidades[nid])
            sh = {self.vocabulario.chave(*t) for t in trincas(nums)}
            self.unidades[nid].append((art, len(sh), texto))
            chaves[nid][0].extend(sh)
            chaves[nid][1].extend([k] * len(sh))
            docs[nid][art] += ws
            if (nid, art) not in vistos:            # rubrica e seção entram uma vez por artigo
                vistos.add((nid, art))
                docs[nid][art] += self.vocabulario.aprender(palavras(rubrica) * PESO_RUBRICA + palavras(secao))[0]
                if rubrica:
                    self.rubrica[(nid, art)] = rubrica
        self.trechos = {nid: Trechos(*c, len(self.unidades[nid])) for nid, c in chaves.items()}
        self.prior = carregar_prior(con)
        self.bm25 = {}
        for nid, arts in docs.items():
            nomes = list(arts)
            tf = [Counter(arts[a]) for a in nomes]
            tam = [len(arts[a]) for a in nomes]
            media = sum(tam) / max(len(tam), 1)
            df = Counter(w for t in tf for w in t)
            n = len(nomes)
            idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}
            postos = defaultdict(list)          # palavra -> [(artigo, nota)]: só se visita quem tem a palavra
            for i, t in enumerate(tf):
                for w, f in t.items():
                    postos[w].append((i, idf[w] * f * (k1 + 1) / (f + k1 * (1 - b + b * tam[i] / media))))
            self.bm25[nid] = (nomes, Postos(postos, n))
        self.passagens = {nid: self._passagens(nid) for nid in self.unidades}
        if not normas:              # com todas as leis, daqui em diante só o começo do texto serve (o trecho mostrado na sugestão)
            self.unidades = defaultdict(list, {nid: [(a, n, t[:TRECHO]) for a, n, t in us] for nid, us in self.unidades.items()})

    def _passagens(self, nid, k1=1.2, b=0.75):
        """BM25 de cada dispositivo (caput, inciso, parágrafo) da lei, não do artigo inteiro: num artigo enorme (CF, arts. 5º e 37)
        qualquer questão acha palavras, e o inciso cobrado some no meio. -> (notas, o caput de cada um, o artigo de cada um)"""
        artigos, tf = [], []
        for artigo, _, texto in self.unidades[nid]:
            nome = self.rubrica.get((nid, artigo)) if not artigos or artigos[-1] != artigo else None     # o nome do crime vai no caput
            artigos.append(artigo)
            tf.append(Counter(self.vocabulario.aprender(palavras(nome) + palavras(texto))[0]))
        n, tam = len(tf), [sum(t.values()) + 4 for t in tf]     # + 4: inciso de uma palavra não vale mais que um parágrafo
        media, df = sum(tam) / n, Counter(w for t in tf for w in t)
        postos = defaultdict(list)
        for i, t in enumerate(tf):
            for w, f in t.items():
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                postos[w].append((i, idf * f * (k1 + 1) / (f + k1 * (1 - b + b * tam[i] / media))))
        primeiro, numero = {}, {a: j for j, a in enumerate(self.bm25[nid][0])}
        caput = [primeiro.setdefault(a, i) for i, a in enumerate(artigos)]
        return Postos(postos, n), np.array(caput), np.array([numero[a] for a in artigos])

    def melhor_trecho(self, texto, normas):
        """{(norma, artigo): nota do dispositivo dele mais parecido}. O inciso leva junto parte da nota do caput, que é quem diz do
        que ele trata ("Compete ao Supremo: I - ...")."""
        q, saida = sorted(set(palavras(texto))), {}
        for nid in sorted(normas & self.passagens.keys()):
            postos, caput, artigo = self.passagens[nid]
            s = postos.somar(q)
            if s is None:
                continue
            nomes = self.bm25[nid][0]
            notas = np.zeros(len(nomes))
            np.maximum.at(notas, artigo, s + PESO_CAPUT * np.where(caput != np.arange(len(caput)), s[caput], 0))
            saida.update(((nid, nomes[i]), float(notas[i])) for i in np.flatnonzero(notas).tolist())
        return saida

    def cobertura(self, grupos, normas):
        """[{(norma, artigo): fração}] para cada grupo de palavras: quanto dele está num dispositivo só do artigo (com o caput), no melhor
        deles. A palavra rara vale mais. O BM25 soma o que casa; isto diz quanto da pergunta FICOU SEM par."""
        ws = sorted({w for g in grupos for w in g})
        total = sum(map(len, self.unidades.values()))
        raro = np.array([math.log(1 + total / (1 + self.em_quantos[w])) for w in ws])
        pesos = np.array([[w in g for w in ws] for g in map(set, grupos)], dtype=float).reshape(len(grupos), len(ws)) * raro
        pesos /= np.maximum(pesos.sum(axis=1, keepdims=True), 1e-9)
        saida = [{} for _ in grupos]
        for nid in sorted(normas & self.passagens.keys()) if ws else ():
            postos, caput, artigo = self.passagens[nid]
            tem = postos.presenca(ws)
            nomes = self.bm25[nid][0]
            for d, partes in zip(saida, pesos @ (tem | tem[:, caput])):
                notas = np.zeros(len(nomes))
                np.maximum.at(notas, artigo, partes)
                d.update(((nid, nomes[i]), float(notas[i])) for i in np.flatnonzero(notas).tolist())
        return saida

    @classmethod
    def usar(cls, con, pronto=None):
        """O índice já montado nesta execução (o texto das leis não muda entre as etapas), com o peso dos artigos de agora."""
        if pronto is None:
            return cls(con)
        pronto.prior = carregar_prior(con)
        return pronto

    @property
    def normas(self):
        return set(self.unidades)

    def literal(self, texto, normas, fonte="enunciado"):
        """Melhor dispositivo transcrito no texto: Sugestao ou None."""
        qsh = trincas(palavras(texto))
        if len(qsh) < MIN_TRINCAS:
            return None
        melhor, chave, chaves = None, (0, 0), self.vocabulario.chaves(qsh)
        for nid in sorted(normas & self.normas):          # ordem fixa: empate não depende do hash do Python
            for k, h in self.trechos[nid].contar(chaves, MIN_TRINCAS):     # idem: entre empatados, o primeiro da lei
                art, tam, txt = self.unidades[nid][k]
                score = h / min(len(qsh), tam)
                if (score, h) > chave:
                    melhor = Sugestao(nid, art, f"literal_{fonte}", round(score, 3), txt[:TRECHO], h)
                    chave = (score, h)
        return melhor

    def ranking(self, texto, normas, n=5, excluir=()):
        """Artigos por BM25 com o peso de quantas vezes cada um já foi cobrado (`excluir`: rótulos que não
        contam no peso, para a avaliação não usar a resposta da própria questão)."""
        q = sorted(set(palavras(texto)))       # soma sempre na mesma ordem (resultado reprodutível)
        achados = [(nid, s) for nid in sorted(normas & self.unidades.keys())
                   if (s := self.bm25[nid][1].somar(q)) is not None]
        topo = max((float(s.max()) for _, s in achados), default=0) or 1
        partes = []             # nota aproximada de cada artigo, só para descartar quem não tem chance
        for nid, s in achados:
            idx = np.flatnonzero(s)
            partes.append((nid, s, idx, s[idx] / topo + self._peso(nid)[idx]))
        if not partes:
            return []
        notas = np.concatenate([p[3] for p in partes])
        # folga: o arredondamento (0,0005 para cada lado) e o desconto da própria questão (`excluir`)
        corte = np.partition(notas, len(notas) - n - len(excluir))[len(notas) - n - len(excluir)] - 0.0011 \
            if len(notas) > n + len(excluir) else -1
        out = []
        for nid, s, idx, nota in partes:
            nomes = self.bm25[nid][0]
            for i in idx[nota >= corte]:
                rot = (nid, nomes[i])
                vezes = self.prior.get(rot, 0) - (rot in excluir)
                out.append((-round(float(s[i]) / topo + PESO_PRIOR * math.log1p(max(vezes, 0)), 3), *rot))
        return [Sugestao(nid, art, "bm25", -s, self.rubrica.get((nid, art))) for s, nid, art in sorted(out)[:n]]

    def _peso(self, nid):
        """Vetor com o peso de quantas vezes cada artigo da lei já foi cobrado."""
        prontos = self.__dict__.setdefault("_pesos", (None, {}))
        if prontos[0] is not self.prior:                # trocaram o `prior` (testes): refaz
            prontos = self._pesos = (self.prior, {})
        if nid not in prontos[1]:
            prontos[1][nid] = np.array([PESO_PRIOR * math.log1p(max(self.prior.get((nid, a), 0), 0))
                                        for a in self.bm25[nid][0]])
        return prontos[1][nid]


def _so_cobrado(con):
    """Filtro SQL (sobre `questao_dispositivo d`) que tira a citação que é só contexto do caso (interpretacao.py);
    vazio se a interpretação ainda não rodou neste banco."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_dispositivo_funcao'").fetchone():
        return ""
    return ("AND NOT EXISTS (SELECT 1 FROM questao_dispositivo_funcao f WHERE f.questao_id = d.questao_id "
            "AND f.seq = d.seq AND f.funcao != 'cobrado')")


def carregar_prior(con):
    """Quantas questões cobram cada artigo, pelo que é certo: citação explícita `ok` (no enunciado ou na
    alternativa certa) e o que você confirmou na revisão. Não usa inferência, para não se reforçar sozinho."""
    prior = Counter()
    try:
        for n, a, k in con.execute(f"""SELECT norma_id, artigo, COUNT(DISTINCT questao_id) FROM questao_dispositivo d
                                       WHERE status='ok' AND artigo IS NOT NULL AND norma_id IS NOT NULL
                                       AND papel IN ('enunciado','correta') {_so_cobrado(con)} GROUP BY 1, 2"""):
            prior[(n, a)] += k
        for n, a, k in con.execute("""SELECT norma_id, artigo, COUNT(*) FROM questao_artigo_revisao r
                                      WHERE decisao='certo' AND NOT EXISTS (SELECT 1 FROM questao_dispositivo d
                                      WHERE d.questao_id=r.questao_id AND d.norma_id=r.norma_id AND d.artigo=r.artigo
                                      AND d.status='ok') GROUP BY 1, 2"""):
            prior[(n, a)] += k
    except sqlite3.OperationalError:        # banco sem as etapas: sem peso
        pass
    return prior


def confirmar(literal, ranking):
    """Marca a transcrição que o BM25 também põe em 1º lugar (dois métodos independentes concordando)."""
    if literal and ranking and (literal.norma_id, literal.artigo) == (ranking[0].norma_id, ranking[0].artigo):
        literal.confirmada = True
    return literal


RESPOSTA_INFORMATIVA = 40       # letras mínimas da alternativa certa para ela apontar um artigo ("Errado" e "I e II" não apontam)
RESPOSTA_SEM_APONTAR = re.compile(r"(?i)^\s*(?:(?:apenas|somente|est[ãa]o)\b.{0,30}\b(?:itens?|afirmativas?|alternativas?|assertivas?|"
                                  r"proposi[çc][õo]es)|(?:os\s+itens|todos|todas|nenhum)\b|[IVX]+\b\s*[,e.–-])")


def contestar(literal, ranking, indice, enunciado, correta, normas):
    """O enunciado transcreve um artigo só para apresentar o tema e a resposta está em outro ("o MP é instituição permanente
    [art. 127]... fazem jus às garantias de" -> vitaliciedade, art. 128). Lidas à mão, em 2026-12-26, 28 das transcrições em que a
    alternativa certa aponta para outros artigos: 1 em cada 4 estava errada, contra menos de 1 em 10 no resto. Também contesta a que não está
    entre os 3 primeiros do BM25. A contestada vira sugestão a revisar."""
    from .interpretacao import negativa
    if literal is None:
        return None
    lab = (literal.norma_id, literal.artigo)
    fora = lab not in [(s.norma_id, s.artigo) for s in ranking[:3]]
    if not fora and len(correta or "") > RESPOSTA_INFORMATIVA and not RESPOSTA_SEM_APONTAR.match(correta) and not negativa(enunciado):
        da_resposta = indice.ranking(correta, normas, 10)
        fora = bool(da_resposta) and lab not in [(s.norma_id, s.artigo) for s in da_resposta]
    literal.contestada = fora
    return literal


def inferir(indice, enunciado, correta, normas, n=3):
    """Sugestões de artigo para uma questão: a melhor transcrição (se houver) e o top-n do BM25."""
    # medido 2026-12-26: dos 16 artigos que mudaram sem os itens errados, 15 passaram para o do item certo e 1 piorou. O reordenador
    # continua lendo o enunciado inteiro: sem os itens ele tinha menos a que se apegar e confirmava 12% a menos, sem errar menos
    enunciado = so_itens_certos(enunciado, correta)
    sugestoes = []
    rank = indice.ranking(f"{enunciado} {correta}", normas, n)
    lit = contestar(confirmar(indice.literal(enunciado, normas), rank), rank, indice, enunciado, correta, normas)
    for s in (lit, indice.literal(correta, normas, "correta")):
        if s and not any((x.norma_id, x.artigo) == (s.norma_id, s.artigo) for x in sugestoes):
            sugestoes.append(s)
    for s in rank:
        if not any((x.norma_id, x.artigo) == (s.norma_id, s.artigo) for x in sugestoes):
            sugestoes.append(s)
    return sugestoes[:n + 2]


def texto_verdadeiro(enunciado, alts, correta, polaridade=None):
    """O texto que diz o que a lei diz: a alternativa certa; mas, se a questão pede a INCORRETA ("exceto", "não
    corresponde"), a certa é a frase falsa e as verdadeiras são as outras."""
    from .interpretacao import negativa
    polaridade = USAR_POLARIDADE if polaridade is None else polaridade
    if correta is None:
        return ""
    if polaridade and len(alts) > 2 and negativa(enunciado):
        return " ".join(t for o, t in sorted(alts.items()) if o != correta)
    return alts.get(correta, "")


_ITENS = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII")
_RESPOSTA_DE_ITENS = re.compile(r"(?i)^[\W]*(?:(?:apenas|somente|s[ãa]o|est[ãa]o|est[áa]|os?|as?|itens?|item|afirma\w+|assertivas?|alternativas?"
                                r"|proposi\w+|verdadeir[oa]s?|cert[oa]s?|corret[oa]s?|e|o\s+que\s+se\s+afirma\s+em|[IVX]+)\b[\W]*)+$")
_FIM_DOS_ITENS = re.compile(r"\s(?=(?:Est[áã]o?\s+(?:corret|cert)|Assinale|[ÉE]\s+correto|Quais|A\s+sequ[êe]ncia|As\s+afirmativas\s+s[ãa]o"
                            r"|Com\s+base|Considerando|Diante|De\s+acordo|S[ãa]o\s+(?:corret|verdadeir))\w*)")


def _partir_itens(texto):
    """(antes, [item I, item II...], comando final) do enunciado com itens; None se não dá para separar com certeza."""
    pos, onde = 0, []
    for r in _ITENS:
        m = re.compile(rf"(?:(?<=^)|(?<=\s)|(?<=[.;:,]))\(?{r}\)?\s*[.\-–—:)]?\s+(?=\S)").search(texto, pos)
        if not m:
            break
        onde.append((m.start(), m.end()))
        pos = m.end()
    marcas = [(m.start(), m.end()) for m in re.finditer(r"\(\s*\)\s*", texto)] if len(onde) < 2 else onde
    if len(marcas) < 2:
        return None
    pedacos = [texto[b:c] for (_, b), c in zip(marcas, [a for a, _ in marcas[1:]] + [len(texto)])]
    fim = _FIM_DOS_ITENS.search(pedacos[-1])
    comando = pedacos[-1][fim.start():] if fim else ""
    if fim:
        pedacos[-1] = pedacos[-1][:fim.start()]
    return (texto[:marcas[0][0]], pedacos, comando) if min(len(x) for x in pedacos) >= 8 else None


def so_itens_certos(enunciado, correta):
    """O enunciado sem os itens que o gabarito dá como errados ("I e III, apenas"; "V – F – V"). O item errado costuma ser a
    transcrição fiel de OUTRO artigo: lido junto, ele elegia o artigo da questão."""
    from .interpretacao import negativa
    correta, enunciado = " ".join((correta or "").split()), enunciado or ""
    vf = re.fullmatch(r"\W*[VFCE](?:\W+(?:e\W+)?[VFCE])+\W*", correta)
    if not correta or len(correta) > 90 or not (vf or _RESPOSTA_DE_ITENS.match(correta)) or negativa(enunciado):
        return enunciado
    partes = _partir_itens(enunciado)
    if not partes:
        return enunciado
    antes, itens, comando = partes
    if vf:
        marcas = re.findall(r"[VFCE]", correta)
        certos = {i for i, x in enumerate(marcas) if x in "VC"} if len(marcas) == len(itens) else set()
    else:
        certos = {_ITENS.index(r) for r in re.findall(r"\b[IVX]+\b", correta) if r in _ITENS}
    if not certos or max(certos) >= len(itens) or len(certos) == len(itens):
        return enunciado
    return " ".join([antes.strip(), *(itens[i].strip() for i in sorted(certos)), comando.strip()]).strip()


USAR_POLARIDADE = False       # medido 2026-11-12: 1º lugar 52,6% -> 52,5% (só 10 das 833 questões de teste pedem a
                              # incorreta: sem ganho medido, fica desligado até haver mais exemplos)


def _carregar(con, polaridade=None, so=None):
    """({questão: (enunciado, resposta certa)}, {questão: leis citadas}). `so`: só o texto destas: o do banco inteiro passa de 1 GB."""
    alts = defaultdict(dict)
    for q, o, t in con.execute("SELECT questao_id, ordem, texto FROM alternativa"):
        if so is None or q in so:
            alts[q][o] = t
    quest = {r[0]: (r[1], texto_verdadeiro(r[1], alts[r[0]], r[2], polaridade))
             for r in con.execute("SELECT id, enunciado, alt_correta_ordem FROM questao") if so is None or r[0] in so}
    return quest, leis_citadas(con)


def leis_citadas(con):
    normas_q = defaultdict(set)
    for q, n in con.execute("SELECT questao_id, norma_id FROM questao_norma"):
        normas_q[q].add(n)
        if n.startswith("ec:"):         # a emenda existe para mudar a Constituição: o artigo cobrado quase sempre é dela
            normas_q[q].add("cf:1988")
    return normas_q


def _sugerir(d, alvo):
    """(sugestões, o 1º artigo de cada lei provável). `alvo`: a questão, as leis dela ou, em `tentar`, as prováveis: o texto vai uma vez só e
    volta só o que se grava, porque são dezenas de milhares de questões em três leis cada."""
    q, normas, quest, alts, tentar = alvo
    if d["ctx"] is not None:
        d["ctx"].quest, d["ctx"].alts = {q: quest}, {q: alts}        # o texto vem com a questão, não copiado em cada processo

    def nas(leis):
        sugestoes = inferir(d["indice"], *quest, leis)
        return sugestoes if d["ctx"] is None else _com_reordenacao(d["ctx"], q, leis, d["modelo"], sugestoes)
    if tentar is None:
        return nas(normas), []
    ok, achados = _a_tentada(*tentar, [((n,), nas({n})) for n in sorted(normas)])
    return ok, [(s.artigo, s.certeza, round(s.cobre, 3), q, s.norma_id) for s in achados]


def classificar_banco(caminho_db, log=print, so_texto=False, indice=None):
    """Sugere o artigo das questões que citam norma com texto baixado mas não citam (ok) o artigo.
    `so_texto`: sem o reordenador (é dele que o reordenador aprende)."""
    con = sqlite3.connect(str(caminho_db))
    con.execute("PRAGMA foreign_keys = ON")
    garantir(con)
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='norma_dispositivo'").fetchone():
        con.close()
        return {"sem_texto_de_lei": 1}
    indice = Indice.usar(con, indice)
    normas_q = leis_citadas(con)
    from .lei_provavel import normas_a_tentar, normas_inferidas
    for q, ns in normas_inferidas(con).items():      # quem não cita lei: procura na lei provável (medida)
        normas_q.setdefault(q, set()).update(ns)
    from .interpretacao import normas_de_contexto, questoes_com_cobrado
    com_artigo = questoes_com_cobrado(con)      # citação que é só contexto do caso não conta (interpretacao.py)
    for q, ns in normas_de_contexto(con).items():    # lei citada só como contexto: procura nas outras
        if normas_q.get(q, set()) - ns:
            normas_q[q] = normas_q[q] - ns
    from . import reranker
    modelo_rr = None if so_texto else reranker.modelo(con)
    con.execute("DELETE FROM questao_artigo_inferido")
    contagem = Counter()
    com_texto = indice.normas
    tentar = {q: ns for q, ns in normas_a_tentar(con).items() if q not in normas_q} if modelo_rr else {}
    procurar = {}
    for (q,) in con.execute("SELECT id FROM questao"):
        leis = tentar[q][0].keys() if q in tentar else normas_q.get(q, set())
        if q not in com_artigo and (normas := leis & com_texto):
            procurar[q] = normas
    ctx = reranker.Contexto(con, indice, procurar) if modelo_rr else None
    quest = ctx.quest if ctx is not None else _carregar(con, so=procurar)[0]
    itens = [(q, normas, quest[q], ctx.alts.get(q, []) if ctx is not None else None, tentar.get(q)) for q, normas in procurar.items()]
    if ctx is not None:
        ctx.so_prever()
    for (q, *_), (sugestoes, achados) in zip(itens, mapear(_sugerir, {"indice": indice, "ctx": ctx, "modelo": modelo_rr}, itens)):
        if q in tentar:         # a lei é só palpite: sem um artigo confirmado, nem ela nem o artigo aparecem
            con.executemany("UPDATE questao_norma_candidata SET artigo=?, certeza=?, cobre=? WHERE questao_id=? AND norma_id=?", achados)
            contagem["lei_confirmada_pelo_artigo"] += bool(sugestoes)
        if ctx is not None:
            contagem["questoes_com_rerank_ok"] += any(s.metodo == "rerank" and s.status == "ok" for s in sugestoes)
        con.executemany("INSERT INTO questao_artigo_inferido VALUES (?,?,?,?,?,?,?,?,?,?)",
                        [(q, k, s.norma_id, s.artigo, s.metodo, s.score, s.status, s.evidencia, VERSAO, s.certeza)
                         for k, s in enumerate(sugestoes)])
        contagem["questoes_com_sugestao"] += bool(sugestoes)
        contagem["questoes_com_artigo_literal_ok"] += any(s.status == "ok" for s in sugestoes)
    con.commit()
    con.close()
    return dict(contagem)


def _a_tentada(leis, exigencias, tentativas):
    """(o artigo confirmado na mais provável das leis em que ele foi procurado, ou nada; o 1º artigo de cada lei). `leis`: {norma: nota}."""
    from .lei_provavel import aceita, lei_do_artigo
    achados = {n: next((s for s in sugestoes if s.certeza is not None), None) for (n,), sugestoes in tentativas}
    melhor = lei_do_artigo([(leis[n], s.certeza, n) for n, s in achados.items() if s])
    do_melhor = next((sugestoes for (n,), sugestoes in tentativas if melhor and n == melhor[2]), [])
    return ([s for s in do_melhor if s.status == "ok" and s.certeza is not None and aceita(exigencias, melhor[0], s.certeza, s.cobre)],
            [s for s in achados.values() if s])


CERTEZA_MINIMA_DA_TRANSCRICAO = 0.50    # o reordenador aponta o mesmo artigo, mas acha improvável: transcrito só para apresentar o tema
CERTEZA_CONTRA_TRANSCRICAO = 0.90       # certeza do reordenador para o artigo dele valer no lugar do transcrito no enunciado


def _pergunta_unica(enunciado, correta):
    """A questão tem uma resposta só, escrita na alternativa certa: não é de itens (I, II, III; V ou F), nem de julgar, nem pede a INCORRETA."""
    from .interpretacao import negativa
    correta = correta or ""
    escrita = re.findall(r"[^\W\d_]{4,}", correta)         # "pregão" também é resposta; "Certo", não
    return (bool(escrita) and not re.fullmatch(r"(?i)\W*(?:certo|errado|verdadeiro|falso)\W*", correta) and not _RESPOSTA_DE_ITENS.match(correta) and _partir_itens(enunciado) is None
            and not negativa(enunciado))


def _com_reordenacao(ctx, q, normas, modelo, sugestoes, n=3):
    """A transcrição `ok` continua em 1º (91% medido); depois vêm os 3 primeiros do reordenador (o 1º é `ok` se a
    confiança nele passa do limiar medido) e as outras transcrições como sugestão.
    Exceção: numa pergunta de resposta única, o enunciado pode transcrever um artigo ("a intervenção assegura a adequação do serviço…") e
    perguntar por outro (o prazo do processo). Se o reordenador, que também lê a resposta, aponta outro artigo, o transcrito vira sugestão."""
    from .reranker import confianca, reordenar
    lista = reordenar(ctx, q, normas, modelo)
    certeza, lista = confianca(lista, len(normas), modelo), lista[:n]
    limiar = modelo.get("limiar")
    rr = [Sugestao(l[0], l[1], "rerank", round(p, 3), ctx.indice.rubrica.get(l), certeza=round(certeza, 3) if i == 0 else None, cobre=x.get("cobre", 0.0),
                   aprovado=(i == 0 and limiar is not None and certeza >= limiar)) for i, (l, p, x) in enumerate(lista)]
    lit_ok = [s for s in sugestoes if s.status == "ok"]
    for s in lit_ok:            # os dois métodos no mesmo artigo: a certeza do reordenador vale para a transcrição (normas_a_tentar exige uma)
        if rr and (s.norma_id, s.artigo) == (rr[0].norma_id, rr[0].artigo):
            s.certeza, s.cobre = rr[0].certeza, rr[0].cobre
    unica = _pergunta_unica(*ctx.quest[q])
    outro = [s for s in lit_ok if s.certeza is None or (unica and s.certeza < CERTEZA_MINIMA_DA_TRANSCRICAO)] if rr else []
    if outro and (unica or outro[0].score < LIMIAR_LITERAL):        # sem resposta única, só a transcrição curta é contestada
        for s in outro:
            s.contestada = True
        lit_ok = [s for s in lit_ok if s.status == "ok"]
        rr[0].aprovado = rr[0].aprovado and (bool(lit_ok) or certeza >= CERTEZA_CONTRA_TRANSCRICAO)
    resto = [s for s in sugestoes if s.metodo.startswith("literal") and s.status != "ok"]
    saida = []
    for s in lit_ok + rr + resto:
        if not any((x.norma_id, x.artigo) == (s.norma_id, s.artigo) for x in saida):
            saida.append(s)
    return saida


def avaliar(caminho_db, log=print, destino=None):
    """Esconde as citações explícitas e mede quanto cada método recupera. Devolve as métricas e, com
    `destino`, grava-as em JSON (o painel mostra a confiança medida a partir dele)."""
    con = sqlite3.connect(str(caminho_db))
    indice = Indice(con)
    quest, normas_q = _carregar(con)
    ouro = defaultdict(set)
    for q, n, a in con.execute(f"""SELECT d.questao_id, d.norma_id, d.artigo FROM questao_dispositivo d
                                   WHERE d.status='ok' AND d.artigo IS NOT NULL AND d.papel IN ('enunciado','correta')
                                   {_so_cobrado(con)}"""):
        if n in indice.normas:              # só o que é cobrado: citação de contexto não é gabarito
            ouro[q].add((n, a))
    con.close()
    lit = {"previsoes": 0, "acertos": 0}
    pos = []
    for q, gold in ouro.items():
        enun, correta = (esconder_citacoes(t) for t in quest[q])
        normas = normas_q[q] & indice.normas
        rank = indice.ranking(f"{enun} {correta}", normas, 10, excluir=gold)
        s = contestar(confirmar(indice.literal(enun, normas), rank), rank, indice, enun, correta, normas)
        if s and s.status == "ok":
            lit["previsoes"] += 1
            lit["acertos"] += (s.norma_id, s.artigo) in gold
        pos.append(next((i for i, s in enumerate(rank) if (s.norma_id, s.artigo) in gold), None))
    n = len(pos) or 1
    m = {"questoes_avaliadas": len(pos),
         "literal_ok_previsoes": lit["previsoes"],
         "literal_ok_precisao": round(lit["acertos"] / max(lit["previsoes"], 1), 3),
         **{f"bm25_top{k}": round(sum(p is not None and p < k for p in pos) / n, 3) for k in (1, 3, 5, 10)}}
    for k, v in m.items():
        log(f"  {k:24} {v}")
    if destino:
        import json
        from datetime import date
        Path(destino).write_text(json.dumps({**m, "medido_em": date.today().isoformat()}, indent=1), encoding="utf-8")
    return m
