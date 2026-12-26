import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas.bancas.base import BancaAdapter, ConcursoRef, Documento
from provas.bancas.fgv import slug_da_url, url_do_slug
from provas.bancas.oab import Oab
from provas.busca import buscar_ano, candidato, classificar_concurso, faltam_cargos, pendente
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso
from provas.pipeline import VERSAO_EXTRATOR, Politica, selecionar


def ref(slug, nome=None):
    return ConcursoRef(slug, nome or slug, "http://x/" + slug)


def prova(cargo, data, tipo="1"):
    return Documento("prova_objetiva", f"http://x/{cargo}-{tipo}-{data}.pdf", f"Tipo {tipo}", cargo,
                     caderno_tipo=tipo, data=data)


class TestSlug(unittest.TestCase):
    def test_ida_e_volta(self):
        for url in ("https://conhecimento.fgv.br/concursos/tjpb26",
                    "https://conhecimento.fgv.br/exames/cfc/2026.3",
                    "https://conhecimento.fgv.br/processoseletivo/inb2026"):
            self.assertEqual(url_do_slug(slug_da_url(url)), url)
        self.assertEqual(slug_da_url("https://conhecimento.fgv.br/concursos/tjpb26"), "tjpb26")
        # o último trecho sozinho colidiria entre CFC e EQT
        self.assertNotEqual(slug_da_url("https://conhecimento.fgv.br/exames/cfc/2026.1"),
                            slug_da_url("https://conhecimento.fgv.br/exames/cfceqt/2026.1"))


class TestAno(unittest.TestCase):
    def test_candidato_pelo_nome(self):
        self.assertTrue(candidato(ref("dnit23"), 2026))       # prova aplicada 3 anos depois do slug
        self.assertTrue(candidato(ref("fempar27"), 2026))     # processo seletivo do ano de ingresso
        self.assertTrue(candidato(ref("mpsp"), 2026))         # ano desconhecido: abre a página
        self.assertFalse(candidato(ref("tjam13"), 2026))

    def test_decide_pela_data_da_prova_nao_pelo_nome(self):
        r = ref("cpnu2", "Concurso Público Nacional Unificado 2")
        docs = [prova("Bloco 1", date(2025, 10, 6)),
                Documento("edital", "http://x/e.pdf", "Edital nº 273, de 2026", data=date(2026, 10, 5))]
        self.assertEqual(classificar_concurso(r, docs, 2026)[0], "nao")
        self.assertEqual(classificar_concurso(ref("dnit23"), [prova("Analista", date(2026, 3, 1))], 2026)[0], "sim")
        self.assertEqual(classificar_concurso(ref("tjpb26"), [], 2026)[0], "sem_prova")
        self.assertEqual(classificar_concurso(ref("x26"), [prova("A", None)], 2026)[0], "sem_data")

    def test_politica_filtra_cadernos_de_outro_ano(self):
        docs = [prova("Analista", date(2025, 11, 1)), prova("Técnico", date(2026, 2, 1)), prova("Juiz", None)]
        grupos = selecionar(docs, Politica(ano=2026))
        self.assertEqual(sorted(c for c, _ in grupos), ["Juiz", "Técnico"])


class Falso(BancaAdapter):
    id, nome = "falsa", "Falsa"

    def __init__(self, paginas):
        self.paginas = paginas

    def listar_concursos(self, cliente):
        return [ref(s) for s in self.paginas]

    def obter_concurso(self, cliente, slug):
        return ref(slug)

    def listar_documentos(self, cliente, r):
        return self.paginas[r.slug]

    def ler_caderno(self, doc, pdf, pasta_saida):
        raise AssertionError("modo --listar não baixa provas")

    def ler_gabarito(self, doc, cargo, textos):
        return {}


class TestBuscar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Banco(Path(self.tmp.name) / "p.db")

    def tearDown(self):
        self.db.fechar()
        self.tmp.cleanup()

    def test_listar_acha_so_o_ano(self):
        banca = Falso({"a26": [prova("A", date(2026, 5, 1))], "b24": [prova("B", date(2024, 5, 1))],
                       "c26": []})
        res = buscar_ano(banca, self.db, self.tmp.name, 2026, so_listar=True, log=lambda *_: None)
        self.assertEqual({(r.slug, r.status) for r in res}, {("a26", "listado"), ("c26", "vazio")})

    def test_oab_fica_de_fora(self):
        with self.assertRaises(SystemExit):
            buscar_ano(Oab(), self.db, self.tmp.name, 2026, so_listar=True, log=lambda *_: None)

    def test_pendente_ate_ter_gabarito_definitivo(self):
        self.db.upsert_banca("falsa", "Falsa")
        self.db.upsert_concurso(Concurso("falsa:a26", "falsa", "a26", "A", "http://x/a26"))
        self.assertTrue(pendente(self.db, "falsa:a26", 2026))          # nada coletado ainda
        cad = Caderno("falsa:a26", "http://x/p.pdf", "0" * 64, "Analista", data_aplicacao=date(2026, 5, 1),
                      gabarito_situacao="preliminar", extrator_versao=f"{VERSAO_EXTRATOR}-teste")
        self.db.importar_caderno(cad, [], {})
        self.assertTrue(pendente(self.db, "falsa:a26", 2026))          # só o preliminar
        self.db.con.execute("UPDATE caderno SET gabarito_situacao='definitivo', qa_status='ok'")
        self.assertFalse(pendente(self.db, "falsa:a26", 2026))
        self.db.con.execute("UPDATE caderno SET extrator_versao='v1-antigo'")      # lido antes das correções da 2.0
        self.assertTrue(pendente(self.db, "falsa:a26", 2026))
        self.db.con.execute("UPDATE caderno SET extrator_versao=?, qa_status='revisar'", (f"{VERSAO_EXTRATOR}-teste",))
        self.assertTrue(pendente(self.db, "falsa:a26", 2026))          # com defeito: o leitor novo pode salvar

    def _buscar(self, banca, **k):
        """Slugs coletados nesta rodada e quantas páginas foram abertas; a coleta é de mentira."""
        from unittest import mock
        from provas import busca
        from provas.lote import ResumoConcurso
        coletados, abertas = [], []
        listar = banca.listar_documentos

        def falsa(adapter, ref, db, *_, docs=None, **__):
            coletados.append(ref.slug)
            cid = f"falsa:{ref.slug}"
            db.upsert_banca("falsa", "Falsa")
            db.upsert_concurso(Concurso(cid, "falsa", ref.slug, "A", "u"))
            db.anotar_coleta(cid, "A", "objetiva", self.situacao)
            db.importar_caderno(Caderno(cid, docs[0].url, "0" * 64, "A", data_aplicacao=date(2026, 5, 1),
                                        gabarito_situacao=self.gabarito, extrator_versao=f"{VERSAO_EXTRATOR}-t"), [], {})
            db.con.execute("UPDATE caderno SET qa_status='ok'")
            return ResumoConcurso("falsa", ref.slug, "A", "coletado")
        with mock.patch.object(busca, "coletar_e_resumir", falsa), \
                mock.patch.object(banca, "listar_documentos", lambda c, r: abertas.append(r.slug) or listar(c, r)):
            busca.buscar_periodo(banca, self.db, self.tmp.name, {2026}, log=lambda *_: None, **k)
        return coletados, sorted(abertas)

    def test_repetir_a_busca_nao_rele_o_que_nao_mudou(self):
        banca = Falso({"a26": [prova("A", date(2026, 5, 1))], "z24": [prova("Z", date(2024, 5, 1))]})
        self.situacao, self.gabarito = "ok", "preliminar"
        self.assertEqual(self._buscar(banca), (["a26"], ["a26", "z24"]))
        # falta o definitivo: a página é aberta, mas os cadernos não são relidos; a de outro ano nem é aberta
        self.assertEqual(self._buscar(banca), ([], ["a26"]))
        banca.paginas["a26"].append(Documento("gabarito_def", "http://x/g.pdf", "Definitivo"))
        self.gabarito = "definitivo"
        self.assertEqual(self._buscar(banca), (["a26"], ["a26"]))           # saiu o definitivo
        self.assertEqual(self._buscar(banca), ([], []))                     # completo
        self.db.con.execute("UPDATE coleta_vista SET em = datetime('now', '-40 days')")
        self.assertEqual(self._buscar(banca), ([], ["a26", "z24"]))         # de tempos em tempos a página é conferida
        self.assertEqual(self._buscar(banca, refazer=True)[0], ["a26"])

    def test_download_que_falhou_por_rede_e_tentado_mesmo_com_a_pagina_igual(self):
        banca = Falso({"a26": [prova("A", date(2026, 5, 1))]})
        self.situacao, self.gabarito = "temporaria", "definitivo"
        self._buscar(banca)
        self.assertEqual(self._buscar(banca), (["a26"], ["a26"]))

    def test_arquivo_da_web_fora_do_ar_espera_um_dia(self):       # cada rodada insistia em endereços que não respondiam
        banca = Falso({"a26": [prova("A", date(2026, 5, 1))]})
        self.situacao, self.gabarito = "arquivo", "definitivo"
        self._buscar(banca)
        self.assertEqual(self._buscar(banca), ([], ["a26"]))
        self.db.con.execute("UPDATE coleta_vista SET em = datetime('now', '-25 hours')")
        self.assertEqual(self._buscar(banca), (["a26"], ["a26"]))

    def test_pagina_antiga_que_da_erro_nao_e_reaberta_toda_vez(self):
        from unittest import mock
        import requests
        from provas import busca

        class ComErro(Falso):
            def listar_documentos(self, cliente, r):
                if r.slug == "sumiu":
                    raise requests.HTTPError("500")
                return super().listar_documentos(cliente, r)
        banca = ComErro({"sumiu": [], "a26": [prova("A", date(2026, 5, 1))], "b26": []})
        self.situacao, self.gabarito = "ok", "definitivo"
        ano = lambda r: 2015 if r.slug == "sumiu" else 2026
        with mock.patch.object(busca, "ano_do_concurso", ano), mock.patch.object(busca, "candidato", lambda r, a: True):
            self.assertIn("sumiu", self._buscar(banca)[1])
            self.assertNotIn("sumiu", self._buscar(banca)[1])

    def test_resposta_dentro_do_enunciado_pede_releitura(self):
        from provas.busca import _resposta_no_enunciado
        from provas.core.models import GabaritoItem, QuestaoLida
        self.db.upsert_banca("falsa", "Falsa")
        self.db.upsert_concurso(Concurso("falsa:a26", "falsa", "a26", "A", "u"))
        for texto, relê in (("A Lei n.º 8.080/1990 trata do SUS e das ações de saúde.", False),
                            ("B0702396 - ERRADO | O uso de tecnologias digitais dispensa capacitação.", True)):
            self.db.importar_caderno(Caderno("falsa:a26", "u", "0" * 64, "A"),
                                     [QuestaoLida(1, texto, {"C": "Certo", "E": "Errado"})], {1: GabaritoItem("E")})
            self.assertEqual(_resposta_no_enunciado(self.db, "falsa:a26"), relê)

    def test_lista_de_resultados_nao_vira_caderno(self):        # cpnu2: 6 mil páginas de inscritos entre as provas
        import pymupdf
        from unittest import mock
        from provas import pipeline
        from provas.bancas.base import CadernoLido
        textos = {"r": "RESULTADO DA PROVA OBJETIVA\nInscrição Nome Nota\n1 Fulano 10", "d": "PROVA DISCURSIVA\nRedija um texto.",
                  "v": "PROVA OBJETIVA\nEste caderno traz também a prova discursiva."}
        docs = []
        for nome, texto in textos.items():
            with pymupdf.open() as d:
                d.new_page().insert_text((50, 60), texto)
                d.save(str(Path(self.tmp.name) / f"{nome}.pdf"))
            docs.append(prova(nome, date(2026, 5, 1)))
            docs[-1].url = f"http://x/{nome}.pdf"
        self.assertEqual([pipeline.outro_documento(Path(self.tmp.name) / f"{n}.pdf") for n in textos],
                         ["lista de resultados", "prova discursiva", None])
        self.db.upsert_banca("falsa", "Falsa")
        self.db.upsert_concurso(Concurso("falsa:a26", "falsa", "a26", "A", "u"))
        self.db.importar_caderno(Caderno("falsa:a26", "http://x/r.pdf", "0" * 64, "r"), [], {})      # ficou de versão anterior
        baixar = lambda cliente, doc, *_, **__: (Path(self.tmp.name) / doc.url.rsplit("/", 1)[1], "1" * 64)
        with mock.patch.object(pipeline, "_baixar", baixar), mock.patch.object(Falso, "ler_caderno", lambda *_: CadernoLido([], None)):
            pipeline.coletar(Falso({"a26": docs}), "a26", self.db, self.tmp.name, cliente=mock.Mock(), log=lambda *_: None)
        self.assertEqual([r[0] for r in self.db.con.execute("SELECT url_prova FROM caderno")], ["http://x/v.pdf"])
        self.assertFalse(faltam_cargos(self.db, "falsa:a26", docs, Politica()))

    def test_corrigir_gabarito_repete_ate_limpar_os_avisos_do_errado(self):
        from unittest import mock
        from provas import bancas, pipeline, vinculo
        self.db.upsert_banca("falsa", "Falsa")
        self.db.upsert_concurso(Concurso("falsa:a26", "falsa", "a26", "A", "u"))
        self.db.importar_caderno(Caderno("falsa:a26", "http://x/p.pdf", "0" * 64, "A"), [], {})
        self.db.con.execute("INSERT INTO coleta_vista (concurso_id, pedido, assinatura, situacao) "
                            "VALUES ('falsa:a26', 'p', 'a', 'completo')")
        avisos, vezes = ['["acerta só 3 de 29 questões cuja resposta já estava no banco por outros cargos"]', "[]", "[]"], []

        def coleta(*_):
            self.db.con.execute("UPDATE caderno SET qa_alertas=?", (avisos[len(vezes)],))
            vezes.append(1)
        with mock.patch.object(pipeline, "coletar", coleta), mock.patch.object(bancas, "adapter", lambda b: b), \
                mock.patch.object(vinculo, "_respostas", lambda *_: [("c", 1, str(len(vezes)))]), mock.patch("builtins.print"):
            vinculo.recoletar(self.db, self.tmp.name, [("recusar", "falsa:a26")], Politica(), None)
        self.assertEqual(len(vezes), 2)
        self.assertEqual(self.db.con.execute("SELECT COUNT(*) FROM coleta_vista").fetchone()[0], 0)

    def test_corrigir_gabarito_nao_rele_quando_nenhuma_resposta_mudou(self):
        from unittest import mock
        from provas import bancas, pipeline, vinculo
        self.db.upsert_banca("falsa", "Falsa")
        self.db.upsert_concurso(Concurso("falsa:a26", "falsa", "a26", "A", "u"))
        self.db.importar_caderno(Caderno("falsa:a26", "http://x/p.pdf", "0" * 64, "A"), [], {})
        self.db.con.execute("UPDATE caderno SET qa_alertas='[\"q50 diverge de outro caderno\"]'")
        vezes = []
        for mudam, esperado in ((0, 1), (1, 2)):        # a divergência é da própria prova: reler não a tira
            vezes.clear()

            def respostas(*_, mudam=mudam):
                return [("c", 1, "A" if len(vezes) < mudam else "B", "definitivo")]
            with mock.patch.object(pipeline, "coletar", lambda *_: vezes.append(1)), \
                    mock.patch.object(vinculo, "_respostas", respostas), \
                    mock.patch.object(bancas, "adapter", lambda b: b), mock.patch("builtins.print"):
                vinculo.recoletar(self.db, self.tmp.name, [("recusar", "falsa:a26")], Politica(), None)
            self.assertEqual(len(vezes), esperado)

    def test_cargo_que_falhou_por_rede_e_tentado_de_novo(self):
        import requests
        from unittest import mock
        from provas import pipeline
        docs = [prova("A", date(2026, 5, 1)), prova("B", date(2026, 5, 1))]
        docs[0].url, docs[1].url = "http://x/a.pdf", "http://x/b.pdf"
        sumiu = requests.HTTPError("404", response=requests.Response())
        sumiu.response.status_code = 404
        for erro, tenta in ((requests.ConnectTimeout("fora do ar"), True), (sumiu, False)):
            with mock.patch.object(pipeline, "_baixar", side_effect=erro):
                pipeline.coletar(Falso({"a26": docs}), "a26", self.db, self.tmp.name, cliente=mock.Mock(), log=lambda *_: None)
            self.assertEqual(faltam_cargos(self.db, "falsa:a26", docs, Politica()), tenta)
        self.db.con.execute("DELETE FROM coleta_cargo")         # banco de versão anterior, sem anotação
        self.assertTrue(faltam_cargos(self.db, "falsa:a26", docs, Politica()))


if __name__ == "__main__":
    unittest.main()
