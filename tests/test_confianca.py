"""O selo de confiança: a resposta só é "confirmada" quando foi achada de novo nos PDFs."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas import confianca, conferencia
from provas.bancas.base import AtosGabarito, BancaAdapter, Documento
from provas.bancas.oab import ler_comunicado, tabela_de_correspondencia
from provas.core import gabarito_posicional as gp
from provas.core import paralelo
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida, VinculoGabarito
from provas.pipeline import aplicar_atos, destino_pdf, promover_definitivo

TEMAS = ["prescrição", "licitação", "habeas corpus", "competência", "servidão", "falência", "tutela", "usucapião",
         "posse", "contrato", "sucessão", "herança", "adoção", "recurso", "apelação", "embargos", "execução", "penhora",
         "arresto", "sequestro", "fiança", "prisão", "inquérito", "denúncia"]
CERTAS = "ABCDDCBAABCDDCBABCDAADCB"


def pdf(caminho, paginas):
    import pymupdf
    caminho.parent.mkdir(parents=True, exist_ok=True)
    d = pymupdf.open()
    for itens in paginas:
        p = d.new_page()
        for x, y, t in itens:
            p.insert_text((x, y), t, fontsize=9)
    d.save(str(caminho))


def questoes():
    return [QuestaoLida(i, f"Sobre {t} no direito brasileiro, assinale a afirmativa correta do caso {i}.",
                        {a: f"Resposta {a} referente ao instituto {t}" for a in "ABCD"}) for i, t in enumerate(TEMAS, 1)]


def pagina_da_prova(qs, troca=None):
    paginas = []
    for k in range(0, len(qs), 6):
        itens, y = [], 40
        for q in qs[k:k + 6]:
            itens.append((40, y, f"{q.numero}. {q.enunciado}"))
            for a in "ABCD":
                y += 14
                rotulo = (troca or {}).get((q.numero, a), a)
                itens.append((50, y, f"({rotulo}) {q.alternativas[a]}"))
            y += 26
        paginas.append(itens)
    return paginas


def tabela(certas):
    itens = []
    for i, c in enumerate(certas):
        x, y = 40 + 22 * (i % 12), 80 + 40 * (i // 12)
        itens += [(x, y, str(i + 1)), (x, y + 14, c)]
    return [itens]


class Selo(unittest.TestCase):
    def montar(self, guardadas=CERTAS, no_pdf=CERTAS, situacao="definitivo", troca=None, sem_pdf=False, anuladas=()):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name)
        db = Banco(data / "provas.db")
        self.addCleanup(db.fechar)
        db.upsert_banca("fgv", "FGV")
        db.upsert_concurso(Concurso("fgv:x", "fgv", "x", "X", "http://x"))
        qs = questoes()
        cad = Caderno("fgv:x", "http://x/prova.pdf", "0" * 64, "Analista", data_aplicacao=date(2025, 1, 5),
                      url_gabarito="http://x/gab.pdf", gabarito_situacao=situacao)
        db.importar_caderno(cad, qs, {i: GabaritoItem(None, "anulada") if i in anuladas else GabaritoItem(c)
                                      for i, c in enumerate(guardadas, 1)})
        db.con.commit()
        conferencia_tabelas(data / "provas.db")
        pasta = data / "raw" / "fgv" / "x" / "pdfs"
        if not sem_pdf:
            pdf(destino_pdf(pasta, "http://x/prova.pdf"), pagina_da_prova(qs, troca))
            pdf(destino_pdf(pasta, "http://x/gab.pdf"), tabela(no_pdf))
        self.db, self.data = db, data
        return confianca.executar(data / "provas.db", data, log=lambda *a: None)

    def selo(self, numero):
        r = self.db.con.execute("""SELECT c.selo, c.motivos FROM questao_confianca c JOIN aplicacao a USING (questao_id)
                                   WHERE a.numero = ?""", (numero,)).fetchone()
        return r[0], json.loads(r[1])

    def test_resposta_achada_de_novo_nos_dois_pdfs_e_confirmada(self):
        contagem, _ = self.montar()
        self.assertEqual(contagem["confirmada"], len(TEMAS))

    def test_letra_guardada_errada_e_denunciada(self):
        self.montar(guardadas="B" + CERTAS[1:])
        self.assertEqual(self.selo(1), ("conferir", ["gabarito_diverge"]))
        self.assertEqual(self.selo(2), ("conferir", ["gabarito_nao_relido"]))    # uma divergência segura o caderno inteiro

    def test_anulada_no_pdf_mas_guardada_com_letra_vai_para_conferir(self):
        self.montar(no_pdf=CERTAS[:4] + "*" + CERTAS[5:])
        self.assertEqual(self.selo(5), ("conferir", ["gabarito_diverge"]))

    def test_alternativa_com_outra_letra_no_pdf_da_prova(self):
        self.montar(troca={(3, "C"): "D", (3, "D"): "C"})
        self.assertEqual(self.selo(3), ("conferir", ["letra_diverge"]))

    def test_gabarito_so_preliminar_nao_e_confirmada(self):
        contagem, _ = self.montar(situacao="preliminar")
        self.assertEqual((contagem["confirmada"], contagem["preliminar"]), (0, len(TEMAS)))

    def test_sem_os_pdfs_nada_e_confirmado(self):
        contagem, motivos = self.montar(sem_pdf=True)
        self.assertEqual(contagem["confirmada"], 0)
        self.assertEqual(motivos, {"sem_pdf": len(TEMAS)})

    def test_anulada_por_ato_a_parte_nao_diverge(self):
        self.montar(anuladas={7})
        self.assertEqual(self.selo(7), ("anulada", []))

    def test_decisao_do_usuario_muda_o_selo_na_hora(self):
        self.montar()
        ids = {n: self.db.con.execute("SELECT questao_id FROM aplicacao WHERE numero=?", (n,)).fetchone()[0] for n in (1, 2)}
        conferencia.conferir(self.db.con, {"ids": [ids[1]], "estado": "ok"})
        conferencia.conferir(self.db.con, {"ids": [ids[2]], "estado": "erro", "tipo": "gabarito"})
        self.assertEqual(self.selo(1), ("confirmada", ["voce_ok"]))
        self.assertEqual(self.selo(2), ("conferir", ["voce_erro"]))
        self.assertEqual(self.selo(3), ("confirmada", []))       # as outras não perdem o selo

    def test_exportar_leva_so_as_confirmadas(self):
        self.montar(troca={(3, "C"): "D", (3, "D"): "C"}, anuladas={7})
        saida = self.data / "q.jsonl"
        self.assertEqual(self.db.exportar_jsonl(saida), len(TEMAS) - 2)
        linhas = [json.loads(x) for x in saida.read_text(encoding="utf-8").splitlines()]
        self.assertEqual({x["confianca"] for x in linhas}, {"confirmada"})
        self.assertEqual(self.db.exportar_jsonl(saida, incluir_revisar=True), len(TEMAS))
        anulada = [x for x in map(json.loads, saida.read_text(encoding="utf-8").splitlines()) if x["confianca"] == "anulada"]
        self.assertEqual((anulada[0]["resposta_status"], anulada[0]["alt_correta_texto"]), ("anulada", None))

    def test_exportar_preliminares_so_quando_pedido(self):
        self.montar(situacao="preliminar")
        saida = self.data / "q.jsonl"
        self.assertEqual(self.db.exportar_jsonl(saida), 0)
        self.assertEqual(self.db.exportar_jsonl(saida, incluir_preliminares=True), len(TEMAS))

    def test_releitura_que_muda_a_resposta_derruba_o_selo(self):
        # a coleta pode ser interrompida antes da etapa dos selos: a resposta nova não sai com a prova da antiga
        self.montar()
        data, db = self.data, self.db
        cad = Caderno("fgv:x", "http://x/prova.pdf", "0" * 64, "Analista", data_aplicacao=date(2025, 1, 5),
                      url_gabarito="http://x/gab.pdf", gabarito_situacao="definitivo")
        reler = lambda certas: db.importar_caderno(cad, questoes(), {i: GabaritoItem(c) for i, c in enumerate(certas, 1)})
        exportadas = lambda: db.exportar_jsonl(data / "e.jsonl")
        self.assertEqual(exportadas(), 24)
        reler(CERTAS)
        self.assertEqual(exportadas(), 24)                  # nada mudou: o selo continua
        reler("B" + CERTAS[1:])
        self.assertEqual(exportadas(), 23)
        reler("".join("BCDA"["ABCD".index(c)] for c in CERTAS))
        self.assertEqual(exportadas(), 0)                   # nenhum selo de pé: não volta à regra de antes dos selos

    def test_filtros_da_tela(self):
        self.montar(troca={(3, "C"): "D", (3, "D"): "C"}, situacao="preliminar")
        def total(**f):
            return conferencia.questoes(self.db.con, f)["total"]
        self.assertEqual(total(selo="conferir"), 1)
        self.assertEqual(total(selo="conferir", prova="letra_diverge"), 1)
        self.assertEqual(total(gab="preliminar"), len(TEMAS))
        r = conferencia.resumo(self.db.con)
        self.assertEqual((r["selos"]["conferir"], r["selos"]["preliminar"]), (1, len(TEMAS) - 1))

    def test_so_confere_de_novo_o_que_mudou(self):
        self.montar()
        ditos = []
        confianca.executar(self.data / "provas.db", self.data, log=ditos.append)
        self.assertFalse([d for d in ditos if "conferindo" in d])


def conferencia_tabelas(caminho):
    from provas.servidor import garantir_tabela
    garantir_tabela(caminho)


class Posicional(unittest.TestCase):
    def test_trecho_curto_por_coincidencia_nao_vence_o_longo(self):
        guardadas = {i: (c, False) for i, c in enumerate(CERTAS, 1)}
        longo = {i: c for i, c in enumerate(CERTAS, 1)}
        longo[4] = "A"
        ok, div, _ = gp.conferir(guardadas, [{3: "C", 4: "D", 5: "D"}, longo])
        self.assertEqual(div, {4: "A"})
        self.assertNotIn(4, ok)


class Comunicados(unittest.TestCase):
    def test_anulacao_da_prova_objetiva(self):
        t = ("COMUNICADO. Após a análise dos recursos, a Banca decidiu pela anulação das questões de números 50 e 51 da "
             "prova objetiva, conforme caderno de prova tipo 1.")
        anuladas, recursos, vago = ler_comunicado(t)
        self.assertEqual((anuladas, recursos, vago), ({50, 51}, True, False))

    def test_anulacao_na_prova_pratica_nao_conta(self):
        t = "A Coordenação comunica a anulação da questão 3 da prova prático-profissional. Resultado da prova objetiva mantido."
        self.assertEqual(ler_comunicado(t)[0], set())

    def test_tabela_incompleta_e_recusada(self):
        linhas = [f"{i:03} {i % 60 + 1:03} {(i + 1) % 60 + 1:03} {(i + 2) % 60 + 1:03}" for i in range(1, 61)]
        inteira = "TABELA DE CORRESPONDÊNCIA\n" + "\n".join(linhas)
        self.assertEqual(len(tabela_de_correspondencia(inteira)), 60)
        self.assertEqual(tabela_de_correspondencia("TABELA DE CORRESPONDÊNCIA\n" + "\n".join(linhas[:-1])), {})

    def test_legenda_de_anulada_com_parenteses(self):
        from provas.core.extrator_oab import REGEX_LEGENDA_ANULADA
        for t in ("* Questão anulada", "(*) Questão anulada", "*) questão anulada"):
            self.assertTrue(REGEX_LEGENDA_ANULADA.search(t), t)


class TurnoNaPagina(unittest.TestCase):
    def test_turno_dito_so_no_alto_da_pagina(self):
        from provas.bancas.fgv import _turnos_da_pagina
        L = ["Provas aplicadas no dia 07/07/2024 - MANHÃ", "Contábil", "1", "A", "Provas aplicadas no dia 07/07/2024 - TARDE",
             "Contábil", "1", "B"]
        t = _turnos_da_pagina(L)
        self.assertEqual((t[2], t[6]), ("manha", "tarde"))


def doc(tipo, url, cargo="Analista"):
    return Documento(tipo, url, url, cargo=cargo)


class Atos(unittest.TestCase):
    def test_anula_guarda_a_letra_antiga_e_vira_definitivo(self):
        class B(BancaAdapterFalsa):
            def atos_posteriores(self, doc, docs, baixar):
                return AtosGabarito({2}, True, [])
        gab, situacao, alertas = aplicar_atos(B(), None, [], {1: GabaritoItem("A"), 2: GabaritoItem("B")}, "preliminar", None)
        self.assertEqual((gab[2].letra, gab[2].status, gab[2].letra_preliminar), (None, "anulada", "B"))
        self.assertEqual((gab[1].letra, situacao, alertas), ("A", "definitivo", []))

    def test_anulada_que_nao_existe_no_gabarito_gera_alerta_e_segue_preliminar(self):
        class B(BancaAdapterFalsa):
            def atos_posteriores(self, doc, docs, baixar):
                return AtosGabarito({99}, True, [])
        _, situacao, alertas = aplicar_atos(B(), None, [], {1: GabaritoItem("A")}, "preliminar", None)
        self.assertEqual(situacao, "preliminar")
        self.assertIn("99", alertas[0])


class Promocao(unittest.TestCase):
    PRELIM = {i: GabaritoItem(c) for i, c in enumerate(CERTAS, 1)}

    def promover(self, secoes, confianca="alta"):
        class B(BancaAdapterFalsa):
            def secoes_de_gabarito(self, doc, textos):
                return secoes
        v = VinculoGabarito(self.PRELIM, "Analista", 0.9, confianca=confianca)
        return promover_definitivo(B(), doc("prova_objetiva", "p"), self.PRELIM, v,
                                   [doc("gabarito_prelim", "gp"), doc("gabarito_def", "gd")], lambda g: "texto")

    def secao(self, **trocas):
        s = dict(self.PRELIM)
        for n, letra in trocas.items():
            s[int(n[1:])] = GabaritoItem(letra) if letra else GabaritoItem(None, "anulada")
        return s

    def test_acha_o_definitivo_e_registra_o_que_mudou(self):
        novas, url, titulo = self.promover([("Prova 1", self.secao(q1="C", q2=None)), ("Prova 2", {
            i: GabaritoItem("ABCD"[i % 4]) for i in self.PRELIM})])
        self.assertEqual((url, titulo), ("gd", "Prova 1"))
        self.assertEqual((novas[1].letra, novas[1].status, novas[1].letra_preliminar), ("C", "alterada", "A"))
        self.assertEqual((novas[2].status, novas[2].letra_preliminar), ("anulada", "B"))
        self.assertEqual(novas[3].status, "valido")

    def test_duas_secoes_parecidas_e_diferentes_nao_decide(self):
        self.assertIsNone(self.promover([("P1", self.secao(q1="C")), ("P2", self.secao(q2="C"))]))

    def test_vinculo_fraco_nao_promove(self):
        self.assertIsNone(self.promover([("P1", self.secao())], confianca="baixa"))


class BancaAdapterFalsa(BancaAdapter):
    id, nome = "falsa", "Falsa"
    listar_concursos = listar_documentos = obter_concurso = montar_concurso = ler_caderno = ler_gabarito = None


BancaAdapterFalsa.__abstractmethods__ = frozenset()


def dobro(x):
    return 2 * x


class Paralelo(unittest.TestCase):
    def test_mesma_ordem_e_mesmo_resultado(self):
        self.assertEqual(paralelo.mapear(dobro, range(500), minimo=10, bloco=7), [2 * x for x in range(500)])


class SegundaLeituraDosFormatosNovos(unittest.TestCase):
    def test_varias_provas_em_colunas_na_mesma_pagina(self):        # CNU 2024: "1- E", uma coluna por eixo, "Anulada"
        import tempfile
        from pathlib import Path
        import pymupdf
        from provas.core import gabarito_posicional as g
        blocos = ["ECEBADECBA" + "CADEBEBBDC" + "ADBCC*EECA", "CADCEACBAC" + "CABCEDAEEA" + "ABCEECEDBA"]
        with tempfile.TemporaryDirectory() as t, pymupdf.open() as d:
            pagina = d.new_page()
            for b, letras in enumerate(blocos):
                for n, letra in enumerate(letras, 1):
                    x, y = 80 + 100 * ((n - 1) // 10), 100 + 300 * b + 23 * ((n - 1) % 10)
                    pagina.insert_text((x, y), f"{n}-", fontsize=11)
                    pagina.insert_text((x + 22, y), "Anulada" if letra == "*" else letra, fontsize=11)
            d.save(str(Path(t) / "g.pdf"))
            trechos = g.ler_trechos(Path(t) / "g.pdf")
        for letras in blocos:
            guardadas = {n: (l, False) for n, l in enumerate(letras, 1)}
            self.assertEqual(g.conferir(guardadas, trechos)[0], set(guardadas))
            errada = {**guardadas, 3: ("A" if letras[2] != "A" else "B", False)}
            self.assertNotIn(3, g.conferir(errada, trechos)[0])

    def test_resposta_impressa_no_item_sem_codigo(self):            # AGSUS
        from provas.core.gabarito_posicional import _respostas_no_texto
        self.assertEqual(_respostas_no_texto("1 CORRETO | Texto. 2 ERRADO - ANULADO | Texto. 3 ERRADO | Texto."), [(1, "C"), (2, "*"), (3, "E")])
        self.assertEqual(_respostas_no_texto("4 B0702515 - ALTERADO PARA ERRADO | Texto."), [(4, "E")])
        self.assertEqual(_respostas_no_texto("ITEM 1 GABARITO: CERTO JULGUE O ITEM. Texto. ITEM 2 GABARITO: ANULADO x"), [(1, "C"), (2, "*")])
        self.assertEqual(_respostas_no_texto("o item 3 CORRETO segundo a banca"), [])


if __name__ == "__main__":
    unittest.main()
