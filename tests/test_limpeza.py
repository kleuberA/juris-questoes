import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas import areas, dados_api, limpeza
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.enrich import disciplinas, juridica

NIVEIS = {"crase": "nao", "planilha": "nao", "ética": "revisar", "doutrina": "sim", "lei ok": "sim",
          "lei sugerida": "revisar", "sem classe": None}


class TestLimpeza(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        caminho = Path(tmp.name) / "p.db"
        b = Banco(caminho)
        b.upsert_banca("fgv", "FGV")
        b.upsert_concurso(Concurso("fgv:a", "fgv", "a", "Concurso A", "u", ano=2025))
        qs = [QuestaoLida(n, t, {l: f"{t} alternativa {l}" for l in "ABCDE"}) for n, t in enumerate(NIVEIS, 1)]
        b.importar_caderno(Caderno("fgv:a", "u-a", "s", cargo="Analista", tipo="1", data_aplicacao=date(2025, 3, 1)), qs,
                           {q.numero: GabaritoItem("A") for q in qs})
        self.id = {r[1]: r[0] for r in b.con.execute("SELECT id, enunciado FROM questao")}
        b.fechar()
        self.con = sqlite3.connect(caminho)
        self.addCleanup(self.con.close)
        self.con.executescript(disciplinas.ESQUEMA + juridica.ESQUEMA + """
            CREATE TABLE IF NOT EXISTS questao_lei (questao_id TEXT, norma_id TEXT, fonte TEXT, status TEXT);
            CREATE TABLE IF NOT EXISTS questao_artigo (questao_id TEXT, norma_id TEXT, artigo TEXT, fonte TEXT,
                                                       status TEXT, confianca REAL);""")
        for t, nivel in NIVEIS.items():
            if nivel:
                self.con.execute("""INSERT INTO questao_juridica (questao_id, nivel, pontos, regra, versao)
                                    VALUES (?, ?, 0, 'teste', 1)""", (self.id[t], nivel))
        self.con.execute("INSERT INTO questao_lei VALUES (?, 'cf:1988', 'citada', 'ok')", (self.id["lei ok"],))
        self.con.execute("INSERT INTO questao_artigo VALUES (?, 'cf:1988', '5', 'citado', 'revisar', 0.5)",
                         (self.id["lei sugerida"],))
        self.con.commit()

    def ver(self, **q):
        d, st = dados_api.api_get(self.con, "/api/dados/limpeza", q)
        self.assertEqual(st, 200, d)
        return d

    def nomes(self, **q):
        return {x["resumo"] for x in self.ver(**q)["questoes"]}

    def post(self, **corpo):
        return dados_api.api_post(self.con, "/api/dados/limpeza", corpo)

    def removidas(self):
        return {r[0] for r in self.con.execute("SELECT questao_id FROM questao_removida")}

    def test_imagem_ou_formula_sai_se_nao_cita_lei(self):
        self.con.executescript("DROP TABLE IF EXISTS questao_norma; CREATE TABLE questao_norma (questao_id TEXT, norma_id TEXT);")
        pasta = "fgv/a/cadernos/c1/imagens/"
        self.con.executemany("INSERT INTO imagem VALUES (?, ?)", [
            (self.id["ética"], pasta + "p2_300_80_9.png"),                          # figura de verdade
            *[(self.id["doutrina"], f"{pasta}p{p}_16_266_27.png") for p in (3, 4, 5)],   # logotipo em toda página
            (self.id["lei ok"], pasta + "p7_100_80_12.png")])
        self.con.execute("INSERT INTO questao_norma VALUES (?, 'cf:1988')", (self.id["lei ok"],))
        self.con.execute("UPDATE questao SET enunciado = 'Seja f(x) = 2x + 1' WHERE id = ?", (self.id["sem classe"],))
        self.assertEqual(limpeza.aplicar(self.con), (2, 2))
        self.assertTrue({self.id["ética"], self.id["sem classe"]} <= self.removidas())
        self.assertFalse({self.id["doutrina"], self.id["lei ok"]} & self.removidas())
        self.assertEqual({x["id"] for x in self.ver(ver="removidas")["questoes"] if x["figura"]},
                         {self.id["ética"], self.id["sem classe"]})
        self.post(acao="restaurar", ids=[self.id["ética"]])
        self.assertEqual(limpeza.aplicar(self.con), (2, 1))         # a que a pessoa quis de volta fica

    def test_o_que_e_formula(self):
        from provas.figuras import tem_formula, tirar_logotipos
        for t in ("Seja f(x) = 2x", "x ∈ A", "a ≥ 3", "log(10)"):
            self.assertTrue(tem_formula(t), t)
        for t in ("área de 200 m²", "art. 5º, § 1º, da CF/88", "R$ 1.000,00 a 45°", "site?id=3 e a+b", "20% de 3 x 4"):
            self.assertFalse(tem_formula(t), t)
        figuras = {f"p{p}_16_266_27.png": 27 for p in (3, 4, 5)} | {"p4_300_80_31.png": 31}
        linhas = ["a", "[[IMG:p3_16_266_27.png]]", "[[IMG:p4_300_80_31.png]]"]
        self.assertEqual(tirar_logotipos(linhas, figuras), (["a", "[[IMG:p4_300_80_31.png]]"], {"p4_300_80_31.png": 31}))

    def test_lista_so_o_que_nao_tem_lei_nem_artigo_separado_por_grupo(self):
        self.assertEqual(self.ver()["grupos"], {"nao": 2, "duvida": 2, "juridica": 1})
        self.assertEqual(self.nomes(grupos="nao"), {"crase", "planilha"})
        self.assertEqual(self.nomes(grupos="nao,duvida"), {"crase", "planilha", "ética", "sem classe"})
        self.assertEqual(self.nomes(grupos="juridica"), {"doutrina"})
        self.assertEqual(self.nomes(), set())
        self.assertEqual(self.ver(banca="oab")["grupos"], {"nao": 0, "duvida": 0, "juridica": 0})

    def test_remover_marcadas_e_restaurar(self):
        r, st = self.post(acao="remover", ids=[self.id["crase"], self.id["lei ok"]])
        self.assertEqual((st, r["ids"]), (200, [self.id["crase"]]))       # a que tem lei não sai por aqui
        self.assertEqual((self.ver()["removidas"], self.nomes(ver="removidas")), (1, {"crase"}))
        self.assertEqual(dados_api.questoes(self.con, {})["total"], len(NIVEIS) - 1)
        self.assertEqual(self.post(acao="restaurar", ids=[self.id["crase"]]), ({"afetadas": 1}, 200))
        self.assertEqual(self.removidas(), set())

    def test_restaurar_nao_mexe_no_que_saiu_por_outro_motivo(self):
        self.con.execute("INSERT INTO questao_removida (questao_id, motivo) VALUES (?, 'repetida')", (self.id["crase"],))
        self.assertEqual(self.post(acao="restaurar", ids=[self.id["crase"]])[0], {"afetadas": 0})
        self.assertEqual(self.nomes(ver="removidas"), set())

    def test_remover_todas_do_filtro_confere_a_contagem(self):
        r, st = self.post(acao="remover", grupos=["nao"], filtros={"banca": "fgv"}, esperadas=5)
        self.assertEqual((st, self.removidas()), (409, set()))
        r, st = self.post(acao="remover", grupos=["nao"], filtros={"banca": "fgv"}, esperadas=2)
        self.assertEqual((st, self.removidas()), (200, {self.id["crase"], self.id["planilha"]}))

    def test_manter_tira_da_lista_e_protege_do_filtro_de_areas(self):
        self.post(acao="manter", ids=[self.id["crase"]])
        self.assertEqual(self.nomes(grupos="nao"), {"planilha"})
        self.assertEqual(self.nomes(ver="mantidas"), {"crase"})
        areas.definir(self.con, ["direito"])
        self.assertNotIn(self.id["crase"], self.removidas())
        self.assertIn(self.id["planilha"], self.removidas())
        self.post(acao="desfazer_manter", ids=[self.id["crase"]])
        self.assertEqual(self.nomes(grupos="nao"), {"crase"})

    def test_conferida_como_certa_nao_entra(self):
        self.con.execute("INSERT INTO conferencia (questao_id, estado) VALUES (?, 'ok')", (self.id["crase"],))
        self.assertEqual(self.nomes(grupos="nao"), {"planilha"})

    def test_pedidos_invalidos(self):
        for corpo in ({"acao": "apagar"}, {"acao": "remover", "ids": []}, {"acao": "remover", "grupos": []},
                      {"acao": "remover", "grupos": ["x"], "esperadas": 0}):
            self.assertEqual(self.post(**corpo)[1], 400, corpo)
        self.assertEqual(dados_api.api_get(self.con, "/api/dados/limpeza", {"ver": "x"})[1], 400)

    def test_automatica_tira_so_as_nao_juridicas_e_respeita_o_que_voce_restaurou(self):
        self.assertEqual(limpeza.aplicar(self.con)[0], 2)
        self.assertEqual(self.nomes(ver="removidas"), {"crase", "planilha"})
        self.assertTrue(all(q["automatica"] for q in self.ver(ver="removidas")["questoes"]))
        self.post(acao="restaurar", ids=[self.id["crase"]])
        self.assertEqual(limpeza.aplicar(self.con)[0], 1)                      # a próxima coleta não a tira de novo
        self.assertEqual((self.nomes(ver="removidas"), self.nomes(ver="mantidas")), ({"planilha"}, {"crase"}))
        self.assertEqual(areas.aplicar(self.con)["fora"], 0)

    def test_automatica_volta_atras_quando_a_classificacao_muda(self):
        limpeza.aplicar(self.con)
        self.con.execute("UPDATE questao_juridica SET nivel = 'sim' WHERE questao_id = ?", (self.id["planilha"],))
        self.assertEqual(limpeza.aplicar(self.con)[0], 1)
        self.assertEqual(self.removidas(), {self.id["crase"]})

    def test_desfazer_logo_apos_remover_nao_marca_como_mantida(self):
        self.post(acao="remover", ids=[self.id["ética"]])
        self.post(acao="desfazer_remover", ids=[self.id["ética"]])
        self.assertEqual((self.ver()["mantidas"], self.ver()["removidas"]), (0, 0))

    def test_desligar_a_automatica(self):
        limpeza.aplicar(self.con)
        self.post(acao="remover", ids=[self.id["ética"]])
        areas.definir(self.con, None)
        self.assertEqual(self.post(acao="automatica", ligada=False), ({"afetadas": 0, "ligada": False}, 200))
        self.assertEqual(self.nomes(ver="removidas"), {"ética"})            # a remoção sua fica
        self.assertFalse(self.ver()["automatica"])
        self.assertEqual(limpeza.aplicar(self.con)[0], 0)
        self.assertEqual(self.post(acao="automatica", ligada="sim")[1], 400)

    def test_automatica_respeita_area_escolhida_fora_do_direito(self):
        self.con.execute("INSERT INTO questao_disciplina VALUES (?, 'lingua_portuguesa', 'ok', 1, 'cabecalho', '[]', NULL, 1)",
                         (self.id["crase"],))
        areas.definir(self.con, ["direito", "lingua_portuguesa"])
        self.assertEqual(self.removidas(), {self.id["planilha"]})


class TestRemovidaNaoVolta(unittest.TestCase):
    """O que você removeu continua fora quando a prova é relida, mesmo que o texto mude e a questão ganhe outro id."""
    ALTS = {"A": "o contrato deve ser rescindido", "B": "a multa contratual é indevida", "C": "cabe apelação em quinze dias",
            "D": "o recurso seria intempestivo"}
    CORTADA = "João celebrou contrato de prestação de serviços com Maria e deixou de pagar as parcelas combinadas. Nesse caso,"
    INTEIRA = CORTADA + " considerando a jurisprudência dominante dos tribunais superiores sobre o inadimplemento, é correto afirmar que"
    OUTRA = "Sobre a organização administrativa do município e seus órgãos auxiliares, assinale a opção verdadeira"

    def setUp(self):
        self.b = Banco(":memory:")
        self.addCleanup(self.b.fechar)
        self.b.upsert_banca("fgv", "FGV")
        self.b.upsert_concurso(Concurso("fgv:a", "fgv", "a", "Concurso A", "u", ano=2025))

    def ler(self, *textos, tipo="1", url="prova-a"):
        qs = [QuestaoLida(n, t, self.ALTS if t != self.OUTRA else {l: f"{v} municipal {l * 5}" for l, v in
                                                                  zip("ABCD", ("autarquia", "secretaria", "fundação", "câmara"))})
              for n, t in enumerate(textos, 1)]
        self.b.importar_caderno(Caderno("fgv:a", url, "s", cargo="Analista", tipo=tipo), qs,
                                {q.numero: GabaritoItem("A") for q in qs})
        self.b.limpar_orfas()

    def visiveis(self):
        return {r[0] for r in self.b.con.execute(
            """SELECT q.enunciado FROM questao q JOIN aplicacao a ON a.questao_id = q.id
               WHERE NOT EXISTS (SELECT 1 FROM questao_removida r WHERE r.questao_id = q.id)""")}

    def remover(self, texto, motivo="limpeza: sem lei nem artigo"):
        self.b.con.execute("INSERT INTO questao_removida (questao_id, motivo) SELECT id, ? FROM questao WHERE enunciado = ?",
                           (motivo, texto))

    def test_mesmo_texto_e_texto_que_mudou(self):
        self.ler(self.CORTADA, self.OUTRA)
        self.remover(self.CORTADA)
        for leitura in ((self.CORTADA, self.OUTRA), (self.INTEIRA, self.OUTRA), (self.OUTRA, self.INTEIRA)):
            self.ler(*leitura)
            self.assertEqual(self.visiveis(), {self.OUTRA})

    def test_numeracao_mudou_junto_com_o_texto(self):
        self.ler(self.CORTADA)
        self.remover(self.CORTADA)
        self.ler(self.OUTRA, self.INTEIRA)
        self.assertEqual(self.visiveis(), {self.OUTRA})

    def test_outra_questao_no_mesmo_numero_nao_herda(self):
        self.ler(self.CORTADA)
        self.remover(self.CORTADA)
        self.ler(self.OUTRA)
        self.assertEqual(self.visiveis(), {self.OUTRA})

    def test_remocao_automatica_nao_e_herdada_e_a_mantida_e(self):
        self.ler(self.CORTADA)
        self.remover(self.CORTADA, limpeza.MOTIVO_AUTO)
        self.ler(self.INTEIRA)
        self.assertEqual(self.visiveis(), {self.INTEIRA})
        limpeza.marcar_mantidas(self.b.con, [r[0] for r in self.b.con.execute("SELECT id FROM questao WHERE enunciado = ?", (self.INTEIRA,))])
        self.ler(self.CORTADA)
        self.assertEqual(self.b.con.execute("""SELECT COUNT(*) FROM questao_mantida m JOIN questao q ON q.id = m.questao_id
                                               WHERE q.enunciado = ?""", (self.CORTADA,)).fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
