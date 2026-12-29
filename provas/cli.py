"""Uso:
    python -m provas listar fgv                       # concursos da banca
    python -m provas listar fgv --concurso cgmrj23    # documentos classificados
    python -m provas coletar fgv --concurso cgmrj23 [--cargo contador] [--tipo 1] [--todos-tipos]
    python -m provas coletar oab --concurso 13415
    python -m provas buscar fgv [--ano 2026 | 2019-] [--listar] [--refazer]   # todas as provas aplicadas no período
    python -m provas coletar-lote fgv oab -n 10 [--anos 2021-2024] [--aleatorio --seed 1] [--refazer]
    python -m provas exportar --out data/questoes.jsonl [--incluir-preliminares | --incluir-revisar] [--so-juridicas | --juridicas-e-duvidosas]
    python -m provas auditar                          # defeitos nos dados, por banca (rode após a 1ª coleta de uma fonte nova)
    python -m provas regressao [--atualizar]          # reparseia os PDFs em cache e compara com a linha de base
    python -m provas classificar-juridica [--refazer]  # marca o que é legislação (roda sozinho após coletar)
    python -m provas classificar-disciplinas [--refazer]  # disciplina de cada questão, com confiança (idem)
    python -m provas detectar-normas                  # leis, artigos e súmulas citados em cada questão (idem)
    python -m provas coletar-leis [--minimo 2] [--norma cf:1988] [--refazer]   # texto das leis (Planalto)
    python -m provas inferir-artigos                  # artigo provável de quem cita só a lei (idem)
    python -m provas aprender                         # artigo pelas questões parecidas já revisadas/rotuladas
    python -m provas avaliar-artigos                  # mede a inferência escondendo as citações explícitas
    python -m provas calibrar-funcao                  # reajusta "artigo cobrado x contexto" (rótulos em avaliacao/)
    python -m provas app                         # app (web/, Vite): provas, artigos e leis mais cobrados
    python -m provas painel                           # painel HTML: mapa, qualidade, confiança medida
    python -m provas revisar [--porta 8765]           # página para conferir/corrigir o artigo de cada questão
    python -m provas lei [--norma cf:1988]            # mapa visual da lei: artigos x questões, texto e contexto
    python -m provas exportar-revisoes                # backup das suas decisões (também automático: data/revisoes_backup.json)
    python -m provas importar-revisoes arquivo.json   # devolve um backup ao banco
    python -m provas confianca [--refazer]            # prova cada resposta contra os PDFs e dá o selo (idem)
    python -m provas verificar                        # confere os tipos de cada cargo entre si
    python -m provas conferir-gabaritos [--corrigir]  # o gabarito de cada caderno é do cargo certo? (PDFs do cache)
    python -m provas recoletar [--banca oab] [--concurso cprm]   # relê do cache tudo que já está no banco
    python -m provas mapa [--ano 2026] [--cargo juiz] [--disciplina penal] [--por norma] [--csv x.csv]
    python -m provas areas [--manter penal "direito civil" | --manter direito | --tudo]   # só as áreas que você quer
    python -m provas importar-pasta                   # os PDFs que você baixou: baixadas/<banca>/<concurso e ano>/
    python -m provas importar-pdf fcc --prova p.pdf --gabarito g.pdf --nome "TRT 2 - Analista" --ano 2024
    python -m provas diagnostico                      # onde o sistema tem dificuldade e por quê, com exemplos
    python -m provas autopilot                        # todas as bancas, de 2019 até hoje, e tudo que vem depois
    python -m provas autopilot fgv --anos 2025-2026   # busca + classificação + leis + artigos + mapa + auditoria
"""
import argparse
import sys
import time
from pathlib import Path

from . import disco
from .bancas import ADAPTERS, adapter as obter_adapter
from .bancas.pasta import PASTA_BAIXADAS
from .core.db import Banco
from .enrich.disciplinas import classificar_banco as classificar_disciplinas
from .core.models import CARGO_UNICO
from .enrich.juridica import classificar_banco
from .enrich.normas import classificar_banco as detectar_normas
from .core.http import Cliente
from .lote import ResumoConcurso, anos_padrao, coletar_lote, imprimir_relatorio, parse_anos
from .pipeline import Politica, coletar


def _resumo_normas(contagem):
    return {k: v for k, v in contagem.items() if k.startswith("questoes_") or k.startswith("artigo:")}


def _indice_das_leis(caminho_db):
    """O índice do texto das leis, montado uma vez e usado por todas as etapas da rodada; None sem lei baixada."""
    import sqlite3
    from .enrich.alinhamento import Indice
    con = sqlite3.connect(str(caminho_db))
    try:
        tem = con.execute("SELECT 1 FROM sqlite_master WHERE name='norma_dispositivo'").fetchone()
        return Indice(con) if tem else None
    finally:
        con.close()


class _Partes:
    """Quanto tempo levou cada parte de uma etapa longa: é o que mostra onde vale a pena acelerar."""

    def __init__(self):
        self.tempos, self.desde = [], time.monotonic()

    def __call__(self, nome):
        from .paralelo import anotar_uso
        anotar_uso(nome)
        agora = time.monotonic()
        self.tempos.append((nome, agora - self.desde))
        self.desde = agora

    def __str__(self):
        return ", ".join(f"{n} {t:.0f} s" for n, t in self.tempos)


def _inferir_e_aprender(caminho_db, inferir=True):
    """Lei provável, artigo pelo texto da lei (transcrição e BM25), mapa, artigo pelas questões parecidas já rotuladas
    (aprende com as revisões; precisa do mapa pronto) e o mapa de novo com elas."""
    from .enrich.mapa import ou_tudo_ou_nada
    with ou_tudo_ou_nada(caminho_db):
        return _refazer_artigos(caminho_db, inferir)


def _refazer_artigos(caminho_db, inferir):
    from .enrich import copia, desatualizada, interpretacao, lei_provavel, vizinhos
    from .enrich.alinhamento import classificar_banco as inferir_artigos
    from .enrich.mapa import construir as construir_mapa
    from .exclusoes import aplicar_banco
    partes = _Partes()
    indice = _indice_das_leis(caminho_db)
    partes("índice das leis")
    # antes de tudo: ela diz também quais questões são de Direito, e a lei provável conta com isso
    print("respostas e itens certos que copiam um artigo de lei:", copia.executar(caminho_db, indice))
    partes("cópia da lei")
    # o artigo citado é o cobrado ou só contexto do caso? (as etapas seguintes usam a resposta)
    print("função das citações:", interpretacao.executar(caminho_db, indice=indice))
    partes("função das citações")
    # a lei provável vem antes: a busca do artigo procura nela
    print("lei provável de quem não cita lei:", lei_provavel.executar(caminho_db, log=lambda m: print(m)))
    partes("lei provável")
    if inferir:
        from .enrich import reranker
        # o reordenador aprende com as transcrições DESTA rodada; com as da anterior, repetir o comando mudava o resultado
        inferir_artigos(caminho_db, so_texto=True, indice=indice)
        construir_mapa(caminho_db, com_copia=False)     # o reordenador não aprende com as cópias: misturar mudava dezenas de artigos já confirmados
        partes("transcrições")
        print("reordenador do artigo (validação cruzada nas questões que citam o artigo cobrado):")
        reranker.avaliar(caminho_db, log=lambda m: print(m), indice=indice)
        partes("calibração do reordenador")
        print("artigos inferidos:", inferir_artigos(caminho_db, indice=indice))
        partes("artigos")
    construir_mapa(caminho_db)
    print("questões parecidas já rotuladas (calibração deixando um de fora):")
    print("artigos por vizinhos:", vizinhos.executar(caminho_db, log=lambda m: print(m), indice=indice))
    partes("questões parecidas")
    print("mapa de artigos:", construir_mapa(caminho_db))
    partes("mapa de artigos")
    print("questões com artigo alterado depois da prova:", desatualizada.executar(caminho_db))
    partes("artigos alterados depois da prova")
    print("disciplinas excluídas do mapa (reaplicadas):", aplicar_banco(caminho_db))
    partes("disciplinas excluídas")
    _filtrar_areas(caminho_db)
    partes("limpeza e áreas")
    print("tempo de cada parte:", partes)
    from .paralelo import frase_do_uso
    print("processos auxiliares que couberam na memória:", frase_do_uso() or "nenhuma parte precisou")
    return partes.tempos


def _filtrar_areas(caminho_db):
    import sqlite3
    from . import limpeza
    from .areas import resumo
    n, figura = limpeza.aplicar_banco(caminho_db)        # aplica também as áreas, depois: assim as não jurídicas aparecem (e voltam) pela aba Limpeza
    print(f"removidas sozinhas: {n} não jurídicas e {figura} com imagem ou fórmula (veja e restaure no app, aba Limpeza)")
    con = sqlite3.connect(str(caminho_db))
    r = resumo(con)
    con.close()
    print(f"áreas de interesse: {r['dentro']} questões ficam, {r['fora']} fora das áreas (veja: python -m provas areas)")


def conferir_confianca(caminho_db, refazer=False):
    from . import confianca
    contagem, motivos = confianca.executar(caminho_db, Path(caminho_db).parent, refazer)
    print("confiança: " + ", ".join(f"{confianca.ROTULOS[s].lower()}: {n}" for s, n in contagem.items()))
    for m, n in motivos.items():
        print(f"  {n:6}  {confianca.MOTIVOS.get(m, m)}")
    return contagem


def _enriquecer(caminho_db):
    """Tudo que roda sozinho depois de uma coleta: selo de confiança, disciplina, jurídica, normas, artigos e mapa."""
    _classificar(caminho_db)
    _inferir_e_aprender(caminho_db)


def _classificar(caminho_db):
    """Devolve quanto tempo levou cada parte."""
    partes = _Partes()
    conferir_confianca(caminho_db)
    partes("confiança da leitura")
    print("disciplinas (novas questões):", classificar_disciplinas(caminho_db, refazer=False))
    partes("disciplinas")
    print("classificação jurídica (novas questões):", classificar_banco(caminho_db, refazer=False))
    partes("é de Direito?")
    print("normas citadas:", _resumo_normas(detectar_normas(caminho_db)))
    partes("leis citadas")
    return partes.tempos


def _imprimir_mapa(linhas, por):
    if not linhas:
        print("  (nada: rode detectar-normas/inferir-artigos ou afrouxe os filtros; --incluir-revisar mostra as sugestões)")
    for i, r in enumerate(linhas, 1):
        alvo = f"art. {r['artigo']:<8}" if por == "artigo" else ""
        marca = " *" if r["tem_revisar"] else ""
        print(f"  {i:3}. {alvo} {(r['norma_nome'] or r['norma_id'])[:55]:55} {r['questoes']:5} questões "
              f"{r['concursos']:4} concursos  {r['de']}-{r['ate']}{marca}")


def _abrir_app(data, args, tela="", params=None):
    """Serve o app (web/dist) e abre o navegador na `tela` pedida (rota no hash, ver web/src/rota.ts)."""
    from urllib.parse import urlencode
    from .servidor import servir
    web = Path(__file__).resolve().parent.parent / "web"
    pronto = web / "dist" / "index.html"
    if not pronto.exists():
        print("O app ainda não foi compilado. Rode uma vez:  cd web && npm install && npm run build")
    elif any(f.stat().st_mtime > pronto.stat().st_mtime for f in (web / "src").rglob("*") if f.is_file()):
        print("O app mudou desde a última compilação. Para ver as novidades:  cd web && npm install && npm run build")
    consulta = urlencode({k: v for k, v in (params or {}).items() if v})
    url = f"http://127.0.0.1:{args.porta}/" + (f"#/{tela}" + (f"?{consulta}" if consulta else "") if tela else "")
    if not args.sem_abrir:
        import webbrowser
        webbrowser.open(url)
    servir(data / "provas.db", web / "dist", args.porta, aviso=f"App em {url}  (Ctrl+C para parar)")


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

    s = sub.add_parser("importar-pdf", help="importa uma prova de qualquer banca a partir dos PDFs que você baixou")
    s.add_argument("banca", help="ex.: fcc, ibfc, quadrix")
    s.add_argument("--prova", required=True, help="PDF do caderno de questões")
    s.add_argument("--gabarito", help="PDF do gabarito (pode ser o mesmo da prova)")
    s.add_argument("--nome", required=True, help='nome do concurso, ex.: "TRT 2ª Região - Analista"')
    s.add_argument("--ano", type=int, required=True)
    s.add_argument("--cargo", default=CARGO_UNICO)
    s.add_argument("--tipo", help="tipo/versão do caderno, se o gabarito tiver vários")
    s.add_argument("--secao", action="append", default=[], help="título acima da tabela certa no gabarito (repetível)")
    s.add_argument("--inicio", action="append", default=[], help="título onde o caderno começa no PDF (repetível)")
    s.add_argument("--fim", help="título onde o caderno termina no PDF")
    s.add_argument("--questoes", type=int, help="quantas questões a prova tem (para conferir a leitura)")
    s.add_argument("--preliminar", action="store_true", help="o gabarito é o preliminar")

    s = sub.add_parser("importar-pasta", help="importa de uma vez os PDFs que você baixou: baixadas/<banca>/<concurso e ano>/")
    s.add_argument("pasta", nargs="?", default=PASTA_BAIXADAS, help=f"padrão: {PASTA_BAIXADAS}")
    s.add_argument("--refazer", action="store_true", help="relê também as pastas que já entraram")

    s = sub.add_parser("baixar-provas", help="abre no navegador as provas de Direito das bancas que não aceitam robô e guarda o que você baixar")
    s.add_argument("bancas", nargs="*", help="ex.: vunesp quadrix (padrão: todas)")
    s.add_argument("--cargo", help="só os que têm este texto no cargo ou no órgão, ex.: juiz")
    s.add_argument("--anos", help="ex.: 2023- (padrão: todos os da lista, 2019 em diante)")
    s.add_argument("--downloads", help="pasta em que o navegador salva (padrão: a do sistema)")
    s.add_argument("--listar", action="store_true", help="só mostra a lista, com os endereços")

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
    s.add_argument("bancas", nargs="+", help="ex.: fgv cebraspe oab")
    s.add_argument("--ano", "--anos", dest="ano", default=anos_padrao(),
                   help="2026, 2021-2024 ou 2019- (padrão: 2019 até hoje)")
    s.add_argument("--listar", action="store_true", help="só mostra os concursos achados, sem baixar provas")
    s.add_argument("--refazer", action="store_true",
                   help="recoleta também os concursos já no banco com gabarito definitivo")
    s.add_argument("--cargo", action="append", default=[], help="filtra por trecho do nome (repetível)")
    s.add_argument("--todos-tipos", action="store_true")
    s.add_argument("--gabarito", choices=["definitivo", "preliminar"], default="definitivo")
    s.add_argument("--delay", type=float, default=0.5, help="segundos entre pedidos ao mesmo site (aumente se ele recusar)")
    s.add_argument("--conexoes", type=int, default=4, help="downloads ao mesmo tempo em cada site")
    s.add_argument("--processos", type=int, default=None, help="PDFs lidos ao mesmo tempo (padrão: núcleos menos um; 0 = nenhum extra)")

    sub.add_parser("verificar")

    s = sub.add_parser("confianca", help="prova cada resposta contra os PDFs e dá o selo (confirmada, a conferir...)")
    s.add_argument("--refazer", action="store_true", help="confere de novo todos os cadernos, não só os novos")

    s = sub.add_parser("recoletar", help="relê (PDFs do cache) os concursos que já estão no banco, com o algoritmo atual")
    s.add_argument("--banca", action="append", default=[], help="só estas bancas (repetível)")
    s.add_argument("--concurso", action="append", default=[], help="só estes slugs (repetível)")
    s.add_argument("--delay", type=float, default=1.5)

    s = sub.add_parser("conferir-gabaritos", help="confere, com os PDFs do cache, se cada caderno usa o gabarito do seu cargo")
    s.add_argument("--corrigir", action="store_true", help="recoleta os concursos com gabarito de outro cargo")
    s.add_argument("--delay", type=float, default=1.5)

    s = sub.add_parser("mapa", help="artigos (ou normas) mais cobrados, com filtros")
    s.add_argument("--por", choices=["artigo", "norma"], default="artigo")
    s.add_argument("--banca")
    s.add_argument("--ano", help="2026, 2021-2024 ou 2021,2023")
    s.add_argument("--cargo", help="trecho do nome do cargo")
    s.add_argument("--disciplina", help="trecho do nome da disciplina")
    s.add_argument("--norma", help="id da norma, ex.: cf:1988, dl:2848:1940")
    s.add_argument("--incluir-revisar", action="store_true", help="inclui artigos sugeridos (BM25, distrator)")
    s.add_argument("--top", type=int, default=30)
    s.add_argument("--csv", help="grava o resultado em CSV (abre no Excel)")
    s.add_argument("--refazer", action="store_true", help="reconstrói a tabela questao_artigo antes")

    s = sub.add_parser("autopilot", help="coleta os anos pedidos e roda todo o enriquecimento e as conferências")
    s.add_argument("bancas", nargs="*", help="ex.: fgv cebraspe (padrão: todas)")
    s.add_argument("--anos", default=anos_padrao(), help="2026, 2024-2026, 2024,2026 ou 2019- (padrão: 2019 até hoje)")
    s.add_argument("--refazer", action="store_true", help="recoleta também concursos já no banco")
    s.add_argument("--sem-leis", action="store_true", help="não baixa texto de lei do Planalto")
    s.add_argument("--delay", type=float, default=0.5, help="segundos entre pedidos ao mesmo site (aumente se ele recusar)")
    s.add_argument("--conexoes", type=int, default=4, help="downloads ao mesmo tempo em cada site")
    s.add_argument("--processos", type=int, default=None, help="PDFs lidos ao mesmo tempo (padrão: núcleos menos um; 0 = nenhum extra)")



    s = sub.add_parser("exportar", help="grava as questões confirmadas em JSONL (uma por linha)")
    s.add_argument("--incluir-preliminares", action="store_true",
                   help="também as que só têm gabarito preliminar (podem mudar nos recursos)")
    s.add_argument("--out", default=None)
    s.add_argument("--incluir-revisar", action="store_true")
    s.add_argument("--so-juridicas", action="store_true", help="só questões de legislação/direito")
    s.add_argument("--juridicas-e-duvidosas", action="store_true", help="legislação + as que pedem revisão")

    s.add_argument("--incluir-removidas", action="store_true", help="inclui as questões que você removeu no app")
    s.add_argument("--ano", type=int, help="só questões aplicadas neste ano")



    s = sub.add_parser("enviar-supabase", help="manda as questões de Direito confirmadas para o Supabase do app de leis (só o que mudou)")
    s.add_argument("--url", help="endereço do projeto (só na primeira vez)")
    s.add_argument("--simular", action="store_true", help="só mostra quantas iriam e o tamanho")
    s = sub.add_parser("app", help="abre o app (web/, Vite): provas, artigos e leis mais cobrados, questões")
    s.add_argument("--porta", type=int, default=8765)
    s.add_argument("--sem-abrir", action="store_true", help="não abre o navegador")

    sub.add_parser("auditar", help="conta defeitos de leitura por banca e confere se todos estão marcados para revisão")

    s = sub.add_parser("regressao", help="relê os PDFs em cache e compara com a linha de base (rede de segurança dos parsers)")
    s.add_argument("--atualizar", action="store_true", help="grava o estado atual como nova linha de base")
    s.add_argument("--base", default="tests/baseline/questoes.json")

    s = sub.add_parser("classificar-juridica", help="marca cada questão como sim/revisar/nao quanto a ser de legislação")
    s.add_argument("--refazer", action="store_true", help="reclassifica também as já classificadas")

    s = sub.add_parser("classificar-disciplinas", help="disciplina de cada questão (ok/revisar, com confiança e motivo)")
    s.add_argument("--refazer", action="store_true", help="reclassifica também as já classificadas")

    s = sub.add_parser("areas", help="escolhe as áreas de interesse; as questões de fora saem (dá para desfazer)")
    s.add_argument("--manter", nargs="+", metavar="AREA", help="'direito' (todo o Direito, padrão) ou nomes: penal \"direito civil\"")
    s.add_argument("--tudo", action="store_true", help="desliga o filtro de áreas (a remoção das não jurídicas se desliga no app, aba Limpeza)")

    sub.add_parser("detectar-normas", help="leis, artigos (parágrafo, inciso, alínea) e súmulas citados")

    s = sub.add_parser("coletar-leis", help="baixa do Planalto e divide por dispositivo o texto das normas citadas")
    s.add_argument("--minimo", type=int, default=2, help="só normas citadas em pelo menos N questões (padrão 2)")
    s.add_argument("--norma", action="append", default=[], help="id da norma (repetível), ex.: lei:8112:1990")
    s.add_argument("--refazer", action="store_true", help="baixa de novo mesmo com o HTML em cache")
    s.add_argument("--delay", type=float, default=1.0)

    sub.add_parser("inferir-artigos", help="artigo provável das questões que citam a lei mas não o artigo")
    sub.add_parser("aprender", help="artigo pelas questões parecidas já rotuladas (rode depois de revisar)")
    sub.add_parser("avaliar-artigos", help="mede a inferência escondendo as citações explícitas")
    sub.add_parser("calibrar-funcao", help="reajusta o modelo 'artigo cobrado x contexto' com os rótulos de avaliacao/")

    s = sub.add_parser("revisar", help="abre a página de revisão dos artigos de cada questão (decisões vão para o mapa)")
    s.add_argument("--porta", type=int, default=8765)
    s.add_argument("--sem-abrir", action="store_true", help="não abre o navegador")
    s.add_argument("--amostra", metavar="FONTE",
                   help="abre já na amostra aleatória dos `ok` de uma fonte (ex.: inferido_rerank) para medir")

    s = sub.add_parser("lei", help="mapa visual de uma lei: artigos pintados pelas questões que os cobram")
    s.add_argument("--norma", default="", help="id da lei, ex.: cf:1988, lei:13105:2015 (padrão: a mais cobrada)")
    s.add_argument("--porta", type=int, default=8765)
    s.add_argument("--sem-abrir", action="store_true", help="não abre o navegador")

    s = sub.add_parser("exportar-revisoes", help="salva as suas decisões de revisão num JSON (backup)")
    s.add_argument("--arquivo", default=None, help="padrão: data/revisoes_AAAA-MM-DD.json")
    s = sub.add_parser("importar-revisoes", help="grava as decisões de um backup JSON no banco")
    s.add_argument("arquivo")

    s = sub.add_parser("padronizar-concursos", help="preenche órgão, esfera, ano e nível que faltam (só com evidência)")
    s.add_argument("--delay", type=float, default=1.0)

    s = sub.add_parser("painel", help="gera o painel HTML (mapa de artigos, qualidade, confiança medida)")
    s.add_argument("--out", default="painel.html")
    s.add_argument("--abrir", action="store_true", help="abre no navegador")
    sub.add_parser("verificar-banco", help="testa o disco e confere se o banco está inteiro (não muda nada)")
    s = sub.add_parser("diagnostico", help="onde o sistema tem dificuldade e por quê, com exemplos (diagnostico.txt)")
    s.add_argument("--out", default="diagnostico.txt")
    args = ap.parse_args(argv)

    data = disco.PASTA = Path(args.data)
    if args.cmd == "verificar-banco":       # antes de `Banco`, que grava ao abrir
        return 0 if disco.verificar(data) else 1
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
    if args.cmd == "baixar-provas":
        from .guia import executar as baixar_provas
        baixar_provas(data, args.bancas, args.cargo, parse_anos(args.anos) if args.anos else None, args.downloads, listar=args.listar)
        return 0
    if args.cmd in ("coletar", "coletar-lote", "buscar", "recoletar", "autopilot"):
        disco.exigir_espaco(data)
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
            _enriquecer(data / "provas.db")
        elif args.cmd == "importar-pdf":
            from .bancas.local import ProvaLocal
            for arquivo in filter(None, (args.prova, args.gabarito)):
                if not Path(arquivo).is_file():
                    raise SystemExit(f"Arquivo não encontrado: {arquivo}")
            if not args.gabarito:
                print("Sem --gabarito, as questões entram sem resposta e ficam para revisão.")
            local = ProvaLocal(args.banca, args.prova, args.nome, args.ano, args.cargo, args.gabarito, args.preliminar,
                               args.secao, args.tipo, {"apos": args.inicio, "ate": args.fim}, n=args.questoes)
            coletar(local, local.slug, db, data, Politica(), local.cliente())
            db.con.commit()
            _enriquecer(data / "provas.db")
        elif args.cmd == "importar-pasta":
            from .bancas.pasta import importar, preparar
            if preparar(args.pasta):
                print(f"Criei a pasta {args.pasta} com uma subpasta por banca. Dentro de cada uma, crie uma pasta por concurso (com o ano no "
                      "nome), ponha a prova e o gabarito e rode este comando de novo.")
            elif importar(args.pasta, db, data, Politica(), refazer=args.refazer):
                db.con.commit()
                _enriquecer(data / "provas.db")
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
            _enriquecer(data / "provas.db")
        elif args.cmd == "buscar":
            from .busca import buscar_bancas
            bancas, anos = [obter_adapter(b) for b in args.bancas], parse_anos(args.ano)
            pol = Politica(todos_tipos=args.todos_tipos, cargos=tuple(args.cargo), gabarito=args.gabarito)
            resumos = buscar_bancas(bancas, db, data, anos, pol, Cliente(delay=args.delay), args.refazer, args.listar,
                                    conexoes=args.conexoes, processos=args.processos)
            imprimir_relatorio(resumos)
            if not args.listar:
                db.con.commit()
                _enriquecer(data / "provas.db")
        elif args.cmd == "verificar":
            for v in db.verificar_cruzado():
                print(f"{v['concurso']} | {v['cargo']} | tipos {v['tipos']}: {v['comuns']} em comum, "
                      f"divergências {v['divergentes'] or 'nenhuma'}")
        elif args.cmd == "confianca":
            db.con.commit()
            conferir_confianca(data / "provas.db", args.refazer)
        elif args.cmd == "recoletar":
            alvo = [tuple(r) for r in db.con.execute("SELECT banca_id, slug FROM concurso ORDER BY banca_id, slug")
                    if (not args.banca or r[0] in args.banca) and (not args.concurso or r[1] in args.concurso)]
            a_mao = {r[0] for r in db.con.execute("SELECT DISTINCT concurso_id FROM caderno WHERE url_prova LIKE 'arquivo:///%'")}
            if fora := [r for r in alvo if ":".join(r) in a_mao]:       # não têm site: só a pasta sabe qual é o gabarito
                alvo = [r for r in alvo if r not in fora]
                print(f"{len(fora)} concurso(s) que você importou à mão ficam como estão (para reler: python -m provas importar-pasta --refazer)")
            print(f"{len(alvo)} concurso(s) a reler (PDFs já baixados vêm do cache)")
            cliente, erros = Cliente(delay=args.delay), []
            for i, (banca, slug) in enumerate(alvo, 1):
                print(f"\n== [{i}/{len(alvo)}] {banca}:{slug}")
                # mesmos tipos que já estão no banco: todos (OAB) ou um por cargo (o padrão da FGV)
                varios = db.con.execute("""SELECT MAX(n) FROM (SELECT COUNT(*) n FROM caderno
                                           WHERE concurso_id=? GROUP BY cargo_id, fase)""", (f"{banca}:{slug}",)).fetchone()[0]
                try:
                    coletar(obter_adapter(banca), slug, db, data, Politica(todos_tipos=(varios or 1) > 1), cliente)
                except Exception as exc:     # página fora do ar não para os outros concursos
                    erros.append(f"{banca}:{slug}: {type(exc).__name__}: {exc}")
                    print(f"  [erro   ] {erros[-1]}")
                db.con.commit()
            _enriquecer(data / "provas.db")
            print(f"\n{len(alvo) - len(erros)} relidos, {len(erros)} com erro" + "".join(f"\n  {e}" for e in erros))
        elif args.cmd == "conferir-gabaritos":
            from .vinculo import conferir, recoletar
            db.con.commit()
            contagem, problemas = conferir(data / "provas.db", data)
            print("cadernos:", contagem)
            concursos = sorted({p[1] for p in problemas})
            if concursos and not args.corrigir:
                print("para corrigir: python -m provas conferir-gabaritos --corrigir  (recoleta "
                      + ", ".join(c.split(":", 1)[1] for c in concursos) + ")")
            if args.corrigir:
                recoletar(db, data, problemas, Politica(), Cliente(delay=args.delay))
                _enriquecer(data / "provas.db")
                contagem, problemas = conferir(data / "provas.db", data)
                print("depois da recoleta:", contagem)
            return 1 if problemas and not args.corrigir else 0
        elif args.cmd == "mapa":
            from .enrich.mapa import construir as construir_mapa, gravar_csv, ranking
            db.con.commit()
            if args.refazer:
                print("mapa de artigos:", construir_mapa(data / "provas.db"))
            linhas = ranking(data / "provas.db", args.por, args.banca, parse_anos(args.ano) if args.ano else None,
                             args.cargo, args.disciplina, args.norma, args.incluir_revisar, top=args.top)
            _imprimir_mapa(linhas, args.por)
            if any(r["tem_revisar"] for r in linhas):
                print("  * inclui artigos sugeridos (status revisar)")
            if args.csv:
                print(f"{len(linhas)} linha(s) em {gravar_csv(linhas, args.csv).resolve()}")
        elif args.cmd == "autopilot":
            from .autopilot import executar as autopilot
            return autopilot(db, data, args.bancas or sorted(ADAPTERS), parse_anos(args.anos), args.refazer, not args.sem_leis,
                             Cliente(delay=args.delay), args.conexoes, args.processos)
        elif args.cmd == "app":
            import sqlite3
            from .servidor import garantir_tabela
            from .enrich.mapa import construir as construir_mapa
            db.con.commit()
            garantir_tabela(data / "provas.db")
            con = sqlite3.connect(data / "provas.db")
            sem_mapa = not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'v_mapa_leis'").fetchone()
            con.close()
            if sem_mapa:
                print("mapa de artigos:", construir_mapa(data / "provas.db"))
            db.fechar()
            _abrir_app(data, args)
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
            _filtrar_areas(data / "provas.db")
        elif args.cmd == "coletar-leis":
            from .enrich.leis import coletar as coletar_leis, frase
            db.con.commit()
            r = coletar_leis(data / "provas.db", data, Cliente(delay=args.delay), args.minimo, args.refazer,
                             args.norma or None)
            print(frase(r))
        elif args.cmd == "inferir-artigos":
            db.con.commit()
            _inferir_e_aprender(data / "provas.db")
        elif args.cmd == "aprender":
            db.con.commit()
            _inferir_e_aprender(data / "provas.db", inferir=False)
        elif args.cmd == "calibrar-funcao":
            from .enrich import interpretacao
            db.con.commit()
            interpretacao.calibrar(data / "provas.db")
            _inferir_e_aprender(data / "provas.db")
        elif args.cmd == "avaliar-artigos":
            from .enrich.alinhamento import avaliar
            db.con.commit()
            avaliar(data / "provas.db", destino=data / "avaliacao_artigos.json")
            from .enrich import reranker
            print("reordenador:")
            reranker.avaliar(data / "provas.db", gravar=False)
        elif args.cmd == "lei":
            from .enrich.mapa import construir as construir_mapa
            db.con.commit()
            print("mapa de artigos:", construir_mapa(data / "provas.db"))
            db.fechar()
            _abrir_app(data, args, "leis", {"norma": args.norma})
            return 0
        elif args.cmd == "padronizar-concursos":
            from .bancas import adapter as obter
            from .core.instituicao import derivar
            cliente, n = Cliente(delay=args.delay), 0
            for cid, banca, slug, nome, orgao, esfera in db.con.execute(
                    "SELECT id, banca_id, slug, nome, orgao, esfera FROM concurso ORDER BY id").fetchall():
                if orgao and esfera:
                    continue
                completo = None
                if banca == "cebraspe":      # o nome oficial só vem da API do evento
                    try:
                        completo = obter(banca).obter_concurso(cliente, slug).nome_completo
                    except Exception as exc:
                        print(f"  {cid}: sem nome completo ({type(exc).__name__})")
                novo_orgao, nova_esfera = derivar(banca, slug, nome, completo)
                db.con.execute("UPDATE concurso SET orgao=COALESCE(orgao, ?), esfera=COALESCE(esfera, ?) WHERE id=?",
                               (novo_orgao, nova_esfera, cid))
                n += 1
            db.con.commit()
            anos, niveis = db.completar_metadados()
            from .core.instituicao import ano_da_pagina
            for cid, url in db.con.execute(
                    "SELECT id, url_pagina FROM concurso WHERE ano IS NULL AND banca_id='fgv'").fetchall():
                try:
                    ano = ano_da_pagina(cliente.get(url).text)
                except Exception as exc:
                    print(f"  {cid}: página indisponível ({type(exc).__name__})")
                    continue
                if ano:
                    db.con.execute("UPDATE concurso SET ano=? WHERE id=? AND ano IS NULL", (ano, cid))
                    anos += 1
            db.con.commit()
            print(f"{n} concurso(s) revisados; ano novo em {anos}, nível novo em {niveis} cargo(s)")
        elif args.cmd in ("exportar-revisoes", "importar-revisoes"):
            import json
            import sqlite3
            from datetime import date
            from . import revisao
            db.con.commit()
            con = sqlite3.connect(str(data / "provas.db"))
            revisao.garantir(con)
            if args.cmd == "exportar-revisoes":
                destino = Path(args.arquivo or data / f"revisoes_{date.today().isoformat()}.json")
                dados = revisao.exportar(con)
                destino.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
                print(f"{len(dados['revisoes'])} decisões salvas em {destino}")
            else:
                r = revisao.importar(con, json.loads(Path(args.arquivo).read_text(encoding="utf-8")))
                from .enrich.mapa import construir
                con.close()
                con = None
                print(r, "| mapa:", construir(data / "provas.db"))
            if con:
                con.close()
        elif args.cmd == "revisar":
            from .enrich.mapa import construir as construir_mapa
            from .servidor import garantir_tabela
            db.con.commit()
            garantir_tabela(data / "provas.db")
            print("mapa de artigos:", construir_mapa(data / "provas.db"))
            db.fechar()
            # --amostra: amostra aleatória (fixa) de uma fonte `ok`, para medir a precisão real
            _abrir_app(data, args, "revisao", {"fonte": args.amostra, "status": "ok"} if args.amostra else {})
            return 0
        elif args.cmd == "enviar-supabase":
            from .supabase import comando
            return comando(data / "provas.db", args.url, args.simular)
        elif args.cmd == "diagnostico":
            from .diagnostico import gerar
            db.con.commit()
            linhas, _ = gerar(data / "provas.db", args.out)
            print("\n".join(linhas))
            print(f"\ngravado em {Path(args.out).resolve()}")
        elif args.cmd == "painel":
            from .painel import gerar
            db.con.commit()
            destino = gerar(data / "provas.db", data, args.out)
            print(f"painel em {destino.resolve()}")
            if args.abrir:
                import webbrowser
                webbrowser.open(destino.resolve().as_uri())
        elif args.cmd == "areas":
            from . import areas
            db.con.commit()
            try:
                if args.tudo or args.manter:
                    areas.definir(db.con, None if args.tudo else args.manter)
            except ValueError as exc:
                raise SystemExit(str(exc)) from exc
            r = areas.situacao(db.con)
            nomes = [d["nome"] for d in r["disciplinas"] if d["escolhida"]]
            print("áreas escolhidas: " + ("todas (filtro desligado)" if not r["filtro_ligado"] else ", ".join(nomes)))
            print(f"{r['dentro']} questões ficam; {r['fora']} fora das áreas (guardadas, não apagadas)")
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
            n = db.exportar_jsonl(out, args.incluir_revisar, filtro, args.incluir_removidas, args.ano,
                                  args.incluir_preliminares)
            print(f"{n} questões em {out.resolve()}")
    finally:
        db.fechar()
    return 0
