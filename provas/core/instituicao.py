"""Órgão, esfera e ano de um concurso, derivados SÓ de evidência: o título publicado pela banca, o nome completo que
a API do Cebraspe devolve, o texto da capa da prova ou uma tabela curada de siglas. Sem evidência o resultado é
`None` (nunca um palpite): `orgao`/`esfera` vazios são melhores que errados.

`esfera` segue o vocabulário de `models.ESFERAS`. Quando o título cita dois níveis ao mesmo tempo (ex.: uma agência
"intermunicipal" "do Estado"), a esfera fica vazia.
"""
import re
import unicodedata

# palavras que abrem o nome de uma instituição (para achar o órgão dentro de "Concurso Público para o ...")
INICIOS = ("Tribunal", "Ministério", "Defensoria", "Procuradoria", "Prefeitura", "Câmara", "Assembleia", "Secretaria",
           "Polícia", "Agência", "Banco", "Companhia", "Empresa", "Conselho", "Departamento", "Instituto",
           "Controladoria", "Contadoria", "Receita", "Amazônia", "Faculdade", "Hospital", "Universidade", "Fundação",
           "Escola", "Corpo de Bombeiros", "NAV Brasil", "Niterói Trânsito", "Superior Tribunal", "Ordem dos")
REGEX_INICIO = re.compile(r"(?<![\wÀ-ú])(?:" + "|".join(re.escape(i) for i in INICIOS) + r")(?![a-zà-ú])")
REGEX_CORTE = re.compile(r"\s+[-–—]\s+|\s*\(|\s*,?\s+do ano letivo\b|\s+\d{4}\s*$|\s*/\s*[A-Z]{2}\s*$")

# esfera: marcadores no nome do órgão (vários esferas diferentes ao mesmo tempo => None)
MARCADORES = {
    "estadual": re.compile(r"(?i)\b(?:d[oae]s?|de) Estado\b|\bEstadual\b|\bAssembleia Legislativa\b"),
    "municipal": re.compile(r"(?i)\b(?:Prefeitura|Municipal|Município)\b"),
    "federal": re.compile(r"(?i)\bTribunal Regional Federal\b|\bTribunal Regional do Trabalho\b|\bda União\b|"
                          r"\bReceita Federal\b|\bPolícia Federal\b|\bServidor Público Federal\b|"
                          r"\bMinistério d(?:a|o|as|os) (?!Público)|\bConselho Superior da Justiça do Trabalho\b|"
                          r"\bSuperior Tribunal Militar\b|\bBanco Central\b"),
}
AMBIGUO = re.compile(r"(?i)\bIntermunicipal\b")
CONSELHO = re.compile(r"(?i)^Conselho (?!Superior da Justiça|Nacional de Justiça)|^Ordem dos Advogados")
FEDERAIS = ("Departamento Nacional de Infraestrutura de Transportes", "Instituto Brasileiro de Geografia e Estatística",
            "Instituto do Patrimônio Histórico e Artístico Nacional", "Empresa Brasileira de Serviços Hospitalares",
            "Companhia de Pesquisa de Recursos Minerais", "Empresa de Pesquisa Energética",
            "Empresa de Tecnologia e Informações da Previdência", "Agência Brasileira de Apoio à Gestão do SUS",
            "Amazônia Azul Tecnologias de Defesa", "NAV Brasil Serviços de Navegação Aérea",
            "Agência Nacional de Mineração", "Agência Espacial Brasileira", "Instituto Chico Mendes",
            "Instituto Nacional do Semiárido", "Instituto Rio Branco", "Fundação Universidade de Brasília",
            "Empresa Brasileira de Pesquisa Agropecuária", "Superintendência de Seguros Privados",
            "Instituto Brasileiro do Meio Ambiente")
NACIONAL = re.compile(r"(?i)\bExame Nacional\b|\bConcurso Público Nacional\b")

OAB = ("Ordem dos Advogados do Brasil", "conselho")

UFS = {"AC": "do Acre", "AL": "de Alagoas", "AP": "do Amapá", "AM": "do Amazonas", "BA": "da Bahia",
       "CE": "do Ceará", "ES": "do Espírito Santo", "GO": "de Goiás", "MA": "do Maranhão",
       "MT": "de Mato Grosso", "MS": "de Mato Grosso do Sul", "MG": "de Minas Gerais", "PA": "do Pará",
       "PB": "da Paraíba", "PR": "do Paraná", "PE": "de Pernambuco", "PI": "do Piauí", "RJ": "do Rio de Janeiro",
       "RN": "do Rio Grande do Norte", "RS": "do Rio Grande do Sul", "RO": "de Rondônia", "RR": "de Roraima",
       "SC": "de Santa Catarina", "SP": "de São Paulo", "SE": "de Sergipe", "TO": "do Tocantins"}
# sigla da UF no slug do Cebraspe (TCE_RS_25, TJ_PA_25_SERVIDOR) -> órgão estadual, esfera estadual
PREFIXOS_UF = {"TCE": "Tribunal de Contas do Estado {}", "TJ": "Tribunal de Justiça do Estado {}",
               "PGE": "Procuradoria-Geral do Estado {}", "SEFAZ": "Secretaria de Fazenda do Estado {}",
               "MP": "Ministério Público do Estado {}", "PC": "Polícia Civil do Estado {}"}
# siglas do Cebraspe que não dizem o órgão por extenso (nem a API traz o nome completo). Curada à mão.
CEBRASPE = {
    "AEB": ("Agência Espacial Brasileira", "federal"),
    "BCB": ("Banco Central do Brasil", "federal"),
    "BDMG": ("Banco de Desenvolvimento de Minas Gerais S.A.", "estadual"),
    "EMBRAPA": ("Empresa Brasileira de Pesquisa Agropecuária", "federal"),
    "FUB": ("Fundação Universidade de Brasília", "federal"),
    "IBAMA": ("Instituto Brasileiro do Meio Ambiente e dos Recursos Naturais Renováveis", "federal"),
    "MCTI_INSA": ("Instituto Nacional do Semiárido", "federal"),
    "MPS": ("Ministério da Previdência Social", "federal"),
    "PF": ("Polícia Federal", "federal"),
    "PGM_ARACAJU": ("Procuradoria-Geral do Município de Aracaju", "municipal"),
    "PREF_ANDRADINA": ("Prefeitura Municipal de Andradina", "municipal"),
    "PREF_BOA_VISTA": ("Prefeitura Municipal de Boa Vista", "municipal"),
    "SEBRAE": ("Serviço Brasileiro de Apoio às Micro e Pequenas Empresas", None),
    "STM": ("Superior Tribunal Militar", "federal"),
    "SUSEP": ("Superintendência de Seguros Privados", "federal"),
    "TCU": ("Tribunal de Contas da União", "federal"),
    "TRF6": ("Tribunal Regional Federal da 6ª Região", "federal"),
    "UNIVESP": ("Universidade Virtual do Estado de São Paulo", "estadual"),
    "CAESB": ("Companhia de Saneamento Ambiental do Distrito Federal", None),     # DF: fora do vocabulário
    "PC_DF": ("Polícia Civil do Distrito Federal", None),
}
# órgãos que o título não escreve por extenso: slug -> (órgão, esfera)
FGV = {
    "fgv:choaecbmerj25": ("Corpo de Bombeiros Militar do Estado do Rio de Janeiro", "estadual"),
    "fgv:nittrans25": ("Niterói Trânsito (NITTRANS)", "municipal"),
    # o título corta o ente; a capa das provas diz (SEPLAG/Niterói-RJ, "Governo do Estado do Amapá")
    "fgv:seplag": ("Secretaria Municipal de Planejamento, Modernização da Gestão e Controle de Niterói", "municipal"),
    "fgv:seadap22": ("Secretaria de Estado da Administração do Amapá", "estadual"),
    "fgv:pcmg24": ("Polícia Civil de Minas Gerais", "estadual"),
}
SLUGS_CFC = ("exames__cfc__", "exames__cfceqt__")
_ARTIGOS_BAIXOS = {"de", "da", "do", "das", "dos", "e", "em", "para", "a", "o", "as", "os", "no", "na"}


def _sem_acento(t):
    return "".join(c for c in unicodedata.normalize("NFD", t or "") if unicodedata.category(c) != "Mn")


def _bonito(t):
    """Texto TODO em maiúsculas vira capitalizado ('AGÊNCIA NACIONAL' -> 'Agência Nacional'); o resto fica."""
    if t != t.upper():
        return t
    palavras = []
    for i, p in enumerate(t.lower().split()):
        palavras.append(p.upper() if "." in p else p if (i and p in _ARTIGOS_BAIXOS) else p.capitalize())
    return " ".join(palavras)


def orgao_do_titulo(titulo):
    """Instituição citada num título como 'Concurso Público para o Tribunal de Justiça do Estado de Goiás - Juiz'.
    None se o título não traz o nome de uma instituição (ex.: 'Exame Nacional da Magistratura')."""
    titulo = _bonito((titulo or "").strip())
    m = REGEX_INICIO.search(titulo)
    if not m:
        return None
    resto = re.sub(r"\s*\([^)]*\)", "", titulo[m.start():])        # (SIGLA) no meio ou no fim
    corte = REGEX_CORTE.search(resto)
    nome = (resto[:corte.start()] if corte else resto).strip(" -–—,")
    return _bonito(nome) if len(nome) >= 6 else None


def esfera_do_orgao(orgao):
    """Esfera quando o nome do órgão a determina sem ambiguidade; None caso contrário."""
    if not orgao:
        return None
    if CONSELHO.search(orgao):
        return "conselho"
    if AMBIGUO.search(orgao):
        return None
    if orgao.startswith("Instituto Federal d"):     # "...e Tecnologia do Estado do Ceará" continua federal
        return "federal"
    achadas = {e for e, rx in MARCADORES.items() if rx.search(orgao)}
    if any(f in orgao for f in FEDERAIS):
        achadas.add("federal")
    return achadas.pop() if len(achadas) == 1 else None


def _chave_cebraspe(slug):
    m = re.match(r"^(.*?)_\d{2}(?:_|$)", slug)
    return m.group(1) if m else slug


def _orgao_cebraspe(slug, nome_completo):
    """(órgão, esfera) de um concurso do Cebraspe: tabela curada, sigla+UF, ou o nome completo da API."""
    chave = _chave_cebraspe(slug)
    if chave in CEBRASPE:
        return CEBRASPE[chave]
    m = re.match(r"^([A-Z]+)_([A-Z]{2})$", chave)
    if m and m.group(1) in PREFIXOS_UF and m.group(2) in UFS:
        return PREFIXOS_UF[m.group(1)].format(UFS[m.group(2)]), "estadual"
    nome = (nome_completo or "").strip()
    if nome and nome.lower() != slug.lower() and _sem_acento(nome).replace(" ", "_").upper() != slug.upper():
        orgao = orgao_do_titulo(nome)
        if orgao is None and not nome.isupper() and len(nome.split()) > 2:
            return None, None
        if orgao is None:
            # nome já é o do órgão em maiúsculas, sem palavra-chave de instituição ("FUNDAÇÃO INOVERSA SUL")
            orgao = _bonito(re.split(r"\s+[-–]\s+|\s*\(", nome)[0].strip())
        return orgao, esfera_do_orgao(orgao)
    return None, None


def derivar(banca_id, slug, nome, nome_completo=None):
    """(orgao, esfera) de um concurso, ou (None, None). `slug` é o da fonte (sem o prefixo da banca)."""
    if banca_id == "oab":
        return OAB
    if banca_id == "cebraspe":
        return _orgao_cebraspe(slug, nome_completo)
    if banca_id == "fgv":
        if f"fgv:{slug}" in FGV:
            return FGV[f"fgv:{slug}"]
        if slug.startswith(SLUGS_CFC):
            return "Conselho Federal de Contabilidade", "conselho"
        orgao = orgao_do_titulo(nome)
        esfera = esfera_do_orgao(orgao)
        if esfera is None and not orgao and NACIONAL.search(nome or ""):
            esfera = "nacional"
        return orgao, esfera
    orgao = orgao_do_titulo(nome)
    return orgao, esfera_do_orgao(orgao)


# ------------------------------------------------------------ ano e nível pela capa da prova ---
REGEX_ANO_CAPA = re.compile(r"(?i)\b(?:Concurso P[úu]blico|Vestibular|Processo Seletivo)\s+(20\d{2}|19\d{2})\b")
REGEX_NIVEL_CAPA = re.compile(r"(?i)\bn[íi]vel\s+(superior|m[ée]dio|fundamental|t[ée]cnico)\b")


def ano_da_capa(capas):
    """Ano impresso na capa ('Concurso Público 2016'), só se todas as capas concordam. None se não há ou divergem."""
    anos = {int(m.group(1)) for c in capas for m in [REGEX_ANO_CAPA.search(c or "")] if m}
    return anos.pop() if len(anos) == 1 else None


def nivel_da_capa(capas):
    """Nível ('superior'|'medio'|'fundamental'|'tecnico') impresso na capa, só se todas as capas com nível concordam."""
    niveis = {_sem_acento(m.group(1).lower()) for c in capas for m in [REGEX_NIVEL_CAPA.search(c or "")] if m}
    return niveis.pop() if len(niveis) == 1 else None


# ------------------------------------------------------------ ano pela página do concurso (FGV) ---
REGEX_DATA_LINHA = re.compile(r"^(\d{2})/(\d{2})/((?:19|20)\d{2})$")
REGEX_PROVA_LINHA = re.compile(r"(?i)^prova\b[^|]{0,40}objetiva\b")
REGEX_NAO_PROVA = re.compile(r"(?i)resultado|recurso|gabarito|consulta|convoca|edital")


def ano_da_pagina(html):
    """Ano da prova objetiva numa página antiga da FGV, que lista 'DD/MM/AAAA' numa linha e o documento na seguinte
    ('05/04/2022' / 'Prova Escrita Objetiva'). Vale a data MAIS ANTIGA entre as linhas de prova (mesma regra do
    pipeline, que usa o menor ano dos cadernos). None se a página não traz esse par."""
    from bs4 import BeautifulSoup
    linhas = [l.strip() for l in BeautifulSoup(html, "html.parser").get_text("\n").split("\n") if l.strip()]
    anos = [int(m.group(3)) for ant, l in zip(linhas, linhas[1:]) for m in [REGEX_DATA_LINHA.match(ant)]
            if m and REGEX_PROVA_LINHA.match(l) and not REGEX_NAO_PROVA.search(l)]
    return min(anos) if anos else None
