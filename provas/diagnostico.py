"""Diagnóstico: onde o sistema tem dificuldade e por quê (comando `diagnostico`; o autopilot gera no fim de cada rodada).

Os números do resumo dizem quanto falta; aqui sai a causa, o lugar e alguns exemplos de cada dificuldade, em ordem de
tamanho, mais a comparação com a rodada anterior. Vai para `diagnostico.txt`, curto o bastante para ser colado inteiro
numa conversa. Só lê o banco: não muda questão nenhuma (as medidas de cada rodada ficam em `rodada_historico`).
"""
import csv
import json
import os
import platform
import random
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

ESQUEMA = """CREATE TABLE IF NOT EXISTS rodada_historico (
  id INTEGER PRIMARY KEY, medidas TEXT NOT NULL, tempos TEXT NOT NULL, em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS rodada_foto (      -- como cada questão estava quando a rodada começou (`fotografar`)
  questao_id TEXT PRIMARY KEY, selo TEXT, nivel TEXT, artigos TEXT NOT NULL) WITHOUT ROWID;"""
ARQUIVO = "diagnostico.txt"
AVALIACAO = Path(__file__).resolve().parent.parent / "avaliacao"
ROTULOS_JURIDICA = AVALIACAO / "juridica.csv"
# o segundo não entra na régua do reordenador: foi sorteado só entre as já confirmadas, e a deixaria otimista
ROTULOS_ARTIGO = (AVALIACAO / "artigos.csv", AVALIACAO / "artigos_confirmados.csv")
# outros artigos que as mesmas questões também cobram (um por item ou alternativa). Separados porque artigos.csv escolhe o corte do reordenador
ROTULOS_TAMBEM = AVALIACAO / "artigos_tambem.csv"
EXEMPLOS = 4
LUGARES = 8
VISIVEL = "NOT EXISTS (SELECT 1 FROM questao_removida rm WHERE rm.questao_id = {q})"
# medida -> (rótulo, +1 se subir é bom, -1 se é ruim, 0 se não diz nada)
MEDIDAS = {
    "questoes": ("questões no banco", 0), "visiveis": ("questões que ficam para estudo", 0),
    "confirmada": ("respostas confirmadas", 1), "conferir": ("respostas a conferir", -1),
    "sem_gabarito": ("questões sem gabarito", -1), "cadernos_revisar": ("cadernos em revisão", -1),
    "cadernos_falha": ("cadernos sem nenhuma questão lida", -1), "artigo_ok": ("questões com artigo confirmado", 1),
    "artigo_revisar": ("questões com artigo só sugerido", 0), "lei_sem_artigo": ("de Direito, sem artigo confirmado", -1),
    "sem_lei": ("de Direito, sem lei nenhuma", -1), "juridica_sim": ("confirmadas como de Direito", 0),
    "juridica_revisar": ("em dúvida se são de Direito", -1), "artigo_barrado": ("artigos barrados na conferência final", -1),
    "texto_defeito": ("questões com defeito de leitura", -1),
}

# sobem e descem quando a exigência muda, não só quando a leitura melhora ou piora
EXPLICADAS = {"artigo_ok", "lei_sem_artigo", "sem_lei", "juridica_revisar", "artigo_barrado"}


def _tem(con, tabela):
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tabela,)).fetchone())


def _um(con, sql, *args):
    return con.execute(sql, args).fetchone()[0]


def _curto(texto, n=110):
    texto = " ".join((texto or "").split())
    return texto if len(texto) <= n else texto[:n - 1] + "…"


def _causa(alerta):
    """O alerta sem os números e nomes do caso, para juntar os iguais."""
    alerta = re.sub(r"\(\[.*?\]\)|\[.*?\]|'[^']*'|\"[^\"]*\"", "", str(alerta))
    alerta = re.sub(r"^quest(?:ão|ões)\s+[\d, e]+:\s*", "", alerta)
    alerta = re.sub(r"\d+(?:[.,]\d+)*", "N", alerta)
    alerta = re.sub(r"\(nº N.*$", "(nº ...)", alerta)                      # a lista de questões não separa causas iguais
    alerta = re.sub(r"\bN(?:\s*(?:,|e|;|a|-)\s*N)+\b", "N...", alerta)
    return _curto(alerta, 100).strip(" :;,()") or "sem descrição"


def _alertas(texto):
    try:
        lista = json.loads(texto or "[]")
    except ValueError:
        return [texto]
    return lista if isinstance(lista, list) else [lista]


def _preparar(con):
    """Garante as tabelas das etapas (banco novo ou que ainda não passou por alguma delas)."""
    from . import confianca, limpeza
    from .enrich import juridica, mapa, reranker
    con.executescript(mapa.ESQUEMA.split("DROP VIEW")[0])
    mapa._garantir_etapas(con)
    con.executescript(mapa.ESQUEMA + juridica.ESQUEMA)
    confianca.garantir(con)
    limpeza.garantir(con)
    con.executescript(ESQUEMA + reranker.ESQUEMA)


DE_DIREITO = f"""(SELECT j.questao_id AS id FROM questao_juridica j WHERE j.nivel = 'sim' AND {VISIVEL.format(q='j.questao_id')})"""


def medidas(con):
    selos = dict(con.execute("SELECT selo, COUNT(*) FROM questao_confianca GROUP BY 1"))
    cad = dict(con.execute("SELECT qa_status, COUNT(*) FROM caderno GROUP BY 1"))
    ok = _um(con, "SELECT COUNT(DISTINCT questao_id) FROM questao_artigo WHERE status='ok'")
    return {
        "questoes": _um(con, "SELECT COUNT(*) FROM questao"),
        "visiveis": _um(con, f"SELECT COUNT(*) FROM questao q WHERE {VISIVEL.format(q='q.id')}"),
        "confirmada": selos.get("confirmada", 0), "conferir": selos.get("conferir", 0), "sem_gabarito": selos.get("sem_gabarito", 0),
        "cadernos_revisar": cad.get("revisar", 0), "cadernos_falha": cad.get("falha", 0), "artigo_ok": ok,
        "artigo_revisar": _um(con, "SELECT COUNT(DISTINCT questao_id) FROM questao_artigo") - ok,
        "lei_sem_artigo": _um(con, f"SELECT COUNT(*) FROM {DE_DIREITO} d WHERE NOT EXISTS "
                                   "(SELECT 1 FROM questao_artigo a WHERE a.questao_id = d.id AND a.status='ok')"),
        "sem_lei": _um(con, f"SELECT COUNT(*) FROM {DE_DIREITO} d WHERE NOT EXISTS (SELECT 1 FROM questao_lei l WHERE l.questao_id = d.id)"),
        "juridica_sim": _um(con, f"SELECT COUNT(*) FROM {DE_DIREITO}"),
        "juridica_revisar": _um(con, f"SELECT COUNT(*) FROM questao_juridica j WHERE nivel='revisar' AND {VISIVEL.format(q='j.questao_id')}"),
        "artigo_barrado": _um(con, "SELECT COUNT(*) FROM questao_artigo_duvida"),
        "texto_defeito": _um(con, "SELECT COUNT(*) FROM questao WHERE qa_status != 'ok'"),
    }


def _comparar(agora, antes):
    for k, (rotulo, bom) in MEDIDAS.items():
        linha = f"  {rotulo:40} {agora[k]:>8}"
        if antes and k in antes:
            d = agora[k] - antes[k]
            linha += f"  {d:+d}" + ("" if not bom else "  melhorou" if d * bom > 0 else "  caiu, veja O QUE MUDOU" if k in EXPLICADAS else "  piorou") \
                if d else "  igual"
        yield linha
    if agora["juridica_sim"]:
        partes = [f"{m['artigo_ok'] / m['juridica_sim']:.0%}" for m in (antes, agora) if m and m.get("juridica_sim")]
        yield f"  de cada 100 questões de Direito, com artigo confirmado: {' -> '.join(partes)}"


def fotografar(caminho_db):
    """Guarda como cada questão está agora (selo, se é de Direito, artigos confirmados), para o diagnóstico do fim da rodada dizer
    quais mudaram e por quê. O autopilot chama antes de mexer em qualquer coisa."""
    from .enrich.mapa import desfazer_pela_metade
    desfazer_pela_metade(caminho_db)            # a comparação é com a última rodada inteira
    con = sqlite3.connect(str(caminho_db))
    try:
        _preparar(con)
        with con:
            con.execute("DELETE FROM rodada_foto")
            con.execute(f"""INSERT INTO rodada_foto SELECT q.id, c.selo, CASE WHEN {VISIVEL.format(q='q.id')} THEN j.nivel ELSE 'fora' END, COALESCE(x.a, '')
                FROM questao q LEFT JOIN questao_confianca c ON c.questao_id = q.id LEFT JOIN questao_juridica j ON j.questao_id = q.id
                LEFT JOIN (SELECT questao_id, group_concat(norma_id || '#' || artigo || '#' || fonte, '|') AS a FROM questao_artigo
                           WHERE status = 'ok' GROUP BY 1) x ON x.questao_id = q.id""")
    finally:
        con.close()


def _o_que_mudou(con):
    foto = {q: (s, n, a) for q, s, n, a in con.execute("SELECT questao_id, selo, nivel, artigos FROM rodada_foto")}
    if not foto:
        return
    yield "\n== O QUE MUDOU, QUESTÃO A QUESTÃO, DESDE O COMEÇO DESTA RODADA"
    selos, niveis = dict(con.execute("SELECT questao_id, selo FROM questao_confianca")), {}
    visivel = {q for (q,) in con.execute(f"SELECT id FROM questao q WHERE {VISIVEL.format(q='q.id')}")}
    niveis = {q: n if q in visivel else "fora" for q, n in con.execute("SELECT questao_id, nivel FROM questao_juridica")}
    agora = defaultdict(dict)
    for q, n, a, f, s in con.execute("SELECT questao_id, norma_id, artigo, fonte, status FROM questao_artigo"):
        agora[q][n, a] = (f, s)
    barrados = {(q, n, a): m for q, n, a, m in con.execute("SELECT questao_id, norma_id, artigo, motivo FROM questao_artigo_duvida")}
    nomes = {"sim": "de Direito", "revisar": "em dúvida", "nao": "não é de Direito", "fora": "fora do estudo"}
    for titulo, velho, novo, rot in (("selo da resposta", 0, selos, {}), ("é de Direito?", 1, niveis, nomes)):
        troca, casos = Counter(), defaultdict(list)
        for q, antes in sorted(foto.items()):
            a, b = antes[velho], novo.get(q)
            if a and b and a != b:
                troca[f"{rot.get(a, a)} -> {rot.get(b, b)}"] += 1
                casos[f"{rot.get(a, a)} -> {rot.get(b, b)}"].append(q)
        yield f"  {titulo}: " + ("nenhuma troca" if not troca else f"{sum(troca.values())} trocas")
        yield from _lista(troca, {k: _textos(con, qs, 3) for k, qs in casos.items()}, 6)
    conta, casos = Counter(), defaultdict(list)
    for q in sorted(foto.keys() | agora.keys()):
        antes = dict((tuple(x.split("#")[:2]), x.split("#")[2]) for x in foto.get(q, ("", "", ""))[2].split("|") if x)
        depois = {k: f for k, (f, s) in agora.get(q, {}).items() if s == "ok"}
        if antes.keys() == depois.keys():
            continue
        if antes and not depois:
            k = min(antes)
            if (q, *k) in barrados:
                por = f"barrado na conferência ({barrados[(q, *k)]})"
            elif k in agora.get(q, {}):
                por = "continua sugerido, abaixo da certeza exigida agora"
            else:
                por = "o método passou a apontar outro artigo" if agora.get(q) else "o método não aponta mais nenhum"
            nome = f"perdeu o artigo ({FONTES.get(antes[k], antes[k])}): {por}"
            caso = f"era {k[0]} art. {k[1]}"
        elif depois and not antes:
            k = min(depois)
            nome = ("questão nova com artigo" if q not in foto else "ganhou o artigo") + f" ({FONTES.get(depois[k], depois[k])})"
            caso = f"{k[0]} art. {k[1]}"
        else:
            nome = "trocou de artigo"
            caso = " -> ".join(", ".join(f"{n} art. {a}" for n, a in sorted(d)) for d in (antes, depois))
        conta[nome] += 1
        casos[nome].append((q, caso))
    yield "  artigo confirmado: " + ("nada mudou" if not conta else f"{sum(conta.values())} mudanças")
    yield from _lista(conta, {k: [f"{caso} | {t}" for (q, caso), t in zip(sel, _textos(con, [q for q, _ in sel], len(sel), sortear=False))]
                              for k, v in casos.items() for sel in [_sortear(v)]}, 14)


def _sortear(casos, n=EXEMPLOS):
    """Exemplos espalhados, os mesmos para a mesma lista: os primeiros da ordem eram sempre iguais e não diziam nada de novo."""
    casos = list(casos)
    return casos if len(casos) <= n else random.Random(len(casos)).sample(casos, n)


def _textos(con, ids, n=EXEMPLOS, sortear=True, tamanho=150):
    saida = []
    for q in _sortear(ids, n) if sortear else ids:
        texto = con.execute("SELECT enunciado FROM questao WHERE id=?", (q,)).fetchone()
        saida.append(f"{q[:12]} | {_curto(texto[0] if texto else 'não está mais no banco', tamanho)}")
    return saida


def _lista(contagem, exemplos=None, n=LUGARES):
    for chave, k in sorted(contagem.items(), key=lambda t: (-t[1], str(t[0])))[:n]:
        yield f"  {k:7}  {chave}"
        for e in _sortear((exemplos or {}).get(chave, ())):
            yield f"             ex.: {e}"
    if len(contagem) > n:
        yield f"           … e mais {len(contagem) - n} tipo(s), {sum(sorted(contagem.values())[:-n])} caso(s)"


def _cadernos(con):
    yield "\n== CADERNOS SEM NENHUMA QUESTÃO LIDA (todos)"
    sql = """SELECT k.id, k.concurso_id, g.nome, k.tipo, k.qa_alertas, k.url_prova FROM caderno k JOIN cargo g ON g.id = k.cargo_id
             WHERE k.qa_status = ? ORDER BY k.concurso_id, k.id"""
    linhas = con.execute(sql, ("falha",)).fetchall()
    for cad, conc, cargo, tipo, alertas, url in linhas[:40]:
        motivo = "; ".join(_curto(a, 90) for a in _alertas(alertas)[:2]) or "sem alerta gravado"
        yield f"  caderno {cad} {conc} | {_curto(cargo, 50)} | tipo {tipo} | {motivo}"
        yield f"             {url}"
    if not linhas:
        yield "  nenhum"
    yield "\n== CADERNOS EM REVISÃO, POR CAUSA (um caderno pode ter mais de uma)"
    causas, exemplos = Counter(), defaultdict(list)
    for cad, conc, cargo, _, alertas, _ in con.execute(sql, ("revisar",)):
        vistas = {}
        for a in _alertas(alertas):
            vistas.setdefault(_causa(a), a)
        for causa, a in vistas.items():
            causas[causa] += 1
            exemplos[causa].append(f"caderno {cad} {conc} | {_curto(cargo, 40)} | {_curto(a, 90)}")
    yield from _lista(causas, exemplos, 12)


def _respostas(con):
    from .confianca import MOTIVOS
    onde = defaultdict(lambda: (Counter(), []))
    sql = """SELECT c.selo, c.motivos, c.questao_id, MIN(k.concurso_id), MIN(k.id), MIN(a.numero) FROM questao_confianca c
             JOIN aplicacao a ON a.questao_id = c.questao_id JOIN caderno k ON k.id = a.caderno_id
             WHERE c.selo IN ('conferir', 'sem_gabarito') GROUP BY c.questao_id"""
    for selo, motivos, q, conc, cad, num in con.execute(sql):
        for m in _alertas(motivos) if selo == "conferir" else ["sem_gabarito"]:
            conta, ex = onde[m]
            conta[conc] += 1
            if len(ex) < EXEMPLOS:
                ex.append(f"questão {num} do caderno {cad} ({q[:12]})")
    yield "\n== RESPOSTAS SEM SELO, POR MOTIVO E ONDE SE CONCENTRAM"
    for m, (conta, ex) in sorted(onde.items(), key=lambda t: -sum(t[1][0].values())):
        yield f"  {sum(conta.values()):7}  {MOTIVOS.get(m, 'sem gabarito publicado ou encontrado' if m == 'sem_gabarito' else m)}"
        yield "             onde: " + ", ".join(f"{c} {k}" for c, k in conta.most_common(6)) + (f" … (+{len(conta) - 6})" if len(conta) > 6 else "")
        yield "             ex.: " + "; ".join(ex)
    if not onde:
        yield "  nenhuma"
    yield "\n== DEFEITOS DE LEITURA DO TEXTO (questões em revisão)"
    causas, exemplos = Counter(), defaultdict(list)
    for motivo, conc, cad, num, texto in con.execute(
            """SELECT q.qa_motivo, MIN(k.concurso_id), MIN(k.id), MIN(a.numero), q.enunciado FROM questao q JOIN aplicacao a ON a.questao_id = q.id
               JOIN caderno k ON k.id = a.caderno_id WHERE q.qa_status != 'ok' GROUP BY q.id ORDER BY q.id"""):
        c = _causa(motivo or "")
        causas[c] += 1
        exemplos[c].append(f"questão {num} do caderno {cad} {conc} | {_curto(texto, 120)}")
    yield from _lista(causas, exemplos, 12)
    yield from _vigias(con)
    yield from _furos_nas_leis(con)


# Texto que a leitura não deveria deixar passar numa questão aprovada: cada vigia nasceu de um defeito que já aconteceu
VIGIAS = (
    ("comentário da banca dentro do enunciado ou do texto de apoio (pode entregar a resposta)",
     "(q.enunciado GLOB '*USTIFICATIVA [-–]*' OR q.texto_apoio LIKE '%<FimJust>%')"),
    ("justificativa da banca dentro de uma alternativa (entrega a resposta)",
     "EXISTS (SELECT 1 FROM alternativa t WHERE t.questao_id = q.id AND t.texto GLOB '*USTIFICATIVA*')"),
    ("título da parte seguinte da prova colado numa alternativa",
     "EXISTS (SELECT 1 FROM alternativa t WHERE t.questao_id = q.id AND (t.texto GLOB '*[.;] Bloco [IVX]*' OR t.texto GLOB '*[.;] CONHECIMENTOS *' "
     "OR t.texto GLOB '*[.;] MÓDULO [IVX]*' OR t.texto GLOB '*[.;] PROVA *'))"),
    ("o enunciado começa no meio de uma frase", "q.enunciado GLOB '[a-zà-ú]*' AND COALESCE(q.texto_apoio, '') = ''"),
    ("duas alternativas iguais", "(SELECT COUNT(*) - COUNT(DISTINCT lower(trim(t.texto))) FROM alternativa t WHERE t.questao_id = q.id) > 0"),
    ("a questão anterior do caderno ficou sem alternativas",
     "EXISTS (SELECT 1 FROM aplicacao a JOIN aplicacao b ON b.caderno_id = a.caderno_id AND b.numero = a.numero - 1 WHERE a.questao_id = q.id "
     "AND NOT EXISTS (SELECT 1 FROM alternativa t WHERE t.questao_id = b.questao_id) "
     "AND EXISTS (SELECT 1 FROM alternativa t WHERE t.questao_id = q.id))"),
    ("alternativa com o começo de outra questão",
     "EXISTS (SELECT 1 FROM alternativa t WHERE t.questao_id = q.id AND length(t.texto) > 200 AND (t.texto LIKE '%Assinale a %' OR t.texto LIKE '%assinale a op%'))"),
    ("alternativa vazia", "EXISTS (SELECT 1 FROM alternativa t WHERE t.questao_id = q.id AND trim(t.texto) = '')"),
)


def _vigias(con):
    yield "\n== VIGIAS DA EXTRAÇÃO: QUESTÕES APROVADAS QUE AINDA PARECEM MAL LIDAS (o certo é zero)"
    for nome, onde in VIGIAS:
        achadas = con.execute(f"SELECT q.id, q.enunciado FROM questao q WHERE q.qa_status = 'ok' AND {VISIVEL.format(q='q.id')} "
                              f"AND {onde} ORDER BY q.id").fetchall()
        yield f"  {len(achadas):7}  {nome}"
        for q, texto in _sortear(achadas):
            conc, cad, num = con.execute("SELECT k.concurso_id, k.id, a.numero FROM aplicacao a JOIN caderno k ON k.id = a.caderno_id "
                                         "WHERE a.questao_id = ? ORDER BY k.id LIMIT 1", (q,)).fetchone() or ("?", "?", "?")
            yield f"             ex.: {q[:12]} questão {num} do caderno {cad} {conc} | {_curto(texto, 100)}"


def _furos_nas_leis(con):
    """[(norma, [números que faltam])]: artigo que não entrou esconde o certo e entrega o texto dele ao anterior. As emendas ficam
    fora: a numeração que aparece nelas é a da Constituição."""
    if not _tem(con, "norma_dispositivo"):
        return
    numeros = defaultdict(set)
    for n, a in con.execute("SELECT DISTINCT norma_id, artigo FROM norma_dispositivo WHERE norma_id NOT LIKE 'ec:%'"):
        if m := re.match(r"\d+", a or ""):
            numeros[n].add(int(m[0]))
    furos = {n: [i for i in range(1, max(s)) if i not in s] for n, s in numeros.items()}
    furos = sorted(((n, f) for n, f in furos.items() if f), key=lambda x: (-len(x[1]), x[0]))
    yield f"\n== TEXTO DAS LEIS: ARTIGOS QUE FALTAM NA NUMERAÇÃO ({len(furos)} de {len(numeros)} leis; quase sempre a própria página do Planalto pula os revogados)"
    for n, f in furos[:LUGARES]:
        yield f"  {len(f):7}  {n}: {', '.join(map(str, f[:12]))}{'...' if len(f) > 12 else ''}"


REGRAS = {
    "cita_norma": "cita uma lei e a pergunta se apoia nela", "norma_so_mencionada": "cita uma lei, mas o texto não parece de Direito",
    "texto_contradiz_sim": "a regra diria Direito, o texto não parece", "texto_contradiz_nao": "a regra descartaria, mas o texto parece de Direito",
    "banca_juridica": "prova só de Direito (OAB)", "disciplina_juridica_confirmada": "a disciplina é de Direito e o texto confirma",
    "disciplina_juridica+termo": "a disciplina é de Direito e há termo jurídico", "disciplina_juridica_sugerida": "a disciplina seria de Direito, sem confirmação",
    "termos_juridicos": "vários termos jurídicos", "assunto_juridico": "o assunto é jurídico", "texto": "o texto parece de Direito",
    "termo_juridico_sem_norma": "um termo jurídico, sem lei citada", "dominio_desconhecido": "disciplina desconhecida",
    "vocabulario_fraco": "poucas palavras jurídicas", "texto_fraco": "o texto não decide",
    "disciplina_fora_do_direito": "a disciplina é de outra área", "disciplina_nao_juridica": "a disciplina não é jurídica",
    "assunto_fora_do_direito": "o assunto é de outra área", "lingua_portuguesa": "língua portuguesa", "lingua_inglesa": "língua inglesa",
    "lingua_espanhola": "língua espanhola", "texto+cargo_juridico": "termo jurídico em prova de cargo jurídico",
    "vocabulario_juridico_sem_termo_forte": "vocabulário jurídico, sem termo decisivo",
    "sem_sinal_juridico+dominio_provavel": "nenhum sinal jurídico, e a disciplina provável é de outra área",
}
_CERTEZA = re.compile(r"assunto parece Direito: (\d+)%")


def _rotulos_juridica():
    """{começo do id: 'sim' | 'nao'} das questões lidas à mão (avaliacao/juridica.csv)."""
    try:
        with open(ROTULOS_JURIDICA, encoding="utf-8") as f:
            return {r["questao_id"]: r["juridica"] for r in csv.DictReader(f, delimiter=";") if r["juridica"] in ("sim", "nao")}
    except OSError:
        return {}


def _juridicas(con):
    yield "\n== É DE DIREITO? COMO O FILTRO DECIDIU (sim fica, revisar fica em dúvida, nao sai sozinha)"
    grupos, exemplos, baixa, certezas = defaultdict(Counter), defaultdict(list), [], defaultdict(Counter)
    rot, conta, erros = _rotulos_juridica(), Counter(), []
    for q, nivel, regra, motivos, texto in con.execute("SELECT j.questao_id, j.nivel, j.regra, j.motivos, q.enunciado FROM questao_juridica j "
                                                       "JOIN questao q ON q.id = j.questao_id ORDER BY j.questao_id"):
        nome = REGRAS.get(regra, regra)
        grupos[nivel][nome] += 1
        m = _CERTEZA.search(motivos)
        if nivel == "revisar" and m:
            certezas[nome][min(int(m.group(1)) // 10, 9)] += 1
        if nivel == "revisar":
            exemplos[nome].append(f"{q[:12]} {m.group(0).split(': ')[1] if m else ''} | {_curto(texto, 130)}")
        if nivel == "sim" and m and int(m.group(1)) < 50:
            baixa.append((int(m.group(1)), q, texto))
        certo = rot.get(q)
        if certo and nivel != "revisar":
            conta[nivel, nivel == certo] += 1
            if nivel != certo:
                erros.append(f"{q[:12]} é {certo}, o filtro disse {nivel} ({nome}) | {_curto(texto, 120)}")
    for nivel in ("sim", "revisar", "nao"):
        yield f"  {nivel}: {sum(grupos[nivel].values())}"
        yield from ("  " + x for x in _lista(grupos[nivel], exemplos if nivel == "revisar" else None, 10))
    yield "  em dúvida, por quanto o texto parece de Direito (quantas em 0-9%, 10-19%, ... 90-100%): mostra onde um limite resolveria"
    for nome, faixas in sorted(certezas.items(), key=lambda t: -sum(t[1].values())):
        yield f"    {' '.join(f'{faixas[i]:5}' for i in range(10))}  {nome}"
    yield f"  aceitas como Direito com o texto dizendo menos de 50% (só entram porque citam a lei em que se apoiam): {len(baixa)}"
    for p, q, texto in sorted(baixa)[:EXEMPLOS * 2]:
        yield f"             ex.: {q[:12]} {p}% | {_curto(texto, 130)}"
    if conta:
        for nivel in ("sim", "nao"):
            n = conta[nivel, True] + conta[nivel, False]
            yield f"  conferido com as lidas à mão que estão neste banco: '{nivel}' certo em {conta[nivel, True]} de {n}"
        for e in erros[:12]:
            yield f"             ERRO: {e}"


FONTES = {"citado": "a questão cita o artigo", "inferido_literal_enunciado": "o enunciado transcreve o artigo", "inferido_vizinho": "questão parecida já rotulada",
          "inferido_copia": "a resposta, o item ou a frase que a banca trocou copia o artigo",
          "inferido_apoio": "o reordenador e o texto da lei apontam o mesmo artigo",
          "inferido_rerank": "parecença com o texto da lei (reordenador)", "revisado": "sua revisão",
          "citado_contexto": "artigo citado só como contexto", "citado_distrator": "artigo citado numa alternativa errada",
          "citado_faixa": "citado dentro de uma faixa (arts. X a Y)"}
DUVIDAS = {"artigo_fora_da_lei": "o artigo não existe no texto baixado da lei (lei ou número lido errado?)",
           "so_no_texto_de_apoio": "o artigo só aparece no texto que a questão manda ler",
           "resposta_desconhecida": "o artigo está numa alternativa e não se sabe qual é a certa",
           "enunciado_cita_outra_lei": "veio de questão parecida, mas o enunciado cita outra lei",
           "constituicao_ou_lei_local": "parece com uma lei federal, mas o enunciado pergunta pela constituição do estado ou por lei local",
           "lei_sem_dono": "lei de cidade, estado ou órgão que a questão inventou ou não diz qual é",
           "lei_fora_do_tempo": "a questão não cita a lei, e ela não valia no dia da prova",
           "lei_so_na_errada": "a lei só é citada numa alternativa errada e as questões parecidas apontam outra"}

# a citação ficou em dúvida em `questao_dispositivo` e mesmo assim o mapa a confirmou: ver enrich/mapa.py
CITADO_POR_OUTRO = ("SELECT x.questao_id, x.norma_id, x.artigo FROM questao_artigo x WHERE x.status='ok' AND x.fonte='citado' AND NOT EXISTS "
                    "(SELECT 1 FROM questao_dispositivo t WHERE t.questao_id = x.questao_id AND t.norma_id = x.norma_id AND t.artigo = x.artigo "
                    "AND t.status='ok') ORDER BY 1, 2, 3")


def _conferencia_dos_artigos(con):
    yield "\n== ARTIGOS: DE ONDE VEIO CADA CONFIRMAÇÃO E O QUE A CONFERÊNCIA FINAL BARROU"
    for fonte, ok, rev in con.execute("SELECT fonte, SUM(status='ok'), SUM(status!='ok') FROM questao_artigo GROUP BY 1 ORDER BY 2 DESC, 1"):
        yield f"  {ok:7}  confirmados, {rev} só sugeridos: {FONTES.get(fonte, fonte)}"
    if _tem(con, "questao_artigo_copia"):
        partes = con.execute("SELECT de, COUNT(*), SUM(parte < 0.7), SUM(parte >= 0.9) FROM questao_artigo_copia GROUP BY 1 ORDER BY 2 DESC").fetchall()
        yield "  cópias da lei por origem (com menos de 70% do texto na lei; com 90% ou mais): " + ("; ".join(f"{d} {n} ({f}; {c})" for d, n, f, c in partes) or "nenhuma")
        novas = con.execute("SELECT COUNT(*) FROM questao_juridica WHERE regra = 'copia_da_lei'").fetchone()[0] if _tem(con, "questao_juridica") else 0
        yield f"  citações sem a lei escrita ao lado, confirmadas porque outro método chegou ao mesmo artigo: {len(con.execute(CITADO_POR_OUTRO).fetchall())}"
        yield f"  questões dadas como de Direito só por copiarem a lei: {novas}"
    motivos, exemplos = Counter(), defaultdict(list)
    for q, n, a, motivo, texto in con.execute("SELECT d.questao_id, d.norma_id, d.artigo, d.motivo, (SELECT trecho FROM questao_dispositivo t "
                                              "WHERE t.questao_id = d.questao_id AND t.norma_id = d.norma_id AND t.artigo = d.artigo LIMIT 1) "
                                              "FROM questao_artigo_duvida d ORDER BY 1, 2, 3"):
        nome = DUVIDAS.get(motivo, motivo)
        motivos[nome] += 1
        if texto:
            visto = f"está escrito: {_curto(texto, 90)}"
        else:       # veio de questão parecida: o que interessa é a lei que a questão cita
            leis = [r[0] for r in con.execute("SELECT DISTINCT norma_id FROM questao_norma_papel WHERE questao_id=? AND papel='enunciado' "
                                              "ORDER BY 1", (q,))]
            visto = f"a questão cita: {', '.join(leis[:4]) or 'nenhuma lei'}"
        exemplos[nome].append(f"{q[:12]} {n} art. {a} | {visto}")
    yield "  barrados (viraram sugestão, não contam como confirmados):" if motivos else "  nenhum barrado"
    yield from _lista(motivos, exemplos)
    funcoes = Counter({f"{f}: {m}": k for f, m, k in con.execute("SELECT funcao, motivo, COUNT(*) FROM questao_dispositivo_funcao GROUP BY 1, 2")})
    if funcoes:
        yield "  papel do artigo citado no enunciado (cobrado confirma; contexto e faixa só sugerem):"
        yield from _lista(funcoes, n=12)


AMOSTRA = {"questões aceitas como de Direito": 8, "questões descartadas sozinhas": 8, "artigos confirmados": 5, "inferido_copia": 12, "inferido_apoio": 12}


def _amostra(con, rodada):
    """Casos sorteados (outros a cada rodada, os mesmos se a rodada é a mesma) dados como certos: é lendo estes que se descobre o erro
    que nenhuma regra acusou."""
    sorteio = random.Random(rodada)
    yield "\n== AMOSTRA PARA LER: CASOS DADOS COMO CERTOS (sorteados; mudam a cada rodada)"
    for titulo, sql in (("questões aceitas como de Direito", f"SELECT id FROM {DE_DIREITO} ORDER BY id"),
                        ("questões descartadas sozinhas", "SELECT questao_id FROM questao_juridica WHERE nivel='nao' ORDER BY questao_id")):
        ids = [q for (q,) in con.execute(sql)]
        yield f"  {titulo}:"
        for q in sorteio.sample(ids, min(len(ids), AMOSTRA[titulo])):
            yield f"    {q[:12]} | {_curto(con.execute('SELECT enunciado FROM questao WHERE id=?', (q,)).fetchone()[0], 260)}"
    linhas = con.execute(CITADO_POR_OUTRO).fetchall() if _tem(con, "questao_dispositivo") else []
    if linhas:
        yield "  citações sem a lei escrita ao lado, confirmadas por outro método:"
    for q, n, a in sorteio.sample(linhas, min(len(linhas), 8)):
        yield f"    {q[:12]} {n} art. {a} | {_curto(con.execute('SELECT enunciado FROM questao WHERE id=?', (q,)).fetchone()[0], 260)}"
    for fonte in ("citado", "inferido_copia", "inferido_apoio", "inferido_literal_enunciado", "inferido_vizinho", "inferido_rerank"):
        linhas = con.execute("SELECT x.questao_id, x.norma_id, x.artigo FROM questao_artigo x WHERE x.status='ok' AND x.fonte=? AND "
                             f"{VISIVEL.format(q='x.questao_id')} ORDER BY 1, 2, 3", (fonte,)).fetchall()
        if linhas:
            yield f"  artigos confirmados porque {FONTES[fonte]}:"
        for q, n, a in sorteio.sample(linhas, min(len(linhas), AMOSTRA.get(fonte, AMOSTRA["artigos confirmados"]))):
            texto, certa = con.execute("SELECT q.enunciado, t.texto FROM questao q LEFT JOIN alternativa t ON t.questao_id = q.id "
                                       "AND t.ordem = q.alt_correta_ordem WHERE q.id=?", (q,)).fetchone()
            yield f"    {q[:12]} {n} art. {a} | {_curto(texto, 200)} => {_curto(certa, 100) or '?'}"


def _por_que_sem_artigo(con):
    """{questão de Direito visível sem artigo confirmado: motivo}, e a disciplina e a lei de cada uma."""
    com_texto = {r[0] for r in con.execute("SELECT DISTINCT norma_id FROM norma_dispositivo")} if _tem(con, "norma_dispositivo") else set()
    leis, notas = defaultdict(set), defaultdict(list)
    for q, n in con.execute("SELECT questao_id, norma_id FROM questao_lei"):
        leis[q].add(n)
    for q, n, s in con.execute("SELECT questao_id, norma_id, score FROM questao_artigo_inferido WHERE metodo='rerank' ORDER BY questao_id, rank"):
        notas[q].append((n, s))
    saida = {}
    for (q,) in con.execute(f"SELECT d.id FROM {DE_DIREITO} d WHERE NOT EXISTS "
                            "(SELECT 1 FROM questao_artigo a WHERE a.questao_id = d.id AND a.status='ok')"):
        if notas.get(q):
            p1, p2 = notas[q][0][1], notas[q][1][1] if len(notas[q]) > 1 else 0.0
            motivo = ("nenhum artigo da lei parece com a questão" if p1 < 0.3 else
                      "empate entre dois artigos" if p2 > p1 * 0.6 else "um artigo na frente, mas abaixo da certeza exigida")
        elif not leis.get(q):
            motivo = "nenhuma lei identificada (doutrina, jurisprudência ou lei não reconhecida)"
        elif not leis[q] & com_texto:
            motivo = "a lei foi identificada, mas o texto dela não foi baixado"
        else:
            motivo = "lei só provável, e nenhum artigo dela passou da certeza exigida"
        saida[q] = (motivo, notas[q][0][0] if notas.get(q) else None, leis.get(q, set()) - com_texto)
    return saida


def _artigos(con):
    sem = _por_que_sem_artigo(con)
    disc = dict(con.execute("SELECT qd.questao_id, d.nome FROM questao_disciplina qd JOIN disciplina d ON d.id = qd.disciplina_id"))
    nomes = {i: n or i for i, n in con.execute("SELECT id, COALESCE(sigla, nome) FROM norma")}
    yield "\n== QUESTÕES DE DIREITO SEM ARTIGO CONFIRMADO: POR QUÊ"
    exemplos = defaultdict(list)
    for q in sorted(sem):
        if len(exemplos[sem[q][0]]) < EXEMPLOS:
            texto = con.execute("SELECT enunciado FROM questao WHERE id=?", (q,)).fetchone()
            exemplos[sem[q][0]].append(f"{q[:12]} [{disc.get(q, '?')}] {_curto(texto[0], 130)}")
    yield from _lista(Counter(m for m, _, _ in sem.values()), exemplos)
    yield "  disciplinas com mais questões sem artigo (sem artigo / total de Direito):"
    total = Counter(disc.get(q, "?") for (q,) in con.execute(f"SELECT id FROM {DE_DIREITO}"))
    falta = Counter(disc.get(q, "?") for q in sem)
    for d, k in falta.most_common(12):
        yield f"  {k:7}  {d}  ({k / total[d]:.0%} de {total[d]})"
    yield "  leis em que mais questões ficaram sem artigo confirmado:"
    yield from _lista(Counter(f"{_curto(nomes.get(n, n), 60)} ({n})" for _, n, _ in sem.values() if n), n=12)
    sem_texto = Counter(n for _, _, ns in sem.values() for n in ns)
    if sem_texto:
        yield "  leis citadas cujo texto falta:"
        yield from _lista(sem_texto, n=12)


def _quase_confirmados(con):
    """Os que ficaram perto do limite, com os dois primeiros da disputa: lendo estes se descobre o sinal que falta."""
    r = con.execute("SELECT modelo FROM calibracao_reranker WHERE id=1").fetchone()
    limiar = (json.loads(r[0]) if r else {}).get("limiar")
    linhas = con.execute(f"""SELECT i.questao_id, i.certeza FROM questao_artigo_inferido i JOIN {DE_DIREITO} d ON d.id = i.questao_id
                             WHERE i.metodo = 'rerank' AND i.certeza IS NOT NULL AND NOT EXISTS (SELECT 1 FROM questao_artigo a
                             WHERE a.questao_id = i.questao_id AND a.status = 'ok') ORDER BY 1""").fetchall()
    if not linhas:
        return
    faixas = Counter(min(int(c * 10), 9) for _, c in linhas)
    yield f"\n== ARTIGO SUGERIDO QUE NÃO FOI CONFIRMADO: A CERTEZA DE CADA UM (exigida hoje: {limiar if limiar is not None else 'nenhuma basta'})"
    yield "  " + ", ".join(f"{i * 10}-{i * 10 + 9}%: {faixas[i]}" for i in range(10) if faixas[i])
    perto = [(q, c) for q, c in linhas if limiar is None or limiar - 0.12 <= c < limiar]
    yield f"  perto do limite: {len(perto)}. Sorteados, com o 1º e o 2º da disputa:"
    for q, c in random.Random(len(perto)).sample(perto, min(8, len(perto))):
        texto, certa = con.execute("SELECT enunciado, alt_correta_texto FROM questao WHERE id=?", (q,)).fetchone()
        yield f"    {q[:12]} {c:.0%} | {_curto(texto, 200)} => {_curto(certa, 110) or '?'}"
        for n, a, p in con.execute("SELECT norma_id, artigo, score FROM questao_artigo_inferido WHERE questao_id=? AND metodo='rerank' ORDER BY rank LIMIT 2", (q,)):
            lei = con.execute("SELECT texto FROM norma_dispositivo WHERE norma_id=? AND artigo=? AND vigente=1 ORDER BY seq LIMIT 1", (n, a)).fetchone()
            yield f"       {p:.2f} {n} art. {a}: {_curto(lei[0] if lei else '?', 110)}"


def _sem_lei(con):
    """De Direito e sem lei: a lei provável ficou perto? É doutrina? É lei que o detector não conhece?"""
    sql = f"FROM {DE_DIREITO} d WHERE NOT EXISTS (SELECT 1 FROM questao_lei l WHERE l.questao_id = d.id)"
    ids = [q for (q,) in con.execute(f"SELECT d.id {sql} ORDER BY 1")]
    if not ids:
        return
    prov = {q: (n, x) for q, n, x in con.execute("SELECT questao_id, norma_id, COALESCE(nota, votos) FROM questao_norma_inferida")}
    disc = dict(con.execute("SELECT qd.questao_id, d.nome FROM questao_disciplina qd JOIN disciplina d ON d.id = qd.disciplina_id"))
    yield f"\n== QUESTÕES DE DIREITO SEM LEI NENHUMA ({len(ids)})"
    perto = Counter("sem palpite" if q not in prov else f"palpite com nota {min(int((prov[q][1] or 0) * 10), 9) * 10}% ou mais" for q in ids)
    yield from _lista(perto, n=11)
    yield "  lei que seria o palpite:"
    casos = defaultdict(list)
    for q in ids:
        if q in prov:
            casos[prov[q][0]].append(q)
    yield from _lista(Counter({n: len(v) for n, v in casos.items()}), {n: _textos(con, v, 2) for n, v in casos.items() if len(v) > 5}, 10)
    yield "  disciplinas (os exemplos são os que nem palpite têm):"
    por = defaultdict(list)
    for q in ids:
        por[disc.get(q, "sem disciplina")].append(q)
    yield from _lista(Counter({d: len(v) for d, v in por.items()}),
                      {d: _textos(con, [q for q in v if q not in prov], 2) for d, v in por.items() if len(v) > 5}, 10)


def _quase_confirmadas(con):
    """Lei provável com artigo de certeza alta que não passou na exigência: é daqui que saem as próximas confirmações, ou a prova de que não devem sair."""
    if not _tem(con, "questao_norma_candidata"):
        return
    quase = con.execute("""SELECT c.questao_id, c.norma_id, c.artigo, c.nota, MAX(c.certeza), c.cobre FROM questao_norma_candidata c
        JOIN questao_juridica j ON j.questao_id = c.questao_id AND j.nivel = 'sim'
        WHERE c.certeza >= 0.88 AND NOT EXISTS (SELECT 1 FROM questao_artigo a WHERE a.questao_id = c.questao_id AND a.status = 'ok')
        GROUP BY c.questao_id ORDER BY c.questao_id""").fetchall()
    faixas = Counter("0,70 ou mais" if n >= 0.7 else "0,30 a 0,70" if n >= 0.3 else "0,10 a 0,30" if n >= 0.1 else "abaixo de 0,10" for _, _, _, n, _, _ in quase)
    yield (f"  lei só provável, artigo com certeza de 0,88 ou mais, e mesmo assim não confirmou: {len(quase)} questões; pela nota da lei: "
           + ", ".join(f"{k}: {v}" for k, v in faixas.most_common()) + ". Sorteadas:")
    for q, n, a, nota, certeza, cobre in _sortear(quase, 8):
        yield f"             ex.: {n} art. {a} (nota da lei {nota}, certeza do artigo {certeza}, cobre {cobre}) | {_textos(con, [q])[0]}"


def _artigos_lidos_a_mao(con):
    """O resultado final (todos os métodos juntos) conferido com as questões lidas à mão (avaliacao/artigos*.csv)."""
    certos = defaultdict(set)
    for caminho in (*ROTULOS_ARTIGO, ROTULOS_TAMBEM):
        if not caminho.exists():
            continue
        with open(caminho, encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter=";"):
                certos[r["questao_id"]] |= {(r["norma_id"], r["artigo"])} if r["artigo"] else set()
    conta, erros, aqui = defaultdict(Counter), [], 0
    for comeco, g in certos.items():
        for (q,) in con.execute("SELECT id FROM questao WHERE id >= ? AND id < ?", (comeco, comeco + "g")).fetchall():
            aqui += 1
            dados = con.execute("SELECT norma_id, artigo, fonte FROM questao_artigo WHERE questao_id=? AND status='ok'", (q,)).fetchall()
            for n, a, fonte in dados:
                conta[fonte][(n, a) in g] += 1
                if (n, a) not in g:
                    erros.append(f"{q[:12]} confirmou {n} art. {a}; o certo é {' ou '.join(f'{x} art. {y}' for x, y in sorted(g)) or 'nenhum artigo de lei'}"
                                 f" | {_textos(con, [q], tamanho=110)[0].split(' | ', 1)[1]}")
            conta["sem artigo confirmado"][True] += not dados
    if aqui:
        yield f"  conferido com {aqui} questões lidas à mão que estão neste banco:"
        for fonte, c in sorted(conta.items(), key=lambda t: -sum(t[1].values())):
            yield (f"    {c[True]:5}  ficaram sem artigo confirmado" if fonte == "sem artigo confirmado" else
                   f"    {c[True]:5} certas de {c[True] + c[False]}: {FONTES.get(fonte, fonte)}")
        for e in erros[:15]:
            yield f"             ERRO: {e}"


def _parecidas(con):
    """As questões parecidas confirmam pouco e já erraram muito: o que passou, o que as outras etapas barraram e casos dos dois, para ler."""
    if not _tem(con, "questao_artigo_vizinho"):
        return
    lim = dict(con.execute("SELECT regra, limiar FROM calibracao_vizinho"))
    grupos = {"confirmou": [], "barrada pelas outras etapas (outra lei provável ou outro artigo pelo texto da lei)": []}
    for q, n, a, sim, conc, regra, com_lei, viz in con.execute(
            "SELECT v.questao_id, v.norma_id, v.artigo, v.similaridade, v.bm25_concorda, v.regra, EXISTS (SELECT 1 FROM questao_norma c WHERE "
            f"c.questao_id = v.questao_id), v.vizinho_id FROM questao_artigo_vizinho v WHERE {VISIVEL.format(q='v.questao_id')} ORDER BY 1"):
        minimo = lim.get("com_lei:concorda" if com_lei else "sem_lei:concorda")
        if regra or (conc and minimo is not None and sim >= minimo):
            grupos["confirmou" if regra else list(grupos)[1]].append((q, n, a, sim, viz))
    yield "  questões parecidas, o que fizeram:"
    for nome, casos in grupos.items():
        yield f"  {len(casos):7}  {nome}"
        for q, n, a, sim, viz in _sortear(casos, 6):
            yield f"             ex.: {n} art. {a} (parecença {sim}, com {viz[:12]}) | {_textos(con, [q])[0]}"


def _precisao(con):
    yield "\n== ACERTO MEDIDO DE CADA MÉTODO (a meta é 90%; a do reordenador, 95%)"
    r = con.execute("SELECT modelo FROM calibracao_reranker WHERE id=1").fetchone()
    modelo = json.loads(r[0]) if r else {}
    m = modelo.get("medicao") or {}
    if m:
        ok = m.get("ok") or {}
        yield f"  reordenador do artigo: acerta o 1º em {m.get('reordenado_top1')} e entre os 10 em {m.get('reordenado_top10')} de {m.get('questoes')} questões"
        yield (f"    confirma {ok['casos']} delas com acerto de {ok['precisao']} (Wilson {ok['wilson']}, certeza >= {ok['limiar']})" if ok else
               "    não confirma nenhuma: a certeza exigida não foi atingida em nenhuma divisão")
        nomes = {"lidas_a_mao": "nas lidas à mão", "citadas": "nas que citam o artigo (citação escondida)"}
        if m.get("regua"):
            yield f"    quem decide o limite são as questões {nomes[m['regua']][4:]}; acerto por faixa de certeza:"
        for grupo, faixas in (m.get("faixas") or {}).items():
            yield f"      {nomes[grupo]}: " + ", ".join(f"{a:.0%}-{b:.0%}: {certas} de {n}" for a, b, n, certas in faixas)
    yield from _artigos_lidos_a_mao(con)
    for tabela, nome in (("calibracao_lei_provavel", "lei provável"), ("calibracao_vizinho", "questões parecidas")):
        if _tem(con, tabela):
            for regra, lim, casos, prec, wil in con.execute(f"SELECT regra, limiar, casos, precisao, wilson FROM {tabela} ORDER BY 1"):
                yield f"  {nome}, {regra}: {prec} em {casos} (Wilson {wil})" + ("" if lim is not None else "  DESLIGADA: não atinge a meta")
    por_palpite = con.execute("""SELECT a.questao_id, a.norma_id, a.artigo, i.nota FROM questao_artigo a JOIN questao_norma_inferida i
        ON i.questao_id = a.questao_id AND i.norma_id = a.norma_id AND i.status = 'revisar'
        WHERE a.status = 'ok' AND a.fonte = 'inferido_rerank' AND NOT EXISTS (SELECT 1 FROM questao_norma c WHERE c.questao_id = a.questao_id) ORDER BY 1""").fetchall() if _tem(con, "questao_norma_inferida") else []
    yield f"  lei só provável que o artigo confirmou: {len(por_palpite)} questões. Sorteadas, para conferir:"
    for q, n, a, nota in _sortear(por_palpite, 6):
        yield f"             ex.: {n} art. {a} (nota da lei {nota}) | {_textos(con, [q])[0]}"
    yield from _quase_confirmadas(con)
    yield from _parecidas(con)
    linhas = con.execute("""SELECT fonte_sugerida, SUM(decisao='certo'), COUNT(*) FROM questao_artigo_revisao
                            WHERE fonte_sugerida IS NOT NULL AND status_sugerido='ok' GROUP BY 1 ORDER BY 3 DESC""").fetchall()
    for fonte, certas, n in linhas:
        yield f"  suas revisões, {fonte}: {certas} certas de {n}"
    e = modelo.get("erros")
    if e:
        yield "\n== ONDE O REORDENADOR ERRA O ARTIGO (questões que citam o artigo, com a citação escondida)"
        yield f"  {e['total']} erros: em {e['fora']} o artigo certo nem entrou na disputa, em {e['total'] - e['fora']} entrou e perdeu"
        for norma, erros, n in e["por_lei"]:
            yield f"  {erros:7}  {norma}  (de {n} questões)"
        for q, certo, dado, p in e["exemplos"]:
            texto = con.execute("SELECT enunciado FROM questao WHERE id=?", (q,)).fetchone()
            yield f"             ex.: certo {certo} | respondeu {dado} (nota {p}) | {_curto(texto[0] if texto else '', 160)}"
    if modelo.get("erros_a_mao"):
        yield "  e nas questões lidas à mão (certeza de quem ainda não tinha visto a questão):"
        for q, certo, dado, p in modelo["erros_a_mao"]:
            yield f"             ex.: certo {certo} | respondeu {dado} (certeza {p:.0%}) | {_textos(con, [q])[0]}"


def _maquina():
    from .paralelo import frase_do_uso, memoria_livre, nucleos
    livre = memoria_livre()
    return (f"{platform.system()} {platform.release()}, Python {platform.python_version()}, {os.cpu_count()} núcleos ({nucleos(4)} usados nas contas)"
            + (f", {livre / 1e9:.1f} GB de memória livre" if livre else "")
            + (f"\n  processos auxiliares que couberam na memória em cada parte dos artigos: {uso}" if (uso := frase_do_uso()) else ""))


def _versoes():
    from .enrich import alinhamento, juridica, lei_provavel, leis, mapa, vizinhos
    return "regras: " + ", ".join(f"{m.__name__.split('.')[-1]} {m.VERSAO}" for m in (juridica, leis, lei_provavel, alinhamento, vizinhos, mapa) if hasattr(m, "VERSAO"))


def gerar(caminho_db, destino=None, tempos=(), falhas_da_coleta=(), gravar=False, demorados=()):
    """(linhas do diagnóstico, linhas do resumo com a comparação). `tempos`: [(etapa, segundos)]; `gravar` guarda as medidas."""
    con = sqlite3.connect(str(caminho_db))
    try:
        _preparar(con)
        agora = medidas(con)
        r = con.execute("SELECT medidas, tempos, em FROM rodada_historico ORDER BY id DESC LIMIT 1").fetchone()
        antes = json.loads(r[0]) if r else None
        resumo = [f"  comparado com a rodada de {r[2][:16]}:" if r else "  primeira rodada com diagnóstico: a comparação começa na próxima",
                  *_comparar(agora, antes)]
        linhas = ["DIAGNÓSTICO DO SISTEMA (cole este arquivo inteiro na conversa)", _maquina(), _versoes(), "\n== NÚMEROS", *resumo]
        if tempos:
            velhos = dict(json.loads(r[1])) if r else {}
            linhas.append("\n== TEMPO DE CADA PARTE")
            linhas += [f"  {s:7.0f} s  {nome}" + (f"  (antes {velhos[nome]:.0f} s)" if nome in velhos else "") for nome, s in tempos]
        if demorados:
            linhas.append("\n== CONCURSOS MAIS DEMORADOS NA COLETA")
            linhas += [f"  {s:7.0f} s  {onde}" for onde, s in demorados]
        if falhas_da_coleta:
            linhas.append("\n== CONCURSOS QUE NÃO PUDERAM SER COLETADOS")
            linhas += [f"  {onde}: {_curto(por, 160)}" for onde, por in falhas_da_coleta[:30]]
        for parte in (_o_que_mudou, _cadernos, _respostas, _juridicas, _conferencia_dos_artigos, _precisao, _artigos, _quase_confirmados, _sem_lei):
            linhas += parte(con)
        linhas += _amostra(con, _um(con, "SELECT COALESCE(MAX(id), 0) FROM rodada_historico"))
        if gravar:
            con.execute("INSERT INTO rodada_historico (medidas, tempos) VALUES (?, ?)", (json.dumps(agora), json.dumps(list(tempos))))
        con.commit()
    finally:
        con.close()
    if destino:
        Path(destino).write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return linhas, resumo
