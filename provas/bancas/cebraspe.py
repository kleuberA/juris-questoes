"""Adapter Cebraspe (antigo Cespe/UnB): www.cebraspe.org.br/concursos.

Fonte: a mesma API pública que o site usa (apis.cebraspe.org.br/cebraspe/eventos). A lista de concursos encerrados
e em andamento vem em JSON. Cada concurso traz os arquivos com uma descrição ("PROVA OBJETIVA – CONHECIMENTOS
ESPECÍFICOS – CARGO 1", "GABARITO DEFINITIVO – CONHECIMENTOS ESPECÍFICOS – CARGO 1"). Os PDFs ficam em
cdn.cebraspe.org.br/concursos/<concurso>/arquivos/<nome>.

Formato Certo/Errado: cada ITEM do caderno vira uma questão com as opções {"C": "Certo", "E": "Errado"}. O
comando ("Com base na Lei n.º 8.429/1992, julgue os itens a seguir."), mais o texto que vem antes dele, é o texto
de apoio dos itens até o próximo comando. O gabarito marca C, E ou X (item anulado).

Prova e gabarito são casados pela descrição: o gabarito repete o que vem depois de "PROVA OBJETIVA" / "CADERNO DE
PROVAS" (o mesmo cargo, bloco ou ênfase). Cada caderno (conhecimentos básicos, específicos, bloco...) é um "cargo"
próprio no banco, senão o pipeline trataria os cadernos de um mesmo cargo como versões um do outro.

A leitura do caderno usa a POSIÇÃO das linhas. O número do item fica na margem da coluna, a continuação do item
tem recuo fixo (≈18 pt) e o comando e os textos começam na margem (ou com recuo de parágrafo, maior). Assim o
texto do item não se mistura com o comando seguinte.
"""
import re
import unicodedata
from collections import Counter
from datetime import datetime
from urllib.parse import unquote

from ..core.http import Cliente
from ..core.models import GabaritoItem, QuestaoLida, VinculoGabarito
from ..core.pdf import por_arquivo
from .base import BancaAdapter, CadernoLido, ConcursoRef, Documento

API = "https://apis.cebraspe.org.br/cebraspe/eventos"
CDN = "https://cdn.cebraspe.org.br/concursos"
PAGINA = "https://www.cebraspe.org.br/concursos/{}"
FASES_LISTA = ("encerrado", "em-andamento")
from ..core.models import OPCOES_CERTO_ERRADO as OPCOES_CE   # noqa: E402


def _sem_acento(t):
    return "".join(c for c in unicodedata.normalize("NFD", t or "") if unicodedata.category(c) != "Mn")


def _norm(t):
    """Maiúsculas sem acento, travessões viram hífen, espaços simples."""
    t = _sem_acento(t).upper().replace("–", "-").replace("—", "-")
    return " ".join(t.split())


# ------------------------------------------------------------------ classificação dos arquivos ---
REGEX_PROVA = re.compile(r"^(?:PROVA OBJETIVA(?: SELETIVA)?|CADERNO DE PROVAS?(?! DISCURSIV)|PROVA PREAMBULAR"
                         r"(?: \(OBJETIVA\))?)\b")
REGEX_GABARITO = re.compile(r"^GABARITOS?(?: OFICIA(?:L|IS))?(?: (DEFINITIVOS?|PRELIMINAR(?:ES)?))?\b")
NAO_OBJETIVA = re.compile(r"DISCURSIV|ORAL\b|ESCRITA|PRATICA|DIGITACAO|REDACAO|PADRAO DE RESPOSTA|"
                          r"CURSO DE FORMACAO|CURSO DE PREPARACAO|VERIFICACAO DE APRENDIZAGEM|AVALIACAO DE TITULOS")
REGEX_CARGO_NUM = re.compile(r"\bCARGOS? (\d+)\b")
SUFIXOS_IGNORADOS = re.compile(r"\s*-?\s*\(?(?:ATUALIZADO|RETIFICADO|SUB JUDICE)\)?\s*$")


def _descricao(t):
    """Descrição normalizada em que "PROVA ESCRITA OBJETIVA" (defensor, procurador, juiz) e "PROVAS OBJETIVAS E
    DISCURSIVA" (Codevasf 2020: um caderno só) dizem o mesmo que "PROVA OBJETIVA"."""
    t = re.sub(r"\bPROVAS? (?:ESCRITAS? )?OBJETIVAS? E (?:PROVAS? )?DISCURSIVAS?\b", "PROVA OBJETIVA", _norm(t))
    t = re.sub(r"\bPROVAS? ESCRITAS? OBJETIVAS?\b|\bPROVAS OBJETIVAS\b", "PROVA OBJETIVA", t)
    return re.sub(r"^CADERNO DE (?=PROVA OBJETIVA\b)", "", t)      # MP-CE 2019: "CADERNO DE PROVAS OBJETIVAS E DISCURSIVA"


def chave(descricao):
    """O que identifica o caderno na descrição, sem o prefixo de tipo nem o nome do cargo depois do número:
    'GABARITO DEFINITIVO – CONHECIMENTOS ESPECÍFICOS – CARGO 1' -> 'CONHECIMENTOS ESPECIFICOS - CARGO 1';
    'GABARITO DEFINITIVO - PROVA OBJETIVA - CARGO 2' e 'PROVA OBJETIVA - CARGO 2: ANALISTA BANCÁRIO 1' -> 'CARGO 2'."""
    t = _descricao(descricao)
    t = REGEX_PROVA.sub("", t, count=1) if REGEX_PROVA.match(t) else REGEX_GABARITO.sub("", t, count=1)
    t = t.strip(" -:")
    if REGEX_PROVA.match(t):                    # "GABARITO DEFINITIVO - PROVA OBJETIVA - ACESSO DIRETO"
        t = REGEX_PROVA.sub("", t, count=1).strip(" -:")
    t = re.sub(r"\b(CARGO \d+)\s*:.*$", r"\1", t)
    while True:
        novo = SUFIXOS_IGNORADOS.sub("", t).strip(" -:")
        if novo == t:
            return t
        t = novo


REGEX_PROVA_E_GABARITO = re.compile(r"^(?:CADERNO DE )?PROVAS?(?: OBJETIVAS?)?( \(P\d+(?: E P\d+)*\))? E GABARITOS? "
                                    r"(?:OFICIA(?:L|IS) )?(DEFINITIVOS?|PRELIMINAR(?:ES)?)\b")


def classificar(descricao):
    """tipo_doc do arquivo pela descrição."""
    t = _descricao(descricao)
    if REGEX_GABARITO.match(t) and not NAO_OBJETIVA.search(t):
        return "gabarito_prelim" if "PRELIMINAR" in t else "gabarito_def"
    if REGEX_PROVA.match(t) and not NAO_OBJETIVA.search(t):
        return "prova_objetiva"
    if re.match(r"^(PROVA|CADERNO)", t):
        return "prova_outra"
    if re.match(r"^EDITAL", t):
        return "edital"
    return "outro"


def _tokens(t):
    return set(re.findall(r"[A-Z0-9]{2,}", _norm(t)))


GENERICAS = {"CARGO", "CARGOS", "PROVA", "PROVAS", "OBJETIVA", "CONHECIMENTOS", "BASICOS", "ESPECIFICOS", "GERAIS",
             "PARA", "TODOS", "TODAS", "NIVEL", "SUPERIOR", "MEDIO", "CADERNO"}    # não distinguem um caderno


def parear(chave_prova, chaves_gabarito):
    """Chave do gabarito que corresponde à da prova. Igual; senão a ÚNICA quase igual letra a letra (erro de
    digitação do site: 'RÉ-REQUISITO' x 'PRÉ-REQUISITO') ou a ÚNICA cujas palavras estão todas na outra, com uma
    palavra que distingue ('PEDIATRIA' x 'PRÉ-REQUISITO EM PEDIATRIA'). Na dúvida, None (sem gabarito, com
    alerta, é melhor que o gabarito de outro caderno)."""
    if chave_prova in chaves_gabarito:
        return chave_prova
    from difflib import SequenceMatcher
    quase = [c for c in chaves_gabarito if chave_prova and c and SequenceMatcher(None, chave_prova, c).ratio() >= 0.9]
    if len(quase) == 1:
        return quase[0]
    tp = _tokens(chave_prova)
    contidas = []
    for c in chaves_gabarito:
        tg = _tokens(c)
        menor = tp if len(tp) <= len(tg) else tg
        if tp and tg and (tp <= tg or tg <= tp) and any(len(w) >= 5 and w not in GENERICAS for w in menor):
            contidas.append(c)
    return contidas[0] if len(contidas) == 1 else None


def _data(arquivo):
    try:
        return datetime.fromisoformat(arquivo.get("dataArquivoObj") or "").date()
    except ValueError:
        try:
            return datetime.strptime((arquivo.get("dataArquivo") or "")[:10], "%d/%m/%Y").date()
        except ValueError:
            return None


PREFIXO_ORIGINAL = re.compile(r"(?i)^\s*(?:provas? (?:escritas? )?objetivas?(?: seletiva)?(?: e discursivas?)?|caderno de provas?"
                              r"|prova preambular(?: \(objetiva\))?|gabaritos?(?: oficia(?:l|is))?(?: (?:definitivos?|preliminar(?:es)?))?)"
                              r"\s*[–—-]?\s*")
MINUSCULAS = {"De", "Da", "Do", "Das", "Dos", "E", "Em", "Para", "Os", "As", "O", "A", "Ao", "Com"}


def _bonito(t):
    """'CONHECIMENTOS BÁSICOS PARA TODOS OS CARGOS' -> 'Conhecimentos Básicos para todos os cargos'."""
    if t != t.upper():
        return t
    palavras = t.title().split()
    t = " ".join(p.lower() if i and p in MINUSCULAS else p for i, p in enumerate(palavras)).replace("Cargos", "cargos")
    return re.sub(r"\b(?:Ii|Iii|Iv|Vi|Vii|Viii|Ix|Xi|Xii)\b", lambda m: m.group(0).upper(), t)   # "Bloco Ii" -> "II"


def nome_do_cargo(descricao, cargos):
    """Nome legível do caderno a partir da descrição da prova: sem o prefixo de tipo e com 'CARGO N' trocado
    pelo nome oficial do cargo N quando o concurso o informa ('Cargo 1: Delegado de Polícia Federal')."""
    t = SUFIXOS_IGNORADOS.sub("", PREFIXO_ORIGINAL.sub("", " ".join(descricao.split()), count=1)).strip(" -–:")
    if not t:
        return None
    t = _bonito(t)
    m = re.search(r"(?i)\bcargo\s+(\d+)\b(?!\s*(?:e|a|ao|,)\s*\d)", t)
    if m and str(int(m.group(1))) in cargos and ":" not in t[m.end():m.end() + 3]:
        t = t[:m.start()] + f"Cargo {int(m.group(1))}: {cargos[str(int(m.group(1)))]}" + t[m.end():]
    return t[:200]


def cargos_do_evento(evento):
    """{'1': 'Delegado de Polícia Federal', ...} de 'Cargo 1: Delegado de Polícia Federal'."""
    saida = {}
    for c in evento.get("eventoCargos") or []:
        m = re.match(r"(?i)\s*cargo\s+(\d+)\s*[:\-–]\s*(.+)", c.get("area") or "")
        if m:
            saida[str(int(m.group(1)))] = " ".join(m.group(2).split())
    return saida


ACESSIBILIDADE = re.compile(r"\b(?:SUPER ?AMPLIADA|AMPLIADA|ADAPTADA|BRAILLE|LIBRAS|LEDOR|TRANSCRITOR|SEM EFEITO)\b")
# (versões de acessibilidade repetem a prova comum; "Sem Efeito" é a prova cancelada, republicada à parte)


def numeros_de_cargo(chave_doc):
    """Cargos a que um caderno/gabarito se refere: ({números citados}, {números excluídos}, genérico?).
    'CONHECIMENTOS BASICOS PARA OS CARGOS 13 E 14' -> ({13, 14}, set(), False);
    '... CARGOS 1 AO 5' -> ({1..5}, ...); '... NIVEL SUPERIOR, EXCETO CARGO 1' -> (set(), {1}, True)."""
    t = _norm(chave_doc)
    excluidos = set()
    m = re.search(r"\bEXCETO\b(.*)$", t)
    if m:
        excluidos = {int(x) for x in re.findall(r"\d+", m.group(1))}
        t = t[:m.start()]
    citados = set()
    for a, b in re.findall(r"\bCARGOS? (\d+) (?:A|AO|ATE) (?:O )?(\d+)", t):
        citados |= set(range(int(a), int(b) + 1))
    for grupo in re.findall(r"\bCARGOS? ((?:\d+(?:, | E |,))*\d+)", t):
        citados |= {int(x) for x in re.findall(r"\d+", grupo)}
    generico = not citados and bool(re.search(r"TODOS|TODAS|NIVEL|CARGOS\b", t))
    return citados, excluidos, generico


def _partes(t):
    """{1, 2} de '(P1 E P2) - CARGO 2' ou {1} de 'CONHECIMENTOS BASICOS (PROVA OBJETIVA P1) - CARGO 2'."""
    return {int(x) for x in re.findall(r"\bP(\d)\b", _norm(t))}


def _definitivos_por_partes(p, gabs):
    """A prova saiu num arquivo só com o preliminar ("PROVA OBJETIVA (P1 E P2) E GABARITO PRELIMINAR - CARGO 2") e o
    definitivo em um arquivo por parte ("CONHECIMENTOS BÁSICOS (PROVA OBJETIVA P1) - CARGO 2" + "... P2"): SEPLAD-DF
    2022, PC-PE 2023. Só quando o cargo é o mesmo e cada parte da prova tem exatamente um gabarito."""
    cargo, partes = numeros_de_cargo(p.capa)[0], _partes(p.capa)
    if len(cargo) != 1 or not partes:
        return []
    meus = [g for g in gabs if g.tipo_doc == "gabarito_def" and _partes(g.rotulo)
            and numeros_de_cargo(chave(g.rotulo))[0] == cargo and _partes(g.rotulo) <= partes]
    citadas = [n for g in meus for n in _partes(g.rotulo)]
    return meus if sorted(citadas) == sorted(partes) else []


def _dono(g, p):
    g.donos = getattr(g, "donos", set()) | {(p.cargo, p.capa)}


def _partes_do_cargo_sem_numero(provas, gabs):
    """Prova "CARGO DE ANALISTA I.1" com os gabaritos "CONHECIMENTOS BÁSICOS PARA O CARGO DE ANALISTA I.1" e
    "... ESPECÍFICOS ..." (ApexBrasil 2021): só com o nome idêntico e exatamente um gabarito de cada parte."""
    com_gabarito = {d for g in gabs for d in getattr(g, "donos", ())}
    for p in provas:
        nome = _norm(p.cargo or "")
        if (p.cargo, p.capa) in com_gabarito or not nome.startswith("CARGO DE "):
            continue
        meus = [g for g in gabs if g.tipo_doc == "gabarito_def" and _norm(g.rotulo).endswith(f" PARA O {nome}")]
        if len(meus) == 2 and sum("CONHECIMENTOS BASICOS" in _norm(g.rotulo) for g in meus) == 1 \
                and sum("CONHECIMENTOS ESPECIFICOS" in _norm(g.rotulo) for g in meus) == 1:
            for g in meus:
                _dono(g, p)


REGEX_CODIGO_ARQUIVO = re.compile(r"(?:^|_)(\d{3})_?(?:[A-Z0-9]*_)*?[A-Z]*?((?:CB|CC|CG|CE|PB)\d{1,2}|\d{3})(?:_\d{2})?$")
REGEX_SOBRA_DO_NOME = re.compile(r"(?:_PAG_?\d+|_MATRIZ|_ATUALIZAD[OA]|_RETIFICAD[OA]|_COM_?JUSTIFICATIVAS?|_OK)+$")


def codigo_do_arquivo(url):
    """(evento, caderno) do nome do PDF: '561_RM_004_01.PDF' e 'GAB_DEFINITIVO_561_RM_004_01.PDF' -> ('561', '004'). É o
    código que a banca imprime dentro da prova e do gabarito. None nos nomes sem código (PDFs de 2025 em diante)."""
    nome = url.rsplit("/", 1)[-1].upper().rsplit(".", 1)[0]
    m = REGEX_CODIGO_ARQUIVO.search(REGEX_SOBRA_DO_NOME.sub("", nome))
    return m and m.groups()


def _conferir_pelo_codigo(provas, gabs, cargos):
    """A descrição às vezes está no arquivo errado: na HUB 2021 a prova 561_RM_004 foi publicada como "Pediatria", mas é a
    de Ginecologia, e o gabarito dela é o 561_RM_004. O código do arquivo desfaz a troca: vale o gabarito com o código da
    prova, e o gabarito com o código de OUTRA prova nunca vale. (As partes de um caderno só, como 'CB1', não são de outra.)"""
    codigos = {codigo_do_arquivo(p.url) for p in provas}
    descricoes = {id(p): p.capa for p in provas}
    pares = {id(p): [g for g in gabs if (p.cargo, p.capa) in getattr(g, "donos", ())] for p in provas}     # antes de mexer
    for p in provas:
        cp = codigo_do_arquivo(p.url)
        meus = pares[id(p)]
        if not cp or sum(codigo_do_arquivo(o.url) == cp and o.caderno_tipo == p.caderno_tipo for o in provas) > 1:
            continue
        alheios = [g for g in meus if (cg := codigo_do_arquivo(g.url)) and cg != cp and cg in codigos]
        certos = [g for g in gabs if codigo_do_arquivo(g.url) == cp]
        if not certos or (meus and not alheios):
            certos = []
        pares[id(p)] = [g for g in meus if g not in alheios and g not in certos] + certos
        if not (certos and alheios):
            continue
        # a descrição é a de outro caderno (o gabarito dele a repete, ou a certa está em outra prova): vale a do gabarito
        certa = chave(certos[0].rotulo)
        if any(chave(g.rotulo) == p.capa for g in alheios) or any(d == certa for i, d in descricoes.items() if i != id(p)):
            p.capa = certa
            p.cargo = nome_do_cargo(PREFIXO_ORIGINAL.sub("", certos[0].rotulo, count=1), cargos) or p.cargo
    for g in gabs:
        g.donos = {(p.cargo, p.capa) for p in provas if any(x is g for x in pares[id(p)])}


def _nome_do_caderno(url):
    """"GAB_DEFINITIVO_012_TCDF_AUDITOR_CG1_01.PDF" e "012_TCDF_AUDITOR_CG1_01_COM_JUSTIFICATIVA.PDF" -> "012_TCDF_AUDITOR_CG1_01"."""
    nome = re.sub(r"[\s_]+", "_", _norm(unquote(url.rsplit("/", 1)[-1]))).removesuffix(".PDF")
    nome = re.sub(r"_COM_?JUSTIFICATIVAS?.*$|_ATT$|_OK$", "", re.sub(r"^GAB_(?:DEFINITIVO|PRELIMINAR)_", "", nome))
    nome = re.sub(r"^MATRIZ_", "", nome)
    return nome if re.match(r"\d{3}_[A-Z]", nome) and re.search(r"_(?:[A-Z]{2}\d|\d{3})(?:_\d{2})?$", nome) else None


def _definitivo_pelo_arquivo(provas, gabs):
    """O definitivo saiu com outro título ("PROVA OBJETIVA (P2) – ESPECIALIDADE 1" x "... (P2) - CONHECIMENTOS ESPECÍFICOS –
    ESPECIALIDADE 1", TC-DF, PC-DF e CAESB 2024) e a prova ficava só com o preliminar. O nome do arquivo é o mesmo, com o número do
    evento, o órgão e o código do caderno: liga quando ele é único dos dois lados e o definitivo não tem dono."""
    com = {d for g in gabs if g.tipo_doc == "gabarito_def" for d in g.donos}
    por_nome = {}
    for g in gabs:
        if g.tipo_doc == "gabarito_def" and (nome := _nome_do_caderno(g.url)):
            por_nome.setdefault(nome, []).append(g)
    nomes = Counter(_nome_do_caderno(p.url) for p in provas)
    for p in provas:
        nome = _nome_do_caderno(p.url)
        achados = por_nome.get(nome, ())
        if nome and nomes[nome] == 1 and len(achados) == 1 and not achados[0].donos and (p.cargo, p.capa) not in com:
            _dono(achados[0], p)


POR_NIVEL = re.compile(r"^CONHECIMENTOS (BASICOS|GERAIS|COMPLEMENTARES)(?: PARA (?:TODOS )?OS?)?(?: -)? CARGOS? DE NIVEL (SUPERIOR|MEDIO)$")


def _parte_por_nivel(provas, gabs):
    """Um caderno só por cargo e o gabarito comum publicado por nível ("... PARA TODOS OS CARGOS DE NÍVEL SUPERIOR", "... PARA O
    CARGO DE NÍVEL MÉDIO", DEPEN 2020). A página não diz o nível de cada cargo; só há certeza quando o médio é UM cargo ("O
    CARGO") e, tirando um, todos os cargos daquela data têm a mesma função ("Especialista ...") e ele outra ("Agente ...")."""
    por_data = {}
    for g in gabs:
        if not g.donos and g.tipo_doc == "gabarito_def" and (m := POR_NIVEL.match(_norm(chave(g.rotulo)))):
            por_data.setdefault(str(g.data or ""), []).append((g, m.group(2), bool(re.search(r"\bCARGOS\b", _norm(g.rotulo)))))
    if len(por_data) != 1:
        return
    (comuns,) = por_data.values()
    plural = {nivel: {p for _, n, p in comuns if n == nivel} for nivel in ("SUPERIOR", "MEDIO")}
    if plural != {"SUPERIOR": {True}, "MEDIO": {False}}:
        return
    com_especifico = {d for g in gabs if g.tipo_doc == "gabarito_def" and "CONHECIMENTOS ESPECIFICOS" in _norm(g.rotulo) for d in g.donos}
    minhas = [p for p in provas if (p.cargo, p.capa) in com_especifico]
    funcao = {p.url: re.sub(r"^CARGO \d+: ", "", _norm(p.cargo or "")).split(" ")[0] for p in minhas}
    contagem = Counter(funcao.values()).most_common()
    if len(contagem) != 2 or contagem[1][1] != 1 or contagem[0][1] < 3:
        return
    for g, nivel, _ in comuns:
        for p in minhas:
            if (funcao[p.url] == contagem[1][0]) == (nivel == "MEDIO"):
                _dono(g, p)


COMUM = re.compile(r"^CONHECIMENTOS (BASICOS|GERAIS|COMPLEMENTARES)(?: PARA TODOS OS CARGOS)?$")


def _parte_comum(provas, gabs):
    """O caderno é um só (básicos + específicos), mas o gabarito dos básicos, igual para todos, saiu à parte (HUB 2020 e
    2021, ME 2020): vale para todas as provas. Só quando nenhuma prova é de básicos e há um único gabarito comum de cada
    tipo; com um por nível (superior/médio) a página não diz de quem é cada um, e fica sem gabarito."""
    if len(provas) < 2 or any(re.search(r"\b(?:BASIC|GERAIS|ESPECIFIC|COMPLEMENTAR)", p.capa) for p in provas):
        return
    comuns = {}
    for g in gabs:
        if not g.donos and (m := COMUM.match(chave(g.rotulo))):
            comuns.setdefault((m.group(1), g.tipo_doc), []).append(g)
    for lista in comuns.values():
        if len(lista) == 1:
            for p in provas:
                if any((p.cargo, p.capa) in g.donos and g.tipo_doc == lista[0].tipo_doc for g in gabs):
                    _dono(lista[0], p)


def documentos_do_evento(evento):
    """Documentos classificados. A prova e o gabarito do mesmo caderno ficam com o mesmo `cargo`."""
    slug = evento["eventoURL"]
    cargos = cargos_do_evento(evento)
    arquivos = (evento.get("arquivosGabarito") or []) + (evento.get("arquivosEdital") or [])
    docs, vistos = [], set()
    for a in arquivos:
        nome, desc = a.get("nomeArquivo"), " ".join((a.get("descricaoArquivo") or "").split())
        if not nome or not desc or not str(a.get("tipoExtensaoArquivo", "")).lower().endswith("pdf"):
            continue
        url = f"{CDN}/{slug}/arquivos/{nome}"
        if url in vistos:
            continue
        vistos.add(url)
        if ACESSIBILIDADE.search(_norm(desc)):
            continue                                # versão ampliada/adaptada repete a prova comum
        junto = REGEX_PROVA_E_GABARITO.match(_descricao(desc))
        if junto and not NAO_OBJETIVA.search(_descricao(desc)):
            # "PROVA E GABARITO DEFINITIVO – ..." (AGSUS 2025): o mesmo PDF é a prova e o gabarito
            resto = desc[re.search(r"(?i)gabarito\s+(?:oficia(?:l|is)\s+)?\S+", desc).end():]
            resto = re.sub(r"(?i)^\s*com justificativas?", "", resto)
            resto = (junto.group(1) or "") + resto          # "(P1)": básicos e específicos são cadernos diferentes
            definitivo = "PRELIMINAR" not in junto.group(2)
            docs.append(Documento(tipo_doc="prova_objetiva", url=url, rotulo="PROVA OBJETIVA" + resto, data=_data(a)))
            docs.append(Documento(tipo_doc="gabarito_def" if definitivo else "gabarito_prelim", url=url,
                                  rotulo=f"GABARITO {'DEFINITIVO' if definitivo else 'PRELIMINAR'}" + resto,
                                  data=_data(a)))
            continue
        if re.fullmatch(r"(?i)GABARI\w{0,2}", desc) and nome.upper().startswith("GAB_DEFINITIVO_"):
            desc = "GABARITO DEFINITIVO"                # título cortado no site (ICMBio 2021): quem casa é o código do arquivo
        tipo = classificar(desc)
        if tipo in ("outro", "edital"):
            continue
        docs.append(Documento(tipo_doc=tipo, url=url, rotulo=desc, data=_data(a),
                              fase="objetiva" if tipo != "prova_outra" else "outra"))
    provas = [d for d in docs if d.tipo_doc == "prova_objetiva"]
    gabs = [d for d in docs if d.tipo_doc in ("gabarito_def", "gabarito_prelim")]
    chaves_gab = {chave(g.rotulo) for g in gabs}
    for p in provas:
        k = chave(p.rotulo)
        par = parear(k, chaves_gab)
        p.cargo = nome_do_cargo(p.rotulo, cargos)
        p.capa = k                                  # a chave fica guardada para casar com o gabarito
        m_tipo = re.search(r"\s*[-–]\s*tipo\s+(\d+)\s*$", p.cargo or "", re.I)
        if m_tipo:                                  # "Perfil 1 – Analista Técnico II - Tipo 3": mesmo cargo, tipo 3
            p.caderno_tipo = m_tipo.group(1)        # (alternativas embaralhadas; o pipeline lê um e confere os outros)
            p.cargo = p.cargo[:m_tipo.start()]
        if par is not None:
            for g in gabs:
                if chave(g.rotulo) == par:
                    _dono(g, p)
            if not any(g.tipo_doc == "gabarito_def" and chave(g.rotulo) == par for g in gabs):
                for g in _definitivos_por_partes(p, gabs):
                    _dono(g, p)
            continue
        if len(provas) == 1:
            # prova única e gabaritos com outros nomes: são dela, inteiros ou em partes ("CONHECIMENTOS
            # BÁSICOS" + "CONHECIMENTOS ESPECÍFICOS" de um caderno só, PC-DF 2019); lidos juntos
            for g in gabs:
                _dono(g, p)
            continue
        m = re.fullmatch(r"CARGO (\d+)", k)
        if m:
            # caderno único do cargo N com o gabarito em partes (TJ-AM 2019: "BÁSICOS PARA OS CARGOS 13 E 14" +
            # "ESPECÍFICOS - CARGO 14"): a parte que cita o cargo N; a genérica ("nível superior, exceto 1") só
            # se nenhuma o cita e ela não o exclui
            n = int(m.group(1))
            partes = {}
            for g in gabs:
                citados, excluidos, generico = numeros_de_cargo(chave(g.rotulo))
                if n in citados:
                    partes.setdefault("cita", []).append(g)
                elif generico and n not in excluidos:
                    partes.setdefault("generico", []).append(g)
            escolhidos = list(partes.get("cita", []))
            especificos = {chave(g.rotulo) for g in escolhidos}
            if len({chave(g.rotulo) for g in partes.get("generico", [])}) == 1 and not any(
                    re.search(r"BASIC|GERA", c) for c in especificos):
                escolhidos += partes["generico"]
            for g in escolhidos:
                _dono(g, p)
    _conferir_pelo_codigo(provas, gabs, cargos)
    _partes_do_cargo_sem_numero(provas, gabs)
    _parte_comum(provas, gabs)
    _parte_por_nivel(provas, gabs)
    _definitivo_pelo_arquivo(provas, gabs)
    com_gabarito = {d for g in gabs for d in getattr(g, "donos", ())}
    for p in provas:
        # "..._COM_JUSTIFICATIVA.PDF" sem gabarito nenhum na página (PG-DF 2019): a resposta está impressa em cada questão. Entra
        # como preliminar, porque a banca pode ter mudado alguma depois
        if (p.cargo, p.capa) not in com_gabarito and re.search(r"(?i)COM_?JUSTIFICATIVAS?", p.url.rsplit("/", 1)[-1]):
            g = Documento(tipo_doc="gabarito_prelim", url=p.url, rotulo=f"GABARITO PRELIMINAR (na própria prova) - {p.rotulo}", data=p.data)
            _dono(g, p)
            docs.append(g)
    return docs


# ------------------------------------------------------------------ leitura do caderno ---
REGEX_ITEM = re.compile(r"^\s*(\d{1,3})(?:\s+|$)(.*)$")
REGEX_CABECALHO = re.compile(r"(?i)^\s*(CEBRASPE|CESPE)\s*[–-]|^\s*Espa[çc]o\s+livre\s*$|^\s*\d+\s*$|"
                             r"^\s*-+\s*$|^\s*[•·]\s*$")
REGEX_TITULO_PROVA = re.compile(r"(?i)^\s*(?:-{1,3}\s*)?(?:PROVA OBJETIVA|CONHECIMENTOS (?:B[ÁA]SICOS|"
                                r"ESPEC[ÍI]FICOS|GERAIS|ESPECIALIZADOS|COMPLEMENTARES|[IVX]+\b)|PARTE [IVX]+|BLOCO [IVX]+)\b")
REGEX_INSTRUCAO = re.compile(r"(?i)folha de respostas|julgue o item CERTO|campo designado|marca[çc][ãa]o de ambos|"
                             r"espa[çc]os livres|rascunho|n[ãa]o receber[ãa]o pontua[çc][ãa]o")
TOLERANCIA_MARGEM = 4.0
REGEX_ETIQUETA = re.compile(r"<[A-Z0-9_]{6,}>")     # código de controle impresso ao lado de "Questão N"


REGEX_CAPA = re.compile(r"(?i)^\s*1\s+Ao receber este caderno")
REGEX_INICIO_DISCURSIVA = re.compile(r"(?i)^\s*-{0,3}\s*PROVA (?:ESCRITA )?DISCURSIVA\b(?: \(P\d+\))?\s*-{0,3}\s*$")


def _so_a_objetiva(linhas):
    """Tira a página da capa, cujas instruções numeradas ("1 Ao receber este caderno...") passariam pelos primeiros
    itens, e a prova discursiva que vem depois dos itens no mesmo caderno (Codevasf 2020)."""
    capa = {l[0] for l in linhas if REGEX_CAPA.match(l[4])}
    linhas = [l for l in linhas if l[0] not in capa]
    fim = next((i for i, l in enumerate(linhas) if REGEX_INICIO_DISCURSIVA.match(l[4]) and i >= len(linhas) / 2), None)
    return linhas[:fim]


def _linhas_do_pdf(pdf, fluxo=False):
    """[(página, coluna, x0, y0, texto)] na ordem de leitura (coluna da esquerda, depois a da direita). Com
    `fluxo`, na ordem em que o PDF foi gravado: nos cadernos com justificativas o item às vezes continua no topo
    da coluna da direita depois da coluna da esquerda da página seguinte, e só a ordem de gravação é a lógica."""
    import pymupdf
    sem_imagens = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES     # o padrão extrai cada imagem: 4 s em vez de 0,1 s
    saida = []
    with pymupdf.open(str(pdf)) as doc:
        for np, pagina in enumerate(doc):
            meio = pagina.rect.width / 2
            altura = pagina.rect.height
            linhas = []
            for b in pagina.get_text("dict", flags=sem_imagens)["blocks"]:
                for ln in b.get("lines", []):
                    texto = " ".join(REGEX_ETIQUETA.sub(" ", "".join(s["text"] for s in ln["spans"])).split())
                    if not texto.strip():
                        continue
                    x0, y0, x1, _ = ln["bbox"]
                    if y0 < 42 or y0 > altura - 30:      # cabeçalho ("CEBRASPE – PF – Edital: 2025") e rodapé
                        continue
                    linhas.append([np, 0 if x0 < meio - 5 else 1, x0, y0, texto])
            # junta pedaços da mesma linha (o PDF às vezes quebra palavra a palavra: "23 Segundo", "a", "concepção")
            # o número do item (fonte menor) fica 1-2 pt abaixo do texto da mesma linha: agrupa por altura com
            # tolerância e, dentro do grupo, ordena da esquerda para a direita
            if not fluxo:
                linhas.sort(key=lambda r: (r[1], r[3]))
            grupos = []
            for r in linhas:
                if grupos and grupos[-1][0][1] == r[1] and abs(grupos[-1][0][3] - r[3]) < 3.5:
                    grupos[-1].append(r)
                else:
                    grupos.append([r])
            for g in grupos:
                g.sort(key=lambda r: r[2])
                texto = " ".join(r[4].strip() for r in g)
                saida.append((g[0][0], g[0][1], g[0][2], min(r[3] for r in g), texto))
    return saida


JANELA_MARGEM = 120     # pt: a margem de uma linha é a menor entre as vizinhas da mesma coluna (há páginas em que
                        # a coluna desloca alguns pontos no meio, TC-DF 2020)


def _margens(linhas):
    """Margem esquerda de cada linha: o menor x0 das linhas da mesma página e coluna a até JANELA_MARGEM pt."""
    por_col = {}
    for i, (np, col, x0, y, _t) in enumerate(linhas):
        por_col.setdefault((np, col), []).append((y, x0, i))
    margens = [0.0] * len(linhas)
    for itens in por_col.values():
        itens.sort()
        for y, _x, i in itens:
            margens[i] = min(x for yy, x, _ in itens if abs(yy - y) <= JANELA_MARGEM)
    return margens


def _juntar(partes):
    t = ""
    for p in partes:
        p = p.strip()
        if not p:
            continue
        if t.endswith("-") and not t.endswith(" -"):
            t = t[:-1] + p                      # hifenização de fim de linha
        else:
            t = f"{t} {p}" if t else p
    return " ".join(t.split())


REGEX_QUESTAO = re.compile(r"(?i)^\s*QUEST[ÃA]O\s+(\d{1,3})\s*$")
REGEX_ALTERNATIVA = re.compile(r"^\s*([A-E])(?:\s+(.*))?$")
RECUO_MIN, RECUO_MAX = 8, 26        # recuo da continuação de item/alternativa (≈18 pt); parágrafo de texto é ≈29


def _sem_erro_de_digitacao(candidatos):
    """'Questão 33', 'Questão 344', 'Questão 35' (SEPLAD-DF 2022): o cabeçalho entre a 33 e a 35 é a 34. Sem isto a
    sequência parava na 33 e o resto da prova se perdia."""
    numeros = [n for _pos, n in candidatos]
    for k in range(1, len(numeros) - 1):
        certo = numeros[k - 1] + 1
        if numeros[k] != certo and numeros[k + 1] == certo + 1 and certo not in numeros:
            numeros[k] = certo
    return [(pos, n) for (pos, _), n in zip(candidatos, numeros)]


def _maior_sequencia(candidatos, pula_um=False):
    """Dos (posição, número) candidatos a início de item, a maior sequência n, n+1, n+2... na ordem do caderno.
    Separa os números dos itens dos números de linha dos textos (1, 5, 10...) e de números soltos."""
    fins = {}           # número -> (tamanho, índice do candidato)
    anterior = {}
    for ci, (_pos, n) in enumerate(candidatos):
        prev = fins.get(n - 1)
        tam = prev[0] + 1 if prev else 1
        if tam > fins.get(n, (0, None))[0]:
            fins[n] = (tam, ci)
            anterior[ci] = prev[1] if prev else None
    if not fins:
        return set()
    _tam, ci = max(fins.values(), key=lambda t: t[0])
    escolhidos, numeros = set(), set()
    while ci is not None:
        escolhidos.add(candidatos[ci][0])
        numeros.add(candidatos[ci][1])
        ci = anterior[ci]
    # alguns PDFs põem os itens fora da ordem das colunas (PC-DF 2024 com justificativas: 43-46 na coluna da
    # esquerda e 41-42 na da direita da mesma página): estende a sequência com o número seguinte (e o anterior)
    # quando ele aparece UMA vez só entre os candidatos, em qualquer posição
    por_numero = {}
    for pos, n in candidatos:
        por_numero.setdefault(n, []).append(pos)
    for passo in (1, -1):
        n = (max(numeros) if passo == 1 else min(numeros)) + passo
        while True:
            if pula_um and n not in por_numero:
                n += passo              # falta o cabeçalho de uma questão no PDF (CAESB 2024: da 53 vai para a 55)
            if len(por_numero.get(n, [])) != 1 or por_numero[n][0] in escolhidos:
                break
            escolhidos.add(por_numero[n][0])
            numeros.add(n)
            n += passo
    return escolhidos


def _inicios_das_alternativas(linhas, margens, inicios):
    """{índice da linha: letra} das alternativas de cada questão de múltipla escolha. Linha na margem que começa
    com A–E pode ser enunciado ("A respeito do escopo...", "A principal forma..."): a alternativa A é a ÚLTIMA
    linha 'A ...' antes da primeira 'B ...'; B, C, D e E, a primeira de cada letra depois da anterior."""
    saida = {}
    cortes = sorted(inicios) + [len(linhas)]
    for ini, fim in zip(cortes, cortes[1:]):
        cand = {}
        for i in range(ini + 1, fim):
            m = REGEX_ALTERNATIVA.match(linhas[i][4])
            if m and abs(linhas[i][2] - margens[i]) <= TOLERANCIA_MARGEM:
                cand.setdefault(m.group(1), []).append(i)
        b = cand.get("B", [])
        a_antes = [i for i in cand.get("A", []) if not b or i < b[0]]
        if not a_antes:
            continue
        atual = a_antes[-1]
        saida[atual] = "A"
        for letra in "BCDE":
            proximas = [i for i in cand.get(letra, []) if i > atual]
            if not proximas:
                break
            atual = proximas[0]
            saida[atual] = letra
    return saida


def _formato(linhas):
    """'multipla' quando o caderno tem cabeçalhos 'QUESTÃO N'; senão 'certo_errado'."""
    return "multipla" if sum(1 for l in linhas if REGEX_QUESTAO.match(l[4])) >= 3 else "certo_errado"


# "GABARITO DEFINITIVO" com a prova inteira (AGSUS 2025, curso): "ITEM 1 / GABARITO: CERTO / A RESPEITO DE..., JULGUE O ITEM A
# SEGUIR. / texto". O comando vem em maiúsculas e se repete em cada item.
REGEX_ITEM_ROTULADO = re.compile(r"(?m)^[ \t]*ITEM[ \t]+(\d{1,3})[ \t]*\n\s*GABARITO:[ \t]*(CERTO|ERRADO|ANULADO)\b")
REGEX_COMANDO_MAIUSCULO = re.compile(r"[A-ZÀ-Ú][^a-zà-ú]*\bJULGUE\b[^a-zà-ú]*?\bITE(?:M|NS)\b[^a-zà-ú.]*\.")


def ler_itens_rotulados(texto):
    """As questões do formato acima, com a resposta; [] se o PDF não é assim ou a numeração não fecha."""
    marcas = list(REGEX_ITEM_ROTULADO.finditer(texto))
    if len(marcas) < 5 or [int(m.group(1)) for m in marcas] != list(range(1, len(marcas) + 1)):
        return []
    # o cabeçalho das páginas: o que vem depois do último item de cada página começa em "GABARITO DEFINITIVO"
    questoes = []
    for m, prox in zip(marcas, [*marcas[1:], None]):
        corpo = texto[m.end():prox.start() if prox else len(texto)]
        corpo = re.sub(r"(?m)^\s*GABARITO (?:DEFINITIVO|PRELIMINAR)\s*\n(?:\s*\n)*\s*BLOCO[^\n]*\n\s*Curso:[^\n]*\n\s*\d+\s*$", " ", corpo)
        corpo = _juntar([l for l in corpo.splitlines() if l.strip()])
        comando = next(iter(REGEX_COMANDO_MAIUSCULO.finditer(corpo)), None)
        antes = corpo[:comando.start()].strip() if comando else ""
        questoes.append({"numero": int(m.group(1)), "enunciado": corpo[comando.end():].strip() if comando else corpo,
                         "alternativas": dict(OPCOES_CE), "disciplina": None,
                         "apoio": " ".join(x for x in (antes, comando.group(0).strip() if comando else "") if x) or None,
                         "resposta": {"CERTO": "C", "ERRADO": "E", "ANULADO": "X"}[m.group(2)]})
    return questoes


# AGSUS 2026: "1  CORRETO | texto" (às vezes com o código do item no banco: "B0702396 - ERRADO | texto") e o comando antes,
# na margem; o texto do item é recuado, e é o recuo (com o espaço entre blocos) que separa um do outro
REGEX_ITEM_BARRA = re.compile(r"^\s*(\d{1,3})\s+(?:[A-Z]\d{4,}\s*[-–]\s*)?(?:ALTERADO\s+PARA\s+)?(CORRETO|CERTO|ERRADO)"
                             r"\s*(?:[-–]\s*(ANULAD[OA])\s*)?\|\s*(.*)$")


def ler_itens_com_barra(doc):
    """As questões do formato acima, com a resposta; [] se o PDF não é assim ou a numeração não fecha."""
    questoes, comando, recuo, y_item = [], [], None, None
    for pagina in doc:
        linhas = []             # a linha visual: o número e o texto dela vêm em blocos diferentes
        for x, y, t in sorted(((l["bbox"][0], l["bbox"][1], "".join(s["text"] for s in l["spans"]))
                               for b in pagina.get_text("dict")["blocks"] for l in b.get("lines", [])), key=lambda l: (l[1], l[0])):
            if not t.strip():
                continue
            if linhas and y - linhas[-1][1] < 4:
                linhas[-1][2].append((x, t))
            else:
                linhas.append((x, y, [(x, t)]))
        y_item = None
        for _, y, partes in linhas:
            partes.sort(key=lambda p: p[0])
            x, t = partes[0][0], " ".join(p[1].strip() for p in partes)
            m = REGEX_ITEM_BARRA.match(t)
            if m:
                recuo, y_item = x + 8, y
                questoes.append({"numero": int(m.group(1)), "enunciado": [m.group(4)], "alternativas": dict(OPCOES_CE),
                                 "disciplina": None, "apoio": _juntar(comando) or None,
                                 "resposta": "X" if m.group(3) else "E" if m.group(2) == "ERRADO" else "C"})
                comando = []
            elif recuo is None:
                # antes do 1º item vêm os títulos; o comando começa depois do último título (em maiúsculas)
                comando = [] if t.upper() == t or t.startswith(("Curso:", "<<")) else [*comando, t]
            elif re.fullmatch(r"(?i)\s*(?:gabarito (?:definitivo|preliminar)|\d{1,3}|--.*--)\s*", t):
                continue                                                # cabeçalho e número da página
            elif not comando and x >= recuo and (y_item is not None and y - y_item < 18      # linha seguinte do mesmo parágrafo
                                                 or not re.search(r"[.:;!?”\"]\s*$", questoes[-1]["enunciado"][-1])):
                questoes[-1]["enunciado"].append(t)
                y_item = y
            else:
                comando.append(t)
    if len(questoes) < 5 or [q["numero"] for q in questoes] != list(range(questoes[0]["numero"], questoes[0]["numero"] + len(questoes))):
        return []
    for q in questoes:
        q["enunciado"] = _juntar(q["enunciado"])
    return questoes


def _ler_gabarito_embutido(pdf):
    """Prova publicada já com as respostas, nos dois formatos da AGSUS; [] nas outras."""
    import pymupdf
    with pymupdf.open(str(pdf)) as d:
        return ler_itens_rotulados("\n".join(p.get_text() for p in d)) or (
            ler_itens_com_barra(d) if any(re.search(r"(?:CORRETO|ERRADO)\s*(?:[-–]\s*ANULAD[OA]\s*)?\|", p.get_text()) for p in d) else [])


def ler_caderno_pdf(pdf):
    """(formato, [questões]) do caderno. Cada questão: {'numero', 'enunciado', 'alternativas', 'apoio',
    'disciplina'}. Certo/Errado: alternativas C/E e o comando no apoio. Múltipla escolha: A–E."""
    embutido = _ler_gabarito_embutido(pdf)
    if embutido:
        return "certo_errado", embutido
    linhas = _so_a_objetiva([l for l in _linhas_do_pdf(pdf) if not REGEX_CABECALHO.match(l[4])])
    if any(REGEX_JUSTIFICATIVA.match(l[4]) or REGEX_JUSTIFICATIVAS_ME.match(l[4]) for l in linhas):
        linhas = _so_a_objetiva([l for l in _linhas_do_pdf(pdf, fluxo=True) if not REGEX_CABECALHO.match(l[4])])
    margens = _margens(linhas)
    formato = _formato(linhas)
    if formato == "multipla":
        candidatos = _sem_erro_de_digitacao([(i, int(REGEX_QUESTAO.match(l[4]).group(1)))
                                             for i, l in enumerate(linhas) if REGEX_QUESTAO.match(l[4])])
    else:
        candidatos = []
        for i, (np, col, x0, _y, texto) in enumerate(linhas):
            m = REGEX_ITEM.match(texto)
            if m and abs(x0 - margens[i]) <= TOLERANCIA_MARGEM and 0 < int(m.group(1)) < 400:
                candidatos.append((i, int(m.group(1))))
    inicios = _maior_sequencia(candidatos, pula_um=formato == "multipla")     # "Questão N" sozinho na linha não engana
    numero_em = dict(candidatos)
    alternativas = _inicios_das_alternativas(linhas, margens, inicios) if formato == "multipla" else {}

    questoes, atual, apoio, apoio_aberto, disciplina = [], None, [], False, None
    justificativa = None        # linhas depois de "JUSTIFICATIVA - Errado." até o próximo item
    justificada = None          # a questão a que a justificativa em curso se refere

    def fim_da_justificativa():
        """O texto entre a justificativa e o próximo item: a justificativa e, se houver, o comando/texto novo
        ("Considerando ..., julgue os itens a seguir."), que passa a ser o apoio dos próximos itens."""
        nonlocal apoio, justificativa
        linhas_j, justificativa = justificativa, None
        marca = max((k for k, t in enumerate(linhas_j) if FIM_DA_JUSTIFICATIVA in t), default=None)
        if marca is not None:       # "<FimJust>": o que vem depois é o comando dos próximos itens (se não vem nada, segue o anterior)
            depois = [t for t in (linhas_j[marca].rsplit(FIM_DA_JUSTIFICATIVA, 1)[1].strip(), *linhas_j[marca + 1:]) if t]
            if depois:
                apoio = depois
            return
        if formato == "multipla" and justificada is not None:
            # um segundo bloco para a mesma questão é o da seguinte, cujo cabeçalho não foi achado (CAESB 2024: a 53 ficava
            # com a resposta da 54)
            if justificada.get("resposta") is None and not justificada.get("justificada"):
                justificada["resposta"] = resposta_das_justificativas(
                    [REGEX_JUSTIFICATIVAS_ME.sub("", linhas_j[0]), *linhas_j[1:]], justificada["alternativas"])
            justificada["justificada"] = True
        fins = [k for k, t in enumerate(linhas_j) if FIM_DA_LETRA in t]
        if fins:            # a banca marca onde a justificativa acaba: o que vem depois é da próxima questão
            resto = linhas_j[fins[-1] + 1:]
            if any(REGEX_TITULO_PROVA.match(t) for t in resto):
                apoio = []                          # outra parte da prova: o texto-base anterior não vale mais
                resto = [t for t in resto if not REGEX_TITULO_PROVA.match(t)]
            if resto and not REGEX_LETRA_JUSTIFICADA.match(resto[0]):
                apoio = resto
            return
        for k, t in enumerate(linhas_j):
            if re.search(r"(?i)\bjulgue\b|^\s*Texto\s+[A-Z0-9]", t):
                inicio = k
                while inicio > 0 and not re.search(r"[.!?:]\s*$", linhas_j[inicio - 1]):
                    inicio -= 1                     # volta até o começo da frase
                if inicio > 0 or not REGEX_JUSTIFICATIVA.match(linhas_j[0]):
                    apoio = linhas_j[inicio:]
                return

    def fechar():
        nonlocal atual
        if atual:
            alts = {k: _juntar(v) for k, v in atual["alts"].items()}
            questoes.append({"numero": atual["numero"], "enunciado": PREFIXO_RESPOSTA.sub("", _juntar(atual["texto"])),
                             "alternativas": alts if formato == "multipla" else dict(OPCOES_CE),
                             "apoio": _juntar(atual["apoio"]) or None, "disciplina": atual["disciplina"],
                             "resposta": atual.get("resposta")})
        atual = None

    for i, (np, col, x0, _y, texto) in enumerate(linhas):
        recuo = round(x0 - margens[i])
        colada = REGEX_JUSTIFICATIVA_COLADA.search(texto) if formato != "multipla" else None
        if colada and justificativa is None and (i in inicios or atual is not None):
            # "...legislação infraconstitucional.JUSTIFICATIVA - Certo. Tanto a CF...": entregaria a resposta no enunciado
            antes = texto[:colada.start()].rstrip()
            if i in inicios:
                fechar()
                atual = {"numero": numero_em[i], "texto": [], "alts": {}, "letra": None, "apoio": list(apoio), "disciplina": disciplina}
                antes = REGEX_ITEM.match(antes).group(2) if REGEX_ITEM.match(antes) else ""
            atual["texto"].append(antes)
            atual["resposta"] = RESPOSTA_JUSTIFICATIVA[colada.group(1).upper()]
            fechar()
            justificada, justificativa = questoes[-1], [texto[colada.start():]]
            continue
        mj = REGEX_JUSTIFICATIVA.match(texto)
        mjme = REGEX_JUSTIFICATIVAS_ME.match(texto)
        if (mj or mjme) and i not in inicios:
            if atual is not None:
                if mj:
                    atual["resposta"] = RESPOSTA_JUSTIFICATIVA[mj.group(1).upper()]
                fechar()
            justificada = questoes[-1] if questoes else None
            justificativa = [texto]
        elif justificativa is not None and i not in inicios:
            justificativa.append(texto)
        if justificativa is not None and i not in inicios:
            continue
        if i in inicios:
            fechar()
            if justificativa is not None:
                fim_da_justificativa()
            apoio_aberto = False
            resto = "" if formato == "multipla" else REGEX_ITEM.match(texto).group(2)
            atual = {"numero": numero_em[i],
                     "texto": [resto], "alts": {}, "letra": None, "apoio": list(apoio), "disciplina": disciplina}
            continue
        if REGEX_TITULO_PROVA.match(texto) or REGEX_INSTRUCAO.search(texto):
            if atual is None:
                apoio = []                      # instruções e títulos antes do 1º comando não são apoio
            continue
        if atual is not None:
            if formato == "multipla":
                if i in alternativas:
                    letra = alternativas[i]
                    atual["letra"] = letra
                    atual["alts"][letra] = [REGEX_ALTERNATIVA.match(texto).group(2) or ""]
                    continue
                if atual["letra"] is None:      # antes da alternativa A: é enunciado (qualquer recuo)
                    atual["texto"].append(texto)
                    continue
                if RECUO_MIN <= recuo <= RECUO_MAX:
                    atual["alts"][atual["letra"]].append(texto)
                    continue
                if atual["letra"] != "E":       # alternativa partida entre colunas/páginas sem recuo
                    atual["alts"][atual["letra"]].append(texto)
                    continue
                fechar()
            else:
                # continuação: recuo do item; ou pedaço curto de fórmula (expoente, fração) solto mais à direita
                if RECUO_MIN <= recuo <= RECUO_MAX or (recuo > RECUO_MAX and len(texto) <= 25):
                    atual["texto"].append(texto)
                    continue
                fechar()
        # texto fora de item: comando, texto-base, título de disciplina
        if texto.strip().isupper() and len(texto.strip()) < 70 and not apoio_aberto and not re.search(r"\d", texto):
            disciplina = texto.strip().title()
            continue
        if not apoio_aberto:
            apoio, apoio_aberto = [], True      # novo bloco de apoio: as questões seguintes passam a usá-lo
        apoio.append(texto)
    fechar()
    if justificativa is not None:
        fim_da_justificativa()
    questoes.sort(key=lambda q: q["numero"])
    if formato == "multipla":
        for q in questoes:
            if not _usa_o_texto_base(q):
                q["apoio"] = None
    return formato, questoes


REGEX_ROTULO_TEXTO = re.compile(r"(?i)^\s*(?:-+\s*)?(?:texts?|textos?|figuras?|situa[çc][ãa]o hipot[ée]tica)\s+"
                                r"((?=[\w-]*\d)[\w-]+)")
REGEX_CITA_TEXTO = re.compile(r"(?i)\b(?:text|figur|gr[áa]fic|tabel|quadr|imag|situa[çc]|par[áa]graf|per[íi]odo|linha|autor|"
                              r"trecho|voc[áa]bul|palavr|express|frase|ora[çc]|senten|verso|estrof|poe|conto|cr[ôo]nic|narra|"
                              r"personage|leitura|sentido|sin[ôo]n|preced|anterior|apresentad|mencionad|referid|acima|hipot|"
                              r"cas[oa]\b|the\b|el\b|los\b|seg[úu]n\b)")


def _usa_o_texto_base(q):
    """O texto-base com código ("Texto CB1A1-I") vale até o próximo, mas a banca o cita nas questões que o usam. Sem
    isto, as de Direito herdavam o último texto da prova de português ou inglês. Só solta quando nada na questão
    lembra um texto; na dúvida, ele fica."""
    m = REGEX_ROTULO_TEXTO.match(q["apoio"] or "")
    if not m:
        return True
    tudo = " ".join([q["enunciado"], *q["alternativas"].values()])
    return m.group(1).lower() in tudo.lower() or bool(REGEX_CITA_TEXTO.search(tudo))


def ler_itens(pdf):
    """Compatibilidade: [(número, texto, apoio, disciplina)] (só o texto; ver ler_caderno_pdf)."""
    return [(q["numero"], q["enunciado"], q["apoio"], q["disciplina"]) for q in ler_caderno_pdf(pdf)[1]]


MARCAS = {"A", "B", "C", "D", "E", "X"}
# "PROVA E GABARITO" (AGSUS 2025): cada item traz a resposta no próprio texto: "1 B0703445 - CORRETO | A estrutura..."
REGEX_RESPOSTA_NO_ITEM = re.compile(r"(?<!\d)(\d{1,3})\s+[A-Z]\d{5,}\s*[-–]\s*(CORRETO|ERRADO|ANULADO)\b"
                                    r"(?:\s*[-–]\s*(ANULADO)\b)?")
PREFIXO_RESPOSTA = re.compile(r"^[A-Z]\d{5,}\s*[-–]\s*(?:CORRETO|ERRADO|ANULADO)(?:\s*[-–]\s*ANULADO)?\s*\|\s*")
RESPOSTA_ESCRITA = {"CORRETO": "C", "ERRADO": "E", "ANULADO": "X"}
# "PROVA OBJETIVA (P1) E GABARITO PRELIMINAR COM JUSTIFICATIVAS" (PC-DF e CAESB 2024): depois de cada item vem
# "JUSTIFICATIVA - Errado. O rápido e elevado crescimento..."
REGEX_JUSTIFICATIVA = re.compile(r"(?i)^\s*JUSTIFICATIVA\s*[-–:]\s*(CERT|CORRET|INCORRET|ERRAD|ANULAD|C\b|E\b)")
REGEX_JUSTIFICATIVA_COLADA = re.compile(r"(?<=\S)\s*JUSTIFICATIVA\s*[-–:]\s*(?i:(CERT|CORRET|INCORRET|ERRAD|ANULAD)[OA]\b)")
FIM_DA_JUSTIFICATIVA = "<FimJust>"
RESPOSTA_JUSTIFICATIVA = {"CERT": "C", "CORRET": "C", "C": "C", "ERRAD": "E", "INCORRET": "E", "E": "E", "ANULAD": "X"}
# múltipla escolha com justificativas (CAESB 2024): "||JUSTIFICATIVAS|| ||A|| - Incorreta. ... ||C|| - Correta. ..."
# ou só "JUSTIFICATIVAS" sozinho na linha e "A - Errado. ...*/ B - CERTO. ...*/" (SEPLAD-DF 2022)
REGEX_JUSTIFICATIVAS_ME = re.compile(r"^\s*(?:\|\|\s*JUSTIFICATIVAS?\s*\|\||JUSTIFICATIVAS?\s*$|"
                                    r"Espa[çc]o\s+livre\s*(?=A\s*[-–]))")      # o título faltou e o rodapé colou
FIM_DA_LETRA = "*/"
REGEX_LETRA_JUSTIFICADA = re.compile(r"(?:^|\*/)\s*([A-E])\s*[-–]\s*|\|\|\s*([A-E])\s*\|\|\s*(?:[-–]\s*)?")
# o veredito vem no começo da justificativa, às vezes depois do tópico do edital ("4 Moeda e crédito._CORRETA.",
# "2.2Errado, pois ..."); só conta com pontuação logo depois ou em maiúsculas ("CERTO Segundo o art. 190")
REGEX_VEREDITO = re.compile(r"(?<![^\W\d_])(?:(?i:(incorret[oa]|errad[oa])|(corret[oa]|cert[oa]))(?=\s*[.,:;–-])"
                            r"|(ERRAD[OA]|INCORRET[OA])\b|(CERT[OA]|CORRET[OA])\b)")


def resposta_das_justificativas(linhas, letras):
    """Letra certa (ou 'X', anulada) segundo as justificativas da banca, alternativa por alternativa. Só responde
    quando TODAS as alternativas têm veredito e exatamente uma é a certa; na dúvida, None (sem gabarito é melhor
    que gabarito errado)."""
    texto = " ".join(linhas)
    marcas = list(REGEX_LETRA_JUSTIFICADA.finditer(texto))
    if not marcas:
        return "X" if re.search(r"(?i)\bquest[ãa]o\s+anulada\b", texto) else None
    vereditos = {}
    for m, prox in zip(marcas, [*marcas[1:], None]):
        v = REGEX_VEREDITO.search(texto[m.end():prox.start() if prox else len(texto)])
        letra = m.group(1) or m.group(2)
        if not v or letra in vereditos:
            return None
        vereditos[letra] = bool(v.group(2) or v.group(4))
    certas = [k for k, certo in vereditos.items() if certo]
    return certas[0] if len(certas) == 1 and set(vereditos) == set(letras) else None


def _marca(t):
    """'C', 'C\', '(X)' -> a marca; o resto -> None (o PDF às vezes gruda um caractere na letra)."""
    if len(t) > 3:
        return None
    letras = re.sub(r"[^A-Z]", "", t)
    return letras if len(letras) == 1 and letras in MARCAS and not re.search(r"[a-z0-9]", t) else None


def ler_respostas(texto):
    """{número: 'A'–'E' | 'C' | 'E' | 'X'} do PDF de gabarito. Fica só com números (sem zeros) e marcas; o resto
    ('Item', 'Gabarito', datas, cabeçalho) sai. Formato em blocos: k números seguidos, depois k marcas. Senão, em
    pares ('1 C 2 E ...')."""
    no_item = {int(n): "X" if anulado else RESPOSTA_ESCRITA[r]          # "– CORRETO - ANULADO": anulado
               for n, r, anulado in REGEX_RESPOSTA_NO_ITEM.findall(" ".join(texto.split()))}
    if len(no_item) >= 5:
        return no_item
    tokens = [t if t.isdigit() else _marca(t) for t in texto.split()
              if (t.isdigit() and 0 < int(t) < 1000) or _marca(t)]
    resp = {}
    i = 0
    while i < len(tokens):
        j = i
        while j < len(tokens) and tokens[j].isdigit():
            j += 1
        if j - i >= 2:
            nums = [int(t) for t in tokens[i:j]]
            # só o trecho final consecutivo: números soltos do cabeçalho ("Página 1 de 20") podem vir colados antes
            ini = len(nums) - 1
            while ini > 0 and nums[ini - 1] == nums[ini] - 1:
                ini -= 1
            nums = nums[ini:]
            k = len(nums)
            marcas = tokens[j:j + k]
            if k >= 2 and len(marcas) == k and all(t in MARCAS for t in marcas):
                for n, mk in zip(nums, marcas):
                    resp.setdefault(n, mk)
                i = j + k
                continue
        i = max(j, i + 1)
    if len(resp) < 10:
        for a, b in zip(tokens, tokens[1:]):
            if a.isdigit() and b in MARCAS:
                resp.setdefault(int(a), b)
    return resp


REGEX_JUSTIFICATIVA_NA_LINHA = re.compile(r"(?im)^\s*(?:\|\|)?JUSTIFICATIVAS?(?:\|\||\s*[-–:]|\s*$)")


def ler_respostas_pdf(pdf):
    return dict(_respostas_do_pdf(pdf))


@por_arquivo
def _respostas_do_pdf(pdf):
    """Respostas pela POSIÇÃO no PDF do gabarito: em cada bloco, a marca fica logo abaixo do número do item (ou
    ao lado, no formato '1 C'). Se o PDF perde uma marca, só aquele item fica sem resposta; pela ordem do texto
    (ler_respostas) o bloco inteiro de 20 se desalinharia. Fica com o que der mais respostas."""
    import pymupdf
    from ..core.pdf import texto_do_pdf
    embutido = _ler_gabarito_embutido(pdf)
    if embutido:
        return {q["numero"]: q["resposta"] for q in embutido}
    with pymupdf.open(str(pdf)) as doc:
        texto_completo = "\n".join(p.get_text() for p in doc)
    # prova com justificativas (dezenas de páginas): comparar dois leitores de texto custa 14 s e aqui não muda nada
    if len(REGEX_JUSTIFICATIVA_NA_LINHA.findall(texto_completo)) < 5:
        texto_completo = texto_do_pdf(pdf)[0]
    titulos = sum(1 for l in texto_completo.splitlines() if REGEX_JUSTIFICATIVAS_ME.match(l))
    if titulos or re.search(r"(?im)^\s*JUSTIFICATIVA\s*[-–:]", texto_completo):
        com_justificativa = {q["numero"]: q["resposta"] for q in ler_caderno_pdf(pdf)[1] if q.get("resposta")}
        # num caderno todo justificado não há outra resposta a procurar: letras e números soltos da própria prova
        # passariam por gabarito (SEPLAD-DF 2022: 89 "respostas" que concordavam com o definitivo só por acaso)
        if len(com_justificativa) >= 5 or titulos >= 5:
            return com_justificativa
    por_texto = ler_respostas(texto_completo)
    if len(por_texto) >= 5 and set(por_texto.values()) <= set(RESPOSTA_ESCRITA.values()) and \
            REGEX_RESPOSTA_NO_ITEM.search(" ".join(texto_completo.split())):
        return por_texto                    # resposta escrita no item: a posição não vale aqui
    por_posicao, blocos = {}, []
    with pymupdf.open(str(pdf)) as doc:
        for pagina in doc:
            palavras = pagina.get_text("words")
            numeros = [w for w in palavras if w[4].isdigit() and 0 < int(w[4]) < 1000]
            marcas = [(*w[:4], _marca(w[4])) for w in palavras if _marca(w[4])]
            usadas = set()
            for w in sorted(numeros, key=lambda w: (w[1], w[0])):
                xc = (w[0] + w[2]) / 2
                abaixo = [(m[1] - w[1], i, m) for i, m in enumerate(marcas) if i not in usadas
                          and abs((m[0] + m[2]) / 2 - xc) <= 7 and 0 < m[1] - w[1] <= 25]
                if abaixo:
                    _dy, i, m = min(abaixo)
                    usadas.add(i)
                    n = int(w[4])
                    if not blocos or n != blocos[-1][-1][0] + 1:
                        blocos.append([])
                    blocos[-1].append((n, m[4]))
    # o mesmo número em duas tabelas (INPI 2023: "1-10" de língua estrangeira antes do 1-50 da prova): vale a maior; sem
    # uma claramente maior, o número fica sem resposta
    for bloco in sorted(blocos, key=len, reverse=True):
        for n, m in bloco:
            if n not in por_posicao:
                por_posicao[n] = (m, len(bloco))
            elif por_posicao[n][0] not in (m, None) and len(bloco) * 2 > por_posicao[n][1]:
                por_posicao[n] = (None, por_posicao[n][1])
    por_posicao = {n: m for n, (m, _) in por_posicao.items() if m}
    # números soltos (cabeçalho, datas) também acham "marca" embaixo; só vale a leitura por posição se ela
    # formar uma sequência e cobrir pelo menos o que a leitura do texto cobre
    if len(por_posicao) >= len(por_texto) and por_posicao and \
            len(set(por_posicao) & set(range(min(por_posicao), max(por_posicao) + 1))) >= 0.9 * len(por_posicao):
        return por_posicao
    return por_texto


def gabarito_de_respostas(resp):
    return {n: (GabaritoItem(None, status="anulada") if m == "X" else GabaritoItem(m)) for n, m in resp.items()}


class Cebraspe(BancaAdapter):
    id = "cebraspe"
    nome = "Cebraspe"
    versao_leitura = 1      # 1: gabarito comum publicado por nível (DEPEN 2020), definitivo com outro título (TC-DF 2024)

    def __init__(self):
        super().__init__()
        self._justificadas = {}         # url da prova -> {número: resposta} das justificativas impressas nela

    def _evento(self, cliente, slug):
        import json
        return json.loads(cliente.get(f"{API}/{slug}").content)

    def listar_concursos(self, cliente: Cliente):
        import json
        refs, vistos = [], set()
        for fase in FASES_LISTA:
            try:
                grupos = json.loads(cliente.get(f"{API}/tipo/concursos/fase/{fase}").content)
            except Exception:
                continue
            for g in grupos:
                for e in g.get("eventos") or []:
                    slug = e.get("eventoURL")
                    if not slug or slug in vistos:
                        continue
                    vistos.add(slug)
                    nome = e.get("eventoNomeAbreviado") or slug
                    if e.get("eventoAno") and not re.search(r"20\d{2}", nome):
                        nome = f"{nome} ({e['eventoAno']})"
                    refs.append(ConcursoRef(slug=slug, nome=nome, url=PAGINA.format(slug)))
        return refs

    def obter_concurso(self, cliente, slug):
        e = self._evento(cliente, slug)
        nome = e.get("eventoNomeAbreviado") or slug
        if e.get("eventoAno") and not re.search(r"20\d{2}", nome):
            nome = f"{nome} ({e['eventoAno']})"
        return ConcursoRef(slug=slug, nome=nome, url=PAGINA.format(slug),
                           nome_completo=(e.get("eventoNomeCompleto") or "").strip() or None)

    def listar_documentos(self, cliente, ref):
        return documentos_do_evento(self._evento(cliente, ref.slug))

    def montar_concurso(self, ref):
        c = super().montar_concurso(ref)
        m = re.search(r"(20\d{2})", ref.nome)
        if m:
            c.ano = int(m.group(1))
        return c

    def ler_caderno(self, doc, pdf, pasta_saida):
        _formato, lidas = ler_caderno_pdf(pdf)
        self._justificadas[doc.url] = {q["numero"]: q["resposta"] for q in lidas if q.get("resposta")}
        questoes = [QuestaoLida(numero=q["numero"], enunciado=q["enunciado"], alternativas=q["alternativas"],
                                texto_apoio=q["apoio"], disciplina_raw=q["disciplina"])
                    for q in lidas if q["enunciado"]]
        alertas = []
        nums = [q.numero for q in questoes]
        if nums and nums != list(range(nums[0], nums[0] + len(nums))):
            alertas.append("numeração dos itens com buracos: conferir a leitura")
        if not questoes:
            alertas.append("nenhum item reconhecido (PDF escaneado ou outro formato?)")
        return CadernoLido(questoes=questoes, data=doc.data, alertas=alertas,
                           texto_extra=any(q.get("resposta") for q in lidas))

    def estado_da_leitura(self, doc):
        return self._justificadas.get(doc.url)

    def receber_leitura(self, doc, estado):
        self._justificadas[doc.url] = estado or {}

    def ler_gabarito(self, doc, cargo, textos):
        v = self.vincular_gabarito(doc, cargo, textos)
        return v.respostas if v else {}

    def gabaritos_do_caderno(self, doc, gabaritos):
        """Só os gabaritos casados com a prova pela descrição; os definitivos num grupo, os preliminares em outro
        (cada grupo pode ter várias partes, lidas juntas)."""
        meus = [g for g in gabaritos if (doc.cargo, doc.capa) in getattr(g, "donos", ())]
        return [grupo for grupo in ([g for g in meus if g.tipo_doc == "gabarito_def"],
                                    [g for g in meus if g.tipo_doc == "gabarito_prelim"]) if grupo]

    def vincular_gabarito(self, doc, cargo, textos):
        """Respostas dos gabaritos casados com a prova pela descrição (ver documentos_do_evento), juntando as
        partes. A confiança é alta: o casamento é pela descrição publicada pela banca, não por semelhança."""
        respostas, rotulos = {}, []
        for g, caminho in textos:
            if (doc.cargo, doc.capa) not in getattr(g, "donos", ()):
                continue
            resp = ler_respostas_pdf(caminho)
            if sum(respostas.get(n, m) != m for n, m in resp.items()) > 1:
                return VinculoGabarito(None, rotulo=g.rotulo[:300], conflito=True, motivo="as partes do gabarito se contradizem")
            for n, m in resp.items():
                respostas.setdefault(n, m)
            if resp:
                rotulos.append(g.rotulo)
        if not respostas:
            return None
        # a prova com justificativas traz a própria resposta: o gabarito de outro caderno concordaria só por acaso
        proprias = self._justificadas.get(doc.url) or {}
        comuns = [n for n, r in proprias.items() if r != "X" and respostas.get(n, "X") != "X"]
        iguais = sum(respostas[n] == proprias[n] for n in comuns)
        if len(comuns) >= 8 and iguais < 0.8 * len(comuns):
            return VinculoGabarito(None, rotulo=" + ".join(rotulos)[:300], conflito=True,
                                   motivo=f"concorda com só {iguais} de {len(comuns)} justificativas da própria prova")
        return VinculoGabarito(gabarito_de_respostas(respostas), rotulo=" + ".join(rotulos)[:300], nota=1.0,
                               margem=1.0, confianca="alta", n_cargos=1)
