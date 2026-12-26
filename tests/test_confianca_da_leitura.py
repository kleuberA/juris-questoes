"""Defeitos vistos ao ler à mão a coleta de 2026-12-26: número de tabela tomado por questão, sigla de outra matéria tomada por lei, "referida norma"
ligada à lei errada, artigo que a lei não tem e questão de Direito descartada."""
import sqlite3
import unittest

from provas import diagnostico
from provas.core import extrator_fgv
from provas.core.db import resposta_vazada
from provas.enrich import interpretacao, juridica, mapa
from provas.enrich.alinhamento import Sugestao, contestar, so_itens_certos
from provas.enrich.normas import detectar
from provas.enrich.texto_juridico import siglas_alheias
from tests.test_rodada_e_leituras import ComBanco


def questao(n, miolo="Assinale a opção correta."):
    return [str(n), miolo, *(f"({x}) resposta {x} da questão {n}." for x in "ABCDE"), ""]


class TestNumeroDeTabela(unittest.TestCase):
    def test_celula_de_tabela_nao_abre_questao(self):
        tabela = ["3", "Os carros foram contados por cor e câmbio:", "Preto", "4", "7", "Prateado", "5", "8", "", "A probabilidade é",
                  *(f"({x}) {i}/10." for i, x in enumerate("ABCDE", 1)), ""]
        linhas = [*questao(1), *questao(2), *tabela, *questao(4), *questao(5, "Pedro recebeu aviso prévio."), *questao(6)]
        q = extrator_fgv.parse_questoes(linhas)
        self.assertEqual([x["numero"] for x in q], [1, 2, 3, 4, 5, 6])
        self.assertIn("probabilidade", q[2]["enunciado"])
        self.assertEqual(q[2]["alternativas"]["A"], "1/10.")
        self.assertIn("aviso prévio", q[4]["enunciado"])
        self.assertEqual(q[4]["alternativas"]["A"], "resposta A da questão 5.")

    def test_denominador_entre_alternativas_nao_abre_questao(self):
        fracao = ["2", "A probabilidade é", "", "3", "", "(A) ", "8", "", "3", "", "(B) ", "7", "", "3", "", "(C) ", "5", "", "3", "", "(D) ", "4", "",
                  "3", "", "(E) ", "2", ""]
        q = extrator_fgv.parse_questoes([*questao(1), *fracao, *questao(3, "Um robô caminhou."), *questao(4)])
        self.assertEqual([len(x["alternativas"]) for x in q], [5, 5, 5, 5])
        self.assertIn("robô", q[2]["enunciado"])

    def test_dois_jogos_de_alternativas_sao_avisados(self):
        dupla = [*questao(2)[:-1], *questao(9)[1:]]
        q = extrator_fgv.parse_questoes([*questao(1), *dupla, *questao(3), *questao(4)])
        self.assertEqual([bool(x.get("misturada")) for x in q], [False, True, False, False])


class TestDefeitoGuardado(ComBanco):
    def test_justificativa_e_vizinha_de_questao_vazia_vao_para_revisao(self):
        self.gravar()
        con = self.db.con
        a, b, c = (r[0] for r in con.execute("SELECT questao_id FROM aplicacao ORDER BY numero LIMIT 3"))
        con.execute("UPDATE questao SET qa_status='ok', qa_motivo=''")
        con.execute("DELETE FROM alternativa WHERE questao_id=?", (a,))
        con.execute("UPDATE alternativa SET texto = texto || ' JUSTIFICATIVAS A - Errado. A lei exige.' WHERE questao_id=? AND ordem=0", (c,))
        con.commit()
        linhas, _ = diagnostico.gerar(self.caminho)
        vigias = {x.strip().split("  ")[-1]: int(x.split()[0]) for x in linhas if x.endswith(("entrega a resposta)", "sem alternativas"))}
        self.assertEqual(sorted(vigias.values()), [1, 1])
        self.assertEqual(self.db.marcar_defeitos_soltos(), 2)
        situacao = dict(con.execute("SELECT id, qa_status FROM questao"))
        self.assertEqual((situacao[b], situacao[c]), ("revisar", "revisar"))
        self.assertEqual(self.db.marcar_defeitos_soltos(), 0)

    def test_comentario_da_banca_guardado_sai_sem_mudar_a_questao(self):
        self.gravar()
        con = self.db.con
        a, b = (r[0] for r in con.execute("SELECT questao_id FROM aplicacao ORDER BY numero LIMIT 2"))
        limpo = con.execute("SELECT enunciado FROM questao WHERE id=?", (a,)).fetchone()[0]
        con.execute("UPDATE questao SET enunciado = enunciado || 'JUSTIFICATIVA - Certo. Está na lei.' WHERE id=?", (a,))
        con.execute("UPDATE questao SET texto_apoio = 'Só a lei cria tributo.<FimJust> Julgue os próximos itens.' WHERE id=?", (b,))
        con.commit()
        self.assertEqual(self.db.tirar_comentarios_da_banca(), 2)
        self.assertEqual(con.execute("SELECT enunciado FROM questao WHERE id=?", (a,)).fetchone()[0], limpo)
        self.assertEqual(con.execute("SELECT texto_apoio FROM questao WHERE id=?", (b,)).fetchone()[0], "Julgue os próximos itens.")
        self.assertEqual(self.db.tirar_comentarios_da_banca(), 0)

    def test_leis_com_artigo_faltando_aparecem_no_diagnostico(self):
        con = sqlite3.connect(":memory:")
        con.executescript("CREATE TABLE norma_dispositivo (norma_id, artigo); INSERT INTO norma_dispositivo VALUES ('lei:1:2000','1'), ('lei:1:2000','3-A'),"
                          "('lei:2:2000','1'), ('lei:2:2000','2'), ('ec:1:2000','156')")
        linhas = list(diagnostico._furos_nas_leis(con))
        self.assertIn("(1 de 2 leis", linhas[0])
        self.assertEqual([x.split() for x in linhas[1:]], [["1", "lei:1:2000:", "2"]])

    def test_justificativa_como_palavra_comum(self):
        self.assertFalse(resposta_vazada(["apresentar justificativas a quem pediu", "a justificativa: motivo do ato"]))


class TestSiglas(unittest.TestCase):
    def leis(self, texto):
        return set(detectar(texto, {}).normas)

    def test_sigla_de_outra_materia_nao_e_lei(self):
        for texto in ("De acordo com o CPC 01 (R1), o valor recuperável do ativo é o maior entre o valor justo e o valor em uso.",
                      "Os inibidores da ECA reduzem a angiotensina II e a pressão arterial.",
                      "No método PERT/CPM, o caminho crítico determina a duração do projeto."):
            self.assertEqual(self.leis(texto), set(), texto)

    def test_sigla_da_lei_continua(self):
        self.assertEqual(siglas_alheias("(Arts. 113, 187 e 422, do CC)"), set())
        self.assertIn("lei:13105:2015", self.leis("Segundo o art. 300 do CPC, a tutela de urgência será concedida pelo juiz ao autor da ação."))
        self.assertIn("lei:8069:1990", self.leis("Conforme o ECA, o adolescente que pratica ato infracional responde perante o juiz."))


class TestReferidaNorma(unittest.TestCase):
    def artigos(self, texto, alts=None):
        return {(d.norma_id, d.artigo) for d in detectar(texto, alts or {}).dispositivos}

    def test_lei_que_so_alterou_nao_e_a_citada_lei(self):
        texto = "Consoante a Lei de Improbidade Administrativa (Lei nº 8.429/1992, com as alterações introduzidas pela Lei nº 14.230/2021), José:"
        self.assertEqual(self.artigos(texto, {0: "o ato ilícito tipificado no Art. 9º da citada lei"}), {("lei:8429:1992", "9")})

    def test_orgao_com_barra_e_reconhecido(self):
        texto = "A pesquisa segue a Lei nº 14.133/2021 e a Instrução Normativa SEGES/ME nº 65/2021. Nos termos do art. 3º da referida norma:"
        self.assertEqual(self.artigos(texto), {("in:segesme:65:2021", "3")})

    def test_ato_nao_reconhecido_no_meio_deixa_em_duvida(self):
        texto = "A Lei nº 14.133/2021 foi regulamentada pelo Regulamento Geral de Compras. Segundo o art. 3º da referida norma:"
        d = detectar(texto, {}).dispositivos[0]
        self.assertNotEqual(d.status, "ok")


class RankingFixo:
    """Índice de mentira: devolve sempre os artigos dados para a alternativa certa."""
    def __init__(self, *artigos):
        self.artigos = artigos

    def ranking(self, *_):
        return [Sugestao("cf:1988", a, "bm25", 1.0) for a in self.artigos]


class TestConferenciaDoArtigo(unittest.TestCase):
    def transcricao(self, correta, da_resposta, enunciado="O Ministério Público é instituição permanente. Seus membros têm a garantia de"):
        lit = Sugestao("cf:1988", "127", "literal_enunciado", 0.9, trincas=20)
        self.assertEqual(lit.status, "ok")
        return contestar(lit, [Sugestao("cf:1988", "127", "bm25", 1.0)], RankingFixo(*da_resposta), enunciado, correta, {"cf:1988"}).status

    def test_resposta_que_aponta_outro_artigo_contesta_a_transcricao(self):
        longa = "vitaliciedade, após dois anos de exercício, não podendo perder o cargo senão por sentença"
        self.assertEqual(self.transcricao(longa, ["128", "95"]), "revisar")
        self.assertEqual(self.transcricao(longa, ["128", "127"]), "ok")
        self.assertEqual(self.transcricao("Errado", ["128"]), "ok")                                    # não diz nada do artigo
        self.assertEqual(self.transcricao("Apenas os itens I, II, III e V estão certos.", ["128"]), "ok")

    def test_artigo_que_a_lei_nao_tem_e_so_no_apoio(self):
        con = sqlite3.connect(":memory:")
        con.executescript("CREATE TABLE norma_dispositivo (norma_id, artigo); INSERT INTO norma_dispositivo VALUES ('lei:1:2000', '1'), ('lei:1:2000', '2');"
                          "CREATE TABLE questao_dispositivo (questao_id, norma_id, artigo, papel);"
                          "CREATE TABLE questao_norma_papel (questao_id, norma_id, papel);"
                          "INSERT INTO questao_norma_papel VALUES ('v','ce:goias','enunciado'), ('w','lei:1:2000','enunciado'), ('x','sumula:stf:1','enunciado'), ('z','ec:132:2023','enunciado');"
                          "INSERT INTO questao_dispositivo VALUES ('a','lei:1:2000','99','enunciado'), ('b','lei:1:2000','2','apoio'),"
                          "('c','lei:1:2000','2','apoio'), ('c','lei:1:2000','2','enunciado'), ('d','lei:2:2000','99','enunciado'),"
                          "('e','lei:1:2000','2','alternativa'), ('f','lei:1:2000','2','correta'), ('f','lei:1:2000','2','distrator')")
        linhas = {(q, n, a): ("citado", "ok", 0.9, 0) for q, n, a in
                  (("a", "lei:1:2000", "99"), ("b", "lei:1:2000", "2"), ("c", "lei:1:2000", "2"), ("d", "lei:2:2000", "99"), ("e", "lei:1:2000", "2"),
                   ("f", "lei:1:2000", "2"))}
        linhas |= {(q, "lei:1:2000", "2"): ("inferido_vizinho", "ok", 0.9, 0) for q in "vwxy"}
        linhas[("z", "cf:1988", "155")] = ("inferido_vizinho", "ok", 0.9, 0)
        self.assertEqual(mapa.duvidas(con, linhas), {("a", "lei:1:2000", "99"): "artigo_fora_da_lei",
                                                     ("b", "lei:1:2000", "2"): "so_no_texto_de_apoio",
                                                     ("e", "lei:1:2000", "2"): "resposta_desconhecida",
                                                     ("v", "lei:1:2000", "2"): "enunciado_cita_outra_lei"})

    def test_lei_sem_dono_e_lei_so_na_alternativa_errada(self):
        con = sqlite3.connect(":memory:")
        con.executescript("CREATE TABLE questao_norma_papel (questao_id, norma_id, papel); CREATE TABLE questao_norma_inferida (questao_id, norma_id);"
                          "CREATE TABLE norma_dispositivo (norma_id, artigo); CREATE TABLE questao_dispositivo (questao_id, norma_id, artigo, papel);"
                          "INSERT INTO questao_norma_papel VALUES ('a','lei:8429:1992','distrator'), ('b','lei:8429:1992','distrator'), ('c','lei:8429:1992','enunciado');"
                          "INSERT INTO questao_norma_inferida VALUES ('a','lei:8112:1990'), ('b','lei:8429:1992')")
        linhas = {(q, "lei:8429:1992", "17"): ("inferido_rerank", "ok", 0.9, 0) for q in "abc"}
        linhas[("d", "Lei Orgânica do Município Alfa", "123")] = ("citado", "ok", 0.9, 0)
        self.assertEqual(mapa.duvidas(con, linhas), {("a", "lei:8429:1992", "17"): "lei_so_na_errada",
                                                     ("d", "Lei Orgânica do Município Alfa", "123"): "lei_sem_dono"})

    def test_item_errado_nao_escolhe_o_artigo(self):
        itens = "Sobre a lei, analise: I. a prova incumbe a quem alega; II. o juiz decide só com o inquérito; III. a prova ilícita é inadmissível. Está correto o que se afirma em"
        self.assertEqual(so_itens_certos(itens, "I e III, apenas."),
                         "Sobre a lei, analise: a prova incumbe a quem alega; a prova ilícita é inadmissível. Está correto o que se afirma em")
        vf = "Assinale V ou F. ( ) O prazo é de dez dias. ( ) O recurso exige caução. As afirmativas são, respectivamente,"
        self.assertEqual(so_itens_certos(vf, "V – F."), "Assinale V ou F. O prazo é de dez dias. As afirmativas são, respectivamente,")
        for texto, resposta in ((itens, "I, II e III."), (itens, "O juiz pode agir de ofício."), (itens, None), (itens, "IV, apenas."), (vf, "V – F – V."),
                                (itens.replace("Está correto", "Assinale o INCORRETO:"), "II, apenas."), ("O contrato é nulo.", "I, apenas.")):
            self.assertEqual(so_itens_certos(texto, resposta), texto)

    def test_comando_que_pergunta_pela_referida_norma(self):
        texto = ("A Constituição Federal, em seu Art. 225, impõe o dever de defender o meio ambiente. Por isso, o CNJ editou a Resolução nº 400/2021. "
                 "De acordo com o referido ato normativo, é correto afirmar que:")
        cit = {"norma_id": "cf:1988", "artigo": "225", "trecho": "Art. 225"}
        self.assertEqual(interpretacao.funcao(cit, texto, "a unidade deve fomentar"), ("contexto", "referida_outra"))
        self.assertFalse(interpretacao.referida_outra(cit, "O Art. 225 da Constituição Federal trata do meio ambiente. Segundo a referida norma, é correto:"))


class TestJuridica(unittest.TestCase):
    def nivel(self, texto, alts=None, **k):
        return juridica.classificar(texto, alts or {"A": "sim", "B": "não"}, **k)[::2][:2]

    def test_norma_tecnica_citada_de_passagem_fica_em_duvida(self):
        nivel, regra = self.nivel("Paciente de 40 anos, com febre, tosse e dispneia, recebeu antibiótico. O hospital segue a Resolução nº 7/2010. "
                                  "A conduta terapêutica mais adequada para a pneumonia é")
        self.assertEqual((nivel, regra), ("revisar", "norma_so_mencionada"))

    def test_pergunta_apoiada_na_lei_fica(self):
        self.assertEqual(self.nivel("Segundo a Lei nº 4.320/1964, assinale a opção que apresenta as categorias econômicas da receita.")[0], "sim")
        self.assertTrue(juridica.apoiada_na_norma("Segundo a Lei nº 4.320/1964, assinale a opção correta."))

    def test_direito_com_palavra_de_gramatica_nao_e_descartado(self):
        nivel, _ = self.nivel("A locatária ajuizou ação contra o locador. Quanto à regência do contrato de locação e à responsabilidade civil do "
                              "locador pelos danos causados ao inquilino, o juiz deverá julgar o pedido")
        self.assertNotEqual(nivel, "nao")


if __name__ == "__main__":
    unittest.main()
