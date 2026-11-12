#!/usr/bin/env python3
"""
Coleta as questões objetivas e os gabaritos do Exame de Ordem (OAB).

Fonte: https://examedeordem.oab.org.br/EditaisProvas?NumeroExame=<ID>

Os quatro tipos de caderno (Tipo 1 a 4) têm as mesmas questões na ordem
embaralhada, e o gabarito de cada tipo corresponde à própria ordem. Por isso
o script baixa só um caderno por exame, e o gabarito desse tipo.

Uso:
    pip install -r requirements.txt
    python scrape_oab.py                       # todos os exames, tipo escolhido automaticamente
    python scrape_oab.py --exame 13415         # um exame (ID do menu)
    python scrape_oab.py --exame 13415 --tipo 2
"""
import argparse
import functools
import hashlib
import json
import re
import time
from pathlib import Path
from urllib import robotparser
from urllib.parse import unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader
from wordfreq import zipf_frequency

PAGINA_EDITAIS = "https://examedeordem.oab.org.br/EditaisProvas?NumeroExame={}"
USER_AGENT = "Mozilla/5.0 (pesquisa pessoal; coleta de provas e gabaritos)"
QUESTOES_POR_CADERNO = 80

# "TIPO 1", "Tipo 2 – VERDE", "Caderno de Prova – Tipo 3"
REGEX_TIPO = re.compile(r"(?i:tipo)[\s_\-–]*(\d+|[A-Z])\b")
REGEX_PROVA_NUM = re.compile(r"(?i:prova)\s+0*(\d{1,2})\b")  # "Caderno de Prova 01" (2011)

# Início de questão: linha só com o número ("1"), ou "QUESTÃO 01" no começo da linha.
REGEX_QUESTAO = re.compile(
    r"(?m)^[ \t]*(?:(?i:Q\s?U\s?E\s?S\s?T\s?[ÃA]\s?O)[ \t]*(\d{1,3})\b|(\d{1,3})[ \t]*[.\-–:)]?[ \t]*$)"
)
# Alternativa no começo da linha: "A) texto" ou "(A) texto"
# Marcador ilegível (ex.: "\x18)" no lugar de "D)") também conta; a letra vem pela ordem
REGEX_QUESTAO_EXPLICITA = re.compile(r"(?mi)^[ 	]*Q\s?U\s?E\s?S\s?T\s?[ÃA]\s?O[ 	]*\d{1,3}\b")
REGEX_ALTERNATIVA = re.compile(r"(?m)^[ \t]*\(?([A-E]|[\x00-\x1f]|[^\w\s(])\)[ \t]*")
REGEX_MARCADOR_DUPLO = re.compile(r"(?m)^([ \t]*)([A-E])\2\)\)")
# Lixo gráfico: letras gregas (números de página em fonte de símbolo) e bytes de controle
REGEX_LIXO = re.compile(r"[\u0370-\u03FF\x00-\x08\x0e-\x1f]")
REGEX_QUESTIONARIO = re.compile(r"(?i)question[\u00E1a]rio\s+de\s+percep[\u00E7c][\u00E3a]o")
# Bytes de controle que aparecem quando a fonte do PDF não tem mapeamento de texto
REGEX_CARACTERE_ILEGIVEL = re.compile(r"[\x00-\x08\x0e-\x1f]")
# Cabeçalhos e rodapés repetidos em todas as páginas do caderno
# Só linhas inteiras que são cabeçalho/rodapé. Antes apagava qualquer linha que citasse "Ordem dos
# Advogados do Brasil", o que removia alternativas reais (ex.: "a seccional da Ordem dos Advogados do Brasil...").
REGEX_CABECALHO = re.compile(
    r"(?im)^[^\n]{0,40}EXAME D[EO] ORDEM UNIFICADO[^\n]{0,60}\b(?:TIPO|PROVA|\d{4}\.\d)\b[^\n]*$"
    r"|^[ \t]*TIPO\b[^\n]{0,30}P[áa]gina[ \t]*\d+[ \t]*$"      # 2ª linha do rodapé: "Tipo Verde – Página 4"
    r"|^.*PROVA APLICADA EM.*$"
    r"|^[ \t]*(?:Conselho Federal da )?Ordem dos Advogados do Brasil[ \t]*$"
    r"|^[ \t]*(?:[IVXL]+|\d+[ºo]?)[ \t]+EXAME D[EO] ORDEM UNIFICADO[ \t]*$")
REGEX_INICIO_CADERNO = re.compile(r"(?i)EXAME DE ORDEM UNIFICADO\s*[–-]\s*TIPO\s*\d")

# Gabarito em linha: "1 C", "1 - C", "1. C" (formato alternativo)
REGEX_RESPOSTA = re.compile(r"(?<!\d)(\d{1,3})\s*[-–:.)]?\s+([A-E]|(?i:anulad[ao]))(?![^\W\d_])")
REGEX_LETRA_RESPOSTA = re.compile(r"(?:[A-E]|\*|(?i:ANULAD[AO]))")  # "*" = "Questão anulada"
# Seção de um tipo no gabarito: "PROVA 1", "PROVA TIPO 1" ou "TIPO 1"
REGEX_SECAO_GABARITO = re.compile(r"(?i)\b(?:prova\s+(?:tipo\s*)?|tipo\s*)(\d+)\b")
REGEX_LEGENDA_ANULADA = re.compile(r"(?i)\*\s*quest[ãa]o\s+anulada")
REGEX_TABELA_CORRESPONDENCIA = re.compile(r"(?i)TABELA\s+DE\s+CORRESPOND[ÊE]NCIA")

_robots = {}


def permitido(url):
    """Respeita robots.txt de cada host. Se o robots.txt não puder ser lido, segue."""
    raiz = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    if raiz not in _robots:
        rp = robotparser.RobotFileParser()
        rp.set_url(raiz + "/robots.txt")
        try:
            rp.read()
        except Exception:
            rp = None
        _robots[raiz] = rp
    rp = _robots[raiz]
    return rp is None or rp.can_fetch(USER_AGENT, url)


def get(session, url, delay):
    if not permitido(url):
        raise RuntimeError(f"robots.txt bloqueia {url}")
    time.sleep(delay)
    r = session.get(url, timeout=60)
    r.raise_for_status()
    return r


def hash_curto(texto):
    return hashlib.md5(texto.encode("utf-8")).hexdigest()[:8]


def slug(texto):
    return re.sub(r"[^\w]+", "_", texto).strip("_")[:60]


def nome_arquivo_pdf(url):
    nome = unquote(urlparse(url).path.rsplit("/", 1)[-1]) or "arquivo.pdf"
    nome = re.sub(r"[^\w.-]+", "_", nome)
    return f"{hash_curto(url)}_{nome}"


def listar_exames(session, delay):
    """Lê o <select id="cmb-edital"> e devolve [(ID, nome do exame), ...]."""
    html = get(session, PAGINA_EDITAIS.format(0), delay).text
    select = BeautifulSoup(html, "html.parser").find("select", id="cmb-edital")
    if select is None:
        raise RuntimeError("Menu de exames (cmb-edital) não encontrado; o HTML do site mudou.")
    exames = []
    for op in select.find_all("option"):
        valor = (op.get("value") or "").strip()
        if valor.isdigit() and valor != "0":
            exames.append((valor, " ".join(op.get_text().split())))
    return exames


def pdfs_da_pagina(html, url):
    """Retorna {url_do_pdf: texto_do_link} para todos os links .pdf da página."""
    soup = BeautifulSoup(html, "html.parser")
    pdfs = {}
    for a in soup.find_all("a", href=True):
        link = urljoin(url, a["href"]).split("#")[0]
        if urlparse(link).path.lower().endswith(".pdf") and link not in pdfs:
            pdfs[link] = " ".join(a.get_text(" ", strip=True).split())
    return pdfs


def classificar(texto_link):
    """Retorna (categoria, tipo).

    categoria: prova_objetiva | gabarito | padrao_resposta | prova_pratica | outro
    tipo: '1', '2', ... para cadernos objetivos (None se não identificado)
    """
    if re.search(r"(?i)gabarito", texto_link):
        categoria = "gabarito"
    elif re.search(r"(?i)padr[ãa]o de respostas", texto_link):
        categoria = "padrao_resposta"
    elif re.search(r"(?i)caderno de prova\b", texto_link):  # singular: objetiva
        categoria = "prova_objetiva"
    elif re.search(r"(?i)caderno de provas\b", texto_link):  # plural: discursiva (2ª fase)
        categoria = "prova_pratica"
    else:
        categoria = "outro"

    m = REGEX_TIPO.search(texto_link) or REGEX_PROVA_NUM.search(texto_link)
    tipo = None
    if m:
        tipo = m.group(1).upper()
        if tipo.isdigit():
            tipo = str(int(tipo))
    return categoria, tipo


def _vocabulario(textos, minimo=2):
    """Palavras (4+ letras) que aparecem inteiras pelo menos `minimo` vezes nos textos."""
    contagem = {}
    for t in textos:
        for w in re.findall(r"[A-Za-zÀ-ÿ]{4,}", t):
            contagem[w.lower()] = contagem.get(w.lower(), 0) + 1
    return {w for w, n in contagem.items() if n >= minimo}


@functools.lru_cache(maxsize=None)
def _frequencia(palavra):
    """Frequência em português (escala zipf, 0 = não é palavra conhecida)."""
    return zipf_frequency(palavra.lower(), "pt")


def _junta(a, b, vocab):
    """Devolve a junção se for, com boa confiança, a mesma palavra partida; senão None.

    A pontuação colada no fim da segunda parte ("lientela,") é preservada.
    Duas palavras reais de mais de uma letra não são juntadas ("casa da").
    """
    m = re.fullmatch(r"([^\W\d_]+)(\W*)", b)
    if m is None or not a.isalpha() or len(a) > 12 or not m.group(1)[0].islower():
        return None
    core, sufixo = m.groups()
    z_a, z_b = _frequencia(a), _frequencia(core)
    if len(a) > 1 and len(core) > 1 and min(z_a, z_b) >= 3.0:
        return None
    junta = (a + core).lower()
    if junta in vocab:  # aparece inteira no próprio caderno
        return a + core + sufixo
    z_junta = _frequencia(junta)
    if z_junta < 2.5:
        return None
    if min(z_a, z_b) < 2.0 or z_junta >= max(z_a, z_b) - 1.5:
        return a + core + sufixo
    return None


def _reparar_palavras(texto, vocab):
    """Junta palavras partidas por espaço quando a junção é uma palavra real."""
    tokens = texto.split(" ")
    saida, i = [], 0
    while i < len(tokens):
        junta = _junta(tokens[i], tokens[i + 1], vocab) if i + 1 < len(tokens) else None
        if junta is not None:
            saida.append(junta)
            i += 2
        else:
            saida.append(tokens[i])
            i += 1
    return " ".join(saida)


def _pontuar_fragmentos(texto, vocab):
    """Quantos pares partidos ainda restam, medidos pela mesma regra de junção."""
    tokens = texto.split(" ")
    return sum(1 for a, b in zip(tokens, tokens[1:]) if _junta(a, b, vocab) is not None)


def _texto_pypdf(caminho):
    return "\n".join((p.extract_text() or "") for p in PdfReader(str(caminho)).pages)


def _texto_pymupdf(caminho):
    import pymupdf  # pip install pymupdf
    with pymupdf.open(str(caminho)) as doc:
        return "\n".join(p.get_text() for p in doc)


def texto_do_pdf(caminho):
    """Extrai o texto com pypdf e com PyMuPDF, fica com o que tem menos lixo
    (bytes ilegíveis e palavras partidas por espaço) e junta as palavras partidas."""
    candidatos = {"pypdf": _texto_pypdf(caminho)}
    try:
        candidatos["pymupdf"] = _texto_pymupdf(caminho)
    except Exception as e:
        print(f"      [aviso] PyMuPDF indisponível ({e}); usando só pypdf")
    vocab = _vocabulario(candidatos.values())

    def custo(t):
        return len(REGEX_CARACTERE_ILEGIVEL.findall(t)) + _pontuar_fragmentos(t, vocab)

    leitor, texto = min(candidatos.items(), key=lambda kv: custo(kv[1]))
    print(f"      leitor: {leitor} (custo {custo(texto)})")
    return _reparar_palavras(texto, vocab)


def baixar(session, url, destino, delay):
    if destino.exists() and destino.stat().st_size > 0:
        return True
    try:
        r = get(session, url, delay)
    except Exception as e:
        print(f"      [erro download] {url}: {e}")
        return False
    if not r.content.startswith(b"%PDF"):
        print(f"      [não é PDF] {url}")
        return False
    destino.write_bytes(r.content)
    return True


REGEX_RODAPE_NO_MEIO = re.compile(      # rodapé colado na linha do texto: "serviços.  TIPO 1 – BRANCA – Página 10"
    r"\s*[-]?\s*\bTIPO\s+\d+\s*[–-]\s*[A-ZÀ-Ú]+\s*[–-]\s*P[ÁáAa]GINA\s+\d+", re.I)
# "... interessados. 2": número da página. Só depois de palavra de 4+ letras: "art. 5" e "inc. 2" ficam
REGEX_PAGINA_NO_FIM = re.compile(r"(?<=[a-zà-úA-ZÀ-Ú]{4}[.!?;:])\s+\d{1,2}$")


def _limpa(texto):
    """Texto de uma questão ou alternativa sem o rodapé da página. O rodapé muda de tipo para tipo (cada
    caderno tem outra paginação): deixado no texto, a mesma questão vira duas e os tipos não se cruzam."""
    t = REGEX_RODAPE_NO_MEIO.sub(" ", REGEX_LIXO.sub("", texto))
    t = " ".join(t.replace("", " ").split())
    return REGEX_PAGINA_NO_FIM.sub("", t)


def parse_prova(texto):
    """Lista de questões: {numero, enunciado, alternativas{letra: texto}}.

    Só aceita um início de questão se o número for o próximo esperado (1, 2, 3...),
    o que evita cortar em números de página ou em "questão 3" citada no enunciado.
    """
    # a pesquisa de satisfação do fim (itens 1-10, "muito bom / bom / regular / ruim") não é prova: sem o corte,
    # as opções dela viravam as alternativas da última questão. A capa também cita o questionário ("Além deste
    # caderno... e o questionário de percepção"), então vale só a última menção, e na metade final do texto.
    m_fim = ([m for m in REGEX_QUESTIONARIO.finditer(texto) if m.start() > len(texto) / 2] or [None])[-1]
    if m_fim:
        texto = texto[:m_fim.start()]
    por_extenso = len(REGEX_QUESTAO_EXPLICITA.findall(texto)) >= 30   # misto (1as "Questão 01", resto só número): não vale
    m_inicio = None if por_extenso else REGEX_INICIO_CADERNO.search(texto)
    if m_inicio:  # descarta as instruções da capa, que vêm antes do caderno
        texto = texto[m_inicio.start():]   # (com "Questão N" por extenso, a sequência 1, 2, 3... já ignora a capa)
    texto = REGEX_CABECALHO.sub("", texto)
    texto = REGEX_MARCADOR_DUPLO.sub(r"\1\2)", texto)   # "DD)) texto" -> "D) texto" (glifo duplicado no PDF)

    achados = list(REGEX_QUESTAO.finditer(texto))
    if por_extenso:     # número solto é página/rodapé, não questão
        achados = [m for m in achados if m.group(1)]
    cortes, esperado = [], 1
    for m in achados:
        numero = int(m.group(1) or m.group(2))
        if numero == esperado:
            cortes.append((m, numero))
            esperado += 1

    questoes = []
    for i, (m, numero) in enumerate(cortes):
        fim = cortes[i + 1][0].start() if i + 1 < len(cortes) else len(texto)
        pedacos = REGEX_ALTERNATIVA.split(texto[m.end():fim])
        alternativas, esperada = {}, "A"
        for marcador, txt in zip(pedacos[1::2], pedacos[2::2]):
            letra = marcador if marcador in "ABCDE" else esperada
            alternativas[letra] = _limpa(txt)
            esperada = chr(ord(letra) + 1)
        questoes.append({
            "numero": numero,
            "enunciado": _limpa(pedacos[0]),
            "alternativas": alternativas,
        })
    return questoes


def _normaliza_letra(letra):
    return "ANULADA" if letra == "*" or letra.upper().startswith("ANULAD") else letra.upper()


def _extrai_respostas(texto):
    """Lê o gabarito de um tipo independentemente da disposição do texto extraído.

    Números e letras são pegos na ordem em que aparecem (linhas, colunas ou um por linha).
    Os números precisam sair em sequência 1, 2, 3... e as letras em mesma quantidade;
    só então associa. Caso contrário, tenta o formato "1 C" na mesma linha.
    """
    tokens = texto.split()
    numeros, esperado = [], 1
    for t in tokens:
        if t.isdigit() and int(t) == esperado:
            numeros.append(esperado)
            esperado += 1
    letras = [_normaliza_letra(t) for t in tokens if REGEX_LETRA_RESPOSTA.fullmatch(t)]
    if numeros and len(numeros) == len(letras):
        return dict(zip(numeros, letras))

    respostas = {}
    for num, letra in REGEX_RESPOSTA.findall(texto):
        respostas.setdefault(int(num), _normaliza_letra(letra))
    return respostas


# Gabarito só em tabela de correspondência: "nº-tipo1 nº-tipo2 nº-tipo3 nº-tipo4 LETRA". A OAB embaralha a ordem
# das questões entre os tipos, não a das alternativas (medido: a mesma letra em 936 de 936 questões), então a
# letra vale para o número da questão em cada um dos quatro tipos.
REGEX_LINHA_TABELA = re.compile(
    r"(?<!\d)(\d{1,3})\s+(\d{1,3})\s+(\d{1,3})\s+(\d{1,3})\s+([A-E]|\*|(?i:ANULAD[AO]))(?![^\W\d_])")


def _gabarito_em_tabela(texto):
    """{tipo: {número: letra}} dos quatro tipos, ou {} se o texto não é essa tabela."""
    por_tipo = {t: {} for t in "1234"}
    for *nums, letra in REGEX_LINHA_TABELA.findall(texto):
        for tipo, num in zip("1234", nums):
            por_tipo[tipo].setdefault(int(num), _normaliza_letra(letra))
    # cada tipo só vale se for uma sequência 1..N completa
    validos = {t: r for t, r in por_tipo.items()
               if r and sorted(r) == list(range(1, len(r) + 1)) and len(r) >= 50}
    return validos if "1" in validos else {}


def parse_gabarito(texto, tipo_padrao=None):
    """Retorna {tipo: {numero: letra}}, separando pelas seções 'TIPO N' do PDF."""
    # a tabela de correspondência entre tipos (fim do PDF) só tem números, não respostas
    em_tabela = _gabarito_em_tabela(texto)
    if em_tabela:           # o gabarito É a tabela: vale para os quatro tipos
        return em_tabela
    texto = REGEX_TABELA_CORRESPONDENCIA.split(texto)[0]
    texto = REGEX_LEGENDA_ANULADA.sub("", texto)
    secoes = REGEX_SECAO_GABARITO.split(texto)
    if len(secoes) == 1:
        return {tipo_padrao or "UNICO": _extrai_respostas(texto)}
    resultado = {}
    for tipo, corpo in zip(secoes[1::2], secoes[2::2]):
        resultado.setdefault(tipo.upper(), {}).update(_extrai_respostas(corpo))
    return resultado


REGEX_DATA_APLICACAO = re.compile(r"PROVA\s+APLICADA\s+EM\s*(\d{2}/\d{2}/\d{4})", re.IGNORECASE)
REGEX_DATA = re.compile(r"(\d{2})/(\d{2})/(\d{4})")


def extrair_metadados(texto_caderno, texto_link):
    """Data de aplicação, ano e fase do caderno.

    A data sai do texto do caderno ("PROVA APLICADA EM dd/mm/aaaa"); se não achar,
    usa a data que o link da OAB traz ("dd/mm/aaaa - Caderno de Prova...").
    """
    m = REGEX_DATA_APLICACAO.search(texto_caderno) or REGEX_DATA.search(texto_link)
    if not m:
        return {"data_aplicacao": None, "ano": None}
    if m.re is REGEX_DATA_APLICACAO:
        dia, mes, ano = m.group(1).split("/")
    else:
        dia, mes, ano = m.group(1), m.group(2), m.group(3)
    return {"data_aplicacao": f"{ano}-{mes}-{dia}", "ano": int(ano)}


def fase_da_categoria(categoria):
    return {"prova_objetiva": "1ª fase (objetiva)", "prova_pratica": "2ª fase (prático-profissional)"}.get(categoria)


def processar_exame(session, exame_id, nome, pasta_raiz, delay, tipo_pedido):
    pasta = pasta_raiz / f"{exame_id}_{slug(nome)}"
    for sub in ("pdfs", "textos"):
        (pasta / sub).mkdir(parents=True, exist_ok=True)

    url = PAGINA_EDITAIS.format(exame_id)
    html = get(session, url, delay).text
    (pasta / "pagina.txt").write_text(
        BeautifulSoup(html, "html.parser").get_text("\n", strip=True), encoding="utf-8"
    )

    cadernos, gabaritos_links = {}, []
    for link, texto_link in pdfs_da_pagina(html, url).items():
        categoria, tipo = classificar(texto_link)
        if categoria == "prova_objetiva" and tipo:
            cadernos.setdefault(tipo, (link, texto_link))
        elif categoria == "gabarito":
            gabaritos_links.append(link)
    print(f"\n== {nome} (NumeroExame={exame_id}): cadernos {sorted(cadernos, key=int)}, gabaritos {len(gabaritos_links)}")

    # Um caderno basta. Tenta o tipo pedido; senão, o primeiro que lê as 80 questões.
    ordem = [tipo_pedido] if tipo_pedido else sorted(cadernos, key=int)
    escolhido = None  # (tipo, texto, questões)
    for tipo in ordem:
        if tipo not in cadernos:
            print(f"      [aviso] caderno tipo {tipo} não encontrado")
            continue
        link_caderno, texto_caderno_link = cadernos[tipo]
        destino = pasta / "pdfs" / nome_arquivo_pdf(link_caderno)
        if not baixar(session, link_caderno, destino, delay):
            continue
        texto = texto_do_pdf(destino)
        (pasta / "textos" / f"{destino.stem}.txt").write_text(texto, encoding="utf-8")
        questoes_lidas = parse_prova(texto)
        print(f"      caderno tipo {tipo}: {len(questoes_lidas)} questões lidas")
        if escolhido is None or len(questoes_lidas) > len(escolhido[2]):
            escolhido = (tipo, texto, questoes_lidas, texto_caderno_link)
        if len(questoes_lidas) >= QUESTOES_POR_CADERNO:
            break
    if escolhido is None:
        print("      [falhou] nenhum caderno objetivo encontrado")
        return []
    tipo, texto_caderno, questoes_lidas, texto_link_escolhido = escolhido
    meta = extrair_metadados(texto_caderno, texto_link_escolhido)
    meta["fase"] = fase_da_categoria("prova_objetiva")

    gabarito = {}  # numero -> letra, só do tipo escolhido
    for link in gabaritos_links:
        destino = pasta / "pdfs" / nome_arquivo_pdf(link)
        if not baixar(session, link, destino, delay):
            continue
        texto = texto_do_pdf(destino)
        (pasta / "textos" / f"{destino.stem}.txt").write_text(texto, encoding="utf-8")
        por_tipo = parse_gabarito(texto)
        gabarito.update(por_tipo.get(tipo) or por_tipo.get("UNICO", {}))

    questoes = []
    for q in questoes_lidas:
        q.update({
            "exame_id": exame_id,
            "exame": nome,
            "tipo": tipo,
            "ano": meta["ano"],
            "data_aplicacao": meta["data_aplicacao"],
            "fase": meta["fase"],
            "resposta_correta": gabarito.get(q["numero"]),
        })
        questoes.append(q)

    (pasta / "gabarito.json").write_text(json.dumps(gabarito, ensure_ascii=False, indent=2), encoding="utf-8")
    (pasta / "questoes.json").write_text(json.dumps(questoes, ensure_ascii=False, indent=2), encoding="utf-8")

    sem = sum(1 for q in questoes if q["resposta_correta"] is None)
    print(f"      -> tipo {tipo}: {len(questoes)} questões, {sem} sem gabarito, {len(gabarito)} respostas no gabarito")
    if len(questoes) != QUESTOES_POR_CADERNO:
        print(f"      [atenção] esperado {QUESTOES_POR_CADERNO} questões")
    return questoes


def main():
    ap = argparse.ArgumentParser(description="Coleta questões e gabaritos do Exame de Ordem (OAB).")
    ap.add_argument("--exame", action="append", metavar="ID",
                    help="ID do NumeroExame (pode repetir). Padrão: todos os exames do menu.")
    ap.add_argument("--tipo", default=None, help="tipo do caderno (1 a 4). Padrão: o primeiro legível.")
    ap.add_argument("--out", default="oab_dados", help="pasta de saída")
    ap.add_argument("--delay", type=float, default=1.5, help="segundos entre requisições")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    exames = listar_exames(session, args.delay)
    print(f"Exames no menu: {len(exames)}")
    if args.exame:
        mapa = dict(exames)
        exames = [(i, mapa.get(i, f"exame {i}")) for i in args.exame]

    todas = []
    for exame_id, nome in exames:
        try:
            todas += processar_exame(session, exame_id, nome, out, args.delay, args.tipo)
        except Exception as e:
            print(f"      [falhou] {nome}: {e}")

    (out / "todas_questoes.json").write_text(json.dumps(todas, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nTotal: {len(todas)} questões. Saída em: {out.resolve()}")
    print("Confira os textos/ antes de usar: a separação de alternativas é heurística.")


if __name__ == "__main__":
    main()
