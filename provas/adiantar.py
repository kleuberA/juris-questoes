"""Adianta em paralelo o que a coleta espera: páginas e PDFs (threads) e leitura dos cadernos (processos).

O banco continua sendo gravado por uma linha só, na ordem de sempre: aqui só se deixa pronto o que ela vai pedir. Por
isso o resultado é o mesmo da coleta em fila (tests/test_adiantar.py compara os dois bancos).

- Um grupo de threads POR SITE (`conexoes`): um site lento não segura os outros. O ritmo de cada site é do `Cliente`.
- Baixar não ocupa memória, então todos os concursos vão para a fila de uma vez; ler ocupa, então só os próximos
  `JANELA` concursos são lidos antes da hora.
- Ler PDF é conta pura: threads não ajudam em Python, processos sim (um por núcleo, menos o que grava o banco).
"""
import threading
from concurrent.futures import CancelledError, Future, ProcessPoolExecutor, ThreadPoolExecutor
from concurrent.futures import TimeoutError as Espera
from concurrent.futures.process import BrokenProcessPool

import requests

from .bancas import ADAPTERS
from .core.http import site
from .paralelo import CONTEXTO, ignorar_ctrl_c, nucleos

JANELA = 6


class PaginasGuardadas:
    """Cliente que não pede duas vezes a mesma página: dados do concurso e lista de documentos saem dela."""

    def __init__(self, cliente):
        self._cliente, self._paginas = cliente, {}

    def get(self, url):
        if url not in self._paginas:
            self._paginas[url] = self._cliente.get(url)
        return self._paginas[url]

    def __getattr__(self, nome):
        return getattr(self._cliente, nome)


def _ler_no_processo(banca, doc, caminho, saida):
    """Roda no processo auxiliar. O adapter preenche a capa do documento e pode guardar algo para o gabarito: volta junto."""
    from .pipeline import ler
    adapter = ADAPTERS[banca]()
    lido, alertas = ler(adapter, doc, caminho, saida)
    return lido, alertas, doc.capa, adapter.estado_da_leitura(doc)


class Adiantador:
    def __init__(self, cliente, conexoes=4, processos=None):
        self.cliente, self.conexoes = cliente, max(1, conexoes)
        self.processos = nucleos() if processos is None else processos
        self._sites, self._baixas, self._leituras = {}, {}, {}
        self._trava = threading.Lock()
        self._grupo = None

    def __enter__(self):
        return self

    def __exit__(self, tipo, *_):
        if tipo is not None:
            self.cliente.parar.set()        # Ctrl+C: quem está esperando a vez desiste na hora
        for g in [*self._sites.values(), *([self._grupo] if self._grupo else [])]:
            g.shutdown(wait=tipo is None, cancel_futures=True)

    def na_rede(self, url, f, *args):
        s = site(url)
        with self._trava:
            if s not in self._sites:
                self._sites[s] = ThreadPoolExecutor(1 if s == "archive.org" else self.conexoes, thread_name_prefix=s)
            return self._sites[s].submit(f, *args)

    @staticmethod
    def esperar(futuro):
        """O resultado (ou a exceção). Em fatias de 1 s: no Windows, uma espera sem prazo não atende o Ctrl+C."""
        while True:
            try:
                r = futuro.result(timeout=1)
            except Espera:
                if futuro.done() and isinstance(futuro.exception(), Espera):
                    raise
                continue
            if not isinstance(r, Future):
                return r
            futuro = r          # o original sumiu e a busca passou para a fila do arquivo da web

    # ------------------------------------------------------------- PDFs ---
    def baixar(self, doc, pasta):
        """Futuro de (caminho, sha256). Uma vez por arquivo: a falha também fica guardada, em vez de repetida a cada cargo."""
        from .pipeline import destino_pdf
        destino = destino_pdf(pasta, doc.url)
        if destino not in self._baixas:
            self._baixas[destino] = self.na_rede(doc.url, self._baixar, doc.url, destino)
        return self._baixas[destino]

    def _baixar(self, url, destino):
        try:
            return destino, self.cliente.baixar_pdf(url, destino, usar_arquivo=False)
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code not in (404, 410):
                raise
            erro = exc
        # outra fila: o arquivo da web é lento e não pode segurar os downloads do site da banca
        return self.na_rede("https://archive.org", lambda: (destino, self.cliente.baixar_do_arquivo(url, destino, erro)))

    # ---------------------------------------------------------- leitura ---
    def ler_depois(self, adapter, doc, pasta, saida):
        """Lê o caderno num processo auxiliar assim que o PDF chegar."""
        if self.processos < 1 or type(adapter) is not ADAPTERS.get(adapter.id) or (doc.url, saida) in self._leituras:
            return
        pronto = self._leituras[(doc.url, saida)] = Future()

        def chegou(baixa):
            try:
                r = baixa.result()
                if isinstance(r, Future):
                    r.add_done_callback(chegou)
                    return
                saida.mkdir(parents=True, exist_ok=True)
                with self._trava:
                    if self._grupo is None:
                        self._grupo = ProcessPoolExecutor(self.processos, mp_context=CONTEXTO, initializer=ignorar_ctrl_c)
                    leitura = self._grupo.submit(_ler_no_processo, adapter.id, doc, r[0], saida)
                leitura.add_done_callback(lambda f: pronto.set_result(f))
            except (Exception, CancelledError):     # sem PDF não há leitura; o erro aparece em `baixar`
                pronto.set_result(None)
        self.baixar(doc, pasta).add_done_callback(chegou)

    def ler(self, adapter, doc, caminho, saida):
        """(CadernoLido, alertas de fidelidade), do processo auxiliar ou lido aqui mesmo se ele não pôde."""
        from .pipeline import ler
        pronto = self._leituras.pop((doc.url, saida), None)
        if pronto is not None:
            try:
                r = self.esperar(pronto)
            except (BrokenProcessPool, CancelledError):     # um processo morreu (memória?): segue sem eles
                self.processos, r = 0, None
            if r is not None:
                lido, alertas, doc.capa, estado = r
                adapter.receber_leitura(doc, estado)
                return lido, alertas
        return ler(adapter, doc, caminho, saida)

    def esquecer(self, pasta):
        """O concurso foi gravado: solta o que era só dele."""
        for d in [d for d in self._baixas if d.is_relative_to(pasta)]:
            del self._baixas[d]
        for k in [k for k in self._leituras if k[1].is_relative_to(pasta)]:
            del self._leituras[k]
