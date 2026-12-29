"""Selo de confiança de cada questão (comando `confianca`; roda sozinho depois de cada coleta).

A coleta lê a prova e o gabarito uma vez. Aqui a resposta guardada é posta à prova por caminhos que não usam o mesmo
código, e só recebe o selo `confirmada` a questão que passa por todos:

  1. segunda leitura do gabarito, pela posição das palavras no PDF (core/gabarito_posicional.py)
  2. o número impresso ao lado do enunciado no PDF da prova é o número guardado
  3. a letra impressa ao lado da alternativa correta no PDF da prova é a letra do gabarito
  4. o gabarito é o definitivo, e a seção dele é a do cargo (vínculo que não seja `baixa`)
  5. todos os cadernos em que a questão caiu dão a mesma resposta, e nenhum a anulou
  6. a leitura do texto não deixou alerta na questão

  confirmada     passou em tudo (ou você conferiu)
  preliminar     passou em tudo, mas a banca ainda não publicou o gabarito definitivo
  conferir       alguma prova falhou ou não pôde ser feita: o motivo fica gravado
  anulada        a banca anulou: não tem resposta certa
  sem_gabarito   a banca não publicou resposta

Sem internet: usa os PDFs que a coleta guardou. O resultado por caderno fica no banco e só é refeito quando o caderno muda.
"""
import bisect
import hashlib
import json
import os
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from .core import gabarito_posicional
from .core.paralelo import mapear

VERSAO = "3"
VERSAO_LEITURA = "c"      # muda quando a leitura melhora: só relê os cadernos em que algo ficou sem prova
LOTE = 240
SELOS = ("confirmada", "preliminar", "conferir", "anulada", "sem_gabarito")
ROTULOS = {"confirmada": "Confirmada", "preliminar": "Gabarito preliminar", "conferir": "A conferir",
           "anulada": "Anulada", "sem_gabarito": "Sem gabarito"}
MOTIVOS = {
    "divergem": "cadernos diferentes dão respostas diferentes para esta questão",
    "gabarito_diverge": "a segunda leitura do gabarito encontrou outra resposta",
    "gabarito_nao_relido": "a segunda leitura não encontrou esta resposta no PDF do gabarito",
    "letra_diverge": "no PDF da prova, a alternativa correta aparece com outra letra",
    "numero_diverge": "no PDF da prova, o enunciado aparece com outro número",
    "numero_nao_localizado": "o número da questão não foi localizado ao lado do enunciado no PDF",
    "letra_nao_localizada": "a letra da alternativa não foi localizada no PDF de um caderno com alerta de leitura",
    "vinculo": "não é certo que a seção do gabarito seja a deste cargo",
    "leitura": "a leitura do texto deixou alerta nesta questão",
    "sem_pdf": "o PDF da prova ou do gabarito não está neste computador",
    "voce_erro": "você marcou erro nesta questão",
    "voce_ok": "conferida por você",
    "voce_corrigiu": "corrigida por você",
}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS caderno_conferencia (
  caderno_id INTEGER PRIMARY KEY REFERENCES caderno(id) ON DELETE CASCADE,
  chave TEXT NOT NULL, resultado TEXT NOT NULL, conferido_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS questao_confianca (
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  selo TEXT NOT NULL, motivos TEXT NOT NULL DEFAULT '[]', versao TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_questao_confianca ON questao_confianca(selo);
"""


def garantir(con):
    con.executescript(ESQUEMA)


# ------------------------------------------------------ provas 2 e 3: a prova
def _so_letras(t):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", t.lower()))


RE_NUMERO = re.compile(r"0*(\d{1,3})[.)ºª:]?")
RE_RESPOSTA_IMPRESSA = re.compile(r"[A-Z]\d{5,}|CORRETO|ERRADO|ANULADO|ALTERADO|PARA|[-–|]"
                                 r"|QUESTÃO:|[()]")                # MPSC 2019: "30ª QUESTÃO: ( ) A requisição..."
RE_ROTULO = re.compile(r"^\(?([A-Ea-e])[).:]?$|^\(([A-Ea-e])\)|^([A-E])\)")


def _rotulo(palavra):
    m = RE_ROTULO.match(palavra)
    return next(g for g in m.groups() if g).upper() if m else None


def _chave(enunciado):
    """Começo do enunciado, sem as figuras: o 1º trecho de texto que dá para reconhecer."""
    trechos = [_so_letras(t) for t in re.split(r"\[\[IMG:[^\]]*\]\]", enunciado or "")]
    return next((t[:28] for t in trechos if len(t) >= 12), "")


def conferir_prova(pdf, questoes):
    """`questoes`: [(número, letra ou None, enunciado, texto da alternativa correta, certo_errado)].
    Devolve {número: (situação do número, situação da letra)}, cada uma 'ok', 'outra' ou 'nd' (não localizada)."""
    import pymupdf
    with pymupdf.open(str(pdf)) as d:
        palavras = [w[4] for pagina in d for w in pagina.get_text("words", sort=False)]
    partes = [_so_letras(p) for p in palavras]
    inicio = [0]
    for p in partes:
        inicio.append(inicio[-1] + len(p))
    corrido = "".join(partes)

    def palavra_em(pos):
        return bisect.bisect_right(inicio, pos) - 1

    saida = {}
    for numero, letra, enunciado, correta, certo_errado in questoes:
        chave = _chave(enunciado)
        numeros, ondes = set(), []        # `ondes`: a prova pode trazer várias versões no mesmo PDF
        if chave:
            for m in re.finditer(re.escape(chave), corrido):
                j = palavra_em(m.start())
                k = j
                while k and RE_RESPOSTA_IMPRESSA.fullmatch(palavras[k - 1]):    # "9 B0702934 - CORRETO | Para fins..."
                    k -= 1
                perto = {int(z.group(1)) for t in palavras[max(0, k - 3):k] if (z := RE_NUMERO.fullmatch(t))}
                if not perto:       # "ITEM 4 GABARITO: CERTO <caso> <COMANDO> <enunciado>": o rótulo mais próximo para trás
                    i = next((i for i in range(k - 1, max(k - 600, 1), -1) if palavras[i] == "GABARITO:" and palavras[i - 2] == "ITEM"), 0)
                    if i and (z := RE_NUMERO.fullmatch(palavras[i - 1])):
                        perto = {int(z.group(1))}
                numeros |= perto
                if numero in perto:
                    ondes.append(j)
        s_num = "ok" if numero in numeros else "outra" if numeros else "nd"
        if certo_errado or not letra:
            saida[numero] = (s_num, "ok")
            continue
        inteira = _so_letras(correta)
        alvo, rotulos = inteira[:30], set()
        for onde in ondes if len(inteira) >= 10 else ():
            # o texto inteiro da alternativa, logo depois do enunciado desta questão, é a prova mais forte
            p = corrido.find(inteira, inicio[onde])
            if p >= 0 and palavra_em(p) <= onde + 900:
                j = palavra_em(p)
                rotulos |= {r for t in palavras[max(0, j - 1):j + 1] if (r := _rotulo(t))}
        if not rotulos and len(alvo) >= 10:
            for m in re.finditer(re.escape(alvo), corrido):
                j = palavra_em(m.start())
                rotulos |= {r for t in palavras[max(0, j - 1):j + 1] if (r := _rotulo(t))}
        for onde in ondes if letra not in rotulos else ():
            # alternativa curta ("Apenas I", "10 dias") repete-se pela prova: procura só depois do enunciado desta questão
            for j in range(onde, min(onde + 900, len(palavras) - 1)):
                if _rotulo(palavras[j]) == letra and alvo and corrido.startswith(inteira, inicio[j + 1]):
                    rotulos.add(letra)
                    break
        saida[numero] = (s_num, "ok" if letra in rotulos else "outra" if len(alvo) >= 10 and rotulos else "nd")
    return saida


# ------------------------------------------------------------- por caderno
def _conferir_caderno(tarefa):
    """Roda em outro processo: só recebe e devolve dados simples."""
    prova, gabaritos, questoes, guardadas = tarefa
    r = {"confirmadas": [], "divergentes": {}, "prova": {}, "falta": []}
    if gabaritos and all(os.path.exists(g) for g in gabaritos):
        try:
            trechos = [t for g in gabaritos for t in gabarito_posicional.ler_trechos(g)]
            ok, div, _ = gabarito_posicional.conferir(guardadas, trechos)
            r["confirmadas"], r["divergentes"] = sorted(ok), {str(n): m for n, m in div.items()}
        except Exception as exc:
            r["falta"].append(f"gabarito: {type(exc).__name__}")
    else:
        r["falta"].append("gabarito")
    if os.path.exists(prova):
        try:
            r["prova"] = {str(n): v for n, v in conferir_prova(prova, questoes).items()}
        except Exception as exc:
            r["falta"].append(f"prova: {type(exc).__name__}")
    else:
        r["falta"].append("prova")
    return r


def _tudo_provado(r, aps):
    """Não sobrou nada que um leitor melhor pudesse provar."""
    return not r["falta"] and not r["divergentes"] and len(r["confirmadas"]) == sum(1 for a in aps if a[2] or a[3] == "anulada") \
        and all(v == ["ok", "ok"] for v in r["prova"].values())


def conferir_cadernos(con, data_dir, refazer=False, log=print):
    """Confere os cadernos novos ou que mudaram desde a última vez. Devolve quantos foram lidos."""
    from .pipeline import destino_pdf
    textos = {}
    linhas = defaultdict(list)
    for r in con.execute("""SELECT a.caderno_id, a.numero, a.letra, a.gabarito_status, a.letras_json, q.id, q.enunciado,
                                   q.alt_correta_ordem FROM aplicacao a JOIN questao q ON q.id = a.questao_id
                            ORDER BY a.caderno_id, a.numero"""):
        linhas[r[0]].append(r)
    feitos = {r[0]: r[1:] for r in con.execute("SELECT caderno_id, chave, resultado FROM caderno_conferencia")}
    pendentes = []
    for cad, concurso, prova, gab, gabs in con.execute(
            "SELECT id, concurso_id, url_prova, url_gabarito, gabarito_urls FROM caderno").fetchall():
        aps = linhas.get(cad, [])
        base = [prova, gab, gabs, [tuple(r)[1:7] for r in aps]]
        antiga, chave = (hashlib.sha256(json.dumps([v, *base]).encode()).hexdigest() for v in (VERSAO, VERSAO + VERSAO_LEITURA))
        feito = feitos.get(cad, ("", None))
        if not refazer and (feito[0] == chave or feito[0] == antiga and _tudo_provado(json.loads(feito[1]), aps)):
            continue
        pendentes.append((cad, concurso, prova, json.loads(gabs) if gabs else [gab] if gab else [], aps, chave))
    if not pendentes:
        return 0
    for q, o, t in con.execute("SELECT questao_id, ordem, texto FROM alternativa"):
        textos[q, o] = t
    tarefas = []
    for cad, concurso, prova, gabs, aps, _ in pendentes:
        banca, slug = concurso.split(":", 1)
        pasta = Path(data_dir) / "raw" / banca / slug / "pdfs"
        questoes, guardadas = [], {}
        for _, n, letra, status, lj, qid, enunciado, _o in aps:
            mapa = json.loads(lj)
            ce = len(mapa) == 2
            i = ord(letra) - 65 if letra else None
            questoes.append((n, letra, enunciado, textos.get((qid, mapa[i]), "") if i is not None and i < len(mapa) else "",
                             ce))
            if status == "anulada":
                guardadas[n] = (gabarito_posicional.ANULADA, ce)
            elif letra:
                guardadas[n] = ({"A": "C", "B": "E"}.get(letra, letra) if ce else letra, ce)
        tarefas.append((str(destino_pdf(pasta, prova)), [str(destino_pdf(pasta, g)) for g in gabs], questoes, guardadas))
    log(f"conferindo {len(tarefas)} caderno(s) com o PDF...")
    for i in range(0, len(tarefas), LOTE):          # grava aos poucos: interromper não perde o que já foi conferido
        resultados = mapear(_conferir_caderno, tarefas[i:i + LOTE], minimo=12, bloco=3)
        con.executemany("INSERT OR REPLACE INTO caderno_conferencia (caderno_id, chave, resultado) VALUES (?,?,?)",
                        [(p[0], p[5], json.dumps(r)) for p, r in zip(pendentes[i:], resultados)])
        con.commit()
        if len(tarefas) > LOTE:
            log(f"  {min(i + LOTE, len(tarefas))}/{len(tarefas)}")
    return len(tarefas)


# ------------------------------------------------------------- por questão
def _selo(aps, q, cadernos, humano, corrigida):
    """(selo, motivos) de uma questão. `aps`: aplicações (caderno, número, letra, status, letras_json)."""
    if humano == "erro":
        return "conferir", ["voce_erro"]
    if any(a[3] == "anulada" for a in aps):
        return "anulada", []
    com_letra = [a for a in aps if a[2]]
    if not com_letra or q["alt_correta_ordem"] is None:
        return "sem_gabarito", []
    motivos, ordens, provadas, preliminares = set(), set(), 0, 0
    for cad, n, letra, _, lj in com_letra:
        mapa, i = json.loads(lj), ord(letra) - 65
        ordens.add(mapa[i] if i < len(mapa) else None)
        k = cadernos[cad]
        r, faltas = k["resultado"], set()
        s_num, s_letra = r["prova"].get(str(n), ("nd", "nd"))
        if str(n) in r["divergentes"]:
            motivos.add("gabarito_diverge")
        if s_num == "outra":
            motivos.add("numero_diverge")
        if s_letra == "outra":
            motivos.add("letra_diverge")
        if r["falta"]:
            faltas.add("sem_pdf")
        elif n not in r["ok"]:
            faltas.add("gabarito_nao_relido")
        if "sem_pdf" not in faltas and s_num == "nd":
            faltas.add("numero_nao_localizado")
        if k["qa"] != "ok" and s_letra == "nd":
            faltas.add("letra_nao_localizada")
        if k["vinculo"] == "baixa":
            faltas.add("vinculo")
        if faltas:
            motivos |= {("falta", f) for f in faltas}
        elif k["situacao"] == "definitivo":
            provadas += 1
        else:
            preliminares += 1
    if len(ordens) > 1 or ordens != {q["alt_correta_ordem"]}:
        motivos.add("divergem")
    graves = sorted(m for m in motivos if isinstance(m, str))
    if humano == "ok":
        return "confirmada", ["voce_ok"]
    if corrigida and provadas + preliminares == 0:
        return "confirmada", ["voce_corrigiu"]
    if q["qa_status"] != "ok":
        graves.append("leitura")
    if graves:
        return "conferir", graves
    if provadas:
        return "confirmada", []       # basta um caderno definitivo provado, sem ninguém discordar
    if preliminares:
        return "preliminar", []
    return "conferir", sorted({m[1] for m in motivos})


def selar(con, ids=None):
    """Recalcula o selo (de todas as questões, ou só de `ids`) a partir do que já foi conferido. {selo: quantas}."""
    garantir(con)
    ids = None if ids is None else [i for i in ids if i]
    so = "" if ids is None else f" WHERE {{}} IN ({','.join('?' * len(ids))})"
    args = ids or ()
    cadernos = {}
    for cad, sit, vinc, qa, res in con.execute(
            """SELECT k.id, k.gabarito_situacao, k.gabarito_vinculo, k.qa_status, c.resultado FROM caderno k
               LEFT JOIN caderno_conferencia c ON c.caderno_id = k.id"""):
        r = json.loads(res) if res else {"confirmadas": [], "divergentes": {}, "prova": {}, "falta": ["prova"]}
        r["ok"] = set(r["confirmadas"])
        cadernos[cad] = {"situacao": sit, "vinculo": vinc, "qa": qa, "resultado": r}
    aps = defaultdict(list)
    for r in con.execute("SELECT questao_id, caderno_id, numero, letra, gabarito_status, letras_json FROM aplicacao"
                         + so.format("questao_id"), args):
        aps[r[0]].append(tuple(r)[1:])
    humanos = dict(con.execute("SELECT questao_id, estado FROM conferencia"))
    corrigidas = {r[0] for r in con.execute("SELECT questao_id FROM questao_corrigida")}
    contagem, linhas = Counter(), []
    for qid, ordem, qa in con.execute("SELECT id, alt_correta_ordem, qa_status FROM questao" + so.format("id"),
                                      args).fetchall():
        if qid not in aps:
            continue
        selo, motivos = _selo(aps[qid], {"alt_correta_ordem": ordem, "qa_status": qa}, cadernos, humanos.get(qid),
                              qid in corrigidas)
        contagem[selo] += 1
        linhas.append((qid, selo, json.dumps(motivos), VERSAO))
    con.execute("DELETE FROM questao_confianca" + so.format("questao_id"), args)
    con.executemany("INSERT INTO questao_confianca VALUES (?,?,?,?)", linhas)
    con.commit()
    return {s: contagem[s] for s in SELOS}


def reselar(con, ids):
    """Depois de uma decisão sua (conferir, corrigir): atualiza o selo na hora. Banco nunca conferido fica como está."""
    garantir(con)
    if ids and con.execute("SELECT 1 FROM questao_confianca LIMIT 1").fetchone():
        selar(con, list(ids))


def executar(caminho_db, data_dir, refazer=False, log=print):
    """Confere o que falta com os PDFs e regrava o selo de todas as questões."""
    from .core.db import Banco
    Banco(caminho_db).fechar()              # garante as tabelas e colunas em banco antigo
    con = sqlite3.connect(str(caminho_db))
    garantir(con)
    conferir_cadernos(con, data_dir, refazer, log)
    contagem = selar(con)
    motivos = Counter(m for (ms,) in con.execute("SELECT motivos FROM questao_confianca WHERE selo='conferir'")
                      for m in json.loads(ms))
    con.close()
    return contagem, dict(motivos.most_common())
