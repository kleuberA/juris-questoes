"""Limpeza de texto e identidade de conteúdo da questão."""
import hashlib
import re
import unicodedata

REGEX_LIXO = re.compile(r"[Ͱ-Ͽ\x00-\x08\x0e-\x1f]")
REGEX_IMG = re.compile(r"\[\[IMG:[^\]]+\]\]")
REGEX_MARCADOR = re.compile(r"^\s*\(?[A-E]\)\s*")


def limpar(texto):
    """Remove bytes de controle/lixo gráfico e colapsa espaços."""
    return " ".join(REGEX_LIXO.sub("", texto or "").split())


def normalizar(texto):
    """Forma comparável: minúsculas, sem acento, sem marcador, sem pontuação."""
    texto = REGEX_IMG.sub(" ", texto or "")
    texto = REGEX_MARCADOR.sub("", texto)
    texto = unicodedata.normalize("NFD", texto.lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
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
