"""Lê o PDF de uma prova da FGV: questões, alternativas, textos de apoio e figuras; e reconhece normas, artigos,
súmulas e vocabulário de lei no texto (reuso em enrich/). Usado por bancas/fgv.py, bancas/oficiais.py e core/leitor.py."""
import re
from bisect import bisect_left

import pymupdf

from provas.core import ocr
from provas.figuras import tirar_logotipos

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
        try:
            pix.save(str(pasta_imagens / nome))
        except Exception:       # espaço de cor de gráfica (separação, DeviceN): o PNG só aceita cinza e RGB
            pymupdf.Pixmap(pymupdf.csRGB, pix).save(str(pasta_imagens / nome))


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


def _numero_no_topo(blocos, ordem):
    """O número da questão que abre a coluna, colado no cabeçalho ("5" na PM-CE 2021): sozinho no bloco e com o enunciado
    logo abaixo, no mesmo alinhamento. O número da página não tem texto embaixo."""
    x0, _, _, y1, texto, *_ = blocos[ordem]
    return re.fullmatch(r"\s*\d{1,3}\s*", texto) is not None and any(
        b[6] == 0 and abs(b[0] - x0) < 3 and 0 <= b[1] - y1 < 15 and len(b[4].strip()) > 20 for b in blocos)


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
            if tipo == 1 or y0 >= BASE_RODAPE or y1 <= TOPO_CABECALHO and not _numero_no_topo(blocos, ordem):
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
    return tirar_logotipos(linhas, figuras)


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


REGEX_QUESTAO_INLINE = re.compile(r"^\s*Quest[ãa]o\s+(\d{1,3})\s*[–—-]\s*(.*)$")
REGEX_NUMERO_COLADO = re.compile(r"^\s*(\d{1,3})\s+([A-ZÁÀÂÃÉÊÍÓÔÕÚÇ“\"(].{15,})$")


REGEX_PARENTESE_FALTANDO = re.compile(r"^\s*(?:([A-E])\s*\)|\(([A-E])(?=\s))\s*(\S.*)$")


def _repor_parenteses(linhas):
    """Erro de digitação da prova: "A) I, apenas." no meio de "(B) ... (C) ..." (CAGE-RS 2024, PC-AM 2021). Sem o "(" a
    alternativa entrava no enunciado e as outras andavam uma letra. Só quando a letra é exatamente a que falta entre a
    marca anterior e a seguinte."""
    marca = lambda i: (m := REGEX_ALTERNATIVA.match(linhas[i])) and m.group(1)
    saida = list(linhas)
    for i, linha in enumerate(linhas):
        m = REGEX_PARENTESE_FALTANDO.match(linha)
        if not m:
            continue
        letra = m.group(1) or m.group(2)
        depois = next((x for j in range(i + 1, min(i + 40, len(linhas))) if (x := marca(j))), None)
        antes = next((x for j in range(i - 1, max(i - 40, -1), -1) if (x := marca(j))), None)
        seguinte = None if letra == "E" else chr(ord(letra) + 1)
        if (depois == seguinte or letra == "E" and depois in (None, "A")) and (letra == "A" and antes in (None, "D", "E")
                                                                              or letra != "A" and antes == chr(ord(letra) - 1)):
            saida[i] = f"({letra}) {m.group(3)}"
    return saida


# código interno da questão impresso no lugar do número ("NMCB109-00_08": CBMERJ 2023, ALEP 2024, CM Fortaleza)
REGEX_CODIGO_INTERNO = re.compile(r"^\s*(?:Q?uest[ãa]o\s+)?[A-Z][A-Z0-9]{4,}-\d{1,2}_\d{1,2}\s*$")


def _numero_sob_o_codigo(linhas, i, ultimo, inicio):
    """O número que o código interno da linha i cobriu, ou None. Só quando a conta fecha: a questão `ultimo` já acabou
    (alternativa D ou E lida desde `inicio`), há alternativas adiante e o próximo número impresso pula exatamente um (ou não há próximo)."""
    if ultimo is None or not REGEX_CODIGO_INTERNO.match(linhas[i]) or not _tem_alternativa_adiante(linhas, i, ultimo + 1):
        return None
    if not any((m := REGEX_ALTERNATIVA.match(l)) and m.group(1) in "DE" for l in linhas[inicio:i]):
        return None
    adiante = [int(m.group(1)) - ultimo for j in range(i + 1, len(linhas)) if (m := REGEX_NUMERO.match(linhas[j]))
               and 0 < int(m.group(1)) - ultimo <= 10 and _parece_inicio(linhas, j) and _tem_alternativa_adiante(linhas, j, int(m.group(1)))]
    proximo = next((n for n in adiante if n in (1, 2)), None)
    return ultimo + 1 if proximo == 2 or not adiante else None


def _desgrudar_numeros(linhas):
    """Separa o número da questão do começo do enunciado quando vêm na mesma linha, em dois formatos:
    'Questão 17 – Assinale a opção...' (sempre) e '40 A Norma Regulamentadora...' (só se for o número que
    vem a seguir na sequência e houver alternativa adiante: 'ano 2 de maio' ou uma data no enunciado não vira
    questão). Devolve a lista de linhas com o número sozinho numa linha."""
    saida, ultimo, inicio = [], None, 0
    for i, linha in enumerate(linhas):
        n = _numero_sob_o_codigo(linhas, i, ultimo, inicio)
        if n:
            saida.append(str(n))
            ultimo, inicio = n, i
            continue
        m = REGEX_QUESTAO_INLINE.match(linha)
        if m and _tem_alternativa_adiante(linhas, i, int(m.group(1))):
            saida += [m.group(1), m.group(2)] if m.group(2).strip() else [m.group(1)]
            ultimo, inicio = int(m.group(1)), i
            continue
        m = REGEX_NUMERO.match(linha)
        if m and _tem_alternativa_adiante(linhas, i, int(m.group(1))):
            if ultimo is None or int(m.group(1)) == ultimo + 1:
                ultimo, inicio = int(m.group(1)), i
        else:
            m = REGEX_NUMERO_COLADO.match(linha)
            if (m and ultimo is not None and int(m.group(1)) == ultimo + 1      # só depois de uma questão reconhecida (a capa tem "1 (uma) hora…")
                    and not REGEX_ALTERNATIVA.match(linha) and _tem_alternativa_adiante(linhas, i, int(m.group(1)))):
                saida += [m.group(1), m.group(2)]
                ultimo, inicio = int(m.group(1)), i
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


def _sem_os_numeros_da_capa(linhas, inicios):
    """A capa de 2026 imprime "1", "2" e "5" sozinhos numa linha ("2 / (duas) horas após o início da prova…"): a
    "questão 1" virava a capa e a "2" juntava a capa com as questões 1 e 2 de verdade. A questão 1 é o último "1"
    antes da primeira alternativa (A), desde que dali saia uma sequência igual ou maior."""
    fim = next((i for i in range(inicios[0], len(linhas)) if REGEX_ALTERNATIVA.match(linhas[i])), inicios[0])
    for i in range(fim - 1, inicios[0], -1):
        m = REGEX_NUMERO.match(linhas[i])
        if m and int(m.group(1)) == 1:
            outra = _sequencia_a_partir(linhas, 1, i)
            if len(outra) >= len(inicios):
                return outra
    return inicios


def _vazias(linhas, inicios):
    """Quantas questões da sequência ficaram sem nenhuma alternativa antes da seguinte."""
    com = [i for i, l in enumerate(linhas) if REGEX_ALTERNATIVA.match(l)]
    return sum(bisect_left(com, a) == bisect_left(com, b) for a, b in zip(inicios, inicios[1:]))


def _sem_celulas_de_tabela(linhas, inicios):
    """O "5" e o "6" de uma tabela, dentro da questão 4, abriam as questões 5 e 6: a 4 perdia as alternativas, e a "6" ficava com
    o fim da 4 e as alternativas da 6 de verdade. Aqui cada número só abre questão depois de a anterior ter as alternativas.
    Vale se a sequência não encurta e sobram menos questões sem alternativa; senão fica a de sempre."""
    antes = _vazias(linhas, inicios)
    if not antes:
        return inicios
    letras = [(i, m.group(1)) for i, l in enumerate(linhas) if (m := REGEX_ALTERNATIVA.match(l))]

    def proxima(i):                         # a questão seguinte começa pela (A): o 3 de "3/2" antes da (E) ainda é da anterior
        k = bisect_left(letras, (i, ""))
        return letras[k][1] if k < len(letras) else None

    outra, leu = [inicios[0]], False
    esperado = int(REGEX_NUMERO.match(linhas[inicios[0]]).group(1)) + 1
    for i in range(inicios[0] + 1, len(linhas)):
        a = REGEX_ALTERNATIVA.match(linhas[i])
        if a:
            leu |= a.group(1) == "D"        # as 4 primeiras: o 15 de "2/15" entre a (A) e a (B) também não é questão
        elif leu and (m := REGEX_NUMERO.match(linhas[i])) and int(m.group(1)) == esperado and i + 1 < len(linhas) \
                and _parece_inicio(linhas, i) and _tem_alternativa_adiante(linhas, i, esperado) and proxima(i) == "A":
            outra.append(i)
            esperado, leu = esperado + 1, False
    return outra if len(outra) >= len(inicios) and _vazias(linhas, outra) < antes else inicios


def _inicios_das_questoes(linhas):
    """Começa na questão 1; se não achar nenhuma, o caderno só traz parte da prova (ex.: só os conhecimentos
    específicos, questões 41-70): tenta cada número que abre uma questão e fica com a sequência mais longa
    (empate: a que começa antes). Com a questão 1 presente, o comportamento é o de sempre."""
    inicios = _sequencia_a_partir(linhas, 1)
    if len(inicios) >= 3:
        return _sem_os_numeros_da_capa(linhas, inicios)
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


REGEX_QUESTAO_SOZINHA = re.compile(r"(?i)^\s*quest[ãa]o\s*0*(\d{1,3})\s*[:.]?\s*$")


def _numeros_por_extenso(linhas):
    """Caderno em que toda questão abre com "Questão 12" sozinho na linha (cursos de formação da Receita Federal): vira só o
    número. Exige a sequência 1..10 com alternativas, para não confundir com a parte discursiva dos outros cadernos."""
    achadas = {int(m.group(1)): i for i in range(len(linhas) - 1, -1, -1) if (m := REGEX_QUESTAO_SOZINHA.match(linhas[i]))}
    if not all(n in achadas and _tem_alternativa_adiante(linhas, achadas[n], n) for n in range(1, 11)):
        return linhas
    return [m.group(1) if (m := REGEX_QUESTAO_SOZINHA.match(l)) else l for l in linhas]


def parse_questoes(linhas):
    linhas = _numeros_por_extenso(linhas)
    linhas = alternativas_invertidas(_repor_parenteses(linhas))
    linhas = _desgrudar_numeros(linhas)
    inicios = _inicios_das_questoes(linhas)
    inicios = _sem_celulas_de_tabela(linhas, inicios) if inicios else inicios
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
        enunciado, alternativas, atual, extra, misturada = [], {}, None, None, False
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
                misturada |= atual in alternativas and len(alternativas) >= 4       # segundo jogo de alternativas: outra questão entrou aqui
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
            **({"misturada": True} if misturada else {}),
        }
        questoes.append(q)
    return questoes


