"""Contrato comum das bancas: o pipeline só conhece estas classes."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ..core.http import Cliente
from ..core.instituicao import derivar
from ..core.models import CARGO_UNICO, Concurso, GabaritoItem, QuestaoLida, VinculoGabarito

TIPOS_DOC = {"edital", "prova_objetiva", "prova_outra", "gabarito_prelim", "gabarito_def", "comunicado", "outro"}


@dataclass
class ConcursoRef:
    slug: str
    nome: str
    url: str
    nome_completo: str | None = None     # nome oficial, quando a fonte informa (API do Cebraspe)
    ano: int | None = None               # o da prova, quando a fonte diz: vale mais do que o palpite pelo nome
    encerrado: bool = False              # não vai publicar mais nada: sem prova hoje, só volta a ser olhado em DIAS_FORA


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
    texto_extra: bool = False       # o PDF tem texto que não é questão (justificativas): não comparar a cobertura


class BancaAdapter(ABC):
    id: str
    nome: str
    busca_por_ano = True             # participa de `buscar --ano` (todos os concursos aplicados no ano)
    versao_leitura = 0               # sobe quando só o leitor desta banca melhora: o que está pendente dela é relido uma vez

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

    def estado_da_leitura(self, doc):
        """O que `ler_caderno` guardou neste adapter e o gabarito vai precisar: a leitura pode rodar em outro processo
        (provas/adiantar.py), e `receber_leitura` entrega isto ao adapter do processo principal."""
        return None

    def receber_leitura(self, doc, estado):
        """Ver `estado_da_leitura`. Padrão: nada a guardar."""
        return None

    def gabaritos_do_caderno(self, doc: Documento, gabaritos: list[Documento]) -> list[list[Documento]]:
        """Quais PDFs de gabarito tentar para o caderno `doc`, em grupos lidos juntos (um gabarito dividido em
        partes, como "conhecimentos básicos" + "específicos" de um caderno único). Padrão: todos, um a um; o
        pipeline escolhe pela nota do vínculo. Bancas que sabem casar pela descrição restringem aqui."""
        return [[g] for g in gabaritos]

    def vincular_gabarito(self, doc: Documento, cargo: str, textos: list[tuple[Documento, Path]]
                          ) -> VinculoGabarito | None:
        """Como ler_gabarito, mas dizendo qual seção foi usada e com que segurança. Bancas cujo gabarito
        não se divide por cargo (OAB) ficam com este padrão: confiança média, sem título."""
        respostas = self.ler_gabarito(doc, cargo, textos)
        return VinculoGabarito(respostas, confianca="media") if respostas else None

    def secoes_de_gabarito(self, doc: Documento, textos) -> list:
        """[(título, respostas)] de todas as seções do tipo deste caderno, sem escolher: o pipeline reconhece no
        definitivo a seção que repete as respostas do preliminar. Vazio: a banca não usa isto."""
        return []

    def atos_posteriores(self, doc: Documento, docs: list[Documento], baixar) -> "AtosGabarito":
        """O que foi publicado FORA do PDF do gabarito e muda as respostas deste caderno (comunicado de anulação).
        `baixar(doc)` devolve o caminho do PDF. Padrão: a banca publica tudo no próprio gabarito."""
        return AtosGabarito()

    def montar_concurso(self, ref: ConcursoRef) -> Concurso:
        orgao, esfera = derivar(self.id, ref.slug, ref.nome, ref.nome_completo)
        return Concurso(id=f"{self.id}:{ref.slug}", banca_id=self.id, slug=ref.slug,
                        nome=ref.nome, url_pagina=ref.url, orgao=orgao, esfera=esfera)


@dataclass
class AtosGabarito:
    anuladas: set = field(default_factory=set)     # números NESTE caderno
    definitivo: bool = False       # um ato diz que os recursos já foram julgados: o preliminar virou definitivo
    alertas: list = field(default_factory=list)


def cargo_ou_unico(doc):
    return doc.cargo or CARGO_UNICO
