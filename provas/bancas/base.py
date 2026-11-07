"""Contrato comum das bancas: o pipeline só conhece estas classes."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ..core.http import Cliente
from ..core.models import CARGO_UNICO, Concurso, GabaritoItem, QuestaoLida, VinculoGabarito

TIPOS_DOC = {"edital", "prova_objetiva", "prova_outra", "gabarito_prelim", "gabarito_def", "outro"}


@dataclass
class ConcursoRef:
    slug: str
    nome: str
    url: str


@dataclass
class Documento:
    tipo_doc: str                    # um de TIPOS_DOC
    url: str
    rotulo: str                      # texto do link (auditoria)
    cargo: str | None = None         # preenchido quando a página separa por cargo
    nivel: str | None = None         # fundamental | medio | tecnico | superior
    caderno_tipo: str | None = None  # '1', '2', 'A'...
    fase: str = "objetiva"
    data: date | None = None
    aplicacao: str | None = None     # 'reaplicacao' quando a página separa uma 2ª aplicação da prova
    capa: str | None = None          # texto da capa do caderno, preenchido por ler_caderno (ajuda a achar o gabarito)


@dataclass
class CadernoLido:
    questoes: list[QuestaoLida]
    n_esperado: int | None = None
    data: date | None = None
    nivel: str | None = None
    alertas: list[str] = field(default_factory=list)   # problemas de leitura que o adapter já sabe


class BancaAdapter(ABC):
    id: str
    nome: str
    busca_por_ano = True             # participa de `buscar --ano` (todos os concursos aplicados no ano)

    @abstractmethod
    def listar_concursos(self, cliente: Cliente) -> list[ConcursoRef]: ...

    @abstractmethod
    def obter_concurso(self, cliente: Cliente, slug: str) -> ConcursoRef: ...

    @abstractmethod
    def listar_documentos(self, cliente: Cliente, ref: ConcursoRef) -> list[Documento]:
        """TODOS os documentos da página, classificados. Quem escolhe é o pipeline."""

    @abstractmethod
    def ler_caderno(self, doc: Documento, pdf: Path, pasta_saida: Path) -> CadernoLido:
        """Questões do caderno. Imagens (se houver) são gravadas em pasta_saida/imagens."""

    @abstractmethod
    def ler_gabarito(self, doc: Documento, cargo: str, textos: list[tuple[Documento, Path]]
                     ) -> dict[int, GabaritoItem]:
        """Gabarito do caderno `doc` a partir dos PDFs de gabarito (já em ordem de preferência)."""

    def vincular_gabarito(self, doc: Documento, cargo: str, textos: list[tuple[Documento, Path]]
                          ) -> VinculoGabarito | None:
        """Como ler_gabarito, mas dizendo qual seção foi usada e com que segurança. Bancas cujo gabarito
        não se divide por cargo (OAB) ficam com este padrão: confiança média, sem título."""
        respostas = self.ler_gabarito(doc, cargo, textos)
        return VinculoGabarito(respostas, confianca="media") if respostas else None

    def montar_concurso(self, ref: ConcursoRef) -> Concurso:
        return Concurso(id=f"{self.id}:{ref.slug}", banca_id=self.id, slug=ref.slug,
                        nome=ref.nome, url_pagina=ref.url)


def cargo_ou_unico(doc):
    return doc.cargo or CARGO_UNICO
