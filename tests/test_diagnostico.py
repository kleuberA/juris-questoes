"""O diagnóstico diz onde está cada dificuldade, compara com a rodada anterior e não muda o banco."""
import json
import unittest
from pathlib import Path

from provas import diagnostico, rodada
from tests.test_rodada_e_leituras import ComBanco


class TestDiagnostico(ComBanco):
    def setUp(self):
        super().setUp()
        self.gravar(curtas=(7,))
        self.con = self.db.con

    def test_banco_sem_as_etapas_nao_quebra(self):
        self.con.commit()
        linhas, resumo = diagnostico.gerar(self.caminho)
        self.assertIn("primeira rodada", resumo[0])
        self.assertTrue(any("questões no banco" in x and x.endswith("20") for x in linhas))

    def test_gerar_nao_faz_a_proxima_rodada_refazer_as_contas(self):
        self.con.commit()
        rodada.concluir(self.caminho)
        diagnostico.gerar(self.caminho, tempos=[("x", 1.0)], gravar=True)
        self.assertTrue(rodada.igual_a_ultima(self.caminho))

    def test_compara_com_a_rodada_anterior(self):
        self.con.commit()
        diagnostico.gerar(self.caminho, tempos=[("5. lei", 100.0)], gravar=True)
        self.con.execute("UPDATE caderno SET qa_status='falha', qa_alertas='[\"PDF sem texto\"]'")
        self.con.commit()
        destino = Path(self.tmp.name) / "d.txt"
        linhas, resumo = diagnostico.gerar(self.caminho, destino, [("5. lei", 40.0)], [("fgv:x", "fora do ar")])
        self.assertTrue(any("nenhuma questão lida" in x and "+1  piorou" in x for x in resumo))
        texto = destino.read_text(encoding="utf-8")
        for trecho in ("(antes 100 s)", "fgv:x: fora do ar", "PDF sem texto", "http://x/p.pdf"):
            self.assertIn(trecho, texto)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM rodada_historico").fetchone()[0], 1)     # sem `gravar` não anota

    def test_motivo_de_cada_questao_sem_artigo(self):
        diagnostico._preparar(self.con)
        qs = [r[0] for r in self.con.execute("SELECT questao_id FROM aplicacao ORDER BY numero LIMIT 6")]
        self.con.execute("PRAGMA foreign_keys = OFF")
        cols = [r[1] for r in self.con.execute("PRAGMA table_info(questao_juridica)")]
        for q in qs:
            self.con.execute(f"INSERT INTO questao_juridica ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                             [q if c == "questao_id" else "sim" if c == "nivel" else 1 for c in cols])
        self.con.executemany("INSERT INTO questao_lei (questao_id, norma_id, fonte, status) VALUES (?, 'lei:1:1990', 'citada', 'ok')",
                             [(q,) for q in qs[1:]])
        for q, notas in ((qs[2], (0.1,)), (qs[3], (0.5, 0.45)), (qs[4], (0.7, 0.1))):
            for k, p in enumerate(notas):
                self.con.execute("INSERT INTO questao_artigo_inferido VALUES (?,?,'lei:1:1990',?,'rerank',?,'revisar',NULL,1,NULL)", (q, k, str(k), p))
        self.con.execute("INSERT INTO questao_removida (questao_id, motivo) VALUES (?, 'x')", (qs[5],))
        motivos = {q: m for q, (m, _, _) in diagnostico._por_que_sem_artigo(self.con).items()}
        self.assertNotIn(qs[5], motivos)            # a que você tirou não conta
        for q, trecho in zip(qs, ("nenhuma lei", "texto dela não foi baixado", "nenhum artigo", "empate", "na frente")):
            self.assertIn(trecho, motivos[q])

    def test_causas_iguais_sao_juntadas(self):
        a, b = "questão 8: alternativas inválidas (['A', 'B'])", "questão 31: alternativas inválidas (['C'])"
        self.assertEqual(diagnostico._causa(a), diagnostico._causa(b))
        self.assertEqual(diagnostico._alertas(json.dumps([a, b])), [a, b])
        self.assertEqual(diagnostico._alertas("não é json"), ["não é json"])


if __name__ == "__main__":
    unittest.main()
