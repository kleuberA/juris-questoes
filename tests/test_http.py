"""Camada de rede: recuo com jitter, Retry-After e fallback para o Internet Archive (sem rede real)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

from provas.core.http import Cliente


def _resposta(status=200, conteudo=b"", json=None, headers=None):
    r = requests.Response()
    r.status_code = status
    r._content = conteudo
    r.headers.update(headers or {})
    if json is not None:
        r.json = lambda: json
    return r


class Espera(unittest.TestCase):
    def test_retry_after_manda(self):
        c = Cliente(delay=1)
        self.assertEqual(c._espera(0, _resposta(429, headers={"Retry-After": "7"})), 7)

    def test_retry_after_tem_teto(self):
        c = Cliente(delay=1)
        self.assertEqual(c._espera(0, _resposta(503, headers={"Retry-After": "99999"})), 120)

    def test_recuo_exponencial_com_jitter(self):
        c = Cliente(delay=2)
        for t in (0, 1, 2):
            e = c._espera(t)
            self.assertGreaterEqual(e, 2 * 2 ** t * 0.5)
            self.assertLessEqual(e, 2 * 2 ** t * 1.5)


class Arquivo(unittest.TestCase):
    def setUp(self):
        self.c = Cliente(delay=0)

    def test_usa_a_api_de_disponibilidade_e_pede_os_bytes_originais(self):
        snap = {"archived_snapshots": {"closest": {"available": True, "status": "200",
                                                  "url": "http://web.archive.org/web/20200101000000/http://x/a.pdf"}}}
        with mock.patch.object(self.c.session, "get", return_value=_resposta(200, json=snap)):
            self.assertEqual(self.c.arquivado("http://x/a.pdf"),
                             "http://web.archive.org/web/20200101000000id_/http://x/a.pdf")

    def test_cai_para_o_cdx_quando_a_api_vem_vazia(self):
        respostas = [_resposta(200, json={"archived_snapshots": {}}),
                     _resposta(200, json=[["timestamp"], ["20190505"]])]
        with mock.patch.object(self.c.session, "get", side_effect=respostas):
            self.assertEqual(self.c.arquivado("http://x/a.pdf"), "https://web.archive.org/web/20190505id_/http://x/a.pdf")

    def test_sem_copia_devolve_none(self):
        respostas = [_resposta(200, json={"archived_snapshots": {}}), _resposta(200, json=[["timestamp"]])]
        with mock.patch.object(self.c.session, "get", side_effect=respostas):
            self.assertIsNone(self.c.arquivado("http://x/a.pdf"))

    def test_baixar_pdf_404_usa_o_arquivo_e_registra_a_origem(self):
        erro = requests.HTTPError(response=_resposta(404))
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(self.c, "get", side_effect=[erro, _resposta(200, b"%PDF-1.4 ok")]), \
                mock.patch.object(self.c, "arquivado", return_value="https://web.archive.org/web/1id_/http://x/a.pdf"):
            destino = Path(d) / "a.pdf"
            self.c.baixar_pdf("http://x/a.pdf", destino)
            self.assertTrue(destino.read_bytes().startswith(b"%PDF"))
            self.assertIn("web.archive.org", destino.with_name("a.pdf.arquivado").read_text())

    def test_arquivo_da_web_vai_por_https(self):
        # regressão: a API devolve http:// e a porta 80 do arquivo da web não respondia (ConnectTimeout em cada prova)
        pedidos = []
        with mock.patch.object(self.c, "_pedir", side_effect=lambda u, t: pedidos.append(u) or _resposta(200, b"%PDF")):
            self.c.get("http://web.archive.org/web/1id_/http://x/a.pdf")
        self.assertEqual(pedidos[-1], "https://web.archive.org/web/1id_/http://x/a.pdf")

    def test_arquivo_fora_do_ar_e_temporario_e_nao_e_procurado_de_novo_em_seguida(self):
        from provas.core.http import ArquivoForaDoAr, temporario
        sumiu = requests.HTTPError(response=_resposta(404))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(self.c, "get", side_effect=sumiu), \
                mock.patch.object(self.c, "_pedir", side_effect=requests.ConnectTimeout()) as rede:
            for _ in range(3):
                with self.assertRaises(ArquivoForaDoAr) as e:
                    self.c.baixar_pdf("http://x/a.pdf", Path(d) / "a.pdf")
            self.assertTrue(temporario(e.exception))
            self.assertEqual(rede.call_count, 2)        # só a primeira prova perguntou (API e índice)
        self.assertFalse(temporario(sumiu))

    def test_baixar_pdf_404_sem_copia_continua_falhando(self):
        erro = requests.HTTPError(response=_resposta(404))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(self.c, "get", side_effect=erro), \
                mock.patch.object(self.c, "arquivado", return_value=None):
            with self.assertRaises(requests.HTTPError):
                self.c.baixar_pdf("http://x/a.pdf", Path(d) / "a.pdf")

    def test_erro_que_nao_e_404_nao_consulta_o_arquivo(self):
        erro = requests.HTTPError(response=_resposta(403))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(self.c, "get", side_effect=erro), \
                mock.patch.object(self.c, "arquivado") as arq:
            with self.assertRaises(requests.HTTPError):
                self.c.baixar_pdf("http://x/a.pdf", Path(d) / "a.pdf")
            arq.assert_not_called()


if __name__ == "__main__":
    unittest.main()
