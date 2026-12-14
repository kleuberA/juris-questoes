import tempfile
import unittest
from pathlib import Path

from provas.enrich.alinhamento import Sugestao, confirmar


class TranscricaoConfirmada(unittest.TestCase):
    def test_transcricao_curta_so_vale_com_o_bm25_concordando(self):
        lit = Sugestao("cf:1988", "37", "literal_enunciado", 0.3, trincas=4)
        self.assertEqual(lit.status, "revisar")
        confirmar(lit, [Sugestao("cf:1988", "5", "bm25", 9.0)])
        self.assertEqual(lit.status, "revisar")
        confirmar(lit, [Sugestao("cf:1988", "37", "bm25", 9.0)])
        self.assertEqual(lit.status, "ok")

    def test_tres_trincas_nao_bastam_nem_confirmadas(self):
        lit = Sugestao("cf:1988", "37", "literal_enunciado", 0.3, trincas=3, confirmada=True)
        self.assertEqual(lit.status, "revisar")


class Painel(unittest.TestCase):
    def test_gera_html_com_os_dados_embutidos(self):
        from datetime import date
        from provas.core.db import Banco
        from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
        from provas.painel import gerar
        with tempfile.TemporaryDirectory() as tmp:
            b = Banco(Path(tmp) / "provas.db")
            b.upsert_banca("fgv", "FGV")
            b.upsert_concurso(Concurso("fgv:a", "fgv", "a", "Concurso A </script>", "u", ano=2026))
            b.importar_caderno(Caderno("fgv:a", "u", "s", cargo="Delegado", tipo="1", data_aplicacao=date(2026, 3, 1)),
                               [QuestaoLida(1, "Questão sobre furto", {l: f"alt {l}" for l in "ABCDE"})],
                               {1: GabaritoItem("A")})
            b.fechar()
            html = gerar(Path(tmp) / "provas.db", tmp, Path(tmp) / "painel.html").read_text(encoding="utf-8")
            self.assertIn("Mapa de artigos", html)
            self.assertNotIn("__DADOS__", html)
            self.assertEqual(html.count("</script>"), 1)     # o nome com </script> não fecha o bloco de dados


if __name__ == "__main__":
    unittest.main()


class ArtigoPrimeiro(unittest.TestCase):
    def test_art_1_nunca_vira_ok(self):
        lit = Sugestao("lei:14133:2021", "1", "literal_enunciado", 0.9, trincas=12, confirmada=True)
        self.assertEqual(lit.status, "revisar")
