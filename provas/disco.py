"""Falha do disco ou do arquivo do banco: parar na hora, com uma explicação, e `verificar-banco` para saber se está tudo inteiro."""
import errno
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

PASTA = Path("data")            # a da execução: `cli.main` troca pela do --data
MINIMO_LIVRE = 1 << 30          # 1 GB: abaixo disso a coleta nem começa
TESTE = 64 << 20
FALHAS = {sqlite3.SQLITE_IOERR: "o Windows não conseguiu ler ou gravar no disco",
          sqlite3.SQLITE_FULL: "o disco ficou sem espaço",
          sqlite3.SQLITE_CANTOPEN: "não deu para abrir o arquivo do banco",
          sqlite3.SQLITE_READONLY: "o arquivo do banco está protegido contra gravação",
          sqlite3.SQLITE_CORRUPT: "o arquivo do banco está danificado",
          sqlite3.SQLITE_NOTADB: "o arquivo do banco está danificado"}
DANIFICADO = {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}


def motivo(exc):
    """Frase para a pessoa, se `exc` é falha do disco ou do banco; None se é outro erro."""
    if isinstance(exc, sqlite3.Error):
        return FALHAS.get((getattr(exc, "sqlite_errorcode", None) or 0) & 0xFF)
    if isinstance(exc, OSError) and (exc.errno in (errno.ENOSPC, errno.EIO) or getattr(exc, "winerror", None) in (112, 1117)):
        return FALHAS[sqlite3.SQLITE_IOERR if exc.errno == errno.EIO or getattr(exc, "winerror", None) == 1117 else sqlite3.SQLITE_FULL]
    return None


def _gb(n):
    return f"{n / (1 << 30):.1f} GB".replace(".", ",")


def espaco(pasta=None):
    """[(nome, pasta, bytes livres)]: onde ficam os dados e onde o SQLite põe os temporários (no Windows, quase sempre o C:)."""
    saida = []
    for nome, onde in (("dados", Path(pasta or PASTA)), ("temporários", Path(tempfile.gettempdir()))):
        try:
            saida.append((nome, onde.resolve(), shutil.disk_usage(onde).free))
        except OSError:
            saida.append((nome, onde, None))
    return saida


def _linhas_do_espaco(pasta=None):
    return [f"  espaço livre ({nome}, {onde}): {'não consegui ver' if livre is None else _gb(livre)}"
            + (" <- pouco" if livre is not None and livre < MINIMO_LIVRE else "") for nome, onde, livre in espaco(pasta)]


def explicar(exc):
    codigo = getattr(exc, "sqlite_errorname", None) or type(exc).__name__
    danificado = (getattr(exc, "sqlite_errorcode", None) or 0) & 0xFF in DANIFICADO
    linhas = ["", "=" * 70, f"PAREI: {motivo(exc)} ({codigo}: {exc})", "=" * 70, *_linhas_do_espaco(),
              "Não apague nada da pasta de dados, nem o arquivo provas.db-journal: é com ele que o banco se recupera."]
    if danificado:
        linhas.append("Não rode a coleta de novo. Faça uma cópia da pasta de dados e rode:  python -m provas verificar-banco")
    else:
        linhas += ["As provas mostradas como [ok] ou [revisar] antes disto já estavam gravadas.",
                   "Rode:  python -m provas verificar-banco",
                   "Se ele disser que está tudo certo, rode o mesmo comando de novo: a coleta continua de onde parou."]
    return "\n".join(linhas)


def exigir_espaco(pasta):
    """Antes de uma coleta de horas: sem espaço, para já."""
    livre = espaco(pasta)[0][2]
    if livre is not None and livre < MINIMO_LIVRE:
        raise SystemExit("\n".join(["Pouco espaço no disco; libere pelo menos 1 GB antes de coletar:", *_linhas_do_espaco(pasta)]))


def _testar_gravacao(pasta, tamanho=TESTE):
    """Grava, relê e apaga um arquivo só do teste. None se deu certo, ou o erro."""
    bloco = os.urandom(1 << 20)
    arquivo = None
    try:
        with tempfile.NamedTemporaryFile(prefix="teste_disco_", dir=pasta, delete=False) as f:
            arquivo = Path(f.name)
            for _ in range(tamanho // len(bloco)):
                f.write(bloco)
            f.flush()
            os.fsync(f.fileno())
        with arquivo.open("rb") as f:
            while lido := f.read(len(bloco)):
                if lido != bloco:
                    return "o que foi lido não é igual ao que foi gravado"
        return None
    except OSError as exc:
        return str(exc)
    finally:
        if arquivo:
            try:
                arquivo.unlink(missing_ok=True)
            except OSError:
                pass


def verificar(pasta, log=print, tamanho=TESTE):
    """`python -m provas verificar-banco`. Não muda nenhuma questão. True se está tudo certo."""
    pasta, bom = Path(pasta), True
    for linha in _linhas_do_espaco(pasta):
        log(linha)
        bom = bom and "<- pouco" not in linha
    if not pasta.is_dir():
        log(f"  a pasta de dados não existe: {pasta.resolve()}")
        return False
    if erro := _testar_gravacao(pasta, tamanho):
        log(f"  gravação no disco: FALHOU ({erro})")
        bom = False
    else:
        log("  gravação no disco: certa")
    banco = pasta / "provas.db"
    if not banco.is_file():
        log(f"  o banco não existe: {banco.resolve()}")
        return False
    try:
        con = sqlite3.connect(str(banco))
        try:
            defeitos = [r[0] for r in con.execute("PRAGMA integrity_check(5)")]     # confere também os índices
            soltas = len(con.execute("PRAGMA foreign_key_check").fetchmany(100))
            questoes, = con.execute("SELECT COUNT(*) FROM questao").fetchone()
        finally:
            con.close()
    except sqlite3.Error as exc:
        log(f"  banco: FALHOU ({motivo(exc) or 'erro ao ler'}; {getattr(exc, 'sqlite_errorname', '')}: {exc})")
        bom = False
    else:
        inteiro = defeitos == ["ok"]
        bom = bom and inteiro and not soltas
        log(f"  banco: {'inteiro' if inteiro else 'DANIFICADO'}, {questoes} questões, {_gb(banco.stat().st_size)}")
        for d in [] if inteiro else defeitos:
            log(f"    {d}")
        if soltas:
            log(f"    {soltas} ligação(ões) entre tabelas sem o par")
    log("Tudo certo: pode rodar a coleta." if bom else "Há problema: não rode a coleta ainda e não apague nada da pasta de dados.")
    return bom
