import json
import tempfile
import unittest
from pathlib import Path

from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.core.normalize import hash_questao


def q(n, enun, alts):
    return QuestaoLida(numero=n, enunciado=enun, alternativas=dict(zip("ABCDE", alts)))


A = ["alfa um", "bravo dois", "charlie tres", "delta quatro", "echo cinco"]
B = ["foxtrot seis", "golf sete", "hotel oito", "india nove", "juliet dez"]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Banco(Path(self.tmp.name) / "t.db")
        self.db.upsert_banca("fgv", "FGV")
        self.db.upsert_concurso(Concurso("fgv:x", "fgv", "x", "Concurso X", "http://x"))

    def tearDown(self):
        self.db.fechar()
        self.tmp.cleanup()

    def cad(self, cargo="Contador", tipo="1", esperado=None):
        return Caderno("fgv:x", "http://p.pdf", "sha", cargo=cargo, tipo=tipo,
                       n_questoes_esperado=esperado)

    def n(self, tabela):
        return self.db.con.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]


class TestHash(unittest.TestCase):
    def test_ignora_ordem_letra_e_pontuacao(self):
        a = hash_questao("Qual?", dict(zip("ABC", ["x1", "y2", "z3"])))
        b = hash_questao("qual", {"A": "(A) z3.", "B": "x1", "C": "y2"})
        self.assertEqual(a, b)

    def test_conteudo_diferente_muda_id(self):
        self.assertNotEqual(hash_questao("a", {"A": "x"}), hash_questao("b", {"A": "x"}))


class TestImportacao(Base):
    def test_tipos_embaralhados_viram_uma_questao(self):
        t1 = [q(1, "Pergunta um", A), q(2, "Pergunta dois", B)]
        # tipo 2: ordem das questões e das alternativas trocadas
        t2 = [q(1, "Pergunta dois", B[::-1]), q(2, "Pergunta um", A[::-1])]
        r1 = self.db.importar_caderno(
            self.cad(tipo="1"), t1, {1: GabaritoItem("A"), 2: GabaritoItem("B")})
        r2 = self.db.importar_caderno(
            self.cad(tipo="2"), t2, {1: GabaritoItem("D"), 2: GabaritoItem("E")})
        self.assertEqual((r1.novas, r1.reaproveitadas), (2, 0))
        self.assertEqual((r2.novas, r2.reaproveitadas), (0, 2))
        self.assertTrue(r1.ok and r2.ok, (r1.alertas, r2.alertas))
        self.assertEqual(self.n("questao"), 2)
        self.assertEqual(self.n("aplicacao"), 4)

    def test_gabarito_divergente_entre_tipos_gera_alerta(self):
        self.db.importar_caderno(self.cad(tipo="1"), [q(1, "P", A)], {1: GabaritoItem("A")})
        r = self.db.importar_caderno(self.cad(tipo="2"), [q(1, "P", A)], {1: GabaritoItem("B")})
        self.assertEqual(r.status, "revisar")
        self.assertTrue(any("diverge" in a for a in r.alertas))

    def test_cargos_diferentes_mesma_questao_sem_repetir(self):
        self.db.importar_caderno(self.cad("Contador"), [q(1, "Comum", A)], {1: GabaritoItem("C")})
        self.db.importar_caderno(self.cad("Analista"), [q(5, "Comum", A)], {5: GabaritoItem("C")})
        self.assertEqual(self.n("questao"), 1)
        self.assertEqual(self.n("cargo"), 2)

    def test_reimportar_e_idempotente(self):
        args = (self.cad(), [q(1, "P", A)], {1: GabaritoItem("A")})
        self.db.importar_caderno(*args)
        self.db.importar_caderno(*args)
        self.assertEqual((self.n("caderno"), self.n("aplicacao"), self.n("questao")), (1, 1, 1))

    def test_tipo_nulo_tambem_e_unico(self):
        args = (self.cad(tipo=None), [q(1, "P", A)], {1: GabaritoItem("A")})
        self.db.importar_caderno(*args)
        self.db.importar_caderno(*args)
        self.assertEqual(self.n("caderno"), 1)

    def test_portoes_de_qualidade(self):
        r = self.db.importar_caderno(
            self.cad(esperado=3), [q(1, "P", A), q(3, "Q", ["so", "duas", "tres"][:3])],
            {1: GabaritoItem("Z")})
        texto = " | ".join(r.alertas)
        for trecho in ("sequencial", "esperado 3", "alternativas inválidas", "não existe", "sem gabarito"):
            self.assertIn(trecho, texto)
        self.assertEqual(r.status, "revisar")

    def test_anulada_nao_exige_letra(self):
        r = self.db.importar_caderno(
            self.cad(), [q(1, "P", A)], {1: GabaritoItem(None, "anulada")})
        self.assertTrue(r.ok, r.alertas)

    def test_vocabulario_invalido_e_rejeitado(self):
        with self.assertRaises(ValueError):
            Caderno("fgv:x", "u", "s", fase="oral")


class TestExport(Base):
    def test_export_unico_com_todos_os_cargos(self):
        comum, outra = "Questão comum aos dois cargos", "Questão que só o tipo dois traz"
        self.db.importar_caderno(self.cad("Contador", "1"), [q(1, comum, A)], {1: GabaritoItem("C")})
        self.db.importar_caderno(self.cad("Analista", "1"), [q(1, comum, A[::-1])], {1: GabaritoItem("C")})
        self.db.importar_caderno(self.cad("Analista", "2", esperado=9), [q(1, outra, B)], {1: GabaritoItem("A")})
        saida = Path(self.tmp.name) / "o.jsonl"
        n = self.db.exportar_jsonl(saida)  # o 3º caderno está em 'revisar'
        regs = [json.loads(l) for l in saida.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(n, 1)
        self.assertEqual(regs[0]["cargos"], ["Analista", "Contador"])
        self.assertEqual(len(regs[0]["aplicacoes"]), 2)
        self.assertEqual(regs[0]["alt_correta_texto"], "charlie tres")
        # a letra de cada aplicação aponta para a alternativa certa no próprio caderno
        self.assertEqual(self.db.exportar_jsonl(saida, incluir_revisar=True), 2)


class TestCertoErrado(Base):
    """Item Certo/Errado (Cebraspe): letra guardada é posicional (A/B), igual à da múltipla escolha."""

    def importar(self, numero, letra, tipo="1"):
        item = QuestaoLida(numero, "Julgue o item seguinte sobre o tema tratado no texto base.",
                           {"C": "Certo", "E": "Errado"})
        return self.db.importar_caderno(self.cad(tipo=tipo), [item], {numero: GabaritoItem(letra)})

    def test_letra_vira_posicao_e_export_marca_o_formato(self):
        self.importar(1, "E")
        letra, = self.db.con.execute("SELECT letra FROM aplicacao").fetchone()
        self.assertEqual(letra, "B")
        saida = Path(self.tmp.name) / "ce.jsonl"
        self.db.exportar_jsonl(saida, incluir_revisar=True)
        reg = json.loads(saida.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(reg["formato"], "certo_errado")
        self.assertEqual(reg["alternativas"], {"A": "Certo", "B": "Errado"})
        self.assertEqual((reg["resposta_correta"], reg["aplicacoes"][0]["letra"]), ("B", "B"))

    def test_gabarito_divergente_entre_cadernos_e_detectado(self):
        self.importar(1, "C", tipo="1")
        r = self.db.importar_caderno(self.cad(tipo="2"), [QuestaoLida(
            1, "Julgue o item seguinte sobre o tema tratado no texto base.", {"C": "Certo", "E": "Errado"})],
            {1: GabaritoItem("E")})
        self.assertIn("diverge", " ".join(r.alertas))


if __name__ == "__main__":
    unittest.main()
