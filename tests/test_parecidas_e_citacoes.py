"""Rodada de 2026-12-28: citações de lei que o leitor perdia, transcrição com certeza, lei local e texto que a limpeza não soube cortar."""
import sqlite3
import unittest
from pathlib import Path
from unittest import mock

from provas import diagnostico
from provas.core.db import alternativas_limpas
from provas.enrich import alinhamento, mapa, reranker
from provas.enrich.alinhamento import Sugestao
from provas.enrich.normas import mencoes_de_normas
from tests.test_rodada_e_leituras import ComBanco


def ids(texto):
    return [m.norma_id for m in mencoes_de_normas(texto)]


class TestCitacoes(unittest.TestCase):
    def test_o_n_com_a_bolinha_de_outro_jeito(self):
        for marca in ("nº", "n.º", "n.o", "n.°", "n °", "n º", "no.", "º", "n."):
            self.assertEqual(ids(f"De acordo com a Lei {marca} 14.133/2021, assinale."), ["lei:14133:2021"], marca)

    def test_no_preposicao_nao_e_numero(self):
        self.assertEqual(ids("Ele estudou a lei no 5º ano e aplicou a lei no 2024 passado."), [])

    def test_lista_de_leis(self):
        self.assertEqual(ids("constantes nas Leis nº 8.437/1992 e nº 9.494/1997. Alega"), ["lei:8437:1992", "lei:9494:1997"])
        self.assertEqual(ids("os Decretos nº 8.771/2016, nº 12.975/2026 e nº 12.976/2026 que"), ["decreto:8771:2016", "decreto:12975:2026", "decreto:12976:2026"])
        self.assertEqual(ids("Lei nº 8.666/1993 e nº 14.133/2021"), ["lei:8666:1993", "lei:14133:2021"])
        self.assertEqual(ids("Resoluções GPGJ nº 2.227/2018 e CNMP nº 23/2017"), ["res:gpgj:2227:2018", "res:cnmp:23:2017"])
        self.assertEqual(ids("Instruções Normativas RFB nos 1.828/2018, e 2.110/2022"), ["in:rfb:1828:2018", "in:rfb:2110:2022"])

    def test_nome_entre_o_tipo_e_o_numero(self):
        self.assertEqual(ids("a Lei de Custeio da Previdência Social n.º 8.212/1991"), ["lei:8212:1991"])
        self.assertEqual(ids("a Lei de Licitações n.º 8.666/1993"), ["lei:8666:1993"])
        self.assertEqual(ids("a Lei Complementar do município de Maringá n.º 1.303/2021"), ["lc-municipal:1303:2021"])
        self.assertEqual(ids("a Resolução do Comitê Gestor do Simples Nacional (CGSN) n.º 140/2018"), ["res:cgsn:140:2018"])
        self.assertEqual(ids("a Emenda Constitucional (EC) n.º 103/2019"), ["ec:103:2019"])

    def test_nome_nao_atravessa_outra_norma(self):
        self.assertIn("lc:101:2000", ids("à luz da Lei de Responsabilidade Fiscal (LC nº 101/2000), você respondeu"))
        achadas = ids("À luz da Lei de Execução Penal (com as alterações das Leis nº 10.792/2003 e 14.843/2024)")
        self.assertEqual(achadas, ["lei:7210:1984", "lei:10792:2003", "lei:14843:2024"])


class TestArtigo(unittest.TestCase):
    def test_transcricao_leva_a_certeza_do_reordenador(self):
        class Ctx:
            class indice:
                rubrica = {}
        for primeiro, certeza in ((("cf:1988", "31"), 0.97), (("cf:1988", "71"), None)):
            lit = Sugestao("cf:1988", "31", "literal_enunciado", 0.9, trincas=20)
            with mock.patch.object(reranker, "reordenar", return_value=[(primeiro, 0.9, {})]), mock.patch.object(reranker, "confianca", return_value=0.97):
                saida = alinhamento._com_reordenacao(Ctx, "q", {"cf:1988"}, {"limiar": 0.85}, [lit])
            self.assertEqual((saida[0].metodo, saida[0].status, saida[0].certeza), ("literal_enunciado", "ok", certeza))

    def test_pergunta_pela_constituicao_do_estado_nao_confirma_a_federal(self):
        con = sqlite3.connect(":memory:")
        con.executescript("""CREATE TABLE norma_dispositivo (norma_id, artigo); CREATE TABLE questao_dispositivo (questao_id, norma_id, artigo, papel);
            CREATE TABLE questao_norma_papel (questao_id, norma_id, papel);
            INSERT INTO questao_norma_papel VALUES ('a','ce:rondonia','enunciado'), ('b','lei-municipal:8748:2010','enunciado'), ('c','lei:8112:1990','enunciado'),
                ('d','ce:rondonia','enunciado'), ('d','cf:1988','enunciado');""")
        linhas = {(q, "cf:1988", "24"): ("inferido_rerank", "ok", 0.9, 0) for q in "abcd"}
        self.assertEqual({k[0]: m for k, m in mapa.duvidas(con, linhas).items()}, {"a": "constituicao_ou_lei_local", "b": "constituicao_ou_lei_local"})

    def test_rotulos_das_confirmadas_sao_validos_e_ficam_fora_da_regua(self):
        regua, outros = (Path(p).read_text(encoding="utf-8").splitlines() for p in diagnostico.ROTULOS_ARTIGO)
        self.assertEqual(outros[0], "questao_id;norma_id;artigo")
        self.assertFalse({x.split(";")[0] for x in regua[1:]} & {x.split(";")[0] for x in outros[1:]})
        self.assertEqual(Path(reranker.ROTULOS), diagnostico.ROTULOS_ARTIGO[0])
        for x in outros[1:]:
            self.assertRegex(x, r"^[0-9a-f]{12};(?:[a-z][^;]+;[0-9A-Z-]+|;)$")


class TestTextoMalLido(ComBanco):
    def test_titulo_da_parte_seguinte(self):
        for sujo in ("a norma cai. CONHECIMENTOS SOBRE O MINISTÉRIO PÚBLICO DA UNIÃO", "a norma cai. CONHECIMENTOS PEDAGÓGICOS"):
            self.assertEqual(alternativas_limpas([sujo]), ["a norma cai."])
        self.assertEqual(alternativas_limpas(["é nula. PROVA ilícita não se admite"]), ["é nula. PROVA ilícita não se admite"])

    def test_o_que_a_limpeza_nao_corta_vai_para_revisao(self):
        self.gravar()
        con = self.db.con
        a, b, c = (r[0] for r in con.execute("SELECT questao_id FROM aplicacao ORDER BY numero LIMIT 3"))
        con.execute("UPDATE questao SET qa_status='ok', qa_motivo=''")
        con.execute("UPDATE questao SET texto_apoio=NULL, enunciado='objetivo de verificar a aplicação dos recursos, a Prefeitura agiu assim.' WHERE id=?", (a,))
        con.execute("UPDATE alternativa SET texto='o prazo é de dez dias. PROVA de Títulos: 3,5 pontos' WHERE questao_id=? AND ordem=1", (b,))
        self.assertEqual(self.db.marcar_defeitos_soltos(), 2)
        situacao = dict(con.execute("SELECT id, qa_status FROM questao"))
        self.assertEqual((situacao[a], situacao[b], situacao[c]), ("revisar", "revisar", "ok"))
        self.assertEqual(self.db.marcar_defeitos_soltos(), 0)


if __name__ == "__main__":
    unittest.main()
