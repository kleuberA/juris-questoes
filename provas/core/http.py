"""Cliente HTTP único: robots.txt, pausa entre requisições, retry e cache de PDFs."""
import hashlib
import time
from pathlib import Path
from urllib import robotparser
from urllib.parse import urlparse

import requests

USER_AGENT = "Mozilla/5.0 (pesquisa pessoal; coleta de provas e gabaritos)"
# Hosts cujo http:// devolve 502 (inclusive no robots.txt) mas que servem tudo por https://.
HOSTS_HTTPS = ("oab.org.br",)


def _normalizar_url(url):
    p = urlparse(url)
    if p.scheme == "http" and any(p.netloc == h or p.netloc.endswith("." + h) for h in HOSTS_HTTPS):
        return url.replace("http://", "https://", 1)
    return url


class Bloqueado(RuntimeError):
    """robots.txt proíbe o acesso."""


class Cliente:
    def __init__(self, delay=1.5, user_agent=USER_AGENT, tentativas=3):
        self.delay = delay
        self.user_agent = user_agent
        self.tentativas = tentativas
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent})
        self._robots = {}

    def permitido(self, url):
        p = urlparse(url)
        raiz = f"{p.scheme}://{p.netloc}"
        if raiz not in self._robots:
            rp = None  # sem robots.txt legível: segue
            try:
                # RobotFileParser.read() deixa tudo "bloqueado" se o servidor responde 5xx;
                # aqui só um 200 vira regra (401/403 = tudo proibido, como no padrão).
                r = self.session.get(_normalizar_url(raiz + "/robots.txt"), timeout=30)
                rp = robotparser.RobotFileParser()
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                elif r.status_code in (401, 403):
                    rp.disallow_all = True
                else:
                    rp = None
            except requests.RequestException:
                rp = None
            self._robots[raiz] = rp
        rp = self._robots[raiz]
        return rp is None or rp.can_fetch(self.user_agent, url)

    def get(self, url):
        url = _normalizar_url(url)
        if not self.permitido(url):
            raise Bloqueado(f"robots.txt bloqueia {url}")
        ultimo = None
        for i in range(self.tentativas):
            time.sleep(self.delay * (i + 1))
            try:
                r = self.session.get(url, timeout=60)
                r.raise_for_status()
                return r
            except requests.HTTPError as exc:
                ultimo = exc
                codigo = exc.response.status_code if exc.response is not None else 0
                if 400 <= codigo < 500 and codigo not in (408, 429):
                    raise           # 404/403...: repetir não ajuda, e cada tentativa espera
            except requests.RequestException as exc:
                ultimo = exc
        raise ultimo

    def baixar_pdf(self, url, destino):
        """Baixa (ou reaproveita) o PDF e devolve o sha256. Valida a assinatura %PDF."""
        destino = Path(destino)
        if not (destino.exists() and destino.stat().st_size):
            conteudo = self.get(url).content
            if not conteudo.startswith(b"%PDF"):
                raise RuntimeError(f"{url} não devolveu um PDF")
            destino.parent.mkdir(parents=True, exist_ok=True)
            parcial = destino.with_name(destino.name + ".parcial")
            parcial.write_bytes(conteudo)           # grava e renomeia: queda no meio não deixa PDF truncado
            parcial.replace(destino)
        return sha256_arquivo(destino)


def sha256_arquivo(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()
