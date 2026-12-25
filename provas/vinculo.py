"""Confere, nos cadernos já no banco, se o gabarito usado é mesmo o do cargo (comando `conferir-gabaritos`).

Relê do cache local a capa da prova e o PDF de gabarito gravado no caderno e refaz a escolha da seção com a
regra atual (bancas/fgv.vincular_gabarito). Sem internet. Para cada caderno:

  ok        a regra atual escolhe a mesma resposta que está no banco: grava seção, nota, confiança, capa
            e o nome oficial do cargo (preenche cadernos coletados antes desses campos existirem)
  trocar    a regra atual escolhe outra seção: o banco tem respostas de outro cargo
  recusar   nenhuma seção do PDF é deste cargo (ou é de outro, segundo a capa): o certo pode estar em outro
            PDF da página, que só a recoleta abre
  sem_pdf   o PDF não está no cache

`--corrigir` recoleta (com internet, PDFs do cache) os concursos com `trocar`/`recusar`. O autopilot faz isso sozinho.
"""
import sqlite3
from collections import Counter
from pathlib import Path

from .core.paralelo import mapear
from .pipeline import cargo_oficial, destino_pdf


def _texto(caminho, so_capa=False):
    import pymupdf
    with pymupdf.open(str(caminho)) as d:
        return d[0].get_text() if so_capa else "\n".join(p.get_text() for p in d)


def _reler(tarefa):
    """(gabarito, [(caderno, prova, tipo, cargo, url da prova, url do gabarito)]) -> [(caderno, (vínculo, capa))]. Roda em outro processo."""
    from .bancas import fgv
    gab, cadernos = tarefa
    texto, saida = _texto(gab), []
    for cad, prova, tipo, cargo, url, url_gab in cadernos:
        capa = _texto(prova, so_capa=True)
        saida.append((cad, (fgv.outro_turno(url_gab, cargo, capa) or fgv.vincular_gabarito(texto, tipo, [cargo], capa, url), capa)))
    return saida


def conferir(caminho_db, data_dir, gravar=True, log=print):
    """{situação: n} e a lista de (caderno, concurso, cargo, situação, detalhe) dos que não estão ok."""
    con = sqlite3.connect(str(caminho_db))
    if "gabarito_origem" not in {r[1] for r in con.execute("PRAGMA table_info(caderno)")}:
        con.execute("ALTER TABLE caderno ADD COLUMN gabarito_origem TEXT")
    con.row_factory = sqlite3.Row
    cadernos = con.execute(
        """SELECT k.id, k.concurso_id, k.tipo, k.url_prova, k.url_gabarito, g.id AS cargo_id, g.nome AS cargo
           FROM caderno k JOIN cargo g ON g.id = k.cargo_id
           WHERE k.concurso_id LIKE 'fgv:%' AND k.url_gabarito IS NOT NULL
             AND COALESCE(k.gabarito_origem, '') != 'preliminar'   -- a seção definitiva foi achada pelas respostas, não pelo título
           ORDER BY k.concurso_id, g.nome""").fetchall()
    contagem, problemas, por_gabarito = Counter(), [], {}
    for c in cadernos:
        pasta = Path(data_dir) / "raw" / "fgv" / c["concurso_id"].split(":", 1)[1] / "pdfs"
        prova, gab = destino_pdf(pasta, c["url_prova"]), destino_pdf(pasta, c["url_gabarito"])
        if prova.exists() and gab.exists():
            por_gabarito.setdefault(str(gab), []).append((c["id"], str(prova), c["tipo"], c["cargo"], c["url_prova"], c["url_gabarito"]))
        else:
            contagem["sem_pdf"] += 1
    lidos = {}
    for parte in mapear(_reler, por_gabarito.items(), minimo=12, bloco=2):      # um PDF por vez, em vários núcleos
        lidos.update(parte)
    guardadas = {}
    for cad, n, letra in con.execute("SELECT caderno_id, numero, letra FROM aplicacao WHERE gabarito_status != 'ausente'"):
        if cad in lidos:
            guardadas.setdefault(cad, {})[n] = letra
    for c in cadernos:
        if c["id"] not in lidos:
            continue
        v, capa = lidos[c["id"]]
        guardado = guardadas.get(c["id"], {})
        novo = {n: it.letra for n, it in (v.respostas or {}).items() if n in guardado} if v else {}
        if not v or not v.respostas:
            situacao = "recusar" if guardado else "ok"
        else:
            situacao = "ok" if novo == guardado or not guardado else "trocar"
        contagem[situacao] += 1
        if situacao != "ok":
            problemas.append((c["id"], c["concurso_id"], c["cargo"], situacao,
                              (v.motivo or f"seção '{v.rotulo}'") if v else "PDF sem seção do tipo"))
        elif gravar and v and v.respostas:
            con.execute("""UPDATE caderno SET gabarito_secao=?, gabarito_nota=?, gabarito_vinculo=?, capa=?
                           WHERE id=?""", (v.rotulo, v.nota, v.confianca, capa[:1500], c["id"]))
            oficial = cargo_oficial(v, c["cargo"])
            if oficial:
                con.execute("UPDATE cargo SET nome_oficial=? WHERE id=?", (oficial, c["cargo_id"]))
    con.commit()
    con.close()
    for p in problemas:
        log(f"  [{p[3]:7}] caderno {p[0]} {p[1]} | {p[2][:45]} | {p[4][:90]}")
    return dict(contagem), problemas


PASSADAS = 3


def _respostas(db, cid):
    return db.con.execute("""SELECT a.caderno_id, a.numero, a.letra, a.gabarito_status FROM aplicacao a JOIN caderno k ON k.id = a.caderno_id
                             WHERE k.concurso_id=? ORDER BY 1, 2""", (cid,)).fetchall()


def recoletar(db, data_dir, problemas, politica, cliente):
    """Recoleta (PDFs do cache; internet só para a página) os concursos dos `problemas` devolvidos por `conferir`."""
    from .bancas import adapter
    from .pipeline import coletar
    for cid in sorted({p[1] for p in problemas}):
        banca, slug = cid.split(":", 1)
        print(f"\n== recoletando {cid}")
        db.con.execute("DELETE FROM coleta_vista WHERE concurso_id=?", (cid,))    # a próxima busca olha de novo
        try:
            for _ in range(PASSADAS):
                antes = _respostas(db, cid)
                coletar(adapter(banca), slug, db, data_dir, politica, cliente)
                # as respostas do gabarito errado ainda estavam no banco e contradisseram os outros cargos: com elas já
                # trocadas, a leitura seguinte limpa os avisos (TJ-RJ 2025: 6 dos 8 cargos)
                if not db.con.execute("SELECT 1 FROM caderno WHERE concurso_id=? AND (qa_alertas LIKE '%por outros cargos%' "
                                      "OR qa_alertas LIKE '%diverge de outro caderno%')", (cid,)).fetchone():
                    break
                # nenhuma resposta mudou nesta leitura: outra daria os mesmos avisos (a divergência é da própria prova)
                if [tuple(r) for r in _respostas(db, cid)] == [tuple(r) for r in antes]:
                    break
        except Exception as exc:        # um concurso fora do ar não impede os outros
            print(f"  não deu agora ({type(exc).__name__}: {exc}); a próxima execução tenta de novo")
    db.con.commit()


def concordancia(caminho_db):
    """Teste independente do vínculo: a mesma questão em cadernos de cargos diferentes do mesmo concurso tem de
    ter a mesma resposta (ordem canônica). Caderno com < 95% de concordância tem gabarito de outro cargo.
    {confiança: {"cadernos", "concordam", "questoes"}} e a lista dos discordantes."""
    import json
    from collections import defaultdict
    con = sqlite3.connect(str(caminho_db))
    aps = defaultdict(list)
    for q, cad, letra, lj, conf, cargo, conc in con.execute(
            """SELECT a.questao_id, a.caderno_id, a.letra, a.letras_json, COALESCE(k.gabarito_vinculo, 'sem conferência'),
                      k.cargo_id, k.concurso_id FROM aplicacao a JOIN caderno k ON k.id = a.caderno_id
               WHERE a.letra IS NOT NULL AND a.gabarito_status IN ('valido','alterada')"""):
        m, i = json.loads(lj), ord(letra) - 65
        aps[q].append((cad, cargo, conc, m[i] if 0 <= i < len(m) else None, conf))
    con.close()
    por_caderno, conf_cad = defaultdict(lambda: [0, 0]), {}
    for lst in aps.values():
        for a in lst:
            outros = [b for b in lst if b[1] != a[1] and b[2] == a[2]]
            if outros:
                conf_cad[a[0]] = a[4]
                por_caderno[a[0]][0] += 1
                por_caderno[a[0]][1] += all(b[3] == a[3] for b in outros)
    saida, discordantes = defaultdict(lambda: {"cadernos": 0, "concordam": 0, "questoes": 0}), []
    for cad, (n, ok) in por_caderno.items():
        s = saida[conf_cad[cad]]
        s["cadernos"] += 1
        s["questoes"] += n
        if ok / n >= 0.95:
            s["concordam"] += 1
        else:
            discordantes.append((cad, n, ok))
    return dict(saida), discordantes
