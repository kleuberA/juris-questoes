"""OCR só para a página cuja camada de texto não presta (sem mapa de fonte, ou imagem escaneada).

Alguns PDFs trazem páginas em que o texto é lixo ("|||\t|\t||"): a fonte não tem mapa para Unicode e nenhuma
biblioteca de PDF recupera as letras. A página INTEIRA vai para o Tesseract (idioma português); o resto do
caderno continua sendo lido pela camada de texto, que é mais fiel. Quem decide se uma página é ilegível é
`pagina_ilegivel`, por proporção de letras e de caracteres de controle, não por palavra-chave.

Tesseract (e não RapidOCR) porque o modelo do RapidOCR perde os espaços e os acentos do português (medido em
páginas da OAB: "Magdaéservidorapublica"). Sem Tesseract instalado, `disponivel()` é falso e a página fica
como veio, com o caderno marcado para revisão pelo portão de cobertura.
"""
import functools
import os
import re
import shutil

DPI = 220
IDIOMA = "por"
# o Tesseract abre vários fios por página e eles disputam o processador: com 1 fio cada página sai várias vezes mais rápida
os.environ.setdefault("OMP_THREAD_LIMIT", "1")
CAMINHOS = (r"C:\Program Files\Tesseract-OCR\tesseract.exe", r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe")
MIN_CARACTERES = 150          # página com menos texto que isso não é julgada pela proporção de letras
MAX_CARACTERES_POR_PALAVRA = 120      # abaixo de 1 palavra a cada 120 caracteres a camada de texto é lixo
REGEX_PREENCHIMENTO = re.compile(r"[\s\-_.=\u2013\u2014\u2026\u00b7]+")
MAX_ALNUM_DO_LIXO = 0.5
PALAVRA = re.compile(r"[^\W\d_]{3,}")
MAX_PROPORCAO_CONTROLE = 0.15
ESCANEADA_MAX_CARACTERES = 25  # quase sem texto + uma imagem que cobre a página = página escaneada
ESCANEADA_COBERTURA = 0.6


@functools.lru_cache(maxsize=1)
def executavel():
    """Caminho do Tesseract (PATH ou instalação padrão no Windows), ou None."""
    achado = shutil.which("tesseract")
    if achado:
        return achado
    return next((c for c in CAMINHOS if os.path.exists(c)), None)


def disponivel():
    if not executavel():
        return False
    try:
        import pytesseract  # noqa: F401
        from PIL import Image  # noqa: F401
    except ImportError:
        return False
    return True


def texto_ilegivel(texto):
    """A camada de texto da página é lixo? Página legível, mesmo a de cartão-resposta ou de rascunho, tem palavras
    de verdade (3+ letras seguidas); a de fonte sem mapa tem barras, tabs e símbolos e quase nenhuma (medido:
    0 palavras em 6.000 caracteres; as páginas legíveis mais pobres da base têm 1 palavra a cada ~30 caracteres).
    Proporção de letras NÃO serve: capas com números e linhas pontilhadas têm 25-30% e são legíveis."""
    texto = texto or ""
    if len(texto) < MIN_CARACTERES:
        return False
    controle = sum(1 for c in texto if ord(c) < 32 and c not in "\n\r\t ")
    if controle / len(texto) > MAX_PROPORCAO_CONTROLE:
        return True
    util = REGEX_PREENCHIMENTO.sub("", texto)       # linhas de pauta ("-----", ".....") não contam como texto
    if len(util) < MIN_CARACTERES or len(PALAVRA.findall(util)) >= len(util) / MAX_CARACTERES_POR_PALAVRA:
        return False
    # sem palavras mas com letras e números (gabarito, cartão-resposta, tabela) é legível; lixo é símbolo e pipe
    return sum(c.isalnum() for c in util) / len(util) < MAX_ALNUM_DO_LIXO


def pagina_escaneada(pagina, texto):
    """Quase sem texto e com uma imagem que cobre boa parte da página (digitalização)."""
    if len((texto or "").strip()) > ESCANEADA_MAX_CARACTERES:
        return False
    area = pagina.rect.width * pagina.rect.height
    for info in pagina.get_image_info():
        x0, y0, x1, y1 = info["bbox"]
        if area and (x1 - x0) * (y1 - y0) / area >= ESCANEADA_COBERTURA:
            return True
    return False


def pagina_precisa_de_ocr(pagina, texto):
    # `pagina_escaneada` NÃO entra aqui: medido nos 1.800+ PDFs da base, nenhum é digitalização, e a página que é
    # só uma figura (tabela periódica, mapa) parecia escaneada e o OCR enchia a última alternativa de lixo.
    return texto_ilegivel(texto)


def _imagem(pagina, recorte=None):
    from PIL import Image
    pix = pagina.get_pixmap(dpi=DPI, clip=recorte)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _configurar():
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = executavel()
    return pytesseract


def ocr_texto(pagina):
    """Texto da página lido por OCR, na ordem de leitura (o Tesseract separa as colunas: --psm 3)."""
    ocr = _configurar()
    return ocr.image_to_string(_imagem(pagina), lang=IDIOMA, config="--psm 3").strip("\n")


def ocr_blocos(pagina):
    """Blocos de OCR no mesmo formato de `page.get_text("blocks")`: (x0, y0, x1, y1, texto, n, 0), em pontos do PDF.
    Cada bloco do Tesseract (parágrafo/coluna) vira um bloco; usado pelo leitor de linhas da FGV, que ordena colunas
    pela posição."""
    ocr = _configurar()
    from pytesseract import Output
    dados = ocr.image_to_data(_imagem(pagina), lang=IDIOMA, config="--psm 3", output_type=Output.DICT)
    escala = 72.0 / DPI
    blocos = {}
    for i, palavra in enumerate(dados["text"]):
        if not palavra.strip() or float(dados["conf"][i]) < 0:
            continue
        chave = (dados["block_num"][i], dados["par_num"][i])
        x0, y0 = dados["left"][i], dados["top"][i]
        x1, y1 = x0 + dados["width"][i], y0 + dados["height"][i]
        b = blocos.setdefault(chave, {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "linhas": {}})
        b["x0"], b["y0"], b["x1"], b["y1"] = min(b["x0"], x0), min(b["y0"], y0), max(b["x1"], x1), max(b["y1"], y1)
        b["linhas"].setdefault(dados["line_num"][i], []).append(palavra)
    saida = []
    for n, (_, b) in enumerate(sorted(blocos.items())):
        texto = "\n".join(" ".join(p) for _, p in sorted(b["linhas"].items())) + "\n"
        saida.append((b["x0"] * escala, b["y0"] * escala, b["x1"] * escala, b["y1"] * escala, texto, n, 0))
    return saida


def ocr_linhas(pagina):
    """[(x0, y0, x1, y1, texto)] de cada linha lida por OCR, em pontos do PDF."""
    ocr = _configurar()
    from pytesseract import Output
    dados = ocr.image_to_data(_imagem(pagina), lang=IDIOMA, config="--psm 3", output_type=Output.DICT)
    escala, linhas = 72.0 / DPI, {}
    for i, palavra in enumerate(dados["text"]):
        if palavra.strip() and float(dados["conf"][i]) >= 0:
            x0, y0 = dados["left"][i], dados["top"][i]
            linhas.setdefault((dados["block_num"][i], dados["par_num"][i], dados["line_num"][i]), []).append(
                (x0, y0, x0 + dados["width"][i], y0 + dados["height"][i], palavra))
    return [(min(p[0] for p in l) * escala, min(p[1] for p in l) * escala, max(p[2] for p in l) * escala,
             max(p[3] for p in l) * escala, limpar_ocr(" ".join(p[4] for p in l))) for _, l in sorted(linhas.items())]


def limpar_ocr(texto):
    """Ruído do OCR que atrapalha o parser: parênteses de largura total ("A）") viram ASCII."""
    return texto.replace("\uff09", ")").replace("\uff08", "(")
