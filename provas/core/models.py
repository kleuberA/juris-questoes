"""Modelos e vocabulários controlados compartilhados por todas as bancas."""
from dataclasses import dataclass, field
from datetime import date

FASES = {"objetiva", "discursiva", "pratica"}
NIVEIS = {"fundamental", "medio", "tecnico", "superior"}
ESFERAS = {"federal", "estadual", "municipal", "conselho", "nacional"}
GABARITO_STATUS = {"valido", "anulada", "alterada", "ausente"}
GABARITO_SITUACAO = {"preliminar", "definitivo"}
QA_STATUS = {"ok", "revisar", "falha"}
CARGO_UNICO = "Único"
OPCOES_CERTO_ERRADO = {"C": "Certo", "E": "Errado"}     # item Certo/Errado (Cebraspe): uma questão com duas opções


def alternativas_validas(alts):
    """Múltipla escolha com 4-5 alternativas, ou item Certo/Errado (C/E)."""
    letras = set(alts.keys()) if isinstance(alts, dict) else None
    if letras is None:
        return len(alts) in (2, 4, 5)
    return letras in ({*"ABCD"}, {*"ABCDE"}, set(OPCOES_CERTO_ERRADO))      # "B, C, D, E": a A sumiu na leitura


def letra_posicional(letra, letras):
    """Letra do gabarito na forma padrão do banco: a POSIÇÃO da alternativa no caderno (A, B, C...).
    `letras` são as chaves das alternativas lidas, ordenadas. No item Certo/Errado do Cebraspe as chaves são
    C/E (como no PDF); guardá-las assim confundiria 'E' (Errado) com a 5ª alternativa de uma múltipla escolha e
    quebraria tudo que faz `ord(letra) - 65`. Aqui C/E viram A/B (Certo=A, Errado=B)."""
    if not letra or letra not in letras:
        return letra
    return chr(65 + list(letras).index(letra))


def _checar(valor, permitidos, campo):
    if valor is not None and valor not in permitidos:
        raise ValueError(f"{campo}={valor!r} fora do vocabulário {sorted(permitidos)}")


@dataclass
class Concurso:
    id: str                      # 'fgv:cgmrj23'
    banca_id: str                # 'fgv'
    slug: str
    nome: str
    url_pagina: str
    orgao: str | None = None
    esfera: str | None = None
    ano: int | None = None
    url_edital: str | None = None

    def __post_init__(self):
        _checar(self.esfera, ESFERAS, "esfera")


@dataclass
class Caderno:
    concurso_id: str
    url_prova: str
    pdf_sha256: str
    cargo: str = CARGO_UNICO
    nivel: str | None = None
    fase: str = "objetiva"
    tipo: str | None = None
    data_aplicacao: date | None = None
    n_questoes_esperado: int | None = None
    url_gabarito: str | None = None
    gabarito_situacao: str | None = None
    extrator_versao: str = "0"
    gabarito_secao: str | None = None     # título da seção do gabarito usada ("Professor de Física – Tipo 1")
    gabarito_nota: float | None = None    # nota do vínculo seção x cargo (ver bancas/fgv.vincular_gabarito)
    gabarito_vinculo: str | None = None   # alta | media | baixa; None = sem gabarito
    gabarito_urls: list = field(default_factory=list)     # todos os PDFs lidos (Cebraspe: básicos + específicos)
    gabarito_origem: str | None = None    # 'preliminar': a seção do definitivo foi achada pelas respostas do preliminar
    cargo_oficial: str | None = None      # nome do cargo como no gabarito, quando o vínculo é seguro
    capa: str | None = None               # topo da capa da prova (traz o cargo): auditoria do vínculo

    def __post_init__(self):
        _checar(self.fase, FASES, "fase")
        _checar(self.gabarito_vinculo, VINCULO_CONFIANCA, "gabarito_vinculo")
        _checar(self.nivel, NIVEIS, "nivel")
        _checar(self.gabarito_situacao, GABARITO_SITUACAO, "gabarito_situacao")


@dataclass
class QuestaoLida:
    """Uma questão como aparece num caderno (ainda com número e letras do caderno)."""
    numero: int
    enunciado: str
    alternativas: dict[str, str]
    texto_apoio: str | None = None
    imagens: list[str] = field(default_factory=list)
    imagens_sha: list[str] = field(default_factory=list)  # entra no hash da questão
    disciplina_raw: str | None = None
    juridica: bool | None = None
    misturada: bool = False         # dois jogos de alternativas lidos na mesma questão: o texto junta duas questões


@dataclass
class GabaritoItem:
    letra: str | None            # None quando anulada
    status: str = "valido"
    letra_preliminar: str | None = None

    def __post_init__(self):
        _checar(self.status, GABARITO_STATUS, "gabarito_status")


VINCULO_CONFIANCA = {"alta", "media", "baixa"}


@dataclass
class VinculoGabarito:
    """Qual seção de um PDF de gabarito é a deste caderno, e com que segurança.

    `respostas` None = a banca não achou seção segura (`motivo` diz por quê); `conflito` = a melhor
    seção é de outro cargo segundo a capa (nunca é usada)."""
    respostas: dict | None
    rotulo: str = ""             # título da seção no gabarito ("Professor de Física"): nome oficial do cargo
    nota: float | None = None    # 0..1 (1,5 = código do cargo igual)
    margem: float | None = None  # distância para a melhor seção com respostas diferentes (None: não há outra)
    confianca: str = "baixa"     # alta | media | baixa
    n_cargos: int = 1            # quantos cargos (títulos distintos) o gabarito tem para este tipo
    conflito: bool = False
    motivo: str = ""
    urls: list = field(default_factory=list)     # PDFs de onde as respostas saíram

    def __post_init__(self):
        _checar(self.confianca, VINCULO_CONFIANCA, "confianca")


@dataclass
class Relatorio:
    """Resultado da importação de um caderno (portões de qualidade)."""
    caderno_id: int
    lidas: int = 0
    novas: int = 0               # questões criadas
    reaproveitadas: int = 0      # já existiam (outro tipo/cargo/ano)
    fundidas: int = 0            # destas, quantas por quase-duplicata (não por hash exato)
    alertas: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)   # informativos, não rebaixam o status
    status: str = "ok"

    @property
    def ok(self):
        return self.status == "ok"
