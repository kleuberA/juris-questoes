"""Limpeza de texto e identidade de conteúdo da questão."""
import hashlib
import re
import unicodedata

from .simbolos import decodificar

REGEX_LIXO = re.compile(r"[Ͱ-Ͽ\x00-\x08\x0e-\x1f]")
REGEX_IMG = re.compile(r"\[\[IMG:[^\]]+\]\]")
REGEX_MARCADOR = re.compile(r"^\s*\(?[A-E]\)\s*")


REGEX_GLIFO_PERDIDO = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffd]")


def glifos_perdidos(*textos):
    """Quantos caracteres de controle/U+FFFD o texto BRUTO tem. Em fórmulas, o PDF guarda as variáveis (x, y, f) numa
    fonte sem mapa para Unicode e a leitura devolve um byte de controle no lugar: `limpar` apaga esse byte e o
    enunciado fica "função ( , ) = 1 − −", sem sinal de que faltou algo. Contar antes de limpar é o aviso."""
    return sum(len(REGEX_GLIFO_PERDIDO.findall(t or "")) for t in textos)


def limpar(texto):
    """Troca símbolos de Symbol/Wingdings pelo Unicode, remove bytes de controle/lixo gráfico e colapsa espaços."""
    return " ".join(REGEX_LIXO.sub("", decodificar(texto or "")).split())


class _SemMarcas(dict):
    """Tabela para str.translate que apaga os caracteres que `apagar` aponta, decidindo cada um só na 1ª vez."""
    def __init__(self, apagar):
        super().__init__()
        self.apagar = apagar

    def __missing__(self, codigo):
        self[codigo] = v = None if self.apagar(chr(codigo)) else codigo
        return v


_COMBINANTES = _SemMarcas(unicodedata.combining)


def normalizar(texto):
    """Forma comparável: minúsculas, sem acento, sem marcador, sem pontuação."""
    texto = REGEX_IMG.sub(" ", texto or "")
    texto = REGEX_MARCADOR.sub("", texto)
    texto = unicodedata.normalize("NFD", texto.lower())
    texto = texto.translate(_COMBINANTES)
    return " ".join(re.sub(r"[^\w]+", " ", texto).split())


def hash_questao(enunciado, alternativas, texto_apoio=None, imagens_sha=()):
    """Identidade de conteúdo. As alternativas entram ordenadas pelo texto e sem
    a letra, para que embaralhar tipos/alternativas não mude o id. O conteúdo das
    figuras entra quando existe (enunciados do tipo "observe a figura" colidiriam)."""
    alts = sorted(normalizar(t) for t in alternativas.values())
    partes = [normalizar(enunciado), normalizar(texto_apoio), *alts]
    if imagens_sha:
        partes.append("img:" + ",".join(sorted(imagens_sha)))
    base = "\n".join(partes)
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]


def slug(texto, limite=60):
    return re.sub(r"[^\w]+", "_", texto).strip("_")[:limite]
