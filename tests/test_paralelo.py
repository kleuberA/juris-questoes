"""Contas divididas entre processos: o resultado é o mesmo com todos, com menos ou com nenhum, também quando falta memória no meio."""
import contextlib
import io
import multiprocessing
import os
import unittest
from unittest import mock

from provas import paralelo


def somar(d, x):
    return d["mais"] + x


def morrer(d, x):
    """Como no Windows sem memória: o processo auxiliar some sem devolver nada."""
    if x == d["morre_em"] and multiprocessing.parent_process() is not None:
        os._exit(1)
    return x * 2


def sem_memoria(d, x):
    if x == d["morre_em"] and multiprocessing.parent_process() is not None:
        raise MemoryError
    return x * 2


class TestMapear(unittest.TestCase):
    def test_mesma_ordem_e_mesmo_resultado(self):
        self.assertEqual(paralelo.mapear(somar, {"mais": 1}, range(50), minimo=1, processos=2), list(range(1, 51)))

    def test_processo_que_cai_nao_derruba_a_rodada(self):
        for f in (morrer, sem_memoria):
            aviso = io.StringIO()
            with contextlib.redirect_stdout(aviso):
                saida = paralelo.mapear(f, {"morre_em": 30}, range(50), minimo=1, processos=2)
            self.assertEqual(saida, [x * 2 for x in range(50)])
            self.assertIn("faltou memória", aviso.getvalue())

    def test_erro_de_verdade_aparece(self):
        with self.assertRaises(KeyError):
            paralelo.mapear(somar, {}, range(50), minimo=1, processos=2)

    def test_so_abre_os_processos_que_cabem(self):
        self.assertEqual(paralelo.cabem(4, 100e6, None), 4)             # o sistema não diz: como antes
        self.assertEqual(paralelo.cabem(4, 100e6, 16e9), 4)
        self.assertEqual(paralelo.cabem(4, 100e6, 1.7e9), 2)
        self.assertEqual(paralelo.cabem(4, 100e6, 0.2e9), 0)
        with mock.patch.object(paralelo, "memoria_livre", return_value=1), mock.patch.object(paralelo, "ProcessPoolExecutor") as grupo:
            self.assertEqual(paralelo.mapear(somar, {"mais": 1}, range(50), minimo=1, processos=4), list(range(1, 51)))
            grupo.assert_not_called()

    def test_memoria_livre_e_um_numero_plausivel(self):
        livre = paralelo.memoria_livre()
        self.assertTrue(livre is None or livre > 1e6)


if __name__ == "__main__":
    unittest.main()
