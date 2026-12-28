"""SQLite: esquema, importação idempotente de cadernos, dedupe por hash e export JSONL."""
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from . import dedupe
from .instituicao import ano_da_capa, nivel_da_capa
from .models import Caderno, Concurso, GabaritoItem, QuestaoLida, Relatorio, alternativas_validas, letra_posicional
from .pdf import ligaduras_perdidas
from .normalize import glifos_perdidos, hash_questao, limpar, normalizar
from .simbolos import residuos

VERSAO_ESQUEMA = 3

ESQUEMA = """
CREATE TABLE banca (id TEXT PRIMARY KEY, nome TEXT NOT NULL);

CREATE TABLE concurso (
  id TEXT PRIMARY KEY,
  banca_id TEXT NOT NULL REFERENCES banca(id),
  slug TEXT NOT NULL, nome TEXT NOT NULL, orgao TEXT, esfera TEXT, ano INTEGER,
  url_pagina TEXT NOT NULL, url_edital TEXT,
  UNIQUE (banca_id, slug)
);

CREATE TABLE cargo (
  id INTEGER PRIMARY KEY,
  concurso_id TEXT NOT NULL REFERENCES concurso(id),
  nome TEXT NOT NULL, nome_norm TEXT NOT NULL, nivel TEXT, area TEXT,
  nome_oficial TEXT,                -- como a banca escreve no gabarito (o `nome` pode ser slug do arquivo)
  UNIQUE (concurso_id, nome_norm)
);

CREATE TABLE disciplina (
  id TEXT PRIMARY KEY, nome TEXT NOT NULL, grupo TEXT, juridica INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE caderno (
  id INTEGER PRIMARY KEY,
  concurso_id TEXT NOT NULL REFERENCES concurso(id),
  cargo_id INTEGER NOT NULL REFERENCES cargo(id),
  fase TEXT NOT NULL, tipo TEXT, data_aplicacao TEXT, n_questoes_esperado INTEGER,
  url_prova TEXT NOT NULL, url_gabarito TEXT, gabarito_situacao TEXT,
  pdf_sha256 TEXT NOT NULL, coletado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  extrator_versao TEXT NOT NULL,
  qa_status TEXT NOT NULL DEFAULT 'ok', qa_alertas TEXT NOT NULL DEFAULT '[]',
  gabarito_secao TEXT, gabarito_nota REAL,
  gabarito_vinculo TEXT,            -- alta | media | baixa (seção do gabarito x cargo); NULL = sem gabarito
  capa TEXT                         -- topo da capa da prova, que traz o cargo
);
CREATE UNIQUE INDEX ux_caderno ON caderno (concurso_id, cargo_id, fase, COALESCE(tipo, ''));

CREATE TABLE questao (
  id TEXT PRIMARY KEY,
  enunciado TEXT NOT NULL, texto_apoio TEXT,
  alt_correta_texto TEXT, alt_correta_ordem INTEGER,
  disciplina_id TEXT REFERENCES disciplina(id), disciplina_raw TEXT, juridica INTEGER,
  texto_norm TEXT,                  -- para achar quase-duplicatas
  qa_status TEXT NOT NULL DEFAULT 'ok',
  qa_motivo TEXT NOT NULL DEFAULT ''  -- 'alternativas', 'gabarito' (separados por vírgula)
);

CREATE TABLE questao_alias (        -- todo hash já visto -> a questão que o representa
  hash TEXT PRIMARY KEY,
  questao_id TEXT NOT NULL REFERENCES questao(id)
);

CREATE TABLE alternativa (
  questao_id TEXT NOT NULL REFERENCES questao(id),
  ordem INTEGER NOT NULL, texto TEXT NOT NULL,
  PRIMARY KEY (questao_id, ordem)
);

CREATE TABLE aplicacao (
  caderno_id INTEGER NOT NULL REFERENCES caderno(id) ON DELETE CASCADE,
  numero INTEGER NOT NULL,
  questao_id TEXT NOT NULL REFERENCES questao(id),
  letra TEXT,
  gabarito_status TEXT NOT NULL,
  letra_preliminar TEXT,
  letras_json TEXT NOT NULL,   -- ordem canônica de cada letra do caderno: [2,0,1,3]
  PRIMARY KEY (caderno_id, numero)
);
CREATE INDEX ix_aplicacao_questao ON aplicacao (questao_id);

CREATE TABLE imagem (
  questao_id TEXT NOT NULL REFERENCES questao(id), arquivo TEXT NOT NULL,
  PRIMARY KEY (questao_id, arquivo)
);

CREATE TABLE norma (id TEXT PRIMARY KEY, nome TEXT, sigla TEXT, url_texto TEXT);

CREATE TABLE questao_norma (
  questao_id TEXT NOT NULL REFERENCES questao(id),
  norma_id TEXT NOT NULL REFERENCES norma(id),
  artigos TEXT, origem TEXT, confianca REAL,
  PRIMARY KEY (questao_id, norma_id)
);
"""


ESQUEMA_REMOVIDAS = """
CREATE TABLE IF NOT EXISTS questao_removida (
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  motivo TEXT NOT NULL DEFAULT '', removida_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS conferencia (          -- conferência humana (provas/conferencia.py)
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  estado TEXT NOT NULL, tipo TEXT NOT NULL DEFAULT '', nota TEXT NOT NULL DEFAULT '',
  conferida_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS coleta_cargo (         -- como terminou a última tentativa de cada cargo (ver busca.faltam_cargos)
  concurso_id TEXT NOT NULL, cargo TEXT NOT NULL, fase TEXT NOT NULL,
  situacao TEXT NOT NULL,                         -- ok | temporaria (tentar de novo) | arquivo (o arquivo da web não respondeu) | definitiva (404, PDF inválido)
  PRIMARY KEY (concurso_id, cargo, fase)
);
CREATE TABLE IF NOT EXISTS coleta_vista (         -- como a página do concurso estava na última coleta (ver busca.py)
  concurso_id TEXT PRIMARY KEY, pedido TEXT NOT NULL, assinatura TEXT NOT NULL,
  situacao TEXT NOT NULL,                         -- completo | parado | esperando | fora
  em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""
# remoções que o sistema refaz sozinho (exclusoes.PREFIXO, areas.MOTIVO, limpeza.MOTIVO_AUTO): não são decisão sobre a questão
MOTIVOS_AUTOMATICOS = ("disciplina: ", "fora das áreas de interesse", "automática: ")
MESMA_NO_LUGAR, MESMA_EM_OUTRO = 0.6, 0.9      # fração das palavras em comum (`_herdar_decisao`)
LIMITE_ALTERNATIVA = 1500     # alternativa maior que isso quase sempre é vazamento de leitura


_JUSTIFICATIVA = re.compile(r"\bJUSTIFICATIVAS?\s*(?::|[A-E]\s*[-–])")


# comentário da banca que entrou no enunciado, e a marca com que ela fecha o comentário antes do comando seguinte
_JUSTIFICATIVA_NO_ENUNCIADO = re.compile(r"\s*\bJ?USTIFICATIVA\s*[-–:]\s*(?i:certo|errado|correto|incorreto|anulad[oa])\b.*", re.S)
_ATE_O_FIM_DA_JUSTIFICATIVA = re.compile(r"^.*<FimJust>\s*", re.S)


# o que sobra depois da limpeza e ainda acusa leitura ruim (as mesmas de diagnostico.VIGIAS): não se sabe onde cortar, então vai para revisão
_COMENTARIO_QUE_SOBROU = re.compile(r"USTIFICATIVA [-–]")
_TITULO_QUE_SOBROU = re.compile(r"[.;] (?:Bloco [IVX]|CONHECIMENTOS |MÓDULO [IVX]|PROVA )")
_MEIO_DE_FRASE = re.compile(r"[a-zà-ú]")


def sem_comentario_da_banca(enunciado, apoio):
    """(enunciado, apoio) sem a justificativa ("...tema. JUSTIFICATIVA - Certo. Tanto a CF...") nem o que vem até "<FimJust>"."""
    limpo = _JUSTIFICATIVA_NO_ENUNCIADO.sub("", enunciado or "")
    return (limpo if len(limpo) >= 15 else enunciado), _ATE_O_FIM_DA_JUSTIFICATIVA.sub("", apoio or "") or None


# "...conformidade. JUSTIFICATIVAS A - Errado...": a banca comenta as cinco depois da última linha de uma delas. O que vem antes é a alternativa
_JUSTIFICATIVA_NA_ALTERNATIVA = re.compile(r"\s+J?USTIFICATIVAS?\s*(?::|[A-E]\s*[-–]\s|QUEST[ÃA]O\s+ANULADA|$).*", re.S)
# título da próxima parte da prova colado na última alternativa
_TITULO_NO_FIM = re.compile(r"(?<=[.;!?)\d])\s+(?:(?:Bloco|M[ÓO]DULO)\s+[IVX]+\s*[:\-–]?\s*(?:Direito|Conhecimentos|CONHECIMENTOS|Noções|Língua)\b"
                            r"|(?:CONHECIMENTOS|MÓDULO|PROVA)(?:\s+(?:[A-ZÀ-Ú]{3,}|D[AEO]S?|[AOE]S?|[IVX]+))+(?=\s*[–:-]|\s*$)"
                            r"|(?:CONHECIMENTOS|Conhecimentos)\s+(?:ESPEC[ÍI]FICOS|Espec[íi]ficos|ESPECIALIZADOS|B[ÁA]SICOS|B[áa]sicos|GERAIS|Gerais)\b)[^.;?!]{0,200}$")


# "seu ex- marido", "equipara- se": a palavra foi quebrada no fim da linha do PDF ("pré- e pós-operatório" é assim mesmo)
_HIFEN_SOLTO = re.compile(r"\b((?:[Ee]x|[Pp]ós|[Pp]ré|[Vv]ice|[Aa]nti)-) (?=(?!(?:e|ou)\b)[a-zà-ú])|(?<=[a-zà-ú]{2})(-) (?=(?:se|lhes?|l[oa]s?|me|nos)\b)")


def sem_hifen_solto(texto):
    return _HIFEN_SOLTO.sub(lambda m: m[1] or m[2], texto) if texto and "- " in texto else texto


def alternativas_limpas(textos):
    """As alternativas sem a justificativa da banca e sem o título da parte seguinte da prova (em prova de duas colunas ele cola em
    qualquer uma, não só na última)."""
    def limpa(t):
        for _ in range(3):              # uma limpeza pode descobrir a outra: "R$ 130.000. JUSTIFICATIVAS CONHECIMENTOS ESPECÍFICOS"
            nova = _TITULO_NO_FIM.sub("", _JUSTIFICATIVA_NA_ALTERNATIVA.sub("", t)) or t
            if nova == t:
                break
            t = nova
        return t
    return [limpa(sem_hifen_solto(t)) if t else t for t in textos]


def alternativa_engoliu_texto(alternativas):
    """Uma alternativa muito maior que as outras: o texto-base ou o rascunho seguinte entrou nela (5 de 5 lidas em 2026-12-27)."""
    tam = sorted(len(t or "") for t in alternativas)
    return len(tam) > 2 and tam[-1] > 400 and tam[-1] > 6 * sum(tam[:-1]) / (len(tam) - 1)


def resposta_vazada(alternativas):
    """A justificativa da banca ("JUSTIFICATIVAS A - Errado…") entrou no texto de uma alternativa e entrega a resposta."""
    return any(_JUSTIFICATIVA.search(t or "") for t in alternativas)


class Banco:
    def __init__(self, caminho):
        self.con = sqlite3.connect(str(caminho))
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        versao = self.con.execute("PRAGMA user_version").fetchone()[0]
        if versao == 0:
            self.con.executescript(ESQUEMA)
            self.con.execute(f"PRAGMA user_version = {VERSAO_ESQUEMA}")
            self.con.commit()
        elif versao in (1, 2):
            if versao == 1:
                self._migrar_1_para_2()
            self._migrar_2_para_3()
        elif versao != VERSAO_ESQUEMA:
            raise RuntimeError(f"Esquema v{versao} incompatível (esperado v{VERSAO_ESQUEMA}).")
        from .. import correcao                 # tabelas que não dependem da versão do esquema
        correcao.garantir_tabela(self.con)
        self.con.executescript(ESQUEMA_REMOVIDAS)
        colunas = {r[1] for r in self.con.execute("PRAGMA table_info(caderno)")}
        # sem ele, apagar uma questão percorre a tabela inteira de leituras já vistas
        self.con.execute("CREATE INDEX IF NOT EXISTS ix_alias_questao ON questao_alias (questao_id)")
        for coluna in ("gabarito_urls TEXT", "gabarito_origem TEXT"):     # opcionais: a versão do esquema não muda
            if coluna.split()[0] not in colunas:
                self.con.execute(f"ALTER TABLE caderno ADD COLUMN {coluna}")

    def _migrar_1_para_2(self):
        c = self.con
        c.execute("ALTER TABLE questao ADD COLUMN alt_correta_ordem INTEGER")
        c.execute("ALTER TABLE questao ADD COLUMN texto_norm TEXT")
        c.execute("ALTER TABLE questao ADD COLUMN qa_motivo TEXT NOT NULL DEFAULT ''")
        c.execute("CREATE TABLE questao_alias (hash TEXT PRIMARY KEY, "
                  "questao_id TEXT NOT NULL REFERENCES questao(id))")
        for q in c.execute("SELECT * FROM questao").fetchall():
            alts = [r["texto"] for r in c.execute(
                "SELECT texto FROM alternativa WHERE questao_id=? ORDER BY ordem", (q["id"],))]
            ordem = None
            if q["alt_correta_texto"]:
                ordem = next((i for i, t in enumerate(alts)
                              if normalizar(t) == normalizar(q["alt_correta_texto"])), None)
            c.execute("UPDATE questao SET texto_norm=?, alt_correta_ordem=?, qa_motivo=? WHERE id=?",
                      (dedupe.texto_norm(q["enunciado"], q["texto_apoio"], alts), ordem,
                       "legado" if q["qa_status"] != "ok" else "", q["id"]))
            c.execute("INSERT OR IGNORE INTO questao_alias VALUES (?,?)", (q["id"], q["id"]))
        c.execute("PRAGMA user_version = 2")
        c.commit()

    def _migrar_2_para_3(self):
        """Vínculo do gabarito (qual seção, nota, confiança), capa e nome oficial do cargo."""
        c = self.con
        for tabela, coluna in (("caderno", "gabarito_secao TEXT"), ("caderno", "gabarito_nota REAL"),
                               ("caderno", "gabarito_vinculo TEXT"), ("caderno", "capa TEXT"),
                               ("cargo", "nome_oficial TEXT")):
            if coluna.split()[0] not in {r[1] for r in c.execute(f"PRAGMA table_info({tabela})")}:
                c.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna}")
        c.execute("PRAGMA user_version = 3")
        c.commit()

    def fechar(self):
        self.con.close()

    # ---------------------------------------------------------- cadastros ---
    def upsert_banca(self, banca_id, nome):
        self.con.execute(
            "INSERT INTO banca VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET nome = excluded.nome",
            (banca_id, nome))
        self.con.commit()

    def upsert_concurso(self, c: Concurso):
        self.con.execute(
            """INSERT INTO concurso (id, banca_id, slug, nome, orgao, esfera, ano, url_pagina, url_edital)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET nome=excluded.nome,
                 orgao=COALESCE(excluded.orgao, orgao), esfera=COALESCE(excluded.esfera, esfera),
                 ano=COALESCE(excluded.ano, ano), url_pagina=excluded.url_pagina,
                 url_edital=excluded.url_edital""",
            (c.id, c.banca_id, c.slug, c.nome, c.orgao, c.esfera, c.ano, c.url_pagina, c.url_edital))
        self.con.commit()

    def _cargo(self, concurso_id, nome, nivel, nome_oficial=None):
        norm = normalizar(nome)
        self.con.execute(
            """INSERT INTO cargo (concurso_id, nome, nome_norm, nivel, nome_oficial) VALUES (?,?,?,?,?)
               ON CONFLICT(concurso_id, nome_norm) DO UPDATE SET
                 nivel = COALESCE(excluded.nivel, cargo.nivel),
                 nome_oficial = COALESCE(excluded.nome_oficial, cargo.nome_oficial)""",
            (concurso_id, nome, norm, nivel, nome_oficial))
        return self.con.execute(
            "SELECT id FROM cargo WHERE concurso_id=? AND nome_norm=?", (concurso_id, norm)
        ).fetchone()[0]

    def completar_metadados(self, concurso_id=None):
        """Preenche o que falta, SÓ com o que a capa das provas diz: `concurso.ano` ('Concurso Público 2016', se todas as
        capas concordam) e `cargo.nivel` ('Nível Superior'). Nunca sobrescreve um valor existente. Devolve
        (concursos com ano novo, cargos com nível novo)."""
        filtro, args = ("AND k.id=?", (concurso_id,)) if concurso_id else ("", ())
        anos = niveis = 0
        capas = defaultdict(list)
        for r in self.con.execute(f"""SELECT k.id, c.capa FROM concurso k JOIN caderno c ON c.concurso_id=k.id
                                      WHERE k.ano IS NULL AND c.capa IS NOT NULL {filtro}""", args):
            capas[r[0]].append(r[1])
        for cid, lista in capas.items():
            ano = ano_da_capa(lista)
            if ano:
                self.con.execute("UPDATE concurso SET ano=? WHERE id=? AND ano IS NULL", (ano, cid))
                anos += 1
        capas = defaultdict(list)
        for r in self.con.execute(f"""SELECT c.cargo_id, c.capa FROM caderno c JOIN cargo g ON g.id=c.cargo_id
                                      JOIN concurso k ON k.id=c.concurso_id
                                      WHERE g.nivel IS NULL AND c.capa IS NOT NULL {filtro}""", args):
            capas[r[0]].append(r[1])
        for gid, lista in capas.items():
            nivel = nivel_da_capa(lista)
            if nivel:
                self.con.execute("UPDATE cargo SET nivel=? WHERE id=? AND nivel IS NULL", (nivel, gid))
                niveis += 1
        self.con.commit()
        return anos, niveis

    # --------------------------------------------------------- importação ---
    def importar_caderno(self, caderno: Caderno, questoes: list[QuestaoLida],
                         gabarito: dict[int, GabaritoItem], alertas_extra=()) -> Relatorio:
        """Grava o caderno e suas questões numa transação. Idempotente: reimportar o
        mesmo (concurso, cargo, fase, tipo) substitui as aplicações anteriores."""
        try:
            with self.con:
                return self._importar(caderno, questoes, gabarito, alertas_extra)
        except Exception:
            self.con.rollback()
            raise

    def _importar(self, cad, questoes, gabarito, alertas_extra=()):
        cargo_id = self._cargo(cad.concurso_id, cad.cargo, cad.nivel, cad.cargo_oficial)
        data = cad.data_aplicacao.isoformat() if cad.data_aplicacao else None
        achado = self.con.execute(
            "SELECT id FROM caderno WHERE concurso_id=? AND cargo_id=? AND fase=? AND COALESCE(tipo,'')=?",
            (cad.concurso_id, cargo_id, cad.fase, cad.tipo or "")).fetchone()
        valores = (data, cad.n_questoes_esperado, cad.url_prova, cad.url_gabarito,
                   cad.gabarito_situacao, cad.pdf_sha256, cad.extrator_versao, cad.gabarito_secao,
                   cad.gabarito_nota, cad.gabarito_vinculo, (cad.capa or "")[:1500] or None)
        decididas = self._decididas(cad.concurso_id)      # antes de apagar as aplicações antigas
        antes = {}
        if achado:
            caderno_id = achado[0]
            antes = self._provado(caderno_id)
            self.con.execute(
                """UPDATE caderno SET data_aplicacao=?, n_questoes_esperado=?, url_prova=?,
                   url_gabarito=?, gabarito_situacao=?, pdf_sha256=?, extrator_versao=?,
                   gabarito_secao=?, gabarito_nota=?, gabarito_vinculo=?, capa=?,
                   coletado_em=CURRENT_TIMESTAMP WHERE id=?""", (*valores, caderno_id))
            antigas = [r[0] for r in self.con.execute(
                "SELECT DISTINCT questao_id FROM aplicacao WHERE caderno_id=?", (caderno_id,))]
            # Questão que você corrigiu à mão manda sobre a nova leitura: a linha antiga (resposta e
            # mapeamento de letras inclusos) é mantida como está e a leitura daquele número é ignorada.
            protegidas = {r["numero"]: tuple(r) for r in self.con.execute(
                """SELECT a.numero, a.questao_id, a.letra, a.gabarito_status, a.letra_preliminar, a.letras_json
                   FROM aplicacao a JOIN questao_corrigida c ON c.questao_id = a.questao_id
                   WHERE a.caderno_id=?""", (caderno_id,))}
            self.con.execute("DELETE FROM aplicacao WHERE caderno_id=?", (caderno_id,))
            # Questão que só este caderno usava: o gabarito e o QA guardados vieram de uma leitura
            # anterior (talvez errada) e seriam tratados como verdade pela nova ("diverge de outro
            # caderno"). Zera para recalcular; a linha fica, para manter remoções e classificação.
            for qid in antigas:
                if self.con.execute("SELECT 1 FROM questao_corrigida WHERE questao_id=?", (qid,)).fetchone():
                    continue
                if not self.con.execute("SELECT 1 FROM aplicacao WHERE questao_id=?", (qid,)).fetchone():
                    self.con.execute("""UPDATE questao SET alt_correta_ordem=NULL, alt_correta_texto=NULL,
                                        qa_status='ok', qa_motivo='' WHERE id=?""", (qid,))
        else:
            protegidas = {}
            caderno_id = self.con.execute(
                """INSERT INTO caderno (concurso_id, cargo_id, fase, tipo, data_aplicacao,
                   n_questoes_esperado, url_prova, url_gabarito, gabarito_situacao,
                   pdf_sha256, extrator_versao, gabarito_secao, gabarito_nota, gabarito_vinculo, capa)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (cad.concurso_id, cargo_id, cad.fase, cad.tipo, *valores)).lastrowid

        self.con.execute("UPDATE caderno SET gabarito_urls=?, gabarito_origem=? WHERE id=?",
                         (json.dumps(cad.gabarito_urls or [u for u in (cad.url_gabarito,) if u]),
                          cad.gabarito_origem, caderno_id))
        rel = Relatorio(caderno_id=caderno_id, lidas=len(questoes))
        alerta = rel.alertas.append
        for a in alertas_extra:
            alerta(a)
        numeros = [q.numero for q in questoes]
        # sequencial a partir do primeiro: o caderno de específicos da Cebraspe começa no item 51 (continua o de
        # conhecimentos básicos); buraco ou repetição no meio é que indica leitura errada
        if numeros and numeros != list(range(numeros[0], numeros[0] + len(numeros))):
            alerta("numeração não é sequencial")
        elif numeros and numeros[0] != 1 and not cad.concurso_id.startswith("cebraspe:"):
            alerta("numeração não começa em 1 (questões iniciais perdidas na leitura?)")
        if cad.n_questoes_esperado and len(questoes) != cad.n_questoes_esperado:
            alerta(f"esperado {cad.n_questoes_esperado} questões, lidas {len(questoes)}")
        if not questoes:
            alerta("nenhuma questão lida")

        # quase todas com 5 alternativas e uma com 4: uma sumiu na leitura, e as letras seguintes andaram
        tamanhos = Counter(len(q.alternativas) for q in questoes)
        usual, vezes = tamanhos.most_common(1)[0] if tamanhos else (0, 0)
        usual = usual if vezes >= 10 and vezes >= 0.9 * len(questoes) else None

        candidatas = self._candidatas(cad.concurso_id, caderno_id)
        vistos, anterior_vazia = {}, False
        for q in questoes:
            if q.numero in protegidas:              # corrigida à mão: a linha antiga vale, a leitura nova não
                self.con.execute("INSERT INTO aplicacao VALUES (?,?,?,?,?,?,?)",
                                 (caderno_id, *protegidas[q.numero]))
                rel.reaproveitadas += 1
                continue
            alts = {k.upper(): limpar(v) for k, v in q.alternativas.items()}
            enunciado, apoio = limpar(q.enunciado), limpar(q.texto_apoio) or None
            rotulo = f"questão {q.numero}"
            motivos = set()
            perdidos = glifos_perdidos(q.enunciado, q.texto_apoio, *q.alternativas.values())
            residuo = residuos(" ".join([enunciado, apoio or "", *alts.values()]))
            if perdidos or residuo:
                motivos.add("simbolos")       # fórmula/símbolo que a leitura não conseguiu: o texto está incompleto
                rel.avisos.append(f"{rotulo}: {perdidos + len(residuo)} símbolo(s) não lido(s) (fórmula?)")
            if usual and alternativas_validas(alts) and len(alts) != usual:
                motivos.add("alternativas")
                rel.avisos.append(f"{rotulo}: {len(alts)} alternativas num caderno de {usual} (uma se perdeu na leitura?)")
            if ligaduras_perdidas(" ".join([enunciado, apoio or "", *alts.values()])):
                motivos.add("simbolos")
                rel.avisos.append(f"{rotulo}: palavra com letras perdidas (ligadura da fonte)")
            if anterior_vazia and q.alternativas:
                motivos.add("enunciado")      # os dois pedaços podem ter trocado de dono
                rel.avisos.append(f"{rotulo}: a questão anterior ficou sem alternativas (texto dela pode estar aqui)")
            anterior_vazia = not q.alternativas and not q.imagens
            if q.misturada:
                motivos.add("alternativas")
                rel.avisos.append(f"{rotulo}: dois jogos de alternativas na mesma questão (duas questões misturadas?)")
            if not enunciado:
                alerta(f"{rotulo}: enunciado vazio")
            elif len(enunciado) < 15 and not q.imagens:
                motivos.add("enunciado")      # só uma questão ruim, não o caderno: sai do export padrão
                rel.avisos.append(f"{rotulo}: enunciado quase vazio ({enunciado!r}): texto perdido na leitura?")
            if alternativas_validas(alts) and q.imagens and not all(alts.values()):
                motivos.add("alternativas")   # as alternativas são figuras: só esta questão não dá para ler
                rel.avisos.append(f"{rotulo}: alternativas em imagem")
            elif not alternativas_validas(alts) or any(not v for v in alts.values()):
                alerta(f"{rotulo}: alternativas inválidas ({sorted(alts)})")
            else:
                # Defeito de conteúdo de UMA questão: ela sai do export padrão (qa 'revisar'), mas o
                # caderno não é rebaixado, senão uma questão ruim esconderia as outras 99.
                # repetida = texto idêntico; normalizar() apaga sinais ("1." e "-1.", "y = 0" e "y ≠ 0")
                if len({v.casefold() for v in alts.values()}) < len(alts):
                    motivos.add("alternativas")
                    rel.avisos.append(f"{rotulo}: alternativas repetidas (símbolos perdidos na leitura?)")
                if max(len(v) for v in alts.values()) > LIMITE_ALTERNATIVA:
                    motivos.add("alternativas")
                    rel.avisos.append(f"{rotulo}: alternativa com mais de {LIMITE_ALTERNATIVA} caracteres "
                                      "(texto da questão seguinte ou rodapé engolido?)")

            h = hash_questao(enunciado, alts, apoio, q.imagens_sha)
            tnorm = dedupe.texto_norm(enunciado, apoio, alts)
            letras = sorted(alts)
            alvo = self.con.execute(
                "SELECT questao_id FROM questao_alias WHERE hash=?", (h,)).fetchone()
            alvo = alvo[0] if alvo else None
            mapa = None          # letra -> ordem canônica da questão guardada
            if alvo is None and not q.imagens_sha:      # figuras só casam por hash exato
                for cand in dedupe.candidatas_ranqueadas(tnorm, candidatas):
                    g = self._carregar(cand)
                    mapa = dedupe.mesma_questao(enunciado, apoio, alts, g["enunciado"], g["apoio"], g["alts"])
                    if mapa:
                        alvo = cand
                        rel.fundidas += 1
                        rel.avisos.append(f"{rotulo} fundida com quase-duplicata {cand}")
                        self.con.execute("INSERT INTO questao_alias VALUES (?,?)", (h, cand))
                        break
            if alvo is None:                             # questão nova
                alvo = h
                rel.novas += 1
                canon = sorted(letras, key=lambda l: normalizar(alts[l]))
                mapa = {l: i for i, l in enumerate(canon)}
                self.con.execute(
                    """INSERT INTO questao (id, enunciado, texto_apoio, disciplina_raw, juridica, texto_norm)
                       VALUES (?,?,?,?,?,?)""",
                    (h, enunciado, apoio, q.disciplina_raw,
                     None if q.juridica is None else int(q.juridica), tnorm))
                self.con.executemany(
                    "INSERT INTO alternativa VALUES (?,?,?)", [(h, i, alts[l]) for l, i in mapa.items()])
                self.con.executemany(
                    "INSERT OR IGNORE INTO imagem VALUES (?,?)", [(h, i) for i in q.imagens])
                self.con.execute("INSERT INTO questao_alias VALUES (?,?)", (h, h))
            else:
                rel.reaproveitadas += 1
                guardadas = self._alternativas(alvo)
                if mapa is None:                         # hash já visto: alinha pelo texto
                    mapa = dedupe.mapear_alternativas(alts, guardadas)
                if mapa is None:
                    alerta(f"{rotulo}: não consegui alinhar as alternativas com a questão {alvo}")
                    mapa = {l: min(i, len(guardadas) - 1) for i, l in enumerate(letras)}
                    motivos.add("alternativas")
                self._melhorar(alvo, enunciado, apoio, alts, mapa, tnorm)
            letras_json = json.dumps([mapa[l] for l in letras])
            if decididas and not self.con.execute("SELECT 1 FROM aplicacao WHERE questao_id=?", (alvo,)).fetchone():
                self._herdar_decisao(alvo, enunciado, alts, (cad.url_prova, q.numero), decididas)

            if h in vistos:
                alerta(f"{rotulo}: conteúdo idêntico à questão {vistos[h]} do mesmo caderno")
            vistos[h] = q.numero

            guardada = self.con.execute(
                "SELECT alt_correta_ordem FROM questao WHERE id=?", (alvo,)).fetchone()
            item = gabarito.get(q.numero)
            letra, status, prelim = None, "ausente", None
            if item is None:
                alerta(f"{rotulo}: sem gabarito")
            else:
                letra, status, prelim = (item.letra or "").upper() or None, item.status, item.letra_preliminar
                if status in ("valido", "alterada"):
                    if letra not in alts:
                        alerta(f"{rotulo}: gabarito '{letra}' não existe nas alternativas")
                        letra, status = None, "ausente"
                        motivos.add("gabarito")
                    elif guardada["alt_correta_ordem"] is not None and guardada["alt_correta_ordem"] != mapa[letra]:
                        if not self._apoiada(alvo, guardada["alt_correta_ordem"],
                                             so_definitivo=cad.gabarito_situacao == "definitivo"):
                            # a resposta guardada veio só de gabarito preliminar e o definitivo (que corrige respostas
                            # após recursos) manda, ou nenhum caderno a sustenta mais (veio de um gabarito de outro
                            # cargo, já trocado). Dois cadernos que discordam no mesmo nível ainda alertam.
                            self.con.execute(
                                """UPDATE questao SET alt_correta_ordem=?, alt_correta_texto=(
                                   SELECT texto FROM alternativa WHERE questao_id=? AND ordem=?) WHERE id=?""",
                                (mapa[letra], alvo, mapa[letra], alvo))
                        else:
                            alerta(f"{rotulo}: gabarito diverge de outro caderno com a mesma questão")
                            motivos.add("gabarito")
                    elif guardada["alt_correta_ordem"] is None:
                        self.con.execute(
                            """UPDATE questao SET alt_correta_ordem=?, alt_correta_texto=(
                               SELECT texto FROM alternativa WHERE questao_id=? AND ordem=?) WHERE id=?""",
                            (mapa[letra], alvo, mapa[letra], alvo))
            atual = self._carregar(alvo)
            if dedupe.defeitos(atual["enunciado"], atual["alts"]):
                motivos.add("alternativas")             # a versão guardada ainda é defeituosa
            self._marcar(alvo, motivos)
            self.con.execute(
                "INSERT INTO aplicacao VALUES (?,?,?,?,?,?,?)",
                (caderno_id, q.numero, alvo, letra_posicional(letra, letras), status,
                 letra_posicional(prelim, letras), letras_json))

        lidos = {q.numero for q in questoes}
        for numero, linha in protegidas.items():    # corrigida num número que a nova leitura não trouxe
            if numero not in lidos:
                self.con.execute("INSERT INTO aplicacao VALUES (?,?,?,?,?,?,?)", (caderno_id, *linha))
        rel.status = "ok" if not rel.alertas else "revisar"
        if not questoes:
            rel.status = "falha"
        self.con.execute("UPDATE caderno SET qa_status=?, qa_alertas=? WHERE id=?",
                         (rel.status, json.dumps(rel.alertas, ensure_ascii=False), caderno_id))
        self._derrubar_selos(antes, self._provado(caderno_id))
        return rel

    def _provado(self, caderno_id):
        """{questão: tudo que o selo de confiança provou sobre ela neste caderno}."""
        saida = {}
        for r in self.con.execute(
                """SELECT a.questao_id, a.numero, a.letra, a.gabarito_status, a.letras_json, q.enunciado, q.alt_correta_ordem,
                          q.alt_correta_texto, k.gabarito_situacao, k.gabarito_urls, k.url_prova
                   FROM aplicacao a JOIN questao q ON q.id = a.questao_id JOIN caderno k ON k.id = a.caderno_id
                   WHERE a.caderno_id = ?""", (caderno_id,)):
            saida.setdefault(r[0], set()).add(tuple(r)[1:])
        return saida

    def _derrubar_selos(self, antes, depois):
        """O selo vale para a resposta que foi provada. Se esta leitura mudou algo, ele sai até o `confianca` rodar de
        novo: coleta interrompida no meio não pode exportar resposta nova com a prova da antiga."""
        if self.con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_confianca'").fetchone():
            mudou = [(q,) for q in antes.keys() | depois.keys() if antes.get(q) != depois.get(q)]
            self.con.executemany("DELETE FROM questao_confianca WHERE questao_id=?", mudou)

    def respostas_conhecidas(self, questoes, url_prova):
        """{número: texto normalizado da alternativa certa} das questões deste caderno que já estão no banco
        com resposta apoiada por gabarito DEFINITIVO de OUTRO caderno (outra prova). Serve de impressão
        digital para escolher o gabarito (pipeline.escolher_gabarito)."""
        saida = {}
        for q in questoes:
            alts = {k.upper(): limpar(v) for k, v in q.alternativas.items()}
            h = hash_questao(limpar(q.enunciado), alts, limpar(q.texto_apoio) or None, q.imagens_sha)
            r = self.con.execute(
                """SELECT x.alt_correta_texto FROM questao_alias a JOIN questao x ON x.id = a.questao_id
                   WHERE a.hash = ? AND x.alt_correta_texto IS NOT NULL AND EXISTS (
                     SELECT 1 FROM aplicacao p JOIN caderno k ON k.id = p.caderno_id
                     WHERE p.questao_id = x.id AND k.url_prova != ? AND k.gabarito_situacao = 'definitivo'
                       AND p.gabarito_status IN ('valido', 'alterada'))""", (h, url_prova)).fetchone()
            if r:
                saida[q.numero] = normalizar(r[0])
        return saida

    # ----------------------------------------------- apoio à fusão / QA ---
    def _apoiada(self, qid, ordem, so_definitivo):
        """Algum outro caderno (com gabarito definitivo, se pedido) marca esta alternativa (ordem canônica) como certa?
        Resposta corrigida à mão conta como apoiada."""
        if self.con.execute("SELECT 1 FROM questao_corrigida WHERE questao_id=?", (qid,)).fetchone():
            return True
        situacao = "AND k.gabarito_situacao='definitivo'" if so_definitivo else ""
        for r in self.con.execute(
                f"""SELECT a.letra, a.letras_json FROM aplicacao a JOIN caderno k ON k.id = a.caderno_id
                   WHERE a.questao_id=? {situacao} AND a.letra IS NOT NULL
                   AND a.gabarito_status IN ('valido','alterada')""", (qid,)):
            ordens = json.loads(r["letras_json"])
            i = ord(r["letra"]) - 65
            if 0 <= i < len(ordens) and ordens[i] == ordem:
                return True
        return False

    def _decididas(self, concurso_id):
        """Questões deste concurso que você removeu ou mandou manter: [(id, motivo ou None, palavras, {(prova, número)})].
        As remoções automáticas (disciplina, áreas, não jurídica) ficam de fora: são refeitas a cada coleta."""
        tem = {r[0] for r in self.con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        mantida = ("EXISTS (SELECT 1 FROM questao_mantida m WHERE m.questao_id = q.id)" if "questao_mantida" in tem else "0")
        saida = {}
        for r in self.con.execute(
                f"""SELECT q.id, r.motivo, q.enunciado, k.url_prova, a.numero, {mantida} AS mantida
                    FROM questao q JOIN aplicacao a ON a.questao_id = q.id JOIN caderno k ON k.id = a.caderno_id
                    LEFT JOIN questao_removida r ON r.questao_id = q.id
                    WHERE k.concurso_id = ? AND (r.questao_id IS NOT NULL OR {mantida})""", (concurso_id,)).fetchall():
            if r["motivo"] is not None and r["motivo"].startswith(MOTIVOS_AUTOMATICOS):
                continue
            d = saida.setdefault(r["id"], (r["id"], r["motivo"], self._palavras(r["enunciado"], self._alternativas(r["id"])),
                                           set()))
            d[3].add((r["url_prova"], r["numero"]))
        return list(saida.values())

    @staticmethod
    def _palavras(enunciado, alternativas):
        return {p for p in normalizar(" ".join([enunciado, *alternativas])).split() if len(p) > 3}

    def _herdar_decisao(self, qid, enunciado, alts, lugar, decididas):
        """Um leitor melhor muda o texto e a questão ganha outro id: sem isto, a que você removeu voltaria. A decisão
        passa para a questão nova se for a mesma: quase todas as palavras da menor estão na maior (uma leitura cortada
        ou com sobra da vizinha) ou, no mesmo número da mesma prova, a maioria delas."""
        if any(d[0] == qid for d in decididas):
            return                                      # é a própria questão: a decisão já está nela
        novas = self._palavras(enunciado, alts.values())
        melhor = None
        for antiga, motivo, palavras, lugares in decididas:
            menor = min(len(novas), len(palavras))
            if not menor:
                continue
            comum = len(novas & palavras) / menor
            if comum >= (MESMA_NO_LUGAR if lugar in lugares else MESMA_EM_OUTRO if menor >= 12 else 1.01):
                if melhor is None or comum > melhor[0]:
                    melhor = (comum, antiga, motivo)
        if melhor is None:
            return
        if melhor[2] is not None:
            self.con.execute("INSERT OR REPLACE INTO questao_removida (questao_id, motivo) VALUES (?,?)", (qid, melhor[2]))
        else:
            self.con.execute("INSERT OR IGNORE INTO questao_mantida (questao_id) VALUES (?)", (qid,))

    def _candidatas(self, concurso_id, caderno_id):
        """Questões já vistas neste concurso (em outros cadernos): alvo da fusão por similaridade."""
        linhas = self.con.execute(
            """SELECT DISTINCT q.id, q.texto_norm FROM questao q
               JOIN aplicacao a ON a.questao_id = q.id JOIN caderno k ON k.id = a.caderno_id
               WHERE k.concurso_id = ? AND k.id != ? AND q.texto_norm IS NOT NULL""",
            (concurso_id, caderno_id)).fetchall()
        return {r["id"]: (r["texto_norm"], set(r["texto_norm"].split())) for r in linhas}

    def marcar_defeitos_soltos(self):
        """Marca para revisão a questão dada como boa cujo texto guardado tem palavra com letras perdidas, traz a justificativa da
        banca numa alternativa ou vem logo depois de uma questão sem alternativas; idem se começa no meio de uma frase ou ainda tem título de
        parte da prova, tem duas alternativas iguais ou comentário da banca que a limpeza não soube cortar (entrou antes da regra, ou o defeito é de outro
        caderno com a mesma questão). A que você corrigiu ou conferiu fica como está."""
        alts = defaultdict(list)
        for r in self.con.execute("SELECT questao_id, texto FROM alternativa"):
            alts[r["questao_id"]].append(r["texto"])
        suas = {r[0] for r in self.con.execute("SELECT questao_id FROM conferencia WHERE estado = 'ok'")}
        if self.con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_corrigida'").fetchone():
            suas |= {r[0] for r in self.con.execute("SELECT questao_id FROM questao_corrigida")}
        depois_de_vazia = {r[0] for r in self.con.execute(
            "SELECT b.questao_id FROM questao q JOIN aplicacao a ON a.questao_id = q.id "
            "JOIN aplicacao b ON b.caderno_id = a.caderno_id AND b.numero = a.numero + 1 "
            "WHERE NOT EXISTS (SELECT 1 FROM alternativa t WHERE t.questao_id = q.id)")}
        ruins = {}
        for q in self.con.execute("SELECT id, enunciado, texto_apoio FROM questao WHERE qa_status = 'ok'"):
            if q["id"] in suas:
                continue
            if ligaduras_perdidas(" ".join([q["enunciado"] or "", q["texto_apoio"] or "", *alts[q["id"]]])):
                ruins[q["id"]] = "simbolos"
            elif resposta_vazada(alts[q["id"]]) or alternativa_engoliu_texto(alts[q["id"]]):
                ruins[q["id"]] = "alternativas"
            elif len({(t or "").strip().casefold() for t in alts[q["id"]]}) < len(alts[q["id"]]):      # símbolos perdidos: não se sabe qual é a certa
                ruins[q["id"]] = "alternativas"
            elif any(_TITULO_QUE_SOBROU.search(t or "") for t in alts[q["id"]]):
                ruins[q["id"]] = "alternativas"
            elif _COMENTARIO_QUE_SOBROU.search(q["enunciado"] or "") or not q["texto_apoio"] and _MEIO_DE_FRASE.match(q["enunciado"] or ""):
                ruins[q["id"]] = "enunciado"
            elif q["id"] in depois_de_vazia and alts[q["id"]]:
                ruins[q["id"]] = "enunciado"
        for qid, motivo in ruins.items():
            self._marcar(qid, {motivo})
        self.con.commit()
        return len(ruins)

    def tirar_comentarios_da_banca(self):
        """Tira da questão guardada o comentário da banca que entrou no enunciado, no texto de apoio ou numa alternativa, e o
        título da parte seguinte da prova colado na última; junta a palavra quebrada no hífen (entraram antes de o leitor reconhecê-los). O id fica: o hash do texto limpo passa a apontar para ela. Devolve quantas mudaram."""
        mudadas = 0
        for q in self.con.execute("""SELECT id, enunciado, texto_apoio, alt_correta_ordem AS certa FROM questao q WHERE texto_apoio LIKE '%<FimJust>%'
                OR enunciado GLOB '*USTIFICATIVA*' OR enunciado GLOB '*[a-zé]- [a-z]*' OR EXISTS (SELECT 1 FROM alternativa t WHERE t.questao_id = q.id AND (
                t.texto GLOB '*USTIFICATIVA*' OR t.texto GLOB '*[a-zé]- [a-z]*' OR t.texto GLOB '* [Bb]loco [IVX]*' OR t.texto GLOB '* M[ÓO]DULO [IVX]*'
                OR t.texto GLOB '*[.;] PROVA *' OR t.texto GLOB '* CONHECIMENTOS *' OR t.texto GLOB '* Conhecimentos *'))""").fetchall():
            enunciado, apoio = sem_comentario_da_banca(sem_hifen_solto(q["enunciado"]), q["texto_apoio"])
            antes = self._alternativas(q["id"])
            depois = alternativas_limpas(antes)
            if (enunciado, apoio, depois) == (q["enunciado"], q["texto_apoio"], antes):
                continue
            alts = dict(enumerate(depois))
            certa = depois[q["certa"]] if q["certa"] is not None and q["certa"] < len(depois) else None
            self.con.execute("UPDATE questao SET enunciado=?, texto_apoio=?, texto_norm=?, alt_correta_texto=coalesce(?, alt_correta_texto) WHERE id=?",
                             (enunciado, apoio, dedupe.texto_norm(enunciado, apoio, alts), certa, q["id"]))
            self.con.executemany("UPDATE alternativa SET texto=? WHERE questao_id=? AND ordem=?", [(t, q["id"], i) for i, t in alts.items()])
            self.con.execute("INSERT OR IGNORE INTO questao_alias VALUES (?,?)", (hash_questao(enunciado, alts, apoio), q["id"]))
            if depois != antes:         # era o motivo de ela estar "a conferir": confere de novo com o texto limpo
                self._marcar(q["id"], {"alternativas"} if dedupe.defeitos(enunciado, depois) else set())
            mudadas += 1
        self.con.commit()
        return mudadas

    def _alternativas(self, qid):
        return [r["texto"] for r in self.con.execute(
            "SELECT texto FROM alternativa WHERE questao_id=? ORDER BY ordem", (qid,))]

    def _carregar(self, qid):
        q = self.con.execute("SELECT enunciado, texto_apoio FROM questao WHERE id=?", (qid,)).fetchone()
        return {"enunciado": q["enunciado"], "apoio": q["texto_apoio"], "alts": self._alternativas(qid)}

    def _melhorar(self, qid, enunciado, apoio, alts, mapa, tnorm):
        """Se a nova leitura tem menos defeitos que a guardada, passa a ser a guardada
        (o id da questão não muda; os hashes antigos continuam apontando para ela)."""
        atual = self._carregar(qid)
        def falhas(e, ap, a):
            return dedupe.defeitos(e, a), ligaduras_perdidas(" ".join([e, ap or "", *(a.values() if isinstance(a, dict) else a)]))
        if falhas(enunciado, apoio, alts) >= falhas(atual["enunciado"], atual["apoio"], atual["alts"]):
            return
        self.con.execute("UPDATE questao SET enunciado=?, texto_apoio=?, texto_norm=? WHERE id=?",
                         (enunciado, apoio, tnorm, qid))
        for letra, ordem in mapa.items():
            self.con.execute("UPDATE alternativa SET texto=? WHERE questao_id=? AND ordem=?",
                             (alts[letra], qid, ordem))
        self.con.execute(
            """UPDATE questao SET alt_correta_texto=(
               SELECT texto FROM alternativa WHERE questao_id=? AND ordem=alt_correta_ordem)
               WHERE id=? AND alt_correta_ordem IS NOT NULL""", (qid, qid))

    def _marcar(self, qid, motivos):
        """Recalcula qa_status/qa_motivo: 'gabarito' e 'legado' só saem por revisão manual;
        'alternativas' sai sozinho quando uma leitura melhor substitui a defeituosa."""
        atual = self.con.execute("SELECT qa_motivo FROM questao WHERE id=?", (qid,)).fetchone()[0]
        conjunto = {m for m in atual.split(",") if m}
        conjunto.discard("alternativas")
        conjunto.discard("enunciado")
        conjunto.discard("simbolos")        # sai sozinho se uma leitura melhor passar a trazer o símbolo
        conjunto |= set(motivos)
        # o que vai para o export é o texto GUARDADO, que pode ter vindo de outro caderno com a fonte defeituosa
        g = self._carregar(qid)
        if ligaduras_perdidas(" ".join([g["enunciado"], g["apoio"] or "", *g["alts"]])):
            conjunto.add("simbolos")
        if resposta_vazada(g["alts"]) or alternativa_engoliu_texto(g["alts"]):
            conjunto.add("alternativas")
        self.con.execute("UPDATE questao SET qa_motivo=?, qa_status=? WHERE id=?",
                         (",".join(sorted(conjunto)), "revisar" if conjunto else "ok", qid))

    def anotar_coleta(self, concurso_id, cargo, fase, situacao):
        with self.con:
            self.con.execute("INSERT OR REPLACE INTO coleta_cargo VALUES (?,?,?,?)", (concurso_id, cargo, fase, situacao))

    def tirar_vazio(self, concurso_id, url_prova):
        """Sai o caderno sem nenhuma questão guardado para um PDF que não é prova objetiva (lista de resultados)."""
        with self.con:
            self.con.execute("DELETE FROM caderno WHERE concurso_id=? AND url_prova=? AND NOT EXISTS "
                             "(SELECT 1 FROM aplicacao a WHERE a.caderno_id = caderno.id)", (concurso_id, url_prova))

    def tirar_renomeados(self, concurso_id, urls, cargos, recem_lidos):
        """A mesma prova ficou no banco com o nome antigo do cargo (a banca corrigiu a página, ou a troca foi desfeita pelo
        código do arquivo): sai o caderno antigo, se a prova dele acabou de ser lida sob outro nome e o cargo antigo não
        existe mais na página. Caderno com questão corrigida à mão fica."""
        novos = {r[0]: r[1] for r in self.con.execute("SELECT id, url_prova FROM caderno WHERE concurso_id=?", (concurso_id,))}
        lidas = {novos[i] for i in recem_lidos if i in novos} & urls
        nomes = {normalizar(c) for c in cargos}
        for cid, url, nome in self.con.execute(
                """SELECT k.id, k.url_prova, g.nome_norm FROM caderno k JOIN cargo g ON g.id = k.cargo_id
                   WHERE k.concurso_id=?""", (concurso_id,)).fetchall():
            if cid in recem_lidos or url not in lidas or nome in nomes:
                continue
            if self.con.execute("SELECT 1 FROM aplicacao a JOIN questao_corrigida c ON c.questao_id = a.questao_id "
                                "WHERE a.caderno_id=?", (cid,)).fetchone():
                continue
            with self.con:
                self.con.execute("DELETE FROM aplicacao WHERE caderno_id=?", (cid,))
                self.con.execute("DELETE FROM caderno WHERE id=?", (cid,))

    def tirar_fragmentos(self):
        """Sai o caderno que uma leitura antiga deixou pela metade quando outro tipo da mesma prova está inteiro: numa coleta
        o tipo 2 rendeu 5 questões, na seguinte o tipo 1 rendeu as 50, e as 5 continuavam no banco (Paulínia 2021). O que
        você corrigiu ou conferiu fica. Devolve quantos."""
        linhas = self.con.execute(
            """SELECT k.id, k.concurso_id, k.cargo_id, k.fase, k.n_questoes_esperado,
                      (SELECT COUNT(*) FROM aplicacao a WHERE a.caderno_id = k.id) AS lidas FROM caderno k""").fetchall()
        inteiros = defaultdict(int)
        for k in linhas:
            if k["lidas"] and k["lidas"] >= (k["n_questoes_esperado"] or k["lidas"]):
                chave = (k["concurso_id"], k["cargo_id"], k["fase"])
                inteiros[chave] = max(inteiros[chave], k["lidas"])
        pedacos = [k for k in linhas if 2 * k["lidas"] < inteiros[(k["concurso_id"], k["cargo_id"], k["fase"])]
                   and not self._mexida_por_voce(k["id"])]
        return self._tirar_cadernos(pedacos)

    def _tirar_cadernos(self, cadernos):
        with self.con:
            for k in cadernos:
                self.con.execute("DELETE FROM aplicacao WHERE caderno_id=?", (k["id"],))
                self.con.execute("DELETE FROM caderno WHERE id=?", (k["id"],))
        if cadernos:
            self.limpar_orfas()
            for cid in {k["concurso_id"] for k in cadernos}:
                self.verificar_cruzado(cid)
        return len(cadernos)

    def tirar_leituras_velhas(self, horas=6):
        """A coleta relê um tipo de cada prova; os outros tipos que uma versão antiga do leitor deixou no banco nunca mais são
        corrigidos, e passam a contradizer a leitura nova (PM-AM 2021: tipo 4 de 2025 com o gabarito de outro cargo) ou a
        repetir as questões dela com outro texto. Sai o caderno antigo quando há outro do mesmo cargo e fase, inteiro, com
        gabarito definitivo e lido pelo menos `horas` depois, que é a mesma prova (metade ou mais das questões em comum) e os
        dois divergem na resposta ou no conteúdo. O que você corrigiu ou conferiu fica. Devolve quantos."""
        grupos = defaultdict(list)
        for k in self.con.execute(
                """SELECT id, concurso_id, cargo_id, fase, n_questoes_esperado, gabarito_situacao, qa_status,
                          julianday(coletado_em) * 24 AS hora FROM caderno
                   WHERE (concurso_id, cargo_id, fase) IN (SELECT concurso_id, cargo_id, fase FROM caderno
                          GROUP BY 1, 2, 3 HAVING COUNT(*) > 1 AND (julianday(MAX(coletado_em)) - julianday(MIN(coletado_em))) * 24 >= ?)""",
                (horas,)).fetchall():
            grupos[(k["concurso_id"], k["cargo_id"], k["fase"])].append(k)
        saem = []
        for lista in grupos.values():
            respostas = {k["id"]: self._respostas(k["id"]) for k in lista}
            inteiros = [k for k in lista if k["gabarito_situacao"] == "definitivo" and respostas[k["id"]]
                        and len(respostas[k["id"]]) >= (k["n_questoes_esperado"] or 0)
                        and sum(r is None for r in respostas[k["id"]].values()) * 10 <= len(respostas[k["id"]])]
            if not inteiros:
                continue
            novo = max(inteiros, key=lambda k: k["hora"])
            certas = respostas[novo["id"]]
            for k in lista:
                minhas = respostas[k["id"]]
                comuns = minhas.keys() & certas.keys()
                if novo["hora"] - k["hora"] < horas or 2 * len(comuns) < len(minhas) or not minhas:
                    continue
                if (len(comuns) < len(minhas) or any(minhas[q] != certas[q] for q in comuns)) and not self._mexida_por_voce(k["id"]):
                    saem.append(k)
        return self._tirar_cadernos(saem)

    def _respostas(self, caderno_id):
        """{questão: texto que o gabarito do caderno aponta (a posição original), "anulada" ou None sem resposta}."""
        saida = {}
        for q, letra, situacao, letras in self.con.execute(
                "SELECT questao_id, letra, gabarito_status, letras_json FROM aplicacao WHERE caderno_id=?", (caderno_id,)):
            mapa, i = json.loads(letras or "[]"), ord(letra) - 65 if letra else -1
            saida[q] = "anulada" if situacao == "anulada" else mapa[i] if 0 <= i < len(mapa) else None
        return saida

    def _mexida_por_voce(self, caderno_id):
        return self.con.execute(
            """SELECT 1 FROM aplicacao a WHERE a.caderno_id = ? AND (
               EXISTS (SELECT 1 FROM questao_corrigida c WHERE c.questao_id = a.questao_id)
               OR EXISTS (SELECT 1 FROM conferencia c WHERE c.questao_id = a.questao_id))""", (caderno_id,)).fetchone() is not None

    def limpar_orfas(self):
        """Apaga questão que nenhum caderno usa mais (leitura antiga que uma recoleta substituiu).
        Fica a que você removeu ou corrigiu à mão: a decisão é sua e não pode sumir. Devolve quantas."""
        ids = [r[0] for r in self.con.execute(
            """SELECT q.id FROM questao q
               WHERE NOT EXISTS (SELECT 1 FROM aplicacao a WHERE a.questao_id = q.id)
               AND NOT EXISTS (SELECT 1 FROM questao_removida r WHERE r.questao_id = q.id)
               AND NOT EXISTS (SELECT 1 FROM questao_corrigida c WHERE c.questao_id = q.id)""")]
        with self.con:      # grava já: sem isto, a limpeza do último concurso da coleta se perdia ao fechar o banco
            for tabela in ("questao_alias", "alternativa", "imagem", "questao_norma"):
                self.con.executemany(f"DELETE FROM {tabela} WHERE questao_id=?", [(i,) for i in ids])
            self.con.executemany("DELETE FROM questao WHERE id=?", [(i,) for i in ids])
        return len(ids)

    def curar_gabaritos(self, concurso_id=None):
        """Tira o motivo 'gabarito' de questão que hoje está consistente. O motivo é pegajoso de
        propósito (só a revisão manual o tirava), mas ele nasce de leituras antigas: gabarito casado
        com o cargo errado, preliminar contra definitivo. Cura quando TODAS as aplicações têm
        resposta e concordam entre si (anuladas à parte); se todas dão a mesma e a guardada é outra, a
        guardada veio de uma leitura que não existe mais (PM-AM 2021) e é trocada. O alerta
        correspondente também sai do caderno. Questão corrigida à mão não é tocada. Devolve quantas."""
        filtro, args = ("AND k.concurso_id = ?", (concurso_id,)) if concurso_id else ("", ())
        candidatas = self.con.execute(
            f"""SELECT DISTINCT q.id, q.alt_correta_ordem, q.qa_motivo FROM questao q
                JOIN aplicacao a ON a.questao_id = q.id JOIN caderno k ON k.id = a.caderno_id
                WHERE q.qa_motivo LIKE '%gabarito%' AND q.alt_correta_ordem IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM questao_corrigida c WHERE c.questao_id = q.id) {filtro}""",
            args).fetchall()
        curadas = 0
        for q in candidatas:
            aps = self.con.execute(
                "SELECT caderno_id, numero, letra, gabarito_status, letras_json FROM aplicacao WHERE questao_id=?",
                (q["id"],)).fetchall()
            ordens = set()
            for a in aps:
                if a["gabarito_status"] == "ausente":
                    ordens.add(None)
                elif a["gabarito_status"] != "anulada":
                    mapa, i = json.loads(a["letras_json"]), ord(a["letra"]) - 65
                    ordens.add(mapa[i] if 0 <= i < len(mapa) else None)
            if len(ordens) != 1 or None in ordens:
                continue
            if ordens != {q["alt_correta_ordem"]}:
                certa = ordens.pop()
                self.con.execute("""UPDATE questao SET alt_correta_ordem=?, alt_correta_texto=(
                                    SELECT texto FROM alternativa WHERE questao_id=? AND ordem=?) WHERE id=?""",
                                 (certa, q["id"], certa, q["id"]))
                if self.con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_confianca'").fetchone():
                    self.con.execute("DELETE FROM questao_confianca WHERE questao_id=?", (q["id"],))
            restantes = sorted(m for m in q["qa_motivo"].split(",") if m and m != "gabarito")
            self.con.execute("UPDATE questao SET qa_motivo=?, qa_status=? WHERE id=?",
                             (",".join(restantes), "revisar" if restantes else "ok", q["id"]))
            for a in aps:
                alerta = f"questão {a['numero']}: gabarito diverge de outro caderno com a mesma questão"
                antigos = json.loads(self.con.execute(
                    "SELECT qa_alertas FROM caderno WHERE id=?", (a["caderno_id"],)).fetchone()[0])
                if alerta in antigos:
                    self.con.execute("UPDATE caderno SET qa_alertas=? WHERE id=?", (
                        json.dumps([x for x in antigos if x != alerta], ensure_ascii=False), a["caderno_id"]))
            curadas += 1
        return curadas

    def verificar_cruzado(self, concurso_id=None):
        """Compara os tipos (cadernos) de um mesmo cargo/fase: devem conter as mesmas questões.

        - quem tem questões que o outro tipo não tem recebe um alerta "[cruzada]";
        - alertas de "alternativas inválidas" já curados por outra leitura são removidos;
        - o status do caderno é recalculado. Devolve um resumo por (concurso, cargo, fase)."""
        self.curar_gabaritos(concurso_id)
        filtro, args = ("WHERE k.concurso_id = ?", (concurso_id,)) if concurso_id else ("", ())
        cadernos = self.con.execute(
            f"""SELECT k.id, k.concurso_id, k.fase, k.tipo, k.qa_status, k.qa_alertas, g.id AS cargo_id,
                       g.nome AS cargo FROM caderno k JOIN cargo g ON g.id = k.cargo_id {filtro}
                ORDER BY k.concurso_id, g.nome, k.fase, k.tipo""", args).fetchall()
        grupos = defaultdict(list)
        for c in cadernos:
            grupos[(c["concurso_id"], c["cargo_id"], c["fase"])].append(c)

        resumo = []
        with self.con:
            for (cid, _, fase), lista in grupos.items():
                conteudo = {}
                for c in lista:
                    conteudo[c["id"]] = {r["numero"]: r["questao_id"] for r in self.con.execute(
                        "SELECT numero, questao_id FROM aplicacao WHERE caderno_id=?", (c["id"],))}
                novos = {c["id"]: [a for a in json.loads(c["qa_alertas"])
                                   if not a.startswith("[cruzada]")] for c in lista}
                for c in lista:     # alerta de alternativa já curada por uma leitura melhor
                    mantidos = []
                    for a in novos[c["id"]]:
                        m = re.match(r"questão (\d+): alternativas inválidas", a)
                        if m:
                            r = self.con.execute(
                                """SELECT q.qa_motivo FROM aplicacao a JOIN questao q ON q.id = a.questao_id
                                   WHERE a.caderno_id=? AND a.numero=?""", (c["id"], int(m.group(1)))).fetchone()
                            if r and "alternativas" not in r[0].split(","):
                                continue
                        mantidos.append(a)
                    novos[c["id"]] = mantidos
                divergentes = {}
                for a in lista:
                    ids_a = set(conteudo[a["id"]].values())
                    for b in lista:
                        if a["id"] == b["id"]:
                            continue
                        so_b = {n: q for n, q in conteudo[b["id"]].items() if q not in ids_a}
                        if so_b:
                            nums = ", ".join(str(n) for n in sorted(so_b)[:8])
                            novos[a["id"]].append(
                                f"[cruzada] {len(so_b)} questão(ões) do tipo {b['tipo']} não aparecem "
                                f"no tipo {a['tipo']} (nº {nums} no tipo {b['tipo']})")
                            divergentes[a["tipo"]] = divergentes.get(a["tipo"], 0) + len(so_b)
                for c in lista:
                    status = "falha" if c["qa_status"] == "falha" else ("revisar" if novos[c["id"]] else "ok")
                    self.con.execute("UPDATE caderno SET qa_status=?, qa_alertas=? WHERE id=?",
                                     (status, json.dumps(novos[c["id"]], ensure_ascii=False), c["id"]))
                if len(lista) > 1:
                    conjuntos = [set(conteudo[c["id"]].values()) for c in lista]
                    resumo.append({"concurso": cid, "cargo": lista[0]["cargo"], "fase": fase,
                                   "tipos": [c["tipo"] for c in lista],
                                   "comuns": len(set.intersection(*conjuntos)),
                                   "divergentes": divergentes})
        return resumo

    # ------------------------------------------------------------- export ---
    def exportar_jsonl(self, destino, incluir_revisar=False, juridica=None, incluir_removidas=False, ano=None,
                       incluir_preliminares=False):
        """Um registro por questão, no mesmo formato para qualquer banca.
        Por padrão só as de selo `confirmada` (ver provas/confianca.py): anulada, preliminar e a conferir ficam de fora.
        `incluir_preliminares`: também as que só têm gabarito preliminar. `incluir_revisar`: tudo.
        Banco sem selo (nunca rodou `confianca`): só questões ok, de cadernos sem alertas, mais as que você conferiu
        como certas; as marcadas com erro ficam de fora; devolve quantas gravou.
        `juridica`: None = todas; "sim" = só as de legislação; "sim+revisar" = também as duvidosas
        (classificação em `questao_juridica`, ver provas/enrich/juridica.py).
        `ano`: só questões aplicadas nesse ano (data do caderno; sem data, o ano do concurso)."""
        niveis = {}
        if self.con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_juridica'").fetchone():
            niveis = {r["questao_id"]: (r["nivel"], r["regra"]) for r in
                      self.con.execute("SELECT questao_id, nivel, regra FROM questao_juridica")}
        disciplinas = {}
        if self.con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_disciplina'").fetchone():
            disciplinas = {r["questao_id"]: r for r in self.con.execute(
                """SELECT x.*, d.nome, d.grupo FROM questao_disciplina x
                   LEFT JOIN disciplina d ON d.id = x.disciplina_id""")}
        normas, dispositivos = defaultdict(list), defaultdict(list)     # ver provas/enrich/normas.py
        for r in self.con.execute("""SELECT x.*, n.nome FROM questao_norma x LEFT JOIN norma n ON n.id = x.norma_id
                                     ORDER BY x.questao_id, x.confianca DESC, x.norma_id"""):
            normas[r["questao_id"]].append({"id": r["norma_id"], "nome": r["nome"], "artigos": json.loads(r["artigos"]),
                                            "origem": r["origem"], "confianca": r["confianca"]})
        if self.con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_dispositivo'").fetchone():
            for r in self.con.execute("SELECT * FROM questao_dispositivo ORDER BY questao_id, seq"):
                dispositivos[r["questao_id"]].append(r)
        inferidos = defaultdict(list)       # artigo provável de quem cita só a lei (enrich/alinhamento.py)
        if self.con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_artigo_inferido'").fetchone():
            for r in self.con.execute("SELECT * FROM questao_artigo_inferido ORDER BY questao_id, rank"):
                inferidos[r["questao_id"]].append({"norma": r["norma_id"], "artigo": r["artigo"], "metodo": r["metodo"],
                                                   "score": r["score"], "status": r["status"],
                                                   "evidencia": r["evidencia"]})
        mapa = defaultdict(list)            # artigo consolidado de cada questão (enrich/mapa.py)
        if self.con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_artigo'").fetchone():
            for r in self.con.execute("""SELECT x.*, n.nome FROM questao_artigo x LEFT JOIN norma n ON n.id = x.norma_id
                                         ORDER BY x.questao_id, x.status, x.norma_id, x.artigo"""):
                mapa[r["questao_id"]].append({"norma": r["norma_id"], "norma_nome": r["nome"], "artigo": r["artigo"],
                                              "fonte": r["fonte"], "status": r["status"]})
        corrigidas = {r[0] for r in self.con.execute("SELECT questao_id FROM questao_corrigida")}
        removidas = {}
        if self.con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_removida'").fetchone():
            removidas = {r[0]: r[1] for r in self.con.execute("SELECT questao_id, motivo FROM questao_removida")}
        conferidas = {}          # conferência humana (provas/conferencia.py): ok libera a questão, erro a segura
        if self.con.execute("SELECT 1 FROM sqlite_master WHERE name='conferencia'").fetchone():
            conferidas = {r[0]: r[1] for r in self.con.execute("SELECT questao_id, estado FROM conferencia")}
        selos, selado = {}, False       # `selado`: o banco já passou pelo `confianca`; daí em diante sem selo não sai
        if self.con.execute("SELECT 1 FROM sqlite_master WHERE name='questao_confianca'").fetchone():
            selos = {r[0]: (r[1], json.loads(r[2])) for r in
                     self.con.execute("SELECT questao_id, selo, motivos FROM questao_confianca")}
            selado = bool(selos) or self.con.execute("SELECT 1 FROM caderno_conferencia LIMIT 1").fetchone() is not None
        selos_aceitos = {"confirmada", "preliminar"} if incluir_preliminares else {"confirmada"}
        aceitos = {"sim": {"sim"}, "sim+revisar": {"sim", "revisar"}}.get(juridica)
        if incluir_revisar or selado:
            filtro_q = ""
        elif conferidas:
            filtro_q = "WHERE q.qa_status = 'ok' OR q.id IN (SELECT questao_id FROM conferencia WHERE estado = 'ok')"
        else:
            filtro_q = "WHERE q.qa_status = 'ok'"
        questoes = self.con.execute(
            f"SELECT q.* FROM questao q {filtro_q} ORDER BY q.id").fetchall()
        textos = defaultdict(dict)
        for r in self.con.execute("SELECT questao_id, ordem, texto FROM alternativa"):
            textos[r["questao_id"]][r["ordem"]] = r["texto"]
        imagens = defaultdict(list)
        for r in self.con.execute("SELECT questao_id, arquivo FROM imagem ORDER BY arquivo"):
            imagens[r["questao_id"]].append(r["arquivo"])
        aplic = defaultdict(list)
        for r in self.con.execute(
            """SELECT a.*, c.tipo, c.fase, c.qa_status AS cad_status, c.data_aplicacao, g.nome AS cargo, g.nivel,
                      COALESCE(g.nome_oficial, g.nome) AS cargo_oficial, c.gabarito_vinculo,
                      k.id AS concurso_id, k.nome AS concurso_nome, k.ano, k.orgao, k.esfera, k.banca_id
               FROM aplicacao a JOIN caderno c ON c.id = a.caderno_id
               JOIN cargo g ON g.id = c.cargo_id JOIN concurso k ON k.id = c.concurso_id
               ORDER BY k.id, g.nome, c.tipo, a.numero"""):
            aplic[r["questao_id"]].append(r)

        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        n = 0
        with open(destino, "w", encoding="utf-8") as f:
            for q in questoes:
                aps = aplic.get(q["id"], [])
                if not aps:
                    continue
                if q["id"] in removidas and not incluir_removidas:
                    continue                      # removida à mão no visualizador
                humano = conferidas.get(q["id"])
                if humano == "erro" and not incluir_revisar:
                    continue                      # você marcou erro: fica de fora até ser corrigida e conferida
                nivel, regra = niveis.get(q["id"], (None, None))
                if aceitos is not None and nivel not in aceitos:
                    continue
                selo, motivos_selo = selos.get(q["id"], (None, []))
                if selado and not incluir_revisar and selo not in selos_aceitos:
                    continue
                if not selado and not incluir_revisar and humano != "ok" and any(a["cad_status"] != "ok" for a in aps):
                    continue
                if ano and not any(int((a["data_aplicacao"] or "")[:4] or a["ano"] or 0) == ano for a in aps):
                    continue
                dsc = disciplinas.get(q["id"])
                anulada = any(a["gabarito_status"] == "anulada" for a in aps)     # basta um caderno: a banca não a manteve
                primeira = aps[0]
                ordens = json.loads(primeira["letras_json"])
                alternativas = {chr(65 + i): textos[q["id"]][o] for i, o in enumerate(ordens)}
                ordem_certa = q["alt_correta_ordem"]
                resposta = (chr(65 + ordens.index(ordem_certa))
                            if ordem_certa in ordens and not anulada else None)
                registro = {
                    "id": q["id"],
                    "formato": "certo_errado" if len(alternativas) == 2 else "multipla_escolha",
                    "bancas": sorted({a["banca_id"] for a in aps}),
                    "concursos": [
                        {"id": cid, "nome": nome, "orgao": orgao, "esfera": esfera, "ano": ano}
                        for cid, nome, orgao, esfera, ano in sorted(
                            {(a["concurso_id"], a["concurso_nome"], a["orgao"], a["esfera"], a["ano"]) for a in aps},
                            key=lambda t: (t[0], str(t[3])))
                    ],
                    "cargos": sorted({a["cargo"] for a in aps}),
                    "cargos_oficiais": sorted({a["cargo_oficial"] for a in aps}),
                    "aplicacoes": [
                        {"concurso": a["concurso_id"], "cargo": a["cargo"], "cargo_oficial": a["cargo_oficial"],
                         "nivel": a["nivel"], "fase": a["fase"], "gabarito_vinculo": a["gabarito_vinculo"],
                         "data_aplicacao": a["data_aplicacao"],
                         "tipo": a["tipo"], "numero": a["numero"], "letra": a["letra"],
                         "gabarito_status": a["gabarito_status"],
                         "letra_preliminar": a["letra_preliminar"]}
                        for a in aps
                    ],
                    "disciplina": {
                        "id": q["disciplina_id"], "raw": q["disciplina_raw"],
                        "nome": dsc["nome"] if dsc else None, "grupo": dsc["grupo"] if dsc else None,
                        "status": dsc["status"] if dsc else None,          # ok | revisar (ver enrich/disciplinas.py)
                        "confianca": dsc["confianca"] if dsc else None,
                        "origem": dsc["origem"] if dsc else None,
                        "motivos": json.loads(dsc["motivos"]) if dsc else [],
                        "alternativa": dsc["alternativa"] if dsc else None,
                    },
                    "juridica": None if q["juridica"] is None else bool(q["juridica"]),
                    "juridica_nivel": nivel,            # sim | revisar | nao (None = não classificada)
                    "juridica_regra": regra,
                    "removida": q["id"] in removidas,
                    "corrigida": q["id"] in corrigidas,
                    "enunciado": q["enunciado"],
                    "texto_apoio": q["texto_apoio"],
                    "alternativas": alternativas,
                    "resposta_correta": resposta,       # letra, na mesma ordem de "alternativas"
                    "resposta_status": "anulada" if anulada else primeira["gabarito_status"],
                    "alt_correta_texto": None if anulada else q["alt_correta_texto"],
                    "confianca": selo,          # confirmada | preliminar | conferir | anulada | sem_gabarito | None
                    "confianca_motivos": motivos_selo,
                    "imagens": imagens.get(q["id"], []),
                    "normas": normas.get(q["id"], []),
                    "dispositivos": [
                        {"norma": d["norma_id"], "artigo": d["artigo"], "paragrafo": d["paragrafo"],
                         "inciso": d["inciso"], "alinea": d["alinea"], "parte": d["parte"],
                         "alternativa": (chr(65 + ordens.index(d["alternativa"]))
                                         if d["alternativa"] in ordens else None),
                         "papel": d["papel"], "origem": d["origem"], "confianca": d["confianca"],
                         "status": d["status"], "trecho": d["trecho"]}
                        for d in dispositivos.get(q["id"], [])
                    ],
                    "artigos_inferidos": inferidos.get(q["id"], []),
                    "artigos": mapa.get(q["id"], []),   # o que entra no mapa: citado ou inferido, com status
                    "qa_status": q["qa_status"],
                    "conferida": humano,                # ok | erro | None (conferência humana)
                }
                f.write(json.dumps(registro, ensure_ascii=False) + "\n")
                n += 1
        return n
