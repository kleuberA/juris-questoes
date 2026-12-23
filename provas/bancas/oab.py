"""Adapter OAB (Exame de Ordem Unificado, examedeordem.oab.org.br).

Prova única (sem cargos). Os quatro tipos de caderno têm as mesmas questões embaralhadas.
O leitor do PDF fica em `core/extrator_oab.py`.
"""
import re
from datetime import date, timedelta

from bs4 import BeautifulSoup

from ..core.models import GabaritoItem, QuestaoLida
from ..core.pdf import texto_do_pdf
from .base import AtosGabarito, BancaAdapter, CadernoLido, ConcursoRef, Documento

PAGINA = "https://examedeordem.oab.org.br/EditaisProvas?NumeroExame={}"
QUESTOES_POR_CADERNO = 80
TAMANHOS_VALIDOS = (80, 100)    # os exames de 2010 tinham 100 questões
REGEX_DATA = re.compile(r"(\d{2})/(\d{2})/(\d{4})")


def _texto(pdf):
    """Texto do PDF com espaço não separável (\xa0, comum nas provas de 2011-2012) virado espaço,
    senão 'Questão\xa01' e 'TIPO\xa001' não casam com as regex do parser."""
    texto, _ = texto_do_pdf(pdf)
    return texto.replace("\xa0", " ")


# "torna pública a anulação das questões de número 45, 60 e 62", "anulando as questões de números 20 e 34",
# "a anulação da Questão n. 01 (área de Ética) da prova objetiva"
REGEX_ANULACAO = re.compile(
    r"(?i)\banula(?:ção|cao|ções|ndo|r|das?)\s+(?:d?as?\s+)?quest(?:ão|ões)\s*(?:de\s+)?(?:n(?:úmeros?|umeros?|[.ºo°]+)*\s*)?"
    r"((?:\d{1,3})(?:\s*(?:,|e)\s*\d{1,3})*)")
REGEX_ANULA_SEM_NUMERO = re.compile(r"(?i)(?:tornam? pública a anulação|resolvem? anular|anulando) (?:d?as?) ?quest")
REGEX_LINHA_CORRESPONDENCIA = re.compile(r"\b(\d{3})\s+(\d{3})\s+(\d{3})\s+(\d{3})\b")
DIAS_DE_COMUNICADO = 75       # os recursos da 1ª fase saem em duas a seis semanas


def ler_comunicado(texto):
    """(anuladas no tipo 1, fala dos recursos da objetiva?, anula sem dizer o número?) de um comunicado da OAB."""
    texto = " ".join(texto.split())
    if not re.search(r"(?i)prova objetiva|caderno de (?:prova )?tipo 1", texto):
        return set(), False, False
    anuladas = set()
    for m in REGEX_ANULACAO.finditer(texto):
        # "anulação do item A da Questão 3 da prova prático-profissional" não casa; esta guarda é para "da questão 3 da prova prático"
        depois = texto[m.end():m.end() + 160]
        pratica = re.search(r"(?i)prátic|discursiv", depois)
        objetiva = re.search(r"(?i)objetiva|caderno", depois)
        if pratica and not (objetiva and objetiva.start() < pratica.start()):
            continue
        anuladas |= {int(n) for n in re.findall(r"\d+", m.group(1))}
    recursos = bool(re.search(r"(?i)após (?:a )?análise dos recursos", texto)
                    and (anuladas or re.search(r"(?i)não (?:foram realizadas|houve|existem)[\w ]*anulaç", texto)))
    return anuladas, recursos, bool(not anuladas and REGEX_ANULA_SEM_NUMERO.search(texto))


def tabela_de_correspondencia(texto):
    """{número no tipo 1: {"1": n, "2": n, "3": n, "4": n}} da tabela no fim do gabarito; {} se incompleta."""
    partes = re.split(r"(?i)TABELA\s+DE\s+CORRESPOND[ÊE]NCIA", texto, maxsplit=1)
    if len(partes) < 2:
        return {}
    linhas = {int(a): dict(zip("1234", map(int, (a, b, c, d))))
              for a, b, c, d in REGEX_LINHA_CORRESPONDENCIA.findall(partes[1])}
    completa = all(sorted(v[t] for v in linhas.values()) == list(range(1, len(linhas) + 1)) for t in "1234")
    return linhas if completa and len(linhas) >= 50 else {}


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
        from ..core import extrator_oab as extrator
        html = cliente.get(ref.url).text
        docs = []
        for url, rotulo in extrator.pdfs_da_pagina(html, ref.url).items():
            categoria, tipo = extrator.classificar(rotulo)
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
            elif re.search(r"(?i)\bcomunicado\b|retifica\w+ de gabarito", rotulo) and not re.search(r"(?i)gabaritos", rotulo):
                docs.append(Documento("comunicado", url, rotulo, data=data))
            elif categoria == "gabarito":
                prelim = re.search(r"(?i)preliminar", rotulo)
                docs.append(Documento("gabarito_prelim" if prelim else "gabarito_def",
                                      url, rotulo, data=data))
            else:
                docs.append(Documento("outro", url, rotulo, data=data))
        return separar_aplicacoes(docs)

    def ler_caderno(self, doc, pdf, pasta_saida):
        from ..core import extrator_oab as extrator
        texto = _texto(pdf)
        questoes = [QuestaoLida(q["numero"], q["enunciado"], q["alternativas"])
                    for q in extrator.parse_prova(texto)]
        meta = extrator.extrair_metadados(texto, doc.rotulo)
        data = date.fromisoformat(meta["data_aplicacao"]) if meta["data_aplicacao"] else doc.data
        n = len(questoes) if len(questoes) in TAMANHOS_VALIDOS else QUESTOES_POR_CADERNO
        return CadernoLido(questoes, n, data)

    def atos_posteriores(self, doc, docs, baixar):
        """A OAB anula questões por comunicado avulso e nem sempre republica o gabarito (XXIX a XXXVI): sem ler
        os comunicados, a questão anulada fica valendo. O número é o do tipo 1; a tabela do gabarito converte."""
        r = AtosGabarito()
        gabs = [d for d in docs if d.tipo_doc in ("gabarito_prelim", "gabarito_def") and d.aplicacao == doc.aplicacao]
        inicio = min((d.data for d in [doc, *gabs] if d.data), default=None)
        if inicio is None:
            return r
        no_tipo1, vagos = set(), []
        for d in sorted((d for d in docs if d.tipo_doc == "comunicado" and d.data
                         and inicio <= d.data <= inicio + timedelta(days=DIAS_DE_COMUNICADO)), key=lambda d: d.data):
            try:
                texto = _texto(baixar(d))
            except Exception as exc:
                r.alertas.append(f"gabarito: comunicado de {d.data:%d/%m/%Y} não pôde ser lido ({type(exc).__name__}): "
                                 "pode anular questão")
                continue
            anuladas, recursos, vago = ler_comunicado(texto)
            no_tipo1 |= anuladas
            r.definitivo |= recursos
            if vago:
                vagos.append(d.data)
            elif anuladas:
                vagos = [v for v in vagos if v > d.data]        # o comunicado seguinte disse o número
        r.alertas += [f"gabarito: o comunicado de {v:%d/%m/%Y} anula questão sem dizer o número" for v in vagos]
        if not no_tipo1 or doc.caderno_tipo in (None, "1"):
            r.anuladas = no_tipo1
            return r
        for g in gabs:
            tabela = tabela_de_correspondencia(_texto(baixar(g)))
            if all(n in tabela for n in no_tipo1):
                r.anuladas = {tabela[n][doc.caderno_tipo] for n in no_tipo1}
                return r
        r.alertas.append(f"gabarito: questões {sorted(no_tipo1)} do tipo 1 foram anuladas e não há tabela para achá-las "
                         f"no tipo {doc.caderno_tipo}")
        return r

    def ler_gabarito(self, doc, cargo, textos):
        from ..core import extrator_oab as extrator
        resposta = {}
        for _, pdf in textos:
            texto = _texto(pdf)
            por_tipo = extrator.parse_gabarito(texto)
            resposta.update(por_tipo.get(doc.caderno_tipo) or por_tipo.get("UNICO", {}))
        return {n: GabaritoItem(None, "anulada") if letra == "ANULADA" else GabaritoItem(letra)
                for n, letra in resposta.items()}
