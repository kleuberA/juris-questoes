"""Extração de texto de PDFs: escolhe o leitor com menos lixo e repara palavras partidas."""
import functools
import os
import re

REGEX_ILEGIVEL = re.compile(r"[\x00-\x08\x0e-\x1f�]")


def por_arquivo(ler, guardar=64):
    """Guarda o resultado de `ler(caminho)` enquanto o arquivo for o mesmo. O PDF de gabarito de um concurso serve a todos os
    cargos e era relido por cada um: 80% do tempo do processo que grava o banco. Quem recebe não pode alterar o resultado."""
    @functools.lru_cache(maxsize=guardar)
    def guardado(caminho, _tamanho, _mudou_em):
        return ler(caminho)

    @functools.wraps(ler)
    def lido(caminho):
        s = os.stat(caminho)
        return guardado(str(caminho), s.st_size, s.st_mtime_ns)
    return lido


@por_arquivo
def texto_corrido(caminho):
    """O texto das páginas na ordem do PDF, sem escolha de leitor nem reparo: é o que as tabelas de gabarito pedem."""
    import pymupdf
    with pymupdf.open(caminho) as d:
        return "\n".join(p.get_text() for p in d)


def _vocabulario(textos, minimo=2):
    contagem = {}
    for t in textos:
        for w in re.findall(r"[A-Za-zÀ-ÿ]{4,}", t):
            contagem[w.lower()] = contagem.get(w.lower(), 0) + 1
    return {w for w, n in contagem.items() if n >= minimo}


@functools.lru_cache(maxsize=None)
def _frequencia(palavra):
    from wordfreq import zipf_frequency
    return zipf_frequency(palavra.lower(), "pt")


def _junta(a, b, vocab):
    """A junção de a+b se for, com boa confiança, a mesma palavra partida; senão None."""
    m = re.fullmatch(r"([^\W\d_]+)(\W*)", b)
    if m is None or not a.isalpha() or len(a) > 12 or not m.group(1)[0].islower():
        return None
    core, sufixo = m.groups()
    z_a, z_b = _frequencia(a), _frequencia(core)
    if len(a) > 1 and len(core) > 1 and min(z_a, z_b) >= 3.0:
        return None
    junta = (a + core).lower()
    if junta in vocab:
        return a + core + sufixo
    z_junta = _frequencia(junta)
    if z_junta < 2.5:
        return None
    if min(z_a, z_b) < 2.0 or z_junta >= max(z_a, z_b) - 1.5:
        return a + core + sufixo
    return None


LIGADURAS = ("ti", "tt", "ft", "fi", "fl", "ff", "tf", "ffi", "ffl")
REGEX_LIGADURA_PERDIDA = re.compile(r"\b[a-zà-ÿ]{2,}[V�][a-zà-ÿ]{2,}\b")


def reparar_ligaduras(texto):
    """Fontes com ligadura ("ti", "fi"...) sem mapeamento viram V ou U+FFFD no meio da palavra
    ("invesVgação"). Troca pela ligadura que forma palavra conhecida; sem certeza, deixa como está."""
    def conserta(m):
        w = m.group(0)
        for lig in LIGADURAS:
            cand = re.sub(r"[V�]", lig, w, count=1)
            if _frequencia(cand) >= 2.5:
                return cand
        return w
    return REGEX_LIGADURA_PERDIDA.sub(conserta, texto)


def ligaduras_perdidas(texto):
    """Quantas palavras seguem com a ligadura perdida. "idVenda" e "ofVirtual" são nomes de código, não defeito: o que
    vem a partir do V já é palavra."""
    return sum(1 for m in REGEX_LIGADURA_PERDIDA.finditer(texto)
               if not (i := m.group(0).find("V")) > 0 or _frequencia(m.group(0)[i:].lower()) < 3.0)


def reparar_palavras(texto, vocab):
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


def _fragmentos(texto, vocab):
    tokens = texto.split(" ")
    return sum(1 for a, b in zip(tokens, tokens[1:]) if _junta(a, b, vocab) is not None)


def _texto_pypdf(caminho):
    from pypdf import PdfReader
    return "\n".join((p.extract_text() or "") for p in PdfReader(str(caminho)).pages)


FAIXA_TOPO, FAIXA_BASE = 0.07, 0.88      # fração da altura da página onde moram cabeçalho e rodapé
ROTULO_DE_QUESTAO = re.compile(r"^(?:quest[ãa]o|q\.?)\s*#$")     # "Questão 12" no topo da coluna é conteúdo
FRACAO_REPETIDA = 0.6                     # presente em tantas páginas => elemento corrente, não conteúdo


def _assinatura(texto):
    """Forma de um bloco para comparar entre páginas: dígitos viram '#' ("Página 4" ~ "Página 5")."""
    return " ".join(re.sub(r"\d+", "#", texto).split()).lower()


def corpo_das_paginas(doc):
    """Retângulo do corpo de cada página, sem cabeçalho e rodapé correntes (None = página inteira).

    Técnica padrão de extração de PDF: o que se repete, na mesma faixa, na maior parte das páginas
    (número da página, "EXAME ... TIPO 2 - VERDE", "PROVA APLICADA EM ...") não é conteúdo. Detecta
    pela assinatura do bloco e recorta acima do rodapé e abaixo do cabeçalho. Um número solto que
    não se repete (número de questão) fica. Com poucas páginas não há repetição confiável: não recorta."""
    import pymupdf
    n = len(doc)
    blocos, paginas_com, deslocamentos = [], {}, {}
    for pg in doc:
        h = pg.rect.height
        lista = []
        for b in pg.get_text("blocks"):
            if b[6] != 0 or not b[4].strip():
                continue
            faixa = "topo" if b[3] <= FAIXA_TOPO * h else "base" if b[1] >= FAIXA_BASE * h else None
            if not faixa:
                continue
            lista.append((faixa, b))
            sig = _assinatura(b[4])
            if sig == "#":
                # número solto: página ou número de questão (que também fica no topo das colunas)? O da
                # página cresce 1 por página, então valor - índice é constante; o da questão não é.
                if len(b[4].split()) == 1:
                    deslocamentos.setdefault(faixa, {}).setdefault(int(b[4]) - pg.number, set()).add(pg.number)
            elif not ROTULO_DE_QUESTAO.match(sig) and len(re.sub(r"[^a-zà-ÿ]", "", sig)) >= 3:
                # "a#" (código da questão, ex.: A00130) repete em toda página mas NÃO é cabeçalho: cortar ali
                # levaria junto o número da questão que fica logo acima. Só vale texto com palavra de verdade.
                paginas_com.setdefault((faixa, sig), set()).add(pg.number)
        blocos.append(lista)
    if n < 4:
        return [None] * n
    minimo = max(3, FRACAO_REPETIDA * n)
    correntes = {k for k, paginas in paginas_com.items() if len(paginas) >= minimo}
    # (faixa, deslocamento) dos números de página: o deslocamento mais frequente, se cobre páginas suficientes
    numeracao = {}
    for faixa, por_desloc in deslocamentos.items():
        desloc, paginas = max(por_desloc.items(), key=lambda kv: len(kv[1]))
        if len(paginas) >= minimo:
            numeracao[faixa] = desloc

    def corrente(faixa, b):
        if _assinatura(b[4]) == "#":
            return faixa in numeracao and len(b[4].split()) == 1 and int(b[4]) - pg_atual == numeracao[faixa]
        return (faixa, _assinatura(b[4])) in correntes

    retangulos = []
    for pg, lista in zip(doc, blocos):
        pg_atual = pg.number
        topo = max((b[3] for f, b in lista if f == "topo" and corrente(f, b)), default=None)
        base = min((b[1] for f, b in lista if f == "base" and corrente(f, b)), default=None)
        if topo is None and base is None:
            retangulos.append(None)
            continue
        r = pg.rect
        retangulos.append(pymupdf.Rect(r.x0, topo if topo is not None else r.y0,
                                       r.x1, base if base is not None else r.y1))
    return retangulos


def _texto_pymupdf(caminho):
    """Flags padrão do PyMuPDF (mudá-las altera o vocabulário usado no reparo de palavras partidas e
    mexeu em ~140 espaços por exame). Os PDFs em que o recorte do mediabox descarta texto (OAB XV e
    XVI) não passam por aqui: o sinal de duplicidade os manda para o leitor posicional.
    Cabeçalho e rodapé correntes ficam de fora (ver corpo_das_paginas)."""
    import pymupdf
    from . import ocr
    with pymupdf.open(str(caminho)) as doc:
        corpos = corpo_das_paginas(doc)
        paginas, usar_ocr = [], None
        for p, c in zip(doc, corpos):
            texto = p.get_text(clip=c) if c is not None else p.get_text()
            if ocr.pagina_precisa_de_ocr(p, texto):
                usar_ocr = ocr.disponivel() if usar_ocr is None else usar_ocr
                if usar_ocr:      # camada de texto ilegível (fonte sem mapa) ou página escaneada: lê a imagem
                    texto = ocr.limpar_ocr(ocr.ocr_texto(p))
            paginas.append(texto)
        return "\n".join(paginas)


def _sem_duplicadas(palavras):
    """Alguns PDFs desenham o texto duas vezes, na mesma posição e às vezes segmentado de outro jeito
    ("Direito," + ","). Descarta a palavra que está quase toda dentro da caixa de outra já mantida."""
    mantidas, faixas = [], {}
    for w in sorted(palavras, key=lambda w: -((w[2] - w[0]) * (w[3] - w[1]))):   # maiores primeiro
        area = max((w[2] - w[0]) * (w[3] - w[1]), 1e-6)
        banda = int(w[1] // 6)
        dup = False
        for b in (banda - 1, banda, banda + 1):
            for v in faixas.get(b, ()):
                dx = min(w[2], v[2]) - max(w[0], v[0])
                dy = min(w[3], v[3]) - max(w[1], v[1])
                if dx > 0 and dy > 0 and dx * dy >= 0.5 * area:
                    dup = True
                    break
            if dup:
                break
        if not dup:
            mantidas.append(w)
            faixas.setdefault(banda, []).append(w)
    return mantidas


def _linhas(palavras):
    """Agrupa palavras (x0, y0, x1, y1, texto, ...) em linhas por posição vertical; cada linha
    sai ordenada da esquerda para a direita. Devolve uma lista de strings."""
    palavras = sorted(palavras, key=lambda w: (w[1] + w[3]) / 2)
    linhas, atual, cy = [], [], None
    for w in palavras:
        centro, altura = (w[1] + w[3]) / 2, max(w[3] - w[1], 1.0)
        if cy is not None and abs(centro - cy) > 0.5 * altura:
            linhas.append(atual)
            atual = []
        atual.append(w)
        cy = sum((p[1] + p[3]) / 2 for p in atual) / len(atual)
    if atual:
        linhas.append(atual)
    return [" ".join(p[4] for p in sorted(l, key=lambda w: w[0])) for l in linhas]


def _calha(palavras, largura):
    """x do vão entre duas colunas, ou None se a página é de coluna única."""
    if len(palavras) < 40:
        return None
    passo = 1
    ocupado = [0] * (int(largura // passo) + 2)
    for w in palavras:
        for i in range(int(w[0] // passo), int(w[2] // passo) + 1):
            ocupado[i] += 1
    tolerancia = max(1, int(0.005 * len(palavras)))   # um número de página solto não desfaz a calha
    ini, fim = int(0.35 * largura // passo), int(0.65 * largura // passo)
    melhor, i = None, ini
    while i <= fim:                       # maior faixa vazia na região central
        if ocupado[i] <= tolerancia:
            j = i
            while j <= fim and ocupado[j] <= tolerancia:
                j += 1
            if j - i >= 4 and (melhor is None or j - i > melhor[1] - melhor[0]):
                melhor = (i, j)
            i = j
        else:
            i += 1
    if melhor is None:
        return None
    x = (melhor[0] + melhor[1]) / 2 * passo
    esq = sum(1 for w in palavras if (w[0] + w[2]) / 2 < x)
    if min(esq, len(palavras) - esq) < 0.08 * len(palavras):
        return None
    return x


def _texto_posicional(caminho):
    """Texto pela posição das palavras, não pela ordem de desenho do PDF. Resolve PDFs em que a linha
    vem em pedaços fora de ordem (itálico, negrito) e provas em duas colunas. Cabeçalho e rodapé
    (faixas de 4,5% no topo e na base) saem antes e depois do corpo, sem se misturar às colunas."""
    import pymupdf
    flags = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_LIGATURES
    paginas = []
    with pymupdf.open(str(caminho)) as doc:
        for pg in doc:
            altura, largura = pg.rect.height, pg.rect.width
            palavras = _sem_duplicadas([w for w in pg.get_text("words", flags=flags) if w[4].strip()])
            topo = [w for w in palavras if (w[1] + w[3]) / 2 < 0.045 * altura]
            base = [w for w in palavras if (w[1] + w[3]) / 2 > 0.955 * altura]
            corpo = [w for w in palavras if w not in topo and w not in base]
            x = _calha(corpo, largura)
            colunas = [corpo] if x is None else [[w for w in corpo if (w[0] + w[2]) / 2 < x],
                                                 [w for w in corpo if (w[0] + w[2]) / 2 >= x]]
            partes = _linhas(topo) + [l for c in colunas for l in _linhas(c)] + _linhas(base)
            paginas.append("\n".join(partes))
    return "\n".join(paginas)


def cobertura(caminho, textos):
    """Fração das palavras (4+ letras) que o PDF tem, lidas por posição e sem duplicatas, que chegaram
    aos `textos` extraídos (enunciados + alternativas). A capa e as instruções ficam de fora das
    questões, então o normal é ~0,85-0,97; perto de 0,5 é leitura que perdeu metade do texto.
    Devolve None se o PDF não tem camada de texto (escaneado)."""
    from collections import Counter

    def palavras(t):
        return Counter(w.lower() for w in re.findall(r"[^\W\d_]{4,}", t))
    pdf = palavras(_texto_posicional(caminho))
    total = sum(pdf.values())
    if total < 50:
        return None
    lidas = palavras(" ".join(textos))
    return sum(min(n, lidas[w]) for w, n in pdf.items()) / total


def razao_de_duplicidade(caminho):
    """Palavras desenhadas / palavras distintas. ~1,0 em PDFs normais (<=1,07 nos 349 que medimos);
    ~1,8 nos que desenham o texto duas vezes (OAB XV e XVI), onde a ordem do fluxo é inútil."""
    import pymupdf
    flags = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_LIGATURES
    total = distintas = 0
    with pymupdf.open(str(caminho)) as doc:
        for pg in doc:
            ws = [w for w in pg.get_text("words", flags=flags) if w[4].strip()]
            total += len(ws)
            distintas += len(_sem_duplicadas(ws))
    return total / distintas if distintas else 1.0


LIMIAR_DUPLICIDADE = 1.3


def texto_do_pdf(caminho):
    """(texto, leitor). Fica com o leitor de menor custo (bytes ilegíveis + palavras
    partidas) e junta as palavras partidas."""
    candidatos = {}                      # ordem = preferência em caso de empate
    try:
        duplicado = razao_de_duplicidade(caminho) > LIMIAR_DUPLICIDADE
    except Exception:
        duplicado = False
    # O leitor posicional reconstrói o texto pela geometria: é o certo quando o PDF desenha tudo em
    # duplicidade, mas junta o número da questão com a linha ao lado em outros layouts (testado: ~20
    # exames da OAB). Por isso só entra, sozinho, quando o sinal de duplicidade aparece.
    leitores = ([("posicional", _texto_posicional)] if duplicado
                else [("pymupdf", _texto_pymupdf), ("pypdf", _texto_pypdf)])
    for nome, leitor in leitores:
        try:
            candidatos[nome] = leitor(caminho)
        except Exception:
            pass
    if duplicado and not candidatos:
        candidatos["pymupdf"] = _texto_pymupdf(caminho)
    if not candidatos:
        raise RuntimeError(f"nenhum leitor conseguiu abrir {caminho}")
    vocab = _vocabulario(candidatos.values())

    def custo(t):
        return len(REGEX_ILEGIVEL.findall(t)) + _fragmentos(t, vocab)

    leitor, texto = min(candidatos.items(), key=lambda kv: custo(kv[1]))
    return reparar_ligaduras(reparar_palavras(texto, vocab)), leitor
