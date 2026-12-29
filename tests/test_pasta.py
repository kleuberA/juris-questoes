"""Provas baixadas à mão: o que cada PDF é e de qual caderno é cada gabarito. Errar o par é pior que não importar."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas.bancas.pasta import PastaDoConcurso, _data, importar, preparar
from provas.core.db import Banco
from provas.pipeline import Politica

N = 20
TEMAS = ("nulidade", "competência", "recurso", "licitação")        # a 1ª linha de cada página é outra: igual em todas, é cabeçalho


def letras(passo):
    return "".join("ABCDE"[(i * passo + i // 5) % 5] for i in range(N))


def pdf(caminho, paginas):
    import pymupdf
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as d:
        for texto in paginas:
            y, pagina = 40, d.new_page()
            for linha in texto.splitlines():
                pagina.insert_text((50, y), linha, fontsize=8)
                y += 11
        d.save(str(caminho))


def caderno(caminho, capa, assunto):
    questoes = [f"{i}. {TEMAS[(i - 1) // 5].capitalize()}: sobre {assunto}, no ponto {i} do programa, assinale a opção correta.\n"
                + "\n".join(f"({a}) a regra {a}{i} de {assunto} vale em todos os casos" for a in "ABCDE")
                for i in range(1, N + 1)]
    pdf(caminho, [capa, *("\n".join(questoes[k:k + 5]) for k in range(0, N, 5))])


def tabela(titulo, resp):
    return titulo + "\n" + "\n".join(f"{i:03d} - {r}" for i, r in enumerate(resp, 1))


def capa(cargo, extra=""):
    return f"TRIBUNAL REGIONAL\nConcurso Público\n{cargo}\n{extra}\n10 de março de 2024\nINSTRUÇÕES"


class TestPasta(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.base = Path(t.name)
        self.raiz = self.base / "baixadas"
        self.pasta = self.raiz / "FCC" / "TRT 2 2024"

    def ler(self):
        return PastaDoConcurso("FCC", self.pasta, self.base / "r")

    def pares(self, c):
        return {k.arquivo.stem: "".join(t.respostas[i].letra for i in range(1, N + 1)) for k, t in c.pares.values()}

    def test_codigo_e_tipo_escolhem_a_tabela(self):
        caderno(self.pasta / "a01.pdf", capa("Analista Judiciário", "Caderno de Prova 'A01', Tipo 001"), "posse")
        caderno(self.pasta / "b02.pdf", capa("Técnico Judiciário", "Caderno de Prova 'B02', Tipo 001"), "prazo")
        blocos = [("A01 - ANALISTA JUDICIÁRIO", 1, 1), ("A01 - ANALISTA JUDICIÁRIO", 2, 2),
                  ("B02 - TÉCNICO JUDICIÁRIO", 1, 3), ("B02 - TÉCNICO JUDICIÁRIO", 2, 4)]
        pdf(self.pasta / "gabarito_definitivo.pdf",
            [tabela(f"Cargo ou opção {t}\nTipo gabarito {v}", letras(p)) for t, v, p in blocos])
        c = self.ler()
        self.assertEqual(self.pares(c), {"a01": letras(1), "b02": letras(3)}, c.fora)
        self.assertFalse(any(t.preliminar for _, t in c.pares.values()))

    def test_gabarito_de_outro_cargo_nao_entra(self):
        caderno(self.pasta / "prova analista contabil.pdf", capa("Analista Contábil"), "posse")
        caderno(self.pasta / "prova analista.pdf", capa("Analista"), "prazo")
        pdf(self.pasta / "gabarito analista definitivo.pdf", [tabela("ANALISTA", letras(2))])
        c = self.ler()
        self.assertEqual(self.pares(c), {"prova analista": letras(2)}, c.fora)
        self.assertIn("prova analista contabil.pdf", dict(c.fora))

    def test_um_gabarito_que_serviria_para_dois_nao_entra_em_nenhum(self):
        for nome, assunto in (("x1", "posse"), ("x2", "prazo")):
            caderno(self.pasta / f"{nome}.pdf", capa("Analista"), assunto)
        pdf(self.pasta / "definitivo.pdf", [tabela("ANALISTA", letras(2))])
        c = self.ler()
        self.assertFalse(c.pares)
        self.assertEqual(len(c.fora), 2)

    def test_numero_de_respostas_diferente_nao_entra(self):
        caderno(self.pasta / "prova.pdf", capa("Analista"), "posse")
        pdf(self.pasta / "definitivo.pdf", [tabela("ANALISTA", letras(2) + "ABC")])
        self.assertFalse(self.ler().pares)

    def test_definitivo_vence_o_preliminar(self):
        caderno(self.pasta / "prova.pdf", capa("Analista"), "posse")
        pdf(self.pasta / "gabarito preliminar.pdf", [tabela("ANALISTA", letras(1))])
        pdf(self.pasta / "gabarito definitivo.pdf", [tabela("ANALISTA", letras(2))])
        self.assertEqual(self.pares(self.ler()), {"prova": letras(2)})

    def test_importa_uma_vez_so(self):
        caderno(self.pasta / "prova.pdf", capa("Analista"), "posse")
        pdf(self.pasta / "gabarito definitivo.pdf", [tabela("ANALISTA", letras(2))])
        pdf(self.pasta / "edital.pdf", ["EDITAL DE ABERTURA\n1. Das vagas\n2. Das inscrições"])
        db, avisos = Banco(self.base / "provas.db"), []
        self.addCleanup(db.con.close)
        self.assertEqual(importar(self.raiz, db, self.base, Politica(), avisos.append), 1, avisos)
        self.assertTrue(any("edital.pdf" in a for a in avisos))
        lidas = db.con.execute("SELECT numero, letra FROM aplicacao ORDER BY numero").fetchall()
        self.assertEqual("".join(r[1] for r in lidas), letras(2))
        self.assertEqual(tuple(db.con.execute("SELECT id, ano FROM concurso").fetchone()), ("fcc:trt-2-2024", 2024))
        self.assertEqual(importar(self.raiz, db, self.base, Politica(), avisos.append), 0)
        self.assertEqual(db.con.execute("SELECT COUNT(*) FROM aplicacao").fetchone()[0], N)

    def test_data_do_edital_nao_e_a_da_prova(self):
        texto = "Edital nº 1, de 08 de novembro de 2024\nDATA DE APLICAÇÃO: 16 DE FEVEREIRO DE 2025"
        self.assertEqual(_data(texto), date(2025, 2, 16))
        self.assertIsNone(_data("Edital nº 1, de 08 de novembro de 2024"))

    def test_capa_que_lista_todos_os_cargos(self):
        """Vale o "para o cargo de"; a lista de vagas da capa não faz o caderno ser de todos."""
        lista = "PARA O CARGO DE {}\nDATA DE APLICAÇÃO: 10 DE MARÇO DE 2024\nCargos: Direito, Contabilidade"
        for nome, cargo in (("x1", "DIREITO"), ("x2", "CONTABILIDADE")):
            caderno(self.pasta / f"{nome}.pdf", capa("", lista.format(cargo)), cargo.lower())
        pdf(self.pasta / "definitivo.pdf", [tabela("CÓDIGO 1 - DIREITO", letras(1)), tabela("CÓDIGO 2 - CONTABILIDADE", letras(2))])
        c = self.ler()
        self.assertEqual(self.pares(c), {"x1": letras(1), "x2": letras(2)}, c.fora)

    def test_prepara_so_quando_nao_existe(self):
        self.assertTrue(preparar(self.raiz))
        self.assertTrue((self.raiz / "FCC").is_dir())
        self.assertFalse(preparar(self.raiz))


if __name__ == "__main__":
    unittest.main()
