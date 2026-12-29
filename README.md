# Juris Questões

Coleta provas de concurso no site das bancas e dos órgãos, liga cada questão ao gabarito oficial e **prova a resposta contra o
PDF** antes de deixá-la sair. Bancas: FGV, Cebraspe, OAB, Vunesp, AOCP, Fundatec, IBGP, Cesgranrio (CNU 2024), IBFC (TJMG 2022), Consulplan (cartórios do Acre, Promotor MPSC 2024), FAPEC (Promotor MPMS 2026) e provas próprias de MPs (MPF, MPT, MPRS, MPMG, MPSC).

```bash
pip install -r requirements.txt
python -m provas autopilot          # coleta (2019 até hoje), classifica, acha leis e artigos, confere e dá o selo
cd web && npm install && npm run build && cd ..
python -m provas app                # abre o app
python -m provas baixar-provas      # abre as provas de Direito das bancas que não aceitam robô e guarda o que você baixar
python -m provas verificar-banco    # testa o disco e confere se o banco está inteiro (depois de queda de energia ou erro de disco)
python -m provas diagnostico        # onde o sistema tem dificuldade e por quê (o autopilot também gera diagnostico.txt)
python -m provas exportar --out data/questoes.jsonl --so-juridicas     # só respostas confirmadas
python -m provas enviar-supabase --url https://SEU-PROJETO.supabase.co          # questões de Direito para o app de leis (--simular só conta)
```

No app, o Painel também exporta e busca provas novas, sem usar o terminal. `python -m provas --help` lista tudo. Decisões e medições: [ARQUITETURA.md](ARQUITETURA.md) (versão 2.0 na seção 36).
Fonte nova: [NOVA_FONTE.md](NOVA_FONTE.md).
