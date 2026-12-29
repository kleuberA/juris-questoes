"""Coleta em lote: N concursos de uma ou mais bancas, com filtro de anos e relatório final."""
import random
import re
from dataclasses import dataclass, field
from datetime import date

from . import disco
from .core.http import Cliente
from .pipeline import Politica, coletar


@dataclass
class ResumoConcurso:
    banca: str
    slug: str
    nome: str
    status: str                       # coletado | pulado | erro
    cadernos: int = 0
    ok: int = 0
    revisar: int = 0
    falhas: int = 0
    questoes: int = 0
    detalhe: str = ""
    alertas: list = field(default_factory=list)
    segundos: float = 0


def ano_do_concurso(ref):
    """Melhor palpite do ano pelo nome/slug (None se não der para saber)."""
    if ref.ano:
        return ref.ano
    m = re.findall(r"(?<!\d)(20\d{2})(?!\d)", ref.nome)
    if m:
        return int(m[-1])
    m = re.search(r"(\d{2})$", ref.slug)
    if m and not ref.slug.isdigit():          # 'cgmrj23' sim; '13415' (exame OAB) não
        return 2000 + int(m.group(1))
    return None


ANO_INICIAL = 2019       # a coleta padrão vai daqui até o ano corrente


def anos_padrao():
    return f"{ANO_INICIAL}-"


def parse_anos(texto):
    """'2022' ou '2021-2024' ou '2021,2023' ou '2019-' (até o ano corrente) → conjunto de anos."""
    anos = set()
    for parte in texto.split(","):
        a, traco, b = parte.strip().partition("-")
        if traco and not b:
            b = str(date.today().year)
        if not a.isdigit() or (b and not b.isdigit()):
            raise SystemExit(f"--anos inválido: '{texto}' (use 2022, 2021-2024, 2021,2023 ou 2019-)")
        anos.update(range(int(a), int(b or a) + 1))
    return anos


def selecionar_concursos(refs, n, anos=None, aleatorio=False, seed=None, ja_coletados=(), refazer=False):
    """Escolhe até n concursos. Ordem original da banca (mais recentes primeiro) ou sorteio.

    Concursos de ano desconhecido passam pelo filtro de anos (não dá para descartá-los sem
    baixar); o relatório avisa quando o ano real ficar fora do filtro."""
    candidatos = []
    for r in refs:
        if not refazer and r.slug in ja_coletados:
            continue
        ano = ano_do_concurso(r)
        if anos and ano is not None and ano not in anos:
            continue
        candidatos.append(r)
    if aleatorio:
        random.Random(seed).shuffle(candidatos)
    return candidatos[:n]


def coletar_lote(adapter, db, data_dir, n, politica=None, anos=None, aleatorio=False, seed=None,
                 refazer=False, cliente=None, log=print):
    cliente = cliente or Cliente()
    politica = politica or Politica()
    refs = adapter.listar_concursos(cliente)
    ja = {r["slug"] for r in db.con.execute(
        "SELECT c.slug FROM concurso c JOIN caderno k ON k.concurso_id=c.id WHERE c.banca_id=?",
        (adapter.id,))}
    escolhidos = selecionar_concursos(refs, n, anos, aleatorio, seed, ja, refazer)
    log(f"[{adapter.id}] {len(refs)} concursos na banca; {len(escolhidos)} selecionado(s): "
        f"{', '.join(r.slug for r in escolhidos) or 'nenhum'}")

    resumos = []
    for i, ref in enumerate(escolhidos, 1):
        log(f"\n[{adapter.id}] ({i}/{len(escolhidos)}) {ref.slug}")
        r = coletar_e_resumir(adapter, ref, db, data_dir, politica, cliente, log)
        linha = db.con.execute("SELECT ano FROM concurso WHERE id=?",
                               (f"{adapter.id}:{ref.slug}",)).fetchone()
        if r.status != "erro" and anos and linha and linha["ano"] and linha["ano"] not in anos:
            r.detalhe = f"ano real {linha['ano']} fora do filtro"
        resumos.append(r)
    return resumos


def coletar_e_resumir(adapter, ref, db, data_dir, politica, cliente, log=print, **pronto):
    """Coleta um concurso e devolve o resumo; um concurso quebrado não derruba o lote."""
    try:
        res = coletar(adapter, ref.slug, db, data_dir, politica, cliente, log, **pronto)
    except Exception as exc:
        if disco.motivo(exc):       # os próximos falhariam igual
            raise
        log(f"  [erro   ] {type(exc).__name__}: {exc}")
        return ResumoConcurso(adapter.id, ref.slug, ref.nome, "erro", detalhe=f"{type(exc).__name__}: {exc}")
    r = ResumoConcurso(adapter.id, ref.slug, ref.nome, "coletado" if res else "vazio", cadernos=len(res))
    if not res:     # sem prova objetiva publicada ainda, ou o adapter não reconheceu os documentos
        r.detalhe = "NENHUM caderno coletado"
    for x in res:
        if x.erro:
            r.falhas += 1
            r.alertas.append(f"{x.cargo}: {x.erro}")
        elif x.relatorio.status == "ok":
            r.ok += 1
        else:
            r.revisar += 1
            if x.relatorio.alertas:
                r.alertas.append(f"{x.cargo} t{x.tipo}: {x.relatorio.alertas[0]}")
        if x.relatorio:
            r.questoes += x.relatorio.lidas
    return r


def mais_demorados(resumos, quantos=15, minimo=10):
    """[("fgv:pmam21", segundos)] dos concursos que mais seguraram a coleta."""
    lentos = sorted((r for r in resumos if r.segundos >= minimo), key=lambda r: -r.segundos)[:quantos]
    return [(f"{r.banca}:{r.slug}", round(r.segundos, 1)) for r in lentos]


def imprimir_relatorio(resumos, log=print):
    log("\n" + "=" * 78)
    log("RELATÓRIO DO LOTE")
    log("=" * 78)
    if not resumos:
        log("Nenhum concurso coletado (todos já estavam no banco? use --refazer).")
        return
    for r in resumos:
        marca = {"coletado": "ok" if not (r.revisar or r.falhas) else "!!", "erro": "XX", "vazio": "--",
                 "pulado": "==", "listado": ".."}.get(r.status, "--")
        log(f"[{marca}] {r.banca}:{r.slug:18} cadernos={r.cadernos:3} ok={r.ok:3} revisar={r.revisar:3} "
            f"falhas={r.falhas:2} questões lidas={r.questoes:5} {r.detalhe}")
        for a in r.alertas[:3]:
            log(f"       - {a[:150]}")
        if len(r.alertas) > 3:
            log(f"       ... +{len(r.alertas) - 3} alerta(s)")
    tot = lambda k: sum(getattr(r, k) for r in resumos)
    log("-" * 78)
    log(f"{len(resumos)} concurso(s); {tot('cadernos')} caderno(s): {tot('ok')} ok, "
        f"{tot('revisar')} em revisar, {tot('falhas')} com erro; "
        f"{sum(r.status == 'erro' for r in resumos)} concurso(s) falharam por inteiro, "
        f"{sum(r.status == 'vazio' for r in resumos)} sem nenhum caderno.")
    if lentos := mais_demorados(resumos, 5):
        log("mais demorados: " + ", ".join(f"{onde} {s:.0f} s" for onde, s in lentos))
    por_banca = {}
    for r in resumos:
        por_banca.setdefault(r.banca, []).append(r)
    for banca, lista in por_banca.items():
        if len(lista) >= 3 and all(r.cadernos == 0 and r.status not in ("listado", "pulado") for r in lista):
            log(f"ATENÇÃO: nenhum caderno coletado em {len(lista)} concursos de '{banca}': provável "
                "problema no adapter (listar_documentos/classificação), não nos concursos.")
    log("Cadernos em 'revisar' ficam fora do export padrão (use exportar --incluir-revisar).")
