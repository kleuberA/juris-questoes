"""Importa uma prova de QUALQUER banca a partir dos PDFs que a pessoa baixou (comando `importar-pdf`).

É o caminho para as bancas que não aceitam coleta automática (FCC, IBFC, Vunesp...): a pessoa baixa a prova e o gabarito
no navegador, e daqui em diante o tratamento é o mesmo das outras fontes."""
import hashlib
import shutil
from pathlib import Path

from ..core.instituicao import esfera_do_orgao, orgao_do_titulo
from ..core.models import Concurso
from ..core.normalize import slug as fazer_slug
from .base import BancaAdapter, CadernoLido, ConcursoRef, Documento
from .oficiais import ler_gabarito_pdf, ler_prova

NOMES = {"fcc": "FCC", "ibfc": "IBFC", "quadrix": "Quadrix", "consulplan": "Consulplan", "idecan": "Idecan",
         "ibade": "Ibade", "selecon": "Selecon", "fepese": "Fepese", "iades": "Iades", "vunesp": "Vunesp",
         "aocp": "Instituto AOCP", "fundatec": "Fundatec", "fgv": "FGV", "cebraspe": "Cebraspe", "ibgp": "IBGP",
         "cesgranrio": "Cesgranrio", "access": "Instituto ACCESS", "idcap": "IDCAP", "fundep": "FUNDEP", "ibam": "IBAM",
         "consulpam": "ConsulPAM", "funece": "FUNECE (CEV/UECE)", "nossorumo": "Instituto Nosso Rumo",
         "propria": "Banca própria do órgão"}


def _url(pdf):
    """Identidade do arquivo: o conteúdo. Importar o mesmo PDF de outra pasta atualiza, não duplica."""
    pdf = Path(pdf)
    sha = hashlib.sha256(pdf.read_bytes()).hexdigest()[:16]
    return f"arquivo:///{sha}/{fazer_slug(pdf.stem) or 'prova'}.pdf"


class CopiaLocal:
    """Faz as vezes do `Cliente` do pipeline, copiando os arquivos em vez de baixar."""

    def __init__(self, arquivos):
        self.arquivos = arquivos

    def baixar_pdf(self, url, destino, usar_arquivo=True):
        from ..core.http import sha256_arquivo
        origem = Path(self.arquivos[url])
        with origem.open("rb") as f:
            if f.read(4) != b"%PDF":
                raise RuntimeError(f"{origem} não é um PDF")
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origem, destino)
        return sha256_arquivo(destino)


class ProvaLocal(BancaAdapter):
    busca_por_ano = False

    def __init__(self, banca, prova, nome, ano, cargo, gabarito=None, preliminar=False, secao=(), tipo=None,
                 trecho=None, data=None, n=None, nome_banca=None):
        self.id = fazer_slug(banca)
        self.nome = nome_banca or NOMES.get(self.id, banca)
        self.titulo, self.ano, self.cargo, self.tipo, self.data, self.n = nome, ano, cargo, tipo, data, n
        self.preliminar, self.secao, self.trecho = preliminar, tuple(secao), trecho or {}
        self.slug = f"{fazer_slug(nome)[:60]}-{ano}"
        self.arquivos = {_url(prova): prova}
        self.url_prova = next(iter(self.arquivos))
        self.url_gabarito = _url(gabarito) if gabarito else None
        if gabarito:
            self.arquivos[self.url_gabarito] = gabarito

    def cliente(self):
        return CopiaLocal(self.arquivos)

    def listar_concursos(self, cliente):
        return [self.obter_concurso(cliente, self.slug)]

    def obter_concurso(self, cliente, slug):
        return ConcursoRef(self.slug, self.titulo, self.url_prova)

    def montar_concurso(self, ref):
        orgao = orgao_do_titulo(self.titulo)
        return Concurso(id=f"{self.id}:{ref.slug}", banca_id=self.id, slug=ref.slug, nome=self.titulo,
                        url_pagina=ref.url, orgao=orgao, esfera=esfera_do_orgao(orgao), ano=self.ano)

    def listar_documentos(self, cliente, ref):
        docs = [Documento("prova_objetiva", self.url_prova, self.titulo, cargo=self.cargo, caderno_tipo=self.tipo,
                          data=self.data)]
        if self.url_gabarito:
            docs.append(Documento("gabarito_prelim" if self.preliminar else "gabarito_def", self.url_gabarito,
                                  "Gabarito"))
        return docs

    def ler_caderno(self, doc, pdf, pasta_saida):
        questoes, alertas, doc.capa = ler_prova(pdf, pasta_saida, self.trecho)
        return CadernoLido(questoes, self.n, doc.data, None, alertas,
                           texto_extra=bool(self.trecho.get("apos")) or self.url_gabarito == self.url_prova)

    def ler_gabarito(self, doc, cargo, textos):
        return self.vincular_gabarito(doc, cargo, textos).respostas or {}

    def vincular_gabarito(self, doc, cargo, textos):
        return ler_gabarito_pdf(textos[0][1], self.secao, self.tipo, self.n)
