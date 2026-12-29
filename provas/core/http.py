"""Cliente HTTP único: robots.txt, pausa entre requisições, retry e cache de PDFs."""
import atexit
import copy
import hashlib
import os
import random
import re
import tempfile
import threading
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
INTERVALO_ARQUIVO = 4       # s entre pedidos ao arquivo da web: mais rápido que isso ele passa a recusar conexões
FORA_DO_AR = 6              # pedidos seguidos sem resposta nenhuma: o site caiu, não adianta insistir em cada página
PAUSA_SITE = 300            # s sem procurar o site que caiu
PAUSA_ARQUIVO = 600         # s sem insistir no arquivo da web depois que ele para de responder


FONTES = {}                 # servidor -> f(cliente, url) que devolve o PDF, quando ele não é um arquivo num endereço fixo


def _normalizar_url(url):
    p = urlparse(url)
    if p.scheme == "http" and any(p.netloc == h or p.netloc.endswith("." + h) for h in HOSTS_HTTPS):
        return url.replace("http://", "https://", 1)
    return url


def site(url):
    """O servidor, para o ritmo dos pedidos. O arquivo da web tem dois endereços e um limite só."""
    host = urlparse(url).netloc
    return "archive.org" if host.endswith("archive.org") else host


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


class Interrompido(RuntimeError):
    """A pessoa mandou parar."""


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
        self.parar = threading.Event()  # ligado no Ctrl+C: ninguém espera a vez nem tenta de novo
        self._trava = threading.Lock()
        self._trava_robots = threading.Lock()
        self._proxima = {}              # site -> quando pode sair o próximo pedido (relógio monotônico)
        self._lento = {}                # site -> quantas vezes mais devagar, porque ele pediu calma
        self._mudo = {}                 # site -> (pedidos seguidos sem resposta, até quando não procurar)
        self._robots = {}
        self._ca_completo = None
        self._sessao_sistema = None
        self._arquivo_volta = 0         # até quando não procurar o arquivo da web (relógio monotônico)
        self._modo = {}         # servidor -> lista de autoridades que o reconheceu
        self.sessoes = {}       # estado que uma fonte de `FONTES` guarda entre um PDF e outro
        self.trava_das_sessoes = threading.Lock()

    def isolado(self):
        """Este cliente com cookies só dele. O ritmo dos pedidos, o robots.txt e a parada continuam os mesmos."""
        outro = copy.copy(self)
        outro.session = requests.Session()
        outro.session.headers.update({"User-Agent": self.user_agent})
        outro._sessao_sistema = None
        return outro

    def _dormir(self, segundos):
        if self.parar.wait(segundos):
            raise Interrompido("coleta interrompida")

    def _vez(self, url):
        """Espera a vez de pedir ao site: os pedidos saem com `delay` de intervalo, mesmo com várias conexões."""
        s = site(url)
        with self._trava:
            passo = self.delay * self._lento.get(s, 1)
            if s == "archive.org" and self.delay:
                passo = max(passo, INTERVALO_ARQUIVO)
            vez = max(time.monotonic(), self._proxima.get(s, 0))
            self._proxima[s] = vez + passo
        self._dormir(max(0, vez - time.monotonic()))

    def _mais_devagar(self, url):
        """O site recusou (429/503) ou não respondeu: o intervalo dobra, até 8 vezes. Volta ao normal com as respostas
        boas (`_respondeu`): sem isso, meia dúzia de tropeços deixava as centenas de páginas seguintes a 8 s cada."""
        with self._trava:
            self._lento[site(url)] = min(8, self._lento.get(site(url), 1) * 2)

    def _respondeu(self, url):
        with self._trava:
            self._mudo.pop(site(url), None)
            self._lento[site(url)] = max(1, self._lento.get(site(url), 1) * 0.7)

    def _nao_respondeu(self, url):
        self._mais_devagar(url)
        with self._trava:
            n = self._mudo.get(site(url), (0, 0))[0] + 1
            self._mudo[site(url)] = (n, time.monotonic() + PAUSA_SITE if n >= FORA_DO_AR else 0)

    def _conferir_no_ar(self, url):
        if time.monotonic() < self._mudo.get(site(url), (0, 0))[1]:
            raise requests.ConnectionError(f"{site(url)} parou de responder; deixado para depois: {url}")

    def _pedir(self, url, timeout):
        """GET com a verificação do certificado sempre ligada. Se a lista de autoridades do Python não reconhece o
        servidor, tenta a lista com os intermediários e depois a do sistema operacional; o que serviu fica
        guardado para os próximos pedidos ao mesmo servidor."""
        host = urlparse(url).netloc
        sabido = self._modo.get(host)
        modos = [sabido] if sabido else ["normal", "intermediarios", "sistema"]
        erro = None
        for modo in modos:
            try:
                if modo == "normal":
                    r = self.session.get(url, timeout=timeout)
                elif modo == "intermediarios":
                    with self._trava:
                        if self._ca_completo is None:
                            self._ca_completo = _pacote_completo()
                            atexit.register(Path(self._ca_completo).unlink, missing_ok=True)
                    r = self.session.get(url, timeout=timeout, verify=self._ca_completo)
                else:
                    with self._trava:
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
        with self._trava_robots:
            self._ler_robots(raiz)
        rp = self._robots[raiz]
        return rp is None or rp.can_fetch(self.user_agent, url)

    def _ler_robots(self, raiz):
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
        self._vez("https://archive.org")
        try:
            r = self._pedir(f"https://archive.org/wayback/available?url={alvo}", (CONEXAO, 30))
            if r.status_code == 200:
                snap = (r.json().get("archived_snapshots") or {}).get("closest") or {}
                if snap.get("available") and snap.get("status") == "200":
                    return re.sub(r"/web/(\d+)/", r"/web/\1id_/", snap["url"], count=1)
        except (requests.RequestException, ValueError):
            pass
        self._vez("https://archive.org")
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

    def get(self, url, assinado=False):
        """`assinado`: endereço temporário que uma página aberta, já conferida com o robots.txt dela, acabou de fornecer."""
        url = _normalizar_url(url)
        if not assinado and not self.permitido(url):
            raise Bloqueado(f"robots.txt bloqueia {url}")
        ultimo = None
        for i in range(self.tentativas):
            self._conferir_no_ar(url)
            if i:
                self._dormir(self._espera(i - 1, getattr(ultimo, "response", None)))
            self._vez(url)
            try:
                r = self._pedir(url, (CONEXAO, 60))
                if r.status_code not in (429, 503):
                    self._respondeu(url)        # erro de uma página (404, 500) não é o site pedindo calma
                r.raise_for_status()
                return r
            except requests.HTTPError as exc:
                ultimo = exc
                codigo = exc.response.status_code if exc.response is not None else 0
                if 400 <= codigo < 500 and codigo not in (408, 429):
                    raise           # 404/403...: repetir não ajuda, e cada tentativa espera
                if codigo in (429, 503):
                    self._mais_devagar(url)
            except requests.RequestException as exc:
                ultimo = exc
                self._nao_respondeu(url)
        raise ultimo

    def baixar_pdf(self, url, destino, usar_arquivo=True):
        """Baixa (ou reaproveita) o PDF e devolve o sha256. Valida a assinatura %PDF.

        Se o original der 404/410, tenta o Internet Archive (`baixar_do_arquivo`)."""
        destino = Path(destino)
        if not (destino.exists() and destino.stat().st_size):
            try:
                fonte = FONTES.get(urlparse(url).netloc)
                self._salvar(url, destino, fonte(self, url) if fonte else self.get(url).content)
            except requests.HTTPError as exc:
                codigo = exc.response.status_code if exc.response is not None else 0
                if not usar_arquivo or codigo not in (404, 410):
                    raise
                return self.baixar_do_arquivo(url, destino, exc)
        return sha256_arquivo(destino)

    def baixar_do_arquivo(self, url, destino, erro):
        """O PDF pela cópia do arquivo da web; sem cópia, levanta `erro` (o 404 do original). Deixa ao lado do PDF um
        `.arquivado` com a URL usada (proveniência: o conteúdo não veio do site da banca)."""
        copia = self._do_arquivo(url)
        if copia is None:
            raise erro
        conteudo, origem = copia
        self._salvar(url, destino, conteudo)
        destino.with_name(destino.name + ".arquivado").write_text(origem, encoding="utf-8")
        return sha256_arquivo(destino)

    @staticmethod
    def _salvar(url, destino, conteudo):
        if not conteudo.startswith(b"%PDF"):
            raise RuntimeError(f"{url} não devolveu um PDF")
        destino.parent.mkdir(parents=True, exist_ok=True)
        parcial = destino.with_name(destino.name + ".parcial")
        parcial.write_bytes(conteudo)           # grava e renomeia: queda no meio não deixa PDF truncado
        parcial.replace(destino)


def sha256_arquivo(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()
