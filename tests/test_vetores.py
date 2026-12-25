"""As contas em bloco dão exatamente os mesmos números das contas uma a uma."""
import random
import unittest
from collections import defaultdict

from provas.enrich.vetores import Postos, Trechos, Vetores, Vocabulario, maiores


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

    def test_trincas_em_numeros_contam_igual_aos_conjuntos(self):
        rnd = random.Random(3)
        ws = [f"p{i}" for i in range(9)]
        voc, chaves, ks, conjuntos = Vocabulario(), [], [], []
        for k in range(60):
            _, nums = voc.aprender([rnd.choice(ws) for _ in range(rnd.randint(0, 25))])
            texto = [voc.palavras[n] for n in nums]
            conjuntos.append({tuple(texto[i:i + 3]) for i in range(len(texto) - 2)})
            sh = {voc.chave(*nums[i:i + 3]) for i in range(len(nums) - 2)}
            self.assertEqual(len(sh), len(conjuntos[-1]))
            chaves += sh
            ks += [k] * len(sh)
        trechos = Trechos(chaves, ks, 60)
        for _ in range(30):
            q = {tuple(rnd.choice([*ws, "nova"]) for _ in range(3)) for _ in range(20)}
            certo = [(k, len(q & c)) for k, c in enumerate(conjuntos) if len(q & c) >= 2]
            self.assertEqual(trechos.contar(voc.chaves(q), 2), certo)
        self.assertEqual(Trechos([], [], 0).contar(voc.chaves({("p1", "p2", "p3")})), [])

    def test_vetores_em_bloco_devolvem_o_mesmo_dicionario(self):
        certo = {"a": {"x": 0.1, "y": 1 / 3}, "b": {}, "c": {"y": 2.0, "z": 5e-9}}
        v = Vetores(certo.items())
        self.assertEqual({q: dict(v[q]) for q in v}, certo)
        self.assertEqual((list(v["c"]), v["c"].de, len(v)), (["y", "z"], "c", 3))


if __name__ == "__main__":
    unittest.main()
