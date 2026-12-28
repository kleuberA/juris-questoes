"""Rodada de 2026-12-27: texto limpo, título do artigo seguinte, régua lida à mão, lei confirmada pelo artigo e o que mudou na rodada."""
import sqlite3
import unittest
from pathlib import Path

from provas import diagnostico
from provas.core.db import alternativa_engoliu_texto, alternativas_limpas, sem_hifen_solto
from provas.enrich import lei_provavel, leis, reranker
from provas.enrich.alinhamento import Indice, Sugestao, _a_tentada, palavras
from provas.enrich.vetores import ajustar_logistica
from tests.test_alinhamento import banco
from tests.test_rodada_e_leituras import ComBanco


class TestTextoLimpo(unittest.TestCase):
    def test_o_que_colou_na_alternativa_sai(self):
        for sujo, limpo in (("R$ 130.000. JUSTIFICATIVAS", "R$ 130.000."),
                            ("em conformidade. JUSTIFICATIVAS A - Errado. O valor é outro.", "em conformidade."),
                            ("I, II e III. MÓDULO II Conhecimentos Específicos", "I, II e III."),
                            ("tenha sido arquivado. Bloco III: Direito Empresarial, Direito Tributário", "tenha sido arquivado.")):
            self.assertEqual(alternativas_limpas([sujo, "outra"]), [limpo, "outra"])      # em duas colunas cola em qualquer uma

    def test_o_que_e_da_alternativa_fica(self):
        for t in ("as justificativas do gestor foram aceitas.", "exige conhecimentos específicos.", "CONHECIMENTOS ESPECÍFICOS", "o módulo II do curso."):
            self.assertEqual(alternativas_limpas([t]), [t])

    def test_hifen_partido_no_fim_da_linha(self):
        self.assertEqual(sem_hifen_solto("equipara- se ao ex- marido"), "equipara-se ao ex-marido")
        self.assertEqual(sem_hifen_solto("cuidados pré- e pós-operatórios"), "cuidados pré- e pós-operatórios")

    def test_alternativa_que_engoliu_o_texto_seguinte(self):
        self.assertTrue(alternativa_engoliu_texto(["curta aqui", "outra curta", "x" * 900]))
        self.assertFalse(alternativa_engoliu_texto(["x" * 500, "y" * 420, "z" * 480]))


class TestTituloDoArtigoSeguinte(unittest.TestCase):
    def _artigos(self, *linhas):
        return {u.artigo: u for u in leis.dividir("".join(f"<p>{x}</p>" for x in linhas), "lei:1:2000") if u.paragrafo is None}

    def test_artigo_revogado_nao_engole_o_nome_do_proximo(self):
        a = self._artigos("Art. 350 - (Revogado pela Lei nº 13.869, de 2019)", "Fuga de pessoa presa ou submetida a medida de segurança",
                          "Art. 351 - Promover ou facilitar a fuga de pessoa legalmente presa.")
        self.assertFalse(a["350"].vigente)
        self.assertNotIn("Fuga", a["350"].texto)
        self.assertIn("Fuga de pessoa presa", a["351"].rubrica or "")


class TestArtigo(unittest.TestCase):
    def test_questao_de_varios_itens_ou_negativa_nao_mede_o_metodo(self):
        self.assertTrue(reranker.mede_direito(("Nos termos do art. 121 do Código Penal, matar alguém é crime de", "")))
        self.assertFalse(reranker.mede_direito(("Sobre o art. 121 do Código Penal, assinale a alternativa INCORRETA.", "")))
        self.assertFalse(reranker.mede_direito(("Julgue os itens. I. O furto é crime. II. O roubo é crime. III. Matar alguém é crime. Está correto o que se afirma em", "")))

    def test_rotulos_lidos_a_mao_sao_validos(self):
        linhas = Path(reranker.ROTULOS).read_text(encoding="utf-8").splitlines()
        self.assertEqual(linhas[0], "questao_id;norma_id;artigo")
        for x in linhas[1:]:
            q, n, a = x.split(";")
            self.assertRegex(q, r"^[0-9a-f]{12}$")
            self.assertEqual(bool(n), bool(a), x)
        self.assertGreaterEqual(len({x.split(";")[0] for x in linhas[1:]}), reranker.MINIMO_A_MAO)

    def test_trecho_mais_parecido(self):
        con = sqlite3.connect(banco([]))
        notas = Indice(con).melhor_trecho("subtrair coisa mediante violência", {"dl:2848:1940"})
        self.assertEqual(max(notas, key=notas.get), ("dl:2848:1940", "157"))
        con.close()

    def test_leis_a_tentar_so_de_direito_e_sem_lei_certa(self):
        con = sqlite3.connect(":memory:")
        self.assertEqual(lei_provavel.normas_a_tentar(con), {})        # banco de antes desta etapa
        con.executescript("""CREATE TABLE questao_norma_inferida (questao_id, norma_id, status, nota);
            CREATE TABLE questao_norma_candidata (questao_id, norma_id, nota);
            CREATE TABLE questao_juridica (questao_id, nivel, regra);
            INSERT INTO questao_norma_inferida VALUES ('a','cf:1988','revisar',0.8), ('c','cf:1988','ok',0.95);
            INSERT INTO questao_norma_candidata VALUES ('a','cf:1988',0.8), ('a','dl:2848:1940',0.1), ('c','cf:1988',0.95), ('d','cf:1988',0.9), ('f','cf:1988',0.9), ('g','cf:1988',0.7);
            INSERT INTO questao_juridica VALUES ('a','sim','x'), ('c','sim','x'), ('d','revisar','x'), ('f','nao','x'), ('g','sim','copia_da_lei');""")
        self.assertEqual(lei_provavel.normas_a_tentar(con), {"a": ({"cf:1988": 0.8, "dl:2848:1940": 0.1}, lei_provavel.ACEITA),
                                                             "d": ({"cf:1988": 0.9}, lei_provavel.ACEITA_EM_DUVIDA),
                                                             "g": ({"cf:1988": 0.7}, lei_provavel.ACEITA_EM_DUVIDA)})   # virou "sim" pela cópia
        con.close()

    def test_lei_mais_fraca_pede_artigo_mais_certo(self):
        def passa(nota, certeza, cobre, regra=lei_provavel.ACEITA):
            return lei_provavel.aceita(regra, nota, certeza, cobre)
        self.assertTrue(passa(0.75, 0.89, 0.30))
        self.assertFalse(passa(0.75, 0.89, 0.10))       # o artigo quase não tem as palavras da questão
        self.assertFalse(passa(0.50, 0.89, 0.60))
        self.assertTrue(passa(0.50, 0.93, 0.60))
        self.assertFalse(passa(0.20, 0.93, 0.60))
        self.assertTrue(passa(0.20, 0.96, 0.35))
        self.assertFalse(passa(0.05, 0.96, 0.40))
        self.assertFalse(passa(0.75, 0.93, 0.60, lei_provavel.ACEITA_EM_DUVIDA))

    def test_artigo_mais_certo_decide_entre_duas_leis(self):
        """A 1ª lei por pouco, com artigo fraco, perde da 2ª com artigo quase certo; e a escolhida só vale se passar na exigência."""
        def achado(norma, certeza, cobre=0.5, aprovado=True):
            return ((norma,), [Sugestao(norma, "1", "rerank", 0.9, certeza=certeza, cobre=cobre, aprovado=aprovado)])
        leis = {"cf:1988": 0.45, "dl:2848:1940": 0.40}
        ok, todas = _a_tentada(leis, lei_provavel.ACEITA, [achado("cf:1988", 0.30, aprovado=False), achado("dl:2848:1940", 0.97)])
        self.assertEqual([s.norma_id for s in ok], ["dl:2848:1940"])
        self.assertEqual(len(todas), 2)
        self.assertEqual(_a_tentada(leis, lei_provavel.ACEITA, [achado("cf:1988", 0.30, aprovado=False), achado("dl:2848:1940", 0.80)])[0], [])
        self.assertEqual(_a_tentada(leis, lei_provavel.ACEITA, [(("cf:1988",), [])]), ([], []))

    def test_cobertura_mede_o_que_ficou_sem_par(self):
        con = sqlite3.connect(banco([]))
        indice = Indice(con)
        tudo, metade, nada = indice.cobertura([palavras("subtrair coisa"), palavras("subtrair xilofone"), []], {"dl:2848:1940"})
        con.close()
        roubo = ("dl:2848:1940", "157")
        self.assertAlmostEqual(tudo[roubo], 1.0)
        self.assertTrue(0 < metade[roubo] < 1)
        self.assertEqual(nada, {})

    def test_linha_que_vale_mais_puxa_o_ajuste(self):
        """`vale`: a questão lida à mão pesa mais que a que cita o artigo; peso 1 em todas é o mesmo que não dar peso."""
        linhas = [({"x": 0.0}, 0), ({"x": 0.0}, 1), ({"x": 1.0}, 0), ({"x": 1.0}, 1)]
        igual, a_favor = ajustar_logistica(linhas, ("x",), vale=[1, 1, 1, 1]), ajustar_logistica(linhas, ("x",), vale=[1, 1, 1, 9])
        for a, b in zip(ajustar_logistica(linhas, ("x",)), igual):
            self.assertAlmostEqual(a, b)
        self.assertGreater(a_favor[-1], igual[-1])


class TestOQueMudou(ComBanco):
    def test_mostra_o_artigo_ganho_e_o_perdido(self):
        self.gravar()
        con = self.db.con
        diagnostico._preparar(con)
        con.commit()
        con.execute("PRAGMA foreign_keys = OFF")
        ganhou, perdeu = [r[0] for r in con.execute("SELECT questao_id FROM aplicacao ORDER BY numero LIMIT 2")]
        por = "INSERT INTO questao_artigo (questao_id, norma_id, artigo, fonte, status) VALUES (?, 'cf:1988', ?, 'citado', 'ok')"
        con.execute(por, (perdeu, "5"))
        con.commit()
        diagnostico.fotografar(self.caminho)
        con.execute("DELETE FROM questao_artigo")
        con.execute(por, (ganhou, "37"))
        con.commit()
        texto = "\n".join(diagnostico._o_que_mudou(con))
        self.assertIn("2 mudanças", texto)
        self.assertRegex(texto, r"ganhou o artigo[^\n]*\n[^\n]*cf:1988 art. 37 \| " + ganhou[:12])
        self.assertRegex(texto, r"perdeu o artigo[^\n]*\n[^\n]*era cf:1988 art. 5 \| " + perdeu[:12])


if __name__ == "__main__":
    unittest.main()
