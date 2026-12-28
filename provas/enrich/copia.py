"""Artigo pela CÓPIA FIEL: a afirmação que o gabarito dá como verdadeira repete, quase palavra por palavra, um dispositivo de lei.

É a evidência mais forte depois da citação. Só vale para o que se sabe verdadeiro:

  resposta   o texto da alternativa certa ("são anuláveis os negócios jurídicos, quando…")
  inteira    o enunciado completado pela alternativa certa ("Os créditos… serão incorporados. Essa regra se aplica" + "aos especiais")
  item       cada item que o gabarito dá como certo ("I e III, apenas"; "V – F – V"): cada um pode copiar um artigo diferente
  certo      o enunciado de uma questão de julgar cujo gabarito é Certo

Procura em todas as leis baixadas, não só nas citadas: a cópia diz também qual é a lei. Lida à mão em 2026-12-28 (65 questões que não tinham
artigo, 28 fora do Direito e as 22 em que o artigo confirmado era outro): os erros eram quase todos de um tipo só, a lei de um estado ou cidade
que copia a federal. Por isso a lei que a questão cita manda (`onde_procurar`), e fora dela a exigência é maior.
"""
import json
import re
import sqlite3
from collections import defaultdict

import numpy as np

from ..paralelo import mapear
from .alinhamento import _ITENS, _RESPOSTA_DE_ITENS, _partir_itens, leis_citadas, palavras, trincas
from .vetores import Trechos

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_artigo_copia (
  questao_id TEXT NOT NULL REFERENCES questao(id) ON DELETE CASCADE,
  norma_id TEXT NOT NULL, artigo TEXT NOT NULL,
  de TEXT NOT NULL,                   -- resposta | inteira | item | certo
  trincas INTEGER NOT NULL,           -- sequências de 3 palavras em comum com o dispositivo
  parte REAL NOT NULL,                -- que parte da afirmação está no dispositivo
  dispositivo TEXT,                   -- começo do texto copiado
  PRIMARY KEY (questao_id, norma_id, artigo)
);
"""
MINIMO = 6              # trincas em comum: abaixo disto, expressão corrente do Direito casa por acaso
PARTE = 0.6             # parte da afirmação que está no dispositivo
FOLGA = 0.8             # o 2º artigo tem no máximo isto das trincas do 1º (artigos gêmeos, como CDC 12 e 14, não decidem)
PARTE_FORA, FOLGA_FORA = 0.8, 0.5       # a questão cita outra lei: exige cópia quase inteira e sem concorrente
PARTE_DIREITO = 0.75    # para a cópia provar também que a questão é de Direito
REGRA = "copia_da_lei"  # em questao_juridica

_NOTAS_VF = re.compile(r"\W*[VFCE](?:\W+(?:e\W+)?[VFCE])+\W*")
_EXCETO = re.compile(r"(?i)\b[àa]\s+exce[çc][ãa]o\s+de\s+uma?\b|\bexceto\s*:?\s*$")
_CERTO = re.compile(r"(?i)\W*(?:certo|c|verdadeiro)\W*")
# a pergunta é sobre norma local ou interna que o detector de leis não identifica pelo nome
_NORMA_PROPRIA = re.compile(
    r"Regulamento\s+Intern|Regimento\s+Intern|Normas\s+de\s+Servi[çc]o|Consolida[çc][ãa]o\s+Normativa|C[óo]digo\s+de\s+Normas"
    r"|(?:legisla[çc][ãa]o|Lei\s+Complementar|Lei\s+Org[âa]nica|Constitui[çc][ãa]o)\b[^.;:?]{0,40}?\b(?:estadual|municipal|distrital|d[oe]\s+Estado|do\s+Munic[ií]pio)", re.I)
NAO_SAO_LEI = ("sumula:", "sv:", "rg:", "ec:")       # a emenda já traz a Constituição junto (leis_citadas)
_LOCAL_OU_SEM_DONO = re.compile(r"(?:ce|lo|ri|codigo-etica)(?::|$)|[a-z]+-(?:estadual|municipal|distrital):")


def afirmacoes(enunciado, certa):
    """[(de onde, texto)] do que a questão afirma e o gabarito confirma. Vazio se ela pede a incorreta ou se não dá para separar os itens."""
    from .interpretacao import NEGATIVA, comando, negativa
    resposta = " ".join((certa or "").split())
    # "…são corretas, exceto uma. Assinale-a.": o comando lido é só a última frase. Corrigir isso em `comando` mexia na calibração do
    # reordenador: três questões de medida a menos subiam o corte de 0,850 para 0,859 e tiravam 100 artigos certos (medido em 2026-12-28)
    curta = len(comando(enunciado)[1]) < 25
    if not resposta or negativa(enunciado) or _EXCETO.search(enunciado) or (curta and NEGATIVA.search(enunciado)):
        return []
    partes = _partir_itens(enunciado)
    if partes:
        itens = partes[1]
        if _NOTAS_VF.fullmatch(resposta):
            notas = re.findall("[VFCE]", resposta)
            return [("item", itens[i]) for i, x in enumerate(notas) if x in "VC"] if len(notas) == len(itens) else []
        if len(resposta) <= 90 and _RESPOSTA_DE_ITENS.match(resposta):
            certos = [_ITENS.index(r) for r in re.findall(r"\b[IVX]+\b", resposta) if r in _ITENS]
            return [("item", itens[i]) for i in certos] if certos and max(certos) < len(itens) else []
        return []
    if _CERTO.fullmatch(resposta):
        return [("certo", enunciado)]
    return [("resposta", resposta), ("inteira", f"{enunciado.rstrip(' :.')} {resposta}")] if len(resposta) > 40 else []


class Leis:
    """As trincas de todas as leis num bloco só: a afirmação é comparada com tudo de uma vez."""

    def __init__(self, indice):
        self.vocabulario = indice.vocabulario
        self.unidades, chaves, trechos = [], [], []
        for nid in sorted(indice.trechos):
            t = indice.trechos[nid]
            chaves.append(t.chaves)
            trechos.append(t.trechos.astype(np.int32) + len(self.unidades))
            self.unidades += [(nid, a, texto) for a, _, texto in indice.unidades[nid]]
        self.trechos = Trechos(np.concatenate(chaves), np.concatenate(trechos), len(self.unidades))
        self.normas = set(indice.trechos)
        self.por_numero = defaultdict(set)
        for n in self.normas:
            self.por_numero[_sem_ano(n)].add(n)

    def parecidos(self, texto):
        """(trincas da afirmação, [(em comum, norma, artigo, dispositivo)] do artigo mais parecido para o menos)."""
        ts = trincas(palavras(texto))
        if len(ts) < MINIMO:
            return len(ts), []
        melhor = {}
        for k, h in self.trechos.contar(self.vocabulario.chaves(ts), 3):
            nid, artigo, _ = self.unidades[k]
            if h > melhor.get((nid, artigo), (0,))[0]:
                melhor[(nid, artigo)] = (h, k)
        return len(ts), sorted(((h, *rot, k) for rot, (h, k) in melhor.items()), key=lambda x: (-x[0], x[1], x[2]))


def _sem_ano(norma):
    return ":".join(norma.split(":")[:2])


def onde_procurar(citadas, enunciado, leis):
    """(leis citadas que têm texto, pode procurar nas outras?). Não pode quando a questão é sobre uma norma que não temos: o estatuto do
    estado costuma copiar o federal, e o artigo federal não é a resposta."""
    from .mapa import _pede_lei_local
    com_texto, sem_texto = set(), False
    for n in citadas:
        # "Lei nº 6.404/1964": o número é da lei das S.A. e o ano foi escrito errado
        achadas = {n} & leis.normas or (leis.por_numero.get(_sem_ano(n), set()) if n.startswith("lei:") else set())
        com_texto |= achadas
        sem_texto = sem_texto or bool(_LOCAL_OU_SEM_DONO.match(n)) or not (achadas or n.startswith(NAO_SAO_LEI))
    return com_texto, not (sem_texto or _NORMA_PROPRIA.search(enunciado) or _pede_lei_local(enunciado, ""))


def achar(leis, citadas, enunciado, certa):
    """[(norma, artigo, de onde, trincas, parte, dispositivo)]: os artigos copiados pelo que a questão tem de verdadeiro."""
    from .mapa import _pede_lei_local
    ditas = afirmacoes(enunciado, certa)
    if not ditas:
        return []
    com_texto, nas_outras = onde_procurar(citadas, enunciado, leis)
    comparadas = [(de, *leis.parecidos(texto)) for de, texto in ditas]
    exigido = (PARTE_FORA, FOLGA_FORA) if citadas else (PARTE, FOLGA)
    # nas outras leis, só se nada saiu das citadas: "com base no ECA, …" é do ECA, mesmo que um item repita também a Constituição
    achados = _copiados(comparadas, lambda n: n in com_texto, PARTE, FOLGA) or (
        _copiados(comparadas, lambda n: True, *exigido) if nas_outras else {})
    return [(*rot, de, h, parte, leis.unidades[k][2]) for rot, (de, h, parte, k) in sorted(achados.items())
            if rot[1] != "1" and (rot[0] in com_texto or not _pede_lei_local(enunciado, rot[0]))]       # art. 1º: a apresentação da lei


def _copiados(comparadas, vale, parte, folga):
    """{(norma, artigo): (de onde, trincas, parte, dispositivo)} do artigo que cada afirmação copia, entre as leis que valem."""
    achados = {}
    for de, n, lista in comparadas:
        if achados and de == "inteira":         # a resposta sozinha já decidiu
            continue
        lista = [x for x in lista if vale(x[1])]
        if not lista or lista[0][0] < max(MINIMO, parte * n) or (len(lista) > 1 and lista[1][0] > folga * lista[0][0]):
            continue
        h, norma, artigo, k = lista[0]
        if h > achados.get((norma, artigo), (None, 0))[1]:
            achados[(norma, artigo)] = (de, h, round(h / n, 3), k)
    return achados


def _achar(leis, item):
    return achar(leis, *item)


def executar(caminho_db, indice):
    """Refaz `questao_artigo_copia` e dá como de Direito a questão cuja resposta copia a lei. Devolve a contagem."""
    con = sqlite3.connect(str(caminho_db))
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(ESQUEMA)
    if indice is None or not indice.trechos:
        con.close()
        return {"sem_texto_de_lei": 1}
    citadas = leis_citadas(con)
    itens = {q: (citadas.get(q, set()), enunciado or "", certa) for q, enunciado, certa in con.execute(
        "SELECT q.id, q.enunciado, a.texto FROM questao q JOIN alternativa a ON a.questao_id = q.id AND a.ordem = q.alt_correta_ordem ORDER BY q.id")}
    achados = dict(zip(itens, mapear(_achar, Leis(indice), itens.values())))
    linhas = [(q, *x) for q, xs in achados.items() for x in xs]
    prova = {q: f"copia o art. {a} de {n}" for q, n, a, _, _, parte, _ in linhas if parte >= PARTE_DIREITO}
    with con:
        con.execute("DELETE FROM questao_artigo_copia")
        con.executemany("INSERT INTO questao_artigo_copia VALUES (?,?,?,?,?,?,?)", linhas)
        promovidas = _dar_como_direito(con, prova)
    con.close()
    return {"questões": sum(map(bool, achados.values())), "artigos": len(linhas), "dadas como de Direito": promovidas}


def _dar_como_direito(con, prova):
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_juridica'").fetchone():
        return 0
    # a que não copia mais (o texto da lei mudou) volta para o classificador na próxima rodada
    antigas = [(q,) for q, in con.execute("SELECT questao_id FROM questao_juridica WHERE regra = ?", (REGRA,)) if q not in prova]
    con.executemany("DELETE FROM questao_juridica WHERE questao_id = ?", antigas)
    con.executemany("UPDATE questao_juridica SET nivel = 'sim', regra = ?, motivos = ? WHERE questao_id = ? AND nivel != 'sim'",
                    [(REGRA, json.dumps([m], ensure_ascii=False), q) for q, m in prova.items()])
    return con.execute("SELECT COUNT(*) FROM questao_juridica WHERE regra = ?", (REGRA,)).fetchone()[0]
