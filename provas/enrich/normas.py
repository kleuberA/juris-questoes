"""Normas e dispositivos (artigo, parágrafo, inciso, alínea, súmula) que cada questão CITA.

Etapa 1 do detector de artigos: só o que está escrito no texto. Inferir o artigo de uma questão que não
o cita (a maioria) fica para as etapas seguintes (texto das leis + busca). Medido no banco: só ~9% das
questões jurídicas citam artigo; ~45% citam só a lei.

Tabelas:
  norma                catálogo; id estável: 'cf:1988', 'lei:8112:1990', 'dl:2848:1940', 'lc:101:2000',
                       'res:cnj:125:2010', 'sv:13', 'sumula:stj:7'; genéricas sem texto federal único:
                       'ce:rio-janeiro' (Constituição Estadual), 'ri:alerj', 'lo:municipio-sao-paulo'...
  questao_dispositivo  uma linha por dispositivo citado: onde apareceu (enunciado, apoio, alternativa e se é a
                       correta), de onde veio a norma (origem), confiança, status e o trecho que prova
  questao_norma        resumo por norma: artigos citados, melhor origem, maior confiança

De onde vem a norma de um artigo (origem), da mais para a menos confiável:
  explicita            "art. 5º, LXIII, da CF", "§ 1º do art. 17-B da Lei nº 8.429/1992"
  antes                "Lei nº 5.010/1966, art. 62", "CF, art. 5º"
  lista                "arts. 15 e 16, ambos da Lei nº 10.826/03": o 15 herda do 16
  anafora              "art. 68 do referido diploma": a última norma do mesmo tipo citada antes
  norma_do_enunciado   o artigo não diz de onde é e o enunciado cita uma só norma       -> revisar
  unica_da_questao     idem, a questão inteira cita uma só norma                       -> revisar
  sem_norma            nenhuma pista (norma_id NULL)                                     -> revisar
Só as quatro primeiras dão `ok`: nas outras o artigo é de fato citado, mas a norma é um palpite
("a Lei 9.983/2000 introduziu no artigo 168-A" é do Código Penal, não da 9.983).
"""
import json
import re
from re import _parser
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from ..core.paralelo import mapear
from .texto_juridico import contexto, sem_siglas, siglas_alheias

VERSAO = 4

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_dispositivo (
  questao_id TEXT NOT NULL REFERENCES questao(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,
  norma_id TEXT,                      -- NULL: artigo sem norma identificável
  artigo TEXT, paragrafo TEXT, inciso TEXT, alinea TEXT,   -- paragrafo: '1', 'unico', 'caput'
  parte TEXT NOT NULL,                -- enunciado | apoio | alternativa
  alternativa INTEGER,                -- ordem canônica da alternativa (parte = alternativa)
  papel TEXT NOT NULL,                -- enunciado | apoio | correta | distrator | alternativa (sem gabarito)
  origem TEXT NOT NULL, confianca REAL NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('ok','revisar')),
  trecho TEXT NOT NULL, versao INTEGER NOT NULL,
  PRIMARY KEY (questao_id, seq)
);
CREATE INDEX IF NOT EXISTS ix_dispositivo_norma ON questao_dispositivo (norma_id, artigo);
CREATE TABLE IF NOT EXISTS questao_norma_papel (     -- onde cada norma citada aparece (o mais forte)
  questao_id TEXT NOT NULL REFERENCES questao(id) ON DELETE CASCADE,
  norma_id TEXT NOT NULL,
  papel TEXT NOT NULL,                -- enunciado | apoio | correta | alternativa (sem gabarito) | distrator
  PRIMARY KEY (questao_id, norma_id)
);
"""

CONFIANCA = {"explicita": 0.97, "antes": 0.93, "lista": 0.93, "anafora": 0.85,
             "norma_do_enunciado": 0.7, "unica_da_questao": 0.6, "sem_norma": 0.0}
ORIGENS_OK = {"explicita", "antes", "lista", "anafora"}

# ------------------------------------------------------------------ catálogo ---
# (id, nome, sigla, regex do nome (sem caixa), regex da sigla (com caixa) ou None)
_A = r"[àa]"
CATALOGO = [
    ("cf:1988", "Constituição da República Federativa do Brasil de 1988", "CF/88",
     r"(?:Constitui[çc][ãa]o\s+(?:Federal|da\s+Rep[úu]blica(?:\s+Federativa\s+do\s+Brasil)?|Brasileira|do\s+Brasil)"
     r"(?:\s*(?:de\s+|/\s*)(?:19)?88\b)?|Carta\s+(?:Magna|Pol[íi]tica|Constitucional)(?:\s+de\s+1988)?|Lei\s+Maior"
     r"|texto\s+constitucional"
     # "Constituição" sozinha só com maiúscula ("a constituição de uma coletividade" não é norma)
     r"|(?<!Comiss[ãa]o de )\b(?-i:Constitui[çc][ãa]o)\b(?!\s+(?:Estadual|Federal|Brasileira|do\s+Estado|e\s+Justi|d[oa]\s+[A-ZÀ-Ú])))"
     r"(?!\s*(?:de\s+|/\s*)(?:1824|1891|1934|1937|1946|1967|1969)\b)",          # constituições anteriores
     r"\b(?:CRFB|CF)(?:\s*/\s*(?:19)?88)?\b|\bCR\s*/\s*(?:19)?88\b"),
    ("adct:1988", "Ato das Disposições Constitucionais Transitórias", "ADCT",
     r"Ato\s+das\s+Disposi[çc][õo]es\s+Constitucionais\s+Transit[óo]rias", r"\bADCT\b"),
    ("lei:10406:2002", "Código Civil", "CC",
     r"C[óo]digo\s+Civil(?:\s+Brasileiro)?(?:\s+de\s+2002)?(?!\s+de\s+1916)", r"\bCC(?:\s*/\s*(?:20)?02)?\b(?!\s*/)"),
    ("lei:3071:1916", "Código Civil de 1916", "CC/16", r"C[óo]digo\s+Civil\s+de\s+1916", r"\bCC\s*/\s*(?:19)?16\b"),
    ("lei:13105:2015", "Código de Processo Civil", "CPC",
     r"C[óo]digo\s+de\s+Processo\s+Civil(?:\s+de\s+2015)?(?!\s+de\s+1973)", r"\bCPC(?:\s*/\s*(?:20)?15)?\b(?!\s*/)"),
    ("lei:5869:1973", "Código de Processo Civil de 1973", "CPC/73",
     r"C[óo]digo\s+de\s+Processo\s+Civil\s+de\s+1973", r"\bCPC\s*/\s*(?:19)?73\b"),
    ("dl:2848:1940", "Código Penal", "CP", r"C[óo]digo\s+Penal(?:\s+Brasileiro)?(?!\s+Militar)", r"\bCP\b"),
    ("dl:3689:1941", "Código de Processo Penal", "CPP", r"C[óo]digo\s+de\s+Processo\s+Penal(?!\s+Militar)", r"\bCPP\b"),
    ("dl:1001:1969", "Código Penal Militar", "CPM", r"C[óo]digo\s+Penal\s+Militar", r"\bCPM\b"),
    ("dl:1002:1969", "Código de Processo Penal Militar", "CPPM", r"C[óo]digo\s+de\s+Processo\s+Penal\s+Militar", r"\bCPPM\b"),
    ("lei:8078:1990", "Código de Defesa do Consumidor", "CDC",
     r"C[óo]digo\s+(?:de\s+(?:Prote[çc][ãa]o\s+e\s+)?Defesa\s+do|do)\s+Consumidor", r"\bCDC\b"),
    ("lei:9503:1997", "Código de Trânsito Brasileiro", "CTB",
     r"C[óo]digo\s+(?:de\s+Tr[âa]nsito(?:\s+Brasileiro)?|Nacional\s+de\s+Tr[âa]nsito)", r"\bCTB\b"),
    ("dl:5452:1943", "Consolidação das Leis do Trabalho", "CLT", r"Consolida[çc][ãa]o\s+das\s+Leis\s+do\s+Trabalho", r"\bCLT\b"),
    ("lei:5172:1966", "Código Tributário Nacional", "CTN", r"C[óo]digo\s+Tribut[áa]rio\s+Nacional", r"\bCTN\b"),
    ("lei:8069:1990", "Estatuto da Criança e do Adolescente", "ECA",
     r"Estatuto\s+da\s+Crian[çc]a\s+e\s+do\s+Adolescente", r"\bECA\b"),
    ("lei:8906:1994", "Estatuto da Advocacia e da OAB", "EAOAB",
     r"Estatuto\s+(?:da\s+Advocacia(?:\s+e\s+da\s+(?:OAB|Ordem\s+dos\s+Advogados\s+do\s+Brasil))?"
     r"|da\s+(?:OAB|Ordem\s+dos\s+Advogados\s+do\s+Brasil))", r"\bEAOAB\b"),
    ("res:cfoab:2:2015", "Código de Ética e Disciplina da OAB", "CED",
     r"C[óo]digo\s+de\s+[ÉE]tica\s+e\s+Disciplina(?:\s+da\s+(?:OAB|Advocacia|Ordem\s+dos\s+Advogados\s+do\s+Brasil))?"
     r"|C[óo]digo\s+de\s+[ÉE]tica\s+da\s+(?:Advocacia|OAB)", r"\bCED\b"),
    ("rg:eaoab:1994", "Regulamento Geral do Estatuto da Advocacia e da OAB", "RGEAOAB",
     r"Regulamento\s+Geral\s+d[oa]\s+(?:Estatuto\s+da\s+Advocacia(?:\s+e\s+da\s+OAB)?|OAB|Ordem\s+dos\s+Advogados\s+do\s+Brasil)",
     None),
    ("lei:10826:2003", "Estatuto do Desarmamento", None, r"Estatuto\s+do\s+Desarmamento", None),
    ("lei:10741:2003", "Estatuto da Pessoa Idosa", None, r"Estatuto\s+(?:da\s+Pessoa\s+Idosa|do\s+Idoso)", None),
    ("lei:13146:2015", "Estatuto da Pessoa com Deficiência", "LBI",
     r"Estatuto\s+da\s+Pessoa\s+com\s+Defici[êe]ncia|Lei\s+Brasileira\s+de\s+Inclus[ãa]o(?:\s+da\s+Pessoa\s+com\s+Defici[êe]ncia)?",
     r"\bLBI\b"),
    ("lei:8112:1990", "Regime Jurídico dos Servidores Públicos Civis da União", None,
     r"(?:Estatuto|Regime\s+Jur[íi]dico(?:\s+[ÚU]nico)?)\s+dos\s+Servidores\s+P[úu]blicos\s+(?:Civis\s+)?(?:da\s+Uni[ãa]o|Federais)",
     None),
    ("dl:4657:1942", "Lei de Introdução às Normas do Direito Brasileiro", "LINDB",
     rf"Lei\s+de\s+Introdu[çc][ãa]o\s+{_A}s\s+Normas\s+do\s+Direito\s+Brasileiro|Lei\s+de\s+Introdu[çc][ãa]o\s+ao\s+C[óo]digo\s+Civil",
     r"\b(?:LINDB|LICC)\b"),
    ("dl:3688:1941", "Lei das Contravenções Penais", "LCP", r"Lei\s+d[ae]s?\s+Contraven[çc][õo]es\s+Penais", r"\bLCP\b"),
    ("lei:6830:1980", "Lei de Execução Fiscal", "LEF",
     r"Lei\s+(?:de\s+Execu[çc][ãa]o|das\s+Execu[çc][õo]es)\s+Fisca(?:l|is)", r"\bLEF\b"),
    ("lei:7347:1985", "Lei da Ação Civil Pública", "LACP", r"Lei\s+da\s+A[çc][ãa]o\s+Civil\s+P[úu]blica", r"\bLACP\b"),
    ("lei:12016:2009", "Lei do Mandado de Segurança", None, r"Lei\s+do\s+Mandado\s+de\s+Seguran[çc]a", None),
    ("lei:8072:1990", "Lei dos Crimes Hediondos", None, r"Lei\s+dos\s+Crimes\s+Hediondos", None),
    ("lei:11101:2005", "Lei de Falências e Recuperação de Empresas", None,
     r"Lei\s+de\s+(?:Fal[êe]ncias|Recupera[çc][ãa]o\s+(?:Judicial|de\s+Empresas))"
     r"(?:\s+e\s+(?:de\s+)?(?:Recupera[çc][ãa]o(?:\s+(?:Judicial|de\s+Empresas))?|Fal[êe]ncias))?", None),
    ("lei:8245:1991", "Lei do Inquilinato", None, r"Lei\s+do\s+Inquilinato", None),
    ("lei:12846:2013", "Lei Anticorrupção", None, r"Lei\s+Anticorrup[çc][ãa]o", None),
    ("lei:12965:2014", "Marco Civil da Internet", None, r"Marco\s+Civil\s+da\s+Internet", None),
    ("lei:13303:2016", "Lei das Estatais", None, r"Lei\s+das\s+Estatais", None),
    ("lei:9307:1996", "Lei de Arbitragem", None, r"Lei\s+de\s+Arbitragem", None),
    ("lei:6015:1973", "Lei de Registros Públicos", "LRP", r"Lei\s+de\s+Registros\s+P[úu]blicos", r"\bLRP\b"),
    ("lei:9455:1997", "Lei de Tortura", None, r"Lei\s+(?:de|da)\s+Tortura", None),
    ("lei:9605:1998", "Lei de Crimes Ambientais", None, r"Lei\s+(?:de|dos)\s+Crimes\s+Ambientais", None),
    ("lei:12850:2013", "Lei das Organizações Criminosas", None, r"Lei\s+(?:de|das)\s+Organiza[çc][õo]es\s+Criminosas", None),
    ("lei:9784:1999", "Lei do Processo Administrativo Federal", None,
     r"Lei\s+(?:do|de)\s+Processo\s+Administrativo(?:\s+Federal)?", None),
    ("lei:13964:2019", "Pacote Anticrime", None, r"Pacote\s+Anticrime", None),
    ("lei:6815:1980", "Estatuto do Estrangeiro (revogado)", None, r"Estatuto\s+do\s+Estrangeiro", None),
    ("lei:13445:2017", "Lei de Migração", None, r"Lei\s+de\s+Migra[çc][ãa]o", None),
    ("lei:6404:1976", "Lei das Sociedades por Ações", None,
     r"Lei\s+das\s+(?:Sociedades\s+(?:por\s+A[çc][õo]es|An[ôo]nimas)|S\.\s?A\.)", None),
    ("lei:7210:1984", "Lei de Execução Penal", "LEP", r"Lei\s+de\s+Execu[çc][ãa]o\s+Penal", r"\bLEP\b"),
    ("lei:8429:1992", "Lei de Improbidade Administrativa", "LIA", r"Lei\s+de\s+Improbidade(?:\s+Administrativa)?", r"\bLIA\b"),
    ("lei:14133:2021", "Lei de Licitações e Contratos Administrativos", "NLLC",
     r"(?:Nova\s+)?Lei\s+de\s+Licita[çc][õo]es(?:\s+e\s+Contratos(?:\s+Administrativos)?)?", r"\bNLLC\b"),
    ("lc:101:2000", "Lei de Responsabilidade Fiscal", "LRF", r"Lei\s+de\s+Responsabilidade\s+Fiscal", r"\bLRF\b"),
    ("lei:12527:2011", "Lei de Acesso à Informação", "LAI", rf"Lei\s+de\s+Acesso\s+{_A}\s+Informa[çc][ãa]o", r"\bLAI\b"),
    ("lei:13709:2018", "Lei Geral de Proteção de Dados Pessoais", "LGPD",
     r"Lei\s+Geral\s+de\s+Prote[çc][ãa]o\s+de\s+Dados(?:\s+Pessoais)?", r"\bLGPD\b"),
    ("lc:35:1979", "Lei Orgânica da Magistratura Nacional", "LOMAN",
     r"Lei\s+Org[âa]nica\s+da\s+Magistratura(?:\s+Nacional)?", r"\bLOMAN\b"),
    ("lei:11340:2006", "Lei Maria da Penha", None, r"Lei\s+Maria\s+da\s+Penha", None),
    ("lei:11343:2006", "Lei de Drogas", None, r"Lei\s+(?:de\s+Drogas|Antidrogas)", None),
    ("lei:13869:2019", "Lei de Abuso de Autoridade", None, r"Lei\s+de\s+Abuso\s+de\s+Autoridade", None),
    ("lei:9099:1995", "Lei dos Juizados Especiais Cíveis e Criminais", None,
     r"Lei\s+dos\s+Juizados\s+Especiais(?:\s+C[íi]veis\s+e\s+Criminais)?", None),
    ("lei:9394:1996", "Lei de Diretrizes e Bases da Educação Nacional", "LDB",
     r"Lei\s+de\s+Diretrizes\s+e\s+Bases(?:\s+da\s+Educa[çc][ãa]o(?:\s+Nacional)?)?", r"\bLDB(?:EN)?\b"),
    ("lei:4737:1965", "Código Eleitoral", None, r"C[óo]digo\s+Eleitoral", None),
    ("lei:12651:2012", "Código Florestal", None,
     r"C[óo]digo\s+Florestal|Lei\s+de\s+Prote[çc][ãa]o\s+da\s+Vegeta[çc][ãa]o\s+Nativa", None),
    ("lei:10257:2001", "Estatuto da Cidade", None, r"Estatuto\s+da\s+Cidade", None),
    ("lei:12288:2010", "Estatuto da Igualdade Racial", None, r"Estatuto\s+da\s+Igualdade\s+Racial", None),
    ("lei:9474:1997", "Estatuto dos Refugiados", None, r"Estatuto\s+dos\s+Refugiados", None),
    ("lc:123:2006", "Estatuto Nacional da Microempresa e da Empresa de Pequeno Porte", None,
     r"Estatuto\s+Nacional\s+da\s+Microempresa(?:\s+e\s+da\s+Empresa\s+de\s+Pequeno\s+Porte)?", None),
    ("lei:7565:1986", "Código Brasileiro de Aeronáutica", None, r"C[óo]digo\s+Brasileiro\s+de\s+Aeron[áa]utica", None),
    ("lei:8080:1990", "Lei Orgânica da Saúde", None, r"Lei\s+Org[âa]nica\s+da\s+Sa[úu]de", None),
    ("lei:8742:1993", "Lei Orgânica da Assistência Social", "LOAS", r"Lei\s+Org[âa]nica\s+da\s+Assist[êe]ncia\s+Social", r"\bLOAS\b"),
    ("lei:8625:1993", "Lei Orgânica Nacional do Ministério Público", None,
     r"Lei\s+Org[âa]nica\s+Nacional\s+do\s+Minist[ée]rio\s+P[úu]blico", None),
    ("dec:678:1992", "Convenção Americana sobre Direitos Humanos (Pacto de São José da Costa Rica)", "CADH",
     r"Conven[çc][ãa]o\s+Americana(?:\s+(?:sobre|de|dos)\s+Direitos\s+Humanos)?"
     r"|Conven[çc][ãa]o\s+Interamericana\s+(?:sobre|de|dos)\s+Direitos\s+Humanos|Pacto\s+de\s+S[ãa]o\s+Jos[ée](?:\s+da\s+Costa\s+Rica)?",
     r"\bCADH\b"),
    ("dec:592:1992", "Pacto Internacional sobre Direitos Civis e Políticos", "PIDCP",
     r"Pacto\s+(?:Internacional\s+)?(?:sobre|dos|de)\s+Direitos\s+Civis\s+e\s+Pol[íi]ticos", r"\bPIDCP\b"),
    ("dec:591:1992", "Pacto Internacional sobre Direitos Econômicos, Sociais e Culturais", "PIDESC",
     r"Pacto\s+(?:Internacional\s+)?(?:sobre|dos|de)\s+Direitos\s+Econ[ôo]micos,?\s+Sociais\s+e\s+Culturais", r"\bPIDESC\b"),
    ("dec:4388:2002", "Estatuto de Roma do Tribunal Penal Internacional", None, r"Estatuto\s+de\s+Roma", None),
    ("dec:1973:1996", "Convenção de Belém do Pará", None,
     r"Conven[çc][ãa]o\s+(?:de\s+Bel[ée]m\s+do\s+Par[áa]|Interamericana\s+para\s+Prevenir,\s+Punir\s+e\s+Erradicar"
     r"\s+a\s+Viol[êe]ncia\s+contra\s+a\s+Mulher)", None),
    ("dec:6949:2009", "Convenção sobre os Direitos das Pessoas com Deficiência", None,
     r"Conven[çc][ãa]o\s+(?:Internacional\s+)?sobre\s+os\s+Direitos\s+das\s+Pessoas\s+com\s+Defici[êe]ncia", None),
    ("dudh:1948", "Declaração Universal dos Direitos Humanos", "DUDH",
     r"Declara[çc][ãa]o\s+Universal\s+dos\s+Direitos\s+Humanos", r"\bDUDH\b"),
]
# leis citadas quase sempre só pelo número: dão nome à norma e o ano quando a questão o omite
NOMES_POR_NUMERO = {
    "lei:9784:1999": "Lei do Processo Administrativo Federal", "lei:4320:1964": "Normas Gerais de Direito Financeiro",
    "lei:6015:1973": "Lei de Registros Públicos", "lei:7347:1985": "Lei da Ação Civil Pública",
    "lei:12016:2009": "Lei do Mandado de Segurança", "lei:11101:2005": "Lei de Falências e Recuperação de Empresas",
    "lei:8245:1991": "Lei do Inquilinato", "lei:8213:1991": "Planos de Benefícios da Previdência Social",
    "lei:8212:1991": "Plano de Custeio da Seguridade Social", "lei:8072:1990": "Lei dos Crimes Hediondos",
    "lei:12850:2013": "Lei das Organizações Criminosas", "lei:9605:1998": "Lei de Crimes Ambientais",
    "lei:6938:1981": "Política Nacional do Meio Ambiente", "lei:12965:2014": "Marco Civil da Internet",
    "lei:13964:2019": "Pacote Anticrime", "lei:8137:1990": "Crimes contra a Ordem Tributária",
    "lei:9296:1996": "Lei de Interceptação Telefônica", "lei:9455:1997": "Lei de Tortura",
    "lei:7716:1989": "Crimes de Preconceito de Raça ou de Cor", "lei:9868:1999": "Lei da ADI e da ADC",
    "lei:9882:1999": "Lei da ADPF", "lei:13140:2015": "Lei de Mediação", "lei:9307:1996": "Lei de Arbitragem",
    "lei:13467:2017": "Reforma Trabalhista", "lei:6404:1976": "Lei das Sociedades por Ações",
    "lei:8987:1995": "Lei de Concessões", "lei:11079:2004": "Lei das Parcerias Público-Privadas",
    "lei:12846:2013": "Lei Anticorrupção", "lei:13303:2016": "Lei das Estatais",
    "lei:13019:2014": "Marco Regulatório das Organizações da Sociedade Civil",
    "lei:8666:1993": "Lei de Licitações (revogada)", "lei:12594:2012": "Lei do SINASE",
    "lei:14344:2022": "Lei Henry Borel", "lei:14230:2021": "Reforma da Lei de Improbidade",
    "lei:9514:1997": "Alienação Fiduciária de Imóveis", "lei:14112:2020": "Reforma da Lei de Falências",
    "lei:9492:1997": "Lei de Protesto de Títulos", "lei:10520:2002": "Lei do Pregão",
    "lei:12305:2010": "Política Nacional de Resíduos Sólidos", "lei:9433:1997": "Política Nacional de Recursos Hídricos",
    "lei:9985:2000": "Sistema Nacional de Unidades de Conservação", "lei:9279:1996": "Lei de Propriedade Industrial",
    "lei:9610:1998": "Lei de Direitos Autorais", "lei:9494:1997": "Tutela Antecipada contra a Fazenda Pública",
    "lei:11417:2006": "Lei da Súmula Vinculante", "lei:8038:1990": "Processos perante o STJ e o STF",
    "ec:45:2004": "Reforma do Judiciário",
}

# Famílias sem um texto único (cada estado/órgão tem o seu): "Constituição do Estado do Tocantins",
# "Regimento Interno da Alerj", "Código de Ética Médica". O id leva o resto do nome.
_CAUDA = (r"((?:(?:\s+(?:d[aoe]s?|para|sobre))?\s+(?!(?:Lei\b|C[óo]digo|Constitui|Estatuto|Regimento|Conven|Pacto))"
          r"[A-ZÀ-Ú][\wÀ-ú/\-]*){0,8})")
# Nome próprio começa com maiúscula ("código de Hamming" não é norma).
FAMILIAS = [
    ("ce", r"Constitui[çc][ãa]o\s+Estadual" + _CAUDA),
    ("ce", r"Constitui[çc][ãa]o\s+do\s+Estado" + _CAUDA),
    ("lo", r"Lei\s+Org[âa]nica" + _CAUDA),
    ("ri", r"Regimento\s+Interno" + _CAUDA),
    ("codigo-etica", r"C[óo]digo\s+de\s+(?:[ÉE]tica|Conduta)" + _CAUDA),
    ("estatuto", r"Estatuto" + _CAUDA),
    ("codigo", r"C[óo]digo" + _CAUDA),
    ("tratado", r"(?:Conven[çc][ãa]o|Pacto|Tratado)" + _CAUDA),
]
# Só contam como norma citada se um artigo apontar para elas ou se a mesma norma aparecer por extenso:
# "Curva de Possibilidades de Produção (CPP)", "PERT/CPM", "CC BY-SA", "Tratado de Psiquiatria".
SIGLAS_AMBIGUAS = {"CC", "CP", "CPP", "CPM", "CPPM", "CED", "LIA", "LEF", "LRP", "LCP", "LEP", "LBI", "LACP", "LAI"}
FAMILIAS_FRACAS = {"codigo", "estatuto", "tratado"}

# ------------------------------------------------------------- normas citadas ---
_TIPO_NUM = (r"(?P<tipo>(?i:Lei\s+Complementar(?:\s+(?:Federal|Estadual|Municipal|Distrital))?)|LC"
             r"|(?i:Decreto[\s-]*Lei)|DL|(?i:Decreto\s+Legislativo)"
             r"|(?i:Decreto(?:\s+(?:Federal|Estadual|Municipal|Distrital))?)"
             r"|(?i:Medida\s+Provis[óo]ria)|MPV?|(?i:Emenda\s+(?:Constitucional|[àa]\s+Constitui[çc][ãa]o))|EC"
             r"|(?i:Lei(?:\s+(?:Ordin[áa]ria|Federal|Estadual|Municipal|Distrital))?)"
             r"|(?i:Resolu[çc][ãa]o|Portaria|Instru[çc][ãa]o\s+Normativa|Provimento|Circular|Delibera[çc][ãa]o))")
# "nº", "n.º", "n.o" e "n.°" (o PDF troca o º), "n º", "nos", "no.", "º" sozinho
_MARCA = r"(?:[Nn]\s?(?:\.\s?)?(?:[ºo°]s?)?(?<![Nn])(?<![Nn]\s)\s*\.?\s*|[º°]\s*(?=\d))"
_NUM_ANO = r"(?P<num>\d{1,3}(?:\.\d{3})+|\d{1,6})(?:\s*/\s*(?P<ano1>\d{4}|\d{2})\b|\s*,?\s+de\s+(?:\d{1,2}\s*[ºo°]?\s+de\s+[a-zç]+\s+de\s+)?(?P<ano2>\d{4})\b)"
# o nome entre o tipo e o número: "Lei de Custeio da Previdência Social n.º 8.212/1991", "Lei do município de Maringá n.º 8.748/2010"
REGEX_NORMA_COM_NOME = re.compile(
    r"\b" + _TIPO_NUM + r"\s+(?P<nome>(?:d[aeo]s?|sobre)\s(?:(?!(?i:\b(?:lei|decreto|resolu[çc][ãa]o|portaria|art|artigo|s[úu]mula|c[óo]digo|estatuto|"
    r"constitui[çc][ãa]o|processo|edital)\b))(?:[^\d.;:,?!()\n]|\([^()\d]{2,40}\))){3,75}?)\s*,?\s*(?P<marca>" + _MARCA + r")" + _NUM_ANO)
# "as Leis nº 8.437/1992 e nº 9.494/1997", "Decretos nº 8.771/2016, nº 12.975/2026": o tipo vale para cada número da lista
REGEX_LISTA_NORMAS = re.compile(
    r"\b(?P<tipo>(?i:Leis\s+Complementares|Leis(?:\s+(?:Federais|Ordin[áa]rias|Estaduais|Municipais|Distritais))?|Decretos[\s-]*Leis?"
    r"|Decretos(?:\s+(?:Federais|Estaduais|Municipais|Distritais))?|Medidas\s+Provis[óo]rias|Emendas\s+Constitucionais"
    r"|Resolu[çc][õo]es|Portarias|Instru[çc][õo]es\s+Normativas))\s+(?P<itens>(?:(?:,|\be\b|\bou\b|\bn?as?\b|\bos?\b)?\s*(?:[A-Z]{2,9}\s+)?"
    r"(?:" + _MARCA + r")?\d[\d.]*\d\s*/\s*\d{2,4}\b\s*,?\s*){1,12})")
# o resto da lista depois da norma já lida: "Lei nº 8.666/1993 e nº 14.133/2021" (só com o "nº" repetido)
_RESTO_DA_LISTA = re.compile(r"\s*(?:,|\be\b|\bou\b)\s*(?:e\s+)?(?P<marca>" + _MARCA + r")" + _NUM_ANO)
_ITEM_DA_LISTA = re.compile(r"(?:(?P<orgao>[A-Z]{2,9})\s+)?(?P<marca>" + _MARCA + r")?" + _NUM_ANO)
_SINGULAR = (("leis complementares", "lei complementar"), ("decretos", "decreto"), ("leis", "lei"), ("medidas", "medida"), ("emendas", "emenda"),
             ("resoluções", "resolução"), ("resolucoes", "resolucao"), ("portarias", "portaria"), ("instruções", "instrução"),
             ("instrucoes", "instrucao"), ("estaduais", "estadual"), ("municipais", "municipal"), ("distritais", "distrital"))
REGEX_NORMA_NUMERADA = re.compile(
    r"\b" + _TIPO_NUM
    + r"(?P<orgao>(?:(?:\s*[-–]\s*|\s+)(?:d[oa]\s+)?(?!N[ºo°.]|[Nn][ºo°.]?\s*\d)[A-Z][A-Za-z]{1,9}\b(?:/[A-Z]{2,9}\b(?!/))?){0,2})"
    + r"(?:\s*\((?:LC|EC|MP|DL|IN|[A-Z]{2,6}(?:\s[A-Z]{2,6})?)\)(?=\s*[Nnº°]))?"
    + r"\s*,?\s*(?P<marca>" + _MARCA + r"|(?i:n[úu]mero)\s+)?"
    + r"(?P<num>\d{1,3}(?:\.\d{3})+|\d{1,6})(?!\d)(?:\s*-\s*(?P<suf>[A-Z])\b)?"
    + r"(?:\s*\([^()\n]{1,30}\))?"
    + r"(?:\s*/\s*(?P<ano1>\d{4}|\d{2})\b|\s*,?\s+de\s+(?:\d{1,2}\s*[ºo°]?\s+de\s+[a-zç]+\s+de\s+)?(?P<ano2>\d{4})\b)?")

_PREFIXO_TIPO = [("decreto legislativo", "dleg"), ("decreto-lei", "dl"), ("decreto lei", "dl"), ("decretolei", "dl"),
                 ("dl", "dl"), ("lei complementar", "lc"), ("lc", "lc"), ("decreto", "decreto"),
                 ("medida provis", "mp"), ("mp", "mp"), ("emenda", "ec"), ("ec", "ec"), ("lei", "lei"),
                 ("resolu", "res"), ("portaria", "portaria"), ("instru", "in"), ("provimento", "provimento"),
                 ("circular", "circular"), ("delibera", "deliberacao")]
_FEDERAIS_NUMERACAO_UNICA = {"lei", "lc", "dl"}     # o número sozinho identifica a norma (o ano é dedutível)

REGEX_SUMULA = re.compile(
    r"(?i:S[úu]mulas?)(?P<vinc>\s+(?i:Vinculantes?))?\s*(?:[Nn](?:[ºo°]|\.)\s*\.?\s*)?"
    r"(?P<nums>\d{1,4}(?:\s*(?:,|e)\s*\d{1,4})*)(?!\d)"
    r"(?:\s*,?\s*(?:d[oa]\s+)?(?:(?:egr[ée]gio|colendo)\s+)?(?P<trib>STF|STJ|TST|TSE|STM|TNU|TCU|(?i:Supremo\s+Tribunal\s+Federal)"
    r"|(?i:Superior\s+Tribunal\s+de\s+Justi[çc]a)|(?i:Tribunal\s+Superior\s+do\s+Trabalho)|(?i:Tribunal\s+Superior\s+Eleitoral)"
    r"|(?i:Tribunal\s+de\s+Contas\s+da\s+Uni[ãa]o)))?"
    r"|\bSV\s*(?:[Nn][ºo°.]\s*)?(?P<sv>\d{1,3})\b")
_TRIBUNAIS = {"supremo tribunal federal": "stf", "superior tribunal de justica": "stj",
              "tribunal superior do trabalho": "tst", "tribunal superior eleitoral": "tse",
              "tribunal de contas da uniao": "tcu"}

# -------------------------------------------------------------- dispositivos ---
# sufixo de artigo colado ao número ("121-A", "241- A"); "Art. 100 - A ação penal" é travessão + artigo "A"
# "5.º" e "5.o" (o Cebraspe escreve assim) e "8ª"; "art. 1852" sem o ponto do milhar é o 1.852, não o 185
_ORDINAL = r"(?:\s*\.?\s*[º°]|ª|\.?o(?![A-Za-zà-ú]))"
_NUM = (r"(?:[12]\d{3}(?![\d.]\d)|\d{1,3}(?:\.\d{3})*)(?!\d)" + _ORDINAL + r"?(?![A-Za-zà-ú])"
        r"(?:(?:-\s?|[–‑])[A-Z](?![A-Za-zà-ú]))?")
REGEX_ARTIGO = re.compile(
    r"(?<![A-Za-zà-ú])(?i:art(?:igo)?s?)\.?\s*(?P<lista>" + _NUM
    + r"(?:\s*(?P<lig>,|e|ou|ao?|at[ée])\s*(?:(?:d?[oa]\s+)?(?i:art(?:igo)?s?)\.?\s*)?" + _NUM + r")*)")
_UM_NUM = re.compile(_NUM)
_ROMANO = r"[IVXLC]{1,7}"
_ASPAS = "\"“”'‘’"
REGEX_UNIDADE = re.compile(
    r"\s*,?\s*(?P<lig>e\s+|ou\s+|a\s+|at[ée]\s+)?(?P<con>(?:n?[oa]s?|d[oa]s?|seus?|suas?)\s+)?(?:"
    r"(?P<par>(?:§§?|(?i:par[áa]grafos?))\s*(?:(?P<pn>\d{1,3})\s*" + _ORDINAL + r"?(?P<psuf>\s*-\s*[A-Z](?![a-z]))?"
    r"|(?P<pu>(?i:[úu]nico))))"
    rf"|[{_ASPAS}]?(?P<caput>(?i:caput)\b)[{_ASPAS}]?"
    r"|(?<=[,e]\s)(?P<pnb>\d{1,3})\s*" + _ORDINAL + r"?(?![\d.,]\d)"
    rf"|(?i:incisos?|inc\.)\s+(?P<inc>{_ROMANO})(?![A-Za-zà-ú])"
    rf"|(?P<incb>{_ROMANO})(?![A-Za-zà-ú\-])"
    rf"|(?i:al[íi]neas?|al\.)\s*[{_ASPAS}]?(?P<al>[a-z])[{_ASPAS}]?(?![a-zà-ú])"
    rf"|(?<=[,e]\s)[{_ASPAS}](?P<alb>[a-z])[{_ASPAS}]"
    r"|(?<=,\s)(?P<alc>[a-z])(?=\s*[,)])"          # "Art. 195, I, c, da CF": só depois de inciso (ver abaixo)
    r")")
# unidades ANTES do artigo: "§ 1º do art. 17-B", "parágrafo único do Art. 316", "inciso XXVIII do art. 7º"
REGEX_PRE = re.compile(
    r"((?:(?:§§?\s*\d{1,3}\s*\.?\s*[º°o]?|(?i:par[áa]grafos?)\s+(?:\d{1,3}\s*\.?\s*[º°o]?|(?i:[úu]nico))|(?i:caput)"
    rf"|(?i:incisos?)\s+{_ROMANO}|(?i:al[íi]neas?)\s*[{_ASPAS}]?[a-z][{_ASPAS}]?)"
    rf"(?:\s*(?:,|e|a)\s*(?:{_ROMANO}|\d{{1,3}}\s*[º°o]?)(?![A-Za-zà-ú]))*\s*,?\s*(?:d[oa]s?|n[oa]s?)\s+)+)$")
_PRE_UNIDADE = re.compile(
    r"(?P<par>§§?|(?i:par[áa]grafos?))\s*(?P<pn>\d{1,3})?\s*\.?\s*(?:[º°]|o(?![a-z]))?\s*(?P<pu>(?i:[úu]nico))?"
    rf"|(?P<caput>(?i:caput))|(?i:incisos?)\s+(?P<inc>{_ROMANO})|(?i:al[íi]neas?)\s*[{_ASPAS}]?(?P<al>[a-z])"
    rf"|(?<=[,e]\s)(?P<mais>{_ROMANO}|\d{{1,3}})")

# entre o artigo e a norma: "e seguintes", um parêntese ("Art. 304 (uso de documento falso) do CP"), o fecho de um
# parêntese ("(Art. 3 ao 25) da Convenção"), vírgula ("art. 1.025, CPC") e o conectivo ("da", "ambos do", "à")
_LIGA_DEPOIS = re.compile(
    r"(?:\s*,?\s*in\s+fine\b)?(?:\s*e\s+(?:seguintes|ss\.?))?(?:\s*\([^()\n]{1,60}\))?\s*\)?\s*,?\s*"
    r"(?:(?:(?:ambos|ambas|todos|todas)\s+)?(?:d[aoe]s?|[àa]|ao|n[oa]s?)\s+|\(\s*)?", re.I)
_EM_SEU = re.compile(r"(?:(?:em|n[oa])\s+(?:seu|sua)s?|(?:de\s+acordo\s+com|conforme|segundo)\s+(?:o\s+|a\s+)?(?:seu|sua)s?)\s+$",
                     re.I)
_ANAFORA = re.compile(
    r"\s*,?\s*(?:(?:ambos|ambas|todos|todas)\s+)?(?:(?:d[aoe]s?|n[oa]s?|[àa]|ao)\s+)?"
    r"(?:(?:referid|mencionad|citad|aludid|mesm|indicad|supracitad)[oa]s?|dest[ea]|dess[ea]|daquel[ea])\s+(?P<nome>\w+)",
    re.I)
_GAP_ANTES = re.compile(r"\s*\)?\s*(?:\([^()]{0,30}\))?\s*,?\s*\(?\s*(?:(?:em|n[oa]s?)\s+(?:(?:seu|sua|seus|suas)\s+)?)?$",
                        re.I)
# a lista que continua depois das unidades: "Arts. 23, § 4º, inciso V e 39, § 7º, da Lei", "art. 33, caput c.c 40, V da Lei"
_MAIS_UM = re.compile(r"\s*(?:,|,?\s*\be\b|,?\s*c\s*[./]?\s*c\b\.?)\s*(?P<n>" + _NUM + r")")
# a lei e, logo a seguir, o artigo transcrito: "a Lei nº 14.133/2021 preceitua que: Art. 75. É dispensável…"
_GAP_TRANSCRITO = re.compile(r"[^.;:?!\n]{0,80}?(?:\([^()\n]{1,40}\)[^.;:?!\n]{0,60}?)?\s*[:,]\s*[" + _ASPAS + r"]?\s*$")
_TRANSCRITO = re.compile(r"\s*[.\-–—]\s*[" + _ASPAS + r"]?\s*(?:\(\.{3}\)|\[\.{3}\]|\.{3})?\s*[A-ZÀ-Ú]|\s+[A-ZÀ-Ú][a-zà-ú]")
_GAP_LISTA = re.compile(r"\s*[,;]?\s*(?:e|ou|c/c\.?|n/f)?\s*(?:(?:n|d|pel)?[oa]s?\s+)?$", re.I)    # c/c: combinado com


@dataclass
class Mencao:
    """Uma norma citada no texto."""
    norma_id: str
    inicio: int
    fim: int
    texto: str
    nome: str | None = None
    fraca: bool = False         # ver SIGLAS_AMBIGUAS / FAMILIAS_FRACAS
    altera: bool = False        # citada só por ter alterado outra ("com a redação dada pela Lei X")


@dataclass
class Dispositivo:
    norma_id: str | None
    artigo: str | None
    paragrafo: str | None = None
    inciso: str | None = None
    alinea: str | None = None
    origem: str = "explicita"
    trecho: str = ""
    parte: str = "enunciado"
    alternativa: int | None = None
    papel: str = "enunciado"

    @property
    def confianca(self):
        return CONFIANCA[self.origem]

    @property
    def status(self):
        return "ok" if self.origem in ORIGENS_OK and self.norma_id else "revisar"

    def chave(self):
        return (self.norma_id, self.artigo, self.paragrafo, self.inciso, self.alinea)


@dataclass
class Resultado:
    dispositivos: list = field(default_factory=list)
    normas: dict = field(default_factory=dict)        # norma_id -> nome achado no texto (ou None)
    papel_norma: dict = field(default_factory=dict)   # norma_id -> onde aparece de mais forte (PRIORIDADE_PAPEL)

    def marcar(self, norma_id, papel):
        if PRIORIDADE_PAPEL.get(papel, 9) < PRIORIDADE_PAPEL.get(self.papel_norma.get(norma_id), 9):
            self.papel_norma[norma_id] = papel


# a lei citada no enunciado, no texto de apoio ou na alternativa certa é o assunto da questão; numa alternativa
# errada pode ser só a pegadinha ("segundo a Lei X" quando a resposta é da Lei Y)
PRIORIDADE_PAPEL = {"enunciado": 0, "apoio": 1, "correta": 2, "alternativa": 3, "distrator": 4}


# ------------------------------------------------------------------ auxiliares ---
def _sem_acento(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def _palavras_do_nome(s):
    return [p for p in re.findall(r"[a-z0-9]+", _sem_acento(s).lower())
            if p not in {"de", "da", "do", "das", "dos", "e", "para", "sobre"}]


def _slug(s):
    return "-".join(_palavras_do_nome(s)[:8])


UFS = {"ac": "acre", "al": "alagoas", "ap": "amapa", "am": "amazonas", "ba": "bahia", "ce": "ceara", "es": "espirito-santo",
       "go": "goias", "ma": "maranhao", "mt": "mato-grosso", "ms": "mato-grosso-sul", "mg": "minas-gerais", "pa": "para",
       "pb": "paraiba", "pr": "parana", "pe": "pernambuco", "pi": "piaui", "rj": "rio-janeiro", "rn": "rio-grande-norte",
       "rs": "rio-grande-sul", "ro": "rondonia", "rr": "roraima", "sc": "santa-catarina", "sp": "sao-paulo", "se": "sergipe",
       "to": "tocantins"}
_ESTADOS = sorted(UFS.values(), key=len, reverse=True)
_ORGAOS = {"tce": "tribunal-contas-estado", "tj": "tribunal-justica-estado", "mp": "ministerio-publico-estado"}
_ORGAOS_COM_ESTADO = ("tribunal-contas", "tribunal-justica", "ministerio-publico", "assembleia-legislativa")
_ASSEMBLEIAS = {"alerj": "rj", "alema": "ma", "alesp": "sp", "alego": "go", "alesc": "sc", "almg": "mg", "alepe": "pe",
                "alepa": "pa", "aleam": "am", "aleac": "ac", "alece": "ce", "alep": "pr", "aleto": "to", "alba": "ba"}
# entes inventados pelas bancas ("a Constituição do Estado Alfa") e palavras que não são nome de ninguém
_SEM_DONO = {"alfa", "beta", "gama", "delta", "omega", "sigma", "kappa", "x", "y", "z", "nesse", "neste", "desse", "deste"}
_PROFISSOES = {"psicologo": "psicologo", "psicologos": "psicologo", "assistente-social": "assistente-social",
               "assistentes-sociais": "assistente-social", "enfermagem": "enfermagem", "profissionais-enfermagem": "enfermagem",
               "contador": "contador", "nutricionista": "nutricionista", "nutricionistas": "nutricionista"}


def _dono(fam, nome):
    """O dono do texto ("Tribunal de Contas do Estado de Santa Catarina", "TCE-SC") sempre com o mesmo nome, para a mesma
    norma não aparecer dividida no mapa. '' se o dono é inventado."""
    ps = _palavras_do_nome(nome)
    if fam == "codigo-etica" and ps[:1] in (["etica"], ["conduta"]):
        ps = ps[1:]                         # "Código de Conduta Ética dos..."
    if set(ps) & _SEM_DONO and len(ps) <= 3:
        return ""
    if not ps:
        return ""
    sigla = re.fullmatch(r"(tce|tj|mp)([a-z]{2})?", ps[0])
    uf = (sigla and sigla.group(2)) or (ps[1] if sigla and len(ps) > 1 else None)
    if sigla and uf in UFS:
        ps = [*_ORGAOS[sigla.group(1)].split("-"), *UFS[uf].split("-")]
    elif ps[0] in _ASSEMBLEIAS:
        ps = ["assembleia", "legislativa", "estado", *UFS[_ASSEMBLEIAS[ps[0]]].split("-")]
    elif ps[0] in ("tcdf", "tcedf"):
        ps = ["tribunal", "contas", "distrito", "federal"]
    elif ps == ["df"]:
        ps = ["distrito", "federal"]
    dono = "-".join(ps)
    for orgao in _ORGAOS_COM_ESTADO:
        if dono.startswith(orgao + "-") and any(dono == f"{orgao}-{e}" for e in _ESTADOS):
            return dono.replace(orgao, f"{orgao}-estado", 1)
    if fam == "ce" and dono.startswith("estado-"):
        dono = dono[7:]
    if fam == "lo":
        cidade = re.sub(r"^(?:(?:prefeitura-)?municipal|municipio)-", "", dono)
        if cidade != dono and cidade:
            cidade = re.sub(r"-(?:" + "|".join(UFS) + r")$", "", cidade)
            return f"municipio-{cidade}"
        if ps[-1] in UFS and len(ps) > 1:           # "Lei Orgânica de Macaé/RJ"
            return "municipio-" + "-".join(ps[:-1])
    if fam == "codigo-etica":
        curto = re.sub(r"^(?:profissional|medico)-", "", dono)
        dono = _PROFISSOES.get(curto, dono)
    return "-".join(dono.split("-")[:8])


# nome por extenso de lei que tem número
_FAMILIA_E_LEI = {("lo", "seguridade-social"): "lei:8212:1991", ("lo", "assistencia-social"): "lei:8742:1993",
                  ("codigo", "processual-civil"): "lei:13105:2015", ("codigo", "processual-penal"): "dl:3689:1941"}
# o Código de Ética do servidor federal é o anexo do Decreto 1.171/1994
_ETICA_FEDERAL = re.compile(r"(?i)profissional\s+do\s+servidor\s+p[úu]blico\s+civil\s+do\s+poder\s+executivo\s+federal")


def _id_de_familia(fam, m):
    cauda = m.group(1) or ""
    if fam == "codigo-etica" and _ETICA_FEDERAL.search(cauda):
        return "decreto:1171:1994"
    dono = _dono(fam, cauda)
    return _FAMILIA_E_LEI.get((fam, dono)) or (f"{fam}:{dono}" if dono else fam)


def _ano4(ano):
    if not ano:
        return None
    a = int(ano)
    if len(ano) == 2:
        a += 2000 if a < 30 else 1900
    return a if 1800 <= a <= 2035 else None


def _num(n):
    """'1.962' -> '1962'; '2º-B' -> '2-B'; '5o' -> '5'."""
    n = re.sub(r"[.\s]", "", n)
    n = re.sub(r"[º°ªo]", "", n)
    return re.sub(r"[–‑]", "-", n).upper()


ROMANOS = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


def romano_para_int(r):
    total = 0
    for a, b in zip(r, r[1:] + " "):
        v = ROMANOS[a]
        total += -v if b != " " and ROMANOS[b] > v else v
    return total


def int_para_romano(n):
    out = ""
    for v, s in ((100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= v:
            out, n = out + s, n - v
    return out


def _romano_valido(r):
    return bool(r) and int_para_romano(romano_para_int(r)) == r


def _trecho_fixo(regex):
    """O maior pedaço de letras que todo casamento de `regex` tem de conter ('' se não houver). Procurar esse pedaço no
    texto é dezenas de vezes mais barato que rodar a regex, e quase nenhuma questão cita cada uma das ~100 normas."""
    melhor, atual = "", ""
    for op, valor in _parser.parse(regex.pattern, regex.flags):
        atual = atual + chr(valor) if str(op) == "LITERAL" and valor < 128 else ""
        melhor = max(melhor, atual, key=len)
    return melhor.lower() if len(melhor) > 1 else ""


def _com_trecho(regex):
    return _trecho_fixo(regex), regex


_CAT_NOME = [(i, [_com_trecho(re.compile(rn, re.I))] + ([_com_trecho(re.compile(rs))] if rs else []))
             for i, _n, _s, rn, rs in CATALOGO]
_FAM = [(f, *_com_trecho(re.compile(r))) for f, r in FAMILIAS]
NOMES = NOMES_POR_NUMERO | {i: n for i, n, *_ in CATALOGO}
SIGLAS = {i: s for i, _, s, *_ in CATALOGO if s}
_ID_POR_NUMERO = {}
for _i in NOMES:
    _p = _i.split(":")
    if len(_p) == 3 and _p[0] in _FEDERAIS_NUMERACAO_UNICA:
        _ID_POR_NUMERO[(_p[0], _p[1])] = _i


# números das leis hipotéticas das bancas (sem ano): sequências 123, 1234, 12345... e repetições 111, 1111...
_TEM_NUMERO = re.compile(r"\d")
NUMEROS_FICTICIOS = {"123", "1234", "12345", "123456", "321", "4321", "54321"} | \
    {d * k for d in "123456789" for k in (3, 4, 5)}


def _campos(m, **extra):
    """Os campos de uma norma numerada como dicionário (nem toda regex tem todos)."""
    return {"orgao": None, "suf": None, "marca": None, **m.groupdict(), **extra}


def _numeradas(texto):
    """(id, início, fim, prioridade) das normas citadas pelo número."""
    vistas = []
    for m in REGEX_NORMA_NUMERADA.finditer(texto):
        vistas.append((_id_numerado(_campos(m)), m.start(), m.end(), 1))
        fim, c = m.end(), m
        while m.group("ano1") or m.group("ano2"):
            c = _RESTO_DA_LISTA.match(texto, fim)
            if not c:
                break
            vistas.append((_id_numerado({**_campos(c), "tipo": m.group("tipo"), "orgao": m.group("orgao")}), c.start("num"), c.end(), 1))
            fim = c.end()
    for m in REGEX_NORMA_COM_NOME.finditer(texto):
        nome, tipo = m.group("nome"), m.group("tipo")
        esfera = ("municipal" if re.search(r"(?i)\bmunic[íi]pio\b", nome) else "distrital" if re.search(r"(?i)\bdistrito\s+federal\b", nome)
                  else "estadual" if re.search(r"(?i)\bestado\b", nome) else "")
        sigla = re.search(r"\b([A-Z]{3,9})\)?\s*$", nome)
        if tipo.lower().startswith(("lei", "decreto", "lc")) and "federal" not in tipo.lower():
            tipo = f"{tipo} {esfera}".strip()
        elif not sigla and _TIPO_COM_ORGAO.match(tipo):
            continue            # "Resolução do conselho n.º 5/2010": sem a sigla do órgão, outra resolução com o mesmo número se confunde
        # prioridade 0: o número diz mais que o nome ("Lei de Licitações n.º 8.666/1993")
        vistas.append((_id_numerado(_campos(m, tipo=tipo, orgao=sigla and sigla.group(1))), m.start(), m.end(), 0))
    for m in REGEX_LISTA_NORMAS.finditer(texto):
        tipo = " ".join(m.group("tipo").lower().split())
        for plural, singular in _SINGULAR:
            tipo = tipo.replace(plural, singular)
        orgao = None
        for i in _ITEM_DA_LISTA.finditer(m.group("itens")):
            orgao = i.group("orgao") or orgao           # "IN RFB nº 1.828/2018 e 2.110/2022": o órgão vale para os seguintes
            comeco = m.start() if not i.start() else m.start("itens") + i.start()
            vistas.append((_id_numerado(_campos(i, orgao=orgao, tipo=re.sub(r"decreto[\s-]*lei$", "decreto-lei", tipo))), comeco, m.start("itens") + i.end(), 1))
    return [v for v in vistas if v[0]]


_TIPO_COM_ORGAO = re.compile(r"(?i)(?:resolu|portaria|instru|provimento|circular|delibera)")


def _id_numerado(m):
    """Id da norma a partir dos campos `tipo`, `orgao`, `marca`, `num`, `suf` e `ano1`/`ano2`."""
    tipo_txt = " ".join(m["tipo"].lower().split())
    tipo = next(t for p, t in _PREFIXO_TIPO if tipo_txt.startswith(p))
    if tipo_txt == "mp" or tipo_txt == "mpv":
        tipo = "mp"
    esfera = next((e for e in ("estadual", "municipal", "distrital") if e in tipo_txt), None)
    orgao = _slug(m["orgao"] or "").replace("-", "")
    num = _num(m["num"]).lstrip("0") + (f"-{m['suf']}" if m["suf"] else "")
    ano = _ano4(m["ano1"] or m["ano2"])
    sigla_curta = m["tipo"] in ("LC", "DL", "MP", "MPV", "EC")
    # descarta o que não é citação: "Lei 2" (lei fictícia/enumeração), "MP 3" (Ministério Público)
    if not (m["marca"] or ano) and (len(num) < 3 or sigla_curta and tipo == "mp"):
        return None
    if tipo in ("res", "portaria", "in", "provimento", "circular", "deliberacao") and not (m["marca"] or ano):
        return None
    if not ano and re.fullmatch(r"nos?", (m["marca"] or "").strip()) and not orgao and (len(num) < 3 or re.fullmatch(r"(?:19|20)\d\d", m["num"])):
        return None             # "a lei no 5º ano": é a preposição, não o "nº"
    if not ano and num in NUMEROS_FICTICIOS:
        return None             # "a Câmara do Município Alfa editou a Lei nº 123": lei hipotética do enunciado
    if esfera:
        tipo = f"{tipo}-{esfera}"
    partes = [tipo] + ([orgao] if orgao and tipo in ("res", "portaria", "in", "provimento", "circular",
                                                      "deliberacao") else []) + [num]
    if ano:
        partes.append(str(ano))
        if tipo == "decreto" and f"dec:{num}:{ano}" in NOMES:
            return f"dec:{num}:{ano}"       # o mesmo Pacto de São José, citado pelo nome ou pelo decreto
    elif (tipo, num) in _ID_POR_NUMERO:
        return _ID_POR_NUMERO[(tipo, num)]
    return ":".join(partes)


def mencoes_de_normas(texto):
    """Normas citadas no texto, sem sobreposição: catálogo > numeradas > súmulas > famílias genéricas."""
    candidatas = []          # (inicio, prioridade, -tamanho, Mencao)
    baixo = texto.lower()
    for i, regexes in _CAT_NOME:
        for trecho, r in regexes:
            if trecho not in baixo:
                continue
            for m in r.finditer(texto):
                fraca = re.sub(r"\s*/.*", "", m.group(0)) in SIGLAS_AMBIGUAS
                candidatas.append((m.start(), 0, -(m.end() - m.start()),
                                   Mencao(i, m.start(), m.end(), m.group(0), fraca=fraca)))
    for nid, ini, fim, prioridade in _numeradas(texto) if _TEM_NUMERO.search(texto) else ():
        candidatas.append((ini, prioridade, -(fim - ini), Mencao(nid, ini, fim, texto[ini:fim].strip())))
    for m in REGEX_SUMULA.finditer(texto):
        for nid in _ids_sumula(m):
            candidatas.append((m.start(), 1, -(m.end() - m.start()), Mencao(nid, m.start(), m.end(), m.group(0))))
    for fam, trecho, r in _FAM:
        if trecho not in baixo:
            continue
        for m in r.finditer(texto):
            nid = _id_de_familia(fam, m)
            if nid == fam and fam in FAMILIAS_FRACAS:
                continue          # "o Código", "um Estatuto": não identifica nada
            candidatas.append((m.start(), 2, -(m.end() - m.start()),
                               Mencao(nid, m.start(), m.end(), m.group(0).strip(), nome=m.group(0).strip(),
                                      fraca=fam in FAMILIAS_FRACAS)))
    candidatas.sort(key=lambda c: (c[0], c[1], c[2]))
    aceitas, fim = [], -1
    for ini, _p, _t, men in candidatas:
        if ini >= fim:
            aceitas.append(men)
            fim = men.fim
        elif aceitas and men.inicio == aceitas[-1].inicio and men.norma_id != aceitas[-1].norma_id \
                and men.norma_id.startswith(("sv:", "sumula:")):
            aceitas.append(men)        # "Súmulas 7 e 83 do STJ": várias normas no mesmo trecho
    return aceitas


def _ids_sumula(m):
    if m.group("sv"):
        return [f"sv:{int(m.group('sv'))}"]
    nums = [int(n) for n in re.findall(r"\d+", m.group("nums"))]
    if m.group("vinc"):
        return [f"sv:{n}" for n in nums]
    trib = m.group("trib")
    if trib:
        trib = _TRIBUNAIS.get(_sem_acento(" ".join(trib.lower().split())), trib.lower())
        return [f"sumula:{trib}:{n}" for n in nums]
    return [f"sumula:{n}" for n in nums]


def _tipo_da_mencao(men):
    i = men.norma_id
    if i.startswith(("cf:", "ce")):
        return "constituicao"
    if i.startswith(("codigo", "codigo-etica")) or (NOMES.get(i) or "").startswith(("Código", "Consolidação")):
        return "codigo"
    if i.startswith(("estatuto",)) or (NOMES.get(i) or "").startswith("Estatuto"):
        return "estatuto"
    if i.startswith(("lei", "lc:", "lo")) or men.texto.lower().startswith("lei"):
        return "lei"
    if i.startswith(("dl:", "decreto")):
        return "decreto"
    return "outro"


_ANAFORA_TIPO = {"lei": {"lei", "codigo", "estatuto"}, "codigo": {"codigo"}, "estatuto": {"estatuto", "lei"},
                 "constituicao": {"constituicao"}, "carta": {"constituicao"}, "decreto": {"decreto"},
                 "diploma": None, "norma": None, "texto": None, "ato": None, "regulamento": None,
                 "convencao": {"outro"}, "pacto": {"outro"}, "tratado": {"outro"}, "regimento": None}


# ------------------------------------------------------------------- artigos ---
def _folhas(unidades):
    """Unidades em ordem (par, inc, al) -> combinações [(paragrafo, inciso, alinea)]."""
    folhas, par = [], None
    for tipo, valor, faixa in unidades:
        if tipo == "par":
            par = valor
            folhas.append([par, None, None])
        elif tipo == "inc":
            vals = [valor]
            if faixa and folhas and folhas[-1][1]:
                a, b = romano_para_int(folhas[-1][1]), romano_para_int(valor)
                if 0 < b - a <= 20:
                    vals = [int_para_romano(k) for k in range(a + 1, b + 1)]
            for v in vals:
                if folhas and folhas[-1][0] == par and folhas[-1][1] is None and folhas[-1][2] is None:
                    folhas[-1][1] = v
                else:
                    folhas.append([par, v, None])
        elif tipo == "al":
            if folhas and folhas[-1][2] is None:
                folhas[-1][2] = valor
            else:
                folhas.append([par, folhas[-1][1] if folhas else None, valor])
    return [tuple(f) for f in folhas] or [(None, None, None)]


def _unidades_depois(texto, pos):
    unidades = []
    while True:
        m = REGEX_UNIDADE.match(texto, pos)
        if not m:
            break
        faixa = bool(m.group("lig") and m.group("lig").strip() in ("a", "até", "ate"))
        if m.group("par"):
            par = "unico" if m.group("pu") else m.group("pn") + re.sub(r"\s", "", m.group("psuf") or "")
            unidades.append(("par", par, faixa))
        elif m.group("caput"):
            unidades.append(("par", "caput", False))
        elif m.group("pnb"):
            if not unidades or unidades[-1][0] != "par" or m.group("con"):
                break       # número solto só continua lista de parágrafos: "§§ 2º e 3º"
            unidades.append(("par", m.group("pnb"), False))
        elif m.group("inc") or m.group("incb"):
            r = m.group("inc") or m.group("incb")
            if not _romano_valido(r) or m.group("incb") and (
                    m.group("con") or not unidades and not texto[pos:m.start("incb")].strip()):
                break       # "do CC" é norma, não inciso CC; romano colado no número ("art. 5 I") também não
            unidades.append(("inc", r, faixa))
        elif m.group("al") or m.group("alb"):
            unidades.append(("al", m.group("al") or m.group("alb"), False))
        elif m.group("alc"):
            if not unidades or unidades[-1][0] != "inc" or m.group("con") or m.group("lig"):
                break
            unidades.append(("al", m.group("alc"), False))
        pos = m.end()
    return unidades, pos


def _unidades_antes(prefixo):
    m = REGEX_PRE.search(prefixo)
    if not m:
        return [], len(prefixo)
    unidades, ultimo = [], None
    for u in _PRE_UNIDADE.finditer(m.group(1)):
        if u.group("par"):
            ultimo = "par"
            unidades.append(("par", "unico" if u.group("pu") else u.group("pn"), False))
        elif u.group("caput"):
            ultimo = "par"
            unidades.append(("par", "caput", False))
        elif u.group("inc"):
            ultimo = "inc"
            unidades.append(("inc", u.group("inc"), False))
        elif u.group("al"):
            ultimo = "al"
            unidades.append(("al", u.group("al"), False))
        elif u.group("mais") and ultimo:
            v = u.group("mais")
            if ultimo == "inc" and _romano_valido(v):
                unidades.append(("inc", v, False))
            elif ultimo == "par" and v.isdigit():
                unidades.append(("par", v, False))
    # a ordem natural é de dentro para fora ("alínea a do inciso II do § 1º"): monta de fora para dentro
    pars = [u for u in unidades if u[0] == "par"]
    incs = [u for u in unidades if u[0] == "inc"]
    als = [u for u in unidades if u[0] == "al"]
    return pars + incs + als, m.start(1)


def _artigos_da_lista(lista):
    nums = [(_num(x.group(0)), x) for x in _UM_NUM.finditer(lista)]
    arts = []
    for k, (n, x) in enumerate(nums):
        if k and re.match(r"(?:19|20)\d\d", x.group(0)) and len(nums[k - 1][0]) < 4:
            break               # "art. 5º, 1988": depois de um número menor, quatro algarismos sem o ponto do milhar são um ano
        if k and re.search(r"\s(?:ao?|at[ée])\s", lista[nums[k - 1][1].end():x.start()] + " ") \
                and arts and arts[-1].isdigit() and n.isdigit() and 0 < int(n) - int(arts[-1]) <= 30:
            arts += [str(j) for j in range(int(arts[-1]) + 1, int(n) + 1)]
        else:
            arts.append(n)
    return list(dict.fromkeys(a for a in arts if a and a != "0"))


def _resto_da_lista(texto, fim, por_inicio):
    """"Arts. 23, § 4º, inciso V e 39, § 7º, da Lei nº 9.504/1997": os artigos que continuam a lista depois das unidades do primeiro.
    ([(artigo, folhas)], a norma, fim). Só vale se a lista termina na norma: sem isso, o número pode ser qualquer outra coisa."""
    mais = []
    while m := _MAIS_UM.match(texto, fim):
        unidades, fim = _unidades_depois(texto, m.end())
        mais.append((_num(m.group("n")), _folhas(unidades)))
        liga = _LIGA_DEPOIS.match(texto, fim)
        if liga and liga.end() in por_inicio:
            return mais, por_inicio[liga.end()], fim
    return [], None, fim


# "Lei nº 8.429/1992, com as alterações introduzidas pela Lei nº 14.230/2021": "os arts. 9º e 10 da citada lei" são da 8.429
_NORMA_QUE_ALTERA = re.compile(r"(?i)\b(?:alterad|altera[çc]|reda[çc]|introduzid|inclu[ií]d|modificad|modifica[çc]|acrescentad|acrescid|atualizad)\w*"
                               r"[^.;()]{0,60}\b(?:pel[oa]s?|por|d[oa]s?)\s+$")
# ato citado entre a última norma reconhecida e o artigo: "a referida norma" é ele, não a anterior
_ATO_DESCONHECIDO = re.compile(r"\b(?:Instru[çc][ãa]o\s+Normativa|Resolu[çc][ãa]o|Portaria|Decreto|Lei|NBR|NR|S[úu]mula|Provimento|Regimento|Regulamento|"
                               r"Estatuto|Conven[çc][ãa]o|Tratado|Pacto|Protocolo)\b")


def _referida(texto, mencoes, anteriores, ate, tipos):
    """A norma de "da referida lei": a última citada antes que seja do tipo; a lei que só alterou outra é pulada. None quando um ato que
    não foi reconhecido aparece no meio (o artigo é dele)."""
    aqui = [x for x in mencoes if x.fim <= ate]
    if tipos is None:
        desde = aqui[-1].fim if aqui else 0
        if _ATO_DESCONHECIDO.search(texto[desde:ate]):
            return None
    candidatas = [x for x in anteriores if not x.altera] + [
        x for x in aqui if not _NORMA_QUE_ALTERA.search(texto[max(0, x.inicio - 90):x.inicio])]
    for x in reversed(candidatas or [*anteriores, *aqui]):
        if not x.norma_id.startswith(("sv:", "sumula")) and (tipos is None or _tipo_da_mencao(x) in tipos):
            return x
    return None


@dataclass
class _Grupo:
    inicio: int          # começo do trecho (inclui unidades antes do artigo)
    art_inicio: int
    fim: int             # fim das unidades depois do artigo
    artigos: list
    folhas: list
    norma: Mencao | None = None
    origem: str | None = None
    fim_norma: int | None = None
    mais: list = field(default_factory=list)     # [(artigo, folhas)] da lista que continua depois das unidades


def _grupos(texto, mencoes, anteriores):
    """Artigos do texto, cada um ligado (ou não) a uma norma. `anteriores`: normas citadas em partes anteriores
    da questão (o enunciado, para uma alternativa), usadas só para anáfora."""
    por_inicio = {m.inicio: m for m in mencoes}
    grupos = []
    for m in REGEX_ARTIGO.finditer(texto):
        if any(men.inicio <= m.start() < men.fim for men in mencoes):
            continue       # "Art." dentro do nome de uma norma
        artigos = _artigos_da_lista(m.group("lista"))
        if not artigos:
            continue
        pre, ini_pre = _unidades_antes(texto[max(0, m.start() - 120):m.start()])
        ini = max(0, m.start() - 120) + ini_pre if pre else m.start()
        pos_unidades, fim = _unidades_depois(texto, m.end())
        g = _Grupo(ini, m.start(), fim, artigos, _folhas(pre + pos_unidades))
        # 1. norma logo depois: "art. 5º da CF", "art. 26-B à LDB", "art. 12 (Lei 8.429/92)"
        liga = _LIGA_DEPOIS.match(texto, fim)
        if liga and liga.end() in por_inicio:
            g.norma, g.origem = por_inicio[liga.end()], "explicita"
        if not g.norma:
            g.mais, norma, ate = _resto_da_lista(texto, fim, por_inicio)
            if norma:
                g.norma, g.origem, g.fim = norma, "explicita", ate
        if not g.norma:
            ana = _ANAFORA.match(texto, fim)
            if ana:
                nome = _sem_acento(ana.group("nome").lower())
                nome = {"constituicao": "constituicao", "codigo": "codigo"}.get(nome, nome)
                if nome in _ANAFORA_TIPO:
                    x = _referida(texto, mencoes, anteriores, g.inicio, _ANAFORA_TIPO[nome])
                    if x:
                        g.norma, g.origem, g.fim_norma = x, "anafora", ana.end()
        if not g.norma:
            # 2. norma logo antes: "Lei nº 5.010/1966, art. 62", "CF, art. 5º"
            for x in mencoes:
                if x.fim <= g.inicio and g.inicio - x.fim <= 25 and _GAP_ANTES.match(texto[x.fim:g.inicio]) \
                        and not x.norma_id.startswith(("sv:", "sumula")):
                    g.norma, g.origem = x, "antes"
            antes = next((x for x in reversed(mencoes) if x.fim <= g.inicio), None)
            if not g.norma and antes and not antes.norma_id.startswith(("sv:", "sumula")) and _TRANSCRITO.match(texto, m.end()) \
                    and _GAP_TRANSCRITO.fullmatch(texto[antes.fim:g.inicio]):
                g.norma, g.origem = antes, "antes"
        if not g.norma and _EM_SEU.search(texto[max(0, g.inicio - 40):g.inicio]):
            # "A Constituição Federal prevê expressamente, em seu Art. 98": a norma que é o sujeito da mesma frase
            for x in reversed(mencoes):
                if x.fim <= g.inicio and not x.norma_id.startswith(("sv:", "sumula")):
                    if not re.search(r"[.;:?!]\s+[A-ZÀ-Ú\"“]", texto[x.fim:g.inicio]):
                        g.norma, g.origem = x, "anafora"
                    break
        grupos.append(g)
    # 3. listas: "Art. 15 e Art. 16, §1º, ambos da Lei 10.826/03", "Art. 108 ou do Art. 109 da CF"
    for k in range(len(grupos) - 2, -1, -1):
        g, prox = grupos[k], grupos[k + 1]
        if not g.norma and prox.norma and prox.origem in ("explicita", "lista") \
                and _GAP_LISTA.match(texto[g.fim:prox.inicio]):
            g.norma, g.origem = prox.norma, "lista"
    return grupos


def _papel(parte, alternativa, correta):
    if parte != "alternativa":
        return parte
    if correta is None:
        return "alternativa"
    return "correta" if alternativa == correta else "distrator"


def _limpar(texto):
    return (texto or "").replace("\xa0", " ").replace("­", "")


def detectar(enunciado, alternativas, texto_apoio=None, correta=None):
    """Normas e dispositivos citados numa questão. `alternativas`: {ordem: texto} (ou letra -> texto);
    `correta`: a chave da alternativa certa. Devolve Resultado."""
    partes = [("apoio", None, _limpar(texto_apoio)), ("enunciado", None, _limpar(enunciado))]
    partes += [("alternativa", k, _limpar(t)) for k, t in alternativas.items()]
    alheias = siglas_alheias(" ".join([contexto(texto_apoio), *(t for p, _, t in partes if p != "apoio")]))
    if alheias:                             # "CPC 01" contábil, "inibidor da ECA": sigla de outra matéria não é lei
        partes = [(p, k, sem_siglas(t, alheias)) for p, k, t in partes]
    res = Resultado()
    anteriores = []                         # normas do apoio e do enunciado (para anáfora nas alternativas)
    pendentes = []                          # artigos sem norma, decididos no fim
    mencoes_por_parte, usadas = {}, set()
    for parte, alt, texto in partes:
        if not texto:
            continue
        mencoes = mencoes_de_normas(texto)
        mencoes_por_parte[(parte, alt)] = mencoes
        for x in mencoes:
            if not x.fraca:
                res.normas.setdefault(x.norma_id, x.nome)
                res.marcar(x.norma_id, _papel(parte, alt, correta))
            if x.norma_id.startswith(("sv:", "sumula")):
                res.dispositivos.append(Dispositivo(x.norma_id, None, origem="explicita", trecho=x.texto[:160],
                                                    parte=parte, alternativa=alt, papel=_papel(parte, alt, correta)))
        for g in _grupos(texto, mencoes, anteriores):
            fim = g.fim_norma or (g.norma.fim if g.norma and g.norma.inicio >= g.fim else g.fim)
            ini = g.norma.inicio if g.norma and g.origem == "antes" else g.inicio
            trecho = " ".join(texto[ini:fim].split())[:160]
            if g.norma:
                usadas.add(g.norma.norma_id)
                res.normas.setdefault(g.norma.norma_id, g.norma.nome)
                res.marcar(g.norma.norma_id, _papel(parte, alt, correta))
            for art in g.artigos:
                folhas = g.folhas if art == g.artigos[-1] else [(None, None, None)]
                for par, inc, al in folhas:
                    d = Dispositivo(g.norma.norma_id if g.norma else None, art, par, inc, al,
                                    g.origem or "sem_norma", trecho, parte, alt, _papel(parte, alt, correta))
                    res.dispositivos.append(d)
                    if not g.norma:
                        pendentes.append(d)
            for art, folhas in g.mais:
                res.dispositivos += [Dispositivo(g.norma.norma_id, art, *f, g.origem, trecho, parte, alt, _papel(parte, alt, correta)) for f in folhas]
        if parte in ("apoio", "enunciado"):
            for x in mencoes:
                x.altera = _NORMA_QUE_ALTERA.search(texto[max(0, x.inicio - 90):x.inicio]) is not None
            anteriores += mencoes
    # 4. artigo sem norma: se a questão só cita uma norma, ela é o palpite (fica em revisão)
    def unicas(mencoes):
        return {x.norma_id for x in mencoes if not x.norma_id.startswith(("sv:", "sumula")) and x.norma_id in res.normas}
    do_enunciado = unicas(mencoes_por_parte.get(("enunciado", None), []))
    da_questao = unicas([x for ms in mencoes_por_parte.values() for x in ms])
    for d in pendentes:
        if len(do_enunciado) == 1:
            d.norma_id, d.origem = next(iter(do_enunciado)), "norma_do_enunciado"
        elif len(da_questao) == 1:
            d.norma_id, d.origem = next(iter(da_questao)), "unica_da_questao"
    # repetido na mesma parte = uma linha só (fica a de melhor origem)
    vistos, unicos = {}, []
    for d in res.dispositivos:
        k = (d.chave(), d.parte, d.alternativa)
        if k in vistos:
            if d.confianca > vistos[k].confianca:
                unicos[unicos.index(vistos[k])] = d
                vistos[k] = d
            continue
        vistos[k] = d
        unicos.append(d)
    res.dispositivos = unicos
    return res


# ----------------------------------------------------------------------- banco ---
def rotulo(norma_id):
    """Nome legível de um id: 'lei:8112:1990' -> 'Lei 8.112/1990'."""
    if norma_id in NOMES:
        return NOMES[norma_id]
    p = norma_id.split(":")
    tipos = {"lei": "Lei", "lc": "Lei Complementar", "dl": "Decreto-Lei", "decreto": "Decreto", "mp": "Medida Provisória",
             "ec": "Emenda Constitucional", "dleg": "Decreto Legislativo", "res": "Resolução", "portaria": "Portaria",
             "in": "Instrução Normativa", "sv": "Súmula Vinculante", "sumula": "Súmula"}
    base = p[0].split("-")
    nome = tipos.get(base[0])
    if not nome:
        return None
    if len(base) > 1:
        nome += " " + base[1].capitalize()
    resto = p[1:]
    if p[0] == "sumula" and len(resto) == 2:
        return f"Súmula {resto[1]} do {resto[0].upper()}"
    orgao = ""
    if resto and not resto[0][0].isdigit():
        orgao, resto = " " + resto[0].upper(), resto[1:]
    if not resto:
        return nome + orgao
    num = resto[0]
    if num.split("-")[0].isdigit() and len(num.split("-")[0]) > 3:
        n = num.split("-")[0]
        num = f"{int(n):,}".replace(",", ".") + num[len(n):]
    return f"{nome}{orgao} {num}" + (f"/{resto[1]}" if len(resto) > 1 else "")


def _anos_dominantes(resultados):
    """(tipo, número) -> ano, para leis federais citadas sem ano numa questão e com ano em outras."""
    contagem = defaultdict(Counter)
    for res in resultados.values():
        for nid in res.normas:
            p = nid.split(":")
            if len(p) == 3 and p[0] in _FEDERAIS_NUMERACAO_UNICA:
                contagem[(p[0], p[1])][p[2]] += 1
    anos = {}
    for k, c in contagem.items():
        ano, n = c.most_common(1)[0]
        if n >= 2 and n >= 0.8 * sum(c.values()):
            anos[k] = ano
    return anos


# decretos-leis muito cobrados e quase sempre chamados pelo número: "Decreto 3.365/41" é a desapropriação
CONHECIDOS = {"dl:200:1967", "dl:3365:1941", "dl:201:1967", "dl:25:1937", "dl:9760:1946", "dl:911:1969", "dl:37:1966"}


def _mesma_norma_outro_tipo(ids):
    """{id: id certo} de quem foi citado com o tipo incompleto: "Lei 101/2000" é a LC 101/2000; "LC 840/2011" é a do DF.
    Só quando o número e o ano são os mesmos e a numeração federal prova que a norma citada não existe."""
    from .leis import CAMINHOS, plausivel
    certos = defaultdict(set)
    for i in ids | set(NOMES):
        p = i.split(":")
        if len(p) == 3 and p[1].isdigit() and (i in NOMES or "-" in p[0]):
            certos[(p[1], p[2])].add(i)
    saida = {}
    for i in ids:
        p = i.split(":")
        # "Decreto 3.365/1941" é o Decreto-Lei: os decretos com esse número são de outros anos
        dl = f"dl:{p[1]}:{p[2]}" if len(p) == 3 and p[0] == "decreto" else None
        if dl and i not in NOMES and i not in CAMINHOS and (dl in NOMES or dl in CONHECIDOS or dl in ids and not plausivel(i)):
            saida[i] = dl
            continue
        if len(p) != 3 or p[0] not in ("lei", "lc", "dl", "decreto") or i in NOMES or plausivel(i):
            continue
        # a federal com nome próprio vence; estadual, distrital ou municipal só do mesmo tipo e se houver uma só
        opcoes = [c for c in certos[(p[1], p[2])] if c in NOMES] or [c for c in certos[(p[1], p[2])] if c.startswith(p[0] + "-")]
        if len(opcoes) == 1:
            saida[i] = opcoes[0]
    return saida


def _detectar_item(args):
    return detectar(*args)


def classificar_banco(caminho_db, log=print):
    """Detecta normas e dispositivos de todas as questões e regrava questao_dispositivo, questao_norma e
    norma. É só leitura de texto (segundos), por isso refaz tudo a cada execução. Devolve contagens."""
    con = sqlite3.connect(str(caminho_db))
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(ESQUEMA)
    from .leis import ESQUEMA as ESQUEMA_LEIS   # banco novo: as etapas seguintes leem o texto das leis (ainda vazio)
    con.executescript(ESQUEMA_LEIS)
    alts = defaultdict(dict)
    for r in con.execute("SELECT questao_id, ordem, texto FROM alternativa"):
        alts[r["questao_id"]][r["ordem"]] = r["texto"]
    qs = con.execute("SELECT id, enunciado, texto_apoio, alt_correta_ordem FROM questao").fetchall()
    resultados = dict(zip([q["id"] for q in qs], mapear(_detectar_item, [
        (q["enunciado"], alts.get(q["id"], {}), q["texto_apoio"], q["alt_correta_ordem"]) for q in qs])))
    anos = _anos_dominantes(resultados)
    mesma = _mesma_norma_outro_tipo({nid for res in resultados.values() for nid in res.normas})

    def com_ano(nid):
        p = (nid or "").split(":")
        if len(p) == 2 and (p[0], p[1]) in anos:
            nid = f"{nid}:{anos[(p[0], p[1])]}"
        return mesma.get(nid, nid)

    con.execute("DELETE FROM questao_dispositivo")
    con.execute("DELETE FROM questao_norma")
    con.execute("DELETE FROM questao_norma_papel")
    papeis = []
    nomes_achados, contagem, linhas_norma = {}, Counter(), []
    for qid, res in resultados.items():
        por_norma = {}
        for nid, nome in res.normas.items():
            nid = com_ano(nid)
            nomes_achados.setdefault(nid, nome)
            por_norma.setdefault(nid, {"artigos": [], "origem": "citada", "confianca": 0.97})
        for seq, d in enumerate(res.dispositivos):
            d.norma_id = com_ano(d.norma_id)
            con.execute("INSERT INTO questao_dispositivo VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (qid, seq, d.norma_id, d.artigo, d.paragrafo, d.inciso, d.alinea, d.parte, d.alternativa,
                         d.papel, d.origem, d.confianca, d.status, d.trecho, VERSAO))
            contagem[f"{'artigo' if d.artigo else 'sumula'}:{d.status}"] += 1
            contagem[f"origem:{d.origem}"] += 1
            if d.norma_id:
                n = por_norma.setdefault(d.norma_id, {"artigos": [], "origem": d.origem, "confianca": 0})
                if d.artigo and d.artigo not in n["artigos"]:
                    n["artigos"].append(d.artigo)
                if d.confianca > n["confianca"] or n["origem"] == "citada":
                    n["origem"], n["confianca"] = d.origem, max(d.confianca, n["confianca"])
        melhor = {}
        for nid, papel in res.papel_norma.items():     # 'lei:8112' e 'lei:8112:1990' viram a mesma norma
            nid = com_ano(nid)
            if PRIORIDADE_PAPEL[papel] < PRIORIDADE_PAPEL.get(melhor.get(nid), 9):
                melhor[nid] = papel
        papeis += [(qid, nid, papel) for nid, papel in melhor.items()]
        for nid, n in por_norma.items():
            artigos = sorted(n["artigos"], key=lambda a: (int(re.match(r"\d+", a).group(0)), a))
            linhas_norma.append((qid, nid, json.dumps(artigos), n["origem"], n["confianca"]))
        if res.dispositivos or res.normas:
            contagem["questoes_com_norma"] += 1
        if any(d.artigo and d.status == "ok" for d in res.dispositivos):
            contagem["questoes_com_artigo_ok"] += 1
    usados = {linha[1] for linha in linhas_norma}
    for nid in sorted(usados | set(NOMES)):         # antes de questao_norma, que referencia norma(id)
        con.execute("INSERT OR REPLACE INTO norma (id, nome, sigla, url_texto) VALUES "
                    "(?, ?, ?, (SELECT url_texto FROM norma WHERE id = ?))",
                    (nid, NOMES.get(nid) or nomes_achados.get(nid) or rotulo(nid), SIGLAS.get(nid), nid))
    con.executemany("INSERT INTO questao_norma VALUES (?,?,?,?,?)", linhas_norma)
    con.executemany("INSERT OR IGNORE INTO questao_norma_papel VALUES (?,?,?)", papeis)
    con.commit()
    con.close()
    return dict(sorted(contagem.items()))
