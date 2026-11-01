"""Uso:
    python -m provas listar fgv                       # concursos da banca
    python -m provas listar fgv --concurso cgmrj23    # documentos classificados
    python -m provas coletar fgv --concurso cgmrj23 [--cargo contador] [--tipo 1] [--todos-tipos]
    python -m provas coletar oab --concurso 13415
    python -m provas buscar fgv --ano 2026 [--listar] [--refazer]   # todas as provas aplicadas no ano (não vale p/ OAB)
    python -m provas coletar-lote fgv oab -n 10 [--anos 2021-2024] [--aleatorio --seed 1] [--refazer]
    python -m provas exportar --out data/questoes.jsonl [--incluir-revisar] [--so-juridicas | --juridicas-e-duvidosas]
    python -m provas visualizar [--porta 8765]        # navegar, remover questões/disciplinas (salvo no banco)
    python -m provas auditar                          # defeitos nos dados, por banca (rode após a 1ª coleta de uma fonte nova)
    python -m provas regressao [--atualizar]          # reparseia os PDFs em cache e compara com a linha de base
    python -m provas classificar-juridica [--refazer]  # marca o que é legislação (roda sozinho após coletar)
    python -m provas classificar-disciplinas [--refazer]  # disciplina de cada questão, com confiança (idem)
    python -m provas detectar-normas                  # leis, artigos e súmulas citados em cada questão (idem)
    python -m provas coletar-leis [--minimo 5] [--norma cf:1988] [--refazer]   # texto das leis (Planalto)
    python -m provas inferir-artigos                  # artigo provável de quem cita só a lei (idem)
    python -m provas avaliar-artigos                  # mede a inferência escondendo as citações explícitas
    python -m provas verificar                        # confere os tipos de cada cargo entre si
    python -m provas importar-legado                  # reaproveita os PDFs de fgv_dados/ e oab_dados/
"""
import argparse
import sys
from pathlib import Path

from .bancas import adapter as obter_adapter
from .core.db import Banco
from .enrich.disciplinas import classificar_banco as classificar_disciplinas
from .enrich.juridica import classificar_banco
from .enrich.normas import classificar_banco as detectar_normas
from .core.http import Cliente
from .legado import semear_cache
from .lote import ResumoConcurso, coletar_lote, imprimir_relatorio, parse_anos
from .pipeline import Politica, coletar


def _resumo_normas(contagem):
    return {k: v for k, v in contagem.items() if k.startswith("questoes_") or k.startswith("artigo:")}


def _normas_e_artigos(caminho_db):
    """Normas citadas e, para quem cita só a lei, o artigo provável (ver enrich/normas.py e enrich/alinhamento.py)."""
    from .enrich.alinhamento import classificar_banco as inferir_artigos
    print("normas citadas:", _resumo_normas(detectar_normas(caminho_db)))
    print("artigos inferidos:", inferir_artigos(caminho_db))


def main(argv=None):
    for fluxo in (sys.stdout, sys.stderr):       # console do Windows (cp1252) quebra com caractere raro
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="provas", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data", help="pasta de dados (raw/ e provas.db)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("listar")
    s.add_argument("banca")
    s.add_argument("--concurso")
    s.add_argument("--delay", type=float, default=1.5)

    s = sub.add_parser("coletar")
    s.add_argument("banca")
    s.add_argument("--concurso", required=True)
    s.add_argument("--cargo", action="append", default=[], help="filtra por trecho do nome (repetível)")
    s.add_argument("--tipo")
    s.add_argument("--todos-tipos", action="store_true")
    s.add_argument("--gabarito", choices=["definitivo", "preliminar"], default="definitivo")
    s.add_argument("--delay", type=float, default=1.5)

    s = sub.add_parser("coletar-lote", help="coleta N concursos de uma ou mais bancas")
    s.add_argument("bancas", nargs="+", help="ex.: fgv oab")
    s.add_argument("-n", type=int, default=10, help="concursos por banca (padrão 10)")
    s.add_argument("--anos", help="filtro de anos: 2022, 2021-2024 ou 2021,2023")
    s.add_argument("--aleatorio", action="store_true", help="sorteia em vez de pegar os mais recentes")
    s.add_argument("--seed", type=int, help="semente do sorteio (reprodutível)")
    s.add_argument("--refazer", action="store_true", help="recoleta concursos que já estão no banco")
    s.add_argument("--cargo", action="append", default=[], help="filtra por trecho do nome (repetível)")
    s.add_argument("--todos-tipos", action="store_true")
    s.add_argument("--gabarito", choices=["definitivo", "preliminar"], default="definitivo")
    s.add_argument("--delay", type=float, default=1.5)

    s = sub.add_parser("buscar", help="coleta as provas objetivas aplicadas num ano (todos os concursos e cargos)")
    s.add_argument("bancas", nargs="+", help="ex.: fgv (a OAB não participa: use coletar oab --concurso)")
    s.add_argument("--ano", type=int, required=True)
    s.add_argument("--listar", action="store_true", help="só mostra os concursos achados, sem baixar provas")
    s.add_argument("--refazer", action="store_true",
                   help="recoleta também os concursos já no banco com gabarito definitivo")
    s.add_argument("--cargo", action="append", default=[], help="filtra por trecho do nome (repetível)")
    s.add_argument("--todos-tipos", action="store_true")
    s.add_argument("--gabarito", choices=["definitivo", "preliminar"], default="definitivo")
    s.add_argument("--delay", type=float, default=1.5)

    sub.add_parser("verificar")

    s = sub.add_parser("importar-legado")
    s.add_argument("--raiz", default=".", help="pasta que contém fgv_dados/ e oab_dados/")
    s.add_argument("--delay", type=float, default=1.5)

    s = sub.add_parser("exportar")
    s.add_argument("--out", default=None)
    s.add_argument("--incluir-revisar", action="store_true")
    s.add_argument("--so-juridicas", action="store_true", help="só questões de legislação/direito")
    s.add_argument("--juridicas-e-duvidosas", action="store_true", help="legislação + as que pedem revisão")

    s.add_argument("--incluir-removidas", action="store_true", help="inclui as questões que você removeu no visualizador")
    s.add_argument("--ano", type=int, help="só questões aplicadas neste ano")

    s = sub.add_parser("visualizar", help="abre o visualizador (com remoção de questões) em http://127.0.0.1:<porta>")
    s.add_argument("--porta", type=int, default=8765)

    sub.add_parser("auditar", help="conta defeitos de leitura por banca e confere se todos estão marcados para revisão")

    s = sub.add_parser("regressao", help="relê os PDFs em cache e compara com a linha de base (rede de segurança dos parsers)")
    s.add_argument("--atualizar", action="store_true", help="grava o estado atual como nova linha de base")
    s.add_argument("--base", default="tests/baseline/questoes.json")

    s = sub.add_parser("classificar-juridica", help="marca cada questão como sim/revisar/nao quanto a ser de legislação")
    s.add_argument("--refazer", action="store_true", help="reclassifica também as já classificadas")

    s = sub.add_parser("classificar-disciplinas", help="disciplina de cada questão (ok/revisar, com confiança e motivo)")
    s.add_argument("--refazer", action="store_true", help="reclassifica também as já classificadas")

    sub.add_parser("detectar-normas", help="leis, artigos (parágrafo, inciso, alínea) e súmulas citados")

    s = sub.add_parser("coletar-leis", help="baixa do Planalto e divide por dispositivo o texto das normas citadas")
    s.add_argument("--minimo", type=int, default=5, help="só normas citadas em pelo menos N questões (padrão 5)")
    s.add_argument("--norma", action="append", default=[], help="id da norma (repetível), ex.: lei:8112:1990")
    s.add_argument("--refazer", action="store_true", help="baixa de novo mesmo com o HTML em cache")
    s.add_argument("--delay", type=float, default=1.0)

    sub.add_parser("inferir-artigos", help="artigo provável das questões que citam a lei mas não o artigo")
    sub.add_parser("avaliar-artigos", help="mede a inferência escondendo as citações explícitas")
    args = ap.parse_args(argv)

    data = Path(args.data)
    if args.cmd == "listar":
        banca, cliente = obter_adapter(args.banca), Cliente(delay=args.delay)
        if not args.concurso:
            for r in banca.listar_concursos(cliente):
                print(f"{r.slug:20} {r.nome}")
            return 0
        ref = banca.obter_concurso(cliente, args.concurso)
        print(ref.nome)
        for d in banca.listar_documentos(cliente, ref):
            if d.tipo_doc != "outro":
                print(f"  {d.tipo_doc:16} cargo={d.cargo!r} tipo={d.caderno_tipo} "
                      f"fase={d.fase} {d.rotulo[:50]}")
        return 0

    data.mkdir(parents=True, exist_ok=True)
    db = Banco(data / "provas.db")
    try:
        if args.cmd == "coletar":
            pol = Politica(todos_tipos=args.todos_tipos, tipo=args.tipo,
                           cargos=tuple(args.cargo), gabarito=args.gabarito)
            res = coletar(obter_adapter(args.banca), args.concurso, db, data, pol,
                          Cliente(delay=args.delay))
            ruins = [r for r in res if not r.ok]
            print(f"\n{len(res)} caderno(s); {len(ruins)} com alerta/erro. "
                  "Use exportar --incluir-revisar para incluí-los.")
            db.con.commit()
            print("disciplinas (novas questões):", classificar_disciplinas(data / "provas.db", refazer=False))
            print("classificação jurídica (novas questões):", classificar_banco(data / "provas.db", refazer=False))
            _normas_e_artigos(data / "provas.db")
        elif args.cmd == "coletar-lote":
            pol = Politica(todos_tipos=args.todos_tipos, cargos=tuple(args.cargo),
                           gabarito=args.gabarito)
            anos = parse_anos(args.anos) if args.anos else None
            cliente, resumos = Cliente(delay=args.delay), []
            for b in args.bancas:
                try:
                    resumos += coletar_lote(obter_adapter(b), db, data, args.n, pol, anos,
                                            args.aleatorio, args.seed, args.refazer, cliente)
                except Exception as exc:    # uma banca fora do ar não impede o relatório das outras
                    print(f"[{b}] banca ignorada: {type(exc).__name__}: {exc}")
                    resumos.append(ResumoConcurso(b, "-", "(banca inteira)", "erro",
                                                  detalhe=f"{type(exc).__name__}: {exc}"))
            imprimir_relatorio(resumos)
            db.con.commit()
            print("disciplinas (novas questões):", classificar_disciplinas(data / "provas.db", refazer=False))
            print("classificação jurídica (novas questões):", classificar_banco(data / "provas.db", refazer=False))
            _normas_e_artigos(data / "provas.db")
        elif args.cmd == "buscar":
            from .busca import buscar_ano
            bancas = [obter_adapter(b) for b in args.bancas]
            fora = [b.id for b in bancas if not b.busca_por_ano]
            if fora:
                raise SystemExit(f"{', '.join(fora)}: fora da busca por ano (use coletar <banca> --concurso).")
            pol = Politica(todos_tipos=args.todos_tipos, cargos=tuple(args.cargo), gabarito=args.gabarito)
            cliente, resumos = Cliente(delay=args.delay), []
            for b in bancas:
                resumos += buscar_ano(b, db, data, args.ano, pol, cliente, args.refazer, args.listar)
            imprimir_relatorio(resumos)
            if not args.listar:
                db.con.commit()
                print("disciplinas (novas questões):", classificar_disciplinas(data / "provas.db", refazer=False))
                print("classificação jurídica (novas questões):", classificar_banco(data / "provas.db", refazer=False))
                _normas_e_artigos(data / "provas.db")
        elif args.cmd == "verificar":
            for v in db.verificar_cruzado():
                print(f"{v['concurso']} | {v['cargo']} | tipos {v['tipos']}: {v['comuns']} em comum, "
                      f"divergências {v['divergentes'] or 'nenhuma'}")
        elif args.cmd == "importar-legado":
            cliente = Cliente(delay=args.delay)
            for banca, slug, n in semear_cache(args.raiz, data):
                print(f"\n== {banca}:{slug} ({n} PDF(s) reaproveitados do cache antigo)")
                coletar(obter_adapter(banca), slug, db, data, Politica(), cliente)
        elif args.cmd == "visualizar":
            import subprocess
            from .servidor import garantir_tabela, servir
            garantir_tabela(data / "provas.db")
            todas = data / "questoes_todas.jsonl"     # inclui as removidas, para dar para restaurar
            n = db.exportar_jsonl(todas, incluir_revisar=True, incluir_removidas=True)
            print(f"{n} questões; gerando visualizador.html…")
            subprocess.run([sys.executable, "gerar_visualizador.py", str(todas), "visualizador.html"], check=True)
            db.fechar()
            servir(data / "provas.db", ".", args.porta)
            return 0
        elif args.cmd == "auditar":
            from .auditoria import auditar
            _, pior = auditar(data / "provas.db")
            return 1 if pior else 0
        elif args.cmd == "regressao":
            from .regressao import executar
            return 1 if executar(data, args.base, args.atualizar) else 0
        elif args.cmd == "classificar-juridica":
            db.con.commit()
            print(classificar_banco(data / "provas.db", refazer=args.refazer))
        elif args.cmd == "coletar-leis":
            from .enrich.leis import coletar as coletar_leis
            db.con.commit()
            r = coletar_leis(data / "provas.db", data, Cliente(delay=args.delay), args.minimo, args.refazer,
                             args.norma or None)
            print(f"{r['baixadas']} norma(s), {r['dispositivos']} dispositivos; "
                  f"sem fonte: {', '.join(r['sem_fonte']) or '-'}")
        elif args.cmd == "inferir-artigos":
            from .enrich.alinhamento import classificar_banco as inferir_artigos
            db.con.commit()
            print(inferir_artigos(data / "provas.db"))
        elif args.cmd == "avaliar-artigos":
            from .enrich.alinhamento import avaliar
            db.con.commit()
            avaliar(data / "provas.db")
        elif args.cmd == "detectar-normas":
            db.con.commit()
            for chave, n in detectar_normas(data / "provas.db").items():
                print(f"  {chave:32} {n}")
        elif args.cmd == "classificar-disciplinas":
            db.con.commit()
            print(classificar_disciplinas(data / "provas.db", refazer=args.refazer))
        else:
            out = Path(args.out) if args.out else data / "questoes.jsonl"
            filtro = "sim+revisar" if args.juridicas_e_duvidosas else "sim" if args.so_juridicas else None
            n = db.exportar_jsonl(out, args.incluir_revisar, filtro, args.incluir_removidas, args.ano)
            print(f"{n} questões em {out.resolve()}")
    finally:
        db.fechar()
    return 0
