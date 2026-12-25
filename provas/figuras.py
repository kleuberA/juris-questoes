"""Questões com imagem ou fórmula: quase nunca são de lei, então saem sozinhas (ver limpeza.aplicar).

Conta como imagem a figura de verdade; o logotipo da banca, repetido na mesma posição em várias páginas do caderno, não
(no Promotor do MP-RS ele "ilustrava" 63 questões de Direito). Conta como fórmula o símbolo matemático que não aparece em
texto corrido, a equação ("f(x) = 2x + 1") e o símbolo que a leitura perdeu; "m²", "nº", "45°" e "R$" não.

Ficam: a que cita uma lei e, no caso de fórmula, a jurídica de disciplina de Direito ("IPVA = 4%" num enunciado de
Tributário). O resto sai mesmo se o classificador ficou em dúvida, e volta pela aba Limpeza.
"""
import re
from collections import defaultdict

REGEX_SIMBOLO = re.compile(r"[∑∫√∂∇∞∏∈∉⊂⊆∪∩∅∀∃∧∨¬⇒⇔↔≅≡∝⊕⊗∼≤≥≠≈α-ωΓΔΘΛΞΠΣΦΨΩ]")
REGEX_EQUACAO = re.compile(
    r"(?<![\w/&?])[A-Za-z](?:\d|\([a-z, ]{1,8}\))?\s*=\s*[-+(]?\s*(?:\d|[A-Za-z]\b)|\b[fgh]\([xyzt]\)"
    r"|\b(?:log|sen|cos|tg|ln)\s*\(|\d\s*[+*/^]\s*[xyz]\b|\b\d*[xyz]\s*[+^]\s*\d")
REGEX_ARQUIVO = re.compile(r"^(.*/)p\d+_(\d+_\d+_\d+)\.png$")
PAGINAS_DO_LOGOTIPO = 3


def tem_formula(texto, qa_motivo=""):
    return "simbolos" in (qa_motivo or "") or bool(REGEX_SIMBOLO.search(texto) or REGEX_EQUACAO.search(texto))


def decorativas(posicoes):
    """Das `posicoes` [(página, chave da imagem na página)], as chaves repetidas em PAGINAS_DO_LOGOTIPO páginas ou mais."""
    paginas = defaultdict(set)
    for pagina, chave in posicoes:
        paginas[chave].add(pagina)
    return {c for c, p in paginas.items() if len(p) >= PAGINAS_DO_LOGOTIPO}


def tirar_logotipos(linhas, figuras):
    """(linhas, figuras) sem as imagens repetidas na mesma posição de várias páginas. O nome é pPÁGINA_Y_X_XREF.png."""
    partes = {n: n[1:-4].split("_", 1) for n in figuras}
    fora = decorativas(partes.values())
    if not fora:
        return linhas, figuras
    ruins = {n for n, (_, chave) in partes.items() if chave in fora}
    marcas = {f"[[IMG:{n}]]" for n in ruins}
    return [l for l in linhas if l not in marcas], {n: x for n, x in figuras.items() if n not in ruins}


def com_imagem(con):
    """Questões com pelo menos uma imagem que não é logotipo."""
    from .exclusoes import _existe
    if not _existe(con, "imagem"):
        return set()
    linhas = con.execute("SELECT questao_id, arquivo FROM imagem").fetchall()
    chaves = {a: REGEX_ARQUIVO.match(a) for _, a in linhas}
    logos = decorativas((a, m.groups()) for a, m in chaves.items() if m)
    return {q for q, a in linhas if not (chaves[a] and chaves[a].groups() in logos)}


def questoes(con, candidatas):
    """Das `candidatas` (ids), as que têm imagem ou fórmula e não parecem de lei."""
    from .areas import JURIDICAS
    from .exclusoes import _existe
    citam = {r[0] for r in con.execute("SELECT questao_id FROM questao_norma")} if _existe(con, "questao_norma") else set()
    de_direito = set()
    if _existe(con, "questao_juridica") and _existe(con, "questao_disciplina"):
        de_direito = {q for q, d in con.execute(
            "SELECT j.questao_id, d.disciplina_id FROM questao_juridica j JOIN questao_disciplina d USING (questao_id) "
            "WHERE j.nivel = 'sim'") if d in JURIDICAS}
    imagem, livres = com_imagem(con), set(candidatas) - citam
    achadas = livres & imagem
    textos = defaultdict(list)
    for q, t in con.execute("SELECT questao_id, texto FROM alternativa"):
        if q in livres:
            textos[q].append(t or "")
    for q, enunciado, motivo in con.execute("SELECT id, enunciado, qa_motivo FROM questao"):
        if q in livres and q not in de_direito and tem_formula(" ".join([enunciado or "", *textos[q]]), motivo):
            achadas.add(q)
    return achadas
