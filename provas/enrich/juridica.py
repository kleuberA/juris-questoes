"""Filtro "a questão é sobre legislação/direito?" (o foco da aplicação).

O pipeline coleta tudo que a prova tem (português, informática, geografia...). Aqui cada questão
recebe um nível, com o motivo, numa tabela própria (`questao_juridica`) que a reimportação não apaga:

  sim      cita norma/súmula, ou é de disciplina jurídica e o próprio texto confirma
  revisar  evidência fraca ou contraditória (disciplina jurídica sem nenhum vestígio no texto,
           disciplina não jurídica que cita artigo): vale uma olhada humana
  nao      sem evidência jurídica

Por que não confiar só no rótulo da disciplina: nas provas da FGV o cabeçalho da seção é propagado
para todas as questões abaixo dele, então há questão de agricultura sob "Direito Constitucional" e
questão sobre a CF sob "Raciocínio Lógico". O texto da própria questão manda; o rótulo só desempata.
O texto de apoio não conta (provas de Português citam leis nos textos-base).
"""
import re
import sqlite3

import scrape_fgv_questoes as _fgv   # detectores de norma/artigo/súmula/vocabulário (reuso)

NIVEIS = ("sim", "revisar", "nao")
VERSAO = 1

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_juridica (
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  nivel TEXT NOT NULL CHECK (nivel IN ('sim','revisar','nao')),
  pontos INTEGER NOT NULL, regra TEXT NOT NULL, motivos TEXT NOT NULL DEFAULT '[]',
  versao INTEGER NOT NULL
);
"""

BANCAS_SO_JURIDICAS = {"oab"}

# Norma citada pelo nome/número ("Lei nº 12.215, de 2011", "Decreto 9.000", "Lei Orgânica do Município",
# "Constituição Federal", "Código Penal"): o detector do scraper antigo só pegava "Lei nº N/ano".
REGEX_NORMA_CITADA = re.compile(
    r"\b(?:Lei(?:\s+Complementar|\s+Federal|\s+Estadual|\s+Municipal|\s+Ordin[áa]ria)?|Decreto(?:-Lei)?|"
    r"Medida\s+Provis[óo]ria|Emenda\s+Constitucional|Resolu[çc][ãa]o|Portaria)\s+(?:n[ºo°.]{0,2}\s*)?\d[\d.]*"
    r"|\bLei\s+Org[âa]nica\b|\bConstitui[çc][ãa]o\s+(?:Federal|Estadual|da\s+Rep[úu]blica|do\s+Estado)\b"
    r"|\bC[óo]digo\s+(?:Civil|Penal|de\s+Processo|Tribut[áa]rio|de\s+Defesa|de\s+Tr[âa]nsito|Eleitoral)\b"
    r"|\bEstatuto\s+d[aoe]s?\b|\bCLT\b|\bCF/?\s?88\b")
# Questão de língua portuguesa/gramática: o vocabulário jurídico dos textos-base não a torna jurídica
REGEX_LINGUA = re.compile(
    r"(?i)\b(?:adjetiv|pronome|substantiv|adv[ée]rbi|conjun[çc][ãa]o|preposi[çc][ãa]o|ora[çc][ãa]o|sintax|morfolog|"
    r"voc[áa]bulo|sublinhad|gramatic|sem[âa]ntic|figura\s+de\s+linguagem|pontua[çc][ãa]o|concord[âa]ncia|"
    r"reg[êe]ncia|crase|texto\s+\d|ortogr[áa]fic|coes[ãa]o|coer[êe]ncia)")
# Cargo cujo conteúdo é, em regra, jurídico (desempata o rótulo genérico "Conhecimentos Específicos")
REGEX_CARGO_JURIDICO = re.compile(
    r"(?i)\b(?:juiz|ju[íi]za|magistrad|procurador|promotor|defensor|advogad|delegad|"
    r"oficial\s+de\s+justi|analista\s+judici|t[ée]cnico\s+judici|assessor\s+jur[íi]dic|consultor\s+jur[íi]dic)|jur[íi]dic")


def _rotulo(disciplina_raw):
    """True/False se o rótulo da disciplina é conhecido; None se genérico ("Conhecimentos Específicos")."""
    s = " ".join((disciplina_raw or "").split()).strip(" :-–")
    if not s:
        return None
    for regex, juridica in _fgv.DISCIPLINAS:
        if regex.fullmatch(s):
            return juridica
    return None


def classificar(enunciado, alternativas, disciplina_raw=None, banca_id=None, cargos=()):
    """(nivel, pontos, regra, motivos). `alternativas`: dict letra -> texto."""
    if banca_id in BANCAS_SO_JURIDICAS:
        return "sim", 0, "banca_juridica", ["prova só de direito"]
    q = {"enunciado": enunciado, "alternativas": alternativas, "disciplina": disciplina_raw or "",
         "disciplina_juridica": None}          # só o conteúdo; o rótulo é aplicado abaixo
    _fgv.classificar_lei(q)
    pontos, motivos = q["pontuacao_lei"], list(q["motivos_lei"])
    texto = " ".join([enunciado, *alternativas.values()])
    cita_norma = bool(q["leis"] or q["sumulas"] or REGEX_NORMA_CITADA.search(texto))
    cargo_jur = any(REGEX_CARGO_JURIDICO.search(c or "") for c in cargos)
    cita_artigo = bool(q["artigos"])
    rotulo = _rotulo(disciplina_raw)

    if cita_norma:
        return "sim", pontos, "cita_norma", motivos
    if rotulo is not True and REGEX_LINGUA.search(enunciado):
        return "nao", pontos, "lingua_portuguesa", motivos
    if rotulo is True:
        if pontos >= 1 or cita_artigo:
            return "sim", pontos, "disciplina_juridica+texto", motivos
        return "revisar", pontos, "disciplina_juridica_sem_indicio", motivos
    if rotulo is False:
        if cita_artigo and pontos >= 3:
            return "revisar", pontos, "disciplina_nao_juridica_cita_artigo", motivos
        return "nao", pontos, "disciplina_nao_juridica", motivos
    # rótulo genérico ou ausente: o texto decide, com um empurrão se o cargo é jurídico
    if cargo_jur and pontos >= 2:
        return "sim", pontos, "texto+cargo_juridico", motivos
    if pontos >= 3:
        return "sim", pontos, "texto", motivos
    if pontos >= 1:
        return "revisar", pontos, "texto_fraco", motivos
    return "nao", pontos, "texto", motivos


def classificar_banco(caminho_db, refazer=True, log=print):
    """Classifica todas as questões do banco e grava em `questao_juridica`. Devolve contagens."""
    import json
    con = sqlite3.connect(str(caminho_db))
    con.row_factory = sqlite3.Row
    con.executescript(ESQUEMA)
    ja = set() if refazer else {r[0] for r in con.execute("SELECT questao_id FROM questao_juridica")}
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
    contagem = {n: 0 for n in NIVEIS}
    for q in con.execute("SELECT id, enunciado, disciplina_raw FROM questao").fetchall():
        if q["id"] in ja or q["id"] not in bancas:
            continue
        nivel, pontos, regra, motivos = classificar(q["enunciado"], alts.get(q["id"], {}),
                                                    q["disciplina_raw"], bancas[q["id"]],
                                                    cargos.get(q["id"], ()))
        con.execute("INSERT OR REPLACE INTO questao_juridica VALUES (?,?,?,?,?,?)",
                    (q["id"], nivel, pontos, regra, json.dumps(motivos, ensure_ascii=False), VERSAO))
        contagem[nivel] += 1
    con.commit()
    con.close()
    return contagem
