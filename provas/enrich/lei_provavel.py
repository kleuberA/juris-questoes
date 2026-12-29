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

Terceira regra, `comparacao` (2026-12-23): a questão também é comparada com o texto de TODAS as leis baixadas
(`TextoDasLeis`, BM25 sobre todos os artigos). Uma regressão logística junta essa nota com os votos das parecidas e a
frequência da lei na disciplina, e dá a probabilidade de cada lei candidata. O limiar sai de validação cruzada com o
concurso inteiro de um lado só. Quando ela bate a meta, substitui as outras duas, que ficam para banco pequeno ou sem
texto de lei (ARQUITETURA.md, seção 35).

A lei `ok` entra no mapa por lei (mapa.questao_lei, fonte `inferida`) e na busca do artigo (enrich/alinhamento:
o BM25 e a transcrição procuram nessa lei, sempre como sugestão `revisar`, salvo a transcrição longa).
"""
import math
import random
import sqlite3
from collections import Counter, defaultdict
from datetime import date

from ..paralelo import mapear
from .alinhamento import esconder_citacoes, palavras
from .texto_juridico import contexto
from .vetores import Postos, maiores
from .vigencia import anos_das_provas, fora_do_tempo
from .vizinhos import MIN_CASOS, MIN_SUGERIR, Base, _escolher, termos

VERSAO = 3
EXCLUIR = ("sv:", "sumula")       # súmula não é lei: não vira rótulo de "lei da questão"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_norma_inferida (
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  norma_id TEXT NOT NULL,
  similaridade REAL NOT NULL, votos REAL NOT NULL,
  vizinho_id TEXT NOT NULL,           -- a questão rotulada mais parecida com essa lei
  status TEXT NOT NULL CHECK (status IN ('ok','revisar')),
  versao INTEGER NOT NULL,
  regra TEXT,                         -- comparacao | votos | disciplina | NULL (sugestão)
  nota REAL                           -- probabilidade dada pela regra `comparacao`
);
CREATE TABLE IF NOT EXISTS questao_norma_candidata (   -- as leis mais prováveis de quem não cita lei: onde o artigo é procurado
  questao_id TEXT NOT NULL REFERENCES questao(id) ON DELETE CASCADE,
  norma_id TEXT NOT NULL, nota REAL NOT NULL,
  artigo TEXT, certeza REAL, cobre REAL,       -- o que a busca achou nela (alinhamento.classificar_banco)
  PRIMARY KEY (questao_id, norma_id)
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


def _caso(d, q):
    p = d["base"].prever(d["base"].vetores[q], excluir=q)
    if not p or p[1] < MIN_SUGERIR / 2:
        return None
    disc = d["disc"]
    conc = bool(disc) and concorda_disciplina(disc, q, p[0], tirar=d["base"].rotulos[q])
    return p[2], conc, p[0] in d["base"].rotulos[q]


def calibrar(base, disc=None, casos=None):
    """A confiança é a soma das similaridades dos vizinhos (entre os K) que têm a lei: vários vizinhos
    concordando valem mais que um só muito parecido. Medido 2026-11-08 (6.503 exemplos): votos >= 0,5 dá 91,1%
    em 1.905; a similaridade do melhor vizinho >= 0,35 dava 90,9% em só 618.
    Devolve {'votos': medição, 'disciplina': medição}; a de disciplina é só dos casos que a de votos não cobre."""
    if casos is None:
        casos = [_caso({"base": base, "disc": disc}, q) for q in base.vetores]
    casos = [c for c in casos if c]
    votos = _escolher(casos, lambda c: True, GRADE_VOTOS)
    lim = votos["limiar"] if votos["limiar"] is not None else float("inf")
    resto = [c for c in casos if c[0] < lim]
    return {"votos": votos, "disciplina": _escolher(resto, lambda c: c[1], GRADE_DISCIPLINA)}


class TextoDasLeis:
    """BM25 da questão contra os artigos de todas as leis baixadas, com o idf do conjunto."""

    def __init__(self, con, k1=1.2, b=0.75):
        docs, vistos = defaultdict(list), set()
        try:
            linhas = con.execute("SELECT norma_id, artigo, texto, rubrica, secao FROM norma_dispositivo ORDER BY norma_id, seq")
        except sqlite3.OperationalError:       # nenhuma lei baixada
            linhas = ()
        for n, a, texto, rubrica, secao in linhas:
            docs[(n, a)] += palavras(texto)
            if (n, a) not in vistos:
                vistos.add((n, a))
                docs[(n, a)] += palavras(rubrica) * 3 + palavras(secao)
        self.leis = {n for n, _ in docs}
        self.artigos = list(docs)
        tf = [Counter(docs[k]) for k in self.artigos]
        tam = [sum(t.values()) for t in tf]
        total = len(tf)
        media = sum(tam) / max(total, 1)
        df = Counter(w for t in tf for w in t)
        listas = defaultdict(list)
        for i, t in enumerate(tf):
            for w, f in t.items():
                if df[w] <= MAX_DF_LEI * total + 5:      # palavra que está em todo artigo só custa tempo
                    idf = math.log(1 + (total - df[w] + 0.5) / (df[w] + 0.5))
                    listas[w].append((i, idf * f * (k1 + 1) / (f + k1 * (1 - b + b * tam[i] / media))))
        self.postos = Postos(listas, total)

    def notas(self, ws, n=20):
        """{lei: (nota do melhor artigo, soma das notas dela entre os n primeiros)}."""
        saida = {}
        for i, x in maiores(self.postos.somar(ws), n):
            m, soma = saida.get(self.artigos[i][0], (0.0, 0.0))
            saida[self.artigos[i][0]] = (max(m, x), soma + x)
        return saida


MAX_DF_LEI = 0.15
CANDIDATAS = 3                  # leis que cada pista (parecidas, texto) indica para o modelo escolher
MAX_TREINO = 2500               # questões por ajuste: mais que isso só deixa lento
SINAIS_LEI = ("votos", "votos_dif", "parecida", "texto", "texto_dif", "texto_medio", "texto_parte", "disciplina",
              "concordam", "tem_texto", "disciplina_rotuladas")


def _candidatas(base, disc, leis, q, vetor, texto, excluir=None):
    """[(lei, sinais, vizinha mais parecida)] das leis que as questões parecidas ou o texto das leis apontam."""
    ws = sorted(set(palavras(esconder_citacoes(texto))))
    notas = leis.notas(ws)
    votos, melhor = defaultdict(float), {}
    for q2, s in base.vizinhos(vetor, excluir):
        for lei, _ in base.rotulos[q2]:
            votos[lei] += s
            if s > melhor.get(lei, (0, None))[0]:
                melhor[lei] = (s, q2)
    conta = disc.conta.get(disc.de.get(q)) or {}
    propria = {r[0] for r in base.rotulos[excluir]} if excluir else set()
    total = sum(conta.values()) - len(propria)
    soma = sum(x[1] for x in notas.values()) or 1
    por_votos = sorted(votos, key=lambda n: (-votos[n], n))
    por_texto = sorted(notas, key=lambda n: (-notas[n][0], n))
    saida = []
    for lei in sorted({*por_votos[:CANDIDATAS], *por_texto[:CANDIDATAS]}):
        v, (t, parte) = votos.get(lei, 0.0), notas.get(lei, (0.0, 0.0))
        outro_v = max((votos[n] for n in por_votos[:2] if n != lei), default=0.0)
        outro_t = max((notas[n][0] for n in por_texto[:2] if n != lei), default=0.0)
        saida.append((lei, {
            "votos": v, "votos_dif": v - outro_v, "parecida": melhor.get(lei, (0.0,))[0],
            "texto": t / 50, "texto_dif": (t - outro_t) / 20, "texto_medio": t / max(len(ws), 1), "texto_parte": parte / soma,
            "disciplina": (conta.get((lei, ""), 0) - (lei in propria)) / total if total > 0 else 0.0,
            "concordam": float(t > outro_t and v > outro_v), "tem_texto": float(lei in leis.leis),
            "disciplina_rotuladas": math.log1p(max(total, 0)) / 5}, melhor.get(lei, (0.0, None))))
    return saida


def _de_exemplo(d, alvo):
    """(caso para as regras simples, candidatas para o modelo): as duas usam as mesmas vizinhas, procuradas uma vez só."""
    q, texto = alvo
    return _caso(d, q), _candidatas(d["base"], d["disc"], d["leis"], q, d["base"].vetores[q], texto, excluir=q) if d["leis"] else []


def _de_nova(d, alvo):
    """([(nota, lei)] das melhores leis com texto, (nota, lei, sinais, vizinha) da melhor de todas). Só o que se usa: os sinais de todas as
    leis de todas as questões, juntos, eram o maior gasto de memória da etapa."""
    from .reranker import prob
    q, texto, anos = alvo
    candidatas = [c for c in _candidatas(d["base"], d["disc"], d["leis"], q, d["base"].pesar(termos(texto)), texto) if not fora_do_tempo(c[0], anos)]
    notas = sorted(((prob(x, d["modelo"]), lei, x, viz) for lei, x, viz in candidatas), key=lambda e: e[:2], reverse=True)
    return [e[:2] for e in notas if e[1] in d["leis"].leis][:TENTAR_LEIS], notas[0] if notas else None


def calibrar_comparacao(base, grupos, concurso):
    """(modelo, medição): cada exemplo, com a citação apagada, é previsto por um modelo que não viu o concurso dele."""
    from .reranker import ajustar, prob
    certa = {q: next(iter(base.rotulos[q]))[0] for q in grupos}

    def ajuste(qs):
        qs = sorted(qs)
        if len(qs) > MAX_TREINO:
            qs = random.Random(0).sample(qs, MAX_TREINO)
        return ajustar([(x, int(lei == certa[q])) for q in qs for lei, x, _ in grupos[q]], nomes=SINAIS_LEI)

    medidas = []
    for semente in (1, 2):
        concursos = sorted({concurso.get(q, "") for q in grupos})
        random.Random(semente).shuffle(concursos)
        parte = {c: i % 5 for i, c in enumerate(concursos)}
        casos = []
        for f in range(5):
            fora = [q for q in grupos if parte[concurso.get(q, "")] == f and grupos[q]]
            dentro = [q for q in grupos if parte[concurso.get(q, "")] != f and grupos[q]]
            if not fora or not dentro:
                continue
            m = ajuste(dentro)
            for q in fora:
                p, lei = max((prob(x, m), lei) for lei, x, _ in grupos[q])
                casos.append((p, True, lei == certa[q]))
        medidas.append(_escolher(casos, lambda c: True, GRADE_COMPARACAO))
    if any(m["limiar"] is None for m in medidas):
        return None, next(m for m in medidas if m["limiar"] is None)
    return ajuste([q for q in grupos if grupos[q]]), max(medidas, key=lambda m: m["limiar"])


# A validação cruzada usa quem CITA a lei. Lida à mão, a questão que não cita nenhuma é mais difícil: no limiar dela
# (0,68, quando a grade começava em 0,50) a precisão caiu de 90% para 80% (70 lidas). Por isso o piso, a exigência de ser de Direito e de a lei ter texto.
PISO_COMPARACAO = 0.90
SUGERIR_COMPARACAO = 0.3        # abaixo disto nem como sugestão
# A lei abaixo do limite não vale sozinha, mas pode ser PROCURADA: se um artigo dela passa de uma certeza alta, são duas evidências (as parecidas
# apontam a lei; o texto do artigo casa com a questão). ARQUITETURA.md, seções 46 e 51. Cada linha: (nota da lei, certeza do artigo, `cobre` dele),
# todos mínimos; basta passar em uma. Medidas em 266 questões lidas à mão: 118 certas em 124 (95%). A primeira escolha, feita em 152, dava 96% nelas
# e 87% nas 60 lidas depois: por isso qualquer mudança aqui pede uma leitura nova.
ACEITA = ((0.70, 0.88, 0.25), (0.30, 0.92, 0.45), (0.10, 0.95, 0.30), (0.0, 0.97, 0.45))
# a questão que o filtro deixou em dúvida se é de Direito: lidas 51 com artigo de certeza alta, 1 erro em 8 com a nota abaixo de 0,85 e 2 em 43 acima
ACEITA_EM_DUVIDA = ((0.85, 0.90, 0.25), (0.0, 0.97, 0.45))
TENTAR_LEIS = 3                  # em quantas leis prováveis o artigo é procurado
PESO_DO_ARTIGO = 0.5             # ao escolher entre elas, quanto conta a certeza do artigo perto da nota da lei
GRADE_COMPARACAO = [round(PISO_COMPARACAO + 0.02 * i, 2) for i in range(5)]     # 0,90 ... 0,98


def executar(caminho_db, log=print):
    con = sqlite3.connect(str(caminho_db))
    con.execute("PRAGMA foreign_keys = ON")
    from .mapa import _garantir_etapas
    _garantir_etapas(con)
    if "regra" not in {r[1] for r in con.execute("PRAGMA table_info(questao_norma_inferida)")}:
        con.execute("ALTER TABLE questao_norma_inferida ADD COLUMN regra TEXT")     # tabela de antes da regra 2
    if "nota" not in {r[1] for r in con.execute("PRAGMA table_info(questao_norma_inferida)")}:
        con.execute("ALTER TABLE questao_norma_inferida ADD COLUMN nota REAL")
    rotulos = _rotulos(con)
    if len(rotulos) < MIN_CASOS:
        con.execute("DELETE FROM questao_norma_inferida")
        con.commit()
        con.close()
        return {"exemplos": len(rotulos), "sem_base": 1}
    com_lei = {r[0] for r in con.execute("""SELECT DISTINCT questao_id FROM questao_norma_papel
                                            WHERE papel IN ('enunciado', 'apoio', 'correta')""")}
    candidatas = {r[0] for r in con.execute("SELECT questao_id FROM questao_juridica WHERE nivel != 'nao'")} - com_lei
    usadas = {*candidatas, *rotulos}            # só o texto destas fica na memória
    textos = {}
    alts = defaultdict(dict)
    for q, o, t in con.execute("SELECT questao_id, ordem, texto FROM alternativa"):
        if q in usadas:
            alts[q][o] = t
    for q, e, c, apoio in con.execute("SELECT id, enunciado, alt_correta_ordem, texto_apoio FROM questao"):
        if q in usadas:
            textos[q] = f"{contexto(apoio)} {e} {alts[q].get(c, '') if c is not None else ''}"
    del alts
    base = Base(textos, rotulos)
    disc = Disciplinas(con, rotulos)
    leis = TextoDasLeis(con)
    exemplos = mapear(_de_exemplo, {"base": base, "disc": disc, "leis": leis if leis.leis else None},
                      [(q, textos[q]) for q in base.vetores])
    regras = calibrar(base, disc, [c for c, _ in exemplos])
    modelo = None
    if leis.leis:
        concurso = dict(con.execute("""SELECT a.questao_id, MIN(k.concurso_id) FROM aplicacao a
                                       JOIN caderno k ON k.id = a.caderno_id GROUP BY 1"""))
        modelo, regras["comparacao"] = calibrar_comparacao(base, {q: g for q, (_, g) in zip(base.vetores, exemplos)}, concurso)
    con.execute("DELETE FROM calibracao_lei_provavel")
    for nome, m in regras.items():
        con.execute("INSERT INTO calibracao_lei_provavel VALUES (?,?,?,?,?,?,?,?)",
                    (nome, m["limiar"], m["casos"], m["acertos"], m["precisao"], m["wilson"], base.n,
                     date.today().isoformat()))
        log(f"  lei provável, regra {nome:10}: nota >= {m['limiar']}  precisão {m['precisao']} em {m['casos']}"
            f" (Wilson {m['wilson']}), {base.n} exemplos")
    lim_votos, lim_disc = regras["votos"]["limiar"], regras["disciplina"]["limiar"]
    # quem virou de Direito por copiar a lei (enrich/copia.py) já tem o artigo; contar aqui mexia no corte do reordenador (0,850 para 0,841)
    de_direito = {r[0] for r in con.execute("SELECT questao_id FROM questao_juridica WHERE nivel = 'sim' AND regra IS NOT 'copia_da_lei'")}
    linhas, tentar, contagem = [], [], Counter()
    alvos = [q for q in candidatas if q in textos]
    prontas = {}
    if modelo is not None:
        base.so_prever()
        anos = anos_das_provas(con)
        prontas = dict(zip(alvos, mapear(_de_nova, {"base": base, "disc": disc, "leis": leis, "modelo": modelo}, [(q, textos[q], anos.get(q)) for q in alvos])))
    for q in alvos:
        if modelo is not None:
            # uma regra só: a medição do modelo já cobre os casos que as outras duas pegariam
            melhores, escolhida = prontas[q]
            tentar += [(q, lei, round(nota, 3)) for nota, lei in melhores]
            if escolhida is None or escolhida[0] < SUGERIR_COMPARACAO:
                continue
            nota, norma, x, (sim, viz) = escolhida
            certa = nota >= regras["comparacao"]["limiar"] and q in de_direito and norma in leis.leis
            regra = "comparacao" if certa else None
            linhas.append((q, norma, round(sim, 3), round(x["votos"], 3), viz or "", "ok" if regra else "revisar", VERSAO, regra,
                           round(nota, 3)))
            contagem[f"ok_{regra}" if regra else "revisar"] += 1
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
        linhas.append((q, norma, round(sim, 3), round(votos, 3), viz, status, VERSAO, regra, None))
        contagem[f"ok_{regra}" if regra else "revisar"] += 1
    with con:
        con.execute("DELETE FROM questao_norma_inferida")
        con.executemany("INSERT INTO questao_norma_inferida VALUES (?,?,?,?,?,?,?,?,?)", linhas)
        con.execute("DELETE FROM questao_norma_candidata")
        con.executemany("INSERT INTO questao_norma_candidata (questao_id, norma_id, nota) VALUES (?,?,?)", tentar)
    con.close()
    return {"exemplos": base.n, **dict(contagem)}


def normas_inferidas(con):
    """{questão: {norma}} com a lei provável `ok` (para a busca do artigo)."""
    try:
        return {q: {n} for q, n in con.execute(
            "SELECT questao_id, norma_id FROM questao_norma_inferida WHERE status = 'ok'")}
    except sqlite3.OperationalError:        # banco de antes desta etapa
        return {}


def normas_a_tentar(con):
    """{questão: ({norma: nota da lei}, exigências)} de quem não tem lei certa: as leis mais prováveis, em que o artigo é procurado. Só vale se um
    artigo for confirmado, e quanto mais fraca a lei, mais certo ele tem de ser (`ACEITA`)."""
    saida = {}
    try:
        for q, n, nota, nivel in con.execute(
                """SELECT c.questao_id, c.norma_id, c.nota, CASE WHEN j.regra = 'copia_da_lei' THEN 'revisar' ELSE j.nivel END FROM questao_norma_candidata c JOIN questao_juridica j ON j.questao_id = c.questao_id
                   WHERE j.nivel IN ('sim', 'revisar') AND NOT EXISTS (SELECT 1 FROM questao_norma_inferida i
                   WHERE i.questao_id = c.questao_id AND i.status = 'ok') ORDER BY 1, 2"""):
            saida.setdefault(q, ({}, ACEITA if nivel == "sim" else ACEITA_EM_DUVIDA))[0][n] = nota
    except sqlite3.OperationalError:        # banco de antes desta etapa
        return {}
    return saida


def aceita(exigencias, nota, certeza, cobre):
    return any(nota >= n and certeza >= c and cobre >= k for n, c, k in exigencias)


def _chance(p):
    p = min(max(p, 0.001), 0.999)
    return math.log(p / (1 - p))


def lei_do_artigo(tentativas):
    """Entre [(nota da lei, certeza do 1º artigo dela, ...)], a melhor: a lei que as questões parecidas apontam E que tem um artigo que casa. Medido
    em 1.500 questões com a citação apagada: a lei certa sai em 88,9% delas; só pela nota da lei, em 87,1%."""
    return max(tentativas, key=lambda t: _chance(t[0]) + PESO_DO_ARTIGO * _chance(t[1]), default=None)
