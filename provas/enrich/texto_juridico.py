"""O texto da questão trata de Direito? Probabilidade aprendida, para a questão que não cita lei nem artigo.

Regressão logística sobre palavras e pares de palavras, em Python puro. Os pesos ficam em `modelo_juridica.json`
(rodar não exige treino nem dependência). Quem decide é `juridica.classificar`; aqui só sai a probabilidade.

Exemplos de treino, sem rótulo manual: questão com disciplina confirmada pelo próprio texto (Direito = 1, fora do
Direito = 0), prova só de Direito (OAB) e questão que cita norma (= 1). A citação é apagada antes de treinar e de
prever, então o modelo aprende o assunto, não a presença do número da lei.

Treinar de novo:  python -m provas.enrich.texto_juridico BANCO.db [OUTRO.db ...]
"""
import json
import math
import random
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from ..core.normalize import normalizar

ARQUIVO = Path(__file__).with_name("modelo_juridica.json")
TAMANHO = 6000          # palavras e pares guardados no modelo
MIN_DOCS = 4            # aparece em menos questões que isto: não entra
# disciplinas que misturam gestão e legislação: não servem de exemplo de nenhum dos dois lados
AMBIGUAS = {"administracao", "administracao_publica", "saude_publica", "servico_social", "seguranca_publica",
            "legislacao_educacional", "arquivologia", "afo", "auditoria", "legislacao_especifica"}

_FRASE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-Ú“\"])")
_JULGUE = re.compile(r"(?i)\bjulgue\b.{0,80}\b(?:item|itens)\b", re.S)
_CASO = re.compile(r"(?i)situa[çc][ãa]o\s+hipot[ée]tica|caso\s+hipot[ée]tico")


def contexto(apoio):
    """O pedaço do texto de apoio que diz do que a questão trata: o comando ("Com base na Lei X, julgue os itens"),
    que no certo/errado vale para vários itens, e o caso, quando o comando remete a uma situação hipotética.
    O resto do apoio é texto-base (prova de Português cita lei nele) e não conta."""
    if not apoio:
        return ""
    comando = next((f for f in reversed(_FRASE.split(apoio.strip())) if _JULGUE.search(f)), "")
    if not comando:
        return ""
    if _CASO.search(comando):
        return apoio[-2000:]
    return comando[-500:]


# Sigla de lei que em outra matéria é outra coisa: "CPC 01" (Comitê de Pronunciamentos Contábeis), "inibidor da ECA" (enzima),
# "PERT/CPM", "motor CC", "cimento CP II". Lidas como lei, ligavam contabilidade ao Código de Processo Civil.
SIGLAS_COM_HOMONIMO = {
    "CPC": re.compile(r"\bCPCs?\s*(?:n[ºo.]*\s*)?[-–]?\s*\d{2}\b(?!\s*/)|\bCPC\s*\d{2}\s*\(R|(?i:pronunciamentos?\s+(?:t[ée]cnicos?"
                      r"|cont[áa]be|conceitua|CPC|do\s+comit)|comit[êe]\s+de\s+pronunciamentos|\bNBC\s+T)"),
    "ECA": re.compile(r"(?i)\benzima|\binibidor|angiotensina|\bIECA\b"),
    "CP": re.compile(r"\bCNE\s*/\s*CP\b|\bCP\s+(?:I|II|III|IV|V)\b|(?i:\bcimento)"),
    "CPM": re.compile(r"(?i)\bPERT\b|caminho\s+cr[íi]tico"),
    "CPP": re.compile(r"(?i)possibilidades\s+de\s+produ[çc]"),
    "CC": re.compile(r"(?i)corrente\s+cont[íi]nua|centro\s+cir[úu]rgico|\bmotor\s+CC\b"),
    "CDC": re.compile(r"(?i)centers?\s+for\s+disease|centro\s+de\s+controle\s+(?:e\s+preven[çc][ãa]o\s+)?de\s+doen[çc]as"),
}
_SIGLA_AMBIGUA = re.compile(r"\b(?:CPC|ECA|CPM|CPP|CDC|CP|CC|CF)\b")
_CF_DE_LEI = re.compile(r"\b(?:[dnp]?el?a|[àa]|art\.?\s*\d+[^.]{0,20},)\s+CF\b|\bCF\s*/\s*(?:19)?88")
_COM_ARTIGO = re.compile(r"(?i:\barts?\b\.?|\bartigos?\b|§|\binciso\b)[^.;]{0,60}?\b(CPC|ECA|CPM|CPP|CDC|CP|CC|CF)\b(?!\s*n?[º°.]?\s*\d)")   # "art. 422, do CC"
SIGLA_FORA_DO_DIREITO = 0.20    # com o texto abaixo disto, a sigla ambígua não é a lei


def siglas_alheias(texto):
    """As siglas do texto que parecem de lei, mas são de outra matéria. `texto`: a questão inteira."""
    achadas = set(_SIGLA_AMBIGUA.findall(texto))
    if not achadas:
        return achadas
    fora = {s for s in achadas if s in SIGLAS_COM_HOMONIMO and SIGLAS_COM_HOMONIMO[s].search(texto)}
    if achadas - fora:
        from .juridica import REGEX_NORMA_CITADA
        if probabilidade(texto, REGEX_NORMA_CITADA) < SIGLA_FORA_DO_DIREITO:
            com_artigo = set(_COM_ARTIGO.findall(texto))
            fora |= {s for s in achadas - fora - com_artigo if s != "CF" or not _CF_DE_LEI.search(texto)}
    return fora


def sem_siglas(texto, siglas):
    """O texto com as siglas alheias trocadas por espaços do mesmo tamanho (as posições não mudam)."""
    if not siglas or not texto:
        return texto
    return re.sub(rf"(?<!CNE/)\b(?:{'|'.join(sorted(siglas, key=len, reverse=True))})\b", lambda m: " " * len(m.group(0)), texto)


def sinais(texto, sem=None):
    """Conjunto de palavras e pares do texto. `sem`: regex apagada antes (a citação da norma)."""
    if sem is not None:
        texto = sem.sub(" ", texto)
    palavras = [p for p in normalizar(texto).split() if len(p) > 1 and not p.isdigit()]
    return set(palavras) | {f"{a} {b}" for a, b in zip(palavras, palavras[1:])}


@lru_cache(maxsize=1)
def _modelo():
    return json.loads(ARQUIVO.read_text(encoding="utf-8"))


def _logistica(z):
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))


def probabilidade(texto, sem=None, modelo=None):
    m = modelo or _modelo()
    pesos = m["pesos"]
    achados = [pesos[s] for s in sinais(texto, sem) if s in pesos]
    return _logistica(m["vies"] + (sum(achados) / math.sqrt(len(achados)) if achados else 0.0))


def evidencias(texto):
    """Quantas palavras de conteúdo do texto o modelo conhece: com muito poucas, a probabilidade é quase chute."""
    pesos = _modelo()["pesos"]
    return sum(1 for s in sinais(texto) if " " not in s and len(s) > 4 and s in pesos)


# ------------------------------------------------------------------ treino ---
def _vocabulario(docs, rotulos):
    """Os sinais que mais separam os dois lados (qui-quadrado)."""
    total, positivos = Counter(), Counter()
    for d, y in zip(docs, rotulos):
        total.update(d)
        if y:
            positivos.update(d)
    p = sum(rotulos) / len(rotulos)
    nota = {}
    for s, n in total.items():
        if n >= MIN_DOCS:
            esperado = n * p
            nota[s] = (positivos[s] - esperado) ** 2 / (esperado * (1 - p) + 1e-9)
    return sorted(nota, key=lambda s: (-nota[s], s))[:TAMANHO]


def treinar(docs, rotulos, passos=8, taxa=0.2, l2=1e-4, semente=0):
    """AdaGrad, um exemplo por vez, com os dois lados pesando igual. docs: conjuntos de sinais."""
    indice = {s: i for i, s in enumerate(_vocabulario(docs, rotulos))}
    linhas = [[indice[s] for s in sorted(d) if s in indice] for d in docs]
    n, n1 = len(docs), sum(rotulos)
    peso = {1: n / (2 * n1), 0: n / (2 * (n - n1))}
    w, g2, b, gb = [0.0] * len(indice), [1e-6] * len(indice), 0.0, 1e-6
    sorteio, ordem = random.Random(semente), list(range(n))
    for _ in range(passos):
        sorteio.shuffle(ordem)
        for i in ordem:
            d = linhas[i]
            if not d:
                continue
            escala = 1 / math.sqrt(len(d))
            erro = (_logistica(b + sum(w[k] for k in d) * escala) - rotulos[i]) * peso[rotulos[i]]
            for k in d:
                g = erro * escala + l2 * w[k]
                g2[k] += g * g
                w[k] -= taxa * g / math.sqrt(g2[k])
            gb += erro * erro
            b -= taxa / 2 * erro / math.sqrt(gb)
    return {"vies": round(b, 4), "pesos": {s: round(w[i], 3) for s, i in indice.items() if abs(w[i]) >= 0.005}}


def exemplos(caminho_db):
    """[(id, concurso, sinais, rótulo, texto)] das questões do banco que servem de exemplo."""
    from .juridica import BANCAS_SO_JURIDICAS, CONFIAVEIS, REGEX_NORMA_CITADA
    con = sqlite3.connect(str(caminho_db))
    alts = defaultdict(list)
    for q, t in con.execute("SELECT questao_id, texto FROM alternativa ORDER BY questao_id, ordem"):
        alts[q].append(t)
    saida = []
    for qid, conc, banca, enun, apoio, disc, status, origem, jur in con.execute(
            """SELECT q.id, MIN(c.id), c.banca_id, q.enunciado, q.texto_apoio, x.disciplina_id, x.status, x.origem, d.juridica
               FROM questao q JOIN aplicacao a ON a.questao_id = q.id JOIN caderno k ON k.id = a.caderno_id
               JOIN concurso c ON c.id = k.concurso_id
               LEFT JOIN questao_disciplina x ON x.questao_id = q.id LEFT JOIN disciplina d ON d.id = x.disciplina_id
               GROUP BY q.id ORDER BY q.id"""):
        texto = " ".join([contexto(apoio), enun, *alts[qid]])
        if banca in BANCAS_SO_JURIDICAS or REGEX_NORMA_CITADA.search(texto):
            y = 1
        elif status == "ok" and origem in CONFIAVEIS and disc not in AMBIGUAS:
            y = int(bool(jur))
        else:
            continue
        saida.append((qid, conc, sinais(texto, REGEX_NORMA_CITADA), y, texto))
    con.close()
    return saida


def main(bancos):
    linhas = list({e[0]: e for b in bancos for e in exemplos(b)}.values())
    concursos = sorted({e[1] for e in linhas})
    random.Random(1).shuffle(concursos)
    parte = {c: i % 5 for i, c in enumerate(concursos)}      # concurso inteiro de um lado só: não vaza prova
    from .juridica import REGEX_NORMA_CITADA
    probs = []
    for f in range(5):
        dentro = [e for e in linhas if parte[e[1]] != f]
        m = treinar([e[2] for e in dentro], [e[3] for e in dentro])
        probs += [(probabilidade(e[4], REGEX_NORMA_CITADA, m), e[3]) for e in linhas if parte[e[1]] == f]
    print(f"{len(linhas)} exemplos ({sum(e[3] for e in linhas)} de Direito) de {len(concursos)} concursos; validação cruzada:")
    for t in (0.05, 0.1, 0.2, 0.5, 0.7, 0.8, 0.9):
        acima, abaixo = [y for p, y in probs if p >= t], [y for p, y in probs if p < t]
        print(f"  {t}: acima, {sum(acima) / max(len(acima), 1):.1%} de Direito ({len(acima)}); "
              f"abaixo, {1 - sum(abaixo) / max(len(abaixo), 1):.1%} fora ({len(abaixo)})")
    modelo = treinar([e[2] for e in linhas], [e[3] for e in linhas])
    modelo["exemplos"] = len(linhas)
    ARQUIVO.write_text(json.dumps(modelo, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    _modelo.cache_clear()
    return modelo


if __name__ == "__main__":
    main(sys.argv[1:])
