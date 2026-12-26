"""Regressões da auditoria: cada teste cobre um bug real encontrado (ou o que protege uma fonte nova)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

from provas.core import extrator_oab as oab
from provas.core import pdf as pdfmod
from provas.core.db import Banco
from provas.core.http import Cliente, _normalizar_url
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.enrich.juridica import classificar
from provas.lote import ResumoConcurso, imprimir_relatorio

NL = chr(10)


# --------------------------------------------------------------- gabarito ---
def _gab(blocos):
    """Texto de gabarito no formato do PDF: números e letras em fluxo, uma seção por bloco."""
    return "\n".join(blocos)


class GabaritoOab(unittest.TestCase):
    def secao(self, titulo, letras):
        n = "\n".join(str(i + 1) for i in range(len(letras)))
        return f"{titulo}\n{n}\n" + "\n".join(letras) + "\n"

    def test_secao_prova_n_e_asterisco_anulada(self):
        letras = ["A", "B", "*", "D"] * 20
        texto = self.secao("EXAME - PROVA  1", letras) + self.secao("EXAME - PROVA  2", ["C"] * 80)
        texto += "TABELA DE CORRESPONDÊNCIA DE QUESTÕES\nTipo 1 e sua correspondência nos tipos 2, 3 e 4.\n1 4 3 5"
        r = oab.parse_gabarito(texto)
        self.assertEqual(sorted(r), ["1", "2"])
        self.assertEqual(len(r["1"]), 80)
        self.assertEqual(r["1"][3], "ANULADA")           # "*" = Questão anulada
        self.assertEqual(r["2"][1], "C")

    def test_legenda_do_asterisco_nao_vira_resposta(self):
        texto = self.secao("EXAME - PROVA TIPO  1", ["A"] * 79 + ["*"]) + "\n* Questão anulada\n"
        self.assertEqual(len(oab.parse_gabarito(texto)["1"]), 80)

    def test_gabarito_so_em_tabela_de_correspondencia(self):
        linhas = "\n".join(f"{i} {i + 1} {i + 2} {i + 3} {'ABCD'[i % 4]}" for i in range(1, 81))
        texto = "GABARITOS PRELIMINARES\nTABELA DE CORRESPONDÊNCIA DE QUESTÕES\n" + linhas
        r = oab.parse_gabarito(texto)
        self.assertEqual(len(r["1"]), 80)
        self.assertEqual(r["1"][1], "B")


class ParseProva(unittest.TestCase):
    def prova(self, n=12, com_paginas=True):
        partes = []
        for i in range(1, n + 1):
            partes.append(f"Questão {i}\nEnunciado da questão número {i} sobre direito.\n"
                          "A) primeira alternativa\nB) segunda alternativa\nC) terceira alternativa\n"
                          "D) quarta alternativa")
            if com_paginas and i % 3 == 0:
                partes.append(f"{i // 3}\nXVI EXAME DE ORDEM UNIFICADO – TIPO 03 – AMARELA")   # rodapé no FIM da página
        return "\n".join(partes)

    def test_numero_de_pagina_nao_vira_questao_e_rodape_no_fim_nao_corta_o_inicio(self):
        q = oab.parse_prova(self.prova(n=36))
        self.assertEqual([x["numero"] for x in q], list(range(1, 37)))
        self.assertTrue(all(len(x["alternativas"]) == 4 for x in q))

    def test_formato_misto_questao_por_extenso_so_nas_primeiras(self):
        """2010.2 (OAB): Questão 01..10 por extenso e o resto só com o número."""
        alts = NL.join(["A) a", "B) b", "C) c", "D) d"])
        partes = [NL.join([f"Questão {i:02d}", f"Enunciado {i} sobre direito civil.", alts]) for i in range(1, 11)]
        partes += [NL.join([str(i), f"Enunciado {i} sobre direito penal.", alts]) for i in range(11, 41)]
        q = oab.parse_prova(NL.join(partes))
        self.assertEqual([x["numero"] for x in q], list(range(1, 41)))

    def test_alternativa_que_cita_a_oab_nao_e_apagada_como_cabecalho(self):
        t = NL.join(["Questão 1", "Enunciado.", "A) uma",
                     "B) a seccional da Ordem dos Advogados do Brasil de qualquer estado.",
                     "C) outra", "D) mais uma", "Ordem dos Advogados do Brasil", ""])
        q = oab.parse_prova(t)
        self.assertEqual(sorted(q[0]["alternativas"]), ["A", "B", "C", "D"])
        self.assertIn("seccional", q[0]["alternativas"]["B"])
        self.assertNotIn("Ordem dos Advogados do Brasil", q[0]["alternativas"]["D"])   # o cabeçalho de verdade sai

    def test_marcador_duplicado_dd(self):
        t = self.prova(n=10, com_paginas=False).replace("D) quarta alternativa", "DD)) quarta alternativa")
        self.assertTrue(all(len(x["alternativas"]) == 4 for x in oab.parse_prova(t)))

    def test_espaco_nao_separavel(self):
        from provas.bancas.oab import _texto
        with mock.patch("provas.bancas.oab.texto_do_pdf", return_value=("Questão\xa01\nTIPO\xa001", "x")):
            self.assertEqual(_texto("x.pdf"), "Questão 1\nTIPO 01")


# ------------------------------------------------------------------- PDF ----
class LeitorDePdf(unittest.TestCase):
    def pdf_duas_colunas(self, caminho):
        import pymupdf
        doc = pymupdf.open()
        pg = doc.new_page(width=595, height=842)
        esq = ["Questão 1", "Texto da coluna da esquerda linha um", "Texto da coluna da esquerda linha dois"] * 6
        dire = ["Questão 2", "Texto da coluna da direita linha um", "Texto da coluna da direita linha dois"] * 6
        for i, (a, b) in enumerate(zip(esq, dire)):
            pg.insert_text((40, 80 + i * 18), a, fontsize=9)
            pg.insert_text((330, 80 + i * 18), b, fontsize=9)
            pg.insert_text((40, 80 + i * 18), a, fontsize=9)       # desenhado duas vezes (negrito simulado)
        pg.insert_text((150, 825), "EXAME DE ORDEM UNIFICADO RODAPE", fontsize=8)
        doc.save(caminho)

    def test_duas_colunas_sem_misturar_e_sem_duplicar(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.pdf"
            self.pdf_duas_colunas(str(p))
            t = pdfmod._texto_posicional(p)
            linhas = [l for l in t.split("\n") if l.strip()]
            esq = [i for i, l in enumerate(linhas) if "esquerda" in l]
            dire = [i for i, l in enumerate(linhas) if "direita" in l]
            self.assertTrue(max(esq) < min(dire), "coluna esquerda inteira antes da direita")
            self.assertTrue(all("esquerda" not in l or "direita" not in l for l in linhas))
            self.assertEqual(t.count("Texto da coluna da esquerda linha um"), 6)   # sem duplicatas
            self.assertIn("RODAPE", linhas[-1])                                     # rodapé fica no fim

    def test_cobertura_detecta_leitura_que_perdeu_texto(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.pdf"
            self.pdf_duas_colunas(str(p))
            completo = pdfmod._texto_posicional(p)
            self.assertGreater(pdfmod.cobertura(p, [completo]), 0.9)
            self.assertLess(pdfmod.cobertura(p, [completo[: len(completo) // 3]]), 0.6)

    def test_pdf_com_texto_em_duplicidade_vai_para_o_leitor_posicional(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.pdf"
            self.pdf_duas_colunas(str(p))
            self.assertGreater(pdfmod.razao_de_duplicidade(p), pdfmod.LIMIAR_DUPLICIDADE)
            self.assertEqual(pdfmod.texto_do_pdf(p)[1], "posicional")

    def test_pdf_normal_nao_usa_o_leitor_posicional(self):
        import pymupdf
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "n.pdf"
            doc = pymupdf.open()
            pg = doc.new_page()
            for i in range(30):
                pg.insert_text((50, 60 + i * 20), f"Linha numero {i} com texto comum de uma prova qualquer", fontsize=10)
            doc.save(str(p))
            self.assertLess(pdfmod.razao_de_duplicidade(p), pdfmod.LIMIAR_DUPLICIDADE)
            self.assertNotEqual(pdfmod.texto_do_pdf(p)[1], "posicional")

    def test_ligadura_perdida_e_reparada(self):
        self.assertEqual(pdfmod.reparar_ligaduras("a invesVgação dos fatos e a inves�gação"),
                         "a investigação dos fatos e a investigação")


# ------------------------------------------------------------------ http ----
class Resp:
    def __init__(self, codigo, texto=""):
        self.status_code, self.text, self.content = codigo, texto, texto.encode()

    def raise_for_status(self):
        if self.status_code >= 400:
            e = requests.HTTPError(f"{self.status_code}")
            e.response = self
            raise e


class ClienteHttp(unittest.TestCase):
    def cliente(self, respostas):
        c = Cliente(delay=0, tentativas=3)
        c.session = mock.Mock()
        c.session.get.side_effect = respostas
        return c

    def test_robots_com_5xx_nao_bloqueia_tudo(self):
        c = self.cliente([Resp(502), Resp(200, "ok")])      # robots.txt fora do ar; a página responde
        self.assertTrue(c.permitido("https://exemplo.org/a.pdf"))
        self.assertEqual(c.get("https://exemplo.org/a.pdf").text, "ok")

    def test_robots_403_proibe_e_robots_200_respeita_disallow(self):
        self.assertFalse(self.cliente([Resp(403)]).permitido("https://exemplo.org/a"))
        c = self.cliente([Resp(200, "User-agent: *\nDisallow: /privado/")])
        self.assertFalse(c.permitido("https://exemplo.org/privado/x.pdf"))
        self.assertTrue(c.permitido("https://exemplo.org/publico/x.pdf"))

    def test_404_nao_repete_tentativas(self):
        c = self.cliente([Resp(404, "x"), Resp(404, "x"), Resp(404, "x"), Resp(404, "x")])
        c._robots["https://exemplo.org"] = None
        with self.assertRaises(requests.HTTPError):
            c.get("https://exemplo.org/morto.pdf")
        self.assertEqual(c.session.get.call_count, 1)

    def test_5xx_repete(self):
        c = self.cliente([Resp(503), Resp(200, "ok")])
        c._robots["https://exemplo.org"] = None
        self.assertEqual(c.get("https://exemplo.org/a").text, "ok")
        self.assertEqual(c.session.get.call_count, 2)

    def test_http_vira_https_so_para_hosts_conhecidos(self):
        self.assertEqual(_normalizar_url("http://s.oab.org.br/a.pdf"), "https://s.oab.org.br/a.pdf")
        self.assertEqual(_normalizar_url("http://netstorage.fgv.br/a.pdf"), "http://netstorage.fgv.br/a.pdf")

    def test_pdf_so_aparece_no_destino_depois_de_completo(self):
        c = self.cliente([Resp(200, "%PDF-1.4 conteudo")])
        c._robots["https://exemplo.org"] = None
        with tempfile.TemporaryDirectory() as d:
            destino = Path(d) / "a.pdf"
            c.baixar_pdf("https://exemplo.org/a.pdf", destino)
            self.assertTrue(destino.exists())
            self.assertEqual(list(Path(d).glob("*.parcial")), [])


# -------------------------------------------------------------------- db ----
ALTS = ["Primeira alternativa bem distinta.", "Segunda alternativa bem distinta.",
        "Terceira alternativa bem distinta.", "Quarta alternativa bem distinta."]
ENUN = "Sobre a prescrição das obrigações no ordenamento, assinale a afirmativa correta entre as seguintes."


class BancoRegressoes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Banco(Path(self.tmp.name) / "t.db")
        self.db.upsert_banca("x", "X")
        self.db.upsert_concurso(Concurso("x:c", "x", "c", "C", "http://c"))

    def tearDown(self):
        self.db.fechar()
        self.tmp.cleanup()

    def imp(self, questoes, gab, extras=()):
        return self.db.importar_caderno(Caderno("x:c", "u", "sha", cargo="Único", tipo="1"), questoes, gab, extras)

    def q(self, alts=ALTS):
        return [QuestaoLida(1, ENUN, dict(zip("ABCD", alts)))]

    def test_reimportar_com_gabarito_corrigido_nao_diverge_do_antigo(self):
        r1 = self.imp(self.q(), {1: GabaritoItem("C")})            # leitura anterior, errada
        self.assertEqual(r1.status, "ok")
        r2 = self.imp(self.q(), {1: GabaritoItem("A")})            # gabarito corrigido
        self.assertEqual(r2.alertas, [], r2.alertas)
        letra = self.db.con.execute("SELECT letra FROM aplicacao").fetchone()[0]
        self.assertEqual(letra, "A")

    def test_resposta_que_nenhum_caderno_sustenta_mais_e_trocada(self):
        """TJ-RJ 2025: um cargo teve o gabarito de outro; corrigido, a resposta errada seguia gravada na questão."""
        def imp(cargo, letra):
            cad = Caderno("x:c", f"u{cargo}", "sha" + cargo, cargo=cargo, tipo="1", gabarito_situacao="preliminar")
            return self.db.importar_caderno(cad, self.q(), {1: GabaritoItem(letra)})
        imp("Analista", "D")                                        # errado
        self.assertIn("diverge", " ".join(imp("Contador", "A").alertas))
        for _ in range(2):
            ultimos = [imp("Analista", "A"), imp("Contador", "A")]
        self.assertEqual([r.alertas for r in ultimos], [[], []])
        self.assertEqual(self.db.con.execute("SELECT alt_correta_texto FROM questao").fetchone()[0], ALTS[0])
        self.assertIn("diverge", " ".join(imp("Analista", "B").alertas))       # sustentada por outro: continua avisando

    def test_alternativa_desenhada_marca_so_a_questao(self):
        vazias = QuestaoLida(1, ENUN, dict.fromkeys("ABCD", ""), imagens=["a.png"])
        r = self.imp([vazias, QuestaoLida(2, ENUN + " segunda", dict(zip("ABCD", ALTS)))],
                     {1: GabaritoItem("A"), 2: GabaritoItem("A")})
        self.assertEqual(r.status, "ok", r.alertas)
        self.assertEqual(self.db.con.execute("SELECT q.qa_status FROM aplicacao a JOIN questao q ON q.id = a.questao_id "
                                             "ORDER BY a.numero").fetchall()[0][0], "revisar")

    def test_reimportar_preserva_remocao_feita_a_mao(self):
        self.imp(self.q(), {1: GabaritoItem("A")})
        qid = self.db.con.execute("SELECT id FROM questao").fetchone()[0]
        self.db.con.execute("INSERT INTO questao_removida VALUES (?, 'manual', '')", (qid,))
        self.imp(self.q(), {1: GabaritoItem("A")})
        self.assertEqual(self.db.con.execute("SELECT COUNT(*) FROM questao_removida").fetchone()[0], 1)

    def test_alternativa_gigante_e_repetida_marcam_a_questao_sem_rebaixar_o_caderno(self):
        """Uma questão com defeito de leitura sai do export padrão, mas não leva o caderno junto."""
        qs = [QuestaoLida(1, ENUN, dict(zip("ABCD", [ALTS[0], ALTS[1], ALTS[2], "texto da questão seguinte " * 100]))),
              QuestaoLida(2, ENUN + " segunda", dict(zip("ABCD", [ALTS[0], ALTS[0], ALTS[2], ALTS[3]]))),
              QuestaoLida(3, ENUN + " terceira", dict(zip("ABCD", ALTS)))]
        r = self.imp(qs, {1: GabaritoItem("A"), 2: GabaritoItem("A"), 3: GabaritoItem("A")})
        self.assertEqual(r.status, "ok", r.alertas)
        self.assertTrue(any("mais de" in a for a in r.avisos), r.avisos)
        self.assertTrue(any("repetidas" in a for a in r.avisos), r.avisos)
        estados = dict(self.db.con.execute(
            "SELECT a.numero, q.qa_status FROM aplicacao a JOIN questao q ON q.id = a.questao_id").fetchall())
        self.assertEqual(estados, {1: "revisar", 2: "revisar", 3: "ok"})

    def test_alertas_extra_do_pipeline_marcam_revisar(self):
        r = self.imp(self.q(), {1: GabaritoItem("A")}, ["as questões cobrem só 40% das palavras do PDF"])
        self.assertEqual(r.status, "revisar")


# ---------------------------------------------------------------- jurídica --
class ClassificacaoJuridica(unittest.TestCase):
    def nivel(self, enun, disc=None, banca="fgv", cargos=(), alts=None):
        return classificar(enun, alts or {"A": "sim", "B": "não"}, disc, banca, cargos)[0]

    def test_oab_e_sempre_juridica(self):
        self.assertEqual(self.nivel("qualquer coisa", banca="oab"), "sim")

    def test_cita_norma_mesmo_sob_disciplina_nao_juridica(self):
        self.assertEqual(self.nivel("Sobre a Lei nº 12.215, de 2011, é correto afirmar:", "Raciocínio Lógico"), "sim")

    def test_disciplina_nao_juridica_sem_norma(self):
        self.assertEqual(self.nivel("Sejam f e g funções reais; calcule g(f(1)).", "Matemática"), "nao")

    def test_gramatica_nao_e_juridica_mesmo_em_cargo_juridico(self):
        e = "Assinale a frase em que o adjetivo concorda com o substantivo, segundo o texto 1 sobre o crime."
        self.assertEqual(self.nivel(e, None, cargos=["Juiz Substituto"]), "nao")

    def test_disciplina_juridica_sem_indicio_vai_para_revisar(self):
        self.assertEqual(self.nivel("A carne moída em natureza é obtida a partir de massas musculares.",
                                    "Noções de Direito Constitucional"), "revisar")


# ----------------------------------------------------------------- lote -----
class RelatorioDoLote(unittest.TestCase):
    def test_concurso_sem_cadernos_nao_aparece_como_ok_e_banca_toda_vazia_avisa(self):
        saida = []
        resumos = [ResumoConcurso("nova", f"c{i}", f"C{i}", "vazio", detalhe="NENHUM caderno coletado")
                   for i in range(3)]
        imprimir_relatorio(resumos, saida.append)
        texto = "\n".join(saida)
        self.assertNotIn("[ok]", texto)
        self.assertIn("ATENÇÃO", texto)


if __name__ == "__main__":
    unittest.main()


class Auditoria(unittest.TestCase):
    def test_auditar_acusa_defeito_sem_marca_e_aceita_o_marcado(self):
        from provas.auditoria import auditar
        with tempfile.TemporaryDirectory() as d:
            db = Banco(Path(d) / "t.db")
            db.upsert_banca("x", "X")
            db.upsert_concurso(Concurso("x:c", "x", "c", "C", "http://c"))
            ruim = QuestaoLida(1, ENUN, dict(zip("ABCD", [ALTS[0], ALTS[1], ALTS[2], "texto da seguinte " * 120])))
            boa = QuestaoLida(2, ENUN + " outra", dict(zip("ABCD", ALTS)))
            db.importar_caderno(Caderno("x:c", "u", "sha", cargo="Único", tipo="1"), [ruim, boa],
                                {1: GabaritoItem("A"), 2: GabaritoItem("A")})
            saida = []
            resultado, pior = auditar(Path(d) / "t.db", saida.append)
            self.assertEqual(pior, 0, "a questão ruim está marcada revisar: não conta como sem marca")
            self.assertEqual(sum(v["x"][0] for v in resultado.values()), 1)
            db.con.execute("UPDATE questao SET qa_status='ok'")       # simula defeito sem marca
            db.con.commit()
            _, pior = auditar(Path(d) / "t.db", saida.append)
            self.assertEqual(pior, 1)
            db.fechar()

    def test_ligadura_perdida_no_texto_guardado_segue_marcada(self):
        """A mesma questão veio de dois cadernos, um deles com a fonte defeituosa: a leitura boa substitui a ruim e, se o
        texto guardado ainda tem o defeito, a marca não sai."""
        from provas.auditoria import auditar
        ruim, boa = ENUN + " qxzVwpk importante", ENUN + " qualquer importante"
        gab = {1: GabaritoItem("A")}
        with tempfile.TemporaryDirectory() as d:
            db = Banco(Path(d) / "t.db")
            db.upsert_banca("x", "X")
            db.upsert_concurso(Concurso("x:c", "x", "c", "C", "http://c"))
            for url, texto in (("u1", ruim), ("u2", ruim)):
                db.importar_caderno(Caderno("x:c", url, url, cargo=url, tipo="1"),
                                    [QuestaoLida(1, texto, dict(zip("ABCD", ALTS)))], gab)
            db.con.execute("UPDATE questao SET qa_status='ok', qa_motivo=''")        # como estava num banco antigo
            self.assertEqual(db.marcar_defeitos_soltos(), 1)
            self.assertEqual(db.marcar_defeitos_soltos(), 0)
            self.assertEqual(auditar(Path(d) / "t.db", lambda *_: None)[1], 0)
            qid = db.con.execute("SELECT id FROM questao").fetchone()[0]
            db._marcar(qid, set())
            self.assertEqual(db.con.execute("SELECT qa_status FROM questao").fetchone()[0], "revisar")
            db._melhorar(qid, boa, None, dict(zip("ABCD", ALTS)), dict(zip("ABCD", range(4))), "n")
            db._marcar(qid, set())
            self.assertEqual(tuple(db.con.execute("SELECT enunciado, qa_status FROM questao").fetchone()), (boa, "ok"))
            db.fechar()

    def test_camel_case_de_codigo_nao_e_ligadura_perdida(self):
        from provas.core.pdf import ligaduras_perdidas
        self.assertEqual(ligaduras_perdidas("CREATE TABLE #VendaLivro (PrecoVenda DECIMAL); idVenda, ofVirtual"), 0)
        self.assertEqual(ligaduras_perdidas("a invesVgação e a cer\ufffddão"), 2)


class ClassificacaoJuridicaNormasEFalsosNegativos(unittest.TestCase):
    """Casos reais que o detector antigo marcava "não" e eram legislação (medidos no banco FGV)."""
    def nivel(self, enun, disc=None, **kw):
        return classificar(enun, {"A": "sim", "B": "não"}, disc, "fgv", (), kw.get("disciplina"))[0]

    def test_norma_com_sigla_de_orgao_entre_o_tipo_e_o_numero(self):
        for enun in ("De acordo com a Portaria MTP nº 1.467/2022, assinale a opção correta.",
                     "A Resolução CNPC nº 46/2021 dispõe sobre os planos de benefícios.",
                     "avalie, com base no Decreto Federal nº 70.274/1972, as afirmativas.",
                     "Segundo a Circular Susep nº 648/2021, a norma contábil prevê",
                     "A Instrução Normativa CBMSC nº 04/2024 estabelece procedimentos",
                     "Conforme a Resolução - RDC nº 275/2002 da Anvisa, o estabelecimento",
                     "A Lei de Diretrizes e Bases da Educação Nacional (LDB) tem sido atualizada"):
            regra = classificar(enun, {"A": "sim", "B": "não"}, None, "fgv", ())[2]
            self.assertIn(regra, ("cita_norma", "norma_so_mencionada"), enun)        # a norma foi vista; frase curta pode ficar em dúvida

    def test_numero_solto_nao_e_norma(self):
        for enun in ("Resolva o item 3 da lista e some 12 com 7.", "A resolução de problemas 3 exige cálculo.",
                     "O gráfico mostra a Lei de Ohm aplicada ao circuito."):
            self.assertNotEqual(self.nivel(enun), "sim", enun)

    def test_texto_sem_nenhum_sinal_e_dominio_desconhecido_nunca_vira_nao_por_exclusao(self):
        self.assertEqual(self.nivel("A cidade Alfa foi atingida por uma enchente nos meses de janeiro e fevereiro."),
                         "revisar")

    def test_civil_basico_nao_e_marcado_como_gramatica(self):
        enun = ("Maria, brasileira nata, casou-se com Pablo, de nacionalidade espanhola, no Reino do Bahrein, "
                "tendo comparecido ao cartório local; analise o texto 1.")
        self.assertNotEqual(self.nivel(enun), "nao")

    def test_termo_juridico_sem_norma_nao_vira_nao(self):
        self.assertEqual(self.nivel("João ajuizou ação em face de Maria perante o Juizado Especial Cível."), "sim")
        self.assertEqual(self.nivel("Sobre o crime de furto, assinale a correta.", "Língua Portuguesa"), "revisar")

    def test_disciplina_confirmada_fora_do_direito_vira_nao(self):
        d = {"id": "medicina", "grupo": "saude", "status": "ok", "origem": "cargo", "juridica": False}
        self.assertEqual(self.nivel("Paciente de 8 anos apresenta febre e tosse há três dias.", disciplina=d), "nao")

    def test_disciplina_confirmada_fora_do_direito_com_termo_forte_vai_para_revisao(self):
        d = {"id": "medicina", "grupo": "saude", "status": "ok", "origem": "cargo", "juridica": False}
        self.assertEqual(self.nivel("O paciente foi preso em flagrante por crime de lesão corporal.", disciplina=d),
                         "revisar")

    def test_disciplina_juridica_confirmada_e_sim(self):
        d = {"id": "direito_civil", "grupo": "direito", "status": "ok", "origem": "cabecalho", "juridica": True}
        self.assertEqual(self.nivel("João vendeu o imóvel a Pedro sem escritura.", disciplina=d), "sim")

    def test_disciplina_so_sugerida_nao_confirma_nao(self):
        d = {"id": "informatica", "grupo": "tecnologia", "status": "revisar", "origem": "conteudo", "juridica": False}
        self.assertEqual(self.nivel("A regulação da conduta do usuário na rede é fiscalizada por um órgão público.",
                                    disciplina=d), "revisar")


class ClassificacaoJuridicaDefeitosDeRegex(unittest.TestCase):
    def resultado(self, enun):
        return classificar(enun, {"A": "sim", "B": "não"}, None, "fgv", ())

    def test_n_maiusculo_e_norma(self):
        self.assertEqual(self.resultado("Segundo a Resolução COFEN Nº 736/2024, analise as afirmativas.")[2], "norma_so_mencionada")

    def test_pronome_suas_nao_e_o_sistema_suas(self):
        self.assertNotEqual(self.resultado("O administrador toma decisões e suas escolhas orientam a equipe.")[2],
                            "vocabulario_fraco")
        self.assertEqual(self.resultado("Os serviços do SUAS são organizados em níveis de proteção social.")[2],
                         "vocabulario_fraco")

    def test_s_a_em_balanco_nao_e_sinal_juridico(self):
        self.assertNotEqual(self.resultado("A Cia. C S.A. registrou o ativo imobilizado em 31/12/X1 pelo custo.")[2],
                            "vocabulario_fraco")
