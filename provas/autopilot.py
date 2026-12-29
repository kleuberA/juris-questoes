"""Autopilot: um comando que deixa o banco pronto para o mapa de artigos (comando `autopilot`).

    python -m provas autopilot                          # todas as bancas, de 2019 até o ano corrente
    python -m provas autopilot fgv --anos 2025-2026

Na ordem: coleta (por período) -> conferência do gabarito x cargo (recoleta o que estiver errado) -> selo de confiança,
disciplina, jurídica e leis citadas -> texto das leis (Planalto) -> lei provável e artigo de cada questão, mapa, limpeza ->
auditoria -> resumo e painel.html.
Rodar de novo sem nada novo não refaz conta nenhuma nem muda o banco (rodada.py); no fim de cada etapa sai o tempo dela.
Cada etapa é a mesma do comando avulso; rodar de novo só coleta o que falta (use --refazer para recoletar).
Sai com código 1 se sobrou caderno com gabarito de outro cargo ou defeito fora da fila de revisão.
"""
import sqlite3
import time
from pathlib import Path

from . import rodada
from .bancas import adapter as obter_adapter
from .bancas.pasta import PASTA_BAIXADAS
from .core.http import Cliente
from .lote import imprimir_relatorio, mais_demorados
from .pipeline import Politica


class _Etapas:
    """Título de cada etapa e quanto tempo a anterior levou."""

    def __init__(self):
        self.inicio = self.desde = time.monotonic()
        self.aberta, self.tempos, self.nome = False, [], ""

    def __call__(self, nome):
        self._tempo()
        self.nome = nome.split(":")[0]
        print(f"\n{'=' * 70}\n{nome}\n{'=' * 70}", flush=True)

    def _tempo(self):
        agora = time.monotonic()
        if self.aberta:
            print(f"  (esta etapa levou {_duracao(agora - self.desde)})")
            self.tempos.append((self.nome, round(agora - self.desde, 1)))
        self.aberta, self.desde = True, agora

    def fim(self):
        self._tempo()
        print(f"tempo total: {_duracao(time.monotonic() - self.inicio)}")


def _duracao(s):
    return f"{s:.0f} s" if s < 90 else f"{s / 60:.0f} min" if s < 5400 else f"{s // 3600:.0f} h {s % 3600 // 60:02.0f} min"


def executar(db, data, bancas, anos, refazer=False, com_leis=True, cliente=None, conexoes=4, processos=None):
    from .busca import buscar_bancas
    from .cli import _classificar, _imprimir_mapa, _inferir_e_aprender
    from .enrich.leis import coletar as coletar_leis, frase
    from .enrich.mapa import ranking
    from .auditoria import auditar
    from .vinculo import conferir, recoletar

    caminho = data / "provas.db"
    etapa = _Etapas()
    from . import diagnostico
    diagnostico.fotografar(caminho)
    etapa(f"1. coleta: {', '.join(bancas)} | anos {min(anos)}-{max(anos)}")
    resumos = buscar_bancas([obter_adapter(b) for b in bancas], db, data, anos, Politica(), cliente, refazer,
                            conexoes=conexoes, processos=processos)
    db.con.commit()
    imprimir_relatorio(resumos)
    if Path(PASTA_BAIXADAS).is_dir():       # os PDFs que a pessoa baixou das bancas que não aceitam robô
        from .bancas.pasta import importar
        print(f"provas baixadas à mão ({PASTA_BAIXADAS}/): {importar(PASTA_BAIXADAS, db, data, Politica(), refazer=refazer)} caderno(s)")
        db.con.commit()
    if pedacos := db.tirar_fragmentos():
        print(f"cadernos pela metade retirados (outro tipo da mesma prova está inteiro no banco): {pedacos}")
    if velhos := db.tirar_leituras_velhas():
        print(f"cadernos de leituras antigas que contradiziam a mais nova da mesma prova, retirados: {velhos}")
    if curadas := db.curar_gabaritos():
        db.con.commit()
        print(f"questões em que todos os cadernos hoje concordam na resposta, liberadas da revisão: {curadas}")

    etapa("2. o gabarito é do cargo certo?")
    novas, problemas, pior, partes = 0, [], False, []
    igual = not refazer and rodada.igual_a_ultima(caminho)
    if igual:
        print("nada mudou no banco desde a última execução completa: não há o que conferir nem refazer")
    else:
        contagem, problemas = conferir(caminho, data)
        print("cadernos:", contagem)
        if problemas:
            recoletar(db, data, problemas, Politica(anos=frozenset(anos)), cliente or Cliente())
            contagem, problemas = conferir(caminho, data)
            print("depois da recoleta:", contagem)

        etapa("3. confiança, disciplina, jurídica e leis citadas")
        inicio = time.time()
        if limpas := db.tirar_comentarios_da_banca():
            print(f"questões em que o comentário da banca tinha entrado no texto, agora limpas: {limpas}")
        if soltas := db.marcar_defeitos_soltos():
            print(f"questões com defeito de leitura que estavam sem aviso, agora marcadas para revisão: {soltas}")
        partes.append(("3. limpeza do texto das questões", time.time() - inicio))
        partes += [(f"3. {nome}", s) for nome, s in _classificar(caminho)]

    if com_leis:
        etapa("4. texto das leis citadas (Planalto)")
        try:
            r = coletar_leis(caminho, data, cliente, 2, False, None)
            novas = r["novas"]
            print(frase(r))
        except Exception as exc:
            print(f"leis não atualizadas ({type(exc).__name__}: {exc}); a inferência usa o texto já baixado")

    if not igual or novas:
        etapa("5. lei e artigo de cada questão")      # uma vez só, já com o texto das leis
        partes += [(f"5. {nome}", s) for nome, s in _inferir_e_aprender(caminho) or ()]

        etapa("6. auditoria de leitura")
        _, pior = auditar(caminho)
        rodada.concluir(caminho)

    etapa("7. resumo e painel")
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

    from .painel import gerar
    print(f"  abra no navegador: {gerar(caminho, data, 'painel.html').resolve()}")
    destino = Path(diagnostico.ARQUIVO)
    falhas = [(f"{r.banca}:{r.slug}", r.detalhe) for r in resumos if r.status == "erro"]
    if igual and not novas and not falhas and destino.exists():
        print(f"  nada mudou: vale o diagnóstico da última rodada completa: {destino.resolve()}")
    else:
        try:
            tempos = [*etapa.tempos, *((f"   {nome}", round(s, 1)) for nome, s in partes)]
            _, resumo = diagnostico.gerar(caminho, destino, tempos, falhas, gravar=not igual or bool(novas),
                                         demorados=mais_demorados(resumos))
            print("\n" + "\n".join(resumo))
            print(f"\n  onde está cada dificuldade, com exemplos (é este o arquivo para mandar): {destino.resolve()}")
        except Exception as exc:        # o relatório não pode derrubar uma rodada que terminou bem
            print(f"  diagnóstico não gerado ({type(exc).__name__}: {exc})")
    etapa.fim()
    return 1 if problemas or pior else 0
