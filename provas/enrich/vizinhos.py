"""Artigo pelas questões parecidas já rotuladas (vizinhos mais próximos, kNN). O sistema aprende com as revisões.

Cada questão do mapa com artigo `ok` é um exemplo rotulado. Isso inclui a citação explícita, a transcrição
confiável e o que você confirmou na página de revisão. Uma questão nova parecida com um exemplo (TF-IDF de palavras
e pares de palavras, cosseno) recebe o artigo dele. Isso vale também para as questões que não citam lei nenhuma,
que o resto do detector não alcança. Cada revisão sua vira exemplo novo, e o sistema acerta mais com o uso.

`ok` só com medição, como no resto do projeto. A cada execução, `calibrar` faz a validação deixando um de fora:
cada exemplo, com as citações apagadas, é previsto pelos outros. Depois escolhe o menor limiar de similaridade com
precisão >= 90%, limite inferior de Wilson >= 87% e pelo menos 30 casos. Faz isso em dois grupos: questões
que citam a lei (os vizinhos ficam restritos a ela) e questões que não citam (simulado sem restrição, que é mais
difícil). A regra é uma só, `concorda`: o vizinho e o BM25 (dentro da lei do vizinho) apontam o mesmo artigo.

Essa medição é otimista: os exemplos são questões que citam ou transcrevem o artigo, e as novas não fazem nem uma coisa nem outra.
Medida 0,90 a 0,97, lida à mão acertou 4 em 10. Por isso `confere` exige mais, com o que a leitura de 80 confirmações mostrou
(2026-12-28; ARQUITETURA.md, seção 47):
  - a parecida sozinha, sem o BM25, não confirma nada (a regra `forte`, que existia, saiu);
  - sem lei citada, a lei provável (lei_provavel.py) tem de ser a mesma, com nota >= NOTA_LEI: das 10 erradas, 9 não passavam;
  - se o reordenador leu a questão, ele tem de pôr o mesmo artigo em 1º, com certeza >= CERTEZA_DO_TEXTO. Vale também o que ele achou ao
    procurar na lei só provável (`questao_norma_candidata`), que antes esta etapa não olhava;
  - parecença mínima de 0,25, mesmo que a medição aceite menos (GRADE).

Se a regra não atinge a meta, tudo fica `revisar` e o resultado é só sugestão na página de revisão. A medição fica
na tabela `calibracao_vizinho`, e o painel a mostra.
"""
import math
import sqlite3
from collections import Counter, defaultdict
from datetime import date

from ..paralelo import mapear
from .alinhamento import Indice, _carregar, esconder_citacoes, leis_citadas, palavras
from .vetores import Postos, Vetores, maiores

VERSAO = 3
K = 5                       # vizinhos que votam
MAX_DF = 0.2                # termo presente em mais de 20% dos exemplos não discrimina: fica fora da busca
MIN_SUGERIR = 0.2           # abaixo disso nem vira sugestão
CERTEZA_DO_TEXTO = 0.6      # lidas à mão, abaixo disso a parecida acertou 3 de 5; acima, 14 de 14 (2026-12-28)
NOTA_LEI = 0.5              # nota mínima da lei provável para a parecida valer numa questão que não cita lei
GRADE = [round(0.25 + 0.05 * i, 2) for i in range(14)]     # 0,25 ... 0,90: entre 0,20 e 0,25 a medição passava, mas lidas à mão 34, 7 estavam erradas
META_PRECISAO, META_WILSON, MIN_CASOS = 0.90, 0.87, 30   # Wilson 0,87: margem para o limiar escolhido na mesma amostra

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_artigo_vizinho (
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  norma_id TEXT NOT NULL, artigo TEXT NOT NULL,
  similaridade REAL NOT NULL,          -- cosseno com o vizinho mais parecido que tem esse artigo
  votos REAL NOT NULL,                 -- soma das similaridades dos vizinhos (entre os K) com esse artigo
  vizinho_id TEXT NOT NULL,            -- a questão rotulada mais parecida
  bm25_concorda INTEGER NOT NULL,      -- o BM25 (dentro da lei) põe o mesmo artigo em 1º
  regra TEXT,                          -- com_lei|sem_lei : concorda; NULL = sugestão
  status TEXT NOT NULL CHECK (status IN ('ok','revisar')),
  versao INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS calibracao_vizinho (
  regra TEXT PRIMARY KEY, limiar REAL,  -- com_lei:concorda, sem_lei:concorda; NULL: não atingiu a meta, a regra não dá `ok`
  casos INTEGER, acertos INTEGER, precisao REAL, wilson REAL, exemplos INTEGER, medido_em TEXT
);
"""


def wilson(acertos, n, z=1.96):
    """Limite inferior do intervalo de 95% da proporção (não confia em 10/10 como confia em 300/300)."""
    if not n:
        return 0.0
    p = acertos / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def termos(texto):
    ws = palavras(esconder_citacoes(texto))
    return Counter(ws + [a + "_" + b for a, b in zip(ws, ws[1:])])


def _termos_de(_, texto):
    return termos(texto)


class Base:
    """Exemplos rotulados em memória: vetores TF-IDF normalizados e índice invertido."""

    def __init__(self, textos, rotulos):
        self.rotulos = rotulos                          # q -> {(norma, artigo)}
        qs = [q for q in rotulos if q in textos]
        brutos = dict(zip(qs, mapear(_termos_de, None, [textos[q] for q in qs])))
        self.n = len(brutos)
        self.df = Counter(w for v in brutos.values() for w in v)
        self.idf = {w: math.log((self.n + 1) / (d + 1)) + 1 for w, d in self.df.items()}
        self.vetores = Vetores((q, self.pesar(v)) for q, v in brutos.items())
        self._prontos = {}                              # vizinhas de cada exemplo: mais de uma calibração as usa
        self.nomes = list(self.vetores)
        self.posicao = {q: i for i, q in enumerate(self.nomes)}
        listas = defaultdict(list)
        for i, p in enumerate(self.vetores.values()):
            for w, x in p.items():
                if self.df[w] <= MAX_DF * self.n:
                    listas[w].append((i, x))
        del brutos
        self.postos = Postos(listas, self.n)

    def so_prever(self):
        """Solta os vetores dos exemplos: só a calibração precisa deles, e iriam copiados para cada processo."""
        self.vetores, self._prontos = Vetores(()), {}

    def pesar(self, contagem):
        novo = math.log(self.n + 1) + 1
        p = {w: (1 + math.log(f)) * self.idf.get(w, novo) for w, f in contagem.items()}
        norma = math.sqrt(sum(x * x for x in p.values())) or 1
        return {w: x / norma for w, x in p.items()}

    def vizinhos(self, vetor, excluir=None):
        proprio = excluir is not None and getattr(vetor, "de", None) == excluir
        if proprio and excluir in self._prontos:
            return self._prontos[excluir]
        s = self.postos.somar(vetor, list(vetor.values()))
        if s is not None and excluir in self.posicao:
            s[self.posicao[excluir]] = 0
        saida = [(self.nomes[i], x) for i, x in maiores(s, K, self.nomes.__getitem__)]
        if proprio:
            self._prontos[excluir] = saida
        return saida

    def prever(self, vetor, normas=None, excluir=None):
        """(rótulo, similaridade, votos, vizinho) ou None. Com `normas`, só rótulos dessas leis."""
        voto, melhor = defaultdict(float), {}
        for q2, s in self.vizinhos(vetor, excluir):
            for rot in self.rotulos[q2]:
                if normas and rot[0] not in normas:
                    continue
                voto[rot] += s
                if s > melhor.get(rot, (0, None))[0]:
                    melhor[rot] = (s, q2)
        if not voto:
            return None
        rot = max(sorted(voto, key=repr), key=lambda r: (voto[r], melhor[r][0]))      # empate: sempre o mesmo
        return rot, melhor[rot][0], voto[rot], melhor[rot][1]


def concorda_bm25(indice, texto, rot, normas=None, excluir=()):
    """O BM25 põe `rot` em 1º? Nas leis citadas pela questão ou, se ela não cita nenhuma, na lei do rótulo."""
    alvo = (normas or {rot[0]}) & indice.normas
    if rot[0] not in alvo:
        return False
    r = indice.ranking(esconder_citacoes(texto), alvo, 1, excluir=excluir)
    return bool(r) and (r[0].norma_id, r[0].artigo) == rot


def _escolher(casos, filtro, grade=GRADE):
    """Menor limiar da grade que bate a meta. Sem nenhum, devolve a medição geral com limiar None."""
    for lim in grade:
        sel = [c for c in casos if c[0] >= lim and filtro(c)]
        ac = sum(c[2] for c in sel)
        if len(sel) >= MIN_CASOS and ac / len(sel) >= META_PRECISAO and wilson(ac, len(sel)) >= META_WILSON:
            return {"limiar": lim, "casos": len(sel), "acertos": ac, "precisao": round(ac / len(sel), 3),
                    "wilson": round(wilson(ac, len(sel)), 3)}
    sel = [c for c in casos if filtro(c)]
    ac = sum(c[2] for c in sel)
    return {"limiar": None, "casos": len(sel), "acertos": ac, "precisao": round(ac / len(sel), 3) if sel else None,
            "wilson": round(wilson(ac, len(sel)), 3)}


def _caso(d, item):
    """(similaridade, concorda, acertou) de um exemplo previsto pelos outros, ou None."""
    grupo, q = item
    base, indice = d["base"], d["indice"]
    normas = (d["normas_q"].get(q, set()) & indice.normas) if grupo == "com_lei" else None
    if grupo == "com_lei" and not normas:
        return None
    p = base.prever(base.vetores[q], normas, excluir=q)
    if not p or p[1] < MIN_SUGERIR:
        return None
    return p[1], concorda_bm25(indice, d["textos"][q], p[0], normas, excluir=base.rotulos[q]), p[0] in base.rotulos[q]


def calibrar(base, indice, textos, normas_q):
    """Validação deixando um de fora, em dois grupos, cada um como a previsão roda de verdade:
    com_lei  a questão cita a lei: vizinhos só dessa lei e BM25 nas leis citadas;
    sem_lei  simula a questão que não cita lei: vizinhos de qualquer lei e BM25 na lei do vizinho (mais difícil)."""
    regras = {}
    for grupo in ("com_lei", "sem_lei"):
        dados = {"base": base, "indice": indice, "normas_q": normas_q, "textos": {q: textos[q] for q in base.vetores}}
        casos = [c for c in mapear(_caso, dados, [(grupo, q) for q in base.vetores]) if c]
        regras[f"{grupo}:concorda"] = _escolher(casos, lambda c: c[1])
    return regras


def _rotulos(con):
    rot = defaultdict(set)
    for q, n, a in con.execute("""SELECT questao_id, norma_id, artigo FROM questao_artigo
                                  WHERE status='ok' AND fonte NOT IN ('inferido_vizinho', 'inferido_rerank', 'inferido_apoio')"""):
        rot[q].add((n, a))
    return rot


def confere(rot, com_lei, provavel, do_texto):
    """As outras etapas confirmam o artigo da parecida? `provavel`: (lei, nota, status) de lei_provavel.py; `do_texto`: (artigo, certeza) do 1º do
    reordenador na lei dela."""
    if do_texto and (do_texto[0] != rot or do_texto[1] < CERTEZA_DO_TEXTO):
        return False
    if com_lei:
        return True
    lei, nota, status = provavel or (None, None, None)
    return lei == rot[0] and (status == "ok" if nota is None else nota >= NOTA_LEI)


def _prever(d, alvo):
    """(normas citadas com texto, previsão, o BM25 concorda) de uma questão sem artigo."""
    texto, normas = alvo
    p = d["base"].prever(d["base"].pesar(termos(texto)), normas or None)
    if not p or p[1] < MIN_SUGERIR:
        return None
    return normas, p, concorda_bm25(d["indice"], texto, p[0], normas or None)


def executar(caminho_db, log=print, indice=None):
    """Calibra e prevê o artigo das questões sem artigo `ok` que são (ou podem ser) jurídicas."""
    con = sqlite3.connect(str(caminho_db))
    con.execute("PRAGMA foreign_keys = ON")
    from .mapa import _garantir_etapas
    _garantir_etapas(con)
    con.executescript(ESQUEMA)
    from . import interpretacao
    con.executescript(interpretacao.ESQUEMA)
    rotulos = _rotulos(con)
    if len(rotulos) < MIN_CASOS or not con.execute("SELECT 1 FROM norma_dispositivo LIMIT 1").fetchone():
        con.execute("DELETE FROM questao_artigo_vizinho")
        con.commit()
        con.close()
        return {"exemplos": len(rotulos), "sem_base": 1}
    normas_q = leis_citadas(con)
    candidatas = {r[0] for r in con.execute("SELECT questao_id FROM questao_juridica WHERE nivel != 'nao'")} | set(normas_q)
    textos = {q: f"{e} {c}" for q, (e, c) in _carregar(con, so={*candidatas, *rotulos})[0].items()}
    base = Base(textos, rotulos)
    indice = Indice.usar(con, indice)
    regras = calibrar(base, indice, textos, normas_q)
    hoje = date.today().isoformat()
    con.execute("DELETE FROM calibracao_vizinho")
    con.executemany("INSERT INTO calibracao_vizinho VALUES (?,?,?,?,?,?,?,?)",
                    [(r, m["limiar"], m["casos"], m["acertos"], m["precisao"], m["wilson"], base.n, hoje)
                     for r, m in regras.items()])
    for r, m in regras.items():
        log(f"  regra {r:17} limiar {m['limiar']}  precisão {m['precisao']} em {m['casos']} (Wilson {m['wilson']})")
    # quem já tem artigo `ok` de outra fonte ou cita o artigo (o mapa usa a citação, mesmo `revisar`) fica de fora
    com_ok = {r[0] for r in con.execute(
        "SELECT questao_id FROM questao_artigo WHERE status='ok' AND fonte != 'inferido_vizinho'")}
    # (a citação que é só contexto do caso não conta: a questão pode receber o artigo da parecida)
    com_ok |= {r[0] for r in con.execute(
        """SELECT DISTINCT d.questao_id FROM questao_dispositivo d LEFT JOIN questao_dispositivo_funcao f
           ON f.questao_id = d.questao_id AND f.seq = d.seq
           WHERE d.artigo IS NOT NULL AND d.norma_id IS NOT NULL AND COALESCE(f.funcao, 'cobrado') = 'cobrado'""")}
    linhas, contagem = [], Counter()
    alvos = [q for q in candidatas if q not in com_ok and q in textos]
    base.so_prever()
    provavel = {q: (n, nota, st) for q, n, nota, st in con.execute("SELECT questao_id, norma_id, nota, status FROM questao_norma_inferida")}
    do_texto = {}
    for q, n, a, c in con.execute("SELECT questao_id, norma_id, artigo, certeza FROM questao_artigo_inferido WHERE metodo = 'rerank' ORDER BY questao_id, rank"):
        do_texto.setdefault(q, ((n, a), c or 0.0))
    tentados = {(q, n): ((n, a), c) for q, n, a, c in con.execute(
        "SELECT questao_id, norma_id, artigo, certeza FROM questao_norma_candidata WHERE certeza IS NOT NULL")}
    itens = [(textos[q], normas_q.get(q, set()) & indice.normas) for q in alvos]
    for q, previsto in zip(alvos, mapear(_prever, {"base": base, "indice": indice}, itens)):
        if previsto is None:
            continue
        normas, (rot, sim, votos, viz), conc = previsto
        grupo = "com_lei" if normas else "sem_lei"
        limiar, regra = regras[f"{grupo}:concorda"]["limiar"], None
        if limiar is not None and conc and sim >= limiar:
            if confere(rot, bool(normas), provavel.get(q), do_texto.get(q) or tentados.get((q, rot[0]))):
                regra = f"{grupo}:concorda"
            else:
                contagem["barradas_pelas_outras_etapas"] += 1
        status = "ok" if regra else "revisar"
        linhas.append((q, rot[0], rot[1], round(sim, 3), round(votos, 3), viz, int(conc), regra, status, VERSAO))
        contagem[f"{status}{'_sem_lei_citada' if not normas else ''}"] += 1
    with con:
        con.execute("DELETE FROM questao_artigo_vizinho")
        con.executemany("INSERT INTO questao_artigo_vizinho VALUES (?,?,?,?,?,?,?,?,?,?)", linhas)
    con.close()
    return {"exemplos": base.n, **dict(contagem)}
