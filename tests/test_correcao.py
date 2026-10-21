import json
import tempfile
import unittest
from pathlib import Path

from provas import correcao
from provas.core.db import Banco
from provas.core.models import Caderno, Concurso, GabaritoItem, QuestaoLida

ENUN = "Sobre a prescrição das obrigações no ordenamento, assinale a afirmativa correta entre as seguintes."
ALTS = ["Primeira alternativa bem distinta.", "Segunda alternativa bem distinta.",
        "Terceira alternativa bem distinta.", "Quarta alternativa bem distinta."]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Banco(Path(self.tmp.name) / "t.db")
        self.db.upsert_banca("x", "X")
        self.db.upsert_concurso(Concurso("x:c", "x", "c", "C", "http://c"))

    def tearDown(self):
        self.db.fechar()
        self.tmp.cleanup()

    def imp(self, tipo, alts, gab_letra, enun=ENUN, numero=1):
        q = QuestaoLida(numero, enun, dict(zip("ABCDE"[:len(alts)], alts)))
        return self.db.importar_caderno(Caderno("x:c", "u", "sha", cargo="Único", tipo=tipo), [q],
                                        {numero: GabaritoItem(gab_letra)})

    def qid(self):
        return self.db.con.execute("SELECT id FROM questao").fetchone()[0]

    def linhas(self):
        return [tuple(r) for r in self.db.con.execute(
            "SELECT k.tipo, a.letra, a.gabarito_status FROM aplicacao a JOIN caderno k ON k.id=a.caderno_id "
            "ORDER BY k.tipo")]


class Correcao(Base):
    def dois_cadernos(self):
        # tipo 2 tem as alternativas embaralhadas: a certa (Segunda) é B no tipo 1 e D no tipo 2
        self.imp("1", ALTS, "B")
        self.imp("2", [ALTS[3], ALTS[0], ALTS[2], ALTS[1]], "D")

    def test_corrigir_muda_texto_e_acerta_a_letra_em_cada_caderno_embaralhado(self):
        self.dois_cadernos()
        qid = self.qid()
        correcao.corrigir(self.db.con, qid, ENUN + " (corrigida)", None,
                          {"A": ALTS[0], "B": ALTS[1], "C": "Terceira CORRIGIDA.", "D": ALTS[3]}, "C")
        # a certa agora é a "Terceira": C no tipo 1; no tipo 2 ela está na posição C também (ordem embaralhada)
        self.assertEqual(self.linhas(), [("1", "C", "valido"), ("2", "C", "valido")])
        q = self.db.con.execute("SELECT enunciado, qa_status, alt_correta_texto FROM questao").fetchone()
        self.assertEqual(tuple(q), (ENUN + " (corrigida)", "ok", "Terceira CORRIGIDA."))

    def test_resposta_anulada(self):
        self.dois_cadernos()
        correcao.corrigir(self.db.con, self.qid(), ENUN, None, dict(zip("ABCD", ALTS)), "anulada")
        self.assertEqual(self.linhas(), [("1", None, "anulada"), ("2", None, "anulada")])

    def test_validacoes(self):
        self.dois_cadernos()
        qid = self.qid()
        ok = dict(zip("ABCD", ALTS))
        for kw, trecho in (
                (dict(enunciado=" "), "enunciado"),
                (dict(alternativas={**ok, "B": "  "}), "vazia"),
                (dict(alternativas={"A": "x", "B": "y"}), "remover"),
                (dict(alternativas={"A": "x", "C": "y", "D": "z", "E": "w"}), "buracos"),
                (dict(resposta="Z"), "inválida")):
            args = dict(enunciado=ENUN, alternativas=ok, resposta="A")
            args.update(kw)
            with self.assertRaises(correcao.ErroDeCorrecao, msg=trecho) as e:
                correcao.corrigir(self.db.con, qid, args["enunciado"], None, args["alternativas"], args["resposta"])
            self.assertIn(trecho, str(e.exception))

    def test_reverter_volta_ao_original(self):
        self.dois_cadernos()
        qid = self.qid()
        antes = self.linhas()
        correcao.corrigir(self.db.con, qid, "Outro enunciado completamente diferente do anterior.", None,
                          {"A": "a1 novo", "B": "b1 novo", "C": "c1 novo", "D": "d1 novo"}, "A")
        correcao.reverter(self.db.con, qid)
        self.assertEqual(self.linhas(), antes)
        self.assertEqual(self.db.con.execute("SELECT enunciado FROM questao").fetchone()[0], ENUN)
        self.assertEqual(sorted(r[0] for r in self.db.con.execute("SELECT texto FROM alternativa")), sorted(ALTS))
        self.assertEqual(correcao.corrigidas(self.db.con), {})

    def test_adicionar_alternativa_em_questao_incompleta(self):
        self.imp("1", ALTS[:3], "A")            # só 3 alternativas: leitura incompleta
        qid = self.qid()
        correcao.corrigir(self.db.con, qid, ENUN, None, {**dict(zip("ABC", ALTS[:3])), "D": "Quarta que faltava."}, "D")
        n = self.db.con.execute("SELECT COUNT(*) FROM alternativa").fetchone()[0]
        self.assertEqual(n, 4)
        self.assertEqual(self.linhas(), [("1", "D", "valido")])
        self.assertEqual(len(json.loads(self.db.con.execute("SELECT letras_json FROM aplicacao").fetchone()[0])), 4)

    def test_corrigir_limpa_o_alerta_da_questao_e_o_caderno_volta_a_ok(self):
        r = self.imp("1", ALTS[:3], "A")        # 'alternativas inválidas' -> caderno revisar
        self.assertEqual(r.status, "revisar")
        correcao.corrigir(self.db.con, self.qid(), ENUN, None, {**dict(zip("ABC", ALTS[:3])), "D": "Quarta."}, "A")
        self.assertEqual(self.db.con.execute("SELECT qa_status FROM caderno").fetchone()[0], "ok")


class ProtecaoNaRecoleta(Base):
    def corrigida(self):
        self.imp("1", ALTS, "B")
        qid = self.qid()
        correcao.corrigir(self.db.con, qid, ENUN + " (versão do revisor)", None,
                          {"A": ALTS[0], "B": ALTS[1], "C": ALTS[2], "D": "Quarta do revisor."}, "D")
        return qid

    def test_recoletar_nao_desfaz_a_correcao(self):
        qid = self.corrigida()
        r = self.imp("1", ALTS, "B")             # recoleta: mesma leitura original e gabarito original (B)
        self.assertEqual(r.alertas, [], r.alertas)
        self.assertEqual(self.linhas(), [("1", "D", "valido")])                 # a resposta do revisor
        q = self.db.con.execute("SELECT enunciado, qa_status FROM questao WHERE id=?", (qid,)).fetchone()
        self.assertEqual(tuple(q), (ENUN + " (versão do revisor)", "ok"))
        self.assertEqual(self.db.con.execute("SELECT COUNT(*) FROM questao").fetchone()[0], 1)

    def test_recoletar_com_leitura_diferente_tambem_nao_cria_questao_nova(self):
        self.corrigida()
        r = self.imp("1", ALTS, "C", enun=ENUN + " lido de outro jeito agora")
        self.assertEqual(self.db.con.execute("SELECT COUNT(*) FROM questao").fetchone()[0], 1)
        self.assertEqual(self.linhas(), [("1", "D", "valido")])
        self.assertEqual(r.novas, 0)

    def test_exporta_o_campo_corrigida(self):
        self.corrigida()
        destino = Path(self.tmp.name) / "e.jsonl"
        self.db.exportar_jsonl(destino, incluir_revisar=True)
        reg = json.loads(destino.read_text(encoding="utf-8").splitlines()[0])
        self.assertTrue(reg["corrigida"])
        self.assertEqual(reg["resposta_correta"], "D")


if __name__ == "__main__":
    unittest.main()


class ServidorHttp(Base):
    def setUp(self):
        super().setUp()
        import socket
        from provas.servidor import servir
        self.imp("1", ALTS, "B")
        self.db.fechar()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.porta = s.getsockname()[1]
        self.srv = servir(Path(self.tmp.name) / "t.db", ".", self.porta, bloquear=False)
        self.db = Banco(Path(self.tmp.name) / "t.db")          # para o tearDown e as conferências

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def chamar(self, rota, corpo=None, metodo=None, content_type="application/json"):
        import urllib.error
        import urllib.request
        dados = None if corpo is None else json.dumps(corpo).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.porta}{rota}", data=dados,
                                     headers={"Content-Type": content_type}, method=metodo)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_corrigir_e_reverter_pelo_http(self):
        qid = self.qid()
        status, r = self.chamar("/api/corrigir", {
            "id": qid, "enunciado": ENUN + " editada", "alternativas": dict(zip("ABCD", ALTS)), "resposta": "C"})
        self.assertEqual(status, 200, r)
        self.assertIn(qid, r["corrigidas"])
        self.assertEqual(self.chamar("/api/corrigidas")[1].keys(), {qid})
        self.assertEqual(self.linhas(), [("1", "C", "valido")])
        status, r = self.chamar("/api/reverter", {"id": qid})
        self.assertEqual(status, 200, r)
        self.assertEqual(self.chamar("/api/corrigidas")[1], {})

    def test_erro_de_validacao_devolve_422_e_nao_grava(self):
        qid = self.qid()
        status, r = self.chamar("/api/corrigir", {"id": qid, "enunciado": "", "alternativas": dict(zip("ABCD", ALTS)),
                                                   "resposta": "A"})
        self.assertEqual(status, 422)
        self.assertIn("enunciado", r["erro"])
        self.assertEqual(self.chamar("/api/corrigidas")[1], {})

    def test_recusa_post_sem_json_e_host_estranho(self):
        status, _ = self.chamar("/api/corrigir", {"id": "x"}, content_type="text/plain")
        self.assertEqual(status, 415)
        import http.client
        con = http.client.HTTPConnection("127.0.0.1", self.porta)
        con.request("GET", "/api/corrigidas", headers={"Host": "evil.example.com"})
        self.assertEqual(con.getresponse().status, 403)


class ReferencialDeLetras(Base):
    def test_letras_seguem_o_primeiro_caderno_do_export_nao_o_primeiro_importado(self):
        # tipo 2 importado ANTES (menor id), mas o export mostra primeiro o tipo 1: é o referencial da tela
        self.imp("2", [ALTS[3], ALTS[0], ALTS[2], ALTS[1]], "D")
        self.imp("1", ALTS, "B")
        qid = self.qid()
        st = correcao.estado(self.db.con, qid)
        self.assertEqual(st["alt"], dict(zip("ABCD", ALTS)))     # letras do tipo 1
        self.assertEqual(st["ok"], "B")
        # edita a "Segunda" (B no tipo 1) sem mexer na resposta: continua apontando para ela nos dois cadernos
        correcao.corrigir(self.db.con, qid, ENUN, None, {**st["alt"], "B": "Segunda REVISADA."}, "B")
        self.assertEqual(self.linhas(), [("1", "B", "valido"), ("2", "D", "valido")])
        self.assertEqual(correcao.estado(self.db.con, qid)["alt"]["B"], "Segunda REVISADA.")

    def test_estado_depois_de_reverter(self):
        self.imp("1", ALTS, "B")
        qid = self.qid()
        original = correcao.estado(self.db.con, qid)
        correcao.corrigir(self.db.con, qid, "Enunciado trocado por completo para teste de reversão.", None,
                          dict(zip("ABCD", ["w", "x", "y", "z"])), "A")
        correcao.reverter(self.db.con, qid)
        self.assertEqual(correcao.estado(self.db.con, qid), original)


class ReverterRestauraOCaderno(Base):
    def test_reverter_traz_de_volta_o_alerta_do_caderno(self):
        r = self.imp("1", ALTS[:3], "A")                     # leitura incompleta: caderno revisar
        self.assertEqual(r.status, "revisar")
        antes = tuple(self.db.con.execute("SELECT qa_status, qa_alertas FROM caderno").fetchone())
        qid = self.qid()
        correcao.corrigir(self.db.con, qid, ENUN, None, {**dict(zip("ABC", ALTS[:3])), "D": "Quarta."}, "A")
        self.assertEqual(self.db.con.execute("SELECT qa_status FROM caderno").fetchone()[0], "ok")
        correcao.reverter(self.db.con, qid)
        self.assertEqual(tuple(self.db.con.execute("SELECT qa_status, qa_alertas FROM caderno").fetchone()), antes)
