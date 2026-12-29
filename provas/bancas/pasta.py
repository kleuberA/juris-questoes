"""Importa de uma vez as provas que a pessoa baixou no navegador (comando `importar-pasta`).

    baixadas/FCC/TRT 2 - Analista 2024/   <- os PDFs do concurso, com o nome que vieram: cadernos e gabaritos

É o caminho das bancas que não aceitam robô. O programa abre cada PDF e descobre o que ele é (caderno, gabarito ou outra
coisa), acha a tabela de respostas de cada caderno e importa pelo mesmo caminho das outras fontes. O par caderno x
gabarito só vale com prova no próprio texto (código, cargo e versão): na dúvida o caderno fica de fora, com o motivo."""
import re
from collections import Counter
from datetime import date
from pathlib import Path

from ..core.instituicao import esfera_do_orgao, orgao_do_titulo
from ..core.leitor import _sem_acento, secoes_de_respostas
from ..core.models import Concurso, VinculoGabarito
from ..core.normalize import slug as fazer_slug
from ..core.pdf import texto_corrido
from .base import BancaAdapter, CadernoLido, ConcursoRef, Documento
from .local import NOMES, CopiaLocal, _url
from .oficiais import ler_prova

PASTA_BAIXADAS = "baixadas"
APELIDOS = {"instituto-aocp": "aocp", "fundacao-carlos-chagas": "fcc", "fundacao-vunesp": "vunesp", "cebraspe-cespe": "cebraspe",
            "cespe": "cebraspe", "fundacao-cesgranrio": "cesgranrio", "instituto-consulplan": "consulplan",
            "instituto-quadrix": "quadrix", "instituto-access": "access", "nosso-rumo": "nossorumo",
            "instituto-nosso-rumo": "nossorumo", "instituto-selecon": "selecon", "cev-uece": "funece"}
AUTOMATICAS = {"fgv", "oab"}        # têm coletor próprio e completo; à mão, só duplicaria
SO_A_MAO = ("FCC", "VUNESP", "Cesgranrio", "AOCP", "IBFC", "Consulplan", "IDECAN", "Quadrix", "IADES", "ACCESS", "IDCAP",
            "FUNDEP", "FUNDATEC", "IBAM", "SELECON", "ConsulPAM", "Nosso Rumo")
MINIMO = 10             # menos questões (ou respostas) que isso não é prova nem gabarito
CAPA = 1500             # o cargo está no começo da capa; depois vêm as instruções, com palavras de todo tipo
REGEX_VERSAO = re.compile(r"(?i)\b(?:tipo(?:\s+(?:de\s+)?(?:prova|gabarito|caderno))?|vers[aã]o|gabarito(?:\s+(?:definitivo|preliminar|oficial))?|gab|prova\s+tipo)"
                          r"\s*(?:n[ºo.]*)?\s*[:\-–]?\s*0*(\d)\b")
# "O número do gabarito deste caderno de prova é 1" no pé de toda página; "...direitog1.pdf"
REGEX_VERSAO_DO_CADERNO = re.compile(r"(?i)\bgabarito\s+deste\s+caderno(?:\s+de\s+prova)?\s+[ée]\s*:?\s*0*(\d)\b")
REGEX_VERSAO_NO_NOME = re.compile(r"(?i)(?:g|tipo|v)0?([1-9])$")
REGEX_CODIGO = re.compile(r"\b([A-Z]{1,3}\d{2,3})\b|(?i:\bc[óo]digo(?:\s+(?:do|da)\s+\w+)?)\s*[:\-–]?\s*(\d{1,4})\b")
REGEX_ANO = re.compile(r"\b(20[12]\d)\b")
# na capa, "chame o fiscal" não é o cargo de fiscal, e "Língua Portuguesa: 10 questões" não é o professor de português
REGEX_RUIDO_DA_CAPA = re.compile(r"(?im)\b(?:ao|aos|o|os|pelo|pelos|do|dos|com)\s+fisca(?:l|is)\b|^.*\d+\s+quest[õo]es.*$")
# "PARA O CARGO DE ...": vale mais que o resto da capa, que às vezes lista todos os cargos do concurso
REGEX_PARA_O_CARGO = re.compile(r"(?is)\bpara\s+[oa]s?\s+(?:cargo|emprego|fun[çc][ãa]o)\s+(?:p[úu]blic[oa]\s+)?d[eao]\s+(.{4,220}?)"
                                r"(?=\bc[óo]digo\b|\bdata\b|\bin[íi]cio\b|\bdura[çc][ãa]o\b|\bnome\b|\bedital\b|[_\d.;]|$)")
MESES = "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split()
REGEX_DATA = re.compile(r"(?i)\b(\d{1,2})\s*(?:[/.]\s*(\d{1,2})\s*[/.]|º?\s+de\s+(\w+)\s+de)\s*(20[12]\d)\b")
VAZIAS = set("""a o as os e de da do das dos em no na para por com ao gabarito gabaritos definitivo definitivos oficial
oficiais final preliminar preliminares pos recurso recursos prova provas objetiva objetivas caderno cadernos questao questoes
tipo versao cargo cargos opcao codigo resposta respostas concurso publico edital numero letra item itens alternativa
nivel pagina data aplicacao manha tarde branca branco azul amarela amarelo verde rosa cinza pdf anulada anuladas
conhecimentos gerais especificos basicos selecao tabela folha gab alterada alterado nula nulo codigos apos""".split())


def _id(texto):
    return fazer_slug(_sem_acento(texto), 80).lower().replace("_", "-")


def _palavras(texto):
    return {p for p in re.findall(r"[a-z]{2,}", _sem_acento(texto).lower().replace("_", " ")) if p not in VAZIAS}


def _codigos(texto):
    return {(a or b.lstrip("0")) for a, b in REGEX_CODIGO.findall(texto.replace("_", " "))}


def _versao(*textos):
    for t in textos:
        achadas = set(REGEX_VERSAO.findall((t or "").replace("_", " ")))
        if len(achadas) == 1:
            return achadas.pop()
    return None


def _data(capa, ano=None):
    """Dia da prova, pela capa: a data depois de "aplicação"; senão a única do ano da pasta que não é a do edital."""
    capa, soltas = (capa or "")[:CAPA], []
    for m in REGEX_DATA.finditer(capa):
        dia, mes, nome, a = m.groups()
        nome, antes = _sem_acento(nome or "").lower(), _sem_acento(capa[max(0, m.start() - 60):m.start()]).lower()
        if not mes and nome not in MESES:
            continue
        try:
            quando = date(int(a), int(mes) if mes else MESES.index(nome) + 1, int(dia))
        except ValueError:
            continue
        if re.search(r"aplica(?:cao|da)|realiza(?:cao|da)", antes[-40:]):
            return quando
        if not re.search(r"edital|\bdoe\b|\bdou\b|diario|\blei\b|decreto", antes) and ano in (None, quando.year):
            soltas.append(quando)
    return soltas[0] if len(set(soltas)) == 1 else None


def _titulo(pedaco):
    """As linhas acima de uma tabela que dizem de quem ela é, da mais próxima para cima. Param no texto corrido e no cabeçalho
    da página ("Dispõe sobre os gabaritos...", "ANEXO I DO COMUNICADO"), que não são o nome do cargo."""
    titulo = []
    for linha in reversed([" ".join(li.split()) for li in pedaco.splitlines()]):
        if not (_palavras(linha) or REGEX_CODIGO.search(linha) or REGEX_VERSAO.search(linha)):
            continue            # respostas da tabela anterior, "QUESTÃO  RESPOSTA"
        if len(titulo) == 5 or linha.endswith(".") or len(linha.split()) > 14 or re.match(r"(?i)p[áa]gina|anexo|comunicado|edital", linha):
            break
        titulo.append(linha)
    return titulo


class Tabela:
    def __init__(self, arquivo, titulo, respostas, preliminar):
        self.arquivo, self.linhas, self.respostas, self.preliminar = arquivo, titulo, respostas, preliminar
        self.titulo = " ".join(reversed(titulo))
        self.palavras, self.codigos, self.versao = _palavras(self.titulo), _codigos(self.titulo), _versao(*titulo)
        self.so_do_arquivo = False


def tabelas_do_gabarito(arquivo, texto):
    """As tabelas de respostas de um PDF, cada uma com o título dela."""
    situacao = _sem_acento(f"{Path(arquivo).stem} {texto[:3000]}").lower().replace("_", " ")
    definitivo = re.search(r"definitiv|pos.?recurso|apos (?:os |analise dos )?recursos|gabarito final", situacao)
    tabelas, fim = [], 0
    for pos, respostas in secoes_de_respostas(texto):
        titulo, fim = _titulo(texto[fim:pos]), pos
        if len(respostas) >= MINIMO:
            nova = Tabela(arquivo, titulo, respostas, not definitivo)
            if tabelas and not nova.palavras and not nova.codigos:      # "GABARITO 2" logo abaixo: é do mesmo cargo
                nova.palavras, nova.codigos, nova.linhas = tabelas[-1].palavras, tabelas[-1].codigos, titulo + tabelas[-1].linhas
            tabelas.append(nova)
    do_nome = Path(arquivo).stem
    if not any(t.palavras or t.codigos for t in tabelas):               # o cargo só está no nome do arquivo
        for t in tabelas:
            t.palavras, t.codigos, t.so_do_arquivo = _palavras(do_nome), _codigos(do_nome), True
            t.versao = t.versao or (_versao(do_nome) if len(tabelas) == 1 else None)
    return tabelas


class Caderno:
    def __init__(self, arquivo, questoes, capa, texto, ano=None):
        self.arquivo, self.questoes = arquivo, questoes
        nome, topo = Path(arquivo).stem, (capa or "")[:CAPA]
        no_nome = REGEX_VERSAO_NO_NOME.search(nome)
        self.versao = _versao(*map(" ".join, [[f"tipo {v}" for v in REGEX_VERSAO_DO_CADERNO.findall(texto)]]), topo, nome,
                              f"tipo {no_nome[1]}" if no_nome else "")
        self.codigos = _codigos(nome) | _codigos(topo)
        dito = REGEX_PARA_O_CARGO.search(topo)
        self.do_topo, self.do_nome = _palavras(dito[1] if dito else REGEX_RUIDO_DA_CAPA.sub(" ", topo)), _palavras(nome)
        self.palavras = self.do_topo | self.do_nome
        self.data = _data(capa, ano)
        limpo = re.sub(r"(?i)\b(?:prova|caderno|quest[õo]es|objetiva|tipo|vers[ãa]o|gabarito|gab|de)\b|\b\d\b", " ",
                       re.sub(r"[_\-.]+", " ", nome))
        limpo = " ".join(limpo.split())
        self.cargo = limpo if re.search(r"[^\W\d_]{4,}", limpo) else None


def escolher_tabela(caderno, tabelas, unico):
    """(Tabela, None) ou (None, motivo). `unico`: a pasta só tem um cargo, então a tabela não precisa dizer qual é."""
    n = max(q.numero for q in caderno.questoes)
    certas = [t for t in tabelas if len(t.respostas) == n and max(t.respostas) == n]
    if not certas:
        return None, f"nenhum gabarito com {n} respostas"
    if any(t.versao for t in certas):
        if caderno.versao:
            certas = [t for t in certas if t.versao == caderno.versao]
        elif len({t.versao for t in certas}) > 1:
            return None, "o gabarito tem várias versões e o caderno não diz a sua (ponha \"tipo 1\" no nome do arquivo)"
        if not certas:
            return None, f"não há gabarito da versão {caderno.versao}"
    pelo_codigo = [t for t in certas if t.codigos & caderno.codigos]
    if pelo_codigo:
        certas = pelo_codigo
    else:
        if caderno.codigos:
            certas = [t for t in certas if not t.codigos]
        # nos dois sentidos: o gabarito "analista" não é o da prova "analista contábil"
        pelo_nome = [t for t in certas if t.palavras and t.palavras <= caderno.palavras and caderno.do_nome <= t.palavras]
        if pelo_nome:
            mais = max(len(t.palavras) for t in pelo_nome)
            certas = [t for t in pelo_nome if len(t.palavras) == mais]
        elif not unico or len(tabelas) > 1 and any(t.palavras and not t.so_do_arquivo for t in certas):
            return None, "nenhum gabarito da pasta diz ser deste cargo (ponha o nome do cargo no nome dos dois arquivos)"
    distintas = []
    for t in sorted(certas, key=lambda t: t.preliminar):        # havendo o definitivo, o preliminar não conta
        if t.preliminar and distintas and not distintas[0].preliminar:
            break
        if all(t.respostas != d.respostas for d in distintas):
            distintas.append(t)
    if len(distintas) == 1:
        return distintas[0], None
    return None, (f"{len(distintas)} gabaritos diferentes servem para este caderno" if distintas else
                  "o código do gabarito não é o deste caderno")


class PastaDoConcurso(BancaAdapter):
    """Os PDFs de uma pasta = um concurso."""
    busca_por_ano = False

    def __init__(self, banca, pasta, rascunho):
        b = _id(banca)
        self.id = APELIDOS.get(b, b)
        self.nome = NOMES.get(self.id, banca)
        self.titulo = " ".join(Path(pasta).name.replace("_", " ").split())
        da_pasta = {int(a) for a in REGEX_ANO.findall(self.titulo)}
        self.ano = da_pasta.pop() if len(da_pasta) == 1 else None
        self.fora, self.pares, tabelas, cadernos = [], {}, [], []       # fora = [(arquivo, motivo)]
        for pdf in sorted(p for p in Path(pasta).rglob("*") if p.suffix.lower() == ".pdf"):
            try:
                texto = texto_corrido(pdf)
            except Exception as exc:        # um PDF estragado não impede os outros
                self.fora.append((pdf.name, f"não consegui abrir ({type(exc).__name__})"))
                continue
            achadas = tabelas_do_gabarito(pdf, texto)
            respostas, questoes = sum(len(t.respostas) for t in achadas), []
            if len(texto) >= 60 * respostas:        # não é só tabela: pode ser um caderno
                try:
                    questoes, _, capa = ler_prova(pdf, rascunho)
                except Exception:       # o leitor de provas tropeça em documento que não é prova
                    questoes = []
            boas = [q for q in questoes if len(q.alternativas) >= 4]
            if len(boas) >= max(MINIMO, 0.7 * max((q.numero for q in questoes), default=0)) and respostas < 2 * len(boas):
                cadernos.append(Caderno(pdf, questoes, capa, texto, self.ano))
            elif achadas:
                tabelas += achadas
            else:
                self.fora.append((pdf.name, "não é caderno de questões nem gabarito que eu saiba ler"))
        cargos = {c.cargo or "" for c in cadernos}
        # o que se repete nos nomes de todos os arquivos, ou está no nome da pasta, não diz o cargo
        comuns = set.intersection(*(c.do_nome for c in cadernos)) if len(cadernos) > 1 else set()
        escolhas = []
        for c in cadernos:
            # palavra colada ("pgedireitog") não se compara: fica a que também está na capa ou em algum título
            c.do_nome &= c.do_topo.union(*(t.palavras for t in tabelas))
            c.do_nome -= comuns | _palavras(self.titulo)
            tabela, motivo = escolher_tabela(c, tabelas, len(cadernos) == 1 or len(cargos) == 1 and "" not in cargos)
            escolhas.append((c, tabela, motivo))
        usos = Counter(id(t) for _, t, _ in escolhas if t)
        for c, tabela, motivo in escolhas:
            if tabela and usos[id(tabela)] == 1:
                self.pares[_url(c.arquivo)] = (c, tabela)
            else:
                self.fora.append((c.arquivo.name, motivo or "o mesmo gabarito serviria para mais de um caderno: não dá para saber de qual é"))
        anos = Counter(c.data.year for c, _ in self.pares.values() if c.data)
        self.ano = anos.most_common(1)[0][0] if anos else self.ano      # o ano em que a prova foi aplicada
        self.slug = f"{REGEX_ANO.sub(' ', self.titulo)} {self.ano}"
        self.slug = _id(self.slug)
        self.arquivos = {u: c.arquivo for u, (c, _) in self.pares.items()}
        self.arquivos.update({_url(t.arquivo): t.arquivo for _, t in self.pares.values()})

    def cliente(self):
        return CopiaLocal(self.arquivos)

    def listar_concursos(self, cliente):
        return [self.obter_concurso(cliente, self.slug)]

    def obter_concurso(self, cliente, slug):
        return ConcursoRef(self.slug, self.titulo, next(iter(self.arquivos)))

    def montar_concurso(self, ref):
        orgao = orgao_do_titulo(self.titulo)
        return Concurso(id=f"{self.id}:{ref.slug}", banca_id=self.id, slug=ref.slug, nome=self.titulo, url_pagina=ref.url,
                        orgao=orgao, esfera=esfera_do_orgao(orgao), ano=self.ano)

    def listar_documentos(self, cliente, ref):
        docs = [Documento("prova_objetiva", u, c.arquivo.stem, cargo=c.cargo or c.arquivo.stem, caderno_tipo=c.versao,
                          data=c.data) for u, (c, _) in self.pares.items()]
        for u, preliminar in {_url(t.arquivo): t.preliminar for _, t in self.pares.values()}.items():
            docs.append(Documento("gabarito_prelim" if preliminar else "gabarito_def", u, "Gabarito"))
        return docs

    def ler_caderno(self, doc, pdf, pasta_saida):
        questoes, alertas, doc.capa = ler_prova(pdf, pasta_saida)
        return CadernoLido(questoes, len(self.pares[doc.url][1].respostas), doc.data, None, alertas)

    def gabaritos_do_caderno(self, doc, gabaritos):
        alvo = _url(self.pares[doc.url][1].arquivo)
        return [[g] for g in gabaritos if g.url == alvo]

    def ler_gabarito(self, doc, cargo, textos):
        return self.pares[doc.url][1].respostas

    def vincular_gabarito(self, doc, cargo, textos):
        t = self.pares[doc.url][1]
        return VinculoGabarito(dict(t.respostas), rotulo=" ".join(t.titulo.split())[:200] or None, confianca="alta")


def preparar(raiz):
    """Cria a pasta com uma subpasta por banca que só entra à mão. True se criou agora."""
    if Path(raiz).exists():
        return False
    for banca in SO_A_MAO:
        (Path(raiz) / banca).mkdir(parents=True)
    return True


def _pdfs(pasta):
    return [p for p in Path(pasta).rglob("*") if p.suffix.lower() == ".pdf"]


def importar(raiz, db, data, politica, avisar=print, refazer=False):
    """Importa cada `raiz/<banca>/<concurso>/`. Pasta cujos PDFs já foram todos vistos é pulada. Devolve quantos cadernos."""
    import json
    import tempfile
    from ..pipeline import coletar
    visto_em = Path(data) / "pasta_vista.json"
    vistos = json.loads(visto_em.read_text(encoding="utf-8")) if visto_em.exists() else {}
    total, puladas = 0, 0
    for banca in sorted(p for p in Path(raiz).iterdir() if p.is_dir()):
        if soltos := [p.name for p in banca.iterdir() if p.suffix.lower() == ".pdf"]:
            avisar(f"[{banca.name}] {len(soltos)} PDF(s) fora de uma pasta de concurso: crie {banca.name}/Nome do concurso 2024/ "
                   "e ponha a prova e o gabarito lá dentro")
        if _id(banca.name) in AUTOMATICAS:
            avisar(f"[{banca.name}] pulada: o autopilot já baixa esta banca sozinho")
            continue
        for pasta in sorted(p for p in banca.iterdir() if p.is_dir()):
            chave, estado = f"{banca.name}/{pasta.name}", sorted(_url(p) for p in _pdfs(pasta))
            if not estado:
                continue
            if vistos.get(chave) == estado and not refazer:
                puladas += 1
                continue
            avisar(f"\n[{banca.name}] {pasta.name}")
            with tempfile.TemporaryDirectory() as rascunho:
                concurso = PastaDoConcurso(banca.name, pasta, rascunho)
            for arquivo, motivo in concurso.fora:
                avisar(f"  [fora   ] {arquivo}: {motivo}")
            if concurso.pares and not concurso.ano:
                avisar("  [fora   ] não sei o ano: ponha o ano no nome da pasta (ex.: \"TRT 2 - Analista 2024\")")
                continue
            if concurso.pares:
                res = coletar(concurso, concurso.slug, db, data, politica, concurso.cliente(), log=avisar)
                if any(t.preliminar for _, t in concurso.pares.values()):
                    avisar("  atenção: há gabarito que não se diz definitivo; entra como preliminar e não vai para o app. Se for o "
                           "final, ponha \"definitivo\" no nome do arquivo")
                total += sum(r.erro is None for r in res)
                if any(r.erro for r in res):
                    continue        # tenta de novo na próxima
            vistos[chave] = estado
    visto_em.write_text(json.dumps(vistos, ensure_ascii=False, indent=1), encoding="utf-8")
    if puladas:
        avisar(f"{puladas} pasta(s) sem PDF novo desde a última vez")
    return total
