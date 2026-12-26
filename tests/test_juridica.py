import unittest

from provas.enrich import juridica, texto_juridico

CE = {"A": "Certo", "B": "Errado"}


def nivel(enunciado, alternativas=CE, **k):
    return juridica.classificar(enunciado, alternativas, **k)[0]


class TestJuridicaSemLei(unittest.TestCase):
    def test_direito_sem_citar_lei(self):
        for t in ("A novação extingue a obrigação anterior e exige o ânimo de novar, expresso ou tácito mas inequívoco, do credor e do devedor.",
                  "Caio, querendo matar Tício, dispara contra ele e erra o alvo, atingindo Mévio, que morre. Nesse caso, Caio responde por homicídio doloso consumado, em razão do erro na execução.",
                  "O ato administrativo praticado por agente incompetente pode ser convalidado pela autoridade competente, com efeitos retroativos.",
                  "O controle difuso de constitucionalidade pode ser exercido por qualquer juiz, no exame do caso concreto."):
            self.assertEqual(nivel(t), "sim", t)

    def test_outros_assuntos(self):
        for t in ("Uma urna contém cinco bolas brancas e três bolas pretas. Retirando-se duas bolas ao acaso, sem reposição, a probabilidade de que as duas tenham a mesma cor é maior que um terço.",
                  "A insuficiência respiratória do paciente decorre da redução da ventilação alveolar e da retenção de gás carbônico."):
            self.assertEqual(nivel(t), "nao", t)

    def test_texto_curto_demais_fica_para_voce_olhar(self):
        self.assertEqual(nivel("O prazo mencionado no texto está correto."), "revisar")
        # curta, mas de outra matéria sem dúvida nenhuma: sai
        self.assertEqual(nivel("Se uma matriz quadrada tem determinante nulo, então o sistema linear associado não tem solução única."),
                         "nao")

    def test_lingua_espanhola_sai(self):
        self.assertEqual(nivel("Respecto al texto, la forma verbal subrayada en el primer párrafo se encuentra en el tiempo"), "nao")

    def test_lei_citada_so_quando_pertinente_nao_basta(self):
        apoio = "A respeito de programação de obras e considerando, quando pertinente, a Lei n.º 14.133/2021 e suas alterações, julgue os itens."
        self.assertEqual(juridica.classificar("O BDI corresponde ao valor das despesas diretas e do lucro da empresa.", CE, apoio=apoio)[0],
                         "revisar")
        self.assertEqual(juridica.classificar("O estudo técnico preliminar é a primeira etapa do planejamento da contratação.", CE,
                                              apoio="Com base na Lei n.º 14.133/2021, julgue os itens.")[0], "sim")

    def test_o_comando_do_certo_ou_errado_conta(self):
        item = "As fundações públicas devem divulgar de maneira sistemática todas as suas informações."
        apoio = "Com base na Lei n.º 12.527/2011, julgue os itens a seguir."
        self.assertEqual(juridica.classificar(item, CE, apoio=apoio)[::2][:2], ("sim", "cita_norma"))
        texto = "A Constituição Federal de 1988 foi promulgada em outubro. No que se refere aos aspectos linguísticos do texto, julgue os itens."
        self.assertEqual(nivel("A substituição de um termo pelo outro manteria a correção do período.", apoio=texto), "nao")

    def test_texto_base_comum_nao_conta(self):
        self.assertEqual(texto_juridico.contexto("A Lei nº 8.112/1990 mudou o serviço público. Autor X, jornal Y."), "")

    def test_plurais_e_normas_regulamentadoras(self):
        for t in ("as Resoluções CFESS n.º 582/2010 e n.º 785/2016", "as Leis nº 8.112/1990", "as normas regulamentadoras em vigor"):
            self.assertIsNotNone(juridica.REGEX_NORMA_CITADA.search(t), t)

    def test_treino_aprende_a_separar(self):
        docs = [texto_juridico.sinais(t) for t in ["recurso do reu na sentenca"] * 5 + ["celula da planilha no computador"] * 5]
        m = texto_juridico.treinar(docs, [1] * 5 + [0] * 5)
        self.assertGreater(texto_juridico.probabilidade("sentenca do reu", modelo=m), 0.7)
        self.assertLess(texto_juridico.probabilidade("planilha no computador", modelo=m), 0.3)


if __name__ == "__main__":
    unittest.main()
