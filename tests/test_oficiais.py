"""Leitor genérico, catálogo de provas oficiais e importação de PDFs próprios."""
import http.server
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import pymupdf
import requests

from provas.bancas import ADAPTERS
from provas.bancas.local import ProvaLocal
from provas.bancas.oficiais import catalogo, ler_gabarito_pdf, ler_prova
from provas.confianca import conferir_prova
from provas.core.db import Banco
from provas.core.gabarito_posicional import conferir, ler_trechos
from provas.core.http import PASTA_CERTS, Cliente
from provas.core.leitor import Linha, juntar, ler_itens, ler_questoes, ler_respostas, linhas_do_pdf, recortar
from provas.enrich import normas
from provas.pipeline import coletar, destino_pdf

GAB = "ABCDEABCDE"


def questoes(n, numero="{}.", alt="({})", letras="ABCDE"):
    linhas = []
    for i in range(1, n + 1):
        linhas += [f"{numero.format(i)} Sobre o tema {i}, assinale a alternativa correta."]
        linhas += [f"{alt.format(a)} opção {a} da questão {i}." for a in letras]
    return linhas


def pdf(caminho, paginas):
    """Cada página é uma lista de (x, y, texto)."""
    d = pymupdf.open()
    for itens in paginas:
        pg = d.new_page()
        for x, y, t in itens:
            pg.insert_text((x, y), t, fontsize=9)
    d.save(str(caminho))
    d.close()
    return caminho


class TestLeitor(unittest.TestCase):
    def test_estilos_de_numeracao(self):
        for numero, alt in (("{}.", "({})"), ("QUESTÃO {} –", "{})"), ("{})", "{})"), ("0{}.", "({})")):
            with self.subTest(numero=numero):
                qs = ler_questoes(questoes(6, numero, alt))
                self.assertEqual([q.numero for q in qs], list(range(1, 7)))
                self.assertTrue(all(len(q.alternativas) == 5 for q in qs))
        qs = ler_questoes([l.replace("(A)", "(a)").replace("(B)", "(b)").replace("(C)", "(c)").replace("(D)", "(d)")
                           for l in questoes(4, letras="ABCD")])
        self.assertEqual([len(q.alternativas) for q in qs], [4] * 4)

    def test_alternativas_lado_a_lado(self):                    # CNU 2024
        em_linha = ["(A) 20 (B) 45 (C) 55 (D) 60 (E) 70"]
        em_colunas = ["(A) um (D) quatro", "(B) dois (E) cinco", "(C) três"]
        partida = ["(A) 20 (B) 45 (C) 55", "(D) 60 (E) 70"]
        for alts in (em_linha, em_colunas, partida):
            L = questoes(5)
            L[13:18] = alts                                    # a questão 3
            qs = ler_questoes(L)
            self.assertEqual([len(q.alternativas) for q in qs], [5] * 5, alts)
        self.assertEqual(ler_questoes(L)[2].alternativas["D"], ["60"])
        L = questoes(5)
        L[12] += " como dizem (A) e (B) no texto"               # citação no enunciado não abre alternativa
        self.assertEqual([len(q.alternativas) for q in ler_questoes(L)], [5] * 5)

    def test_hifen_da_quebra_de_linha(self):
        self.assertEqual(juntar(["transporte interes\xad", "tadual de bem-", "estar"]), "transporte interestadual de bemestar")

    def test_lista_numerada_no_enunciado_nao_vira_questao(self):
        L = questoes(5)
        L[13:13] = ["Considere:", "1. primeiro item", "2. segundo item", "3. terceiro item", "4. quarto item"]
        qs = ler_questoes(L)
        self.assertEqual(len(qs), 5)
        self.assertIn("4. quarto item", qs[2].enunciado)

    def test_titulo_da_materia_vai_para_a_proxima_questao(self):
        L = questoes(4)
        L[12:12] = ["DIREITO CIVIL"]
        qs = ler_questoes(["DIREITO PENAL", *L])
        self.assertEqual([q.disciplina for q in qs], ["DIREITO PENAL"] * 2 + ["DIREITO CIVIL"] * 2)
        self.assertEqual(juntar(qs[1].alternativas["E"]), "opção E da questão 2.")

    def test_titulos_fora_da_lista_de_materias(self):
        # regressão (TJRJ 2025): "Formação Humanística" e "Sociologia do Direito" grudavam na alternativa E
        L = questoes(4)
        L[12:12] = ["Noções Gerais e Formação Humanística", "Sociologia do Direito"]
        qs = ler_questoes(L)
        self.assertEqual(juntar(qs[1].alternativas["E"]), "opção E da questão 2.")
        self.assertIn("Sociologia do Direito", qs[2].disciplina)

    def test_texto_base_vale_para_a_faixa_anunciada(self):
        L = questoes(5)
        L[6:6] = ["Leia o texto para responder às questões de 2 a 3.", "Era uma vez um contrato."]
        qs = ler_questoes(L)
        self.assertEqual([bool(q.apoio) for q in qs], [False, True, True, False, False])

    def test_gabarito_no_fim_nao_entra_na_ultima_alternativa(self):
        qs = ler_questoes([*questoes(4), "GABARITO", "1 - A 2 - B 3 - C 4 - D"])
        self.assertEqual(juntar(qs[-1].alternativas["E"]), "opção E da questão 4.")

    def test_hifen_repetido_na_quebra_de_linha(self):
        self.assertEqual(juntar(["As condutas tornam-", "-se irrelevantes"]), "As condutas tornam-se irrelevantes")
        self.assertEqual(juntar(["a imple-", "mentação da lei"]), "a implementação da lei")

    def test_recorte_sem_o_titulo_falha_em_vez_de_ler_outra_prova(self):
        self.assertEqual(recortar(["x", "Versão 1", "a", "FIM", "b"], ["VERSAO 1"], "fim"), ["a"])
        with self.assertRaises(ValueError):
            recortar(["x"], ["Versão 9"])

    def test_tabela_estreita_na_mesma_pagina_nao_vira_coluna(self):
        # regressão (TJSP 2022): a tabela do gabarito à direita fazia "(A)" receber o texto de "(B)"
        larga = "texto bem comprido que atravessa o meio da página inteira para valer como linha larga de verdade mesmo"
        itens, y = [], 60
        for i in range(1, 6):
            itens.append((50, y, f"{i}. Enunciado {i} {larga}"))
            for k, a in enumerate("ABCD", 1):
                itens += [(60, y + 12 * k, f"({a})"), (90, y + 12 * k, f"opção {a}{i} {larga if a in 'AC' else ''}")]
            y += 62
        for linha in range(6):
            itens += [(50 + 45 * c, y + 60 + 12 * linha, f"{linha * 10 + c} - A") for c in range(11)]
        with tempfile.TemporaryDirectory() as t:
            with pymupdf.open(str(pdf(Path(t) / "a.pdf", [itens]))) as d:
                qs = ler_questoes(linhas_do_pdf(d)[0])
        for q in qs:
            for a, v in q.alternativas.items():
                self.assertTrue(juntar(v).startswith(f"opção {a}{q.numero}"), (q.numero, a, v))

    def test_duas_colunas(self):
        def coluna(x, qs):
            return [(x, 60 + 11 * k, l + " mais palavras aqui") for k, l in enumerate(qs)]
        L = questoes(8)
        with tempfile.TemporaryDirectory() as t:
            with pymupdf.open(str(pdf(Path(t) / "a.pdf", [coluna(40, L[:24]) + coluna(320, L[24:])]))) as d:
                qs = ler_questoes(linhas_do_pdf(d)[0])
        self.assertEqual([q.numero for q in qs], list(range(1, 9)))
        self.assertTrue(all(len(q.alternativas) == 5 for q in qs))


class TestGabarito(unittest.TestCase):
    def test_arranjos(self):
        esperado = {i: a for i, a in enumerate(GAB, 1)}
        colunas = " ".join(f"{i} {GAB[i - 1]} {i + 5} {GAB[i + 4]}" for i in range(1, 6))
        blocos = "1 2 3 4 5 A B C D E 6 7 8 9 10 A B C D E"
        pares = "\n".join(f"{i:02} - {a}" for i, a in esperado.items())
        for texto in (colunas, blocos, pares):
            r, _ = ler_respostas(texto)
            self.assertEqual({n: g.letra for n, g in r.items()}, esperado)

    def test_marcas_de_anulacao(self):
        for marca in ("X", "*", "#", "N", "ANULADA"):
            r, _ = ler_respostas(f"1 A 2 {marca} 3 C 4 D 5 E 6 A")
            self.assertEqual((r[2].status, r[2].letra, r[3].letra), ("anulada", None, "C"), marca)

    def test_mais_de_uma_tabela_nao_escolhe_sozinho(self):
        texto = "CARGO X\n1 A 2 B 3 C 4 D 5 E 6 A\nCARGO Y\n1 E 2 D 3 C 4 B 5 A 6 E"
        r, motivo = ler_respostas(texto)
        self.assertEqual(r, {})
        self.assertIn("2 tabelas", motivo)
        self.assertEqual(ler_respostas(texto, ["cargo y"])[0][1].letra, "E")
        self.assertEqual(ler_respostas(texto.replace("CARGO X", "Tipo 1").replace("CARGO Y", "Tipo 2"), tipo="2")[0][1].letra, "E")
        self.assertEqual(ler_respostas(texto, ["cargo z"])[0], {})


class TestCatalogo(unittest.TestCase):
    def test_entradas_completas(self):
        slugs, urls = set(), set()
        for c in catalogo():
            self.assertIn(c["banca"], ADAPTERS)
            self.assertTrue(c["slug"].endswith(str(c["ano"])), c["slug"])
            self.assertGreaterEqual(c["ano"], 2019)
            chave = (c["banca"], c["slug"])
            self.assertNotIn(chave, slugs)
            slugs.add(chave)
            for p in c["provas"]:
                self.assertNotIn(p["url"], urls)
                urls.add(p["url"])
                self.assertRegex(p["url"], r"^https://")
                self.assertTrue(re.fullmatch(r"\d{4}-\d\d-\d\d", p["data"]))
                self.assertEqual(int(p["data"][:4]), c["ano"])
                self.assertIn(p["gabarito"]["situacao"], ("definitivo", "preliminar"))

    def test_adapter_lista_sem_rede(self):
        for banca in ("vunesp", "fundatec", "ibgp", "cesgranrio", "ibfc", "consulplan", "fapec", "funece", "propria"):
            a = ADAPTERS[banca]()
            for ref in a.listar_concursos(None):
                docs = a.listar_documentos(None, ref)
                provas = [d for d in docs if d.tipo_doc == "prova_objetiva"]
                self.assertTrue(provas)
                self.assertTrue(all(a.gabaritos_do_caderno(d, [g for g in docs if "gabarito" in g.tipo_doc])
                                    for d in provas))
                self.assertIsNotNone(a.montar_concurso(ref).orgao)

    def test_fragmento_usa_o_mesmo_arquivo(self):
        self.assertEqual(destino_pdf("x", "https://a/b.pdf#um"), destino_pdf("x", "https://a/b.pdf#dois"))


class TestCertoErrado(unittest.TestCase):
    """Cadernos de certo/errado (MPSC 2024) e de verdadeiro/falso (MPSC 2019)."""

    def test_numero_na_margem_e_comando(self):
        def linha(x, t):
            return Linha(t, x)
        itens = ler_itens([
            linha(50, "DIREITO CIVIL"), linha(50, "Com base no Código Civil, julgue os itens a seguir."),
            linha(50, "1 A capacidade civil plena"), linha(70, "2 anos depois do prazo é presumida."),       # número dentro do item
            linha(50, "2 O domicílio é o lugar da residência."),
            linha(50, "DIREITO PENAL"), linha(50, "Julgue o item a seguir."),
            linha(50, "3 O dolo é presumido."), linha(50, "4 A culpa exige previsão legal.")])
        self.assertEqual([q.numero for q in itens], [1, 2, 3, 4])
        self.assertEqual(juntar(itens[0].enunciado), "A capacidade civil plena 2 anos depois do prazo é presumida.")
        self.assertEqual([q.disciplina for q in itens], ["DIREITO CIVIL"] * 2 + ["DIREITO PENAL"] * 2)
        self.assertEqual(itens[1].apoio, "Com base no Código Civil, julgue os itens a seguir.")
        self.assertEqual([itens[2].apoio, itens[3].apoio], ["Julgue o item a seguir.", None])       # "o item": só um

    def test_texto_que_nao_se_entende_para_a_leitura(self):
        with self.assertRaises(ValueError):
            ler_itens([Linha("1 A posse que se prolonga", 50), Linha("sem oposição é mansa.", 50), Linha("2 O prazo é de dez anos.", 50)])

    def _verdadeiro_falso(self, ordinais=range(1, 25)):
        return [t for n in ordinais for t in (f"{n}ª QUESTÃO:", f"(   ) O enunciado numero {'abcdefghijklmnopqrstuvwxyz'[n - 1] * 3} trata do prazo.")]

    def test_parenteses_fora_de_ordem(self):
        self.assertEqual([q.numero for q in ler_itens(self._verdadeiro_falso())], list(range(1, 25)))
        with self.assertRaises(ValueError):
            ler_itens(self._verdadeiro_falso([*range(1, 22), 23, 22, 24]))

    def test_gabarito_v_f_com_nota_no_meio_e_conferencia(self):
        certo = {n: "VFFVF"[n % 5] for n in range(1, 41)}
        certo[7] = "ANULADA"
        with tempfile.TemporaryDirectory() as d:
            g, p = Path(d, "g.pdf"), Path(d, "p.pdf")
            linhas = [(60, 60, "GABARITO - PROVA MATUTINA")]
            for n in range(1, 33):
                linhas += [(60, 60 + 18 * n, str(n)), (90, 60 + 18 * n, certo[n] + ("1" if n == 3 else ""))]
            linhas += [(60, 700, "1 Publicação original, em 15/07/2019, constava como resposta certa F. Em 17/07/2019, foi"),
                       (60, 712, "retificado para V."), (60, 800, "30")]
            pdf(g, [linhas, [(x, 60 + 18 * (n - 32), t) for n in range(33, 41) for x, t in ((60, str(n)), (90, certo[n]))]
                    + [t for n in range(1, 26) for t in ((300, 60 + 18 * n, str(n)), (330, 60 + 18 * n, "VF"[n % 2]))]])
            v = ler_gabarito_pdf(g, ["PROVA MATUTINA"], None, 40, formato="certo_errado").respostas
            self.assertEqual({n: r.letra for n, r in v.items()}, {n: {"V": "C", "F": "E"}.get(c) for n, c in certo.items()})
            ok, outra, _ = conferir({n: (r.letra or "*", True) for n, r in v.items()}, ler_trechos(g))
            self.assertEqual((len(ok), outra), (40, {}))        # 33-40, na outra página, só valem emendadas às 1-32

            corpo = self._verdadeiro_falso()
            pdf(p, [[(60, 60 + 14 * k, t) for k, t in enumerate(corpo)]])
            qs, _, _ = ler_prova(p, Path(d), formato="certo_errado")
            self.assertEqual({q.numero: q.alternativas for q in qs}, {n: {"C": "Certo", "E": "Errado"} for n in range(1, 25)})
            r = conferir_prova(p, [(q.numero, "C", q.enunciado, "Certo", True) for q in qs])
            self.assertEqual(set(r.values()), {("ok", "ok")})

    def test_tabela_de_letras_nao_serve_para_certo_errado(self):
        with tempfile.TemporaryDirectory() as d:
            g = Path(d, "g.pdf")
            pdf(g, [[(60, 60 + 14 * n, f"{n} {'ABCDE'[n % 5]}") for n in range(1, 21)]])
            self.assertFalse(ler_gabarito_pdf(g, None, None, 20, formato="certo_errado").respostas)


class TestProvasDoMinisterioPublico(unittest.TestCase):
    def test_cabecalho_de_grupo_no_meio_da_alternativa(self):       # MPF: "- 5 -" e "GRUPO I" abrem toda página
        linhas = questoes(6, letras="ABCD")
        k = linhas.index("(D) opção D da questão 3.")
        linhas[k:k + 1] = ["(D) opção D", "- 5 -", "GRUPO I", "da questão 3."]
        qs = ler_questoes(["GRUPO I", *linhas])
        self.assertEqual(juntar(qs[2].alternativas["D"]), "opção D da questão 3.")
        self.assertIsNone(qs[3].apoio)

    def test_afirmativas_impressas_depois_das_alternativas(self):
        linhas = questoes(6, letras="ABCD")
        k = linhas.index("(D) opção D da questão 3.")
        linhas[linhas.index("3. Sobre o tema 3, assinale a alternativa correta.")] = "3. Consideradas as afirmativas abaixo, marque:"
        linhas[k + 1:k + 1] = ["I – A citação é obrigatória.", "II – O prazo é em dobro."]
        qs = ler_questoes(linhas)
        self.assertEqual(juntar(qs[2].enunciado),
                         "Consideradas as afirmativas abaixo, marque: I – A citação é obrigatória. II – O prazo é em dobro.")
        self.assertEqual(juntar(qs[2].alternativas["D"]), "opção D da questão 3.")

    def test_uma_letra_digitada_em_minuscula(self):                  # MPT 2024, questão 25
        linhas = questoes(6)
        linhas[linhas.index("(C) opção C da questão 3.")] = "(c) opção C da questão 3."
        qs = ler_questoes(linhas)
        self.assertEqual([len(q.alternativas) for q in qs], [5] * 6)
        self.assertEqual(juntar(qs[2].alternativas["C"]), "opção C da questão 3.")

    def test_quadrinho_de_marcar_e_nao_respondida(self):
        linhas = []
        for n in range(1, 7):
            linhas += [f"{n}. Sobre o tema {n}, assinale a alternativa correta.",
                       *(f"{a}{'' if n == 3 else ')'} ( ) opção {a} da questão {n}." for a in "abcd"), "e) Não respondida."]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "p.pdf")
            pdf(p, [[(60, 60 + 14 * k, t) for k, t in enumerate(linhas)]])
            qs, _, _ = ler_prova(p, Path(d))
        self.assertEqual([list(q.alternativas) for q in qs], [list("ABCD")] * 6)
        self.assertEqual(qs[2].alternativas["B"], "opção b da questão 3.")


class TestLeitorDaFunece(unittest.TestCase):
    def test_expoente_no_comunicado_nao_derruba_o_gabarito(self):
        r, motivo = ler_respostas("área de 1 m ² e 2 m ²\nGABARITO 1\n" + "\n".join(f"{i} {a}" for i, a in enumerate("ABCDEABCDE", 1)),
                                  ["GABARITO 1"], None, 10)
        self.assertEqual("".join(r[i].letra for i in range(1, 11)), "ABCDEABCDE", motivo)

    def test_pagina_de_linhas_curtas_segue_as_duas_colunas_do_caderno(self):
        import pymupdf
        cheia = "texto que enche a linha inteira da coluna do caderno"
        with pymupdf.open() as d:
            for p in range(4):
                pagina, curta = d.new_page(), p == 3
                for lado, x in enumerate((40, 310)):
                    y = 60
                    for k in range(3):
                        n = p * 6 + lado * 3 + k + 1
                        for linha in (f"{n:02d}. {'Quanto e' if curta else cheia}", *(f"{a}) {n}{a}" if curta else f"{a}) {cheia}" for a in "ABCD")):
                            pagina.insert_text((x, y), linha, fontsize=9)
                            y += 14
            qs = ler_questoes(linhas_do_pdf(d)[0])
        self.assertEqual([q.numero for q in qs], list(range(1, 25)))
        self.assertTrue(all(len(q.alternativas) == 4 for q in qs))


class TestSecaoERecurso(unittest.TestCase):
    TEXTO = "\n".join(["CARGO_01", *(f"{i} {a}" for i, a in enumerate("ABCDEABCDE", 1)),
                       "CARGO_02", *(f"{i} {a}" for i, a in enumerate("EDCBAEDCBA", 1))])

    def test_titulo_solto_nao_vira_uma_ancora_por_letra(self):
        for ancoras in ("CARGO_02", ["CARGO_02"]):
            r, motivo = ler_respostas(self.TEXTO, ancoras, None, 10)
            self.assertEqual("".join(r[i].letra for i in range(1, 11)), "EDCBAEDCBA", motivo)
        self.assertEqual(ler_respostas(self.TEXTO, "CARGO_07", None, 10)[0], {})

    def test_recurso_aceito_sem_resposta_publicada_fica_sem_letra(self):
        with tempfile.TemporaryDirectory() as t:
            g = pdf(Path(t) / "g.pdf", [[(50, 40 + 14 * i, x) for i, x in enumerate(self.TEXTO.split("\n"))]])
            r = ler_gabarito_pdf(g, ["CARGO_02"], None, 10, anuladas=[1], sem_resposta=[3]).respostas
        self.assertEqual((r[1].status, r[1].letra, r[2].letra, len(r)), ("anulada", None, "D", 9))
        self.assertNotIn(3, r)


class TestCertificadoIncompleto(unittest.TestCase):
    def test_repete_com_os_intermediarios_sem_desligar_a_verificacao(self):
        c, chamadas = Cliente(delay=0), []

        def get(url, timeout, verify=True):
            chamadas.append(verify)
            if verify is True:
                raise requests.exceptions.SSLError("unable to get local issuer certificate")
            return "ok"
        c.session.get = get
        self.assertEqual(c._pedir("https://exemplo", 1), "ok")
        self.assertTrue(chamadas[0] is True and chamadas[1])
        pacote = Path(chamadas[1]).read_bytes()
        for pem in PASTA_CERTS.glob("*.pem"):
            self.assertIn(pem.read_bytes().strip(), pacote)


@unittest.skipUnless(sys.platform == "linux" and shutil.which("openssl"), "usa o openssl e SSL_CERT_FILE do Linux")
class TestCertificadoDoSistema(unittest.TestCase):
    """Servidor com autoridade que só o sistema conhece (antivírus, raiz nova): era o erro "self signed certificate
    in certificate chain" ao baixar do MPRS no Windows."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.cert, chave = f"{t.name}/c.pem", f"{t.name}/k.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost", "-keyout", chave, "-out", self.cert],
                       check=True, capture_output=True)

        class Resposta(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *_):
                pass
        srv = http.server.ThreadingHTTPServer(("localhost", 0), Resposta)
        srv.handle_error = lambda *_: None
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.cert, chave)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.url = f"https://localhost:{srv.server_port}/"
        self.ambiente = {"NO_PROXY": "localhost", "no_proxy": "localhost"}

    def test_aceita_o_que_o_sistema_reconhece(self):
        with mock.patch.dict(os.environ, {**self.ambiente, "SSL_CERT_FILE": self.cert}):
            c = Cliente(delay=0)
            self.assertEqual(c._pedir(self.url, 5).text, "ok")
            self.assertEqual(list(c._modo.values()), ["sistema"])
            self.assertEqual(c._pedir(self.url, 5).text, "ok")

    def test_recusa_o_que_ninguem_reconhece(self):
        with mock.patch.dict(os.environ, self.ambiente):
            with self.assertRaisesRegex(requests.exceptions.SSLError, "certifi truststore"):
                Cliente(delay=0)._pedir(self.url, 5)


class TestImportarPdf(unittest.TestCase):
    def test_prova_e_gabarito_da_pessoa(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            L = questoes(10)
            prova = pdf(t / "prova.pdf", [[(50, 60 + 12 * k, l) for k, l in enumerate(L[i:i + 30])]
                                          for i in range(0, len(L), 30)])
            gab = pdf(t / "gab.pdf", [[(50, 60 + 12 * i, f"{i} - {'X' if i == 3 else a}") for i, a in enumerate(GAB, 1)]])
            db = Banco(t / "provas.db")
            for _ in range(2):      # importar de novo não duplica
                local = ProvaLocal("FCC", prova, "TRT 2 - Analista", 2024, "Analista", gab, n=10)
                res = coletar(local, local.slug, db, t, cliente=local.cliente(), log=lambda *_: None)
                self.assertTrue(res[0].ok, res)
            linhas = db.con.execute("SELECT letra, gabarito_status FROM aplicacao ORDER BY numero").fetchall()
            self.assertEqual(len(linhas), 10)
            self.assertEqual((linhas[0]["letra"], linhas[2]["gabarito_status"]), ("A", "anulada"))
            self.assertEqual(db.con.execute("SELECT nome FROM banca").fetchone()[0], "FCC")
            db.con.commit()
            db.fechar()
            normas.classificar_banco(t / "provas.db", log=lambda *_: None)
            db = Banco(t / "provas.db")     # banco novo: as etapas seguintes leem esta tabela mesmo sem lei baixada
            self.assertEqual(db.con.execute("SELECT COUNT(*) FROM norma_dispositivo").fetchone()[0], 0)
            db.fechar()


if __name__ == "__main__":
    unittest.main()
