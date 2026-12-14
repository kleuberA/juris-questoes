#!/usr/bin/env python3
"""Extrai as questões de UMA prova objetiva da FGV, cruza com o gabarito e
identifica quais tratam de leis (qual lei, quais artigos, qual disciplina).

Entrada: fgv_dados/<concurso>_tipo_<N>_links.json (gerado por scrape_fgv.py)
         fgv_dados/<concurso>_tipo_<N>_respostas.json (opcional; se não existir,
         o gabarito é lido do PDF do gabarito definitivo)
Saída:   fgv_dados/<concurso>_tipo_<N>/questoes.json  (SÓ as questões de lei; as
         demais aparecem apenas em "descartadas", sem texto)
         fgv_dados/<concurso>_tipo_<N>/imagens/*.png  (figuras só das questões mantidas)

Imagens: cada questão lista as suas em "imagens"; no texto, o ponto da figura
é marcado com "[[IMG:arquivo]]".

Classificação (100% determinística, sem IA), em camadas de evidência:
  1. disciplina lida do cabeçalho da prova ("Língua Portuguesa", "Direito Penal"...)
  2. normas citadas no texto da própria questão (por número ou por nome/sigla)
  3. artigos, súmulas e expressões de lei ("nos termos da lei", "caput"...)
  4. vocabulário por área do direito (só decide quando 1 e 2 não decidem)

Uso:
    python scrape_fgv_questoes.py
    python scrape_fgv_questoes.py --concurso pmespcabo22 --tipo 1
"""
import argparse
import json
import re
import shutil
import sys
import time
import unicodedata
from collections import Counter
from pathlib import Path

import pymupdf

from provas.core import ocr
import requests

USER_AGENT = "Mozilla/5.0 (pesquisa pessoal; localizador de provas FGV)"
# aceita anotação solta depois do número ("34 (reescrever opções)"), mas não o marcador "(A)"
REGEX_NUMERO = re.compile(r"^\s*(\d{1,3})\s*(?:\((?![A-Ea-e]\))[^)]{1,40}\))?\s*$")
REGEX_ALTERNATIVA = re.compile(r"^\s*\(([A-E])\)\s*(.*)$")
REGEX_LIXO = re.compile(r"[-̶\x00-\x08\x0e-\x1f]")
REGEX_RODAPE = re.compile(r"Tipo\s*\d*\s*\w*\s*\W+\s*P.gina\s*\d+")
REGEX_SECAO = re.compile(r"\s*Objetiva\s+P\d+")
# Depois da última questão objetiva vem a prova discursiva/redação, e a última alternativa engolia tudo
# ("Prova Discursiva", "Questões Discursivas (Geografia)", "QUESTÃO DISCURSIVA", "Questão 1" reiniciando)
REGEX_FIM_OBJETIVA = re.compile(
    r"(?i)^\s*(?:prova\s+(?:discursiva|pr[áa]tica|de\s+reda[çc][ãa]o)|quest(?:[õo]es|[ãa]o)\s+discursivas?"
    r"|discursivas?|reda[çc][ãa]o)\b|^\s*quest[ãa]o\s+0?1\s*$")
# Bloco de texto de inglês entre duas questões: "READ TEXT I AND ANSWER QUESTIONS 21 TO 30"
REGEX_LEIA_TEXTO = re.compile(r"(?i)^\s*read\s+text\b")
REGEX_IMG = re.compile(r"\[\[IMG:([^\]]+)\]\]")
# Cabeçalho/rodapé conhecidos (além da regra de margem)
CABECALHOS = ("tribunal de justi", "fgv conhecimento", "juiz substituto", "realiza")
TOPO_CABECALHO, BASE_RODAPE = 57, 790  # texto/imagem nessas margens é cabeçalho/rodapé

NUMEROS_POR_EXTENSO = {"uma": 1, "duas": 2, "dois": 2, "três": 3, "tres": 3, "quatro": 4,
                       "cinco": 5, "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10,
                       "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                       "nine": 9, "ten": 10}


# ------------------------------------------------------------- download -----
def baixar(url, destino):
    if destino.exists() and destino.stat().st_size:
        return
    time.sleep(1)
    r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=60)
    r.raise_for_status()
    if not r.content.startswith(b"%PDF"):
        raise RuntimeError(f"{url} não devolveu um PDF")
    destino.write_bytes(r.content)


# -------------------------------------------------------------- gabarito ----
def _sem_acento(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower())
                   if not unicodedata.combining(c))


def _ler_respostas(corpo):
    """Números (1, 2, 3...) e letras saem em ordem, em blocos; casa um com o outro."""
    tokens = corpo.split()
    numeros, esperado = [], 1
    for t in tokens:
        if t.isdigit() and int(t) == esperado:
            numeros.append(esperado)
            esperado += 1
    # "B**" = gabarito alterado; "*" sozinho = questão anulada; "(**)" é legenda
    letras = ["ANULADA" if t == "*" else t[0].upper()
              for t in tokens if re.fullmatch(r"[A-E]\*{0,2}|\*", t)]
    if numeros and len(numeros) == len(letras):
        return dict(zip(map(str, numeros), letras))
    return None


def gabarito_do_pdf(caminho, tipo, dica=""):
    """Gabarito do caderno `tipo`. Quando o PDF traz vários cargos com o mesmo tipo
    ("Contador – TIPO 1", "Técnico – TIPO 1"), escolhe o cargo cujo nome aparece
    na `dica` (nome do arquivo da prova)."""
    with pymupdf.open(str(caminho)) as doc:
        texto = "\n".join(p.get_text() for p in doc)
    marcas = list(re.finditer(r"(?i)\btipo\s*(\d+)\b", texto))
    dica = _sem_acento(dica)
    candidatos = []
    for k, m in enumerate(marcas):
        if m.group(1) != str(tipo):
            continue
        fim = marcas[k + 1].start() if k + 1 < len(marcas) else len(texto)
        respostas = _ler_respostas(texto[m.end():fim])
        if respostas:
            cabecalho = _sem_acento(texto[max(0, m.start() - 80):m.start()])
            pontos = sum(1 for w in re.findall(r"[a-z]{5,}", cabecalho) if w in dica)
            candidatos.append((pontos, -k, respostas))
    if not candidatos:
        raise RuntimeError(f"Gabarito do Tipo {tipo} não encontrado ou ilegível.")
    return max(candidatos, key=lambda c: c[:2])[2]


# ---------------------------------------------------------- leitura do PDF --
def _coluna(bloco_x0, bloco_x1, largura_pagina):
    largo = (bloco_x1 - bloco_x0) > 0.6 * largura_pagina
    return 1 if (bloco_x0 >= 0.45 * largura_pagina and not largo) else 0


def salvar_imagens(doc, figuras, nomes, pasta_imagens):
    """Grava só as figuras pedidas (as das questões que ficaram no resultado)."""
    for nome in nomes:
        pix = pymupdf.Pixmap(doc, figuras[nome])
        if pix.n - pix.alpha >= 4:
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        pasta_imagens.mkdir(parents=True, exist_ok=True)
        pix.save(str(pasta_imagens / nome))


def _blocos_da_pagina(pagina):
    """Blocos de texto da página, com a caixa corrigida onde o PDF a estraga: uma linha com matriz de texto
    fora do normal (caixa de 1500 pt de altura, ou fora da página) faz o bloco inteiro ir para o topo da coluna e a
    questão 11 aparecer antes da 9. Nesses blocos a caixa vira a união das linhas de tamanho normal."""
    blocos = [list(b) for b in pagina.get_text("blocks")]
    H, W = pagina.rect.height, pagina.rect.width
    if ocr.pagina_precisa_de_ocr(pagina, pagina.get_text()) and ocr.disponivel():
        # texto ilegível (fonte sem mapa) ou página escaneada: os blocos vêm do OCR; cabeçalho e figuras ficam
        return [b for b in ocr.ocr_blocos(pagina)] + [tuple(b) for b in blocos if b[6] == 1]
    ruins = [i for i, b in enumerate(blocos)
             if b[6] == 0 and (b[1] < -5 or b[3] > H + 5 or (b[3] - b[1]) > 0.6 * H or b[2] > W + 5)]
    if not ruins:
        return [tuple(b) for b in blocos]
    dicionario = pagina.get_text("dict")["blocks"]
    if len(dicionario) == len(blocos):
        for i in ruins:
            caixas = [l["bbox"] for l in dicionario[i].get("lines", ())
                      if 0 <= l["bbox"][1] and l["bbox"][3] <= H and (l["bbox"][3] - l["bbox"][1]) <= 40
                      and l["bbox"][2] <= W + 5]
            if caixas:
                blocos[i][0], blocos[i][1] = min(c[0] for c in caixas), min(c[1] for c in caixas)
                blocos[i][2], blocos[i][3] = max(c[2] for c in caixas), max(c[3] for c in caixas)
    return [tuple(b) for b in blocos]


def fluxo_de_linhas(doc):
    """(linhas, figuras): linhas na ordem de leitura (colunas esquerda→direita), com
    [[IMG:x]] onde cada figura aparece; figuras = {nome: xref}, ainda não gravadas."""
    linhas, figuras, comecou = [], {}, False  # a capa com instruções não tem figuras
    for pagina in doc:
        W = pagina.rect.width
        itens = []  # (coluna, y0, ordem, tipo, conteúdo)
        blocos = _blocos_da_pagina(pagina)
        faixas = []  # y onde começa um trecho de largura total (quebra as duas colunas)
        # número de questão (bloco estreito, às vezes na coluna da direita) logo antes de um enunciado de largura
        # total: fica na coluna do enunciado, senão o texto sai ANTES do número ("70" some e a questão é perdida)
        com_enunciado_largo = set()
        for ordem, (x0, y0, x1, y1, texto, _, tipo) in enumerate(blocos):
            if ordem and (x1 - x0) > 0.6 * W and tipo == 0:
                ant = blocos[ordem - 1]
                if ant[4].strip().isdigit() and 0 <= y0 - ant[1] < 30:
                    com_enunciado_largo.add(ordem - 1)
        for ordem, (x0, y0, x1, y1, texto, _, tipo) in enumerate(blocos):
            if tipo == 1 or y1 <= TOPO_CABECALHO or y0 >= BASE_RODAPE:
                continue
            itens.append((0 if ordem in com_enunciado_largo else _coluna(x0, x1, W), y0, ordem, "t", texto))
            if (x1 - x0) > 0.6 * W:
                ant = blocos[ordem - 1] if ordem else None
                # o número da questão vem num bloco estreito logo antes do enunciado largo
                numero_antes = (ant is not None and ant[4].strip().isdigit() and 0 <= y0 - ant[1] < 30)
                faixas.append(ant[1] if numero_antes else y0)
        if comecou or any(REGEX_ALTERNATIVA.match(l) for _, _, _, _, t in itens
                          for l in t.split("\n")):
            comecou = True
            marcadores_usados = set()
            for info in pagina.get_image_info(xrefs=True):
                x0, y0, x1, y1 = info["bbox"]
                if not info.get("xref") or y0 < TOPO_CABECALHO or y1 > BASE_RODAPE or (y1 - y0) < 8:
                    continue
                # figura de alternativa: fica centrada no marcador "(X)", então a borda de cima
                # está acima dele; ancora logo depois do marcador que cai na sua faixa vertical
                marcador = next((m for m in itens
                                 if m[3] == "t" and m[1] not in marcadores_usados
                                 and re.fullmatch(r"\s*\([A-E]\)\s*", m[4]) and y0 <= m[1] <= y1), None)
                # logotipos/códigos de barras são faixas largas e baixas, mas uma faixa larga ao
                # lado de um marcador (A)..(E) é alternativa (ex.: trecho de código em imagem)
                if marcador is None and (x1 - x0) > 4 * (y1 - y0):
                    continue
                nome = f"p{pagina.number + 1}_{int(y0)}_{int(x0)}_{info['xref']}.png"
                figuras[nome] = info["xref"]
                y_fig = y0
                if marcador is not None:
                    marcadores_usados.add(marcador[1])
                    y_fig = marcador[1] + 0.001
                itens.append((_coluna(x0, x1, W), y_fig, 10_000, "i", f"[[IMG:{nome}]]"))
        # só reordena em páginas de duas colunas; senão mantém a ordem do PDF
        duas = (sum(1 for it in itens if it[0] == 1 and it[3] == "t") >= 3
                and sum(1 for it in itens if it[0] == 0 and it[3] == "t") >= 3)
        if duas:
            # abaixo de um trecho largo as colunas recomeçam: ordena por (faixa, coluna, y)
            def faixa(it):
                return sum(1 for y in faixas if y <= it[1])
            itens.sort(key=lambda it: (faixa(it), it[0], it[1], it[2]))
        else:
            # texto em ordem do PDF; figuras entram pela posição vertical
            texto_ordem = [it for it in itens if it[3] == "t"]
            figs_pagina = [it for it in itens if it[3] == "i"]
            itens = texto_ordem
            for fig in figs_pagina:
                pos = sum(1 for it in texto_ordem if it[1] <= fig[1])
                itens.insert(pos, fig)
        for _, _, _, tipo, conteudo in itens:
            linhas += conteudo.split("\n") if tipo == "t" else [conteudo]
    return linhas, figuras


def limpar(texto):
    return " ".join(REGEX_RODAPE.sub("", REGEX_LIXO.sub("", texto)).split())


def eh_cabecalho(linha):
    s = linha.strip().casefold()
    return (
        any(s.startswith(c) for c in CABECALHOS)
        or re.fullmatch(r"tipo\s*\d*\s*[-–]?\s*\w*", s) is not None
        or re.fullmatch(r"tipo\s*\w+\s*[-–—]\s*p[áa]gina\s*\d+", s) is not None    # rodapé "TIPO 1 – PÁGINA 17"
        or not REGEX_LIXO.sub("", s).strip()
    )


# ------------------------------------------------------------ disciplinas ---
# (padrão do cabeçalho, é matéria jurídica?). O cabeçalho é a linha inteira.
DISCIPLINAS = [
    (r"l[íi]ngua portuguesa|portugu[êe]s|reda[çc][ãa]o|interpreta[çc][ãa]o de texto", False),
    (r"l[íi]ngua inglesa|ingl[êe]s|l[íi]ngua espanhola|espanhol", False),
    (r"matem[áa]tica(?: financeira)?|racioc[íi]nio l[óo]gico(?:[ -]matem[áa]tico)?|estat[íi]stica", False),
    (r"(?:no[çc][õo]es de )?inform[áa]tica|tecnologia da informa[çc][ãa]o|conhecimentos de inform[áa]tica", False),
    (r"atualidades|conhecimentos gerais|geografia(?: [\wçãáéíóú ]+)?|hist[óo]ria(?: [\wçãáéíóú ]+)?", False),
    (r"contabilidade(?: [\wçãáéíóú ]+)?|auditoria(?: [\wçãáéíóú ]+)?|economia|administra[çc][ãa]o(?: geral| financeira[\wçãáéíóú ]*)?|arquivologia|"
     r"gest[ãa]o [\wçãáéíóú ]+|finan[çc]as p[úu]blicas|inform[áa]tica", False),
    (r"f[íi]sica|qu[íi]mica|biologia|medicina[\wçãáéíóú ]*|enfermagem|engenharia[\wçãáéíóú ]*", False),
    # seção genérica: pode ou não ser jurídica; decide a evidência e o contexto
    (r"conhecimentos espec[íi]ficos|conhecimentos t[ée]cnicos|conhecimentos profissionais", None),
    (r"(?:no[çc][õo]es de )?direitos? [\wçãáéíóúâêô,\- ]+", True),
    (r"(?:no[çc][õo]es de )?legisla[çc][ãa]o[\wçãáéíóú ]*", True),
    (r"[ée]tica(?: [\wçãáéíóúâêô ]+)?|estatuto[\wçãáéíóú ]*|lei org[âa]nica[\wçãáéíóú ]*", True),
    (r"no[çc][õo]es de direito[\wçãáéíóú ]*|constitui[çc][ãa]o[\wçãáéíóú ]*", True),
]
LIGACOES = {"de", "do", "da", "dos", "das", "e", "em", "a", "o", "no", "na", "nos", "nas", "ao", "à", "para"}
DISCIPLINAS = [(re.compile(rf"(?i:{p})"), j) for p, j in DISCIPLINAS]


def cabecalho_de_disciplina(linha):
    """(nome, juridica) se a linha inteira for um cabeçalho de disciplina conhecido."""
    s = " ".join(REGEX_LIXO.sub("", linha).split()).strip(" :-–")
    if not 3 <= len(s) <= 70 or s[-1] in ".;,?" or REGEX_NUMERO.match(s):
        return None
    # cabeçalho é Título Capitalizado; trecho de frase quebrada em linha não é
    palavras = s.split()
    if not s[0].isupper() or any(not (p[0].isupper() or p.lower() in LIGACOES) for p in palavras):
        return None
    for regex, juridica in DISCIPLINAS:
        if regex.fullmatch(s):
            return s, juridica
    return None


# ------------------------------------------------------------ leis ----------
NORMAS_NOMEADAS = [
    ("Constituição Federal de 1988", "CF/88",
     r"Constitui[çc][ãa]o\s+(?:Federal|da\s+Rep[úu]blica)|\bCRFB\b|\bCF(?:/\s?88)?\b"),
    ("Código Civil", "Lei 10.406/2002", r"C[óo]digo\s+Civil|\bCC(?:/\s?0?2)?\b"),
    ("Código de Processo Civil", "Lei 13.105/2015",
     r"C[óo]digo\s+de\s+Processo\s+Civil|\bCPC\b"),
    ("Código Penal", "Decreto-Lei 2.848/1940", r"C[óo]digo\s+Penal(?!\s+Militar)|\bCP\b"),
    ("Código de Processo Penal", "Decreto-Lei 3.689/1941",
     r"C[óo]digo\s+de\s+Processo\s+Penal(?!\s+Militar)|\bCPP\b"),
    ("Código Penal Militar", "Decreto-Lei 1.001/1969", r"C[óo]digo\s+Penal\s+Militar|\bCPM\b"),
    ("Código de Processo Penal Militar", "Decreto-Lei 1.002/1969",
     r"C[óo]digo\s+de\s+Processo\s+Penal\s+Militar|\bCPPM\b"),
    ("Código de Defesa do Consumidor", "Lei 8.078/1990",
     r"C[óo]digo\s+de\s+Defesa\s+do\s+Consumidor|\bCDC\b"),
    ("Código de Trânsito Brasileiro", "Lei 9.503/1997",
     r"C[óo]digo\s+de\s+Tr[âa]nsito|\bCTB\b"),
    ("Consolidação das Leis do Trabalho", "Decreto-Lei 5.452/1943",
     r"Consolida[çc][ãa]o\s+das\s+Leis\s+do\s+Trabalho|\bCLT\b"),
    ("Código Tributário Nacional", "Lei 5.172/1966",
     r"C[óo]digo\s+Tribut[áa]rio\s+Nacional|\bCTN\b"),
    ("Estatuto da Criança e do Adolescente", "Lei 8.069/1990",
     r"Estatuto\s+da\s+Crian[çc]a\s+e\s+do\s+Adolescente|\bECA\b"),
    ("Estatuto da Advocacia e da OAB", "Lei 8.906/1994",
     r"Estatuto\s+da\s+Advocacia|Estatuto\s+da\s+OAB"),
    ("Estatuto do Desarmamento", "Lei 10.826/2003", r"Estatuto\s+do\s+Desarmamento"),
    ("Estatuto da Pessoa Idosa", "Lei 10.741/2003", r"Estatuto\s+(?:da\s+Pessoa\s+Idosa|do\s+Idoso)"),
    ("Estatuto da Pessoa com Deficiência", "Lei 13.146/2015",
     r"Estatuto\s+da\s+Pessoa\s+com\s+Defici[êe]ncia|Lei\s+Brasileira\s+de\s+Inclus[ãa]o|Lei\s+de\s+Inclus[ãa]o"),
    ("Estatuto dos Servidores Públicos Federais", "Lei 8.112/1990",
     r"Estatuto\s+dos\s+Servidores|Regime\s+Jur[íi]dico\s+[ÚúUu]nico"),
    ("LINDB", "Decreto-Lei 4.657/1942",
     r"Lei\s+de\s+Introdu[çc][ãa]o\s+[àa]s\s+Normas|\bLINDB\b"),
    ("Lei de Execução Penal", "Lei 7.210/1984", r"Lei\s+de\s+Execu[çc][ãa]o\s+Penal|\bLEP\b"),
    ("Lei de Improbidade Administrativa", "Lei 8.429/1992",
     r"Lei\s+de\s+Improbidade(?:\s+Administrativa)?"),
    ("Lei de Licitações e Contratos", "Lei 14.133/2021",
     r"Lei\s+de\s+Licita[çc][õo]es|Nova\s+Lei\s+de\s+Licita[çc][õo]es"),
    ("Lei de Responsabilidade Fiscal", "LC 101/2000", r"Lei\s+de\s+Responsabilidade\s+Fiscal|\bLRF\b"),
    ("Lei de Acesso à Informação", "Lei 12.527/2011", r"Lei\s+de\s+Acesso\s+[àa]\s+Informa[çc][ãa]o|\bLAI\b"),
    ("Lei Geral de Proteção de Dados", "Lei 13.709/2018", r"\bLGPD\b|Lei\s+Geral\s+de\s+Prote[çc][ãa]o\s+de\s+Dados"),
    ("Lei Orgânica da Magistratura Nacional", "LC 35/1979", r"\bLOMAN\b|Lei\s+Org[âa]nica\s+da\s+Magistratura"),
    ("Lei Maria da Penha", "Lei 11.340/2006", r"Lei\s+Maria\s+da\s+Penha"),
    ("Lei de Drogas", "Lei 11.343/2006", r"Lei\s+de\s+Drogas"),
    ("Lei de Abuso de Autoridade", "Lei 13.869/2019", r"Lei\s+de\s+Abuso\s+de\s+Autoridade"),
    ("Lei dos Juizados Especiais", "Lei 9.099/1995",
     r"Juizados\s+Especiais\s+C[ií]veis\s+e\s+Criminais|Lei\s+dos\s+Juizados"),
    ("Declaração Universal dos Direitos Humanos", "DUDH/1948", r"Declara[çc][ãa]o\s+Universal\s+dos\s+Direitos\s+Humanos"),
]
NORMAS_NOMEADAS = [(n, i, re.compile(p)) for n, i, p in NORMAS_NOMEADAS]
NOME_POR_IDENT = {i: n for n, i, _ in NORMAS_NOMEADAS}
# Leis citadas só por número que aparecem com frequência em provas
NOME_POR_IDENT.update({
    "Lei 7.716/1989": "Lei dos Crimes de Preconceito de Raça ou de Cor",
    "Lei 9.455/1997": "Lei de Tortura",
    "LC 893/2001": "Regulamento Disciplinar da Polícia Militar (SP)",
    "Lei 8.666/1993": "Lei de Licitações (antiga)",
    "Lei 9.784/1999": "Lei do Processo Administrativo Federal",
    "Lei 8.072/1990": "Lei dos Crimes Hediondos",
    "Lei 9.296/1996": "Lei de Interceptação Telefônica",
    "Lei 12.850/2013": "Lei de Organizações Criminosas",
    "Lei 12.965/2014": "Marco Civil da Internet",
    "Lei 12.594/2012": "Lei do SINASE",
    "Lei 14.344/2022": "Lei Henry Borel",
    "Lei 14.230/2021": "Reforma da Lei de Improbidade",
    "Lei 13.964/2019": "Pacote Anticrime",
    "Lei 8.245/1991": "Lei do Inquilinato",
    "Lei 6.015/1973": "Lei de Registros Públicos",
    "Lei 7.347/1985": "Lei da Ação Civil Pública",
    "Lei 12.016/2009": "Lei do Mandado de Segurança",
    "Lei 11.101/2005": "Lei de Falências e Recuperação",
    "Lei 9.514/1997": "Lei da Alienação Fiduciária de Imóveis",
    "Lei 8.213/1991": "Lei de Benefícios da Previdência Social",
    "Lei 8.625/1993": "Lei Orgânica Nacional do Ministério Público",
    "Lei 4.320/1964": "Lei de Normas Gerais de Direito Financeiro",
    "LC 101/2000": "Lei de Responsabilidade Fiscal",
    "Lei 6.938/1981": "Política Nacional do Meio Ambiente",
    "Lei 9.605/1998": "Lei de Crimes Ambientais",
    "EC 45/2004": "Reforma do Judiciário",
    "Lei 12.651/2012": "Código Florestal",
    "Lei 14.112/2020": "Reforma da Lei de Falências",
    "Lei 9.492/1997": "Lei de Protesto de Títulos",
})

REGEX_NORMA_NUMERADA = re.compile(
    r"(?P<tipo>Lei\s+Complementar|Lei\s+Federal|Lei\s+Estadual|Lei\s+Ordin[áa]ria|Lei|"
    r"Decreto-?\s?Lei|Decreto|Medida\s+Provis[óo]ria|Emenda\s+Constitucional|Resolu[çc][ãa]o)"
    r"\s*(?:n[ºo°.]{0,2}\s*)?(?P<num>\d{1,3}(?:\.\d{3})*)\s*(?:[/,\-]\s*|\s+de\s+(?:\d{1,2}\s+de\s+\w+\s+de\s+)?)(?P<ano>\d{4}|\d{2})\b",
    re.IGNORECASE,
)
# atos normativos sem número/ano de lei (ordens de serviço, portarias, instruções...)
REGEX_ATO_NORMATIVO = re.compile(
    r"(?P<tipo>Ordem\s+de\s+Servi[çc]o|Portaria|Instru[çc][ãa]o\s+Normativa|Provimento|"
    r"Nota\s+de\s+Instru[çc][ãa]o|Diretriz|Resolu[çc][ãa]o)"
    r"(?:\s+do\s+Cmt\s+G)?"
    r"\s+(?:n[ºo°.]{0,2}\s*)?(?P<id>[A-Z][A-Za-z]*[\-\d][\w\-/.]*\d[\w\-/.]*)")
# siglas de instruções internas de corporações: I-21-PM, R-5-PM
REGEX_SIGLA_INTERNA = re.compile(r"\b(?P<id>[A-Z]{1,3}-\d{1,3}-[A-Z]{2,4})\b")
REGEX_POP = re.compile(r"Procedimento\s+Operacional\s+Padr[ãa]o")
REGEX_EMENDA_SEM_ANO = re.compile(r"Emenda\s+Constitucional\s+(?:n[ºo°.]{0,2}\s*)?(\d{1,3})\b", re.I)
REGEX_ARTIGO = re.compile(r"\bart(?:igo)?s?\.?\s*(\d{1,4}(?:\.\d{3})*)(?:\s*-?\s*[A-Z]\b)?", re.I)
REGEX_SUMULA = re.compile(r"S[úu]mula(?:\s+Vinculante)?\s+(?:n[ºo°.]{0,2}\s*)?\d+", re.I)
REGEX_EXPRESSAO_LEGAL = re.compile(
    r"\bcaput\b|\bpar[áa]grafo\s+[úu]nico\b|\binciso\b|\bal[íi]nea\b|"
    r"\bsegundo\s+(?:a|o)\s+(?:lei|c[óo]digo|constitui)|\bde\s+acordo\s+com\s+(?:a|o)\s+(?:lei|c[óo]digo|constitui)|"
    r"\bnos\s+termos\s+d[aoe]\s+(?:lei|c[óo]digo|constitui)|\bpreceitu|\bdispositivo\s+legal|\bordenamento\s+jur[íi]dico|"
    r"\bprevis[ãa]o\s+legal|\bvedad[oa]\s+por\s+lei|\bem\s+conformidade\s+com\s+a\s+lei", re.I)

TIPO_ABREV = {"lei": "Lei", "lei complementar": "LC", "lei federal": "Lei", "lei estadual": "Lei Estadual",
              "lei ordinária": "Lei", "lei ordinaria": "Lei", "decreto-lei": "Decreto-Lei",
              "decreto lei": "Decreto-Lei", "decreto": "Decreto", "medida provisória": "MP",
              "medida provisoria": "MP", "emenda constitucional": "EC", "resolução": "Resolução",
              "resolucao": "Resolução"}

# Vocabulário por área do direito: evidência fraca, usada só quando não há
# disciplina conhecida nem norma citada. Cada termo distinto vale 1 ponto.
AREAS = {
    "Direito Constitucional": r"constitucional|constituinte|controle de constitucionalidade|direitos fundamentais|poder judici[áa]rio|ADI\b|ADPF|STF|Supremo Tribunal|federa[çc][ãa]o|mandado de seguran[çc]a|habeas",
    "Direito Civil": r"contrato|obriga[çc][ãa]o|usucapi|heran[çc]a|sucess[ãa]o|testamento|casamento|uni[ãa]o est[áa]vel|responsabilidade civil|prescri[çc][ãa]o|decad[êe]ncia|fian[çc]a|loca[çc][ãa]o|condom[íi]nio|nulidade|anulabilidade|neg[óo]cio jur[íi]dico|curatela|alimentos|direito de laje|doa[çc][ãa]o|div[óo]rcio|partilha|bem de fam[íi]lia",
    "Direito Processual Civil": r"processo civil|peti[çc][ãa]o inicial|contesta[çc][ãa]o|apela[çc][ãa]o|agravo|embargos|senten[çc]a|cumprimento de senten[çc]a|tutela provis[óo]ria|litiscons|coisa julgada|honor[áa]rios|cita[çc][ãa]o|intima[çc][ãa]o|gratuidade de justi[çc]a|presta[çc][ãa]o jurisdicional",
    "Direito Penal": r"\bcrimes?\b|delito|\bpena\b|\bpenal\b|\bdolo\b|\bculpa\b|tentativa|\bfurto\b|\broubo\b|homic[íi]dio|reincid|concurso (?:material|formal)|tr[áa]fico|condenad[oa]|reclus[ãa]o|deten[çc][ãa]o|estelionat|corrup[çc][ãa]o (?:passiva|ativa)",
    "Direito Processual Penal": r"processo penal|inqu[ée]rito|den[úu]ncia|queixa|flagrante|pris[ãa]o preventiva|j[úu]ri\b|acusado|audi[êe]ncia de cust[óo]dia|a[çc][ãa]o penal|habeas corpus",
    "Direito Administrativo": r"administra[çc][ãa]o p[úu]blica|servidor p[úu]blico|licita[çc][ãa]o|contrato administrativo|ato administrativo|improbidade|concess[ãa]o|permiss[ãa]o|autarquia|desapropria|poder de pol[íi]cia|processo administrativo|concurso p[úu]blico|cargo p[úu]blico",
    "Direito do Consumidor": r"consumidor|fornecedor|v[íi]cio do produto|fato do servi[çc]o|publicidade enganosa",
    "ECA / Infância e Juventude": r"crian[çc]a|adolescente|ato infracional|medida socioeducativa|poder familiar|conselho tutelar",
    "Direito Empresarial": r"empres[áa]rio|sociedade (?:limitada|an[ôo]nima|empres[áa]ria)|fal[êe]ncia|recupera[çc][ãa]o judicial|t[íi]tulo de cr[ée]dito|\bcheque\b|duplicata",
    "Direito Tributário": r"tribut|imposto|contribui[çc][ãa]o de melhoria|cr[ée]dito tribut[áa]rio|ICMS|\bISS\b|IPTU|IPVA|isen[çc][ãa]o|imunidade tribut|execu[çc][ãa]o fiscal",
    "Direito Financeiro": r"or[çc]amento|lei or[çc]ament[áa]ria|d[íi]vida p[úu]blica|cr[ée]dito adicional|receita p[úu]blica",
    "Direito do Trabalho": r"empregado|empregador|trabalhista|jornada de trabalho|FGTS|rescis[ãa]o do contrato de trabalho",
    "Direito Ambiental": r"meio ambiente|ambiental|licenciamento ambiental|unidade de conserva",
    "Direito Eleitoral": r"eleitoral|elei[çc][õo]es|candidat|partido pol[íi]tico|inelegib",
    "Direito Registral / Notarial": r"registro p[úu]blico|cart[óo]rio|tabeli[ãa]o|registro de im[óo]veis|notarial|serventia",
    "Direitos Humanos": r"direitos humanos|conven[çc][ãa]o americana|Corte Interamericana|tratado internacional",
    "Organização Judiciária / Magistratura": r"juiz de direito|entr[âa]ncia|magistrat|Conselho Nacional de Justi|corregedoria|vitaliciamento",
    "Segurança Pública / Polícia": r"pol[íi]cia militar|pol[íi]cia civil|policial militar|uso da for[çc]a|abordagem policial|seguran[çc]a p[úu]blica|estatuto dos policiais|regulamento disciplinar",
    "Filosofia / Teoria do Direito": r"filosofia do direito|equidade|atividade jurisdicional|whistleblower|Kelsen|\bHart\b|Dworkin|Alexy|positivismo|jusnaturalismo|hermen[êe]utica jur[íi]dica",
}
AREAS = {k: re.compile(v, re.I) for k, v in AREAS.items()}


def _ano4(ano):
    return ano if len(ano) == 4 else ("20" if int(ano) < 30 else "19") + ano


def identificar_leis(texto):
    """Normas citadas no texto: lista de {norma, identificacao, origem}."""
    achadas = {}
    for m in REGEX_NORMA_NUMERADA.finditer(texto):
        tipo = re.sub(r"\s+", " ", m.group("tipo").lower().replace("- ", "-"))
        abrev = TIPO_ABREV.get(tipo, m.group("tipo").title())
        ident = f"{abrev} {m.group('num')}/{_ano4(m.group('ano'))}"
        achadas.setdefault(ident, {"norma": NOME_POR_IDENT.get(ident), "identificacao": ident,
                                   "origem": "numero"})
    for m in REGEX_ATO_NORMATIVO.finditer(texto):
        ident = f"{' '.join(m.group('tipo').split())} {m.group('id').rstrip('.')}"
        achadas.setdefault(ident, {"norma": None, "identificacao": ident, "origem": "ato_normativo"})
    for m in REGEX_SIGLA_INTERNA.finditer(texto):
        achadas.setdefault(m.group("id"), {"norma": None, "identificacao": m.group("id"),
                                           "origem": "ato_normativo"})
    if REGEX_POP.search(texto):
        achadas.setdefault("Procedimento Operacional Padrão", {
            "norma": None, "identificacao": "Procedimento Operacional Padrão",
            "origem": "ato_normativo"})
    for m in REGEX_EMENDA_SEM_ANO.finditer(texto):
        ident = f"EC {m.group(1)}"
        if not any(i.startswith(ident + "/") for i in achadas):
            achadas.setdefault(ident, {"norma": None, "identificacao": ident, "origem": "numero"})
    for nome, ident, padrao in NORMAS_NOMEADAS:
        if padrao.search(texto):
            if ident in achadas:
                achadas[ident]["norma"] = nome
            else:
                achadas[ident] = {"norma": nome, "identificacao": ident, "origem": "nome"}
    return list(achadas.values())


def classificar_lei(q):
    """Preenche leis, artigos, súmulas, áreas e a relação da questão com lei.

    Decisão em camadas (a primeira que decide, vale):
      disciplina jurídica no cabeçalho            -> sim
      disciplina conhecida e não jurídica         -> só se a PRÓPRIA questão cita norma
      sem disciplina: pontos por evidência        -> sim se pontos >= 3
    O texto-base compartilhado não conta (Português costuma citar leis nos textos).
    """
    texto = " ".join([q["enunciado"], *q["alternativas"].values()])
    leis = identificar_leis(texto)
    artigos = list(dict.fromkeys(m.group(1) for m in REGEX_ARTIGO.finditer(texto)))
    sumulas = list(dict.fromkeys(m.group(0) for m in REGEX_SUMULA.finditer(texto)))
    expressoes = len(set(m.group(0).lower() for m in REGEX_EXPRESSAO_LEGAL.finditer(texto)))
    termos = {a: len(set(m.group(0).lower() for m in r.finditer(texto))) for a, r in AREAS.items()}
    topo = max(termos.values())
    areas = [a for a, n in sorted(termos.items(), key=lambda kv: -kv[1])
             if n >= 1 and n * 2 >= topo][:3]  # só áreas próximas da principal

    pontos = 0
    motivos = []
    if leis:
        pontos += 5
        motivos.append("cita norma")
    if artigos:
        pontos += 3
        motivos.append("cita artigo")
    if sumulas:
        pontos += 2
        motivos.append("cita súmula")
    if expressoes:
        pontos += min(expressoes, 2) * 2
        motivos.append("expressão de lei")
    vocabulario = sum(termos.values())
    if vocabulario:
        pontos += min(vocabulario, 4)
        motivos.append("vocabulário jurídico")

    juridica = q.get("disciplina_juridica")
    if leis or artigos:
        relacao = "explicita"
    elif juridica is True:
        relacao = "provavel"
        motivos.append("disciplina jurídica")
    elif juridica is False:
        relacao = "nenhuma"
        motivos = ["disciplina não jurídica"]
    else:
        relacao = "provavel" if pontos >= q.get("_limiar", 3) else "nenhuma"
    q.update({"leis": leis, "artigos": artigos, "sumulas": sumulas,
              "areas_direito": areas if relacao != "nenhuma" else [],
              "relacao_lei": relacao, "pontuacao_lei": pontos, "motivos_lei": motivos})


def _melhor_trecho(fortes, do_fim):
    """Índices do trecho contínuo (colado no fim ou no começo) com mais questões fortes
    que fracas: fortes valem +1, fracas -1."""
    ordem = range(len(fortes) - 1, -1, -1) if do_fim else range(len(fortes))
    melhor, soma, corte = 0, 0, None
    for idx in ordem:
        soma += fortes[idx]
        if soma > melhor:
            melhor, corte = soma, idx
    if corte is None:
        return set()
    return set(range(corte, len(fortes))) if do_fim else set(range(0, corte + 1))


def ajustar_por_contexto(questoes):
    """Segunda passada, para seções sem cabeçalho de disciplina por questão.

    - Seção majoritariamente com norma explícita: é de direito; uma evidência de
      vocabulário já basta (limiar 1 em vez de 3).
    - Bloco de várias disciplinas ("Português, Matemática e Direito X"): as questões
      de cada disciplina são contíguas e na ordem listada. Acha-se o trecho jurídico
      (no fim ou no começo, conforme a ordem da lista) onde as evidências fortes
      superam as fracas; fora dele, só ficam as que citam norma/artigo.
    """
    grupos = {}
    for q in questoes:
        if q["disciplina_juridica"] is None:
            grupos.setdefault(q["disciplina"], []).append(q)
    for grupo in grupos.values():
        grupo.sort(key=lambda q: q["numero"])
        lista = grupo[0].get("disciplinas_secao") or []
        ordem_jur = [any(rx.fullmatch(d) for rx, jur in DISCIPLINAS if jur) for d in lista]
        taxa = sum(1 for q in grupo if q["relacao_lei"] == "explicita") / len(grupo)
        if any(ordem_jur) and not all(ordem_jur):
            fortes = [1 if q["relacao_lei"] != "nenhuma" else -1 for q in grupo]
            if ordem_jur == sorted(ordem_jur):                    # jurídicas por último
                dentro = _melhor_trecho(fortes, do_fim=True)
            elif ordem_jur == sorted(ordem_jur, reverse=True):    # jurídicas primeiro
                dentro = _melhor_trecho(fortes, do_fim=False)
            else:
                dentro = {i for i, f in enumerate(fortes) if f > 0}
            for i, q in enumerate(grupo):
                if i in dentro and q["relacao_lei"] == "nenhuma":
                    q["_limiar"] = 0
                    classificar_lei(q)
                    q["relacao_lei"] = "provavel"
                    q["motivos_lei"].append("bloco jurídico da seção")
                elif i not in dentro and q["relacao_lei"] == "provavel" and not (q["leis"] or q["artigos"]):
                    q["relacao_lei"] = "nenhuma"
                    q["areas_direito"] = []
                    q["motivos_lei"] = ["fora do bloco jurídico da seção"]
        elif taxa >= 0.3:
            for q in grupo:
                if q["relacao_lei"] == "nenhuma":
                    q["_limiar"] = 1
                    classificar_lei(q)
                    q["motivos_lei"].append("seção majoritariamente jurídica")
    for q in questoes:
        q.pop("_limiar", None)


# -------------------------------------------------------------- questões ----
def _quantas_questoes(linhas_apoio):
    m = re.search(r"(?i)questions?\s+(\d+)\s+(?:to|through|-)\s+(\d+)", " ".join(linhas_apoio[:4]))
    if m and int(m.group(2)) >= int(m.group(1)):
        return int(m.group(2)) - int(m.group(1)) + 1
    m = re.search(r"(?i)(\w+)\s+(?:pr[óo]ximas|seguintes)\s+quest|answer\s+the\s+()(\w+)\s+questions",
                  " ".join(linhas_apoio[:4]))
    if m and m.group(3):
        return NUMEROS_POR_EXTENSO.get(m.group(3).lower()) or 1
    if m:
        n = NUMEROS_POR_EXTENSO.get(m.group(1).lower()) or (int(m.group(1)) if m.group(1).isdigit() else None)
        if n:
            return n
    return 1


def _linha_isolada(linhas, i):
    """Cabeçalho de verdade não está no meio de uma frase: a linha anterior termina
    com pontuação (ou não existe) e a seguinte não continua em minúscula."""
    ant = next((l.strip() for l in reversed(linhas[max(0, i - 6):i]) if l.strip()), "")
    prox = next((l.strip() for l in linhas[i + 1:i + 6] if l.strip()), "")
    if ant and ant[-1] not in ".?!:;)”\"" and not REGEX_IMG.fullmatch(ant) and not REGEX_NUMERO.match(ant):
        return False
    return not (prox and prox[0].islower())


def _tem_alternativa_adiante(linhas, i, numero):
    """A linha i é início da questão `numero` se a alternativa (A) vem logo depois, ou
    (enunciados longos, com texto-base/tabelas) mais adiante sem passar pelo número seguinte."""
    for j in range(i + 1, min(i + 500, len(linhas))):
        if REGEX_ALTERNATIVA.match(linhas[j]):
            return True
        if j > i + 80 and linhas[j].strip() == str(numero + 1) and _parece_inicio(linhas, j):
            return False
    return False


def _parece_inicio(linhas, j):
    """O número isolado na linha j abre mesmo uma questão? Não, se a linha seguinte (sem linha em branco no meio)
    é uma palavra solta em minúscula: célula de tabela ("26" / "estudantes"). Enunciado que começa em minúscula
    ou em símbolo ("𝜋") continua valendo."""
    if j + 1 < len(linhas):
        return not re.fullmatch(r"[a-zçáàâãéêíóôõú]{3,}", linhas[j + 1].strip())
    return True


REGEX_MARCADOR_SOLO = re.compile(r"^\s*\(([A-E])\)\s*$")
REGEX_NUMERADOR = re.compile(r"^[-−+]?\d{1,4}(?:[.,]\d+)?$")


def _unir_fracao(partes):
    """["12", "11."] -> "12/11."; ["1", "6 ∙(x)"] -> "1/6 ∙(x)"; o resto só junta com espaço."""
    if len(partes) == 2 and REGEX_NUMERADOR.match(partes[0].strip()):
        return f"{partes[0].strip()}/{partes[1].strip()}"
    return " ".join(p.strip() for p in partes)


def alternativas_invertidas(linhas):
    """Fração empilhada (numerador sobre denominador) faz o PDF emitir o conteúdo da alternativa
    ANTES do marcador: "12 / 11. / (A) / 24 / 11. / (B) ...", às vezes misturado com alternativas
    comuns na mesma linha do marcador ("(C) 4."). Quando há marcador sozinho, cada um deles tem o
    conteúdo logo antes, e nada sobra depois do último (a questão seguinte começa logo), o conteúdo
    pertence ao marcador que vem DEPOIS dele. Reescreve o bloco como "(A) 12/11." etc.; qualquer
    outro layout passa intacto."""
    saida, i, n = [], 0, len(linhas)
    while i < n:
        m0 = REGEX_ALTERNATIVA.match(linhas[i])
        if not (m0 and m0.group(1) == "A" and not m0.group(2).strip()):
            saida.append(linhas[i])
            i += 1
            continue
        marcas = [i]
        for j in range(i + 1, min(i + 60, n)):
            m = REGEX_ALTERNATIVA.match(linhas[j])
            if not m:
                continue
            if m.group(1) != "ABCDE"[len(marcas)]:
                break                                   # marcador fora de ordem: outro layout
            marcas.append(j)
            if len(marcas) == 5:
                break
        proprio = [REGEX_ALTERNATIVA.match(linhas[k]).group(2).strip() for k in marcas]
        trechos = [[l for l in linhas[a + 1:b] if l.strip()] for a, b in zip(marcas, marcas[1:])]
        resto = [l for l in linhas[marcas[-1] + 1:marcas[-1] + 14] if l.strip() and not eh_cabecalho(l)]
        depois = resto[0] if resto else None
        if depois is not None and REGEX_NUMERO.match(depois) and not (len(resto) > 1 and len(resto[1]) > 30):
            depois = "conteúdo"     # "2 / 1 ." depois do (E) é o conteúdo dele, não o número da questão seguinte
        sozinhos = [trechos[k - 1] for k in range(1, len(marcas)) if not proprio[k]]
        tamanhos = {len(t) for t in sozinhos}
        cabe = (len(marcas) >= 4 and sozinhos and len(tamanhos) == 1 and 1 <= min(tamanhos) <= 3
                and all(len(l) <= 40 for t in sozinhos for l in t)     # fração/expressão, não frase nem tabela
                and all(not (proprio[k] and trechos[k - 1]) for k in range(1, len(marcas)))
                and (depois is None or (depois != "conteúdo" and REGEX_NUMERO.match(depois))
                     or REGEX_SECAO.match(depois)
                     or re.match(r"\s*Aten[çc][ãa]o\s*:", depois) or cabecalho_de_disciplina(depois)))
        if not cabe:
            saida.append(linhas[i])
            i += 1
            continue
        tam = tamanhos.pop()
        corpo = [k for k, l in enumerate(saida) if l.strip()]
        primeiro = [saida[k] for k in corpo[-tam:]] if tam and not proprio[0] else []
        if primeiro:
            for k in corpo[-tam:]:
                saida[k] = None
            saida[:] = [l for l in saida if l is not None]
        for k, letra in enumerate("ABCDE"[:len(marcas)]):
            conteudo = [proprio[k]] if proprio[k] else (primeiro if k == 0 else trechos[k - 1])
            saida.append(f"({letra}) {_unir_fracao(conteudo)}")
        i = marcas[-1] + 1
    return saida


TERMINA_FRASE = re.compile(r"[.?!;:…”\")]\s*$")


def _tirar_titulo_solto(alternativas):
    """Título de seção que o parser não conhece ("Vigilância Sanitária - Ciências Biológicas") cai
    no fim da última alternativa. Sinal: A..D terminam em pontuação e a última tem uma linha final
    sem pontuação, depois de uma linha que termina em pontuação. Essa linha final é descartada."""
    if len(alternativas) < 4:
        return
    letras = sorted(alternativas)
    *demais, ultima = letras
    texto = lambda l: [x for x in alternativas[l] if x.strip()]
    linhas = texto(ultima)
    if (len(linhas) >= 2 and all(texto(l) and TERMINA_FRASE.search(texto(l)[-1]) for l in demais)
            and TERMINA_FRASE.search(linhas[-2]) and not TERMINA_FRASE.search(linhas[-1])
            and len(linhas[-1]) <= 80 and linhas[-1].strip()[0].isupper()
            and not REGEX_IMG.search(linhas[-1]) and not re.search(r"[\d=:]", linhas[-1])):
        alternativas[ultima] = linhas[:-1]


def _fim_da_ultima(linhas, ini):
    """Onde termina a última questão objetiva: antes da prova discursiva/redação, que vem a seguir
    no mesmo PDF. Só vale depois da alternativa (A) (um "Redação" antes dela é cabeçalho de seção)."""
    viu_alternativa = False
    for j in range(ini + 1, len(linhas)):
        if REGEX_ALTERNATIVA.match(linhas[j]):
            viu_alternativa = True
        elif viu_alternativa and REGEX_FIM_OBJETIVA.match(linhas[j]):
            return j
    return len(linhas)


REGEX_QUESTAO_INLINE = re.compile(r"^\s*Quest[ãa]o\s+(\d{1,3})\s*[–—-]\s*(\S.*)$")
REGEX_NUMERO_COLADO = re.compile(r"^\s*(\d{1,3})\s+([A-ZÁÀÂÃÉÊÍÓÔÕÚÇ“\"(].{15,})$")


def _desgrudar_numeros(linhas):
    """Separa o número da questão do começo do enunciado quando vêm na mesma linha, em dois formatos:
    'Questão 17 – Assinale a opção...' (sempre) e '40 A Norma Regulamentadora...' (só se for o número que
    vem a seguir na sequência e houver alternativa adiante: 'ano 2 de maio' ou uma data no enunciado não vira
    questão). Devolve a lista de linhas com o número sozinho numa linha."""
    saida, ultimo = [], None
    for i, linha in enumerate(linhas):
        m = REGEX_QUESTAO_INLINE.match(linha)
        if m and _tem_alternativa_adiante(linhas, i, int(m.group(1))):
            saida += [m.group(1), m.group(2)]
            ultimo = int(m.group(1))
            continue
        m = REGEX_NUMERO.match(linha)
        if m and _tem_alternativa_adiante(linhas, i, int(m.group(1))):
            ultimo = int(m.group(1)) if ultimo is None or int(m.group(1)) == ultimo + 1 else ultimo
        else:
            m = REGEX_NUMERO_COLADO.match(linha)
            if (m and ultimo is not None and int(m.group(1)) == ultimo + 1      # só depois de uma questão reconhecida (a capa tem "1 (uma) hora…")
                    and not REGEX_ALTERNATIVA.match(linha) and _tem_alternativa_adiante(linhas, i, int(m.group(1)))):
                saida += [m.group(1), m.group(2)]
                ultimo = int(m.group(1))
                continue
        saida.append(linha)
    return saida


def _sequencia_a_partir(linhas, primeiro, primeira_linha=0):
    """Linhas onde começam as questões primeiro, primeiro+1, ... (número isolado + alternativa adiante)."""
    inicios, esperado = [], primeiro
    for i in range(primeira_linha, len(linhas)):
        m = REGEX_NUMERO.match(linhas[i])
        if m and int(m.group(1)) == esperado and i + 1 < len(linhas) and _parece_inicio(linhas, i):
            if _tem_alternativa_adiante(linhas, i, esperado):
                inicios.append(i)
                esperado += 1
    return inicios


def _inicios_das_questoes(linhas):
    """Começa na questão 1; se não achar nenhuma, o caderno só traz parte da prova (ex.: só os conhecimentos
    específicos, questões 41-70): tenta cada número que abre uma questão e fica com a sequência mais longa
    (empate: a que começa antes). Com a questão 1 presente, o comportamento é o de sempre."""
    inicios = _sequencia_a_partir(linhas, 1)
    if len(inicios) >= 3:
        return inicios                  # prova normal: nada muda
    # sem "1", ou um "1"/"2" solto (item de lista, eixo de gráfico) que não forma prova: procura outra sequência
    candidatos = []
    for i, linha in enumerate(linhas):
        m = REGEX_NUMERO.match(linha)
        if m and 2 <= int(m.group(1)) <= 300 and i + 1 < len(linhas) and _tem_alternativa_adiante(linhas, i, int(m.group(1))):
            candidatos.append(int(m.group(1)))
    melhor = []
    for n in sorted(set(candidatos))[:12]:           # os primeiros números que abrem questão
        seq = _sequencia_a_partir(linhas, n)
        if len(seq) > len(melhor):
            melhor = seq
    return melhor if len(melhor) >= 3 else inicios


def parse_questoes(linhas):
    linhas = alternativas_invertidas(linhas)
    linhas = _desgrudar_numeros(linhas)
    inicios = _inicios_das_questoes(linhas)
    primeiro_numero = int(REGEX_NUMERO.match(linhas[inicios[0]]).group(1)) if inicios else 1
    # cabeçalhos de disciplina: disciplina vigente em cada linha
    disciplina_na_linha, atual_disc, consumidas = {}, (None, None, None), set()
    for i, linha in enumerate(linhas):
        if i in consumidas:
            disciplina_na_linha[i] = atual_disc
            continue
        if REGEX_SECAO.match(linha):
            # "Objetiva P1 - Conhecimentos Gerais - Língua Portuguesa, Matemática e Direito X"
            # é um bloco de várias disciplinas, sem cabeçalho por questão: fica ambíguo
            j = i
            while j + 1 < len(linhas) and linhas[j + 1].strip():
                j += 1
            consumidas.update(range(i, j + 1))
            bloco = " ".join(" ".join(linhas[i:j + 1]).split())
            m = re.match(r"Objetiva\s+P\d+\s*-\s*([^-]+?)\s*(?:-\s*(.*))?$", bloco)
            if m:
                lista = [x.strip() for x in re.split(r",|\se\s", m.group(2) or "") if x.strip()]
                atual_disc = (m.group(1).strip(), None, lista or None)
        else:
            d = cabecalho_de_disciplina(linha)
            if d and (not inicios or i > inicios[0] - 40) and _linha_isolada(linhas, i):
                atual_disc = (*d, None)
        disciplina_na_linha[i] = atual_disc

    questoes, apoio_pendente = [], None  # apoio_pendente = [linhas, restantes]
    # texto-base que antecede a questão 1 (fica fora de qualquer questão anterior)
    if inicios:
        antes = [i for i in range(inicios[0]) if re.match(r"\s*Aten[çc][ãa]o\s*:", linhas[i])]
        if antes:
            trecho = [l for l in linhas[antes[-1]:inicios[0]] if not eh_cabecalho(l)]
            apoio_pendente = [trecho, _quantas_questoes(trecho)]
    for k, ini in enumerate(inicios):
        fim = inicios[k + 1] if k + 1 < len(inicios) else _fim_da_ultima(linhas, ini)
        enunciado, alternativas, atual, extra = [], {}, None, None
        for idx in range(ini + 1, fim):
            linha = linhas[idx]
            if extra is not None:                      # texto-base do que vem a seguir
                extra.append(linha)
                continue
            if eh_cabecalho(linha) and not REGEX_IMG.fullmatch(linha.strip()):
                continue
            if alternativas and (re.match(r"\s*Aten[çc][ãa]o\s*:", linha)
                                 or (cabecalho_de_disciplina(linha) and _linha_isolada(linhas, idx))
                                 or REGEX_SECAO.match(linha) or REGEX_LEIA_TEXTO.match(linha)):
                extra = [linha] if (re.match(r"\s*Aten[çc][ãa]o\s*:", linha) or REGEX_LEIA_TEXTO.match(linha)) else []
                continue
            m = REGEX_ALTERNATIVA.match(linha)
            if not m and atual and len(atual) == 1:
                # " D) texto": o "(" saiu na gráfica; só vale como a letra que vem logo depois da última lida
                m = re.match(rf"^\s*({chr(ord(atual) + 1)})\)\s+(\S.*)$", linha) if atual < "E" else None
            if m:
                atual = m.group(1)
                alternativas[atual] = [m.group(2)]
            elif atual:
                alternativas[atual].append(linha)
            else:
                enunciado.append(linha)
        # texto de apoio que valeu para ESTA questão (anunciado antes dela)
        apoio = None
        if apoio_pendente and apoio_pendente[1] > 0:
            apoio = limpar(" ".join(apoio_pendente[0]))
            apoio_pendente[1] -= 1
        # "Atenção: o texto a seguir refere-se às N próximas questões" no começo do enunciado
        corpo = [l for l in enunciado if not eh_cabecalho(l) or REGEX_IMG.fullmatch(l.strip())]
        if extra and (extra[0].lstrip().startswith("Aten") or REGEX_LEIA_TEXTO.match(extra[0])):
            apoio_pendente = [extra, _quantas_questoes(extra)]
        elif extra is not None:
            apoio_pendente = None
        disc, jur, lista_disc = disciplina_na_linha.get(ini, (None, None, None))
        _tirar_titulo_solto(alternativas)
        alts = {l: limpar(" ".join(t)) for l, t in alternativas.items()}
        texto_q = " ".join(corpo + [" ".join(v) for v in alternativas.values()])
        imagens = list(dict.fromkeys(REGEX_IMG.findall(texto_q)))
        q = {
            "numero": primeiro_numero + k,      # o número impresso (um caderno só de específicos começa em 41)
            "disciplina": disc,
            "disciplina_juridica": jur,
            **({"disciplinas_secao": lista_disc} if lista_disc else {}),
            "texto_apoio": apoio,
            "enunciado": limpar(" ".join(corpo)),
            "alternativas": alts,
            "imagens": [f"imagens/{n}" for n in imagens],
        }
        questoes.append(q)
    return questoes


def main():
    ap = argparse.ArgumentParser(description="Extrai questões de uma prova FGV.")
    ap.add_argument("--concurso", default="tjmsjuiz23")
    ap.add_argument("--tipo", default="1")
    ap.add_argument("--out", default="fgv_dados")
    args = ap.parse_args()

    base = Path(args.out)
    prefixo = f"{args.concurso}_tipo_{args.tipo}"
    links = json.loads((base / f"{prefixo}_links.json").read_text(encoding="utf-8"))
    pasta = base / prefixo
    pasta.mkdir(parents=True, exist_ok=True)

    arq_resp = base / f"{prefixo}_respostas.json"
    if arq_resp.exists():
        gabarito = json.loads(arq_resp.read_text(encoding="utf-8"))["gabarito"]
    else:
        pdf_gab = pasta / "gabarito.pdf"
        baixar(links["gabarito_definitivo"]["url_oficial"], pdf_gab)
        gabarito = gabarito_do_pdf(pdf_gab, args.tipo,
                                   Path(links["prova_objetiva"]["url_oficial"]).name)

    pdf = pasta / "prova.pdf"
    baixar(links["prova_objetiva"]["url_oficial"], pdf)
    with pymupdf.open(str(pdf)) as doc:
        linhas, figuras = fluxo_de_linhas(doc)
        todas = parse_questoes(linhas)
        for q in todas:
            q["resposta_correta"] = gabarito.get(str(q["numero"]))
            classificar_lei(q)
        ajustar_por_contexto(todas)

        # fica só o que é de lei; as demais (e as imagens delas) são descartadas
        questoes = [q for q in todas if q["relacao_lei"] != "nenhuma"]
        descartadas = [
            {"numero": q["numero"], "disciplina": q["disciplina"],
             "motivo": q["motivos_lei"][0] if q["motivos_lei"] else "sem evidência de lei"}
            for q in todas if q["relacao_lei"] == "nenhuma"]
        usadas = [Path(i).name for q in questoes for i in q["imagens"]]
        shutil.rmtree(pasta / "imagens", ignore_errors=True)  # sem sobras de execuções antigas
        salvar_imagens(doc, figuras, usadas, pasta / "imagens")

    saida = {
        "concurso": links["concurso"],
        "tipo": args.tipo,
        "fonte_prova": links["prova_objetiva"]["url_oficial"],
        "fonte_gabarito": links["gabarito_definitivo"]["url_oficial"],
        "total_lidas": len(todas),
        "total_questoes": len(questoes),
        "descartadas": descartadas,
        "questoes": questoes,
    }
    arquivo = pasta / "questoes.json"
    arquivo.write_text(json.dumps(saida, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"{len(todas)} lidas, {len(questoes)} de lei, {len(descartadas)} descartadas "
          f"(gabarito: {len(gabarito)}) -> {arquivo.resolve()}")
    print("relação com lei:", dict(Counter(q["relacao_lei"] for q in questoes)))
    print("descartadas por disciplina:", dict(Counter(d["disciplina"] for d in descartadas)))
    print("leis mais citadas:",
          Counter(l["identificacao"] for q in questoes for l in q["leis"]).most_common(12))
    print(f"sem 4-5 alternativas: {[q['numero'] for q in todas if len(q['alternativas']) not in (4, 5)]}")
    print(f"sem gabarito: {[q['numero'] for q in todas if not q['resposta_correta']]}")
    print(f"com imagem: {[q['numero'] for q in questoes if q['imagens']]}")


if __name__ == "__main__":
    sys.exit(main())
