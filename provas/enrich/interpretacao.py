"""Função de cada artigo citado no enunciado: é o que a questão COBRA ou só CONTEXTO do caso?

Citar não é cobrar. Lendo 150 questões com artigo citado no enunciado (avaliacao/funcao_citacao_a.csv), cerca
de 1 em 3 citava um artigo que não é o assunto da pergunta:

  "Antônio foi denunciado pelo roubo (art. 157 do CP)... De acordo com o CPP, a decisão do juiz está"
        o 157 tipifica o fato; a questão cobra o Código de Processo Penal.
  "o art. 138 do Código Civil dispõe que '...'. Relativamente aos defeitos do negócio jurídico, assinale"
        a alternativa certa transcreve o art. 144: o 138 é a introdução do tema.
  "A Lei nº 10.257/2001 regulamenta os arts. 182 e 183 da Constituição..."
        os artigos da CF só apresentam a lei.
  "Com base nos artigos 37 a 42 da Constituição..."
        uma faixa de 6 artigos, e a resposta está em um só deles.

Cada citação do enunciado (ou do texto de apoio) recebe uma função:

  cobrado   o padrão. Também é sempre `cobrado` se a citação está no comando da questão ("Segundo o art. 12 do
            Decreto..., assinale"), num item da questão ("III. O art. 26 da LINDB permite..."), ou se a
            alternativa certa cita o mesmo artigo.
  contexto  (motivo)
            tipificacao     o artigo dá nome ao fato do caso: "crime de furto (art. 155 do CP)", "conduta
                            tipificada no art. 11", "incurso nas penas do art. 244-B". Só vale se a pergunta não
                            fala do crime: com "o crime", ou com o nome do crime no comando ou na resposta, ele é o
                            cobrado ("tráfico privilegiado (art. 33, § 4º)... O tráfico privilegiado não é hediondo").
            outra_lei       o comando pergunta por outra lei ("De acordo com o Código de Processo Penal").
            resposta_outro  a alternativa certa transcreve outro artigo da mesma lei (>= 4 trincas, >= 50%).
            regulamenta     "regulamenta os arts. 182 e 183".
            referida_outra  o comando pergunta pelo "referido ato", e a última norma citada antes dele é outra ("a CF, em seu
                            art. 225, impõe... o CNJ editou a Resolução nº 400/2021. De acordo com o referido ato").
  faixa     artigo de uma faixa ("arts. 37 a 42") que o texto não aponta. O apontado pelo vocabulário da questão (BM25
            só entre os artigos da faixa) fica `cobrado`.

`contexto` e `faixa` continuam no mapa, mas como `revisar` (aparecem na página de revisão e no mapa com
"incluir sugestões"), e a questão volta a passar pela inferência de artigo (enrich/alinhamento.py). Assim o artigo
que ela de fato cobra pode ser encontrado.

Medição: `avaliar` compara com os rótulos feitos à mão em avaliacao/funcao_citacao_*.csv (a = amostra usada para
escrever as regras, b = amostra nova para medir). Números em ARQUITETURA.md, seção 26.
"""
import csv
import json
import math
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

from .alinhamento import Indice, esconder_citacoes, palavras
from .normas import mencoes_de_normas

VERSAO = 2

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_dispositivo_funcao (
  questao_id TEXT NOT NULL REFERENCES questao(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,                 -- a linha de questao_dispositivo
  funcao TEXT NOT NULL CHECK (funcao IN ('cobrado', 'contexto', 'faixa')),
  motivo TEXT NOT NULL,
  versao INTEGER NOT NULL,
  PRIMARY KEY (questao_id, seq)
);
CREATE TABLE IF NOT EXISTS questao_norma_contexto (   -- lei citada só como contexto do caso
  questao_id TEXT NOT NULL REFERENCES questao(id) ON DELETE CASCADE,
  norma_id TEXT NOT NULL,
  PRIMARY KEY (questao_id, norma_id)
);
"""

JANELA = 100                    # caracteres antes da citação olhados para o contexto

CRIME = re.compile(r"(?i)\b(?:crimes?|delitos?|contraven\w+|atos? infraciona\w+|infra[çc][õoã]\w* penal|"
                   r"tipo penal|condutas?|il[íi]cito penal|furto|roubo|latroc[íi]nio|homic[íi]dio|feminic[íi]dio|"
                   r"estupro|tr[áa]fico|peculato|estelionato|extors[ãa]o|recepta[çc][ãa]o|inj[úu]ria|cal[úu]nia|"
                   r"difama[çc][ãa]o|amea[çc]a|les[ãa]o corporal|apropria[çc][ãa]o ind[ée]bita|concuss[ãa]o|"
                   r"corrup[çc][ãa]o|prevarica[çc][ãa]o|falsidade|sequestro|inc[êe]ndio|tortura|lavagem|"
                   r"sonega[çc][ãa]o|contrabando|descaminho|desacato|persegui[çc][ãa]o|aborto|racismo)\b")
# a própria expressão já diz que o artigo tipifica o fato, mesmo sem a palavra "crime"
TIPIFICA = re.compile(r"(?i)(?:\bincurs\w+\s+nas\s+penas\s+d[oa]s?|\btipificad[oa]s?\s+n[oa]s?|"
                      r"\bconduta\s+(?:descrita|prevista|tipificada)\s+n[oa]s?|\bdenunciad\w+\s+como\s+incurs\w+)"
                      r"[^.;]{0,60}$")
# o que liga o fato ao artigo, logo antes dele: "(", "previsto no", "tipificado no", "nas penas do", ", " ou " – "
LIGACAO_TIPO = re.compile(r"(?i)(?:\(\s*|\b(?:previst|tipificad|descrit|disposto|capitulad|definid|insculpid)\w*\s+"
                          r"(?:n[oa]s?|pel[oa]s?)\s*|\bnas penas d[oa]s?\s*|\bincurs\w+\s+n[oa]s?\s*|\bna forma d[oa]s?\s*"
                          r"|[,–-]\s*|\bdo\s*|\bc/c\.?\s*(?:o|a|os|as)?\s*)$")
REFERE_CRIME = re.compile(r"(?i)\b(?:(?:o|do|ao)\s+(?:crime|delito)|(?:esse|este|desse|deste|nesse|neste|tal|"
                          r"referid[oa]|aludid[oa]|mencionad[oa]|mesm[oa])\s+(?:crime|delito|tipo|previs[ãa]o|"
                          r"dispositivo|artigo|norma|regra|preceito))\b")
REGULAMENTA = re.compile(r"(?i)\b(?:regulament\w*|regula)\s+(?:o|os|a|as)\s*$")
ITEM = re.compile(r"(?:^|[\s:.;])([IVX]{1,5})\s*[.)–-]\s")
# itens são afirmações a julgar (não um caso narrado em tópicos) quando o comando pergunta por eles
ITEM_NO_COMANDO = re.compile(r"(?i)\b(?:afirmativas|afirma[çc][õo]es|se\s+afirma|assertivas|proposi[çc][õo]es|"
                             r"ite[mn]s?|associ\w*|relacion\w*|"
                             r"verdadeir\w*|falsa\w*|V\s*[–-]\s*F|está(?:ão)?\s+corret\w*|corret[oa]s?\s+apenas)\b")
RANK_NAO_CONDIZ = 10            # o artigo citado nem aparece entre os 10 mais parecidos com a questão: é contexto
FAIXA = re.compile(r"(?i)\d+\S*\s*(?:a|ao|até)\s+(?:o\s+)?(?:art\w*\.?\s*)?\d+")
FIM_DE_FRASE = re.compile(r"(?<=[.?!])\s+(?=[A-ZÀ-Ú\"“(])")
NEGATIVA = re.compile(r"(?i)\b(?:incorret\w*|errad\w*|exceto|falsa|n[ãa]o\s+(?:é|está|corresponde|se\s+aplica|"
                      r"constitui|configura|apresenta|condiz)|salvo)\b")
VAZIAS_CRIME = {"crime", "crimes", "delito", "pratic", "conduta", "previst", "tipific", "codigo", "penal", "artigo",
                "pena", "reclusa", "detenca", "multa", "anos", "caput", "inciso", "lei"}

ARQUIVO_MODELO = Path(__file__).with_name("modelo_funcao.json")   # pesos medidos (comando `calibrar-funcao`)
LITERAL_OUTRO = (4, 0.5)        # trincas e fração mínimas para "a resposta transcreve outro artigo"


def _norm(texto):
    return " ".join((texto or "").split())


def comando(texto):
    """(posição, frase) do comando: a última frase (com a anterior, se a última for curta, como "Está correto o que
    se afirma em")."""
    t = _norm(texto)
    cortes = [m.end() for m in FIM_DE_FRASE.finditer(t.rstrip(" .:?"))]
    if not cortes:
        return 0, t
    ini = cortes[-1]
    if len(t) - ini < 25 and len(cortes) > 1:
        ini = cortes[-2]
    return ini, t[ini:]


def negativa(texto):
    """A questão pede a INCORRETA (então a alternativa "certa" é a afirmação falsa)."""
    return bool(NEGATIVA.search(comando(texto)[1]))


def _normas_do(texto):
    return {m.norma_id.split(":")[0] + ":" + m.norma_id.split(":")[1] if m.norma_id.count(":") >= 2 else m.norma_id
            for m in mencoes_de_normas(texto) if not m.fraca}


def _mesma_norma(a, b):
    """'lei:8112:1990' == 'lei:8112' (a menção pode vir sem ano)."""
    pa, pb = a.split(":"), b.split(":")
    return pa[:2] == pb[:2]


def _nome_do_fato(janela):
    """Palavras do nome do crime antes da citação ("tráfico de drogas em sua modalidade privilegiada")."""
    m = list(CRIME.finditer(janela))
    if not m:
        return set()
    return {w for w in palavras(janela[m[-1].end():]) if w not in VAZIAS_CRIME and not w.isdigit()}


NARRATIVA = re.compile(r"(?i)\b(?:foi|foram|ajuizou|ajuizaram|prop[ôo]s|celebrou|praticou|denunciad\w*|condenad\w*|"
                       r"pres[oa]s?\b|indiciad\w*|requereu|alegou|interp[ôo]s|impetrou|procurou|sustentou|decidiu|"
                       r"determinou|recebeu|ingressou|acusad\w*|representad\w*|sentenciad\w*|investigad\w*|"
                       r"autuad\w*|processad\w*|pronunciad\w*|deferi\w*|indeferi\w*|aju[íi]z\w*)\b")
FUNDAMENTO = re.compile(r"(?i)(?:\bnos\s+termos\s+d[oa]s?|\bcom\s+base\s+n[oa]s?|\bde\s+acordo\s+com?\s*(?:o|a|os|as)?"
                        r"|\bconforme\s*(?:o|a|os|as)?|\bà\s+luz\s+d[oa]s?|\bsegundo\s*(?:o|a|os|as)?|\bconsoante"
                        r"|\bcom\s+fundamento\s+n[oa]s?|\bna\s+forma\s+d[oa]s?|\bem\s+seu)\s*$")
APRESENTA = re.compile(r"(?i)\b(?:regulament\w*|regula|disciplina|dispõe\s+sobre|trata\s+d[oa]|institu\w+|"
                       r"previst[oa]s?\s+n[oa]s?|incluíd[oa]\s+pel[oa]|alterad[oa]\s+pel[oa])\b[^.]{0,80}$")
SINAIS = ("comando", "item", "na_correta", "tipificacao", "outra_lei", "resposta_outro", "parenteses",
          "fundamento", "apresenta", "narrativa", "inicio", "artigo_na_pergunta", "rank_0", "rank_1_9", "rank_fora",
          "correta_0", "correta_1_4", "sem_texto", "negativa")


REFERIDA = re.compile(r"(?i)\b(?:referid|mencionad|citad|aludid)[oa]\s+(?:ato|lei|legisla[çc][ãa]o|norma\w*|resolu[çc][ãa]o|diploma|decreto|portaria|"
                      r"instru[çc][ãa]o)\b")


def referida_outra(cit, enunciado):
    """O comando pergunta pela "referida norma" e ela não é a da citação, que ficou para trás."""
    t = _norm(enunciado)
    pos, (ini, cmd) = t.find((cit["trecho"] or "")[:40]), comando(t)
    if pos < 0 or pos >= ini or not REFERIDA.search(cmd) or _normas_do(cmd):
        return False
    antes = [m for m in mencoes_de_normas(t[:ini]) if not m.fraca and not m.norma_id.startswith(("sv:", "sumula"))]
    return bool(antes) and antes[-1].inicio > pos and not _mesma_norma(antes[-1].norma_id, cit["norma_id"])


def sinais(cit, enunciado, correta, indice=None, citados_na_correta=()):
    """Os sinais (0/1) que pesam para dizer se a citação é cobrada ou contexto. None se o trecho não foi achado."""
    t = _norm(enunciado)
    pos = t.find(cit["trecho"][:40])
    if pos < 0:
        return None
    ini_cmd, cmd = comando(t)
    janela = t[max(0, pos - JANELA):pos]
    norma, artigo = cit["norma_id"], cit["artigo"]
    pergunta = f"{cmd} {correta or ''}"
    x = dict.fromkeys(SINAIS, 0)
    x["comando"] = int(pos >= ini_cmd)
    x["na_correta"] = int((norma, artigo) in set(citados_na_correta))
    marcas = list(ITEM.finditer(t[:ini_cmd]))
    x["item"] = int({"I", "II"} <= {m.group(1) for m in marcas} and ITEM_NO_COMANDO.search(cmd) is not None
                    and any(m.start() < pos for m in marcas if m.group(1) == "I"))
    aberto = janela.count("(") > janela.count(")")
    x["parenteses"] = int(aberto)
    if (CRIME.search(janela) and (aberto or LIGACAO_TIPO.search(janela))) or TIPIFICA.search(janela):
        fala_do_crime = REFERE_CRIME.search(cmd) or (_nome_do_fato(janela) & set(palavras(pergunta)))
        x["tipificacao"] = int(not fala_do_crime)
    normas_cmd = _normas_do(cmd)
    x["outra_lei"] = int(bool(normas_cmd) and not any(_mesma_norma(norma, n) for n in normas_cmd)
                         and not x["comando"])
    x["fundamento"] = int(FUNDAMENTO.search(janela) is not None)
    x["apresenta"] = int(REGULAMENTA.search(janela) is not None or APRESENTA.search(janela[-60:]) is not None)
    x["narrativa"] = int(len(NARRATIVA.findall(t[:ini_cmd])) >= 2)
    x["inicio"] = int(pos < 40)
    x["artigo_na_pergunta"] = int(re.search(rf"(?i)\bart(?:igo)?s?\.?\s*{re.escape(artigo)}\b",
                                            f"{correta or ''} {'' if x['comando'] else cmd}") is not None)
    x["negativa"] = int(negativa(t))
    if indice is None or norma not in indice.normas:
        x["sem_texto"] = 1
        return x
    if correta and not x["negativa"]:
        lit = indice.literal(correta, {norma})
        x["resposta_outro"] = int(bool(lit) and lit.artigo != artigo and lit.trincas >= LITERAL_OUTRO[0]
                                  and lit.score >= LITERAL_OUTRO[1])
        rc = [s.artigo for s in indice.ranking(correta, {norma}, n=5, excluir={(norma, artigo)})]
        x["correta_0"] = int(rc[:1] == [artigo])
        x["correta_1_4"] = int(artigo in rc[1:])
    rank = [s.artigo for s in indice.ranking(f"{esconder_citacoes(t)} {correta or ''}", {norma},
                                             n=RANK_NAO_CONDIZ, excluir={(norma, artigo)})]
    x["rank_0"] = int(rank[:1] == [artigo])
    x["rank_1_9"] = int(artigo in rank[1:])
    x["rank_fora"] = int(bool(rank) and artigo not in rank)
    return x


def _modelo():
    try:
        return json.loads(ARQUIVO_MODELO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


MODELO = _modelo()


def probabilidade(x, modelo=None):
    modelo = modelo or MODELO
    z = modelo["vies"] + sum(modelo["pesos"].get(k, 0) * v for k, v in x.items())
    return 1 / (1 + math.exp(-z))


def funcao(cit, enunciado, correta, indice=None, citados_na_correta=(), modelo=None):
    """(funcao, motivo) de uma citação. `cit`: dict com norma_id, artigo, trecho e, se for de uma faixa
    ("arts. 37 a 42"), faixa (os artigos dela) e escolhido (o apontado pelo vocabulário)."""
    if cit.get("faixa") and len(cit["faixa"]) >= 3:
        return ("cobrado", "faixa_escolhido") if cit.get("escolhido") else ("faixa", "faixa")
    if (cit["norma_id"], cit["artigo"]) not in set(citados_na_correta) and referida_outra(cit, enunciado):
        return "contexto", "referida_outra"
    x = sinais(cit, enunciado, correta, indice, citados_na_correta)
    modelo = modelo or MODELO
    if x is None or modelo is None:
        return "cobrado", "sem_modelo" if x is not None else "nao_localizada"
    if probabilidade(x, modelo) >= modelo["limiar"]:
        return "cobrado", "modelo"
    contra = sorted((modelo["pesos"].get(k, 0) * v, k) for k, v in x.items() if v)
    return "contexto", contra[0][1] if contra and contra[0][0] < 0 else "modelo"


def _ajustar(linhas, l2=0.5, passos=3000, taxa=0.3):
    """Regressão logística (descida do gradiente, regularização L2) sem dependências: [(sinais, 1/0)]."""
    nomes = list(SINAIS)
    w, b = dict.fromkeys(nomes, 0.0), 0.0
    n = len(linhas) or 1
    for _ in range(passos):
        gw, gb = dict.fromkeys(nomes, 0.0), 0.0
        for x, y in linhas:
            p = 1 / (1 + math.exp(-(b + sum(w[k] * x[k] for k in nomes))))
            for k in nomes:
                if x[k]:
                    gw[k] += (p - y) * x[k]
            gb += p - y
        for k in nomes:
            w[k] -= taxa * (gw[k] / n + l2 * w[k] / n)
        b -= taxa * gb / n
    return {"vies": b, "pesos": w}


def _carregar(con):
    """{questão: (enunciado, apoio, resposta certa)} das que citam artigo: as outras não têm citação a classificar."""
    citam = {q for (q,) in con.execute("SELECT DISTINCT questao_id FROM questao_dispositivo WHERE artigo IS NOT NULL")}
    alts = defaultdict(dict)
    for q, o, t in con.execute("SELECT questao_id, ordem, texto FROM alternativa"):
        if q in citam:
            alts[q][o] = t
    quest = {}
    for q, enun, apoio, correta in con.execute("SELECT id, enunciado, texto_apoio, alt_correta_ordem FROM questao"):
        if q in citam:
            quest[q] = (enun or "", apoio or "", alts[q].get(correta, "") if correta is not None else "")
    return quest


def _citacoes(con):
    """{questão: [citação]} das citações `ok` do enunciado e do apoio, com as faixas agrupadas."""
    por_q = defaultdict(list)
    na_correta = defaultdict(set)
    for q, seq, n, a, parte, papel, trecho in con.execute(
            """SELECT questao_id, seq, norma_id, artigo, parte, papel, trecho FROM questao_dispositivo
               WHERE artigo IS NOT NULL AND norma_id IS NOT NULL ORDER BY questao_id, seq"""):
        if papel == "correta":
            na_correta[q].add((n, a))
        elif papel in ("enunciado", "apoio"):
            por_q[q].append({"seq": seq, "norma_id": n, "artigo": a, "parte": parte, "trecho": trecho})
    for q, lista in por_q.items():
        grupos = defaultdict(list)
        for c in lista:
            if FAIXA.search(c["trecho"] or ""):
                grupos[(c["norma_id"], c["trecho"])].append(c)
        for g in grupos.values():
            arts = list(dict.fromkeys(c["artigo"] for c in g))
            for c in g:
                c["faixa"] = arts
    return por_q, na_correta


def classificar(con, indice=None, quest=None):
    """({(questão, seq): (funcao, motivo)} para todas as citações do enunciado/apoio, {(questão, norma)} das leis
    que a questão só cita como contexto: todas as citações dela são contexto e a lei não aparece no comando nem
    na alternativa certa ("roubo (art. 157 do CP)" numa questão de processo penal)."""
    quest = quest or _carregar(con)
    por_q, na_correta = _citacoes(con)
    saida, normas_contexto = {}, set()
    for q, lista in por_q.items():
        enun, apoio, correta = quest.get(q, ("", "", ""))
        faixas = defaultdict(list)
        for c in lista:
            if c.get("faixa") and len(c["faixa"]) >= 3:
                faixas[(c["norma_id"], tuple(c["faixa"]))].append(c)
        for (norma, arts), cs in faixas.items():       # o artigo da faixa que o texto aponta
            if indice is not None:
                rank = [s for s in indice.ranking(f"{enun} {correta}", {norma}, n=400) if s.artigo in arts]
                if rank:
                    for c in cs:
                        c["escolhido"] = c["artigo"] == rank[0].artigo
        for c in lista:
            texto = enun if c["parte"] == "enunciado" else apoio
            saida[(q, c["seq"])] = funcao(c, texto, correta, indice, na_correta.get(q, ()))
        por_norma = defaultdict(list)
        for c in lista:
            por_norma[c["norma_id"]].append(saida[(q, c["seq"])][0])
        mencionadas = _normas_do(comando(enun)[1]) | _normas_do(correta) | {n for n, _ in na_correta.get(q, ())}
        for n, fs in por_norma.items():
            if "cobrado" not in fs and not any(_mesma_norma(n, m) for m in mencionadas):
                normas_contexto.add((q, n))
    return saida, normas_contexto


def executar(caminho_db, indice=None):
    con = sqlite3.connect(str(caminho_db))
    con.executescript(ESQUEMA)
    tem_texto = con.execute("SELECT 1 FROM sqlite_master WHERE name='norma_dispositivo'").fetchone()
    indice = Indice.usar(con, indice) if tem_texto else None
    funcoes, normas_ctx = classificar(con, indice)
    with con:
        con.execute("DELETE FROM questao_dispositivo_funcao")
        con.executemany("INSERT INTO questao_dispositivo_funcao VALUES (?,?,?,?,?)",
                        [(q, s, f, m, VERSAO) for (q, s), (f, m) in funcoes.items()])
        con.execute("DELETE FROM questao_norma_contexto")
        con.executemany("INSERT INTO questao_norma_contexto VALUES (?,?)", sorted(normas_ctx))
    contagem = defaultdict(int)
    for f, m in funcoes.values():
        contagem[f] += 1
        if f != "cobrado":
            contagem[f"{f}:{m}"] += 1
    contagem["leis_so_de_contexto"] = len(normas_ctx)
    con.close()
    return dict(sorted(contagem.items()))


def questoes_com_cobrado(con):
    """Questões com artigo citado `ok`, no enunciado ou na alternativa certa, que não é só contexto (essas não precisam de inferência de
    artigo). O artigo citado só numa alternativa errada, ou só no texto de apoio, não responde a questão: ela continua na busca."""
    try:
        return {r[0] for r in con.execute(
            """SELECT d.questao_id FROM questao_dispositivo d LEFT JOIN questao_dispositivo_funcao f
               ON f.questao_id = d.questao_id AND f.seq = d.seq
               WHERE d.status = 'ok' AND d.artigo IS NOT NULL AND d.papel IN ('enunciado', 'correta')
               AND COALESCE(f.funcao, 'cobrado') = 'cobrado'""")}
    except sqlite3.OperationalError:          # banco em que a interpretação ainda não rodou
        return {r[0] for r in con.execute(
            "SELECT DISTINCT questao_id FROM questao_dispositivo WHERE status='ok' AND artigo IS NOT NULL AND papel IN ('enunciado', 'correta')")}


def normas_de_contexto(con):
    """{questão: {norma}} das leis citadas só como contexto."""
    saida = defaultdict(set)
    try:
        for q, n in con.execute("SELECT questao_id, norma_id FROM questao_norma_contexto"):
            saida[q].add(n)
    except sqlite3.OperationalError:
        pass
    return saida


def contexto_por_questao(con):
    """{questão: {(norma, artigo)}} dos artigos citados que são só contexto/faixa (não contam como cobrados)."""
    saida = defaultdict(set)
    try:
        for q, n, a in con.execute(
                """SELECT d.questao_id, d.norma_id, d.artigo FROM questao_dispositivo_funcao f
                   JOIN questao_dispositivo d ON d.questao_id = f.questao_id AND d.seq = f.seq
                   WHERE f.funcao != 'cobrado'"""):
            saida[q].add((n, a))
        for q, n, a in con.execute(
                """SELECT d.questao_id, d.norma_id, d.artigo FROM questao_dispositivo_funcao f
                   JOIN questao_dispositivo d ON d.questao_id = f.questao_id AND d.seq = f.seq
                   WHERE f.funcao = 'cobrado'"""):
            saida[q].discard((n, a))         # o mesmo artigo citado de novo como cobrado vale
    except sqlite3.OperationalError:
        pass
    return saida




# ------------------------------------------------------------------ calibração (rótulos feitos à mão) ---
PASTA_ROTULOS = Path(__file__).resolve().parents[2] / "avaliacao"
META, WILSON_MIN, MINIMO = 0.90, 0.87, 30          # a mesma régua das outras regras `ok` do projeto


def _rotulos(arquivos=None):
    """{(questão, seq): 'cobrado' | 'contexto' | 'faixa'} dos CSVs questao_id;seq;funcao."""
    rot = {}
    for arq in arquivos or sorted(PASTA_ROTULOS.glob("funcao_citacao_*.csv")):
        with open(arq, encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter=";"):
                rot[(r["questao_id"], int(r["seq"]))] = r["funcao"]
    return rot


def _sinais_de(con, indice, chaves):
    quest = _carregar(con)
    por_q, na_correta = _citacoes(con)
    saida = {}
    for q in {k[0] for k in chaves}:
        enun, apoio, correta = quest.get(q, ("", "", ""))
        for c in por_q.get(q, []):
            if (q, c["seq"]) not in chaves or (c.get("faixa") and len(c["faixa"]) >= 3):
                continue
            x = sinais(c, enun if c["parte"] == "enunciado" else apoio, correta, indice, na_correta.get(q, ()))
            if x is not None:
                saida[(q, c["seq"])] = x
    return saida


def _limiar(probs):
    """Menor limiar em que as citações com probabilidade >= limiar são cobradas com precisão >= META (e limite
    de Wilson >= WILSON_MIN, com pelo menos MINIMO casos). (limiar, precisão, wilson, n) ou None."""
    from .vizinhos import wilson
    for t in sorted({round(p, 3) for p, _ in probs}):
        sel = [y for p, y in probs if p >= t]
        if len(sel) < MINIMO:
            return None
        if sum(sel) / len(sel) >= META and wilson(sum(sel), len(sel)) >= WILSON_MIN:
            return t, round(sum(sel) / len(sel), 3), round(wilson(sum(sel), len(sel)), 3), len(sel)
    return None


def validacao_cruzada(linhas, dobras=10, semente=7):
    """[(probabilidade prevista por um modelo que NÃO viu a citação, rótulo)]."""
    import random
    ordem = list(range(len(linhas)))
    random.Random(semente).shuffle(ordem)
    probs = []
    for d in range(dobras):
        teste = {i for k, i in enumerate(ordem) if k % dobras == d}
        m = _ajustar([l for i, l in enumerate(linhas) if i not in teste])
        probs += [(probabilidade(linhas[i][0], m), linhas[i][1]) for i in sorted(teste)]
    return probs


def calibrar(caminho_db, log=print, gravar=True):
    """Ajusta os pesos com todos os rótulos, escolhe o limiar pela validação cruzada e grava modelo_funcao.json."""
    global MODELO
    rot = _rotulos()
    con = sqlite3.connect(str(caminho_db))
    indice = Indice(con)
    xs = _sinais_de(con, indice, set(rot))
    con.close()
    linhas = [(xs[k], int(rot[k] == "cobrado")) for k in sorted(xs) if rot[k] != "faixa"]
    probs = validacao_cruzada(linhas)
    escolha = _limiar(probs)
    antes = sum(y for _, y in linhas) / max(len(linhas), 1)
    modelo = _ajustar(linhas)
    modelo["pesos"] = {k: round(v, 3) for k, v in modelo["pesos"].items()}
    modelo["vies"] = round(modelo["vies"], 3)
    if escolha:
        modelo["limiar"] = escolha[0]
        modelo["medicao"] = {"rotulos": len(linhas), "cobrado_antes": round(antes, 3), "precisao": escolha[1],
                             "wilson": escolha[2], "cobrados": escolha[3],
                             "cobertura": round(escolha[3] / max(sum(y for _, y in linhas), 1), 3)}
    else:
        modelo["limiar"] = 1.01                       # nada passa: tudo fica para revisão
        modelo["medicao"] = {"rotulos": len(linhas), "cobrado_antes": round(antes, 3), "precisao": None}
    log(f"  {len(linhas)} citações rotuladas; cobradas de fato: {antes:.1%}")
    log(f"  validação cruzada: limiar {modelo['limiar']}, " + ", ".join(f"{k} {v}" for k, v in modelo["medicao"].items()))
    for k, v in sorted(modelo["pesos"].items(), key=lambda kv: kv[1]):
        log(f"    {k:20} {v:+.2f}")
    if gravar:
        ARQUIVO_MODELO.write_text(json.dumps(modelo, indent=1, ensure_ascii=False), encoding="utf-8")
        MODELO = modelo
    return modelo
