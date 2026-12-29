"""Bancas cujas provas vêm do site do ÓRGÃO que fez o concurso, não do site da banca.

Vunesp, AOCP, Fundatec e FCC bloqueiam coleta automática nos próprios sites. O tribunal, o Ministério Público ou a
Defensoria, porém, publica a mesma prova e o mesmo gabarito em página aberta. Como cada órgão publica do seu jeito, não
há listagem para percorrer: `catalogo.json` diz onde está cada prova, qual trecho do PDF é o caderno e onde fica o
gabarito dele. Prova nova = uma entrada nova no catálogo (ver NOVA_FONTE.md); nenhum código muda.
"""
import functools
import hashlib
import json
import re
from datetime import date
from pathlib import Path

from ..core.leitor import juntar, ler_itens, ler_questoes, ler_respostas, linhas_do_pdf, paginas_sem_texto, recortar
from ..core.models import OPCOES_CERTO_ERRADO, Concurso, GabaritoItem, QuestaoLida, VinculoGabarito
from ..core.pdf import texto_corrido
from .base import BancaAdapter, CadernoLido, ConcursoRef, Documento

CATALOGO = Path(__file__).with_name("catalogo.json")
REGEX_IMG = re.compile(r"\[\[IMG:([^\]]+)\]\]")
REGEX_QUADRINHO = re.compile(r"^([a-eA-E])\s*\)?\s*\(\s*\)\s*(?=\S)")     # "a) ( ) O acórdão", "a ( ) O acórdão": é a alternativa "a)"
REGEX_NOTA_DE_RODAPE = re.compile(r"\n *\d (?=[^\n]*[a-zà-ú]{4})[^\n]*(?:\n[^\n]*[a-zà-ú]{3}[^\n]*)*"
                                  r"(?:\n[^\w\n]*(?=\n)|\n *COMISSÃO DE CONCURSO *(?=\n))*(?:\n *\d{1,3} *(?=\n\s*\n))?")
CERTO_ERRADO = "certo_errado"       # campo "formato" do catálogo


@functools.lru_cache(maxsize=1)
def catalogo():
    return json.loads(CATALOGO.read_text(encoding="utf-8"))


def ler_prova(pdf, pasta_saida, trecho=None, erratas=None, formato=None):
    """(questões, alertas, capa) de um caderno de qualquer banca, com as figuras gravadas em pasta_saida/imagens."""
    import pymupdf
    from ..core import extrator_fgv as extrator
    from ..core import ocr
    trecho, erratas = trecho or {}, erratas or {}
    questoes, alertas = [], []
    pasta_img = Path(pasta_saida) / "imagens"
    with pymupdf.open(str(pdf)) as d:
        if paginas_sem_texto(d):
            alertas.append("prova digitalizada, lida por OCR: conferir com o PDF" if ocr.disponivel() else
                           "prova digitalizada: instale o Tesseract (com o idioma português) para o sistema conseguir ler")
        linhas, figuras = linhas_do_pdf(d)
        linhas = recortar(linhas, trecho.get("apos"), trecho.get("ate"))
        if formato == CERTO_ERRADO:
            lidas = ler_itens(linhas)
        else:
            lidas = ler_questoes([REGEX_QUADRINHO.sub(r"\1) ", linha) for linha in linhas])
        for q in lidas:
            enunciado, apoio = juntar(q.enunciado), q.apoio
            alternativas = {a: juntar(v) for a, v in q.alternativas.items()}
            if formato == CERTO_ERRADO:
                alternativas = dict(OPCOES_CERTO_ERRADO)
            elif len(alternativas) == 5 and alternativas.get("E", "").lower().startswith("não respondida"):
                del alternativas["E"]       # MPT: a letra E é "deixei em branco", não uma resposta
            nomes = []
            for t in (apoio or "", enunciado, *alternativas.values()):
                nomes += [n for n in REGEX_IMG.findall(t) if n not in nomes]
            if nomes:
                extrator.salvar_imagens(d, figuras, nomes, pasta_img)
            shas = [hashlib.sha256((pasta_img / n).read_bytes()).hexdigest()[:16] for n in nomes]

            def limpo(t):
                return " ".join(REGEX_IMG.sub(" ", t).split())
            alternativas = {a: limpo(t) or f"[alternativa {a} apenas na imagem]" if REGEX_IMG.search(t) else t
                            for a, t in alternativas.items()}
            enunciado, apoio = limpo(enunciado), limpo(apoio) if apoio else None
            if str(q.numero) in erratas:        # texto corrigido pela própria banca depois da prova
                enunciado = erratas[str(q.numero)].get("enunciado", enunciado)
                alternativas = erratas[str(q.numero)].get("alternativas", alternativas)
            questoes.append(QuestaoLida(q.numero, enunciado, alternativas, apoio, nomes, shas, q.disciplina))
        capa = d[0].get_text() if not trecho.get("apos") else None
    return questoes, alertas, capa


def ler_gabarito_pdf(pdf, apos=None, tipo=None, n=None, anuladas=(), sem_resposta=(), formato=None):
    """VinculoGabarito do PDF de gabarito (que pode ser o próprio PDF da prova)."""
    texto = texto_corrido(pdf)
    if formato == CERTO_ERRADO:                 # "V" e "F" de verdadeiro/falso são o "C" e o "E" de certo/errado
        # ("V1" é o V com chamada de nota; a nota e o número da página, no meio da tabela, desalinhariam as respostas)
        texto = REGEX_NOTA_DE_RODAPE.sub("\n", texto)
        texto = re.sub(r"\b([VF])\d?\b", lambda m: "C" if m[1] == "V" else "E", texto)
    respostas, motivo = ler_respostas(texto, apos, tipo, n)
    if formato == CERTO_ERRADO and any(r.letra not in (None, *OPCOES_CERTO_ERRADO) for r in respostas.values()):
        respostas, motivo = {}, "a tabela achada não é de certo/errado"
    if not respostas:
        return VinculoGabarito(None, motivo=motivo)
    for numero in anuladas:                     # anulação publicada em documento à parte
        respostas[numero] = GabaritoItem(None, "anulada", respostas[numero].letra)
    for numero in sem_resposta:                 # recurso aceito, mas a banca não disse no que deu: melhor sem letra
        respostas.pop(numero, None)
    return VinculoGabarito(respostas, confianca="alta")


class Oficiais(BancaAdapter):
    """Uma banca lida do catálogo. As subclasses só dizem o id e o nome."""
    capa_longa = False      # capa e instruções tomam páginas inteiras: comparar o total de palavras do PDF não diz nada

    def _entradas(self):
        return [c for c in catalogo() if c["banca"] == self.id]

    def _entrada(self, slug):
        for c in self._entradas():
            if c["slug"] == slug:
                return c
        raise RuntimeError(f"Concurso '{slug}' não está no catálogo da banca '{self.id}'. "
                           f"Veja: python -m provas listar {self.id}")

    def _prova(self, doc):
        for c in self._entradas():
            for p in c["provas"]:
                if p["url"] == doc.url:
                    return p
        raise RuntimeError(f"{doc.url} não está no catálogo")

    def listar_concursos(self, cliente):
        return [ConcursoRef(c["slug"], c["nome"], c["pagina"]) for c in
                sorted(self._entradas(), key=lambda c: -c["ano"])]

    def obter_concurso(self, cliente, slug):
        c = self._entrada(slug)
        return ConcursoRef(c["slug"], c["nome"], c["pagina"])

    def montar_concurso(self, ref):
        c = self._entrada(ref.slug)
        return Concurso(id=f"{self.id}:{ref.slug}", banca_id=self.id, slug=ref.slug, nome=ref.nome,
                        url_pagina=ref.url, orgao=c["orgao"], esfera=c["esfera"], ano=c["ano"])

    def listar_documentos(self, cliente, ref):
        docs, vistos = [], set()
        for p in self._entrada(ref.slug)["provas"]:
            docs.append(Documento("prova_objetiva", p["url"], f"{ref.nome} - {p['cargo']}", cargo=p["cargo"],
                                  nivel=p.get("nivel", "superior"), caderno_tipo=p.get("tipo"),
                                  data=date.fromisoformat(p["data"]) if p.get("data") else None))
            g = p["gabarito"]
            if g["url"] not in vistos:
                vistos.add(g["url"])
                docs.append(Documento("gabarito_def" if g["situacao"] == "definitivo" else "gabarito_prelim",
                                      g["url"], f"Gabarito - {ref.nome}"))
        return docs

    def ler_caderno(self, doc, pdf, pasta_saida):
        p = self._prova(doc)
        questoes, alertas, doc.capa = ler_prova(pdf, pasta_saida, p.get("trecho"), p.get("erratas"), p.get("formato"))
        g = p["gabarito"]["url"].split("#")[0]
        # um PDF com várias provas (ou com o gabarito ou a discursiva junto) tem, é claro, mais texto do que as questões deste caderno
        reune = self.capa_longa or bool(p.get("trecho") or p.get("com_discursiva")) or g == p["url"].split("#")[0]
        return CadernoLido(questoes, p["n"], doc.data, doc.nivel, alertas, texto_extra=reune)

    def gabaritos_do_caderno(self, doc, gabaritos):
        alvo = self._prova(doc)["gabarito"]["url"]
        return [[g] for g in gabaritos if g.url == alvo]

    def ler_gabarito(self, doc, cargo, textos):
        v = self.vincular_gabarito(doc, cargo, textos)
        return v.respostas if v and v.respostas else {}

    def vincular_gabarito(self, doc, cargo, textos):
        p = self._prova(doc)
        g = p["gabarito"]
        return ler_gabarito_pdf(textos[0][1], g.get("apos"), g.get("tipo"), p["n"], g.get("anuladas", ()),
                                g.get("sem_resposta", ()), p.get("formato"))


class Vunesp(Oficiais):
    id = "vunesp"
    nome = "Vunesp"


class Fundatec(Oficiais):
    id = "fundatec"
    nome = "Fundatec"


class Ibgp(Oficiais):
    id = "ibgp"
    nome = "IBGP"


class Cesgranrio(Oficiais):
    id = "cesgranrio"
    nome = "Cesgranrio"


class Ibfc(Oficiais):
    id = "ibfc"
    nome = "IBFC"


class Consulplan(Oficiais):
    id = "consulplan"
    nome = "Instituto Consulplan"


class Fapec(Oficiais):
    id = "fapec"
    nome = "FAPEC"


class Funece(Oficiais):
    """A própria banca (CEV/UECE) publica caderno e gabarito em página aberta; o definitivo vem num comunicado, com a
    tabela de cada cargo e versão. Só o "Gabarito 1" entra: as outras versões são as mesmas questões embaralhadas."""
    id = "funece"
    nome = "FUNECE (CEV/UECE)"
    capa_longa = True


class Propria(Oficiais):
    """Provas elaboradas pela comissão do próprio órgão (vários concursos da magistratura e do Ministério Público)."""
    id = "propria"
    nome = "Banca própria do órgão"
