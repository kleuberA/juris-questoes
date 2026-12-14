# Mesa de conferência (app)

Front-end em React + TypeScript (Vite) para conferir as questões lidas dos PDFs, navegar por elas e achar erros.
Backend: o servidor Python do projeto (`provas/servidor.py`), que lê `data/provas.db`.

## Telas (rota no hash: `#/painel`, `#/conferir`, `#/cadernos`, `#/mapa`)

- **Painel** (dashboard): quanto falta conferir, por banca, provas que mais precisam de atenção, motivos dos alertas.
- **Conferir** (split pane): lista de questões à esquerda; à direita o texto como foi lido, os sinais de problema e a
  página do PDF com a questão destacada. Ações: está certa, tem erro (com tipo e anotação), corrigir, remover. Tudo
  tem desfazer. O recorte (filtros e questão aberta) fica no endereço.
- **Cadernos** (lista): cada PDF lido, com status, questões lidas/esperadas, gabarito sem resposta e vínculo do gabarito.
- **Mapa de artigos**: o mapa de artigos mais cobrados, leis, disciplinas e questões (a tela do app anterior).

Em lote: "Selecionar várias" (Shift marca uma faixa) permite marcar muitas questões como certas, ou devolvê-las a
pendentes, de uma vez, com confirmação e desfazer. As que têm erro marcado não são sobrescritas.

Atalhos no Conferir: `J`/`K` navegam, `V` marca como certa e avança, `E` marca erro, `C` corrige, `X` remove,
`P` alterna texto lido / PDF, `/` busca, `?` ajuda. `G` seguido de `P`, `C`, `D` ou `M` troca de tela.

Tema claro e escuro (segue o sistema; o botão do menu alterna). Layout de três faixas: ≥1280 (lista + texto + PDF),
768–1279 (lista + detalhe com abas), <768 (lista, depois a questão em tela cheia com ações no rodapé).

## Usar

    cd web
    npm install
    npm run build
    python -m provas app          # http://127.0.0.1:8765

## Desenvolver

    python -m provas app --sem-abrir      # API na porta 8765
    cd web && npm run dev                 # http://localhost:5173

A API da conferência está em `provas/conferencia.py` (`/api/conf/*`); a marcação de conferência fica na tabela
`conferencia` do próprio banco. Testes: `tests/test_conferencia.py`.
