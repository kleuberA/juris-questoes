"""Artigo pela cópia fiel do que o gabarito dá como verdadeiro (enrich/copia.py)."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from provas.enrich import copia
from provas.enrich.alinhamento import Indice, Sugestao, _pergunta_unica

ERRO = "São anuláveis os negócios jurídicos, quando as declarações de vontade emanarem de erro substancial que poderia ser percebido por pessoa de diligência normal"
LICENCA = "A licença somente será deferida se a assistência direta do servidor for indispensável e não puder ser prestada simultaneamente com o exercício do cargo"
CONTA = "O erro de cálculo apenas autoriza a retificação da declaração de vontade manifestada pelas partes contratantes"
ENSINO = "Compete ao Poder Público recensear os educandos no ensino fundamental, fazer-lhes a chamada e zelar pela frequência à escola"
LEIS = [("lei:10406:2002", "138", ERRO), ("lei:10406:2002", "143", CONTA), ("lei:8112:1990", "83", LICENCA), ("lei:8112:1990", "1", "Esta Lei institui o regime jurídico dos servidores públicos civis da União, das autarquias e das fundações públicas federais"),
        ("cf:1988", "208", ENSINO), ("lei:8069:1990", "54", "É dever do Estado assegurar à criança atendimento em creche e pré-escola às crianças de zero a cinco anos de idade")]


class TestCopia(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.caminho = Path(self.pasta.name) / "b.db"
        con = sqlite3.connect(self.caminho)
        con.executescript("""CREATE TABLE norma_dispositivo (norma_id, artigo, seq, texto, rubrica, secao);
            CREATE TABLE questao (id TEXT PRIMARY KEY, enunciado, alt_correta_ordem);
            CREATE TABLE alternativa (questao_id, ordem, texto);
            CREATE TABLE questao_norma (questao_id, norma_id);
            CREATE TABLE questao_juridica (questao_id PRIMARY KEY, nivel, pontos, regra, motivos, versao);""")
        con.executemany("INSERT INTO norma_dispositivo VALUES (?,?,?,?,NULL,NULL)", [(n, a, i, t) for i, (n, a, t) in enumerate(LEIS)])
        con.commit()
        self.indice = Indice(con)
        self.leis = copia.Leis(self.indice)
        con.close()

    def tearDown(self):
        self.pasta.cleanup()

    def achar(self, enunciado, certa, citadas=(), outras=()):
        return [(n, a) for n, a, *_ in copia.achar(self.leis, set(citadas), enunciado, certa, outras)]

    def test_a_resposta_certa_diz_a_lei_e_o_artigo_mesmo_sem_citar(self):
        self.assertEqual(self.achar("Assinale a afirmativa correta.", ERRO + "."), [("lei:10406:2002", "138")])

    def test_quem_pede_a_incorreta_troca_o_artigo_que_cobra(self):
        trocada = ERRO.replace("São anuláveis", "São nulos")
        self.assertEqual(self.achar("Assinale a afirmativa incorreta.", trocada), [("lei:10406:2002", "138")])

    def test_a_excecao_costuma_vir_de_outro_artigo(self):
        self.assertEqual(self.achar("As opções a seguir apresentam regras sobre o tema, à exceção de uma. Assinale-a.", ERRO), [])
        self.assertEqual(self.achar("Todas as afirmativas estão corretas, exceto uma. Assinale-a.", ERRO), [])
        self.assertEqual(self.achar("São deveres do Estado, EXCETO:", ERRO), [])
        self.assertEqual(self.achar("O réu opôs exceção de verdade. Assinale a correta.", ERRO), [("lei:10406:2002", "138")])

    def test_quem_pede_a_incorreta_da_as_outras_como_certas_mas_uma_so_nao_basta(self):
        curta = "O erro de cálculo apenas autoriza a retificação da declaração de vontade manifestada"
        falsa = "Nenhuma das anteriores"
        self.assertEqual(self.achar("Assinale a incorreta.", falsa, outras=[CONTA, ENSINO]), [])
        self.assertEqual(self.achar("Assinale a incorreta.", falsa, outras=[CONTA, ENSINO, curta]), [("lei:10406:2002", "143")])
        self.assertEqual(self.achar("Assinale a correta.", falsa, outras=[CONTA, curta]), [])         # aqui as outras são as erradas

    def test_o_item_falso_tambem_diz_o_artigo(self):
        itens = f"Analise as afirmativas. I. {ERRO}. II. {LICENCA}. III. {CONTA}. Está correto o que se afirma em"
        self.assertEqual(self.achar(itens, "I e III, apenas."), [("lei:10406:2002", "138"), ("lei:10406:2002", "143"), ("lei:8112:1990", "83")])
        self.assertEqual([x[2] for x in copia.achar(self.leis, set(), itens, "I e III, apenas.")], ["item", "item", "item_falso"])
        vf = f"Julgue. ( ) {ERRO}. ( ) {LICENCA}. As afirmativas são, respectivamente,"
        self.assertEqual(self.achar(vf, "F – V."), [("lei:10406:2002", "138"), ("lei:8112:1990", "83")])
        self.assertEqual(self.achar(vf, "F – V – V."), [])          # três notas para dois itens: não se sabe qual é qual

    def test_julgar_vale_o_certo_e_o_errado_que_so_troca_um_detalhe(self):
        self.assertEqual(self.achar(ERRO + ".", "Certo"), [("lei:10406:2002", "138")])
        self.assertEqual(self.achar(ERRO.replace("São", "Não são") + ".", "Errado"), [("lei:10406:2002", "138")])
        self.assertEqual(self.achar("A licença será deferida a qualquer servidor que a pedir, sem prova da necessidade da assistência.", "Errado"), [])

    def test_lei_do_estado_que_copia_a_federal_nao_confirma_a_federal(self):
        self.assertEqual(self.achar("Sobre a licença, assinale a correta.", LICENCA, ["lc:68:1992"]), [])             # citada e sem texto
        self.assertEqual(self.achar("Segundo as Normas de Serviço da Corregedoria, assinale a correta.", LICENCA), [])
        self.assertEqual(self.achar("William é servidor público do Estado de Rondônia. Assinale a correta.", LICENCA), [])
        self.assertEqual(self.achar("Segundo a Lei nº 8.112/1990, assinale a correta.", LICENCA, ["lei:8112:1990"]), [("lei:8112:1990", "83")])

    def test_ano_errado_na_citacao_da_lei(self):
        self.assertEqual(self.achar("Segundo a Lei nº 10.406/2003, é correto afirmar:", ERRO, ["lei:10406:2003"]), [("lei:10406:2002", "138")])

    def test_a_lei_citada_manda(self):
        ditas = f"Avalie, com base no ECA. ( ) {LEIS[5][2]}. ( ) {ENSINO}. As afirmativas são"
        self.assertEqual(self.achar(ditas, "V – V.", ["lei:8069:1990"]), [("lei:8069:1990", "54")])

    def test_artigos_gemeos_e_artigo_1_nao_decidem(self):
        self.indice.trechos["lei:9:2000"], self.indice.unidades["lei:9:2000"] = self.indice.trechos["cf:1988"], [("7", 9, ENSINO)]
        self.leis = copia.Leis(self.indice)
        self.assertEqual(self.achar("Assinale a correta.", ENSINO), [])
        self.assertEqual(self.achar("Assinale a correta.", LEIS[3][2]), [])

    def test_lei_que_nao_valia_no_dia_da_prova_nao_ganha_da_que_valia(self):
        da_cf = self.indice.trechos.pop("cf:1988"), self.indice.unidades.pop("cf:1988")        # a mesma frase em duas leis, uma revogada
        for lei, artigo in (("lei:5869:1973", "20"), ("lei:13105:2015", "85")):
            self.indice.trechos[lei], self.indice.unidades[lei] = da_cf[0], [(artigo, 9, ENSINO)]
        self.leis = copia.Leis(self.indice)
        artigos = lambda anos, citadas=(): [x[0] for x in copia._procurar(self.leis, set(citadas), "Assinale a correta.", ENSINO, (), anos)[0]]
        self.assertEqual(artigos(None), [])                                 # sem data, as duas empatam
        self.assertEqual(artigos((2024, 2024)), ["lei:13105:2015"])
        self.assertEqual(artigos((2012, 2012)), ["lei:5869:1973"])
        self.assertEqual(artigos((2012, 2024)), [])
        self.assertEqual(artigos((2024, 2024), ["lei:5869:1973"]), ["lei:5869:1973"])       # a questão fala da antiga

    def test_executar_grava_e_da_como_de_direito(self):
        con = sqlite3.connect(self.caminho)
        con.executemany("INSERT INTO questao VALUES (?,?,0)", [("a", "Assinale a correta."), ("b", "Assinale a correta.")])
        con.executemany("INSERT INTO alternativa VALUES (?,0,?)", [("a", ERRO), ("b", "O triângulo equilátero tem os três lados iguais entre si e três ângulos iguais")])
        con.executemany("INSERT INTO questao_juridica VALUES (?,?,0,?,'[]',6)", [("a", "revisar", "x"), ("b", "nao", "x"), ("velha", "sim", copia.REGRA)])
        con.commit()
        for _ in range(2):          # repetir não muda nada
            self.assertEqual(copia.executar(self.caminho, self.indice), {"questões": 1, "artigos": 1, "dadas como de Direito": 1})
        self.assertEqual(con.execute("SELECT questao_id, nivel, regra FROM questao_juridica ORDER BY 1").fetchall(), [("a", "sim", copia.REGRA), ("b", "nao", "x")])
        con.close()

    def test_apoio_e_so_para_o_artigo_que_o_reordenador_ja_apontou(self):
        resposta = "Houve simples engano de conta, que autoriza a retificação da declaração de vontade manifestada pelas partes, sem anular o negócio"
        copias, apoios = copia._procurar(self.leis, set(), "Assinale a correta.", resposta, ())
        self.assertEqual((copias, [x[:2] for x in apoios]), ([], [("lei:10406:2002", "143")]))

    def test_resposta_de_uma_palavra_tambem_e_unica(self):
        self.assertTrue(_pergunta_unica("A modalidade obrigatória para bens comuns é", "pregão"))
        self.assertFalse(_pergunta_unica("O pregão é obrigatório.", "Certo"))
        self.assertEqual(Sugestao("cf:1988", "5", "copia", 1.0).status, "revisar")


if __name__ == "__main__":
    unittest.main()
