"""`python -m provas baixar-provas`: abre no navegador, uma a uma, as provas de Direito das bancas que não aceitam robô, e guarda na pasta certa
de `baixadas/` os PDFs que a pessoa baixou. Quem baixa é a pessoa: o site pede captcha e proíbe programas nos PDFs. Aqui só há a lista."""
import json
import os
import re
import shutil
import time
import webbrowser
from pathlib import Path

from .bancas.pasta import PASTA_BAIXADAS

LISTA = Path(__file__).parent / "bancas" / "provas_pci.json"
# quanto mais Direito na prova, antes ela aparece
ORDEM = ("juiz", "promotor", "defensor", "procurador", "delegado", "cart[óo]rio|tabeli|notas|registro", "advogado|jur[íi]dic|direito",
         "analista judici|oficial de justi", "escrevente|t[ée]cnico judici", "")
PELA_METADE = (".crdownload", ".part", ".tmp", ".download", ".opdownload")


def carregar(bancas=(), cargo=None, anos=None):
    from .bancas.pasta import _id
    provas = json.loads(LISTA.read_text(encoding="utf-8"))
    quais = {_id(b) for b in bancas}
    if fora := quais - {_id(p["banca"]) for p in provas}:
        raise SystemExit(f"Banca sem prova na lista: {', '.join(sorted(fora))}. Há: {', '.join(sorted({p['banca'] for p in provas}))}")
    provas = [p for p in provas if (not quais or _id(p["banca"]) in quais) and (not anos or p["ano"] in anos)
              and (not cargo or cargo.lower() in f"{p['cargo']} {p['orgao']}".lower())]
    return sorted(provas, key=lambda p: (next(i for i, r in enumerate(ORDEM) if re.search(r, p["cargo"], re.I)), -p["ano"], p["banca"], p["orgao"]))


def pasta_da_prova(raiz, prova):
    nome = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", f"{prova['orgao']} - {prova['cargo']}")       # o que o Windows não aceita
    return Path(raiz) / prova["banca"] / f"{' '.join(nome.split())[:90].rstrip(' .')} {prova['ano']}"


def pasta_de_downloads():
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                return Path(os.path.expandvars(winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0]))
        except OSError:
            pass
    return Path.home() / "Downloads"


def _estado(pasta):
    saida = {}
    for p in Path(pasta).iterdir():
        try:
            saida[p.name] = (p.stat().st_mtime_ns, p.stat().st_size)
        except OSError:         # sumiu entre listar e olhar: era temporário do navegador
            pass
    return saida


def novos_pdfs(pasta, antes, espera=60):
    """Os PDFs que chegaram depois de `antes`; se um download ainda anda, espera ele acabar."""
    fim = time.monotonic() + espera
    while True:
        agora = _estado(pasta)
        novos = {n for n, e in agora.items() if antes.get(n) != e}
        if not any(n.lower().endswith(PELA_METADE) for n in novos) or time.monotonic() > fim:
            return sorted(Path(pasta) / n for n in novos if n.lower().endswith(".pdf"))
        time.sleep(0.5)


def guardar(pdfs, destino):
    """Move os PDFs para a pasta da prova, sem "(1)" no nome e sem escrever por cima de outro."""
    destino.mkdir(parents=True, exist_ok=True)
    for pdf in pdfs:
        nome = re.sub(r"\s*\(\d+\)$", "", pdf.stem)
        alvo, n = destino / f"{nome}.pdf", 2
        while alvo.exists():
            alvo, n = destino / f"{nome} {n}.pdf", n + 1
        shutil.move(str(pdf), str(alvo))


def executar(data, bancas=(), cargo=None, anos=None, downloads=None, raiz=PASTA_BAIXADAS, listar=False, perguntar=input, abrir=webbrowser.open,
             log=print):
    provas, puladas_em = carregar(bancas, cargo, anos), Path(data) / "provas_puladas.json"
    puladas = set(json.loads(puladas_em.read_text(encoding="utf-8"))) if puladas_em.exists() else set()
    ja = [p for p in provas if any(pasta_da_prova(raiz, p).glob("*.pdf"))]
    faltam = [p for p in provas if p not in ja and p["link"] not in puladas]
    log(f"{len(provas)} provas na lista; {len(ja)} já guardadas, {len(faltam)} faltam")
    if listar:
        for p in faltam:
            log(f"  {p['banca']:11} {p['ano']}  {p['orgao']} - {p['cargo']}\n    {p['link']}")
        return 0
    downloads = Path(downloads) if downloads else pasta_de_downloads()
    if not downloads.is_dir():
        raise SystemExit(f"Não achei a pasta de downloads ({downloads}). Diga qual é:  --downloads \"C:\\caminho\"")
    log(f"downloads em {downloads}\nEm cada página: faça a verificação, baixe a PROVA e o GABARITO, volte aqui e aperte Enter.\n"
        "  Enter = guardar e ir para a próxima | p = pular esta prova de vez | s = sair")
    guardadas = 0
    for i, prova in enumerate(faltam, 1):
        antes = _estado(downloads)
        log(f"\n({i}/{len(faltam)}) {prova['banca']} {prova['ano']}: {prova['orgao']} - {prova['cargo']}\n  {prova['link']}")
        abrir(prova["link"])
        while True:
            try:
                resposta = perguntar("  [Enter/p/s] ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                resposta = "s"
            if resposta == "p":
                puladas.add(prova["link"])
                puladas_em.write_text(json.dumps(sorted(puladas), indent=0), encoding="utf-8")
                break
            pdfs = novos_pdfs(downloads, antes)
            if resposta == "s" and not pdfs:
                break
            if len(pdfs) < 2 and resposta != "s":
                log(f"  {'nenhum PDF novo' if not pdfs else 'só chegou ' + pdfs[0].name}: faltou a prova ou o gabarito. "
                    "Baixe e aperte Enter, ou p para pular.")
                continue
            if len(pdfs) >= 2:
                destino = pasta_da_prova(raiz, prova)
                guardar(pdfs, destino)
                guardadas += 1
                log(f"  guardados em {destino}: {', '.join(p.name for p in pdfs)}")
            break
        if resposta == "s":
            break
    log(f"\n{guardadas} prova(s) guardada(s) agora." + ("\nPara colocar no sistema:  python -m provas importar-pasta" if guardadas else ""))
    return guardadas
