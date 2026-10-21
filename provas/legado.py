"""Reaproveita os PDFs já baixados pelos scripts antigos (fgv_dados/, oab_dados/).

Não importa os JSONs antigos: eles perderam informação (a FGV só guardava questões de lei,
a OAB não tinha cargo/ano). Em vez disso, semeia o cache de PDFs do pipeline novo, e o
pipeline relê tudo com os adapters (sem baixar de novo o que já existe).
"""
import json
import shutil
from pathlib import Path

from .pipeline import destino_pdf


def _copiar(origem, url, pasta_pdfs):
    destino = destino_pdf(pasta_pdfs, url)
    if not origem.exists() or (destino.exists() and destino.stat().st_size):
        return False
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(origem, destino)
    return True


def semear_cache(raiz_projeto, data_dir):
    """Copia os PDFs antigos para data/raw/<banca>/<concurso>/pdfs/. Devolve
    [(banca, slug, n_pdfs_copiados)] dos concursos encontrados."""
    raiz, raw = Path(raiz_projeto), Path(data_dir) / "raw"
    achados = {}

    for links in sorted((raiz / "fgv_dados").glob("*_tipo_*_links.json")):
        slug = links.name.split("_tipo_")[0]
        meta = json.loads(links.read_text(encoding="utf-8"))
        pasta = links.with_name(links.name[: -len("_links.json")])
        pdfs = raw / "fgv" / slug / "pdfs"
        n = _copiar(pasta / "prova.pdf", meta["prova_objetiva"]["url_oficial"], pdfs)
        # quando o gabarito definitivo é um edital de resultado, o PDF antigo se chama edital.pdf
        for nome in ("gabarito.pdf", "edital.pdf"):
            if _copiar(pasta / nome, meta["gabarito_definitivo"]["url_oficial"], pdfs):
                n += 1
                break
        achados[("fgv", slug)] = achados.get(("fgv", slug), 0) + int(n)

    for indice in sorted((raiz / "oab_dados").glob("*/indice.json")):
        slug = indice.parent.name.split("_", 1)[0]
        pdfs = raw / "oab" / slug / "pdfs"
        n = 0
        for item in json.loads(indice.read_text(encoding="utf-8")):
            n += _copiar(indice.parent / "pdfs" / item["arquivo"], item["url"], pdfs)
        achados[("oab", slug)] = achados.get(("oab", slug), 0) + n

    return [(b, s, n) for (b, s), n in achados.items()]
