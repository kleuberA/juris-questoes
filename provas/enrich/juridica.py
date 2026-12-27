"""Filtro "a questão é sobre legislação/direito?" (o foco da aplicação).

O pipeline coleta tudo que a prova tem (português, informática, geografia...). Aqui cada questão
recebe um nível, com o motivo, numa tabela própria (`questao_juridica`) que a reimportação não apaga:

  sim      cita norma/súmula, ou a disciplina é Direito e foi confirmada pelo próprio texto
  nao      sem norma e sem termo jurídico forte, E com evidência de que o assunto é outro
           (disciplina confirmada fora do Direito, gramática, ou texto sem nenhum vocabulário jurídico)
  revisar  o resto: termo jurídico sem norma, disciplina de domínio desconhecido, sinais contraditórios

Prioridade: "não" tem de ser confiável, porque é o que se descarta sem olhar. Por isso ele exige as
duas coisas (nenhum sinal jurídico forte e evidência de outro assunto); na dúvida a questão vai para
"revisar", nunca para "não". Medido no banco real, o detector antigo errava "não" em normas citadas com
sigla de órgão no meio ("Portaria MAPA nº 3...", "Resolução CNPC nº 46/2021", "Decreto Federal nº ...")
e confiava num cabeçalho que às vezes vaza de uma seção para outra (saúde sob "Raciocínio Lógico").

Desde a VERSAO 3 (2026-12-23) as regras (`_regras`) são conferidas por um modelo de texto (`texto_juridico.py`), que
reconhece a questão de Direito mesmo sem lei nem artigo citado. Ele tira do "não" o que parece jurídico, confirma parte do
"revisar" e só decide sozinho com vocabulário conhecido suficiente (ARQUITETURA.md, seção 34).

Desde a VERSAO 4 (2026-12-26) o modelo também confere o "sim": citar uma norma só basta quando a pergunta se apoia nela
(`apoiada_na_norma`), e regra e texto que se contradizem dão "revisar" (seção 44). A VERSAO 6 descarta com texto até 20% o que não tem disciplina conhecida nem termo jurídico (seção 46).

A disciplina vem de `questao_disciplina` (enrich/disciplinas.py), que só aceita o cabeçalho quando o
texto o confirma. Do texto de apoio só contam o comando ("Com base na Lei X, julgue os itens") e o caso hipotético: provas de Português
citam leis nos textos-base.
"""
import json
import re
import sqlite3

from ..core import extrator_fgv as _fgv   # detectores de norma/artigo/súmula/vocabulário (reuso)

from ..core.paralelo import mapear
from . import texto_juridico

NIVEIS = ("sim", "revisar", "nao")
VERSAO = 6

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_juridica (
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  nivel TEXT NOT NULL CHECK (nivel IN ('sim','revisar','nao')),
  pontos INTEGER NOT NULL, regra TEXT NOT NULL, motivos TEXT NOT NULL DEFAULT '[]',
  versao INTEGER NOT NULL
);
"""

BANCAS_SO_JURIDICAS = {"oab"}

# ------------------------------------------------------------------ normas ---
# Tipo + (órgão ou sigla, até 3 palavras com maiúscula) + número: "Lei nº 12.215", "Decreto Federal nº 70.274/1972",
# "Portaria MAPA nº 3", "Resolução CNPC nº 46/2021", "Circular Susep nº 648/2021", "Resolução - RDC nº 275".
_ORGAO = r"(?:[\s\-–,]+(?![Nn][ºo°]\b)[A-ZÀ-Ú][A-Za-zÀ-ú]{1,12}){0,3}"
_NUM_EXPLICITO = r"[\s,]*[Nn](?:[ºo°]|\.º|\.)\s*\.?\s*\d"                    # "nº 3", "n° 5", "n. 7"
_NUM_COM_ANO = r"[\s,]*\d{1,5}(?:\.\d{3})*\s*/\s*(?:\d{2}|\d{4})\b"      # "243/2018", "9.000/98"
_TIPOS_FORTES = (r"Leis?(?:\s+(?:Complementar|Ordin[áa]ria|Delegada|Federal|Estadual|Municipal|Distrital))?"
                 r"|Decretos?(?:-Lei|\s+(?:Federal|Estadual|Municipal|Legislativo|Distrital|Executivo))?"
                 r"|Medida\s+Provis[óo]ria|Emenda\s+Constitucional|Emenda\s+à\s+Constitui[çc][ãa]o")
_TIPOS_FRACOS = (r"Resolu[çc](?:[ãa]o|[õo]es)|Portarias?|Instru[çc][ãa]o\s+Normativa|Orienta[çc][ãa]o\s+Normativa|Provimento"
                 r"|Circular|Delibera[çc][ãa]o|Parecer\s+Normativo|Ato\s+Normativo|Ac[óo]rd[ãa]o|Nota\s+T[ée]cnica"
                 r"|Norma\s+Regulamentadora|Conven[çc][ãa]o|Tratado|Protocolo|RDC")
REGEX_NORMA_CITADA = re.compile(
    rf"\b(?:{_TIPOS_FORTES}){_ORGAO}(?:{_NUM_EXPLICITO}|[\s,]*\d{{1,3}}(?:\.\d{{3}})+|[\s,]*\d{{3,5}}\b|{_NUM_COM_ANO})"
    rf"|\b(?:{_TIPOS_FRACOS}){_ORGAO}(?:{_NUM_EXPLICITO}|{_NUM_COM_ANO})"
    r"|\bNR[\s\-]?\d{1,2}\b|\b[Nn]ormas?\s+[Rr]egulamentador(?:a|as)\b"
    r"|\bS[úu]mula(?:\s+Vinculante)?\s+(?:n[ºo°.]{0,2}\s*)?\d+"
    r"|\bLei\s+Org[âa]nica\b|\bRegimento\s+Interno\b"
    r"|\bConstitui[çc][ãa]o\s+(?:Federal|Estadual|da\s+Rep[úu]blica|do\s+Estado)\b"
    r"|\bC[óo]digo\s+(?:Civil|Penal|de\s+Processo|Tribut[áa]rio|de\s+Defesa|de\s+Tr[âa]nsito|Nacional\s+de\s+Tr[âa]nsito"
    r"|Eleitoral|Florestal|de\s+[ÉE]tica|de\s+Obras)\b"
    r"|\bEstatuto\s+d[aoe]s?\b|\bCLT\b|\bCF/?\s?88\b|\bCRFB\b|\bLGPD\b|\bLINDB\b|\bLRF\b"
    r"|\bLDB\b|\bLei\s+de\s+Diretrizes\s+e\s+Bases\b|\bPlano\s+Nacional\s+de\s+Educa[çc][ãa]o\b"
    r"|\bC[óo]digo\s+d[eoa]s?\s+[A-ZÀ-Ú][a-zà-ú]+")

# Termos jurídicos fortes (sem citar norma): a questão toca o Direito, então nunca vira "não" por exclusão.
# Fora de propósito: "direito a/de" (uso comum), "Ministério Público" solto (cenário), "pena", "processo", "norma".
REGEX_TERMO_JURIDICO = re.compile(
    r"(?i)\bart(?:igo)?s?\.?\s*\d|\b(?:inciso|al[íi]nea|par[áa]grafo\s+[úu]nico|caput)\b|\bs[úu]mula\b"
    r"|\b(?:STF|STJ|TST|TSE)\b|\bjurisprud[êe]ncia|\bpoder\s+judici[áa]rio|\bordenamento\s+jur[íi]dico"
    r"|\bnorma\s+jur[íi]dica|\bregime\s+jur[íi]dico|\bnatureza\s+jur[íi]dica|\bpessoa\s+jur[íi]dica|\bneg[óo]cio\s+jur[íi]dico"
    r"|\bbem\s+jur[íi]dico|\bprinc[íi]pio\s+(?:constitucional|da\s+legalidade|da\s+moralidade|da\s+impessoalidade"
    r"|da\s+publicidade|da\s+efici[êe]ncia)|\bimprobidade|\blicita[çc][ãa]o|\blicita[çc][õo]es|\bpreg[ãa]o"
    r"|\bcontrato\s+administrativo|\bato\s+administrativo|\bservidor(?:es)?\s+p[úu]blic|\bconcurso\s+p[úu]blico"
    r"|\bcrimes?\b|\bdelitos?\b|\bpris[ãa]o\b|\bhabeas|\bmandado\s+de\s+(?:seguran[çc]a|injun[çc][ãa]o)"
    r"|\ba[çc][ãa]o\s+(?:penal|civil\s+p[úu]blica|popular|rescis[óo]ria|judicial)"
    r"|\bresponsabilidade\s+(?:civil|penal|administrativa|fiscal)|\bpoder\s+de\s+pol[íi]cia"
    r"|\bcompet[êe]ncia\s+(?:privativa|concorrente|legislativa|material|jurisdicional)"
    r"|\btribunal\s+(?:de\s+justi[çc]a|federal|do\s+trabalho|eleitoral|militar|de\s+contas)"
    r"|\bdireitos?\s+(?:fundamentais?|fundamental|humanos?|sociais|social|civis|civil|pol[íi]ticos|reais|autorais|do\s+consumidor)"
    r"|\bdireito\s+(?:civil|penal|processual|administrativo|constitucional|tribut[áa]rio|trabalh\w+|empresarial|ambiental"
    r"|eleitoral|previdenci\w+|financeiro|internacional|notarial)"
    r"|\bpeti[çc][ãa]o\s+inicial|\bsenten[çc]a\b|\btransitad[oa]\s+em\s+julgado|\bacusad[oa]|\bden[úu]ncia\b"
    r"|\bju[íi]z(?:a)?\b|\bpromotor|\bdefensor|\badvogad|\bautarquia|\bdesapropria|\blegisla[çc][ãa]o|\bleis?\b\s+(?:federal|estadual|municipal)"
    r"|\bconstitucion\w+|\bpoder\s+(?:legislativo|executivo)\b|\bpol[íi]tica\s+nacional\s+d[aeo]\b|\bil[íi]cit[oa]s?\b"
    r"|\bindeniza\w+|\bresponsabilidade\s+internacional|\bsociedade\s+(?:limitada|an[ôo]nima)"
    r"|\bBNCC\b|\bBase\s+Nacional\s+Comum\s+Curricular|\bsan[çc][ãa]o\s+(?:administrativa|penal|disciplinar)"
    r"|\bajuiz\w+|\bjuizado|\bem\s+face\s+d[eao]|\blicen[çc]a\s+ambiental|\boutorga|\bmandado\s+judicial|\boficial\s+de\s+justi[çc]a"
    r"|\bjudiciais?\b|\bjur[íi]dic[oa]s?\b|\blit[íi]gio|\bimprocedente|\bprocedente\b|\bf[ée]rias\b.{0,20}\bempregad"
    r"|\bfal[êe]ncia|\brecupera[çc][ãa]o\s+judicial|\bcontrato\s+social"
    r"|\bprevidenci[áa]ri\w+|\bnexo\s+t[ée]cnico|\bfatos\s+alegados|\b[ôo]nus\s+da\s+prova"
    r"|\bprova\s+(?:pericial|testemunhal|documental|il[íi]cita)|\bprocesso\s+(?:civil|penal|administrativo|judicial|legislativo|eleitoral)"
    r"|\best[áa]gio\s+probat[óo]rio|\bconcursos\s+p[úu]blicos|\bservidores\s+p[úu]blicos"
    r"|\bnacionalidade\b|\bcasou-se|\bcasamento|\bdiv[óo]rcio|\buni[ãa]o\s+est[áa]vel|\bcart[óo]rio|\bregistro\s+civil"
    r"|\bbrasileir[oa]\s+(?:nat[oa]|naturalizad[oa])|\bher[ae]n[çc]a|\bherdeir|\btestamento|\binvent[áa]rio|\busucapi"
    r"|\bloca[çc][ãa]o\b|\blocador|\blocat[áa]ri|\bcompra\s+e\s+venda|\bm[úu]tuo|\bfian[çc]a\b|\bhipoteca|\bpenhor"
    r"|\bprescri[çc][ãa]o|\bdecad[êe]ncia|\bcuratela|\btutela\b|\bguarda\s+(?:dos\s+filhos|compartilhada|unilateral)"
    r"|\bpenas?\s+(?:restritiv|privativ)as?|\bpol[íi]tica\s+criminal"
    r"|\bseguridade\s+social|\bdoa[çc][ãa]o\s+de\s+[óo]rg[ãa]os|\btransplante")
# Vocabulário que só sugere Direito (dano, sanção, regulação...): não basta para "revisar" quando a disciplina está
# confirmada fora do Direito, mas impede o "não" quando o domínio é só provável ou desconhecido.
REGEX_TERMO_FRACO = re.compile(
    r"(?i)\bdano[s]?\b|\bsan[çc][ãa]o|\bsan[çc][õo]es\b|\binfra[çc][ãa]o|\binfra[çc][õo]es\b|\bnormativ\w+|\bregulament\w+"
    r"|\bregulat[óo]ri\w+|\bregula[çc][ãa]o\b|\bempresarial|\bempres[áa]ri[oa]"
    r"|\b[óo]rg[ãa]o\s+p[úu]blico|\badministra[çc][ãa]o\s+p[úu]blica|\bente\s+federad\w+|\bestado\s+de\s+direito"
    r"|\bcl[áa]usula|\bdisciplinar\b|\bpoder\s+p[úu]blico|\bobriga[çc][ãa]o\s+(?:de|do|da)\b|\bfiscaliza[çc][ãa]o"
    r"|\bpatrim[ôo]nio\s+cultural|\bdireitos\s+d[aeo]s?\b|\bnotifica[çc][ãa]o\s+compuls[óo]ria|(?-i:\bSUAS\b|\bLOAS\b)")
# Questão de língua portuguesa/gramática: o vocabulário jurídico dos textos-base não a torna jurídica
REGEX_LINGUA = re.compile(
    r"(?i)\b(?:adjetiv|pronome|substantiv|adv[ée]rbi|conjun[çc][ãa]o|preposi[çc][ãa]o|ora[çc][ãa]o|sintax|morfolog|"
    r"voc[áa]bulo|sublinhad|gramatic|sem[âa]ntic|figura\s+de\s+linguagem|pontua[çc][ãa]o|concord[âa]ncia|"
    r"reg[êe]ncia|crase|texto\s+\d|ortogr[áa]fic|coes[ãa]o|coer[êe]ncia)")
# Cargo cujo conteúdo é, em regra, jurídico (desempata o rótulo genérico "Conhecimentos Específicos")
REGEX_CARGO_JURIDICO = re.compile(
    r"(?i)\b(?:juiz|ju[íi]za|magistrad|procurador|promotor|defensor|advogad|delegad|"
    r"oficial\s+de\s+justi|analista\s+judici|t[ée]cnico\s+judici|assessor\s+jur[íi]dic|consultor\s+jur[íi]dic)|jur[íi]dic")

# comando de certo/errado que manda analisar o texto (gramática e interpretação), mesmo que o texto fale de lei
REGEX_COMANDO_LINGUA = re.compile(
    r"(?i)(?:aspectos|estruturas|propriedades|elementos|recursos)\s+(?:gramaticais|lingu[íi]stic[oa]s|textuais|coesivos)"
    r"|(?:ideias|sentidos|estrutura(?:s|[çc][ãa]o)?|tipologia|informa[çc][õo]es)\s.{0,60}\btexto\b|corre[çc][ãa]o\s+gramatical")
# Limiares da probabilidade do texto (enrich/texto_juridico.py), medidos em amostra lida à mão (ARQUITETURA.md, seção 34)
NAO_ATE = 0.35          # regra diz "não", mas o texto passa disto: vai para "revisar"
SIM_DESDE = 0.80        # regra em dúvida e texto acima disto: "sim"
SIM_CONTRA_ROTULO = 0.95
NAO_SEM_REGRA = 0.15    # regra em dúvida e texto abaixo disto: "não"
NAO_SEM_TERMO = 0.20    # idem, sem nenhum termo jurídico: lidas 38 até 25% em 2026-12-27, a única de Direito tinha 24%
REGRAS_SEM_TERMO = {"dominio_desconhecido", "texto_fraco"}
MIN_EVIDENCIAS = 5      # palavras conhecidas do modelo para ele dizer "não" sozinho
NAO_CURTO, MIN_EVIDENCIAS_CURTO = 0.10, 2       # questão curta ("o ponto do boxplot é"): menos palavras, mas o texto mais claro
NAO_COM_ROTULO = 0.05    # disciplina de Direito só sugerida (rótulo que vazou da seção ao lado): abaixo disto é Linux, contabilidade...
SIM_POR_TERMOS = 0.60    # "sim" só por termos soltos ("legislação", "juiz", "jurídica"): o texto precisa concordar
SIM_POR_DISCIPLINA = 0.35   # disciplina de Direito confirmada: abaixo disto é português ou economia na prova de Direito
NORMA_DUVIDOSA = 0.50    # abaixo disto a norma citada só vale se a pergunta se apoia nela (`apoiada_na_norma`)
NORMA_IMPROVAVEL = 0.04  # abaixo disto é conta ou caso clínico que cita a lei de passagem
LINGUA_DUVIDOSA = 0.50   # "gramática" com texto de Direito acima disto: vai para "revisar"
REGRAS_FINAIS = {"banca_juridica"}

# a pergunta se apoia na norma: "nos termos da Lei X", "previsto no Decreto Y", "a Lei X estabelece que"
_ANTES_DA_NORMA = re.compile(
    r"(?i)\b(?:nos\s+termos|com\s+base|base\s+legal|de\s+acordo|em\s+(?:acordo|conformidade|conson[âa]ncia|atendimento)|conforme|à\s+luz"
    r"|segundo|consoante|com\s+fundamento|na\s+forma|para\s+(?:os\s+)?(?:efeitos?|fins)|previst[oa]s?|prev[êe]|estabelecid[oa]s?|disposto|disposi[çc][õo]es"
    r"|determinad[oa]s?|definid[oa]s?|delimitad[oa]s?|princ[íi]pios?|caracter[íi]sticas?|exigid[oa]s?|institu[íi]d[oa]s?|regid[oa]s?|elencad[oa]s?|a\s+respeito|acerca|em\s+rela[çc][ãa]o|sobre|considerando"
    r"|art(?:igo)?s?\.?\s*\d+)\b[^.;]{0,60}$")
_DEPOIS_DA_NORMA = re.compile(
    r"(?i)^[^.;]{0,120}?\b(?:estabelec\w+|disp[õo]e|disciplina|define|determina|prev[êe]|institu\w+|regulament\w+|permite|veda|autoriza"
    r"|exige|considera|reconhece|elenca|explicita|assegura|garante|trata)\b")
# ato técnico abaixo da lei: citado numa questão de saúde, obra ou contabilidade não faz dela uma questão de Direito
_ATO_TECNICO = re.compile(r"(?i)^(?:resolu|portaria|instru|orienta|provimento|circular|delibera|parecer|nota\s|norma|conven|tratado|protocolo|rdc|nr"
                          r"|plano\s|regimento|c[óo]digo\s+(?:de\s+(?:[ée]tica|obras)|d[eoa]s?\s+(?!(?:processo|defesa|tr[âa]nsito)\b)[a-zà-ú]))")

_LEIA_O_TEXTO = re.compile(r"(?i)^\W*(?:leia|observe|considere)\s+(?:o|os|a)\s+(?:texto|trecho|charge|tirinha)")


def apoiada_na_norma(texto):
    """A pergunta trata do que uma lei diz (e não só a menciona de passagem num texto de outro assunto)."""
    if re.search(r"(?i)\bquando\s+(?:for\s+)?(?:pertinente|cab[íi]vel|couber|necess[áa]rio),?\s+[ao]s?\s", texto):
        return False        # "de programação de obras e considerando, quando pertinente, a Lei 14.133/2021, julgue": o item pode ser do BDI
    for m in REGEX_NORMA_CITADA.finditer(texto):
        if not _ATO_TECNICO.match(m.group(0)) and (
                _ANTES_DA_NORMA.search(texto[max(0, m.start() - 90):m.start()])
                or _DEPOIS_DA_NORMA.search(re.sub(r"^[\d./\-]+", "", texto[m.end():m.end() + 170]))):
            return True
    return False

CONFIAVEIS = {"cabecalho", "cabecalho+conteudo", "cargo", "vizinhas"}   # origens de disciplina com apoio do texto
GRUPOS_FORA_DO_DIREITO = {"linguagens", "exatas", "tecnologia", "saude", "humanas", "tecnicas", "gestao", "educacao"}


def _rotulo(disciplina_raw):
    """True/False se o rótulo da disciplina é conhecido; None se genérico ("Conhecimentos Específicos")."""
    s = " ".join((disciplina_raw or "").split()).strip(" :-–")
    if not s:
        return None
    for regex, juridica in _fgv.DISCIPLINAS:
        if regex.fullmatch(s):
            return juridica
    return None


def classificar(enunciado, alternativas, disciplina_raw=None, banca_id=None, cargos=(), disciplina=None, apoio=None,
                modelo=None):
    """(nivel, pontos, regra, motivos). `alternativas`: dict letra -> texto.
    `disciplina`: {'grupo', 'juridica', 'status', 'origem'} de `questao_disciplina`, quando existir.
    `apoio`: texto de apoio; dele só contam o comando do certo/errado e o caso hipotético (`texto_juridico.contexto`)."""
    ctx = texto_juridico.contexto(apoio)
    if REGEX_COMANDO_LINGUA.search(ctx):
        return "nao", 0, "lingua_portuguesa", ["o comando pede análise do texto"]
    enunciado = f"{ctx} {enunciado}".strip()
    alheias = texto_juridico.siglas_alheias(" ".join([enunciado, *alternativas.values()]))
    if alheias:         # "CPC 01" contábil, "inibidor da ECA": sigla de outra matéria não conta como lei
        enunciado = texto_juridico.sem_siglas(enunciado, alheias)
        alternativas = {k: texto_juridico.sem_siglas(t, alheias) for k, t in alternativas.items()}
    nivel, pontos, regra, motivos = _regras(enunciado, alternativas, disciplina_raw, banca_id, cargos, disciplina)
    if regra in REGRAS_FINAIS:
        return nivel, pontos, regra, motivos
    d = disciplina or {}
    texto = " ".join([enunciado, *alternativas.values()])
    p = texto_juridico.probabilidade(texto, REGEX_NORMA_CITADA, modelo)
    motivos = [*motivos, f"assunto parece Direito: {p:.0%}"]
    if nivel == "nao" and p >= (LINGUA_DUVIDOSA if regra == "lingua_portuguesa" else NAO_ATE):
        return "revisar", pontos, "texto_contradiz_nao", motivos
    if regra == "cita_norma":
        apoiada = p >= NORMA_IMPROVAVEL and not _LEIA_O_TEXTO.search(enunciado) and apoiada_na_norma(enunciado)
        if p >= NORMA_DUVIDOSA or apoiada:
            return nivel, pontos, regra, motivos
        return "revisar", pontos, "norma_so_mencionada", motivos
    if nivel == "sim" and p < (SIM_POR_DISCIPLINA if regra == "disciplina_juridica_confirmada" else SIM_POR_TERMOS):
        return "revisar", pontos, "texto_contradiz_sim", motivos
    if nivel == "revisar":
        fora = d.get("status") == "ok" and d.get("origem") in CONFIAVEIS and d.get("grupo") in GRUPOS_FORA_DO_DIREITO
        # o cabeçalho de outra matéria às vezes vaza da seção anterior: não proíbe o "sim", mas exige mais certeza
        if p >= (SIM_CONTRA_ROTULO if _rotulo(disciplina_raw) is False else SIM_DESDE) and not fora:
            return "sim", pontos, "assunto_juridico", motivos
        # disciplina de Direito sugerida só pelo vocabulário não segura a questão; pelo cabeçalho ou cargo, segura
        rotulo_juridico = (d.get("juridica") and d.get("origem") != "conteudo") or _rotulo(disciplina_raw) is True
        sabe = texto_juridico.evidencias(texto)
        ate = NAO_COM_ROTULO if rotulo_juridico else NAO_SEM_TERMO if regra in REGRAS_SEM_TERMO else NAO_SEM_REGRA
        if p < ate and sabe >= (MIN_EVIDENCIAS if p < NAO_SEM_REGRA else 2 * MIN_EVIDENCIAS) or \
                p < NAO_CURTO and not rotulo_juridico and sabe >= MIN_EVIDENCIAS_CURTO:
            return "nao", pontos, "assunto_fora_do_direito", motivos
    return nivel, pontos, regra, motivos


def _regras(enunciado, alternativas, disciplina_raw, banca_id, cargos, disciplina):
    """A decisão só por regras: norma citada, disciplina e vocabulário."""
    if banca_id in BANCAS_SO_JURIDICAS:
        return "sim", 0, "banca_juridica", ["prova só de direito"]
    q = {"enunciado": enunciado, "alternativas": alternativas, "disciplina": disciplina_raw or "",
         "disciplina_juridica": None}          # só o conteúdo; o rótulo é aplicado abaixo
    _fgv.classificar_lei(q)
    pontos, motivos = q["pontuacao_lei"], list(q["motivos_lei"])
    texto = " ".join([enunciado, *alternativas.values()])
    norma = REGEX_NORMA_CITADA.search(texto)
    termos = {m.group(0).lower() for m in REGEX_TERMO_JURIDICO.finditer(texto)}
    termo = REGEX_TERMO_JURIDICO.search(texto)
    cargo_jur = any(REGEX_CARGO_JURIDICO.search(c or "") for c in cargos)
    d = disciplina or {}
    confirmada = d.get("status") == "ok" and d.get("origem") in CONFIAVEIS
    grupo = d.get("grupo")

    if q["leis"] or q["sumulas"] or norma:
        if norma:
            motivos.append(f"cita norma: {norma.group(0)[:60]}")
        return "sim", pontos, "cita_norma", motivos
    if confirmada and d.get("juridica"):
        return "sim", pontos, "disciplina_juridica_confirmada", [*motivos, f"disciplina {d.get('id') or ''} confirmada pelo texto"]

    if REGEX_LINGUA.search(enunciado) and grupo in (None, "linguagens") and len(termos) <= 1:
        return "nao", pontos, "lingua_portuguesa", motivos     # gramática que só menciona um termo ("sobre o crime")
    if termo:       # toca o Direito sem citar norma: nunca "não"
        motivos.append(f"termo jurídico: {termo.group(0)[:40]}")
        if _rotulo(disciplina_raw) is True and not (confirmada and grupo in GRUPOS_FORA_DO_DIREITO):
            return "sim", pontos, "disciplina_juridica+termo", motivos      # cabeçalho e texto concordam
        # 2 termos distintos bastam; se o texto sugere outra disciplina (mesmo sem confirmar), 3
        if len(termos) >= (3 if grupo in GRUPOS_FORA_DO_DIREITO else 2):
            motivos.append(f"{len(termos)} termos jurídicos distintos")
            return "sim", pontos, "termos_juridicos", motivos
        # um termo + vocabulário só basta quando nenhuma outra disciplina foi sugerida (censo do IBGE, SRE de portal
        # previdenciário e relatório de auditoria passavam por aqui)
        if cargo_jur and pontos >= 2 and grupo not in GRUPOS_FORA_DO_DIREITO:
            return "sim", pontos, "texto+cargo_juridico", motivos
        if pontos >= 3 and grupo not in GRUPOS_FORA_DO_DIREITO:
            return "sim", pontos, "texto", motivos
        return "revisar", pontos, "termo_juridico_sem_norma", motivos

    # sem norma e sem termo jurídico forte: "não" só com evidência de que o assunto é outro
    if pontos >= 3:
        return "revisar", pontos, "vocabulario_juridico_sem_termo_forte", motivos
    if REGEX_LINGUA.search(enunciado) and grupo in (None, "linguagens"):
        return "nao", pontos, "lingua_portuguesa", motivos         # só se outra disciplina não foi sugerida
    fraco = REGEX_TERMO_FRACO.search(texto)
    if _rotulo(disciplina_raw) is False and not fraco and not confirmada and not d.get("juridica"):
        return "nao", pontos, "disciplina_nao_juridica", motivos    # cabeçalho fora do Direito e nenhum sinal jurídico
    if grupo in GRUPOS_FORA_DO_DIREITO and confirmada:
        return "nao", pontos, "disciplina_fora_do_direito", motivos     # confirmada pelo texto: certeza
    if d.get("juridica") and not confirmada:
        return "revisar", pontos, "disciplina_juridica_sugerida", motivos
    if fraco:
        motivos.append(f"vocabulário que sugere Direito: {fraco.group(0)[:40]}")
        return "revisar", pontos, "vocabulario_fraco", motivos
    if grupo in GRUPOS_FORA_DO_DIREITO and d.get("status") in ("ok", "revisar"):
        return "nao", pontos, "sem_sinal_juridico+dominio_provavel", motivos
    if pontos >= 1:
        return "revisar", pontos, "texto_fraco", motivos
    if _e_ingles(texto):
        return "nao", pontos, "lingua_inglesa", motivos
    if _e_espanhol(texto):
        return "nao", pontos, "lingua_espanhola", motivos
    return "revisar", pontos, "dominio_desconhecido", [*motivos, "nenhuma disciplina reconhecida e nenhum sinal jurídico"]


def _e_ingles(texto):
    """Questão de Língua Inglesa: mais palavras funcionais do inglês que do português."""
    palavras = re.findall(r"[a-zà-ú]+", texto.lower())
    if len(palavras) < 8:
        return False
    en = sum(p in {"the", "of", "and", "to", "is", "in", "that", "it", "with", "as", "was", "for", "are", "which"} for p in palavras)
    pt = sum(p in {"de", "da", "do", "que", "em", "para", "com", "uma", "os", "as", "um", "não", "se", "por"} for p in palavras)
    return en >= 2 * max(pt, 1)


def _e_espanhol(texto):
    """Questão de Língua Espanhola: palavras funcionais que o português não tem."""
    palavras = re.findall(r"[a-zà-úñ]+", texto.lower())
    es = sum(p in {"el", "la", "los", "las", "y", "en", "del", "una", "con", "es", "al", "lo", "su", "por"} for p in palavras)
    pt = sum(p in {"o", "os", "a", "as", "e", "em", "do", "da", "uma", "com", "é", "ao", "não"} for p in palavras)
    return len(palavras) >= 8 and es >= 3 and es >= 2 * max(pt, 1)


def _classificar_item(args):
    return classificar(*args)


def classificar_banco(caminho_db, refazer=True, log=print):
    """Classifica todas as questões do banco e grava em `questao_juridica`. Devolve contagens.
    Rode `classificar-disciplinas` antes: a classificação usa a disciplina de cada questão."""
    con = sqlite3.connect(str(caminho_db))
    con.row_factory = sqlite3.Row
    con.executescript(ESQUEMA)
    ja = set() if refazer else {r[0] for r in con.execute(
        "SELECT questao_id FROM questao_juridica WHERE versao=?", (VERSAO,))}
    bancas = {}
    for r in con.execute("""SELECT a.questao_id, c.banca_id FROM aplicacao a
                            JOIN caderno k ON k.id = a.caderno_id JOIN concurso c ON c.id = k.concurso_id"""):
        bancas.setdefault(r["questao_id"], r["banca_id"])
    alts = {}
    for r in con.execute("SELECT questao_id, ordem, texto FROM alternativa ORDER BY questao_id, ordem"):
        alts.setdefault(r["questao_id"], {})[chr(65 + r["ordem"])] = r["texto"]
    cargos = {}
    for r in con.execute("""SELECT a.questao_id, g.nome FROM aplicacao a JOIN caderno k ON k.id = a.caderno_id
                            JOIN cargo g ON g.id = k.cargo_id"""):
        cargos.setdefault(r["questao_id"], set()).add(r["nome"])
    discs = {}
    if con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_disciplina'").fetchone():
        for r in con.execute("""SELECT x.questao_id, x.disciplina_id AS id, x.status, x.origem, d.grupo, d.juridica
                                FROM questao_disciplina x LEFT JOIN disciplina d ON d.id = x.disciplina_id"""):
            discs[r["questao_id"]] = {"id": r["id"], "status": r["status"], "origem": r["origem"],
                                      "grupo": r["grupo"], "juridica": bool(r["juridica"])}
    contagem = {n: 0 for n in NIVEIS}
    qs = [q for q in con.execute("SELECT id, enunciado, texto_apoio, disciplina_raw FROM questao").fetchall()
          if q["id"] not in ja]
    decisoes = mapear(_classificar_item, [
        (q["enunciado"], alts.get(q["id"], {}), q["disciplina_raw"], bancas.get(q["id"]),
         tuple(cargos.get(q["id"], ())), discs.get(q["id"]), q["texto_apoio"]) for q in qs])
    for q, (nivel, pontos, regra, motivos) in zip(qs, decisoes):
        con.execute("INSERT OR REPLACE INTO questao_juridica VALUES (?,?,?,?,?,?)",
                    (q["id"], nivel, pontos, regra, json.dumps(motivos, ensure_ascii=False), VERSAO))
        contagem[nivel] += 1
    con.commit()
    con.close()
    return contagem
