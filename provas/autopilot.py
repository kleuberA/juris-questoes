"""Autopilot: um comando que deixa o banco pronto para o mapa de artigos (comando `autopilot`).

    python -m provas autopilot fgv --anos 2025-2026

Na ordem: coleta (busca por ano; OAB pelo lote) -> disciplina, jurídica, normas, artigos, mapa -> texto das
leis citadas (Planalto) e nova inferência com ele -> conferência do gabarito x cargo -> auditoria -> resumo
-> painel.html.
Cada etapa é a mesma do comando avulso; rodar de novo só coleta o que falta (use --refazer para recoletar).
Sai com código 1 se sobrou caderno com gabarito de outro cargo ou defeito fora da fila de revisão.
"""
import sqlite3

from .bancas import adapter as obter_adapter
from .lote import coletar_lote, imprimir_relatorio
from .pipeline import Politica

MAX_EXAMES_SEM_BUSCA = 100      # bancas fora da busca por ano (OAB): quantos exames do período, no máximo


def _etapa(nome):
    print(f"\n{'=' * 70}\n{nome}\n{'=' * 70}")


def executar(db, data, bancas, anos, refazer=False, com_leis=True, cliente=None):
    from .busca import buscar_ano
    from .cli import _enriquecer, _imprimir_mapa, _inferir_e_aprender
    from .enrich.leis import coletar as coletar_leis
    from .enrich.mapa import ranking
    from .auditoria import auditar
    from .vinculo import conferir

    caminho = data / "provas.db"
    _etapa(f"1. coleta: {', '.join(bancas)} | anos {min(anos)}-{max(anos)}")
    resumos = []
    for b in bancas:
        banca = obter_adapter(b)
        try:
            if banca.busca_por_ano:
                for ano in sorted(anos):
                    resumos += buscar_ano(banca, db, data, ano, Politica(), cliente, refazer, False)
            else:
                resumos += coletar_lote(banca, db, data, MAX_EXAMES_SEM_BUSCA, Politica(), anos,
                                        False, None, refazer, cliente)
        except Exception as exc:    # uma banca fora do ar não impede as outras nem o enriquecimento
            print(f"[{b}] coleta interrompida: {type(exc).__name__}: {exc}")
        db.con.commit()
    imprimir_relatorio(resumos)

    _etapa("2. enriquecimento: disciplina, jurídica, normas, artigos, mapa")
    _enriquecer(caminho, aprender=not com_leis)      # com as leis, a etapa 3 aprende depois de baixá-las

    if com_leis:
        _etapa("3. texto das leis citadas (Planalto) e nova inferência de artigos")
        try:
            r = coletar_leis(caminho, data, cliente, 2, False, None)
            print(f"{r['baixadas']} norma(s), {r['dispositivos']} dispositivos; "
                  f"sem fonte: {', '.join(r['sem_fonte']) or '-'}")
        except Exception as exc:
            print(f"leis não atualizadas ({type(exc).__name__}: {exc}); a inferência usa o texto já baixado")
        _inferir_e_aprender(caminho)

    _etapa("4. o gabarito de cada caderno é do cargo certo?")
    contagem, problemas = conferir(caminho, data)
    print("cadernos:", contagem)
    if problemas:
        print("corrija com: python -m provas conferir-gabaritos --corrigir")

    _etapa("5. auditoria de leitura")
    _, pior = auditar(caminho)

    _etapa("6. resumo")
    con = sqlite3.connect(str(caminho))
    for rotulo, sql in (
            ("questões", "SELECT COUNT(*) FROM questao"),
            ("questões ok", "SELECT COUNT(*) FROM questao WHERE qa_status='ok'"),
            ("cadernos por QA", "SELECT qa_status, COUNT(*) FROM caderno GROUP BY 1"),
            ("vínculo do gabarito", "SELECT COALESCE(gabarito_vinculo, 'sem conferência'), COUNT(*) FROM caderno GROUP BY 1"),
            ("questões com artigo", "SELECT status, COUNT(DISTINCT questao_id) FROM questao_artigo GROUP BY 1")):
        linhas = con.execute(sql).fetchall()
        print(f"  {rotulo:22} " + (str(linhas[0][0]) if len(linhas[0]) == 1 else
                                   ", ".join(f"{a}: {n}" for a, n in linhas)))
    con.close()
    print("\n  artigos mais cobrados (status ok) nos anos pedidos:")
    _imprimir_mapa(ranking(caminho, "artigo", anos=anos, top=10), "artigo")

    _etapa("7. painel")
    from .painel import gerar
    print(f"  abra no navegador: {gerar(caminho, data, 'painel.html').resolve()}")
    return 1 if problemas or pior else 0
