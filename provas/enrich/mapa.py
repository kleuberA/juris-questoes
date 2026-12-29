"""Mapa de incidência: quais artigos, de quais leis, mais caem (por banca, ano, cargo, disciplina).

Junta numa tabela só (`questao_artigo`) o artigo de cada questão, venha de onde vier:

  citado            o texto cita o artigo e a norma (questao_dispositivo, ver enrich/normas.py); ou cita o artigo sem dizer de que
                    lei, e quem não olha a citação (o reordenador, a cópia da lei) chega ao mesmo artigo
  citado_distrator  só uma alternativa errada cita o artigo: a questão fala dele, mas é palpite -> revisar
  citado_contexto   o enunciado cita o artigo, mas só como contexto do caso ("roubo (art. 157 do CP)" numa questão
                    de processo penal; ver enrich/interpretacao.py) -> revisar, e a questão passa pela inferência
  citado_faixa      artigo de uma faixa ("arts. 37 a 42") que o texto não aponta -> revisar
  inferido_<metodo> a questão cita só a lei; artigo provável (questao_artigo_inferido, ver enrich/alinhamento.py),
                    só o 1º colocado
  inferido_copia    o que a questão afirma copia o artigo (enrich/copia.py). Vale sobre as outras inferências; vários
                    itens podem copiar artigos diferentes, e aí todos entram
  inferido_apoio    o reordenador pôs o artigo em 1º sem certeza bastante, e é ele também o dispositivo mais parecido com o que a questão
                    afirma, em todas as leis (questao_artigo_apoio). Vale também quando a lei é só provável
  inferido_vizinho  artigo de uma questão parecida já rotulada (enrich/vizinhos.py); entra só como `ok` medido
  revisado          artigo que você acrescentou na página de revisão (provas/revisao.py)

A sua revisão manda sobre tudo: o que você confirma vira `ok` (coluna `revisado` = 1), o que você nega sai do mapa
e "sem artigo de lei" tira a questão do mapa.

O status vem da fonte (`ok` só com medição, como no resto do projeto). A view `v_mapa_artigos` cruza cada
linha com as aplicações (banca, concurso, ano, cargo oficial, nível, disciplina); `ranking` conta questões
DISTINTAS (a mesma questão nos 4 tipos de caderno conta uma vez) e concursos.

Uso direto em SQL:
  SELECT norma_id, artigo, COUNT(DISTINCT questao_id) n FROM v_mapa_artigos
  WHERE status='ok' AND ano=2026 GROUP BY 1,2 ORDER BY n DESC LIMIT 20;
"""
import csv
import gc
import re
import sqlite3
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

from .vigencia import anos_das_provas, fora_do_tempo

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_artigo (
  questao_id TEXT NOT NULL REFERENCES questao(id) ON DELETE CASCADE,
  norma_id TEXT NOT NULL, artigo TEXT NOT NULL,
  fonte TEXT NOT NULL,                -- citado | citado_distrator | inferido_<metodo>
  status TEXT NOT NULL CHECK (status IN ('ok','revisar')),
  confianca REAL,
  revisado INTEGER NOT NULL DEFAULT 0,  -- 1 = conferido por você na página de revisão
  PRIMARY KEY (questao_id, norma_id, artigo)
);
CREATE TABLE IF NOT EXISTS questao_artigo_duvida (    -- artigo que uma etapa deu como certo e a conferência final não aceitou
  questao_id TEXT NOT NULL REFERENCES questao(id) ON DELETE CASCADE,
  norma_id TEXT NOT NULL, artigo TEXT NOT NULL, fonte TEXT NOT NULL,
  motivo TEXT NOT NULL,               -- ver `duvidas`
  PRIMARY KEY (questao_id, norma_id, artigo)
);
CREATE INDEX IF NOT EXISTS ix_questao_artigo ON questao_artigo (norma_id, artigo);
DROP VIEW IF EXISTS v_mapa_artigos;
CREATE VIEW v_mapa_artigos AS
SELECT x.questao_id, x.norma_id, n.nome AS norma_nome, n.sigla AS norma_sigla, x.artigo, x.fonte, x.status,
       x.confianca, x.revisado, k.banca_id, k.id AS concurso_id, k.nome AS concurso_nome, k.orgao,
       CAST(COALESCE(substr(c.data_aplicacao, 1, 4), k.ano) AS INTEGER) AS ano,
       COALESCE(g.nome_oficial, g.nome) AS cargo, g.nivel, c.tipo, a.numero,
       d.nome AS disciplina, qd.status AS disciplina_status,
       COALESCE((SELECT 1 FROM questao_removida r WHERE r.questao_id = x.questao_id),
                (SELECT 1 FROM conferencia h WHERE h.questao_id = x.questao_id AND h.estado = 'erro')) AS removida
FROM questao_artigo x
JOIN aplicacao a ON a.questao_id = x.questao_id
JOIN caderno c ON c.id = a.caderno_id
JOIN concurso k ON k.id = c.concurso_id
JOIN cargo g ON g.id = c.cargo_id
LEFT JOIN norma n ON n.id = x.norma_id
LEFT JOIN questao_disciplina qd ON qd.questao_id = x.questao_id
LEFT JOIN disciplina d ON d.id = qd.disciplina_id;
CREATE TABLE IF NOT EXISTS questao_lei (
  questao_id TEXT NOT NULL REFERENCES questao(id) ON DELETE CASCADE,
  norma_id TEXT NOT NULL,
  fonte TEXT NOT NULL,                -- citada | artigo (do mapa de artigos) | inferida (questões parecidas)
  status TEXT NOT NULL CHECK (status IN ('ok','revisar')),
  PRIMARY KEY (questao_id, norma_id)
);
DROP VIEW IF EXISTS v_mapa_leis;
CREATE VIEW v_mapa_leis AS
SELECT x.questao_id, x.norma_id, n.nome AS norma_nome, n.sigla AS norma_sigla, x.fonte, x.status,
       k.banca_id, k.id AS concurso_id, k.nome AS concurso_nome, k.orgao,
       CAST(COALESCE(substr(c.data_aplicacao, 1, 4), k.ano) AS INTEGER) AS ano,
       COALESCE(g.nome_oficial, g.nome) AS cargo, g.nivel, c.tipo, a.numero,
       d.nome AS disciplina, qd.status AS disciplina_status,
       COALESCE((SELECT 1 FROM questao_removida r WHERE r.questao_id = x.questao_id),
                (SELECT 1 FROM conferencia h WHERE h.questao_id = x.questao_id AND h.estado = 'erro')) AS removida
FROM questao_lei x
JOIN aplicacao a ON a.questao_id = x.questao_id
JOIN caderno c ON c.id = a.caderno_id
JOIN concurso k ON k.id = c.concurso_id
JOIN cargo g ON g.id = c.cargo_id
LEFT JOIN norma n ON n.id = x.norma_id
LEFT JOIN questao_disciplina qd ON qd.questao_id = x.questao_id
LEFT JOIN disciplina d ON d.id = qd.disciplina_id;
"""

PAPEIS_OK = ("enunciado", "apoio", "correta")     # lei citada aí é o assunto; só numa alternativa errada, palpite

CERTEZA_COM_APOIO = 0.30        # certeza do reordenador que basta quando o texto da lei também aponta o artigo
NOTA_COM_APOIO = 0.20           # quem não cita lei: nota mínima da lei provável em que os dois acham o mesmo artigo (abaixo dela, lidas, 6 erradas em 18)
CERTEZA_COM_CITACAO = 0.50      # a citação que não diz de que lei é, quando o reordenador, sem ver a citação, põe o mesmo artigo em 1º
CERTEZA_SEM_RESPOSTA = 0.80     # idem, citado numa alternativa de questão sem gabarito
PESO_STATUS = {"ok": 1, "revisar": 0}


def _garantir_etapas(con):
    """Banco em que as etapas anteriores ainda não rodaram: cria as tabelas delas (vazias), com o esquema
    de cada uma, para a view existir; o mapa sai vazio até elas rodarem."""
    from .. import revisao, servidor
    from . import alinhamento, copia, desatualizada, disciplinas, interpretacao, lei_provavel, normas, vizinhos
    for esquema in (normas.ESQUEMA, interpretacao.ESQUEMA, disciplinas.ESQUEMA, servidor.ESQUEMA, revisao.ESQUEMA,
                    vizinhos.ESQUEMA, lei_provavel.ESQUEMA, desatualizada.ESQUEMA, copia.ESQUEMA):
        con.executescript(esquema)
    alinhamento.garantir(con)
    colunas = {r[1] for r in con.execute("PRAGMA table_info(questao_artigo)")}
    if colunas and "revisado" not in colunas:       # tabela de antes da revisão manual
        con.execute("ALTER TABLE questao_artigo ADD COLUMN revisado INTEGER NOT NULL DEFAULT 0")


_LEI_LOCAL = re.compile(r"(?:ce|lo|ri)(?::|$)|[a-z]+-(?:estadual|municipal|distrital):")

# a lei local que a etapa de normas não identifica pelo nome: "o Estatuto dos Servidores do Estado do Pará", "as Normas de Serviço da Corregedoria"
_PERGUNTA_LEI_LOCAL = re.compile(
    r"(?:Estatuto|Regime\s+Jur[ií]dico)(?:\s+[ÚU]nico)?\s+d[oa]s?\s+(?:Servidor|Funcion[áa]rio|Policia)[^.;:?]{0,60}?\b(?:Munic[ií]pi|Municipa|Estado|Estadua|Distrit)"
    r"|(?:Normas\s+de\s+Servi[çc]o|Consolida[çc][ãa]o\s+(?:Normativa|das\s+Normas)|C[óo]digo\s+de\s+Normas)[^.;:?]{0,60}?\bCorregedoria"
    r"|C[óo]digo\s+Tribut[áa]rio\s+(?:Municipal|Estadual|do\s+Munic[ií]pio|do\s+Estado|do\s+Distrito)", re.I)

# a Lei 8.112 é só dos servidores federais: "João, servidor público no Estado do Tocantins, foi aposentado…" segue o estatuto do estado
_SERVIDOR_LOCAL = re.compile(r"\b(?:servidor\w*|servi[çc]o\s+p[úu]blico)\b[^.;:?]{0,120}?\b(?:estadua(?:l|is)|municipa(?:l|is)|distrita(?:l|is)|[dn]o\s+Estado|[dn]o\s+Munic[ií]pio)\b", re.I)
_SERVIDOR_FEDERAL = re.compile(r"\bfedera(?:l|is)\b|\bUni[ãa]o\b|8\.?112", re.I)


def _pede_lei_local(enunciado, norma):
    if _PERGUNTA_LEI_LOCAL.search(enunciado):
        return True
    return norma == "lei:8112:1990" and bool(_SERVIDOR_LOCAL.search(enunciado)) and not _SERVIDOR_FEDERAL.search(enunciado)


def duvidas(con, linhas, apoiados=(), do_texto=None):
    """{(questão, norma, artigo): motivo} dos artigos `ok` que não passam na conferência final, a mesma para todas as etapas:
    artigo_fora_da_lei    a lei está baixada e não tem esse artigo: a lei ou o número foram lidos errado (ou o texto está incompleto)
    so_no_texto_de_apoio  o artigo só aparece no texto que a questão manda ler; a pergunta e as alternativas não o citam
    resposta_desconhecida o artigo só aparece em alternativa e não se sabe qual é a certa: pode ser o da errada
    enunciado_cita_outra_lei  o artigo veio de questão parecida, mas o enunciado cita outra lei ("a Constituição do Estado de Goiás
                          dispõe…" parecida com uma da Constituição Federal)
    constituicao_ou_lei_local  o texto parece com o de uma lei federal, mas o enunciado pergunta pela constituição do estado, lei orgânica ou lei
                          de estado ou cidade (citada pelo número, ou pelo nome: "o Estatuto dos Servidores do Estado"), ou o servidor é
                          de estado ou cidade e a lei é a 8.112: a resposta está na outra
    lei_sem_dono          "Lei Orgânica do Município Alfa", "o regimento interno": não se sabe de qual cidade ou órgão, ou é inventada
    lei_so_na_errada      o artigo foi achado pela parecença com uma lei que só uma alternativa errada cita, e as questões
                          parecidas apontam outra. Lidas à mão (2026-12-26): com as parecidas apontando a mesma lei, 1 errado
                          em 31; apontando outra ou nenhuma, 9 em 18. Não vale se o artigo é também o mais parecido, entre todas as leis,
                          com o que a questão afirma (`apoiados`): 4 certas em 4
    lei_fora_do_tempo     a questão não cita a lei, que já estava revogada ou ainda não existia no dia da prova (enrich/vigencia.py)
    `do_texto`: {questão: (norma, artigo, certeza)} do 1º do reordenador."""
    do_texto = do_texto or {}
    com_texto = set()
    if con.execute("SELECT 1 FROM sqlite_master WHERE name='norma_dispositivo'").fetchone():
        com_texto = set(con.execute("SELECT DISTINCT norma_id, artigo FROM norma_dispositivo WHERE artigo IS NOT NULL"))
    leis = {n for n, _ in com_texto}
    papeis, do_enunciado = defaultdict(set), defaultdict(set)
    for q, n, a, papel in con.execute("SELECT questao_id, norma_id, artigo, papel FROM questao_dispositivo WHERE artigo IS NOT NULL "
                                      "AND norma_id IS NOT NULL"):
        papeis[(q, n, str(a))].add(papel)
    for q, n in con.execute("SELECT questao_id, norma_id FROM questao_norma_papel WHERE papel = 'enunciado' AND norma_id NOT LIKE 's%:%'"):
        do_enunciado[q].add("cf:1988" if n.startswith("ec:") else n)       # a emenda muda a CF; súmula não é lei e não contradiz
    papel_da_lei = defaultdict(set)
    for q, n, papel in con.execute("SELECT questao_id, norma_id, papel FROM questao_norma_papel"):
        papel_da_lei[(q, n)].add(papel)
        if n.startswith("ec:"):
            papel_da_lei[(q, "cf:1988")].add(papel)     # citar a emenda é citar a Constituição que ela muda
    tem_lei_provavel = con.execute("SELECT 1 FROM sqlite_master WHERE name = 'questao_norma_inferida'").fetchone()
    apontada = dict(con.execute("SELECT questao_id, norma_id FROM questao_norma_inferida")) if tem_lei_provavel else {}
    tem_questao = con.execute("SELECT 1 FROM sqlite_master WHERE name = 'questao'").fetchone()
    inferidas = {c[:2] for c, v in linhas.items() if v[1] == "ok" and v[0].startswith("inferido_")}
    enunciados = dict(con.execute("SELECT id, enunciado FROM questao")) if tem_questao else {}
    pede_local = {(q, n) for q, n in inferidas if _pede_lei_local(enunciados.get(q) or "", n)}
    anos = anos_das_provas(con)
    saida = {}
    for chave, (fonte, status, _, _) in linhas.items():
        if status != "ok":
            continue
        if ":" not in chave[1]:
            saida[chave] = "lei_sem_dono"
        elif chave[1] in leis and (chave[1], chave[2]) not in com_texto:
            saida[chave] = "artigo_fora_da_lei"
        elif fonte == "citado" and papeis.get(chave) == {"apoio"}:
            saida[chave] = "so_no_texto_de_apoio"
        elif fonte == "citado" and "alternativa" in papeis.get(chave, ()) and not papeis[chave] & set(PAPEIS_OK):
            if do_texto.get(chave[0], ())[:2] != chave[1:] or do_texto[chave[0]][2] < CERTEZA_SEM_RESPOSTA:
                saida[chave] = "resposta_desconhecida"
        elif fonte.startswith("inferido_") and chave[:2] not in papel_da_lei and fora_do_tempo(chave[1], anos.get(chave[0])):
            saida[chave] = "lei_fora_do_tempo"
        elif fonte == "inferido_vizinho" and do_enunciado.get(chave[0]) and chave[1] not in do_enunciado[chave[0]]:
            saida[chave] = "enunciado_cita_outra_lei"
        elif fonte in ("inferido_rerank", "inferido_apoio") and chave[1] not in do_enunciado[chave[0]] and any(map(_LEI_LOCAL.match, do_enunciado[chave[0]])):
            saida[chave] = "constituicao_ou_lei_local"
        elif fonte.startswith("inferido_") and chave[:2] in pede_local and chave[1] not in do_enunciado[chave[0]] and not _LEI_LOCAL.match(chave[1]):
            saida[chave] = "constituicao_ou_lei_local"
        elif fonte in ("inferido_rerank", "inferido_apoio") and chave not in apoiados and apontada.get(chave[0]) != chave[1] and papel_da_lei.get(chave[:2]) and not papel_da_lei[chave[:2]] & set(PAPEIS_OK):
            saida[chave] = "lei_so_na_errada"
    return saida


A_GUARDAR = ("questao_artigo", "questao_artigo_inferido", "questao_artigo_vizinho", "questao_norma_inferida", "questao_norma_candidata")


def _tem(con, tabela):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tabela,)).fetchone() is not None


def desfazer_pela_metade(caminho_db):
    """A rodada anterior parou no meio da etapa dos artigos (faltou memória, o computador desligou)? Volta aos artigos de antes dela. -> voltou?"""
    con = sqlite3.connect(str(caminho_db))
    try:
        if not _tem(con, "antes_pronto"):
            return False
        with con:
            for t in A_GUARDAR:
                if _tem(con, f"antes_{t}") and _tem(con, t):
                    colunas = [r[1] for r in con.execute(f"PRAGMA table_info(antes_{t})")]
                    comuns = ", ".join(c for c in (r[1] for r in con.execute(f"PRAGMA table_info({t})")) if c in colunas)
                    con.execute(f"DELETE FROM {t}")
                    con.execute(f"INSERT INTO {t} ({comuns}) SELECT {comuns} FROM antes_{t} WHERE questao_id IN (SELECT id FROM questao)")
            _esquecer(con)
        return True
    finally:
        con.close()


def _esquecer(con):
    for t in ("pronto", *A_GUARDAR):
        con.execute(f"DROP TABLE IF EXISTS antes_{t}")


@contextmanager
def ou_tudo_ou_nada(caminho_db):
    """A etapa dos artigos apaga e refaz várias tabelas, em minutos. Se ela não chega ao fim, valem os artigos de antes: sem isso, uma queda no
    meio deixava o banco com 13 mil artigos a menos até a rodada seguinte. A cópia fica no banco: serve também se o processo for morto."""
    desfazer_pela_metade(caminho_db)
    con = sqlite3.connect(str(caminho_db))
    with con:
        con.execute("BEGIN")
        _esquecer(con)
        for t in A_GUARDAR:
            if _tem(con, t):
                con.execute(f"CREATE TABLE antes_{t} AS SELECT * FROM {t}")
        con.execute("CREATE TABLE antes_pronto (x)")     # por último: sem ela, a cópia não está inteira
    con.close()
    try:
        yield
    except BaseException:
        gc.collect()                # conexão que a etapa interrompida deixou aberta
        desfazer_pela_metade(caminho_db)
        print("  a etapa dos artigos parou no meio: o banco voltou aos artigos de antes dela", flush=True)
        raise
    con = sqlite3.connect(str(caminho_db))
    with con:
        con.execute("BEGIN")
        _esquecer(con)
    con.close()


def construir(caminho_db, com_copia=True):
    """Refaz `questao_artigo` a partir das tabelas das etapas 1 e 2 (`com_copia`: e das cópias da lei, ver enrich/copia.py). Devolve a contagem por fonte e status."""
    from .copia import NAO_DESMENTEM
    con = sqlite3.connect(str(caminho_db))
    con.executescript(ESQUEMA.split("DROP VIEW")[0])     # a tabela antes de garantir a coluna nova
    _garantir_etapas(con)
    con.executescript(ESQUEMA)
    linhas = {}

    def guardar(q, norma, artigo, fonte, status, conf):
        chave = (q, norma, str(artigo))
        atual = linhas.get(chave)
        if atual is None or (PESO_STATUS[status], conf or 0) > (PESO_STATUS[atual[1]], atual[2] or 0):
            linhas[chave] = (fonte, status, conf, 0)

    citados = {}
    funcoes = {(q, s): f for q, s, f in con.execute("SELECT questao_id, seq, funcao FROM questao_dispositivo_funcao")}
    for q, seq, norma, artigo, papel, status, conf in con.execute(
            """SELECT questao_id, seq, norma_id, artigo, papel, status, confianca FROM questao_dispositivo
               WHERE artigo IS NOT NULL AND norma_id IS NOT NULL"""):
        citados.setdefault(q, []).append((norma, artigo, papel, status, conf, funcoes.get((q, seq), "cobrado")))
    do_texto = {q: (n, a, c or 0) for q, n, a, c in con.execute(
        "SELECT questao_id, norma_id, artigo, certeza FROM questao_artigo_inferido WHERE rank = 0 AND certeza IS NOT NULL")} if com_copia else {}
    apoiados = set(con.execute("SELECT questao_id, norma_id, artigo FROM questao_artigo_apoio")) if com_copia else set()
    copias = con.execute("SELECT questao_id, norma_id, artigo, de, parte FROM questao_artigo_copia").fetchall() if com_copia else []
    copiadas = {x[:3] for x in copias}

    def outro_metodo(q, norma, artigo):
        """Quem não olha a citação chega ao mesmo artigo?"""
        n, a, certeza = do_texto.get(q, (None, None, 0))
        return (n, a) == (norma, artigo) and certeza >= CERTEZA_COM_CITACAO or (q, norma, artigo) in copiadas
    # citado só como contexto do caso ou artigo de uma faixa (enrich/interpretacao.py): fica como sugestão, e a
    # questão passa pelas inferências como se não citasse artigo
    cobrados = set()
    for q, lista in citados.items():
        principais = [x for x in lista if x[2] != "distrator"]
        for norma, artigo, papel, status, conf, f in principais or lista:
            if not principais:
                guardar(q, norma, artigo, "citado_distrator", "revisar", conf)
            elif f == "cobrado" or f == "contexto" and (q, norma, artigo) in apoiados and do_texto.get(q, ())[:2] == (norma, artigo):
                if status != "ok" and outro_metodo(q, norma, artigo):
                    status = "ok"       # "o art. 38", sem dizer de que lei: a lei era palpite, e o texto dela confirma
                guardar(q, norma, artigo, "citado", status, conf)
                if status == "ok":      # a citação que ficou em dúvida não impede as inferências
                    cobrados.add(q)
            else:
                guardar(q, norma, artigo, f"citado_{f}", "revisar", conf)
    contexto = defaultdict(set)
    for (q, norma, artigo), v in linhas.items():
        if v[0] in ("citado_contexto", "citado_faixa"):
            contexto[q].add((norma, artigo))
    copiados = defaultdict(dict)
    for q, norma, artigo, de, parte in copias:
        if q not in cobrados and (norma, artigo) not in contexto.get(q, ()):
            copiados[q][(norma, artigo)] = de
            guardar(q, norma, artigo, "inferido_copia", "ok", parte)
    for q, norma, artigo, metodo, status, score, certeza in con.execute(
            """SELECT questao_id, norma_id, artigo, metodo, status, score, certeza FROM questao_artigo_inferido
               WHERE rank = 0"""):
        if q not in cobrados:
            if metodo == "rerank" and status != "ok" and (certeza or 0) >= CERTEZA_COM_APOIO and (q, norma, artigo) in apoiados:
                metodo, status = "apoio", "ok"
            if (norma, artigo) in contexto.get(q, ()):
                status = "revisar"      # a transcrição achou o artigo que o caso só cita (ele está no enunciado)
            if (norma, artigo) in copiados.get(q, ()):
                continue
            if set(copiados.get(q, {}).values()) - NAO_DESMENTEM:
                status = "revisar"      # a resposta copia outro artigo: é o dela que se cobra. (Com itens ou pergunta pela incorreta, cada um pode cobrar o seu.)
            guardar(q, norma, artigo, f"inferido_{metodo}", status, score)
    # quem não cita lei: o reordenador procurou nas leis prováveis e nenhum artigo passou do corte. Se o que ele achou é também o dispositivo
    # mais parecido com o que a questão afirma, entre todas as leis, vale a mesma regra dos dois métodos
    if apoiados:
        com_ok = {k[0] for k, v in linhas.items() if v[1] == "ok"}
        for q, norma, artigo, certeza in con.execute(
                """SELECT c.questao_id, c.norma_id, c.artigo, c.certeza FROM questao_norma_candidata c
                   JOIN questao_artigo_apoio a ON a.questao_id = c.questao_id AND a.norma_id = c.norma_id AND a.artigo = c.artigo
                   WHERE c.nota >= ? AND c.certeza >= ? ORDER BY c.questao_id, c.nota""", (NOTA_COM_APOIO, CERTEZA_COM_APOIO)):
            if q not in com_ok and q not in cobrados and (norma, artigo) not in contexto.get(q, ()):
                guardar(q, norma, artigo, "inferido_apoio", "ok", certeza)
    # questão parecida já rotulada (enrich/vizinhos.py): entra só quando é `ok` (medido) e a questão não tem outro
    # artigo `ok`; aí substitui as sugestões `revisar` dela (o BM25 em 1º, que é só um palpite)
    vizinhos_ok = {q: (norma, artigo, sim) for q, norma, artigo, sim in con.execute(
        "SELECT questao_id, norma_id, artigo, similaridade FROM questao_artigo_vizinho WHERE status = 'ok'")
        if q not in cobrados and (norma, artigo) not in contexto.get(q, ())}
    com_ok = {k[0] for k, v in linhas.items() if v[1] == "ok"}
    linhas = {k: v for k, v in linhas.items() if k[0] not in vizinhos_ok or k[0] in com_ok}
    for q, (norma, artigo, sim) in vizinhos_ok.items():
        if q not in com_ok:
            guardar(q, norma, artigo, "inferido_vizinho", "ok", sim)
    em_duvida = duvidas(con, linhas, apoiados, do_texto)
    for chave in em_duvida:
        linhas[chave] = (linhas[chave][0], "revisar", *linhas[chave][2:])
    aplicar_revisoes(con, linhas)           # o que você decidiu na revisão vale sobre a conferência
    leis = mapa_de_leis(con, linhas)
    with con:
        con.execute("DELETE FROM questao_artigo")
        con.executemany("INSERT INTO questao_artigo (questao_id, norma_id, artigo, fonte, status, confianca, revisado) "
                        "VALUES (?,?,?,?,?,?,?)", [(*k, *v) for k, v in linhas.items()])
        con.execute("DELETE FROM questao_artigo_duvida")
        con.executemany("INSERT INTO questao_artigo_duvida VALUES (?,?,?,?,?)",
                        [(*k, linhas[k][0], m) for k, m in em_duvida.items() if k in linhas])
        con.execute("DELETE FROM questao_lei")
        con.executemany("INSERT INTO questao_lei VALUES (?,?,?,?)", [(*k, *v) for k, v in leis.items()])
    contagem = {f"{f}:{s}": n for f, s, n in con.execute(
        "SELECT fonte, status, COUNT(*) FROM questao_artigo GROUP BY 1, 2 ORDER BY 1, 2")}
    con.close()
    return contagem


def mapa_de_leis(con, linhas):
    """Lei de cada questão, mesmo sem artigo: citada (no enunciado, apoio ou alternativa certa = ok), a lei de um
    artigo do mapa e a lei provável das questões que não citam lei (enrich/lei_provavel.py, só a `ok` medida).
    Sem isso o ranking por lei só contava questões com artigo, uma pequena parte das que cobram a lei."""
    leis = {}

    def por(q, n, fonte, status):
        atual = leis.get((q, n))
        if atual is None or PESO_STATUS[status] > PESO_STATUS[atual[1]]:
            leis[(q, n)] = (fonte, status)

    so_contexto = {tuple(r) for r in con.execute("SELECT questao_id, norma_id FROM questao_norma_contexto")}
    for q, n, papel in con.execute("SELECT questao_id, norma_id, papel FROM questao_norma_papel"):
        if (q, n) in so_contexto:       # "roubo (art. 157 do CP)" numa questão de processo penal
            por(q, n, "citada_contexto", "revisar")
        else:
            por(q, n, "citada", "ok" if papel in PAPEIS_OK else "revisar")
    for (q, n, _a), v in linhas.items():
        por(q, n, "artigo", v[1])
    com_lei_ok = {k[0] for k, v in leis.items() if v[1] == "ok"}
    for q, n in con.execute("SELECT questao_id, norma_id FROM questao_norma_inferida WHERE status = 'ok'"):
        if q not in com_lei_ok:
            por(q, n, "inferida", "ok")
    sem_artigo = {r[0] for r in con.execute("SELECT questao_id FROM questao_artigo_revisao WHERE decisao='sem_artigo'")}
    return {k: v for k, v in leis.items() if k[0] not in sem_artigo}


def aplicar_revisoes(con, linhas):
    """Aplica as decisões da página de revisão (tabela questao_artigo_revisao) às linhas do mapa."""
    decisoes = con.execute("SELECT questao_id, norma_id, artigo, decisao FROM questao_artigo_revisao").fetchall()
    sem_artigo = {q for q, _, _, d in decisoes if d == "sem_artigo"}
    for chave in [k for k in linhas if k[0] in sem_artigo]:
        del linhas[chave]
    for q, norma, artigo, decisao in decisoes:
        chave = (q, norma, str(artigo))
        if decisao == "errado":
            linhas.pop(chave, None)
        elif decisao == "certo" and q not in sem_artigo:
            fonte = linhas[chave][0] if chave in linhas else "revisado"
            linhas[chave] = (fonte, "ok", 1.0, 1)


def ranking(caminho_db, por="artigo", banca=None, anos=None, cargo=None, disciplina=None, norma=None,
            incluir_revisar=False, incluir_removidas=False, top=30):
    """Linhas do mapa, da mais cobrada para a menos. `por`: 'artigo' (norma + artigo) ou 'norma'."""
    con = sqlite3.connect(str(caminho_db))
    con.row_factory = sqlite3.Row
    if con.execute("SELECT COUNT(*) FROM sqlite_master WHERE name IN ('v_mapa_artigos', 'v_mapa_leis')").fetchone()[0] < 2:
        con.close()
        construir(caminho_db)
        con = sqlite3.connect(str(caminho_db))
        con.row_factory = sqlite3.Row
    onde, args = [], []
    if not incluir_revisar:
        onde.append("status = 'ok'")
    if not incluir_removidas:
        onde.append("removida IS NULL")
    for coluna, valor in (("banca_id", banca), ("norma_id", norma)):
        if valor:
            onde.append(f"{coluna} = ?")
            args.append(valor)
    for coluna, valor in (("cargo", cargo), ("disciplina", disciplina)):
        if valor:
            onde.append(f"{coluna} LIKE ?")
            args.append(f"%{valor}%")
    if anos:
        onde.append(f"ano IN ({','.join('?' * len(anos))})")
        args += list(anos)
    grupo = "norma_id, norma_nome" + (", artigo" if por == "artigo" else "")
    visao = "v_mapa_artigos" if por == "artigo" else "v_mapa_leis"    # por lei: conta também quem não tem artigo
    sql = f"""SELECT {grupo}, COUNT(DISTINCT questao_id) AS questoes, COUNT(DISTINCT concurso_id) AS concursos,
                     COUNT(DISTINCT cargo) AS cargos, MIN(ano) AS de, MAX(ano) AS ate,
                     SUM(DISTINCT CASE WHEN status = 'ok' THEN 0 ELSE 1 END) AS tem_revisar
              FROM {visao} {'WHERE ' + ' AND '.join(onde) if onde else ''}
              GROUP BY {grupo} ORDER BY questoes DESC, concursos DESC, norma_id LIMIT ?"""
    linhas = [dict(r) for r in con.execute(sql, (*args, top))]
    con.close()
    return linhas


def gravar_csv(linhas, destino):
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with open(destino, "w", encoding="utf-8-sig", newline="") as f:     # -sig: o Excel abre com acento
        if linhas:
            w = csv.DictWriter(f, fieldnames=list(linhas[0]), delimiter=";")
            w.writeheader()
            w.writerows(linhas)
    return destino
