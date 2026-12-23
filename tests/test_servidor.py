import contextlib
import io
import unittest

from provas.servidor import Servidor


class TestConexaoAbandonada(unittest.TestCase):
    def saida(self, erro):
        srv = Servidor(("127.0.0.1", 0), None)
        self.addCleanup(srv.server_close)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            try:
                raise erro
            except Exception:
                srv.handle_error(None, ("127.0.0.1", 1))
        return err.getvalue()

    def test_navegador_que_desiste_nao_polui_o_terminal(self):
        for erro in (ConnectionAbortedError(10053, "x"), ConnectionResetError(), BrokenPipeError()):
            self.assertEqual(self.saida(erro), "")

    def test_erro_de_verdade_continua_aparecendo(self):
        self.assertIn("ValueError", self.saida(ValueError("quebrou")))


if __name__ == "__main__":
    unittest.main()
