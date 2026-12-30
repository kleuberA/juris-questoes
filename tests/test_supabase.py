"""Envio das questões de Direito para o Supabase do app (provas/supabase.py), com um Supabase de mentira."""
import json
import sqlite3
import tempfile
import unittest
import unittest.mock
from datetime import date
from pathlib import Path

from provas import confianca, supabase
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.enrich import alinhamento, mapa, normas
from provas.servidor import garantir_tabela


class Falso:
    """Guarda o que o Supabase guardaria."""

    def __init__(self):
        self.questions, self.artigos, self.textos, self.envios = {}, {}, {}, 0

    def tudo(self, tabela, colunas, **filtros):
        return {"laws": [{"id": "L1", "tipo": "Norma", "numero": "2.848", "ano": 1940, "sigla": "CP", "esfera": "Federal"}],
                "law_versions": [{"id": "v1", "law_id": "L1", "versao": 1}, {"id": "v2", "law_id": "L1", "versao": 2}],
                "legal_nodes": [{"id": f"{v}-155", "version_id": v, "identificador": "Art. 155"} for v in ("v1", "v2") if v in filtros.get("version_id", "")],
                "questions": list(self.questions.values())}[tabela]

    def pedir(self, metodo, caminho, params=None, data=None):
        corpo = json.loads(data)
        if metodo == "PATCH":
            for i in params["id"][4:-1].split(","):
                self.questions[i].update(corpo)
            return
        self.envios += 1
        lote = corpo["p_batch"]
        self.textos.update({t["id"]: t for t in lote["texts"]})
        for q in lote["questions"]:
            self.questions[q["id"]] = {**q, "status": "published"}
            self.artigos[q["id"]] = [a for a in lote["articles"] if a["question_id"] == q["id"]]


class TestSupabase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        caminho = Path(self.tmp.name) / "p.db"
        b = Banco(caminho)
        b.upsert_banca("fgv", "FGV")
        b.upsert_concurso(Concurso("fgv:a", "fgv", "a", "Polícia Civil", "u", ano=2025))
        qs = [QuestaoLida(n, f"{t} é crime previsto em lei penal", {x: f"{t} alternativa {x}" for x in "ABCDE"}) for n, t in enumerate(("furto", "roubo", "crase"), 1)]
        qs[0].texto_apoio = "Texto para a questão"
        b.importar_caderno(Caderno("fgv:a", "u", "s", cargo="Delegado", tipo="1", data_aplicacao=date(2025, 3, 1)), qs, {n: GabaritoItem("B") for n in (1, 2, 3)})
        b.fechar()
        garantir_tabela(caminho)
        self.con = sqlite3.connect(caminho)
        self.con.executescript(normas.ESQUEMA + alinhamento.ESQUEMA + mapa.ESQUEMA + confianca.ESQUEMA)
        self.con.execute("CREATE TABLE IF NOT EXISTS questao_disciplina (questao_id, disciplina_id, status)")
        self.con.execute("CREATE TABLE IF NOT EXISTS questao_juridica (questao_id, nivel, regra, motivos)")
        self.ids = {r[1].split()[0]: r[0] for r in self.con.execute("SELECT id, enunciado FROM questao")}
        for nome, i in self.ids.items():
            self.con.execute("INSERT INTO questao_juridica VALUES (?, ?, 'texto', ?)", (i, "nao" if nome == "crase" else "sim", '["assunto parece Direito: 97%"]'))
            self.con.execute("INSERT OR REPLACE INTO questao_confianca VALUES (?, 'confirmada', '[]', '1')", (i,))
        self.con.executemany("INSERT INTO questao_artigo (questao_id, norma_id, artigo, fonte, status) VALUES (?, 'dl:2848:1940', ?, 'citado', ?)",
                             [(self.ids["furto"], "155", "ok"), (self.ids["furto"], "157", "revisar")])
        self.con.commit()
        self.api = Falso()

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def enviar(self):
        return supabase.enviar(self.con, self.api, avisar=lambda t: None)

    def test_so_vao_as_de_direito_e_o_artigo_confirmado_ligado_a_versao_mais_nova(self):
        self.assertEqual(self.enviar()["novas"], 2)
        furto = self.api.questions[supabase.id_da_questao(self.ids["furto"])]
        self.assertEqual((furto["correct_option"], furto["options"][1]["text"], furto["year"], furto["kind"]), ("B", "furto alternativa B", 2025, "multiple_choice"))
        self.assertEqual(self.api.textos[furto["text_id"]]["content"], "Texto para a questão")
        self.assertEqual([(a["article"], a["law_id"], a["node_id"]) for a in self.api.artigos[furto["id"]]], [("155", "L1", "v2-155")])
        self.assertNotIn(supabase.id_da_questao(self.ids["crase"]), self.api.questions)

    def test_materia_so_a_confirmada_ou_a_que_o_modelo_sabe(self):
        self.con.execute("INSERT OR REPLACE INTO disciplina (id, nome, grupo, juridica) VALUES ('direito_digital', 'Direito Digital', 'direito', 1)")
        self.con.execute("UPDATE questao SET enunciado = 'Comete furto, crime do Código Penal, quem subtrai coisa alheia móvel; a pena é de reclusão' WHERE id = ?", (self.ids["furto"],))
        self.con.execute("UPDATE questao SET enunciado = 'Assinale a opção correta' WHERE id = ?", (self.ids["roubo"],))
        self.con.executemany("INSERT INTO questao_disciplina VALUES (?, 'direito_digital', 'revisar', 0.4, 'conteudo', '[]', NULL, 1)",
                             [(self.ids["furto"],), (self.ids["roubo"],)])
        self.con.execute("UPDATE questao SET disciplina_id = 'direito_digital'")
        with unittest.mock.patch.object(supabase.materia, "materias", return_value={self.ids["furto"]: "direito_penal"}):
            self.enviar()
        vistas = {nome: self.api.questions[supabase.id_da_questao(self.ids[nome])] for nome in ("furto", "roubo")}
        self.assertEqual([(q["discipline"], q["discipline_confirmed"]) for q in vistas.values()], [("Direito Penal", False), (None, False)])
        self.con.execute("UPDATE questao_disciplina SET status = 'ok'")
        self.enviar()
        self.assertEqual({(q["discipline"], q["discipline_confirmed"]) for q in self.api.questions.values()}, {("Direito Digital", True)})

    def test_repetir_so_manda_o_que_mudou(self):
        self.enviar()
        de_novo = self.enviar()
        self.assertEqual((de_novo["novas"], de_novo["atualizadas"], self.api.envios), (0, 0, 1))
        self.con.execute("UPDATE questao SET enunciado = 'roubo, texto corrigido' WHERE id = ?", (self.ids["roubo"],))
        mudou = self.enviar()
        self.assertEqual((mudou["novas"], mudou["atualizadas"]), (0, 1))

    def test_a_apagada_no_app_nao_volta(self):
        self.enviar()
        roubo = supabase.id_da_questao(self.ids["roubo"])
        del self.api.questions[roubo]
        self.enviar()
        self.assertNotIn(roubo, self.api.questions)

    def test_com_imagem_nao_vai(self):
        for texto in ("[[IMG:p7_1_2_3.png]] é crime", "Analise a imagem a seguir: é crime", "é crime, conforme ilustrado na figura precedente"):
            self.con.execute("UPDATE questao SET enunciado = ? WHERE id = ?", (texto, self.ids["roubo"]))
            self.assertEqual(self.enviar()["fora: com imagem"], 1, texto)
        self.assertIsNone(supabase.REGEX_FIGURA.search("A figura do consumidor. Dano à imagem da vítima. Diante do quadro apresentado, assinale a seguir"))

    def test_mesma_questao_com_outro_texto_herdado_vai_uma_vez(self):
        self.con.execute("UPDATE banca SET nome = 'Cebraspe'")
        colunas = [r[1] for r in self.con.execute("PRAGMA table_info(questao)")]
        troca = lambda c: {"id": "'copia'", "texto_apoio": "'GRUPO II'"}.get(c, c)
        self.con.execute(f"INSERT INTO questao ({','.join(colunas)}) SELECT {','.join(map(troca, colunas))} FROM questao WHERE id = ?", (self.ids["furto"],))
        for tabela in ("alternativa", "aplicacao", "questao_juridica", "questao_confianca"):
            colunas = [r[1] for r in self.con.execute(f"PRAGMA table_info({tabela})") if r[1] != "id"]
            valores = ["'copia'" if c == "questao_id" else f"{c} + 50" if c == "numero" else c for c in colunas]
            self.con.execute(f"INSERT INTO {tabela} ({','.join(colunas)}) SELECT {','.join(valores)} FROM {tabela} WHERE questao_id = ?", (self.ids["furto"],))
        fora = supabase.Counter()
        self.assertEqual(len([q for q in supabase.questoes(self.con, fora_por=fora) if "furto" in q["question"]["statement"]]), 1)
        self.assertEqual(fora["repetida"], 1)
        self.con.execute("UPDATE questao SET alt_correta_ordem = (alt_correta_ordem + 1) % 5 WHERE id = 'copia'")
        list(supabase.questoes(self.con, fora_por=(fora := supabase.Counter())))
        self.assertEqual(fora["repetida com outra resposta (confira)"], 1)

    def test_apoio_so_vai_quando_a_questao_o_usa(self):
        def apoio(texto, enunciado, ce=False, banca="Cebraspe"):
            return supabase.apoio_da_questao(texto, enunciado, ce, banca)
        # múltipla escolha do Cebraspe: título de seção, texto de Português e sobra da questão anterior ficam de fora
        for herdado in ("GRUPO I", "Texto CG1A1-II O terror torna-se total", "intempestiva.", "B - ERRADO. O texto não descreve"):
            self.assertEqual(apoio(herdado, "Maria foi presa. Na situação hipotética apresentada, cabe"), (None, False))
        caso = "Situação hipotética 6A1-I José é servidor"
        self.assertEqual(apoio(caso, "Considerando a situação hipotética 6A1-I, o ato é"), (caso, False))
        self.assertEqual(apoio("violência ou incitação ao ódio.", "Em relação ao texto 1A08, assinale"), (None, True))
        self.assertEqual(apoio("Texto 1A2-II Outro", "De acordo com o texto 1A2-I, é correto"), (None, True))
        self.assertEqual(apoio("", "Considerando a situação descrita no texto 1, é correto", banca="FGV"), (None, True))
        self.assertEqual(apoio("O texto refere-se às três próximas questões. Fernando estacionou", "Fernando cometeu", banca="FGV")[1], False)
        # certo/errado: o comando fica; título, sobra do item anterior e comentário da banca saem
        comando = "Com base na Lei n.º 8.112/1990, julgue os itens a seguir."
        for antes in ("", "GRUPO I ", "DIREITO CONSTITUCIONAL ", "vinculação hierárquica entre delegante e delegado. "):
            self.assertEqual(apoio(antes + comando, "A posse é ato solene", True), (comando, False))
        self.assertEqual(apoio("denúncias ao Conselho.JUSTIFICATIVA - Certo. Nos termos do art. 130-A, julgue", "Compete à AGU", True), (None, False))
        self.assertEqual(apoio("a ampla defesa.", "é nulo o ato", True), (None, True))

    def test_so_vai_a_juridica_com_certeza(self):
        certa = supabase.certamente_juridica
        tcc = '["assunto parece Direito: 51%"]'
        self.assertFalse(certa("O Código de Ética do Serviço Social de 1965 não mencionava princípios", "cita_norma", tcc, "servico_social", False))
        self.assertFalse(certa("Em relação à NR-12, assinale", "cita_norma", '["assunto parece Direito: 93%"]', None, False))
        self.assertTrue(certa("Nos termos da Lei nº 4.320/1964, é receita", "cita_norma", tcc, "contabilidade", False))
        self.assertTrue(certa("No que concerne à nulidade", "termos_juridicos", '["assunto parece Direito: 90%"]', "lingua_portuguesa", False))

    def test_a_que_deixa_de_valer_e_retirada_e_pode_voltar(self):
        for i in range(8):          # para a que sai não parecer troca de banco
            self.api.questions[f"x{i}"] = {"id": f"x{i}", "content_hash": "", "status": "retired"}
        self.enviar()
        supabase.MINIMO_PARA_RETIRAR, antes = 0.5, supabase.MINIMO_PARA_RETIRAR
        self.addCleanup(setattr, supabase, "MINIMO_PARA_RETIRAR", antes)
        self.con.execute("INSERT INTO questao_removida (questao_id) VALUES (?)", (self.ids["roubo"],))
        self.assertEqual(self.enviar()["retiradas"], 1)
        roubo = supabase.id_da_questao(self.ids["roubo"])
        self.assertEqual(self.api.questions[roubo]["status"], "retired")
        self.con.execute("DELETE FROM questao_removida")
        self.enviar()
        self.assertEqual(self.api.questions[roubo]["status"], "published")

    def test_banco_pequeno_nao_retira_as_do_banco_grande(self):
        self.api.questions = {f"x{i}": {"id": f"x{i}", "content_hash": "", "status": "published"} for i in range(50)}
        self.assertEqual(self.enviar()["retiradas"], 0)

    def test_sem_alternativa_ou_anulada_nao_vai(self):
        self.con.execute("UPDATE alternativa SET texto = '' WHERE ordem = 0 AND questao_id = ?", (self.ids["roubo"],))
        self.con.execute("UPDATE aplicacao SET gabarito_status = 'anulada' WHERE questao_id = ?", (self.ids["furto"],))
        self.assertEqual(self.enviar()["no app"], 0)

    def test_gabarito_todo_na_mesma_letra_nao_vai(self):
        caderno, letras = self.con.execute("SELECT caderno_id, letras_json FROM aplicacao").fetchone()
        for n in range(4, 13):
            self.con.execute("INSERT INTO aplicacao VALUES (?, ?, ?, 'B', 'valido', NULL, ?)", (caderno, n, self.ids["crase"], letras))
        self.assertEqual(self.enviar()["no app"], 0)

    def test_artigo_e_lei_do_app(self):
        casos = {"Art. 5º": "5", " Art. 189": "189", "Art. 1.000": "1000", "Art. 6ºA": "6-A", "Art. 10A": "10-A", "Art. 359-M-A": "359-M-A", "Art. 1o": "1", "Arts. 17 a 19": None, "§ 1º": None}
        self.assertEqual({k: supabase.chave_do_artigo(k) for k in casos}, casos)
        leis = [{"id": t + n, "tipo": t, "numero": n, "ano": a, "sigla": s, "esfera": e} for t, n, a, s, e in (
            ("Decreto", "5.452", 1943, "CLT", "Federal"), ("Lei Complementar", "20", 1998, None, "Estadual"), ("Norma", "88", 1988, "CF/88", "Federal"),
            ("Constituição do Estado de São Paulo", "0", 1989, "CE-SP", "Estadual"))]
        achar = supabase.lei_no_app(leis)
        self.assertEqual([achar(n) for n in ("dl:5452:1943", "dec:5452:1943", "lc:20:1998", "cf:1988", "ce:sao-paulo", "res:cnj:1:2010")],
                         ["Decreto5.452", "Decreto5.452", None, "Norma88", "Constituição do Estado de São Paulo0", None])

    def test_chave_que_so_le_e_recusada(self):
        self.assertEqual(supabase.conferir_chave("sb_secret_x"), "sb_secret_x")
        for chave in ("sb_publishable_x", "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoiYW5vbiJ9.x", ""):
            with self.assertRaises(supabase.Erro):
                supabase.conferir_chave(chave)


if __name__ == "__main__":
    unittest.main()
