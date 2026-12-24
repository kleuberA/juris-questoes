"""Cliente HTTP único: robots.txt, pausa entre requisições, retry e cache de PDFs."""
import atexit
import hashlib
import os
import random
import re
import tempfile
import time
from pathlib import Path
from urllib import robotparser
from urllib.parse import quote, urlparse

import requests

USER_AGENT = "Mozilla/5.0 (pesquisa pessoal; coleta de provas e gabaritos)"
# Hosts cujo http:// devolve 502 (inclusive no robots.txt) mas que servem tudo por https://.
# O arquivo da web devolve o endereço das cópias em http://, e a porta 80 dele costuma não responder.
HOSTS_HTTPS = ("oab.org.br", "archive.org")
CONEXAO = 20                # s para o servidor atender; quem não atende nisso está fora do ar
PAUSA_ARQUIVO = 600         # s sem insistir no arquivo da web depois que ele para de responder


def _normalizar_url(url):
    p = urlparse(url)
    if p.scheme == "http" and any(p.netloc == h or p.netloc.endswith("." + h) for h in HOSTS_HTTPS):
        return url.replace("http://", "https://", 1)
    return url


PASTA_CERTS = Path(__file__).with_name("certs")


def _pacote_completo():
    """Autoridades confiáveis de sempre + os certificados INTERMEDIÁRIOS que alguns servidores oficiais esquecem de
    mandar (o TJRJ envia só o dele; o navegador completa sozinho, o Python não). A verificação continua ligada.
    Cada .pem da pasta tem que ser de uma autoridade já confiável: `openssl verify -CAfile <raízes> arquivo.pem`."""
    import certifi
    base = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("CURL_CA_BUNDLE") or certifi.where()
    if not Path(base).is_file():
        base = certifi.where()
    partes = [Path(base).read_bytes(), *(p.read_bytes() for p in sorted(PASTA_CERTS.glob("*.pem")))]
    with tempfile.NamedTemporaryFile("wb", suffix=".pem", prefix="provas-ca-", delete=False) as f:
        f.write(b"\n".join(partes))
    return f.name


class _AdaptadorDoSistema(requests.adapters.HTTPAdapter):
    """Confere o certificado com as autoridades do Windows/macOS/Linux, como o navegador: conhece as raízes novas e a
    do antivírus ou da empresa que inspeciona as conexões, que a lista do Python (certifi) não tem."""

    def __init__(self):
        import ssl

        import truststore
        self._contexto = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        super().__init__()

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, ssl_context=self._contexto, **kwargs)

    def proxy_manager_for(self, *args, **kwargs):
        return super().proxy_manager_for(*args, ssl_context=self._contexto, **kwargs)


def _sessao_do_sistema(modelo):
    try:
        adaptador = _AdaptadorDoSistema()
    except ImportError as exc:
        raise requests.exceptions.SSLError("falta instalar: python -m pip install -r requirements.txt") from exc
    s = requests.Session()
    s.headers.update(modelo.headers)
    s.mount("https://", adaptador)
    return s


class Bloqueado(RuntimeError):
    """robots.txt proíbe o acesso."""


class ArquivoForaDoAr(requests.ConnectionError):
    """O original sumiu do site da banca e o arquivo da web não respondeu: vale tentar em outra coleta."""


def temporario(exc):
    """A falha pode sumir sozinha (servidor fora do ar, tempo esgotado)? 404, bloqueio e PDF inválido, não."""
    if isinstance(exc, requests.HTTPError):
        codigo = exc.response.status_code if exc.response is not None else 0
        return codigo in (408, 429) or codigo >= 500
    return isinstance(exc, (requests.ConnectionError, requests.Timeout))


class Cliente:
    def __init__(self, delay=1.5, user_agent=USER_AGENT, tentativas=3):
        self.delay = delay
        self.user_agent = user_agent
        self.tentativas = tentativas
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent})
        self._robots = {}
        self._ca_completo = None
        self._sessao_sistema = None
        self._arquivo_volta = 0         # até quando não procurar o arquivo da web (relógio monotônico)
        self._modo = {}         # servidor -> lista de autoridades que o reconheceu

    def _pedir(self, url, timeout):
        """GET com a verificação do certificado sempre ligada. Se a lista de autoridades do Python não reconhece o
        servidor, tenta a lista com os intermediários e depois a do sistema operacional; o que serviu fica
        guardado para os próximos pedidos ao mesmo servidor."""
        host = urlparse(url).netloc
        modos = [self._modo[host]] if host in self._modo else ["normal", "intermediarios", "sistema"]
        erro = None
        for modo in modos:
            try:
                if modo == "normal":
                    r = self.session.get(url, timeout=timeout)
                elif modo == "intermediarios":
                    if self._ca_completo is None:
                        self._ca_completo = _pacote_completo()
                        atexit.register(Path(self._ca_completo).unlink, missing_ok=True)
                    r = self.session.get(url, timeout=timeout, verify=self._ca_completo)
                else:
                    if self._sessao_sistema is None:
                        self._sessao_sistema = _sessao_do_sistema(self.session)
                    r = self._sessao_sistema.get(url, timeout=timeout)
            except requests.exceptions.SSLError as exc:
                erro = exc
                continue
            self._modo[host] = modo
            return r
        self._modo.pop(host, None)
        raise requests.exceptions.SSLError(
            f"nem o Python nem o sistema operacional reconhecem o certificado de {host}. Atualize com "
            f"`python -m pip install --upgrade certifi truststore`. Detalhe: {erro}") from erro

    def permitido(self, url):
        p = urlparse(url)
        raiz = f"{p.scheme}://{p.netloc}"
        if raiz not in self._robots:
            rp = None  # sem robots.txt legível: segue
            try:
                # RobotFileParser.read() deixa tudo "bloqueado" se o servidor responde 5xx;
                # aqui só um 200 vira regra (401/403 = tudo proibido, como no padrão).
                r = self._pedir(_normalizar_url(raiz + "/robots.txt"), (CONEXAO, 30))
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

    def _espera(self, tentativa, resposta=None):
        """Recuo exponencial com jitter; respeita Retry-After quando o servidor manda."""
        if resposta is not None:
            ra = (getattr(resposta, "headers", None) or {}).get("Retry-After", "")
            if ra.isdigit():
                return min(int(ra), 120)
        return self.delay * (2 ** tentativa) * (0.5 + random.random())

    def arquivado(self, url):
        """URL de uma cópia do arquivo no Internet Archive (Wayback Machine), ou None se não há cópia. Se não deu
        para perguntar, `ArquivoForaDoAr`: "não respondeu" não pode passar por "não existe".

        Usado só quando o original deu 404: links de prova morrem quando a banca reorganiza o site.
        Tenta a API de disponibilidade e, se vier vazia, o índice CDX (só capturas 200 em PDF).
        O sufixo `id_` no carimbo de tempo devolve os bytes originais, sem a barra do Wayback."""
        alvo = quote(url, safe="")
        respondeu = False
        try:
            r = self._pedir(f"https://archive.org/wayback/available?url={alvo}", (CONEXAO, 30))
            if r.status_code == 200:
                snap = (r.json().get("archived_snapshots") or {}).get("closest") or {}
                if snap.get("available") and snap.get("status") == "200":
                    return re.sub(r"/web/(\d+)/", r"/web/\1id_/", snap["url"], count=1)
        except (requests.RequestException, ValueError):
            pass
        time.sleep(self.delay)
        try:
            r = self._pedir("https://web.archive.org/cdx/search/cdx?output=json&limit=1&fl=timestamp"
                            f"&filter=statuscode:200&filter=mimetype:application/pdf&url={alvo}", (CONEXAO, 30))
            if r.status_code == 200:
                linhas = r.json()
                respondeu = True
                if len(linhas) > 1:
                    return f"https://web.archive.org/web/{linhas[1][0]}id_/{url}"
        except (requests.RequestException, ValueError):
            pass
        if not respondeu:
            raise ArquivoForaDoAr("não respondeu à busca")
        return None

    def _do_arquivo(self, url):
        """(bytes, endereço) da cópia no arquivo da web, ou None se ele não tem cópia. Quando para de responder, fica
        `PAUSA_ARQUIVO` sem ser procurado: insistir em cada PDF custava minutos por arquivo e prolonga o bloqueio."""
        aviso = f"o original não está mais no site da banca e o arquivo da web (web.archive.org) não respondeu: {url}"
        if time.monotonic() < self._arquivo_volta:
            raise ArquivoForaDoAr(aviso)
        try:
            origem = self.arquivado(url)
            return (self.get(origem).content, _normalizar_url(origem)) if origem else None
        except requests.RequestException as exc:
            if not temporario(exc):
                raise
            self._arquivo_volta = time.monotonic() + PAUSA_ARQUIVO
            raise ArquivoForaDoAr(aviso) from exc

    def get(self, url):
        url = _normalizar_url(url)
        if not self.permitido(url):
            raise Bloqueado(f"robots.txt bloqueia {url}")
        ultimo = None
        for i in range(self.tentativas):
            time.sleep(self.delay if i == 0 else self._espera(i - 1, getattr(ultimo, "response", None)))
            try:
                r = self._pedir(url, (CONEXAO, 60))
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

    def baixar_pdf(self, url, destino, usar_arquivo=True):
        """Baixa (ou reaproveita) o PDF e devolve o sha256. Valida a assinatura %PDF.

        Se o original der 404/410, tenta o Internet Archive e deixa ao lado do PDF um arquivo
        `.arquivado` com a URL usada (proveniência: o conteúdo não veio do site da banca)."""
        destino = Path(destino)
        if not (destino.exists() and destino.stat().st_size):
            origem = None
            try:
                conteudo = self.get(url).content
            except requests.HTTPError as exc:
                codigo = exc.response.status_code if exc.response is not None else 0
                copia = self._do_arquivo(url) if usar_arquivo and codigo in (404, 410) else None
                if copia is None:
                    raise
                conteudo, origem = copia
            if not conteudo.startswith(b"%PDF"):
                raise RuntimeError(f"{url} não devolveu um PDF")
            destino.parent.mkdir(parents=True, exist_ok=True)
            parcial = destino.with_name(destino.name + ".parcial")
            parcial.write_bytes(conteudo)           # grava e renomeia: queda no meio não deixa PDF truncado
            parcial.replace(destino)
            if origem:
                destino.with_name(destino.name + ".arquivado").write_text(origem, encoding="utf-8")
        return sha256_arquivo(destino)


def sha256_arquivo(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()
