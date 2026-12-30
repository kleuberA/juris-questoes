"""Envia as questões de Direito com resposta confirmada para o Supabase do app de leis: `python -m provas enviar-supabase`.

Vai o mesmo que `exportar --so-juridicas`: nível 'sim' em `questao_juridica` e selo `confirmada`; fora as removidas, as anuladas e as que você
marcou com erro. Aqui a exigência é maior que no banco: não vai questão com imagem nem a que só encosta no Direito (`certamente_juridica`). De artigo, só os confirmados. As tabelas (questions, question_texts, question_articles) e a função `sync_questions` já
estão no Supabase.

Repetir é seguro: o id sai do código da questão e só vai o que mudou desde o último envio (`content_hash`). A questão que deixa de valer
fica lá como 'retired', porque alguém pode tê-la respondido. A que foi apagada no app não volta (tabela local `supabase_enviada`).
"""
import base64
import getpass
import hashlib
import json
import os
import re
import sqlite3
import time
import uuid
from collections import Counter, defaultdict
from pathlib import Path

import requests

from . import figuras
from .areas import JURIDICAS
from .core.normalize import hash_questao, normalizar
from .enrich import juridica, materia, texto_juridico
from .enrich.disciplinas import POR_ID

ESPACO = uuid.UUID("6f1f0c5e-6a53-5d0e-9d1c-2f6f3a0b7c11")      # não mude: os ids das questões já enviadas saem daqui
LOTE = 200
MINIMO_PARA_RETIRAR = 0.7       # com menos que isto do que está publicado, parece outro banco: não retira nada
TIPOS = {"lei": ("lei", "norma"), "dl": ("decreto-lei", "decreto", "norma"), "lc": ("lei complementar",), "decreto": ("decreto",), "dec": ("decreto",), "ec": ("emenda constitucional",)}
SIGLAS = {"cf:1988": "CF/88", "adct:1988": "ADCT", "lei:5172:1966": "CTN"}         # o CTN está no app com o ano 1996

ASSUNTO_CERTO, ASSUNTO_COM_ROTULO = 90, 60      # % de "assunto parece Direito"; lidas 135 questões à mão (ARQUITETURA.md, seção 58)
REGEX_ASSUNTO = re.compile(r"assunto parece Direito: (\d+)%")
REGEX_NORMA_TECNICA = re.compile(r"\b(?:NR[\s-]?\d{1,2}|NBR|ABNT|NBC|RDC)\b|(?i:\bnormas? regulamentador|\bc[óo]digo de [ée]tica\b)")
_FIGURA = r"(?:figura|gr[áa]fico|imagem|imagen|ilustra[çc][ãa]o|charge|tirinha|mapa|foto|fotografia|infogr[áa]fico|diagrama|fluxograma|organograma|croqui)s?"
REGEX_FIGURA = re.compile(rf"""(?ix)\[\[IMG:|apenas\ na\ imagem\] | \b{_FIGURA}\b[^.;]{{0,25}}?\b(?:abaixo|acima|a\ seguir|ao\ lado|seguintes?|anterior|precedentes?)\b
    | \b(?:observe|analise|considere|veja)\s+[ao]s?\s+{_FIGURA}\b""")

REGEX_RASCUNHO = re.compile(r"\s*\bRascunho\s*\[\[IMG:[^\]]*\]\]")         # a caixa de rascunho da última questão da página
_CODIGO = r"(?:[A-Z]{1,3})?\d{1,2}[A-Z]{1,2}\d{1,2}(?:\s*-\s*[IVX]+)?"          # "CG1A2-II", "1A5-I", "6A4"
REGEX_CITA_CODIGO = re.compile(rf"\b(?i:textos?|texts?|hipot[ée]tic[ao]s?|cl[íi]nicos?|casos?|tabelas?|figuras?|quadros?)\s+({_CODIGO})(?![\w-])")
REGEX_CITA_NUMERO = re.compile(r"\b(?:n[oa]|d[oa]|ao|com o)\s+[Tt]exto\s+(\d{1,2})(?![\w./-])")
REGEX_COMANDO = re.compile(r"(?i)\bjulg(?:ue|ar|ad[oa]s?)\b|\bju[íi]zo\b|\bavalie\b|\bassertiva")
REGEX_COMENTARIO = re.compile(r"JUSTIFICATIVA\s*[-–]|FimJust|\|\|[A-E]\|\||\b[A-E] - (?:ERRADO|CERTO)\b")
REGEX_TITULO = re.compile(r"^\W*(?=[^a-zà-ú]*\b(?:DIREITO|GRUPO|PROVA|CONHECIMENTOS|LEGISLA|ADMINISTRA|L[ÍI]NGUA|NO[ÇC][ÕO]ES|BLOCO|OBJETIVA)[^a-zà-ú]*)"
                          r"(?:[A-ZÀ-Ú]{2,}|[IVXE]\b|P\d|[\W\d])+?\W(?=[ÀA] [a-zà-ú]|[A-ZÀ-Ú][a-zà-ú])")

ESCOLHIDAS = """SELECT q.id FROM questao q JOIN questao_juridica j ON j.questao_id = q.id AND j.nivel = 'sim'
    JOIN questao_confianca c ON c.questao_id = q.id AND c.selo = 'confirmada'
    WHERE q.id NOT IN (SELECT questao_id FROM questao_removida) AND q.id NOT IN (SELECT questao_id FROM conferencia WHERE estado = 'erro')
    AND NOT EXISTS (SELECT 1 FROM aplicacao a WHERE a.questao_id = q.id AND a.gabarito_status = 'anulada') ORDER BY q.id"""


class Erro(RuntimeError):
    """Mensagem para a pessoa ler."""


def id_da_questao(codigo):
    return str(uuid.uuid5(ESPACO, f"questao:{codigo}"))


# ------------------------------------------------------------------ o que vai
def cadernos_suspeitos(con):
    """Cadernos de múltipla escolha com 80% ou mais das respostas na mesma letra: gabarito lido errado (a PC-PE 2023 já saiu toda "A")."""
    letras = defaultdict(Counter)
    for caderno, letra, n in con.execute("""SELECT caderno_id, letra, COUNT(*) FROM aplicacao WHERE gabarito_status = 'valido' AND letra IS NOT NULL
                                            AND json_array_length(letras_json) > 2 GROUP BY 1, 2"""):
        letras[caderno][letra] = n
    return {k for k, c in letras.items() if sum(c.values()) >= 10 and max(c.values()) >= 0.8 * sum(c.values())}


def apoio_da_questao(apoio, texto, certo_errado, banca):
    """(texto de apoio que a questão usa ou None, falta). `falta`: a questão cita um texto que não está aqui, e sem ele não dá para responder.

    No Cebraspe o texto de apoio vale até o próximo, então a múltipla escolha herda o título da seção, o texto de Português e até pedaço da
    questão anterior. Quando a questão usa o texto, a banca diz o código dele ("texto 1A5-I"). No certo/errado o apoio é o comando do item."""
    apoio = apoio.strip()
    codigo = REGEX_CITA_CODIGO.search(texto)
    if codigo:
        mesmo = re.compile(r"(?i)(?<!\w)" + r"\s*-\s*".join(map(re.escape, re.split(r"\s*-\s*", codigo[1]))) + r"(?![\w-])")
        if mesmo.search(apoio):
            return apoio, False
        return None, not mesmo.search(texto[:codigo.start()])          # o texto pode estar no próprio enunciado
    if not certo_errado:
        if not apoio and (n := REGEX_CITA_NUMERO.search(texto)) and len(re.findall(rf"(?i)\btexto\s+{n[1]}\b", texto)) == 1:
            return None, True
        return (None if banca == "Cebraspe" else apoio or None), False
    if REGEX_COMENTARIO.search(apoio):                  # comentário da banca: conta a resposta
        apoio = ""
    apoio = REGEX_TITULO.sub("", apoio)
    while apoio and re.match(r"\W*[a-zà-ú]|(?:Ness|Dess)[ea]\b(?![^.]*\bjulgue)", apoio):      # sobra do item anterior: tira frase a frase
        partes = re.split(r"(?<=[a-zà-ú)”\"\d][.;!?])[\"”]?\s+(?=[A-ZÀ-Ú])", apoio, maxsplit=1)
        apoio = partes[1] if len(partes) > 1 else ""
    if len(apoio) < 60 and not REGEX_COMANDO.search(apoio):
        apoio = ""
    return apoio or None, not apoio and bool(re.match(r"[a-zà-ú]", texto))


def certamente_juridica(texto, regra, motivos, disciplina, tem_artigo):
    """O nível 'sim' mais uma prova: artigo confirmado, prova só de Direito, disciplina jurídica com texto que concorda, pergunta apoiada numa lei
    ou texto claramente de Direito. Sem isso passavam ética contábil e projeto pedagógico que só citam uma norma."""
    if tem_artigo or regra in juridica.REGRAS_FINAIS:
        return True
    assunto = REGEX_ASSUNTO.search(motivos or "")
    assunto = int(assunto[1]) if assunto else 0
    if disciplina in JURIDICAS and assunto >= ASSUNTO_COM_ROTULO or juridica.apoiada_na_norma(texto):
        return True
    return assunto >= ASSUNTO_CERTO and not REGEX_NORMA_TECNICA.search(texto)


def questoes(con, passo=500, fora_por=None):
    """Uma por vez, no formato das tabelas: {"question", "text", "articles"}. Lê aos poucos: o banco grande não cabe na memória."""
    con.row_factory = sqlite3.Row
    fora_por = Counter() if fora_por is None else fora_por
    com_imagem, vistas = figuras.com_imagem(con), {}
    fora = {q for k in cadernos_suspeitos(con) for (q,) in con.execute("SELECT questao_id FROM aplicacao WHERE caderno_id = ?", (k,))}
    ids = [r[0] for r in con.execute(ESCOLHIDAS) if r[0] not in fora]
    materias = {q: POR_ID[m].nome for q, m in materia.materias(con).items()}
    for i in range(0, len(ids), passo):
        parte = ids[i:i + passo]
        em = f"({','.join('?' * len(parte))})"
        textos, aplicacoes, artigos = defaultdict(dict), defaultdict(list), defaultdict(list)
        for r in con.execute(f"SELECT questao_id, ordem, texto FROM alternativa WHERE questao_id IN {em}", parte):
            textos[r["questao_id"]][r["ordem"]] = r["texto"]
        for r in con.execute(f"""SELECT a.questao_id, a.letras_json, c.data_aplicacao, COALESCE(g.nome_oficial, g.nome) AS cargo, k.id AS concurso_id,
                                        k.nome AS concurso, k.orgao, k.ano, COALESCE(b.nome, k.banca_id) AS banca
                                 FROM aplicacao a JOIN caderno c ON c.id = a.caderno_id JOIN cargo g ON g.id = c.cargo_id
                                 JOIN concurso k ON k.id = c.concurso_id LEFT JOIN banca b ON b.id = k.banca_id
                                 WHERE a.questao_id IN {em} ORDER BY k.id, g.nome, c.tipo, a.numero, c.id""", parte):
            aplicacoes[r["questao_id"]].append(r)
        for r in con.execute(f"""SELECT x.questao_id, x.norma_id, x.artigo, n.nome FROM questao_artigo x LEFT JOIN norma n ON n.id = x.norma_id
                                 WHERE x.status = 'ok' AND x.artigo IS NOT NULL AND x.questao_id IN {em} ORDER BY 1, 2, 3""", parte):
            artigos[r["questao_id"]].append({"law_ref": r["norma_id"], "article": r["artigo"], "law_name": r["nome"]})
        for q in con.execute(f"""SELECT q.*, d.nome AS disciplina, d.id AS disciplina_id, x.status AS disciplina_status, j.regra, j.motivos
                                 FROM questao q JOIN questao_juridica j ON j.questao_id = q.id
                                 LEFT JOIN questao_disciplina x ON x.questao_id = q.id LEFT JOIN disciplina d ON d.id = x.disciplina_id
                                 WHERE q.id IN {em} ORDER BY q.id""", parte):
            proprio = " ".join([q["enunciado"] or "", *(t or "" for t in textos[q["id"]].values())])
            rascunho = REGEX_RASCUNHO.search(proprio)
            proprio = REGEX_RASCUNHO.sub("", proprio)
            apoio, falta = apoio_da_questao(_limpo(q["texto_apoio"]), proprio, len(textos[q["id"]]) == 2,
                                            aplicacoes[q["id"]][0]["banca"] if aplicacoes[q["id"]] else None)
            if q["id"] in com_imagem and not rascunho or REGEX_FIGURA.search(f"{proprio} {apoio or ''}"):
                fora_por["com imagem"] += 1
            elif falta:
                fora_por["cita um texto que não veio"] += 1
            elif not certamente_juridica(f"{texto_juridico.contexto(apoio)} {q['enunciado']}", q["regra"], q["motivos"], q["disciplina_id"],
                                         bool(artigos[q["id"]])):
                fora_por["não é jurídica com certeza"] += 1
            elif pronta := _montar(q, textos[q["id"]], apoio, aplicacoes[q["id"]], artigos[q["id"]], materias.get(q["id"])):
                # a mesma questão em dois cadernos tem dois códigos quando só o texto herdado era outro
                igual, resposta = hash_questao(q["enunciado"], textos[q["id"]], apoio), normalizar(textos[q["id"]][q["alt_correta_ordem"]])
                if igual not in vistas:
                    vistas[igual] = resposta
                    yield pronta
                else:
                    fora_por["repetida" if vistas[igual] == resposta else "repetida com outra resposta (confira)"] += 1


def _limpo(texto):
    return REGEX_RASCUNHO.sub("", (texto or "").replace("\x00", "")).strip()        # o Postgres não aceita o caractere nulo


def _montar(q, textos, apoio, aplicacoes, artigos, materia_do_modelo=None):
    """None se falta algo para a questão poder ser respondida."""
    if not aplicacoes or not _limpo(q["enunciado"]):
        return None
    primeira, ordens = aplicacoes[0], json.loads(aplicacoes[0]["letras_json"])
    if q["alt_correta_ordem"] not in ordens or len(ordens) < 2 or not all(_limpo(textos.get(o)) for o in ordens):
        return None
    concursos = {a["concurso_id"]: {"concurso": a["concurso"], "organ": a["orgao"], "banca": a["banca"], "year": a["ano"]} for a in aplicacoes}
    id_ = id_da_questao(q["id"])
    texto = {"id": str(uuid.uuid5(ESPACO, "texto:" + apoio)), "content": apoio} if apoio else None
    data = primeira["data_aplicacao"]
    confirmada = q["disciplina_status"] == "ok" and q["disciplina_id"] in JURIDICAS
    return {"text": texto, "articles": [{"question_id": id_, **a} for a in artigos], "question": {
        "id": id_, "source_id": q["id"], "kind": "true_false" if len(ordens) == 2 else "multiple_choice", "statement": _limpo(q["enunciado"]),
        "text_id": texto and texto["id"], "options": [{"letter": chr(65 + i), "text": _limpo(textos[o])} for i, o in enumerate(ordens)],
        "correct_option": chr(65 + ordens.index(q["alt_correta_ordem"])),
        # confirmada pelo título da prova; senão a do modelo, que só fala com certeza; senão nenhuma (a sugestão por vocabulário errava 1 em 5)
        "discipline": q["disciplina"] if confirmada else materia_do_modelo, "discipline_confirmed": confirmada, "banca": primeira["banca"], "organ": primeira["orgao"],
        "concurso": primeira["concurso"], "cargo": primeira["cargo"], "year": int(data[:4]) if data else primeira["ano"], "exam_date": data,
        "appearances": list(concursos.values())}}


# --------------------------------------------------- as leis e os artigos do app
def chave_do_artigo(identificador):
    """'Art. 5º' -> '5'; 'Art. 1.000' -> '1000'; 'Art. 6ºA', 'Art. 10A' e 'Art. 10-A' -> a letra depois do hífen; 'Arts. 17 a 19' -> None."""
    m = re.fullmatch(r"\s*Art\.?\s*(\d[\d.]*)\s*[ºo°]?\s*((?:-?\s*[A-Z])*)\s*\.?\s*", identificador or "")
    return m and "-".join([m[1].replace(".", ""), *re.findall("[A-Z]", m[2])])


def lei_no_app(leis):
    """Função norma -> id da lei no app, ou None. Só vale a que não deixa dúvida, e o número federal não serve para a lei do estado."""
    por_sigla = {x["sigla"]: x["id"] for x in leis if x["sigla"]}
    por_estado = {"-".join(p for p in normalizar(m[1]).split() if p not in ("de", "do", "da")): x["id"] for x in leis if (m := re.match(r"Constituição do Estado d[eao] (.+)", x["tipo"]))}
    por_numero = defaultdict(set)
    for x in leis:
        if (x["esfera"] or "Federal") == "Federal":
            por_numero[x["tipo"].strip().lower(), x["numero"].replace(".", ""), str(x["ano"])].add(x["id"])

    def achar(norma):
        if norma in SIGLAS:
            return por_sigla.get(SIGLAS[norma])
        partes = norma.split(":")
        if len(partes) == 2 and partes[0] == "ce":
            return por_estado.get(partes[1])
        if len(partes) != 3 or partes[0] not in TIPOS:
            return None
        achadas = set().union(*(por_numero[t, partes[1], partes[2]] for t in TIPOS[partes[0]]))
        return achadas.pop() if len(achadas) == 1 else None
    return achar


def ligar(api, normas):
    """{norma: (id da lei, {artigo: id do artigo})}. De cada lei, a versão mais recente, que é a que o app mostra. Artigo repetido na lei
    fica sem ligação: não se sabe qual dos dois é."""
    achar = lei_no_app(api.tudo("laws", "id,tipo,numero,ano,sigla,esfera"))
    leis = {n: achar(n) for n in normas}
    versoes = {}
    for v in api.tudo("law_versions", "id,law_id,versao"):
        if v["versao"] > versoes.get(v["law_id"], ("", -1))[1]:
            versoes[v["law_id"]] = (v["id"], v["versao"])
    usadas = sorted({versoes[x][0] for x in leis.values() if x in versoes})
    artigos = defaultdict(lambda: defaultdict(set))
    for i in range(0, len(usadas), 20):
        for no in api.tudo("legal_nodes", "id,version_id,identificador", version_id=f"in.({','.join(usadas[i:i + 20])})", tipo="eq.Artigo"):
            if chave := chave_do_artigo(no["identificador"]):
                artigos[no["version_id"]][chave].add(no["id"])
    unicos = {v: {a: next(iter(s)) for a, s in d.items() if len(s) == 1} for v, d in artigos.items()}
    return {n: (lei, unicos.get(versoes.get(lei, ("",))[0], {})) for n, lei in leis.items() if lei}


# ------------------------------------------------------------------ o envio
class Api:
    def __init__(self, url, chave, sessao=None):
        self.base = url.rstrip("/") + "/rest/v1/"
        self.sessao = sessao or _sessao()
        self.sessao.headers.update({"apikey": chave, "Content-Type": "application/json"})
        if chave.startswith("eyJ"):         # a chave antiga; a nova (sb_secret_) vai só no apikey
            self.sessao.headers["Authorization"] = f"Bearer {chave}"

    def pedir(self, metodo, caminho, **kw):
        for tentativa in range(5):
            try:
                r = self.sessao.request(metodo, self.base + caminho, timeout=60, **kw)
            except (requests.ConnectionError, requests.Timeout) as exc:
                erro = f"sem conexão com o Supabase ({type(exc).__name__})"
            else:
                if r.ok:
                    return r
                erro = f"o Supabase recusou ({r.status_code}): {r.text[:300]}"
                if r.status_code in (401, 403):
                    raise Erro("o Supabase não aceitou a chave. Copie a chave SECRETA (sb_secret_…) deste projeto, em Project Settings > API Keys.")
                if r.status_code != 429 and r.status_code < 500:
                    raise Erro(erro)
            if tentativa < 4:
                time.sleep(2 ** (tentativa + 1))
        raise Erro(f"{erro}. O que já foi enviado está salvo: rode de novo para continuar.")

    def tudo(self, tabela, colunas, **filtros):
        """Todas as linhas, de mil em mil (o Supabase não devolve mais que isso por vez)."""
        saida, ultimo = [], None
        while True:
            params = {"select": colunas, "order": "id", "limit": 1000, **filtros, **({"id": f"gt.{ultimo}"} if ultimo else {})}
            linhas = self.pedir("GET", tabela, params=params).json()
            saida += linhas
            if len(linhas) < 1000:
                return saida
            ultimo = linhas[-1]["id"]


def _sessao():
    s = requests.Session()
    try:
        from .core.http import _AdaptadorDoSistema
        s.mount("https://", _AdaptadorDoSistema())
    except ImportError:
        pass
    return s


def conferir_chave(chave):
    papel = None
    if chave.startswith("eyJ") and chave.count(".") == 2:
        meio = chave.split(".")[1]
        try:
            papel = json.loads(base64.urlsafe_b64decode(meio + "=" * (-len(meio) % 4))).get("role")
        except ValueError:
            pass
    if not chave.startswith("sb_secret_") and papel != "service_role":
        raise Erro("essa não é a chave secreta. A que grava começa com sb_secret_ e fica em Project Settings > API Keys (a sb_publishable_ só lê).")
    return chave


def _hash(pronta):
    return hashlib.sha256(json.dumps(pronta, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]


def enviar(con, api, avisar=print):
    """Manda o que mudou e retira o que não vale mais. Devolve a contagem."""
    normas = {r[0] for r in con.execute("SELECT DISTINCT norma_id FROM questao_artigo WHERE status = 'ok'")}
    ligacoes = ligar(api, normas)
    avisar(f"leis das questões que o app tem: {len(ligacoes)} de {len(normas)}")
    la = {r["id"]: r for r in api.tudo("questions", "id,content_hash,status")}
    conta, vistas, lote, fora_por = Counter(novas=0), set(), [], Counter()
    con.execute("CREATE TABLE IF NOT EXISTS supabase_enviada (id TEXT PRIMARY KEY)")
    ja_enviadas = {r[0] for r in con.execute("SELECT id FROM supabase_enviada")} if la else set()       # app vazio: manda tudo de novo
    con.executemany("INSERT OR IGNORE INTO supabase_enviada VALUES (?)", [(i,) for i in la])
    con.commit()

    def mandar():
        textos = {x["text"]["id"]: x["text"] for x in lote if x["text"]}
        corpo = {"p_batch": {"texts": list(textos.values()), "questions": [x["question"] for x in lote], "articles": [a for x in lote for a in x["articles"]]}}
        api.pedir("POST", "rpc/sync_questions", data=json.dumps(corpo, ensure_ascii=False).encode())
        con.executemany("INSERT OR IGNORE INTO supabase_enviada VALUES (?)", [(x["question"]["id"],) for x in lote])
        con.commit()
        conta["novas"] += sum(x["question"]["id"] not in la for x in lote)
        antes, conta["enviadas"] = conta["enviadas"], conta["enviadas"] + len(lote)
        if conta["enviadas"] // 5000 > antes // 5000:
            avisar(f"  {conta['enviadas']} enviadas…")
        lote.clear()

    for pronta in questoes(con, fora_por=fora_por):
        id_ = pronta["question"]["id"]
        if id_ in ja_enviadas and id_ not in la:
            conta["apagadas no app, não voltam"] += 1
            continue
        vistas.add(id_)
        for a in pronta["articles"]:
            lei, artigos = ligacoes.get(a["law_ref"], (None, {}))
            a["law_id"], a["node_id"] = lei, artigos.get(a["article"])
            conta["artigos"] += 1
            conta["artigos ligados ao app"] += a["node_id"] is not None
        pronta["question"]["content_hash"] = _hash(pronta)
        if la.get(id_, {}).get("status") == "published" and la[id_]["content_hash"] == pronta["question"]["content_hash"]:
            conta["já estavam iguais"] += 1
            continue
        lote.append(pronta)
        if len(lote) == LOTE:
            mandar()
    if lote:
        mandar()
    publicadas = {i for i, r in la.items() if r["status"] == "published"}
    sobram = sorted(publicadas - vistas)
    if sobram and len(vistas) < MINIMO_PARA_RETIRAR * len(publicadas):
        avisar(f"atenção: este banco tem {len(vistas)} questões e o app tem {len(publicadas)}. Nenhuma foi retirada, porque parece outro banco.")
        sobram = []
    for i in range(0, len(sobram), 100):
        api.pedir("PATCH", "questions", params={"id": f"in.({','.join(sobram[i:i + 100])})"}, data=json.dumps({"status": "retired"}))
    conta["retiradas"] = len(sobram)
    conta["no app"] = len(vistas)
    conta["atualizadas"] = conta.pop("enviadas", 0) - conta["novas"]
    return {**conta, **{f"fora: {k}": n for k, n in fora_por.items()}}


def simular(con):
    """O que iria, sem mandar nada: contagem e tamanho."""
    conta, textos, tamanho, disciplinas = Counter(), set(), 0, Counter()
    fora_por = Counter()
    for x in questoes(con, fora_por=fora_por):
        conta["questões"] += 1
        conta["com artigo confirmado"] += bool(x["articles"])
        disciplinas[x["question"]["discipline"] or "sem disciplina"] += 1
        tamanho += len(json.dumps([x["question"], x["articles"]], ensure_ascii=False).encode())
        if x["text"] and x["text"]["id"] not in textos:
            textos.add(x["text"]["id"])
            tamanho += len(x["text"]["content"].encode())
    return {**conta, **{f"fora: {k}": n for k, n in fora_por.items()}}, disciplinas, tamanho


def comando(caminho_db, url=None, so_simular=False):
    """O comando `enviar-supabase`. Devolve o código de saída."""
    con = sqlite3.connect(str(caminho_db))
    try:
        if so_simular:
            conta, disciplinas, tamanho = simular(con)
            print(f"iriam: {conta}; cerca de {tamanho / 1e6:.0f} MB")
            for nome, n in disciplinas.most_common(25):
                print(f"  {n:7}  {nome}")
            return 0
        guardado = Path(caminho_db).with_name("supabase_url.txt")       # só o endereço; a chave não é guardada
        url = url or os.environ.get("SUPABASE_URL") or (guardado.read_text(encoding="utf-8").strip() if guardado.is_file() else "")
        if not re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co/?", url):
            raise Erro("diga o endereço do projeto: --url https://SEU-PROJETO.supabase.co")
        chave = os.environ.get("SUPABASE_SECRET_KEY") or getpass.getpass("Cole a chave secreta do Supabase e aperte Enter (ela não aparece na tela): ")
        api = Api(url, conferir_chave(chave.strip()))
        inicio = time.time()
        conta = enviar(con, api)
        guardado.write_text(url, encoding="utf-8")
        print(f"pronto em {time.time() - inicio:.0f} s: " + ", ".join(f"{k}: {v}" for k, v in conta.items()))
        return 0
    except Erro as exc:
        print(f"não deu: {exc}")
        return 1
    finally:
        con.close()
