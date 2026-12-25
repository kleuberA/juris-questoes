"""As contas em bloco dão exatamente os mesmos números das contas uma a uma."""
import random
import unittest
from collections import defaultdict

from provas.enrich.vetores import Postos, maiores


class TestVetores(unittest.TestCase):
    def test_somar_igual_a_conta_uma_a_uma(self):
        rnd = random.Random(7)
        n, termos = 300, [f"t{i}" for i in range(40)]
        listas = {t: [(d, rnd.random() * 3) for d in sorted(rnd.sample(range(n), rnd.randint(1, 120)))] for t in termos}
        postos = Postos(listas, n)
        for _ in range(25):
            ws = rnd.sample([*termos, "ausente"], 12)
            esperado = defaultdict(float)
            for w in ws:
                for d, p in listas.get(w, ()):
                    esperado[d] += p
            notas = postos.somar(ws)
            self.assertEqual({d: v for d, v in enumerate(notas.tolist()) if v}, {d: v for d, v in esperado.items() if v})
            certo = sorted(esperado.items(), key=lambda t: (-t[1], t[0]))[:10]
            self.assertEqual([(d, v) for d, v in maiores(notas, 10)], certo)


if __name__ == "__main__":
    unittest.main()
