"""Página do PDF onde está uma questão, para conferir a leitura sem baixar nada.

O visualizador pede `/api/localizar?cad=<caderno>&n=<número>` e recebe a página e o retângulo da
questão; depois `/api/pagina?cad=..&pg=..&hl=x0,y0,x1,y1` devolve a página em PNG com a questão
destacada, e `/api/pdf?cad=..` abre o PDF inteiro no leitor do navegador (sem download).
Os PDFs vêm do cache local da coleta (data/raw/<banca>/<concurso>/pdfs), não da internet.
"""
import re
from pathlib import Path

from .core.normalize import normalizar
from .pipeline import destino_pdf

PALAVRAS_BUSCA = 8      # primeiras palavras do enunciado procuradas no PDF
ESCALA = 1.6            # resolução da imagem da página


def pdf_local(con, caderno_id, data_dir="data", gabarito=False):
    """Caminho do PDF em cache do caderno (None se não estiver no disco); `gabarito` pede o PDF do gabarito."""
    r = con.execute("""SELECT k.url_prova, k.url_gabarito, c.banca_id, c.slug FROM caderno k
                       JOIN concurso c ON c.id = k.concurso_id WHERE k.id = ?""", (caderno_id,)).fetchone()
    url = r and (r["url_gabarito"] if gabarito else r["url_prova"])
    if not url:
        return None
    caminho = destino_pdf(Path(data_dir) / "raw" / r["banca_id"] / r["slug"] / "pdfs", url)
    return caminho if caminho.exists() else None


def pagina_do_gabarito(doc, secao):
    """Página do PDF de gabarito onde começa a seção usada por este caderno (0 se não achar). O título da seção
    pode vir quebrado em linhas ou com o nome da prefeitura na frente: procura as últimas palavras dele."""
    palavras = normalizar(secao or "").split()
    for n in (len(palavras), 6, 4, 3):
        alvo = " ".join(palavras[-n:]) if n and len(palavras) >= 1 else ""
        if not alvo:
            continue
        for i, pagina in enumerate(doc):
            if alvo in normalizar(" ".join(pagina.get_text().split())):
                return i
    return 0


def _palavras(pagina):
    """[(x0, y0, x1, y1, texto_normalizado)] da página, na ordem de leitura do PDF."""
    saida = []
    for w in pagina.get_text("words"):
        t = normalizar(w[4])
        if t:
            saida.extend((w[0], w[1], w[2], w[3], p) for p in t.split())
    return saida


def _achar_sequencia(palavras, alvo):
    """Índice onde `alvo` (lista de palavras) começa em `palavras`, tolerando 1 palavra diferente."""
    n = len(alvo)
    for i in range(len(palavras) - n + 1):
        erros = sum(1 for k in range(n) if palavras[i + k][4] != alvo[k])
        if erros <= 1 and palavras[i][4] == alvo[0]:
            return i
    return None


def _inicio(doc, numero, enunciado):
    """(página, x, y) do início da questão: pelas primeiras palavras do enunciado; se o enunciado
    não ajuda (só imagem, muito curto), pelo número isolado no começo de uma linha."""
    alvo = normalizar(re.sub(r"\[\[IMG:[^\]]*\]\]", " ", enunciado or "")).split()[:PALAVRAS_BUSCA]
    paginas = [_palavras(p) for p in doc]
    if len(alvo) >= 3:
        for pg, palavras in enumerate(paginas):
            i = _achar_sequencia(palavras, alvo)
            if i is not None:
                return pg, palavras[i][0], palavras[i][1]
    rotulo = str(numero)
    for pg, palavras in enumerate(paginas):
        for k, w in enumerate(palavras):
            anterior = palavras[k - 1] if k else None
            if w[4] == rotulo and (anterior is None or anterior[1] < w[1] - 2):    # 1ª palavra da linha
                return pg, w[0], w[1]
    return None


def localizar(doc, numero, enunciado, enunciado_seguinte=None):
    """{'pagina', 'total', 'rect'}: a página (0-based) e o retângulo da questão, recortado na coluna
    (as provas da FGV são em 2 colunas) e até o começo da questão seguinte, se estiver logo abaixo."""
    total = len(doc)
    ini = _inicio(doc, numero, enunciado)
    if ini is None:
        return {"pagina": 0, "total": total, "rect": None}
    pg, x, y = ini
    pagina = doc[pg]
    larg, alt = pagina.rect.width, pagina.rect.height
    meio = larg / 2
    x0, x1 = (0, meio) if x < meio - 5 else (meio, larg)
    if x < larg * 0.2 and not any(w[0] > meio for w in _palavras(pagina)):
        x1 = larg                                   # página de uma coluna só
    y1 = alt - 30
    prox = _inicio(doc, numero + 1, enunciado_seguinte) if enunciado_seguinte else None
    if prox and prox[0] == pg and x0 <= prox[1] < x1 and prox[2] > y:
        y1 = prox[2] - 4
    return {"pagina": pg, "total": total, "rect": [round(x0 + 6, 1), round(y - 16, 1), round(x1 - 6, 1), round(y1, 1)]}


def png_da_pagina(doc, pg, destaque=None):
    """A página em PNG; `destaque` (x0, y0, x1, y1) ganha uma moldura (só na imagem, o PDF não muda)."""
    import pymupdf
    pagina = doc[max(0, min(pg, len(doc) - 1))]
    if destaque:
        pagina.draw_rect(pymupdf.Rect(*destaque), color=(0.95, 0.45, 0.0), width=2.2)
    return pagina.get_pixmap(matrix=pymupdf.Matrix(ESCALA, ESCALA)).tobytes("png")


def dados_da_questao(con, caderno_id, numero):
    """Enunciado desta questão e da seguinte no caderno (para achar o fim da questão)."""
    linhas = con.execute("""SELECT a.numero, q.enunciado FROM aplicacao a JOIN questao q ON q.id = a.questao_id
                            WHERE a.caderno_id = ? AND a.numero IN (?, ?)""", (caderno_id, numero, numero + 1))
    m = {r["numero"]: r["enunciado"] for r in linhas}
    return m.get(numero), m.get(numero + 1)
