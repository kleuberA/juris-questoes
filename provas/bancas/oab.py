"""Adapter OAB (Exame de Ordem Unificado, examedeordem.oab.org.br).

Prova única (sem cargos). Os quatro tipos de caderno têm as mesmas questões embaralhadas.
O parser de PDF ainda é o de `scrape_oab.py` (importado sob demanda).
"""
import re
from datetime import date

from bs4 import BeautifulSoup

from ..core.models import GabaritoItem, QuestaoLida
from ..core.pdf import texto_do_pdf
from .base import BancaAdapter, CadernoLido, ConcursoRef, Documento

PAGINA = "https://examedeordem.oab.org.br/EditaisProvas?NumeroExame={}"
QUESTOES_POR_CADERNO = 80
TAMANHOS_VALIDOS = (80, 100)    # os exames de 2010 tinham 100 questões
REGEX_DATA = re.compile(r"(\d{2})/(\d{2})/(\d{4})")


def _texto(pdf):
    """Texto do PDF com espaço não separável (\xa0, comum nas provas de 2011-2012) virado espaço,
    senão 'Questão\xa01' e 'TIPO\xa001' não casam com as regex do parser."""
    texto, _ = texto_do_pdf(pdf)
    return texto.replace("\xa0", " ")


def separar_aplicacoes(docs):
    """Alguns exames têm uma reaplicação da prova objetiva, com cadernos e gabaritos próprios, listada
    junto da original. Sem separar, um caderno pode receber o gabarito da outra aplicação. A prova
    reaplicada traz "Reaplicação" no rótulo. O gabarito (que quase nunca diz isso) vai para a aplicação
    de data mais próxima da dele: a divulgação sai a poucos dias da prova, e as duas aplicações ficam
    semanas uma da outra. Só se aplica a exames com reaplicação explícita; os demais ficam sem marca.
    Qualquer engano aqui aparece na verificação cruzada entre os tipos de caderno."""
    objetivos = [d for d in docs if d.tipo_doc in ("prova_objetiva", "gabarito_prelim", "gabarito_def")
                 and d.fase == "objetiva"]
    provas = [d for d in objetivos if d.tipo_doc == "prova_objetiva"]
    reaplicadas = [d for d in provas if re.search(r"(?i)reaplica", d.rotulo)]
    if not reaplicadas:
        return docs
    datas_reaplicadas = {d.data for d in reaplicadas if d.data}
    datas_provas = {d.data for d in provas if d.data}
    for d in reaplicadas:
        d.aplicacao = "reaplicacao"
    for d in objetivos:
        if d.tipo_doc == "prova_objetiva":
            continue
        if re.search(r"(?i)reaplica", d.rotulo):
            d.aplicacao = "reaplicacao"
        elif d.data and datas_provas:
            mais_proxima = min(datas_provas, key=lambda x: (abs((x - d.data).days), x in datas_reaplicadas))
            if mais_proxima in datas_reaplicadas:
                d.aplicacao = "reaplicacao"
    return docs


class Oab(BancaAdapter):
    id = "oab"
    nome = "OAB"
    busca_por_ano = False          # exame unificado: coleta-se por exame (coletar oab --concurso)

    def listar_concursos(self, cliente):
        html = cliente.get(PAGINA.format(0)).text
        select = BeautifulSoup(html, "html.parser").find("select", id="cmb-edital")
        if select is None:
            raise RuntimeError("Menu de exames (cmb-edital) não encontrado; o HTML do site mudou.")
        refs = []
        for op in select.find_all("option"):
            valor = (op.get("value") or "").strip()
            if valor.isdigit() and valor != "0":
                refs.append(ConcursoRef(valor, " ".join(op.get_text().split()), PAGINA.format(valor)))
        return refs

    def obter_concurso(self, cliente, slug):
        for ref in self.listar_concursos(cliente):
            if ref.slug == slug:
                return ref
        raise RuntimeError(f"Exame {slug} não está no menu da OAB.")

    def listar_documentos(self, cliente, ref):
        import scrape_oab as legado
        html = cliente.get(ref.url).text
        docs = []
        for url, rotulo in legado.pdfs_da_pagina(html, ref.url).items():
            categoria, tipo = legado.classificar(rotulo)
            m = REGEX_DATA.search(rotulo)
            data = date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None
            if categoria == "prova_objetiva" and tipo is None and re.search(r"(?i)\(\s*Direito", rotulo):
                # "Caderno de Prova (Direito Civil)": prova da 2ª fase (peça/questões discursivas por área)
                docs.append(Documento("prova_outra", url, rotulo, fase="pratica", data=data))
            elif categoria == "prova_objetiva":
                docs.append(Documento("prova_objetiva", url, rotulo, caderno_tipo=tipo, data=data))
            elif categoria == "prova_pratica":
                docs.append(Documento("prova_outra", url, rotulo, caderno_tipo=tipo,
                                      fase="pratica", data=data))
            elif categoria == "gabarito":
                prelim = re.search(r"(?i)preliminar", rotulo)
                docs.append(Documento("gabarito_prelim" if prelim else "gabarito_def",
                                      url, rotulo, data=data))
            else:
                docs.append(Documento("outro", url, rotulo, data=data))
        return separar_aplicacoes(docs)

    def ler_caderno(self, doc, pdf, pasta_saida):
        import scrape_oab as legado
        texto = _texto(pdf)
        questoes = [QuestaoLida(q["numero"], q["enunciado"], q["alternativas"])
                    for q in legado.parse_prova(texto)]
        meta = legado.extrair_metadados(texto, doc.rotulo)
        data = date.fromisoformat(meta["data_aplicacao"]) if meta["data_aplicacao"] else doc.data
        n = len(questoes) if len(questoes) in TAMANHOS_VALIDOS else QUESTOES_POR_CADERNO
        return CadernoLido(questoes, n, data)

    def ler_gabarito(self, doc, cargo, textos):
        import scrape_oab as legado
        resposta = {}
        for _, pdf in textos:
            texto = _texto(pdf)
            por_tipo = legado.parse_gabarito(texto)
            resposta.update(por_tipo.get(doc.caderno_tipo) or por_tipo.get("UNICO", {}))
        return {n: GabaritoItem(None, "anulada") if letra == "ANULADA" else GabaritoItem(letra)
                for n, letra in resposta.items()}
