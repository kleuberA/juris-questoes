import unittest

from provas.enrich.disciplinas import (DISCIPLINAS, Decisao, canonizar_rotulo, decidir, disciplinas_do_cargo,
                                       pontuar, suavizar, validar_blocos)

ALTS = {"A": "I, apenas.", "B": "II, apenas.", "C": "I e II, apenas.", "D": "II e III, apenas.", "E": "I, II e III."}


class TestRotulos(unittest.TestCase):
    def test_caixa_acento_e_nocoes(self):
        for raw in ("DIREITO PENAL", "Direito Penal", "  direito  penal "):
            self.assertEqual(canonizar_rotulo(raw), ("especifico", ["direito_penal"]))
        self.assertEqual(canonizar_rotulo("Noções de Direito Constitucional"), ("especifico", ["direito_constitucional"]))
        self.assertEqual(canonizar_rotulo("DIREITOS PROCESSUAL CIVIL"), ("especifico", ["direito_processual_civil"]))

    def test_rotulo_cortado_na_quebra_de_linha(self):
        self.assertEqual(canonizar_rotulo("Administração Financeira e"), ("especifico", ["afo"]))
        self.assertEqual(canonizar_rotulo("Direito da Criança, do Adolescente e do"),
                         ("especifico", ["direito_crianca_adolescente"]))
        self.assertEqual(canonizar_rotulo("História e Geografia do Estado de"), ("composto", ["historia", "geografia"]))

    def test_composto_e_generico(self):
        self.assertEqual(canonizar_rotulo("Direito Civil e Processual Civil"),
                         ("composto", ["direito_civil", "direito_processual_civil"]))
        for raw in ("CONHECIMENTOS ESPECÍFICOS", "Conhecimentos Gerais", None, ""):
            self.assertEqual(canonizar_rotulo(raw)[0], "generico")

    def test_todo_rotulo_real_do_banco_tem_destino(self):
        reais = ["Atualidades", "Auditoria Governamental", "Contabilidade Geral e Governamental",
                 "Contabilidade e Orçamento Público", "Direito Coletivo do Trabalho", "Direito Constitucional do Trabalho",
                 "Direito Digital", "Direito Internacional e Comunitário", "Direitos Humanos e Direitos Humanos",
                 "Estatuto da Criança e da Adolescência", "Gestão Patrimonial e Logística", "Gestão de Parcerias",
                 "Gestão e Fiscalização de Contratos", "LEGISLAÇÃO INSTITUCIONAL", "Legislação Educacional",
                 "Raciocínio Lógico Matemático", "Conhecimentos de Informática", "História do Amapá"]
        for raw in reais:
            self.assertIn(canonizar_rotulo(raw)[0], ("especifico", "composto"), raw)

    def test_vocabulario_fechado(self):
        ids = [d.id for d in DISCIPLINAS]
        self.assertEqual(len(ids), len(set(ids)))


class TestCargo(unittest.TestCase):
    def test_cargo_de_area_unica(self):
        self.assertEqual(disciplinas_do_cargo("(Magisterio) Professor de Biologia"), ["biologia"])
        self.assertEqual(disciplinas_do_cargo("Técnico Legislativo - Técnico em Enfermagem"), ["enfermagem"])

    def test_cargo_juridico_ou_policial_nao_diz_a_subarea(self):
        for c in ("Juiz Substituto", "Procurador Jurídico", "Cabo PM", "Analista Legislativo - Direito"):
            self.assertEqual(disciplinas_do_cargo(c), ["@direito"], c)


class TestDecisao(unittest.TestCase):
    def test_cabecalho_confirmado(self):
        p = pontuar("Acerca do concurso de agentes e do arrependimento eficaz no Código Penal, analise.", ALTS)
        d = decidir("DIREITO PENAL", [], p)
        self.assertEqual((d.disciplina_id, d.status, d.origem), ("direito_penal", "ok", "cabecalho"))

    def test_cabecalho_contestado_vai_para_revisao(self):
        # caso real (ADAB 2024): questão de agropecuária sob o cabeçalho "Direito Constitucional"
        enun = ("Na unidade produtiva agropecuária, a vacinação do rebanho bovino contra a febre aftosa e a brucelose, "
                "com inspeção de produtos de origem animal, é exigida pela defesa agropecuária.")
        d = decidir("Noções de Direito Constitucional", [], pontuar(enun, ALTS))
        self.assertEqual(d.status, "revisar")
        self.assertEqual((d.disciplina_id, d.alternativa), ("agropecuaria", "direito_constitucional"))

    def test_texto_sozinho_nunca_e_ok(self):
        p = pontuar("Sobre a prisão preventiva, o inquérito policial e a audiência de custódia, assinale.", ALTS)
        d = decidir(None, [], p)
        self.assertEqual((d.disciplina_id, d.status), ("direito_processual_penal", "revisar"))
        d = decidir("Conhecimentos Específicos", ["Juiz Substituto"], p)
        self.assertEqual((d.disciplina_id, d.status), ("direito_processual_penal", "revisar"))

    def test_cargo_confirmado_pelo_texto(self):
        p = pontuar("A fotossíntese ocorre nos cloroplastos de células vegetais; sobre o DNA desses organismos,", ALTS)
        d = decidir("Conhecimentos Específicos", ["(Magisterio) Professor de Biologia"], p)
        self.assertEqual((d.disciplina_id, d.status, d.origem), ("biologia", "ok", "cargo"))
        d = decidir("Conhecimentos Específicos", ["(Magisterio) Professor de Biologia"], pontuar("Assinale.", ALTS))
        self.assertEqual(d.status, "revisar")

    def test_composto_so_com_desempate_claro(self):
        p = pontuar("Sobre a petição inicial, a contestação, a reconvenção e a tutela de urgência no CPC,", ALTS)
        d = decidir("Direito Civil e Processual Civil", [], p)
        self.assertEqual((d.disciplina_id, d.status), ("direito_processual_civil", "ok"))
        d = decidir("Direito Civil e Processual Civil", [], pontuar("Assinale a correta.", ALTS))
        self.assertEqual(d.status, "revisar")


def ok(did, conf=0.97):
    return Decisao(did, "ok", conf, "cabecalho", [])


class TestBlocos(unittest.TestCase):
    def test_neutra_entre_confirmadas_herda_e_cauda_neutra_nao(self):
        rot = ["Raciocínio Lógico"] * 5
        decs = [ok("raciocinio_logico"), ok("raciocinio_logico", 0.9), ok("raciocinio_logico"),
                ok("raciocinio_logico", 0.9), ok("raciocinio_logico", 0.9)]
        saida = validar_blocos(rot, decs)
        self.assertEqual([d.status for d in saida], ["ok", "ok", "ok", "ok", "revisar"])

    def test_bloco_grande_pouco_confirmado_e_suspeito(self):
        # caso real (Nova Iguaçu): "Raciocínio Lógico" vazou sobre as questões de saúde
        rot = ["Raciocínio Lógico"] * 10
        decs = [ok("raciocinio_logico"), ok("raciocinio_logico", 0.9), ok("raciocinio_logico")] + \
               [ok("raciocinio_logico", 0.9)] * 7
        saida = validar_blocos(rot, decs)
        self.assertEqual([d.status for d in saida[:3]], ["ok", "revisar", "ok"])
        self.assertTrue(all(d.status == "revisar" for d in saida[3:]))

    def test_vizinhas_preenchem_lacuna_curta(self):
        pts = [{"biologia": 3}, {}, {"biologia": 2}]
        decs = [Decisao("biologia", "ok", 0.9, "cargo", []), Decisao(None, "revisar", 0.0, "nenhuma", []),
                Decisao("biologia", "ok", 0.9, "cargo", [])]
        saida = suavizar(decs, pts)
        self.assertEqual((saida[1].disciplina_id, saida[1].status, saida[1].origem), ("biologia", "ok", "vizinhas"))

    def test_vizinhas_nao_atropelam_texto_de_outra_area(self):
        pts = [{"biologia": 3}, {"direito_penal": 8}, {"biologia": 2}]
        decs = [Decisao("biologia", "ok", 0.9, "cargo", []),
                Decisao("direito_penal", "revisar", 0.6, "conteudo", [], None),
                Decisao("biologia", "ok", 0.9, "cargo", [])]
        self.assertEqual(suavizar(decs, pts)[1].status, "revisar")


if __name__ == "__main__":
    unittest.main()
