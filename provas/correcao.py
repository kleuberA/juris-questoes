"""Correção manual de questões (feita no visualizador) e a proteção dela contra recoleta.

Uma questão corrigida:
  - guarda a leitura original (`questao_corrigida.original_json`), então dá para reverter;
  - não é sobrescrita por uma leitura "melhor" nem rebaixada para `revisar` ao recoletar a prova;
  - a resposta que você escolheu vale em todos os cadernos em que ela aparece.

As alternativas ficam em `alternativa(ordem)`: a ordem é canônica e cada caderno mapeia sua letra
para ela (`aplicacao.letras_json`). Editar o texto mexe na linha; a letra de cada caderno continua certa.
"""
import json
import sqlite3

from . import confianca
from .core import dedupe

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_corrigida (
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  original_json TEXT NOT NULL,
  status_resposta TEXT NOT NULL DEFAULT 'valido',
  corrigida_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""
STATUS_VALIDOS = {"valido", "anulada", "ausente"}
MAX_ALTERNATIVAS = 5


class ErroDeCorrecao(ValueError):
    pass


def garantir_tabela(con):
    con.executescript(ESQUEMA)


def _letras(n):
    return [chr(65 + i) for i in range(n)]


def _estado(con, qid):
    q = con.execute("SELECT * FROM questao WHERE id=?", (qid,)).fetchone()
    if q is None:
        raise ErroDeCorrecao("questão não existe")
    alts = {r[0]: r[1] for r in con.execute(
        "SELECT ordem, texto FROM alternativa WHERE questao_id=? ORDER BY ordem", (qid,))}
    # MESMA ordem do export (concurso, cargo, tipo, número): o 1º caderno define as letras que o
    # visualizador mostra, e é nesse referencial que o texto editado chega
    aps = [dict(r) for r in con.execute(
        """SELECT a.caderno_id, a.numero, a.letra, a.gabarito_status, a.letras_json
           FROM aplicacao a JOIN caderno c ON c.id = a.caderno_id JOIN cargo g ON g.id = c.cargo_id
           WHERE a.questao_id=? ORDER BY c.concurso_id, g.nome, c.tipo, a.numero""", (qid,))]
    return q, alts, aps


def _limpar_alertas_do_caderno(con, caderno_id, numero):
    """Tira do caderno os alertas daquela questão; se não sobrar nenhum, o caderno volta a ok."""
    r = con.execute("SELECT qa_status, qa_alertas FROM caderno WHERE id=?", (caderno_id,)).fetchone()
    alertas = [a for a in json.loads(r[1]) if not a.startswith(f"questão {numero}:")]
    status = r[0]
    if status == "revisar" and not alertas:
        status = "ok"
    con.execute("UPDATE caderno SET qa_alertas=?, qa_status=? WHERE id=?",
                (json.dumps(alertas, ensure_ascii=False), status, caderno_id))


def corrigir(con, qid, enunciado, texto_apoio, alternativas, resposta):
    """Aplica a correção. `alternativas`: {letra: texto} (letras A.. na ordem exibida);
    `resposta`: letra, 'anulada' ou 'ausente'. Levanta ErroDeCorrecao se algo não fecha."""
    enunciado = (enunciado or "").strip()
    texto_apoio = (texto_apoio or "").strip() or None
    if not enunciado:
        raise ErroDeCorrecao("o enunciado não pode ficar vazio")
    q, alts_atuais, aps = _estado(con, qid)
    if not aps:
        raise ErroDeCorrecao("a questão não está em nenhum caderno")
    ordens = json.loads(aps[0]["letras_json"])           # ordem canônica de cada letra (A, B, C...)
    letras_novas = sorted(alternativas)
    if letras_novas != _letras(len(letras_novas)):
        raise ErroDeCorrecao("as alternativas precisam ser A, B, C... sem buracos")
    if not 2 <= len(letras_novas) <= MAX_ALTERNATIVAS:
        raise ErroDeCorrecao(f"é preciso entre 2 e {MAX_ALTERNATIVAS} alternativas")
    if len(letras_novas) < len(ordens):
        raise ErroDeCorrecao("não dá para remover alternativas (cada caderno aponta para elas)")
    textos = {l: (alternativas[l] or "").strip() for l in letras_novas}
    vazias = [l for l, t in textos.items() if not t]
    if vazias:
        raise ErroDeCorrecao(f"alternativa(s) vazia(s): {', '.join(vazias)}")

    if resposta in letras_novas:
        status = "valido"
    elif resposta in ("anulada", "ausente"):
        status = resposta
    else:
        raise ErroDeCorrecao(f"resposta inválida: {resposta!r}")

    if not con.execute("SELECT 1 FROM questao_corrigida WHERE questao_id=?", (qid,)).fetchone():
        original = {
            "enunciado": q["enunciado"], "texto_apoio": q["texto_apoio"], "texto_norm": q["texto_norm"],
            "alt_correta_ordem": q["alt_correta_ordem"], "alt_correta_texto": q["alt_correta_texto"],
            "qa_status": q["qa_status"], "qa_motivo": q["qa_motivo"],
            "alternativas": {str(o): t for o, t in alts_atuais.items()},
            "aplicacoes": aps,
            "cadernos": {str(a["caderno_id"]): list(con.execute(
                "SELECT qa_status, qa_alertas FROM caderno WHERE id=?", (a["caderno_id"],)).fetchone()) for a in aps}}
        con.execute("INSERT INTO questao_corrigida (questao_id, original_json, status_resposta) VALUES (?,?,?)",
                    (qid, json.dumps(original, ensure_ascii=False), status))

    # alternativas novas (além das que já existiam) ganham ordem nova, em todos os cadernos
    novas_ordens = list(ordens)
    proxima = (max(alts_atuais) + 1) if alts_atuais else 0
    for _ in range(len(letras_novas) - len(ordens)):
        novas_ordens.append(proxima)
        proxima += 1
    for letra, ordem in zip(letras_novas, novas_ordens):
        if ordem in alts_atuais:
            con.execute("UPDATE alternativa SET texto=? WHERE questao_id=? AND ordem=?", (textos[letra], qid, ordem))
        else:
            con.execute("INSERT INTO alternativa VALUES (?,?,?)", (qid, ordem, textos[letra]))
    extras = novas_ordens[len(ordens):]
    mapas = {}                                       # cada caderno mantém o seu mapeamento letra -> ordem
    for a in aps:
        mapas[(a["caderno_id"], a["numero"])] = json.loads(a["letras_json"]) + extras
        if extras:
            con.execute("UPDATE aplicacao SET letras_json=? WHERE caderno_id=? AND numero=?",
                        (json.dumps(mapas[(a["caderno_id"], a["numero"])]), a["caderno_id"], a["numero"]))

    ordem_certa = novas_ordens[letras_novas.index(resposta)] if status == "valido" else None
    lista = [textos[l] for l in letras_novas]
    con.execute("""UPDATE questao SET enunciado=?, texto_apoio=?, texto_norm=?, alt_correta_ordem=?,
                   alt_correta_texto=?, qa_status='ok', qa_motivo='' WHERE id=?""",
                (enunciado, texto_apoio, dedupe.texto_norm(enunciado, texto_apoio, lista), ordem_certa,
                 textos[resposta] if status == "valido" else None, qid))
    for a in aps:
        mapa = mapas[(a["caderno_id"], a["numero"])]
        letra = chr(65 + mapa.index(ordem_certa)) if status == "valido" and ordem_certa in mapa else None
        con.execute("UPDATE aplicacao SET letra=?, gabarito_status=? WHERE caderno_id=? AND numero=?",
                    (letra, status, a["caderno_id"], a["numero"]))
        _limpar_alertas_do_caderno(con, a["caderno_id"], a["numero"])
    con.execute("UPDATE questao_corrigida SET status_resposta=?, corrigida_em=CURRENT_TIMESTAMP WHERE questao_id=?",
                (status, qid))
    con.commit()
    confianca.reselar(con, [qid])
    return {"id": qid, "status_resposta": status}


def reverter(con, qid):
    """Volta à leitura original (a que existia antes da primeira correção)."""
    r = con.execute("SELECT original_json FROM questao_corrigida WHERE questao_id=?", (qid,)).fetchone()
    if r is None:
        raise ErroDeCorrecao("a questão não foi corrigida")
    o = json.loads(r[0])
    con.execute("""UPDATE questao SET enunciado=?, texto_apoio=?, texto_norm=?, alt_correta_ordem=?,
                   alt_correta_texto=?, qa_status=?, qa_motivo=? WHERE id=?""",
                (o["enunciado"], o["texto_apoio"], o["texto_norm"], o["alt_correta_ordem"], o["alt_correta_texto"],
                 o["qa_status"], o["qa_motivo"], qid))
    ordens_originais = {int(k) for k in o["alternativas"]}
    con.execute("DELETE FROM alternativa WHERE questao_id=? AND ordem NOT IN (%s)"
                % ",".join(str(i) for i in sorted(ordens_originais) or [-1]), (qid,))
    for ordem, texto in o["alternativas"].items():
        con.execute("INSERT OR REPLACE INTO alternativa VALUES (?,?,?)", (qid, int(ordem), texto))
    for a in o["aplicacoes"]:
        con.execute("""UPDATE aplicacao SET letra=?, gabarito_status=?, letras_json=?
                       WHERE caderno_id=? AND numero=?""",
                    (a["letra"], a["gabarito_status"], a["letras_json"], a["caderno_id"], a["numero"]))
    for caderno_id, (status, alertas) in o.get("cadernos", {}).items():   # volta o alerta que a correção limpou
        con.execute("UPDATE caderno SET qa_status=?, qa_alertas=? WHERE id=?", (status, alertas, int(caderno_id)))
    con.execute("DELETE FROM questao_corrigida WHERE questao_id=?", (qid,))
    con.commit()
    confianca.reselar(con, [qid])
    return {"id": qid}


def corrigidas(con):
    garantir_tabela(con)
    return {r[0]: r[1] for r in con.execute("SELECT questao_id, corrigida_em FROM questao_corrigida")}


def esta_corrigida(con, qid):
    try:
        return con.execute("SELECT 1 FROM questao_corrigida WHERE questao_id=?", (qid,)).fetchone() is not None
    except sqlite3.OperationalError:       # banco antigo, sem a tabela
        return False


def letra_da_correcao(con, qid, mapa):
    """Para a recoleta: (letra, status) que valem neste caderno para uma questão corrigida.
    `mapa`: {letra: ordem} da leitura atual. None se a correção não define resposta aplicável."""
    r = con.execute("""SELECT c.status_resposta, q.alt_correta_ordem FROM questao_corrigida c
                       JOIN questao q ON q.id = c.questao_id WHERE c.questao_id=?""", (qid,)).fetchone()
    if r is None:
        return None
    status, ordem = r
    if status != "valido":
        return None, status
    letra = next((l for l, o in mapa.items() if o == ordem), None)
    return (letra, "valido") if letra else (None, "ausente")


def estado(con, qid):
    """A questão como o export/visualizador a mostra (letras do 1º caderno), para a tela se atualizar
    com o que de fato está no banco depois de corrigir ou reverter."""
    q, alts, aps = _estado(con, qid)
    ordens = json.loads(aps[0]["letras_json"]) if aps else []
    letras = _letras(len(ordens))
    ordem_certa = q["alt_correta_ordem"]
    status = aps[0]["gabarito_status"] if aps else "ausente"
    resposta = letras[ordens.index(ordem_certa)] if ordem_certa in ordens and status != "anulada" else None
    return {"id": qid, "en": q["enunciado"], "apoio": q["texto_apoio"],
            "alt": {l: alts[o] for l, o in zip(letras, ordens)}, "ok": resposta, "st": status,
            "alt_ok": q["alt_correta_texto"], "qa": q["qa_status"]}
