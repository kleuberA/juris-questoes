import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from provas import areas, dados_api, limpeza
from provas.bancas.base import BancaAdapter, ConcursoRef, Documento
from provas.busca import buscar_periodo
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida
from provas.enrich import disciplinas, juridica
from provas.lote import parse_anos

# enunciado -> (disciplina, status da disciplina, nível jurídico)
CASOS = {"crase no texto": ("lingua_portuguesa", "ok", "nao"),
         "anatomia do joelho": ("medicina", "ok", "revisar"),
         "furto qualificado": ("direito_penal", "ok", "sim"),
         "contrato de locacao": ("direito_civil", "ok", "sim"),
         "lei 8112 na gestao": ("administracao", "ok", "sim"),
         "assunto duvidoso": ("medicina", "revisar", "revisar"),
         "sem disciplina alguma": (None, "revisar", "nao")}


class TestAreas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.caminho = Path(self.tmp.name) / "p.db"
        b = Banco(self.caminho)
        b.upsert_banca("fgv", "FGV")
        b.upsert_concurso(Concurso("fgv:a", "fgv", "a", "Concurso A", "u", ano=2025))
        qs = [QuestaoLida(i, t, {l: f"{t} alternativa {l}" for l in "ABCDE"}) for i, t in enumerate(CASOS, 1)]
        b.importar_caderno(Caderno("fgv:a", "u-a", "s", data_aplicacao=date(2025, 3, 1)), qs,
                           {q.numero: GabaritoItem("A") for q in qs})
        b.fechar()
        self.con = sqlite3.connect(self.caminho)
        self.con.executescript(disciplinas.ESQUEMA + juridica.ESQUEMA)
        self.ids = {r[1]: r[0] for r in self.con.execute("SELECT id, enunciado FROM questao")}
        for t, (disc, status, nivel) in CASOS.items():
            self.con.execute("INSERT INTO questao_disciplina VALUES (?,?,?,1,'cabecalho','[]',NULL,1)",
                             (self.ids[t], disc, status))
            self.con.execute("INSERT INTO questao_juridica VALUES (?,?,0,'teste','[]',1)", (self.ids[t], nivel))
        self.con.commit()

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def fora(self):
        rem = {r[0] for r in self.con.execute("SELECT questao_id FROM questao_removida")}
        return {t for t, i in self.ids.items() if i in rem}

    def test_padrao_fica_so_direito_e_legislacao(self):
        self.assertEqual(areas.aplicar(self.con), {"fora": 3, "dentro": 4})
        self.assertEqual(self.fora(), {"crase no texto", "anatomia do joelho", "sem disciplina alguma"})

    def test_areas_especificas_tiram_o_resto_do_direito(self):
        areas.definir(self.con, ["penal"])
        self.assertEqual(set(self.ids) - self.fora(), {"furto qualificado", "assunto duvidoso"})

    def test_mudar_de_ideia_devolve_e_respeita_remocao_manual(self):
        self.con.execute("CREATE TABLE IF NOT EXISTS questao_removida (questao_id TEXT PRIMARY KEY, motivo TEXT)")
        self.con.execute("INSERT INTO questao_removida (questao_id, motivo) VALUES (?, 'duplicada')",
                         (self.ids["crase no texto"],))
        areas.aplicar(self.con)
        areas.definir(self.con, None)
        self.assertEqual(self.fora(), {"crase no texto", "sem disciplina alguma"})     # a 2ª: não jurídica, automática
        limpeza.definir_automatica(self.con, {"ligada": False})
        self.assertEqual(self.fora(), {"crase no texto"})
        self.assertFalse(areas.situacao(self.con)["filtro_ligado"])

    def test_questao_conferida_nunca_sai(self):
        self.con.execute("INSERT INTO conferencia (questao_id, estado) VALUES (?, 'ok')", (self.ids["crase no texto"],))
        areas.aplicar(self.con)
        self.assertNotIn("crase no texto", self.fora())

    def test_resolver(self):
        self.assertEqual(areas.resolver(["penal"]), {"direito_penal", "direito_processual_penal"})
        self.assertEqual(areas.resolver(["Direito Civil"]), {"direito_civil"})
        self.assertEqual(areas.resolver(["direito"]), set(areas.JURIDICAS))
        with self.assertRaises(ValueError):
            areas.resolver(["astrologia"])

    def test_api(self):
        post = lambda a: dados_api.api_post(self.con, "/api/dados/areas", {"areas": a})
        self.assertEqual(post(["direito_penal"])[1], 200)
        d, status = dados_api.api_get(self.con, "/api/dados/areas", {})
        self.assertEqual((status, [x["id"] for x in d["disciplinas"] if x["escolhida"]]), (200, ["direito_penal"]))
        self.assertEqual([post(x)[1] for x in ([], "penal", ["xyz"], None)], [400, 400, 400, 200])


class Contadora(BancaAdapter):
    id, nome = "falsa", "Falsa"

    def __init__(self):
        self.abertas = []

    def listar_concursos(self, cliente):
        return [ConcursoRef(s, s, "u") for s in ("a19", "b22", "c10")]

    def obter_concurso(self, cliente, slug):
        raise NotImplementedError

    def listar_documentos(self, cliente, ref):
        self.abertas.append(ref.slug)
        return [Documento("prova_objetiva", "u" + ref.slug, "Tipo 1", data=date(2000 + int(ref.slug[1:]), 5, 1))]

    ler_caderno = ler_gabarito = obter_concurso


class TestPeriodo(unittest.TestCase):
    def test_abre_cada_pagina_uma_vez(self):
        banca = Contadora()
        res = buscar_periodo(banca, None, None, set(range(2019, 2027)), so_listar=True, cliente=object(),
                             log=lambda *_: None)
        self.assertEqual([r.slug for r in res], ["a19", "b22"])
        self.assertEqual(banca.abertas, ["a19", "b22"])

    def test_anos_em_aberto(self):
        self.assertEqual(parse_anos("2019-"), set(range(2019, date.today().year + 1)))


if __name__ == "__main__":
    unittest.main()
