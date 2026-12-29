# Adicionando uma fonte (banca) nova

O pipeline não conhece nenhuma banca: só o contrato de `provas/bancas/base.py`. Para uma fonte nova,
crie `provas/bancas/<id>.py` com uma classe `BancaAdapter`, registre em `provas/bancas/__init__.py` e siga a ordem abaixo.

## 0. Talvez não precise de código
- **A prova está no site do órgão (tribunal, MP, Defensoria)?** Acrescente uma entrada em `provas/bancas/catalogo.json`:
  `url` da prova, `cargo`, `data`, `n` (quantas questões), `tipo` e `gabarito` (`url`, `situacao`). Se o PDF reúne várias
  provas, `trecho.apos` são os títulos que antecedem o caderno (em sequência) e `trecho.ate` o que vem depois; dois
  cadernos do mesmo PDF se distinguem por `#algo` no fim da `url`. Se o gabarito tem várias tabelas, `gabarito.apos` são
  os títulos acima da certa. Anulação ou errata publicada à parte entra em `gabarito.anuladas` e `erratas`.
  Prova de certo/errado ou de verdadeiro/falso leva `"formato": "certo_errado"`. Abra antes o robots.txt do site: pasta proibida fica fora.
  Uma banca nova no catálogo é uma subclasse de duas linhas em `provas/bancas/oficiais.py`.
- **Você tem os PDFs no computador?** `python -m provas importar-pdf <banca> --prova p.pdf --gabarito g.pdf --nome "..." --ano 2024`.
  Muitos de uma vez: ponha em `baixadas/<banca>/<concurso e ano>/` e rode `python -m provas importar-pasta` (o autopilot também lê).
  É o caminho das bancas que não aceitam coleta automática. Não tente contornar o bloqueio delas.
- Nos dois casos quem lê é `provas/core/leitor.py`, que descobre sozinho o estilo de numeração da prova.
- Confira no robots.txt se o órgão permite (o TRF4, por exemplo, não permite: só por `importar-pdf`).

## 1. Escreva o adapter
`listar_concursos`, `obter_concurso`, `listar_documentos` (classifica TODOS os links: prova, gabarito
preliminar/definitivo, outros), `ler_caderno` (questões) e `ler_gabarito`.

- Para ler PDF use `provas.core.pdf.texto_do_pdf` (escolhe o leitor, repara palavras partidas e ligaduras).
  Não chame `pymupdf`/`pypdf` direto: cada um tem defeitos diferentes (ver "Armadilhas").
- Se o adapter já sabe de um problema de leitura, devolva em `CadernoLido.alertas`.

## 2. Teste em poucos concursos, nunca em lote cego
```bash
python -m provas listar <banca>                       # o que o adapter enxerga
python -m provas coletar <banca> --concurso <slug>    # um concurso
python -m provas coletar-lote <banca> -n 3 --aleatorio --seed 1
```
Se um concurso aparece `[--] NENHUM caderno coletado`, o adapter não reconheceu os documentos (não é "ok").
Três ou mais seguidos em uma banca disparam o aviso `ATENÇÃO ... problema no adapter`.

## 3. Audite os dados
```bash
python -m provas auditar
```
Lista defeitos por banca (texto cortado, rodapé vazado, alternativa gigante/repetida/vazia, ligadura,
gabarito sem letra). A coluna **no export** tem que ser **0**: defeito só é aceitável se a questão está
marcada `revisar`. O comando sai com código 1 se não for.

Depois **leia 30–50 questões** no app (`python -m provas app`) comparando com o PDF
(link no metadado). Contagem e testes automáticos pegam erro grosseiro, não texto sutilmente errado.

## 3b. Teste de regressão ao mexer em leitor/parser
Antes de mudar `core/pdf.py` ou um parser: tire um retrato (texto normalizado de cada questão por
concurso/tipo/número), recoleta tudo e compare. Foi assim que se achou que o leitor "novo" quebrava 21
exames. O esperado é: diferenças **só** onde o dado antigo estava errado (e você consegue explicar cada uma).

## O que o pipeline já protege (não reimplementar)
- robots.txt (5xx no robots não bloqueia; 401/403 bloqueia), http→https em hosts que precisam, sem retry em 404, download atômico.
- Questão sem 4–5 alternativas, enunciado vazio, numeração fora de 1..N, contagem diferente do esperado.
- Fidelidade: o texto extraído cobre < 60% das palavras do PDF (`core/pdf.cobertura`) → caderno `revisar`.
- Alternativa > 1500 caracteres ou alternativas repetidas → **só a questão** vira `revisar` (não o caderno).
- Reimportar um caderno zera o gabarito antigo das questões que só ele usava (senão o novo "diverge" do errado).
- Remoções feitas no visualizador (`questao_removida`) sobrevivem à reimportação.

## Armadilhas já encontradas (OAB/FGV)
- **PyMuPDF corta texto** (flag `MEDIABOX_CLIP`) em PDFs que desenham tudo duas vezes; pypdf mistura colunas. O
  leitor posicional entra sozinho quando `razao_de_duplicidade > 1.3`; nos demais ele **piora** (junta o
  número da questão com a linha ao lado). Mudar flags do PyMuPDF altera o reparo de palavras partidas.
- **Cabeçalho/rodapé**: nunca apague linha só porque cita um nome (a OAB aparece em alternativas reais). Use padrão de linha inteira.
- **Número solto como início de questão** confunde com número de página; vale só se a prova não marca "Questão N" por extenso
  (formato misto existe: 2010.2).
- **Espaço não separável (`\xa0`)** em todo o texto: normalize antes de aplicar regex com `[ \t]`.
- **Gabarito**: seções "PROVA N"/"TIPO N"/"PROVA TIPO N"; `*` = questão anulada; às vezes só existe a tabela de correspondência.
- **Símbolos matemáticos** somem em PDFs da FGV (`≠`, `≤`): alternativas ficam idênticas. Marcado `revisar`; a solução real é ler a imagem.
- **Rótulo de disciplina** é propagado para todas as questões abaixo do cabeçalho: não confie nele sozinho.
- Console do Windows (cp1252) quebra com caractere raro: o CLI já força UTF-8.
- No shell, `\b`/`\n` escritos em scripts viram backspace/quebra de linha: confira com `grep -c $'\x08'` após editar regex.
