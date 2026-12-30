# Arquitetura do scraper de provas (multi-banca)

Documento de projeto + auditoria do estado atual (FGV e OAB). Tudo que está na seção 1 e 2 foi verificado no código e nos dados que já estão em `D:\projetos\scraper`.

---

## 1. Auditoria: o que o código captura hoje

### 1.1 Metadados por banca

| Metadado | OAB (`scrape_oab.py`) | FGV (`scrape_fgv*.py`) |
|---|---|---|
| Banca | só implícito (nome do script) | só implícito |
| Concurso / exame | `exame_id`, `exame` por questão | `concurso` só no topo do arquivo, **não na questão** |
| Ano | o código calcula, mas **`todas_questoes.json` salvo não tem** | **não captura** |
| Data de aplicação | idem (código calcula, arquivo salvo não tem) | **não captura** |
| Fase | idem | **não captura** |
| Órgão / instituição | não | embutido no texto do nome do concurso |
| **Cargo** | n/a (prova única) | **não captura** (ver 1.3) |
| Nível (médio/superior) | n/a | **não captura** |
| Tipo de caderno | sim (`tipo`) | sim (`tipo`, no topo) |
| Disciplina | **não** (só no arquivo enriquecido, como `categoria`) | `disciplina` + `disciplina_juridica` (do cabeçalho do PDF) |
| Lei / artigo | só no arquivo avulso `questoes_13415_com_lei_texto.json` | `leis[]`, `artigos[]`, `sumulas[]`, `areas_direito[]` |
| Texto de apoio | não | `texto_apoio` |
| Imagens | não | `imagens[]` |
| Proveniência (URL do PDF, hash, data da coleta) | não | URLs no topo; sem hash nem data |
| Gabarito | letra; `ANULADA` tratada | letra; `ANULADA` tratada; **`B**` (gabarito alterado) vira `B`** e a informação se perde |

### 1.2 Problemas de padronização encontrados

1. **Dois esquemas diferentes para a mesma ideia.** OAB: `categoria / confianca / lei / artigo / lei_nome`. FGV: `leis[] / artigos[] / relacao_lei / areas_direito`. Uma consulta "todas as questões do CPC art. 300" hoje exige dois códigos.
2. **Metadado no nível errado.** Na FGV, concurso/tipo/fontes ficam no cabeçalho do arquivo e a questão sozinha não sabe de onde veio. Se você juntar arquivos, perde a origem. Na OAB é por questão. Precisa ser sempre por questão (ou sempre relacional, ver seção 3).
3. **Dado desatualizado vs. código.** `scrape_oab.py` calcula `ano`, `data_aplicacao` e `fase`, mas `oab_dados/todas_questoes.json` foi gerado antes disso e não tem esses campos. Nada força regenerar.
4. **A FGV descarta as questões "que não são de lei"** (CGM-RJ: 72 de 100; PM-SP: 30 de 60). O texto delas some, só sobra número e motivo. Isso mistura *coleta* com *classificação*: se amanhã você quiser Português ou Contabilidade, terá que baixar tudo de novo. A regra correta é coletar tudo e marcar.
5. **Sentinelas misturadas.** `"artigo": "não identificado"` (string) no arquivo OAB enriquecido vs. lista vazia na FGV vs. `null`. Padronize: ausente = `null`, lista vazia = `[]`.
6. **Gabarito manual sem rastro.** `tjmsjuiz23_tipo_1_respostas.json` foi montado à mão (o "gabarito definitivo" daquele concurso está dentro de um edital de resultado, que o parser não lê). O campo `aviso` está em inglês e não há como reproduzir o processo.
7. **Escolha silenciosa de arquivo.** `scrape_fgv.py` usa `provas[0]` e `gabaritos[0]`: pega o primeiro link que casa e ignora o resto sem avisar. É a causa do problema de cargo abaixo.
8. **Código duplicado.** `robots.txt`+delay, `baixar`, `REGEX_LIXO`, parser de gabarito, normalização de texto estão copiados em 3 arquivos, e `scrape_fgv_questoes.baixar` nem checa robots.txt (os outros dois checam).
9. **Número da questão é a identidade.** Hoje "questão 21" é o ID. Isso quebra assim que existir mais de um caderno (tipo ou cargo) do mesmo concurso.

### 1.3 O problema do cargo (medido, não suposto)

Abri a página do CGM-RJ 2023 (`conhecimento.fgv.br/concursos/cgmrj23`). Ela lista **quatro** PDFs de prova, todos com o rótulo genérico "Tipo 1"/"Tipo 2":

```
Tipo 1 | contadorcgm-cont-tipo-1.pdf
Tipo 2 | contadorcgm-cont-tipo-2.pdf
Tipo 1 | tecnico-de-controle-internocgm-tci-tipo-1.pdf
Tipo 2 | tecnico-de-controle-internocgm-tci-tipo-2.pdf
```

O scraper atual pegou só o Contador; o Técnico de Controle Interno **foi ignorado sem nenhum aviso**, e o cargo só existe no nome do arquivo (o rótulo do link não diz). Baixei o Técnico T1 e o Contador T2 e comparei com o Contador T1 usando o próprio parser do projeto:

| Comparação | Resultado |
|---|---|
| Contador **T1 × T2** (mesmo cargo, tipos diferentes) | **100 de 100 questões idênticas**, só em outra ordem (ex.: questão 1 do T1 é a 2 do T2, a 2 é a 5…) |
| **Contador × Técnico** (cargos diferentes, mesmo concurso) | **0 questões em comum**, nem exatas nem com similaridade > 90%, inclusive em "Conhecimentos Gerais" |

Conclusões que sustentam a arquitetura:

- **Tipo ≠ conteúdo.** Tipo 1/2/3/4 é só embaralhamento do mesmo caderno. Coletar todos os tipos duplicaria cada questão 2 a 4 vezes. Coletar só um (como já fazem OAB e FGV) está certo, desde que o gabarito usado seja o do mesmo tipo.
- **Cargo pode ou não mudar o conteúdo.** Neste concurso mudou tudo. Em outros, a banca reaproveita um bloco comum (ex.: Língua Portuguesa igual para todos os cargos de nível superior). Eu **não** consegui confirmar a frequência disso na FGV com os dados que tenho, e as buscas só trouxeram cadernos antigos e o fato de que cada cargo tem prova própria combinando conhecimentos gerais e específicos. Por isso o modelo não pode assumir nem um nem outro: precisa lidar com os dois casos pelo conteúdo, não por regra fixa.

---

## 2. Princípio central: a questão é uma entidade, o cargo é uma relação

Hoje a questão está "dentro da prova" (número 21 de tal arquivo). Isso obriga a duplicar a questão quando ela aparece em dois cargos. A solução é separar três coisas:

```
Questão (conteúdo, única)  ←──  Aplicação (a questão "n° 21" no caderno X)  ──→  Caderno (concurso + cargo + tipo)
```

- **Questão**: enunciado + alternativas + texto de apoio + imagens. Identificada por **hash do conteúdo normalizado**, nunca por número.
- **Caderno**: um PDF de prova = (concurso, cargo, fase, tipo).
- **Aplicação**: liga uma questão a um caderno, com o número e a letra do gabarito *naquele caderno*.

Efeitos:

| Situação | O que acontece |
|---|---|
| Mesma questão nos Tipos 1, 2, 3, 4 | 1 questão, 4 aplicações (número e letra podem mudar entre elas) |
| Mesma questão em Contador e Analista | 1 questão, 2 aplicações em cadernos de cargos diferentes. **Sem repetição.** |
| Questões diferentes por cargo (caso CGM-RJ) | Questões distintas, cada uma ligada ao seu cargo. Nada a fazer. |
| Cargo único (OAB, juiz) | `cargo` = `null`/"Único"; nada muda |
| Mesma questão reaproveitada em outro ano/concurso | Mesmo hash, nova aplicação. Dá para detectar "questão repetida entre anos" de graça |

**Como informar o cargo** (sua pergunta): o cargo fica no **caderno**, e a pergunta "em quais cargos caiu esta questão?" é uma consulta nas aplicações. Para filtrar rápido, o export denormaliza `cargos: ["Contador", "Técnico de Controle Interno"]` em cada questão.

### Identidade da questão (hash)

```
id = sha256( normalizar(enunciado) + "\n" + normalizar(texto_apoio) + "\n" + sorted(normalizar(alternativas)) )[:16]
```

`normalizar` = minúsculas, sem acento, sem pontuação/espaços repetidos, sem marcadores `(A)`, sem `[[IMG:...]]`. As alternativas entram **ordenadas pelo texto, sem a letra**, porque entre tipos a banca pode embaralhar também as alternativas. Por isso:

- O gabarito canônico guarda **o texto da alternativa correta**, não só a letra. A letra de cada caderno é derivada (`aplicacao.letra`).
- Ao importar um 2º caderno com o mesmo hash, o sistema **verifica** se o texto correto coincide. Se não, grava um alerta (isso pega erro de parsing e gabarito trocado).
- Quase-duplicatas (mesma questão com erro de extração diferente) são casadas por similaridade (≥ 0,95 sobre o enunciado normalizado) e ficam em fila de revisão em vez de fundir automaticamente.

---

## 3. Modelo de dados padronizado

SQLite como fonte da verdade (um arquivo, transações, sem servidor; migra para Postgres sem mudar o modelo). JSON/JSONL são **exports**, nunca a fonte.

```sql
CREATE TABLE banca (
  id TEXT PRIMARY KEY,            -- 'fgv', 'oab', 'cebraspe', 'vunesp'
  nome TEXT NOT NULL
);

CREATE TABLE concurso (
  id TEXT PRIMARY KEY,            -- 'fgv:cgmrj23', 'oab:xxxv'
  banca_id TEXT NOT NULL REFERENCES banca(id),
  slug TEXT NOT NULL,             -- identificador na fonte
  nome TEXT NOT NULL,
  orgao TEXT,                     -- 'CGM-RJ' (normalizado)
  esfera TEXT,                    -- federal | estadual | municipal | conselho | nacional
  ano INTEGER,
  url_pagina TEXT NOT NULL,
  url_edital TEXT,
  UNIQUE (banca_id, slug)
);

CREATE TABLE cargo (
  id INTEGER PRIMARY KEY,
  concurso_id TEXT NOT NULL REFERENCES concurso(id),
  nome TEXT NOT NULL,             -- como a banca escreve
  nome_norm TEXT NOT NULL,        -- 'contador'
  nivel TEXT,                     -- fundamental | medio | tecnico | superior
  area TEXT,
  UNIQUE (concurso_id, nome_norm)
);                                -- concurso sem cargo: 1 linha 'Único'

CREATE TABLE caderno (
  id INTEGER PRIMARY KEY,
  concurso_id TEXT NOT NULL REFERENCES concurso(id),
  cargo_id INTEGER NOT NULL REFERENCES cargo(id),
  fase TEXT NOT NULL,             -- objetiva | discursiva | pratica
  tipo TEXT,                      -- '1','2','A'... (NULL se não houver)
  data_aplicacao DATE,
  n_questoes_esperado INTEGER,
  url_prova TEXT NOT NULL,
  url_gabarito TEXT,
  gabarito_situacao TEXT,         -- preliminar | definitivo
  pdf_sha256 TEXT NOT NULL,
  coletado_em TIMESTAMP NOT NULL,
  extrator_versao TEXT NOT NULL,
  UNIQUE (concurso_id, cargo_id, fase, tipo)
);

CREATE TABLE questao (
  id TEXT PRIMARY KEY,            -- hash de conteúdo (seção 2)
  enunciado TEXT NOT NULL,
  texto_apoio TEXT,
  alt_correta_texto TEXT,         -- texto da alternativa certa; NULL se anulada em todas
  disciplina_id TEXT REFERENCES disciplina(id),
  disciplina_raw TEXT,            -- rótulo original do PDF
  juridica BOOLEAN,
  qa_status TEXT NOT NULL         -- ok | revisar | falha
);

CREATE TABLE alternativa (
  questao_id TEXT NOT NULL REFERENCES questao(id),
  ordem INTEGER NOT NULL,         -- ordem canônica (alfabética pelo texto normalizado)
  texto TEXT NOT NULL,
  PRIMARY KEY (questao_id, ordem)
);

CREATE TABLE aplicacao (          -- a questão dentro de um caderno
  caderno_id INTEGER NOT NULL REFERENCES caderno(id),
  numero INTEGER NOT NULL,
  questao_id TEXT NOT NULL REFERENCES questao(id),
  letra TEXT,                     -- letra no gabarito desse caderno
  gabarito_status TEXT NOT NULL,  -- valido | anulada | alterada
  letra_preliminar TEXT,          -- guarda o que o 'B**' alterou
  PRIMARY KEY (caderno_id, numero)
);

CREATE TABLE imagem (questao_id TEXT REFERENCES questao(id), arquivo TEXT, sha256 TEXT);

CREATE TABLE disciplina (         -- vocabulário controlado
  id TEXT PRIMARY KEY,            -- 'direito_penal'
  nome TEXT NOT NULL,
  grupo TEXT,                     -- direito | portugues | exatas | ...
  juridica BOOLEAN NOT NULL
);

CREATE TABLE norma (              -- catálogo único de leis
  id TEXT PRIMARY KEY,            -- 'lei:10406:2002', 'cf88', 'dl:2848:1940'
  nome TEXT, sigla TEXT, url_texto TEXT
);

CREATE TABLE questao_norma (
  questao_id TEXT REFERENCES questao(id),
  norma_id TEXT REFERENCES norma(id),
  artigos TEXT,                   -- JSON ['205','206-A']
  origem TEXT,                    -- numero | nome | ato_normativo | manual
  confianca REAL,                 -- 0..1
  PRIMARY KEY (questao_id, norma_id)
);
```

### Campos padronizados (regras de ouro)

- Toda coluna tem **um** tipo. `numero` é inteiro, `tipo` é texto, datas em ISO-8601 (`2023-05-17`).
- Ausente = `NULL`. Nunca `"None"`, `"n/a"`, `"não identificado"`.
- Vocabulários fechados (validados na carga, rejeita valor fora da lista): `fase`, `nivel`, `esfera`, `gabarito_status`, `gabarito_situacao`, `disciplina_id`, `origem`.
- **Raw + normalizado lado a lado** (`nome` e `nome_norm`, `disciplina_raw` e `disciplina_id`): você nunca perde o que a banca escreveu e ainda consulta por um valor único.
- Proveniência obrigatória no caderno: URL, SHA-256 do PDF, data da coleta, versão do extrator. Permite reprocessar e provar de onde veio cada questão.

### Formato de export (um registro por questão, igual para qualquer banca)

```json
{
  "id": "9f2c1a7e04b3d5a1",
  "banca": "fgv",
  "concurso": {"id": "fgv:cgmrj23", "nome": "...", "orgao": "CGM-RJ", "ano": 2023},
  "cargos": ["Contador"],
  "aplicacoes": [
    {"cargo": "Contador", "fase": "objetiva", "tipo": "1", "numero": 21, "letra": "B", "gabarito_status": "valido"},
    {"cargo": "Contador", "fase": "objetiva", "tipo": "2", "numero": 13, "letra": "D", "gabarito_status": "valido"}
  ],
  "disciplina": {"id": "direito_administrativo", "raw": "Conhecimentos Gerais"},
  "enunciado": "...",
  "texto_apoio": null,
  "alternativas": {"A": "...", "B": "...", "C": "...", "D": "...", "E": "..."},
  "normas": [{"id": "lei:10406:2002", "artigos": ["205"], "origem": "nome", "confianca": 0.9}],
  "imagens": [],
  "qa_status": "ok"
}
```

---

## 4. Estrutura do código

O padrão é *adapter por banca* em volta de um núcleo comum. Adicionar a banca N+1 = escrever um adapter; o resto não muda.

```
scraper/
├─ provas/
│  ├─ core/
│  │  ├─ models.py        # dataclasses/pydantic: Concurso, Cargo, Caderno, Questao, Aplicacao
│  │  ├─ http.py          # sessão única: robots.txt, delay, retry, cache por URL  (hoje x3)
│  │  ├─ pdf.py           # extração de texto/blocos, escolha pypdf×pymupdf, reparo de palavras partidas
│  │  ├─ normalize.py     # limpeza de texto, normalização, hash da questão
│  │  ├─ dedupe.py        # fusão por hash, quase-duplicatas, checagem de gabarito
│  │  ├─ validate.py      # regras de QA (seção 5)
│  │  └─ db.py            # SQLite + migrações + exports JSONL
│  ├─ bancas/
│  │  ├─ base.py          # interface BancaAdapter
│  │  ├─ fgv.py           # descobrir concursos, listar documentos, ler cadernos/gabaritos
│  │  ├─ oab.py
│  │  └─ (cebraspe.py, vunesp.py, ...)
│  ├─ enrich/
│  │  ├─ disciplinas.py   # rótulo cru → disciplina_id (tabela de mapeamento)
│  │  ├─ normas.py        # detecção de lei/artigo/súmula (o que já existe em scrape_fgv_questoes)
│  │  └─ catalogo_normas.json
│  ├─ pipeline.py         # orquestra as etapas
│  └─ cli.py              # python -m provas coletar fgv --concurso cgmrj23
├─ data/
│  ├─ raw/<banca>/<concurso>/   # PDFs e HTML originais, imutáveis
│  └─ provas.db
├─ tests/                 # fixtures: 1 PDF pequeno por banca + JSON esperado
└─ ARQUITETURA.md
```

### Interface do adapter (o contrato)

```python
class BancaAdapter(Protocol):
    id: str

    def listar_concursos(self) -> Iterable[ConcursoRef]: ...
    def listar_documentos(self, concurso: ConcursoRef) -> list[Documento]: ...
    def ler_caderno(self, doc: Documento, pdf: Path) -> CadernoBruto: ...   # questões + metadados
    def ler_gabarito(self, doc: Documento, pdf: Path, caderno: Caderno) -> dict[int, GabaritoItem]: ...

@dataclass
class Documento:
    tipo_doc: Literal["edital", "prova_objetiva", "gabarito_prelim", "gabarito_def", "discursiva", "outro"]
    cargo: str | None      # DEVE vir preenchido quando o concurso tem vários cargos
    caderno_tipo: str | None
    url: str
    rotulo: str            # texto do link, para auditoria
```

Regra importante: **`listar_documentos` devolve *todos* os documentos, classificados**, e quem decide o que baixar é o pipeline (por configuração). Isso elimina o `provas[0]` silencioso: se há 4 cadernos, o sistema vê 4, e a política decide "1 tipo por cargo, todos os cargos". O cargo vem do nome do arquivo, do rótulo ou do quadro de provas do edital (ver estratégia abaixo).

### Como descobrir o cargo (por ordem de confiança)

1. **Edital** (PDF anexo na página do concurso): lista cargos e o quadro de provas por cargo (nº de questões, disciplinas). É a fonte de verdade para nome, nível e estrutura.
2. **Nome do arquivo / rótulo do link**: `contadorcgm-cont-tipo-1.pdf` → "Contador" casado com a lista do edital por similaridade.
3. **Cabeçalho do próprio caderno** (primeira página do PDF costuma trazer o cargo).
4. Se nenhum resolver: `cargo = "NÃO IDENTIFICADO"` + `qa_status = revisar`. Nunca descarta nem adivinha em silêncio.

### Política de coleta de cadernos (config, não código)

```yaml
fgv:
  fases: [objetiva]
  tipos: um_por_cargo        # os demais tipos são só embaralhamento (medido: 100/100 idênticas)
  cargos: todos
  gabarito: definitivo       # cai para preliminar com status marcado
```

Os outros tipos só valem baixar como **verificação cruzada** opcional (confere que o parser achou as mesmas questões).

---

## 5. Pipeline e controle de qualidade

```
descobrir → classificar docs → baixar (raw, imutável, com sha256)
   → extrair texto/figuras → parsear questões e gabarito
   → normalizar → enriquecer (disciplina, normas) → validar
   → deduplicar/fundir (hash) → gravar no DB → exportar JSONL
```

Cada etapa lê da anterior e é idempotente: reprocessar não rebaixa PDFs (cache por sha256) e não duplica linhas (chaves únicas acima). Mudou o parser? Reexecuta a partir do texto extraído, sem tocar na rede.

### Portões de qualidade (falha ruidosa em vez de dado ruim)

| Regra | Hoje |
|---|---|
| Nº de questões = esperado do edital/quadro (80, 100...) | OAB avisa; FGV só imprime |
| Numeração sequencial 1..N sem buracos | só implícito no parser |
| Todas as questões têm 4 ou 5 alternativas A..E, nenhuma vazia | só imprime |
| Cobertura de gabarito = 100% (anuladas contam como `anulada`) | só imprime |
| Letra do gabarito existe nas alternativas | não checa |
| Mesmo hash em dois tipos ⇒ mesma alternativa correta | não existe |
| Texto sem caracteres de controle / palavras partidas acima do limiar | parcial |
| Cargo identificado | não existe |

Cada caderno termina com um **relatório** (`ok / revisar / falha`, com a lista de itens). Só `ok` entra nos exports padrão; `revisar` vai para uma fila.

---

## 6. Como adicionar uma banca nova (checklist)

1. Criar `bancas/<banca>.py` implementando `BancaAdapter` (4 métodos).
2. Declarar `Documento.cargo` para cada caderno; se a banca não separa por cargo, `None`.
3. Registrar o mapeamento de rótulos de disciplina em `enrich/disciplinas.py`.
4. Colocar 1 PDF pequeno + JSON esperado em `tests/fixtures/<banca>/`.
5. Rodar o pipeline; os portões da seção 5 dizem o que o parser errou.

Nada de tocar no esquema, no DB ou nos exports.

---

## 7. Plano de migração (do que existe para isso)

| Fase | Entrega | Reaproveita |
|---|---|---|
| **1** | `core/` (http, pdf, normalize, db) + modelo de dados + export JSONL | `get/permitido/baixar`, `texto_do_pdf`, `_reparar_palavras` do OAB; `fluxo_de_linhas` da FGV |
| **2** | Adapters FGV (com **todos os cargos**) e OAB sobre o contrato novo; remover `provas[0]` | parsers de questão/gabarito atuais |
| **3** | Hash + dedupe + portões de QA; reimportar os 4 concursos já baixados (inclui o Técnico CGM-RJ que estava faltando) | `fgv_dados/`, `oab_dados/` (sem rebaixar) |
| **4** | `enrich/`: disciplinas canônicas e catálogo único de normas, unificando `leis[]` (FGV) com `categoria/lei/artigo` (OAB) | `NORMAS_NOMEADAS`, `AREAS`, `DISCIPLINAS` |
| **5** | Descartar menos: coletar **todas** as questões e filtrar "só leis" na consulta, não na coleta | classificação atual vira só um atributo |

## 8. Pontos que precisam da sua decisão

1. **Guardar questões que não são de lei?** Hoje a FGV joga fora. A arquitetura assume que sim (recomendado: é só um filtro depois).
2. **Banco de dados**: SQLite (recomendado) ou você prefere continuar só com JSON? JSON puro não faz o dedupe por cargo de forma confiável.
3. **Provas discursivas/práticas** entram no escopo agora ou só objetivas?
4. **Direitos autorais**: o enunciado completo das provas pertence à banca. Se o objetivo é uso pessoal de estudo, o desenho acima funciona como está; se for publicar ou revender, convém guardar só proveniência + link e revisar isso antes.

---

## 9. Estado da implementação

**Fase 1 concluída** (`provas/core/`): `models.py` (vocabulários e dataclasses), `normalize.py` (hash de conteúdo), `http.py` (robots/delay/retry/sha256), `pdf.py` (extração de texto), `db.py` (esquema SQLite, `importar_caderno` idempotente com portões de QA, `exportar_jsonl`).

```bash
.venv/Scripts/python.exe -m unittest discover -s tests -t .
```

Desvios do desenho original: o export traz `bancas`, `concursos` e `cargos` como listas (uma questão pode aparecer em mais de um concurso), e `gabarito_status` ganhou o valor `ausente`. As letras de `alternativas` seguem a ordem do primeiro caderno; a letra correta de cada caderno está em `aplicacoes[].letra`, e `alt_correta_texto` é a referência independente de ordem.

**Fase 2 concluída** (`provas/bancas/`, `provas/pipeline.py`, `provas/cli.py`):

```bash
.venv/Scripts/python.exe -m provas listar fgv --concurso cgmrj23     # documentos classificados (cargo, tipo, gabarito)
.venv/Scripts/python.exe -m provas coletar fgv --concurso cgmrj23    # todos os cargos, 1 tipo por cargo
.venv/Scripts/python.exe -m provas coletar fgv --concurso cgmrj23 --cargo contador --todos-tipos
.venv/Scripts/python.exe -m provas coletar oab --concurso 13415
.venv/Scripts/python.exe -m provas exportar [--incluir-revisar]      # data/questoes.jsonl
```

- **Cargo/nível/data da FGV vêm da estrutura da página** (cabeçalhos `Indent1..3` + links "Tipo N"), incluindo concursos com ~50 cargos (testado em `alema23`: 50+ cadernos classificados). O Técnico de Controle Interno do CGM-RJ, que o script antigo ignorava, agora é coletado.
- **Gabarito por cargo e tipo**: lê a seção "Cargo – TIPO N" do PDF; `*` vira `anulada` e `B**` vira `alterada`. Se há várias seções e nenhuma casa com o cargo, não chuta (fica sem gabarito e o caderno vai para `revisar`). Gabaritos que vêm dentro de editais de resultado (caso TJMS, antes feito à mão) passam a ser lidos automaticamente.
- **Gabarito preliminar x definitivo** é registrado no caderno; a OAB do exame 13415 só publica o preliminar na página.
- **Questões não-jurídicas deixam de ser descartadas** (decisão 1 da seção 8 assumida como "sim").
- Os parsers de PDF ainda são os dos scripts `scrape_fgv_questoes.py` e `scrape_oab.py`, importados sob demanda pelos adapters; mover para dentro de `provas/` fica para quando o enriquecimento (fase 4) for feito.

Limitações conhecidas (vistas na coleta real):
- (Resolvido na fase 3) A deduplicação era só por hash exato: ao coletar o Tipo 2 do CGM-RJ, 96–98 de 100 questões casavam com o Tipo 1; o restante diferia por erro de extração.
- Contador T1, questão 18 (a anulada): a alternativa A sai vazia do PDF; o portão de QA marca o caderno como `revisar` e ele fica fora do export padrão até alguém olhar.
- O hash das questões com figura inclui o conteúdo da imagem; se a mesma figura for re-rasterizada diferente entre cadernos, a questão não casa.

**Fase 3 concluída** (`provas/core/dedupe.py`, `provas/legado.py`, esquema SQLite v2):

```bash
.venv/Scripts/python.exe -m provas importar-legado     # reaproveita os PDFs de fgv_dados/ e oab_dados/ e relê tudo
.venv/Scripts/python.exe -m provas verificar           # confere os tipos de cada cargo entre si
```

- **Fusão por quase-duplicata**: se o hash não bate, compara com as questões do mesmo concurso (pré-filtro por palavras, depois enunciado ≥ 95 % parecido **e** mesmos números). As alternativas são alinhadas uma a uma por texto, com os mesmos números; só sobra casar alternativas vazias (leitura que falhou). O enunciado é comparado à parte porque uma alternativa vazia derrubava a similaridade do texto inteiro abaixo do limiar (descoberto nos testes). Todo hash visto vira um *alias* da questão, então reimportar é idempotente e o id da questão nunca muda.
- **Leitura melhor vence**: se a nova leitura tem menos defeitos (alternativas vazias etc.) que a guardada, ela substitui o texto e o alerta antigo some na verificação cruzada. O gabarito agora é guardado como *ordem* da alternativa certa (`alt_correta_ordem`), não como texto, então ruído de extração não gera falsa divergência.
- **Verificação cruzada** (`verificar_cruzado`, roda ao fim de todo `coletar`): para cada cargo/fase, os tipos devem ter as mesmas questões; quem tem questões que o outro não tem recebe `[cruzada] ...` e o caderno vai para `revisar`. É idempotente.
- **Legado**: `importar-legado` copia os PDFs antigos para o cache do pipeline (mesmo nome de arquivo) e roda o `coletar` normal em cada concurso. Os JSONs antigos não são importados porque perderam informação (FGV só tinha questões de lei, OAB sem cargo/ano/fase). O enriquecimento de lei/artigo do `questoes_13415_com_lei_texto.json` fica para a fase 4.
- **Migração** v1→v2 automática ao abrir um banco antigo (testada com um banco real da fase 2).

Resultado medido com os dados reais (CGM-RJ com todos os tipos): Contador T1×T2 passou de 98 para **100 questões em comum**; o total de questões únicas do banco caiu de 446 para 442.

Pendências que a verificação cruzada expôs:
- **Técnico de Controle Interno, T1×T2**: 2 questões divergentes. Não é falha de deduplicação: no Tipo 2 o parser de texto-base colou o "Texto 2" ao enunciado da questão 7 e perdeu o texto de apoio da 3 no Tipo 1. É bug do segmentador de `texto_apoio` herdado de `scrape_fgv_questoes.py`; o caderno fica em `revisar` até corrigir.
- **Contador, Q18/Q17 (anulada)**: a alternativa A sai vazia nos dois tipos, então nenhuma leitura cura a outra; os dois cadernos ficam em `revisar`.

Os scrapers antigos (`scrape_*.py`) continuam intactos e funcionando.

## 10. Endurecimento para produção (2026-10-28)

Auditoria dos dados reais (FGV: 23 concursos; OAB: 47 exames) com **verificação cruzada entre os 4 tipos de caderno da OAB** — a única checagem independente de gabarito que o sistema tem. Ela encontrou falhas que o status `ok` de um tipo só escondia.

| Problema | Causa | Correção |
|---|---|---|
| FGV: 496 questões sem gabarito (19 cadernos em `revisar`) | cargo da página ("Único", "Edital nº 02", "Brailista (NM)") não bate com o título da seção no PDF do gabarito | `pontuar_cargo` (`bancas/fgv.py`): casamento por palavras com tolerância de grafia, siglas de nível (NM/NS) e **capa da prova** como pista; empate com respostas diferentes → não adivinha |
| FGV: questões 34+ perdidas (Nova Iguaçu) | linha `34 (reescrever opções)` não era reconhecida como número de questão | `REGEX_NUMERO` aceita anotação entre parênteses, nunca o marcador `(A)` |
| FGV: alternativas com fração empilhada vazias | o PDF emite numerador/denominador **antes** do marcador `(A)` | `alternativas_invertidas` (`scrape_fgv_questoes.py`): só reescreve quando todos os trechos têm o mesmo nº de linhas curtas e nada sobra após o `(E)`; tabelas e layouts normais passam intactos |
| FGV: título de seção dentro da alternativa E | título desconhecido pelo parser caía no fim da última alternativa | `_tirar_titulo_solto`: A–D terminam em pontuação, a E tem linha final sem pontuação/dígitos |
| FGV: caderno discursivo (FAMEMA) importava questões-lixo | nada exigia múltipla escolha | `_descartar_se_nao_for_objetiva` (`pipeline.py`) |
| **OAB: ~35 de 80 questões divergiam entre os tipos** | rodapé (`46o EXAME DO ORDEM UNIFICADO / Tipo Verde – Página 4`) e número de página vazavam para a última alternativa; o rodapé muda por tipo ("Verde"/"Branca"), então o mesmo conteúdo virava questões diferentes | `corpo_das_paginas` (`core/pdf.py`): remove cabeçalho/rodapé **por geometria + repetição entre páginas**; número de página reconhecido por crescer 1/página (não confunde com número de questão); rótulos "Questão N" preservados |
| **OAB: gabarito da aplicação errada** | exames com **reaplicação** (VI, IX, XX) misturavam cadernos e gabaritos das duas aplicações | `separar_aplicacoes` (`bancas/oab.py`): prova reaplicada pelo rótulo; gabarito vai para a aplicação de data mais próxima |
| Links mortos (404) da FGV (seplag, tjro21, segep-ro) | a banca tirou os PDFs do ar | `Cliente.arquivado`: Internet Archive (API de disponibilidade → CDX), bytes originais via `id_`; a origem fica em `<pdf>.arquivado` |
| Rede | espera fixa, ignorava `Retry-After` | recuo exponencial com jitter; respeita `Retry-After` (teto 120 s) |
| Auditor não via o rodapé da OAB | regex só conhecia "EXAME **DE** ORDEM" | auditoria reconhece "DO" e "Tipo X – Página N" |

**Resultado medido** (banco real, após as correções):

| | OAB | FGV |
|---|---|---|
| Questões distintas | 4.200 | 3.620 |
| `ok` (entram no export padrão) | 4.189 | 3.547 |
| `revisar` | 11 | 73 |
| Sem resposta marcada, **exceto anuladas** | 5 | 1 |

- OAB: exames cujos 4 tipos de caderno concordam (≤ 3 divergências): **9 → 42 de 46** depois da correção de rodapé; os dois exames que concentravam conflito de gabarito (VI e IX, com reaplicação) caíram de 79 e 66 questões em `revisar` para poucas.
- FGV: cadernos em `revisar` 19 → 5; aplicações sem gabarito 496 → 81 (80 eram o seplag, recuperado depois via Internet Archive).
- O auditor (`python -m provas auditar`) termina com "todo defeito está marcado para revisão".
- Os cadernos `revisar` da OAB (192) quase todos têm só 1–3 questões divergentes entre tipos; o filtro de export é **por questão**, não por caderno.

**Rede de segurança de parsers**: `python -m provas regressao` relê todos os PDFs em cache (sem rede) e compara o hash de cada questão com `tests/baseline/questoes.json`. Qualquer mudança de parser mostra, em português, quais questões mudaram. Se a mudança é intencional: `--atualizar`. Esta ferramenta teria evitado duas regressões que apareceram hoje (um recorte de rodapé que engolia números de questão; uma regra de reordenar alternativas que engolia questões seguintes).

**Limites conhecidos (fora do alcance de texto)**:
- Alternativas **desenhadas** (fluxogramas, TCE-BA q.64) ou em **fonte de símbolos** (SEE-PE matemática): não há texto. Ficam em `revisar` com o alerta; a saída correta é guardar o recorte da página como imagem.
- Questão com **quadro** no lugar das alternativas (PrefSJC q.59).
- CI: `.github/workflows/ci.yml` roda lint (ruff) e os testes a cada push.

## 11. Busca por ano e disciplina confiável (2026-10-31)

### Busca por ano

```bash
.venv/Scripts/python.exe -m provas buscar fgv --ano 2026 --listar   # só mostra o que achou
.venv/Scripts/python.exe -m provas buscar fgv --ano 2026            # coleta: todos os concursos, cargos, questões e gabaritos
.venv/Scripts/python.exe -m provas exportar --ano 2026 --out data/fgv_2026.jsonl
```

- **Vale para qualquer banca com adapter**, exceto a OAB (`busca_por_ano = False`: exame unificado, coleta-se por exame).
- **O ano vem da data de aplicação de cada prova** (o `<time>` do bloco da página), não do nome. O nome engana nos dois sentidos: `dnit23`, `tjgo2025` e `psutjrs25` tiveram prova em 2026; a página do CPNU 2 está cheia de editais de 2026, mas as provas foram em 2025. O nome só descarta de antemão o que é antigo demais (`busca.candidato`: de ano−4 a ano+1; ano desconhecido sempre é conferido).
- Dentro de um concurso, só entram os cadernos aplicados no ano (`Politica.ano`); caderno sem data passa.
- O site da FGV tem duas abas, e **quase todos os concursos do ano corrente estão em "Em andamento"** (o adapter só lia "Realizados"). Concursos fora de `/concursos/` (`/exames/cfc/2026.3`, `/processoseletivo/inb2026`) ganham slug com o caminho (`exames__cfc__2026.3`): o último trecho sozinho colidia (`2026.1` existe no CFC e no EQT).
- Reexecutar é incremental: pula o concurso já no banco **com gabarito definitivo**; quem ainda está sem gabarito ou só com o preliminar é revisitado (a banca publica o definitivo semanas depois). `--refazer` força tudo.
- Concurso do ano cuja prova ainda não saiu aparece no relatório como `--` ("nenhuma prova objetiva publicada"), em vez de sumir.

Medido em 31/10/2026: 384 concursos no site, 315 conferidos, **42 com prova em 2026** e 16 de 2026 ainda sem prova publicada.

### Disciplina (`provas/enrich/disciplinas.py`)

Antes: `disciplina_raw` era o cabeçalho cru do PDF, e `disciplina_id` estava vazio em 100% das questões. Auditoria dos dados reais mostrou que o cabeçalho, sozinho, **erra em blocos inteiros**: quando o parser não lê o título da seção seguinte, o anterior "vaza" (201 questões de saúde sob "Raciocínio Lógico" em Nova Iguaçu; 84 de agropecuária sob "Direito Constitucional" na ADAB; CPC sob "Direito da Criança" no CSJT).

Agora: vocabulário fechado de 60 disciplinas (tabela `disciplina`, com `grupo`), e uma decisão por questão em `questao_disciplina` com `status` (`ok`|`revisar`), `confianca`, `origem`, `motivos` e `alternativa` (2ª opção, para quem revisa). Roda sozinho depois de `buscar`, `coletar` e `coletar-lote`; manual: `classificar-disciplinas [--refazer]`.

| Origem | Quando é `ok` |
|---|---|
| `cabecalho` | rótulo canonizado (caixa, acento, "Noções de", rótulo cortado na quebra de linha) **e** confirmado pelo texto; texto neutro só se a questão está entre confirmadas do mesmo bloco ou colada a uma. Bloco ≥ 6 questões com < 40% confirmadas é suspeito inteiro. Texto forte de outro grupo derruba o cabeçalho (vira `revisar`, com o cabeçalho em `alternativa`). |
| `cabecalho+conteudo` | rótulo composto ("Direito Civil e Processual Civil") e o texto desempata com folga |
| `cargo` | "Conhecimentos Específicos" de cargo de área única ("Professor de Biologia") **e** o texto confirma |
| `vizinhas` | até 3 questões indecisas entre duas âncoras `ok` da mesma disciplina, sem texto contrário |

**O texto sozinho nunca dá `ok`.** Medido nas 819 questões com cabeçalho conferido: o vocabulário acerta ~62% da disciplina exata (87% do grupo) e a lei citada, 42% (Administração cita a Lei 14.133; Legislação Educacional cita o ECA). Sem cabeçalho/cargo, a questão fica `revisar` com a sugestão do texto. Cargos jurídicos e policiais (Juiz, Procurador, Cabo PM) dizem que é Direito, mas não a subárea: também `revisar`.

**Resultado medido** (banco anterior à coleta de 2026): FGV 1.545 `ok`; conferência manual de 60 sorteadas entre as `ok`: **57 certas (~95%)**; os 3 erros são vizinhos de área (Luckesi/avaliação sob "Legislação Educacional" é Pedagogia). A versão anterior desta mesma lógica, que aceitava cabeçalho com texto neutro, dava 47/60 (78%): por isso a regra de confirmação. OAB: tudo `revisar` (o PDF da OAB não tem cabeçalho de disciplina).

Export: `disciplina` ganhou `nome`, `grupo`, `status`, `confianca`, `origem`, `motivos`, `alternativa`; cada aplicação ganhou `data_aplicacao`.

Limites: classificar a subárea quando o PDF não traz cabeçalho (provas de juiz, OAB) exige entender o enunciado; palavra-chave não chega lá com confiança. O caminho para reduzir a fila `revisar` é um classificador por modelo de linguagem restrito ao vocabulário fechado, validado contra as questões `ok` (que servem de gabarito).

## 12. Por que havia tantas questões "com defeito" (2026-10-31)

Revisando a coleta de 2026, o usuário notou que quase toda questão marcada como defeituosa estava certa, e que o gabarito traz o cargo e o tipo no título da tabela. Medimos: das 6 que ele revisou, 5 eram falso positivo. As causas, todas corrigidas:

| Causa | Efeito | Correção |
|---|---|---|
| **Gabarito definitivo de 2026 em formato novo** (`Cargo - 1 - Turno Manhã`, respostas intercaladas `1 A 2 C`; cabeçalho às vezes quebrado em 2 linhas). O leitor só entendia `PROVA TIPO 1` com respostas em blocos | 138 cadernos só com o preliminar e 242 aplicações sem resposta | `secoes_do_gabarito` (`bancas/fgv.py`): lê os dois layouts, separa cargo/tipo/turno; o turno da capa (`NÍVEL SUPERIOR – TARDE`) desempata cargo+tipo iguais. Resultado: definitivo em 2026 de 58 para 190 cadernos; sem resposta, 242 para 5. 294 de 296 cadernos conferem com o gravado |
| **Última questão objetiva engolindo a prova discursiva** (`Prova Discursiva`, `Questões Discursivas`, `QUESTÃO DISCURSIVA`, `REDAÇÃO`, `Questão 1` reiniciando): alternativa E de até 14 mil caracteres | 68 dos 92 casos de alternativa gigante | `_fim_da_ultima` (`scrape_fgv_questoes.py`): corta antes desses títulos, só depois da alternativa (A), para não confundir com cabeçalho de seção |
| **Bloco `READ TEXT` entre questões de inglês** caía na alternativa da questão anterior | alternativa gigante e a questão seguinte sem texto de apoio | vira `texto_apoio` das N questões seguintes (`QUESTIONS 21 TO 30`) |
| **Sigla no rótulo do gabarito** (`Analista de Sistemas (TI)` x capa `Tecnologia da Informação`) | o rótulo genérico `Analista Judiciário` ganhava e entregava as respostas de outro cargo (TJRJ) | `SIGLAS_AREA`: TI, TIC e RH expandem antes de comparar |
| **Resposta guardada vinda do preliminar** | o definitivo, que corrige respostas após recursos, acusava "gabarito diverge" em todos os cadernos que dividem a questão (6 questões geraram 61 cadernos em revisar) | `_apoiada_por_definitivo`: se a guardada só tem apoio de preliminar, o definitivo a substitui. Dois definitivos que discordam ainda alertam |
| **Motivo `gabarito` pegajoso** (só saía por revisão manual) | 37 questões marcadas por leituras antigas e já consistentes | `curar_gabaritos`: sai sozinho quando todas as aplicações concordam com a resposta guardada. Questão corrigida à mão não é tocada |
| **Checagem de "alternativas repetidas" usava texto normalizado** (apaga sinais) | `1.` e `-1.`, `y = 0` e `y ≠ 0` contavam como iguais | só texto idêntico conta |
| **Rodapé `TIPO 1 – PÁGINA N`** vazava no texto (ENAM) sem marca de revisão | 29 defeitos silenciosos | `eh_cabecalho` reconhece o rodapé |
| **Enunciado quase vazio** sem figura passava como ok | defeito silencioso | motivo `enunciado`: só a questão sai do export padrão, não o caderno |
| **Leituras antigas ficavam órfãs** a cada recoleta | 281 questões sem caderno sujando auditor e contagens | `limpar_orfas` (roda ao fim de todo `coletar`): preserva as removidas e as corrigidas por você |

**Resultado medido (FGV):** questões em `revisar` de 194 (1,6%) para 44 (0,4%); em 2026, de 250 para 57. Os 22 cadernos que sobram em `revisar` são, quase todos, limites reais: alternativas desenhadas como figura (TCE-BA q.64, ALERJ q.79, PC-PI q.14), PDF sem camada de texto (IBGE, FAMEMA), questão faltando (SJC História), e as duas reaplicações da NAV Brasil, que têm gabarito próprio.

Conferência dos parsers: `python -m provas regressao` mostrou só 7 cadernos antigos alterados, todos nos casos corrigidos (última questão e blocos de inglês). Para refazer a coleta de um concurso: `python -m provas coletar fgv --concurso <slug>`; de um ano inteiro: `python -m provas buscar fgv --ano 2026 --refazer`.

## 13. Classificação jurídica: quando a questão é "não" (2026-10-31)

`questao_juridica.nivel` diz se a questão é de legislação/Direito. O que se descarta sem olhar é o `nao`, então ele é o que precisa de garantia. Regra de projeto: **"não" exige duas coisas ao mesmo tempo, nenhum sinal jurídico forte E evidência de que o assunto é outro. Na dúvida é `revisar`, nunca `nao`.**

Auditoria feita à mão (leitura de ~330 questões sorteadas no banco FGV) achou falsos negativos no detector antigo, e todos têm causa conhecida:

| Falha medida | Exemplo real | Correção |
|---|---|---|
| Norma citada com sigla de órgão entre o tipo e o número | `Portaria MTP nº 1.467/2022`, `Resolução CNPC nº 46/2021`, `Decreto Federal nº 70.274/1972`, `Circular Susep nº 648/2021`, `Resolução COFEN Nº 736/2024` | `REGEX_NORMA_CITADA` aceita tipo + até 3 palavras/siglas + `nº` (inclusive `Nº`) ou `número/ano`; também LDB, NR-N, Código de Ética/Administração |
| Cabeçalho que vaza (`nao` só porque o título da seção era "Raciocínio Lógico") | questão de licitação sob cabeçalho de lógica | o cabeçalho não decide mais: vale `questao_disciplina` (confirmada pelo texto) |
| Regra de gramática aplicada a qualquer questão | `Maria, brasileira nata, casou-se... cartório` marcada "português" | só vale com disciplina desconhecida ou Linguagens, e com no máximo 1 termo jurídico |
| Vocabulário de Direito sem citar norma | `ilícitos`, `constitucionalmente`, `ajuizou... Juizado`, `licença ambiental`, `fatos alegados em um processo`, `nexo técnico previdenciário` | `REGEX_TERMO_JURIDICO` (fortes) e `REGEX_TERMO_FRACO` (dano, sanção, regulação...) |
| Questão sem nenhuma evidência de domínio virava "não" por exclusão | Direito Empresarial narrado sem vocabulário típico | agora é `revisar` (`dominio_desconhecido`) |

Caminhos do `nao` (todos exigem ausência de norma e de termo jurídico forte):

| Regra | Evidência de outro assunto |
|---|---|
| `disciplina_fora_do_direito` | disciplina confirmada pelo texto fora do Direito (saúde, exatas, tecnologia, linguagens, gestão, educação...) |
| `sem_sinal_juridico+dominio_provavel` | disciplina só sugerida pelo texto, e nenhum vocabulário fraco |
| `disciplina_nao_juridica` | cabeçalho do PDF fora do Direito, sem sinal jurídico |
| `lingua_portuguesa` / `lingua_inglesa` | marcadores gramaticais / texto em inglês |

**Auditoria final (leitura cega no banco real):**
- 110 "não" sorteados: **0 questões claramente de Direito**; 4 de fronteira (administração pública/regulação: referencial curricular, contratação de TI, acidente em serviço, avaliação biopsicossocial).
- Faixa de risco (não com algum vocabulário jurídico fraco), 130 lidas: 5 falsos negativos, todos corrigidos depois com termos novos.
- Estimativa do erro do `nao`: **abaixo de 1% de Direito de fato**, até ~4% se contarmos fronteira. Não é garantia: é o que 330 leituras permitem afirmar.

**Distribuição (FGV, 12.342 questões):** não 5.930 (48,0%), sim 4.392 (35,6%), revisar 2.020 (16,4%). Em 2026: não 4.033, sim 3.299, revisar 1.465. OAB: tudo `sim`.

O `revisar` (16%) é o preço da regra: são questões com termo jurídico sem norma, domínio desconhecido ou disciplina sugerida pelo Direito sem confirmação. O maior balde (`termo_juridico_sem_norma`, 836) é cerca de 70% Direito de verdade; não promovi a "sim" porque 30% eram falso positivo (`sociedade empresária` em questões de marketing).

A classificação usa `questao_disciplina`, então `classificar-disciplinas` roda antes (a linha de comando já faz nessa ordem, inclusive após `coletar`).

## 14. Normas e artigos citados (etapa 1 do detector de artigos, 2026-10-31)

`provas/enrich/normas.py` preenche o que a fase 4 tinha desenhado e nunca ligado: `norma`, `questao_norma` (estavam vazias) e uma tabela nova, `questao_dispositivo`, com uma linha por artigo/parágrafo/inciso/alínea/súmula **citado no texto**. Roda sozinho depois de `coletar`, `coletar-lote` e `buscar`; manual: `python -m provas detectar-normas` (refaz tudo, ~40 s no banco atual). O export ganhou `normas` e `dispositivos`.

**Tamanho do problema (medido):** das 8.592 questões jurídicas (`sim`), só ~9% citam artigo e ~45% citam só a lei. Esta etapa resolve a parte citada; inferir o artigo das demais exige o texto das leis (etapas seguintes).

**Identidade da norma:** id estável, no espírito do URN LexML: `cf:1988`, `lei:8112:1990`, `dl:2848:1940`, `lc:101:2000`, `res:cnj:125:2010`, `lei-estadual:1234:2010`, `sv:13`, `sumula:stj:7`. Lei federal citada sem ano (`Lei nº 8.112`) ganha o ano pelo catálogo ou pelo ano dominante nas outras questões (a numeração de leis, LCs e decretos-lei federais é única). Normas sem texto único viram famílias: `ce:tocantins` (Constituição Estadual), `ri:alerj`, `lo:...`, `codigo-etica:medica`. Catálogo: ~75 normas com nome por extenso e sigla.

**Como cada artigo encontra a sua norma (`origem`)** — só as quatro primeiras dão `ok`:

| Origem | Exemplo real |
|---|---|
| `explicita` | `Art. 5º, LXIII, da CF`; `§ 1º do art. 17-B da Lei nº 8.429/1992`; `art. 1.025, CPC`; `(Art. 3 ao 25) da Convenção Americana` |
| `antes` | `Lei nº 5.010/1966, Art. 62`; `Constituição Federal no seu art. 144` |
| `lista` | `Art. 15 e Art. 16, §1º, ambos da Lei nº 10.826/03`; `Art. 138 c/c. o Art. 141 ... ambos do CP` |
| `anafora` | `art. 68 do referido diploma`; `Lei nº 11.343/2006, a qual prevê, em seu Art. 57` |
| `norma_do_enunciado` / `unica_da_questao` | artigo sem norma ao lado; a questão só cita uma (`revisar`: "a Lei 9.983 introduziu no artigo 168-A" é do CP) |
| `sem_norma` | nenhuma pista (`revisar`, `norma_id` NULL) |

Cada linha guarda também `papel` (`enunciado`, `apoio`, `correta`, `distrator`): artigo citado só em alternativa errada costuma ser distrator.

**Armadilhas medidas e tratadas:** `CC` é número romano válido (200), então `422, do CC` virava inciso CC; romano solto só vale depois de vírgula/"e", nunca depois de "do/da". Siglas ambíguas (`CPP` = Curva de Possibilidades de Produção, `PERT/CPM`, `CC BY-SA`) e famílias genéricas (`Tratado de Psiquiatria`, `protocolo TCP`) só contam se um artigo aponta para elas ou se a norma aparece por extenso. `constituição` minúscula é substantivo comum; `Constituição de 1946` não é a CF/88.

**Resultado (banco atual, 16.555 questões):** 1.355 dispositivos `ok` em 707 questões, 240 em `revisar`, 29 súmulas; 805 normas distintas. **Leitura cega de 90 `ok`** (60 sorteadas e as 30 das regras mais arriscadas: vírgula, parêntese, anáfora): **90/90 certas**. Cruzamento com `questao_juridica`: só 13 questões `nao` citam norma, e são normas reais em questões de outra área (Resoluções do CMN em auditoria, LDB em pedagogia).

**Próximas etapas:** (2) baixar o texto das normas do catálogo (Planalto/LexML) dividido por dispositivo, com versão por data, e alinhar a alternativa correta com o texto da lei (a banca copia a "letra da lei"); (3) busca híbrida BM25 + embeddings, avaliada nas questões que citam o artigo (esconde-se a citação e mede-se se a busca a recupera); (4) reranking com modelo de linguagem restrito aos candidatos; (5) marcar questão desatualizada quando o artigo mudou depois da prova.

## 15. Texto das leis e artigo inferido (etapa 2 do detector de artigos, 2026-10-31)

### Texto das normas (`provas/enrich/leis.py`, `python -m provas coletar-leis`)

Baixa do Planalto o texto compilado das normas citadas em ≥ 5 questões (100 normas, 13.850 artigos, 53.255 dispositivos) e divide por caput, parágrafo, inciso e alínea em `norma_dispositivo`. Proveniência em `norma_fonte` (URL + sha256); HTML original em `data/raw/normas/` (cache: rodar de novo não rebaixa, só redivide).

- **Redação anterior guardada**: o Planalto risca (`<strike>`) a redação antiga e anota a nova ("Redação dada pela Lei nº 9.527, de 10.12.97"). Cada dispositivo tem `vigente`, `nota`, `alterado_por` (id da lei) e `ano_nota`. 4.437 dispositivos são redações anteriores ou revogados: é a base para marcar questão desatualizada (etapa 5).
- **Rubrica e seção**: "Roubo", "Uso de documento falso", "Direito à Vida" (`rubrica`) e "TÍTULO II DOS CRIMES CONTRA O PATRIMÔNIO > CAPÍTULO II" (`secao`). A rubrica é o que liga a questão ("praticou roubo") ao texto do artigo ("subtrair coisa móvel... mediante grave ameaça").
- **Endereço**: não há regra única (`l8112cons.htm`, `l10406compilada.htm`, `_ato2015-2018/2015/lei/l13105.htm`); `candidatos()` gera as variantes e a página só é aceita se o número da norma aparece no começo dela.

Armadilhas encontradas nas páginas (todas com teste em `tests/test_leis.py`):

| Armadilha | Efeito | Tratamento |
|---|---|---|
| Quebra de linha do código-fonte dentro do parágrafo (`Art.⏎427.`) | 189 dos 194 artigos da Lei 14.133 sumiam; o texto ia para o artigo anterior | fim de linha = fim de bloco HTML/`<br>`, nunca `\n` do fonte |
| `Art. 100 - A ação penal` | virava "art. 100-A" (também no detector da etapa 1) | sufixo só colado ao número (`121-A`, `241- A`) |
| Rodapé "Este texto não substitui o publicado" no topo (CLT, tratados) | a leitura parava no art. 2 | rodapé só encerra depois de artigos; se a numeração recomeça no art. 1º, o que veio antes era o ato de aprovação (decreto-lei da CLT) |
| Página da CF traz CF + ADCT, e o índice do topo cita o ADCT | tudo ia para o ADCT | troca para o ADCT só depois do texto da CF |
| Tratados (`ARTIGO 4` / `Direito à Vida` / `1. Toda pessoa...`) | sem artigos | modo tratado nos decretos de promulgação |
| Nota que quebra de linha ou não fecha o parêntese | nota no meio do texto | notas separadas depois de juntar as linhas do dispositivo |
| Página em UTF-16 (Lei Maria da Penha) | "não é esta norma" | detecta o BOM |

Conferência: CF, ADCT, CP, CPC, ECA, Lei 8.112, 14.133, CDC, EAOAB, LDB, Pacto de São José sem nenhum artigo faltando; CC, CTN, CPP e CLT só sem artigos revogados em bloco ("Arts. 1.620 a 1.629. Revogados").

### Artigo inferido (`provas/enrich/alinhamento.py`, `inferir-artigos`, `avaliar-artigos`)

Para questões que citam norma com texto baixado mas não citam (ok) o artigo. Tabela `questao_artigo_inferido`; no export, `artigos_inferidos`.

| Método | Como | Status |
|---|---|---|
| `literal_enunciado` | o enunciado transcreve um dispositivo: ≥ 6 trincas de palavras de conteúdo em comum e sobreposição ≥ 0,5 | `ok` |
| `literal_correta` | a alternativa correta transcreve um dispositivo | `revisar` |
| `bm25` | ranking dos artigos das normas citadas (texto + rubrica ×3 + seção) | `revisar` (sugestão) |

**Avaliação automática** (`avaliar-artigos`): nas 536 questões que citam o artigo, apaga-se a citação e mede-se se o método a recupera.

| Métrica | Valor |
|---|---|
| `literal_enunciado` com status ok | 48 previsões, **95,8%** certas (≈ 89–99% no intervalo de 95%) |
| `literal_correta` | ~70% (por isso fica em revisar: a alternativa certa costuma parafrasear um artigo vizinho) |
| BM25 acerto no 1º / 3 / 5 / 10 primeiros | **45% / 62% / 67% / 76%** |

Evolução medida durante o trabalho: BM25 só com texto 35% no 1º; com rubrica 43%; com o texto das leis corrigido (quebra de linha, CLT) 45%. **Leitura cega de 35 inferências `ok`** nas questões que só citavam a lei: 33 certas, 1 duvidosa.

**Resultado:** 215 questões novas com artigo `ok` por transcrição; 2.861 com sugestões. No export padrão das jurídicas, questões com artigo `ok` passaram de 460 (10,9%) para 637 (15,1%), e 1.432 (33,9%) têm sugestão para revisar.

**Limite medido:** comparação de palavras não passa de ~45% no 1º lugar porque as questões de FGV/OAB são casos narrados ("Sérgio apresentou documento adulterado ao gerente"), não a letra da lei. O próximo salto exige semântica: embeddings para busca (etapa 3) e reranking por modelo de linguagem restrito aos candidatos do BM25 (etapa 4), que já entra com 76% de chance de ter o artigo certo entre os 10 primeiros.

---

## 16. Gabarito do cargo certo e mapa de artigos (2026-11-06)

### O erro

O gabarito de um concurso grande traz uma seção por cargo e tipo ("Professor de Física – Tipo 1"). O casamento antigo juntava *todas* as palavras da capa num saco só e aceitava sem conferir um PDF que só tinha uma seção. Relendo os 296 cadernos FGV do cache, 8 estavam com respostas de outro cargo:

| Caderno | Recebia o gabarito de |
|---|---|
| see-pe Professor de Física | Professor de **Educação** Física ("educação" estava na capa: "Secretaria de Educação") |
| pcpi25 Oficial Investigador e 3 Peritos | Delegado (o PDF do Delegado vinha antes na página e só tinha uma seção) |
| tceba Agente Público | Analista de Controle Externo |
| pssibge25 Supervisor de Coleta | Agente de Pesquisas e Mapeamento |
| fempar27 (Tipo 1 Inglês × Espanhol) | a seção de Inglês, por ordem |

### A regra nova (`bancas/fgv.vincular_gabarito`)

- **Três evidências independentes do cargo:** o nome na página, o nome do arquivo da prova (`oficial-investigador-cns100-tipo-1.pdf`) e as linhas do topo da capa, em janelas de 1 a 3 linhas (o cargo vem numa linha própria: "PROFESSOR DE FÍSICA").
- **Nota = F1 entre as palavras do título da seção e cada evidência:** palavra a mais no título ("Educação") derruba a precisão; título genérico demais ("Analista Judiciário") derruba a cobertura. Também vale só o final do título ("Técnico em Desenvolvimento ... - Assistente Administrativo" contra a capa "ASSISTENTE ADMINISTRATIVO"). Código do cargo igual nos dois lados (`CNS106`) decide.
- **Grafia parecida exige o mesmo começo:** "Neurologista" e "Pneumologista" deixam de ser a mesma palavra.
- **Nunca chuta:** nota < 0,30 com outras seções → recusa; empate → usa só as respostas em que as seções empatadas concordam; nota < 0,50 com a capa dizendo outro cargo → `conflito`, a seção nunca é usada.
- **O pipeline (`pipeline.escolher_gabarito`) avalia todos os PDFs de gabarito da aplicação** e fica com o melhor: compatível com as questões, vínculo mais seguro, definitivo, nota. Antes era o primeiro que tivesse uma seção do tipo.

Resultado nos 296 cadernos: 277 iguais com confiança alta, os 8 errados corrigidos (recoletando, cada um achou a própria seção em outro PDF), nenhum caderno certo perdido.

### O que fica gravado

- `caderno.gabarito_secao`, `gabarito_nota`, `gabarito_vinculo` (alta | media | baixa) e `capa` (esquema v3, migração automática).
- `cargo.nome_oficial`: o nome como a banca escreve no gabarito quando o vínculo é seguro ("cns107-especialista-legislativo-..." → "Especialista Legislativo - Nível IV - Elaboração Legislativa"). Não substitui o nome da página quando a seção é mais genérica.
- `conferir-gabaritos` refaz a conferência com os PDFs do cache (sem internet), preenche esses campos nos cadernos antigos e, com `--corrigir`, recoleta os concursos com gabarito de outro cargo.

### Mapa de artigos (`enrich/mapa.py`)

`questao_artigo` tem um artigo por questão, de onde vier: `citado` (etapa 1), `citado_distrator` (só alternativa errada cita: `revisar`), `inferido_<metodo>` (etapa 2, só o 1º colocado e só para quem não cita artigo). A view `v_mapa_artigos` cruza com banca, concurso, ano, cargo oficial, nível e disciplina. `python -m provas mapa` conta questões **distintas** (os 4 tipos de caderno contam uma vez) e concursos; por padrão só status `ok`. O export JSONL ganhou `artigos`, `cargos_oficiais`, e `cargo_oficial`/`nivel`/`gabarito_vinculo` em cada aplicação.

`python -m provas autopilot fgv --anos 2025-2026` encadeia coleta, enriquecimento, texto das leis, nova inferência, mapa, conferência do gabarito e auditoria, e sai com código 1 se sobrar gabarito de outro cargo ou defeito fora da revisão.

---

## 17. Confiança medida e painel (2026-11-06)

**Regra do projeto:** uma etapa só marca `ok` quando uma medição independente passa de **90%**; o resto entra como sugestão (`revisar`), visível no painel com "incluir sugestões". É a ideia de *selective prediction*: escolher o limiar em dados à parte para garantir a precisão alvo, aceitando cobrir menos.

| Etapa | Como foi medido | Casos | Precisão | Uso |
|---|---|---|---|---|
| Gabarito do cargo certo | a mesma questão em cargos diferentes do concurso tem de ter a mesma resposta | 226 cadernos, 8.481 questões compartilhadas | **100%** (limite inferior ~99%) | todas as respostas |
| Artigo citado no texto | leitura cega (seção 14) | 90 | **100%** | `ok` |
| Transcrição no enunciado (regra antiga) | citação apagada de quem cita o artigo | 48 | 95,8% | `ok` |
| **Transcrição + BM25 concordando** (nova) | idem; ≥ 4 trincas e o BM25 põe o mesmo artigo em 1º | 76 (soma) | **93,4%**; mediana 91,5% fora da amostra (2 metades, 300 sorteios) | `ok` |
| BM25 em 1º lugar | idem | 536 | 45% (top-10: 76%) | sugestão |

Sinais testados e descartados por não chegarem a 90% com volume: razão entre o 1º e o 2º escore do BM25 (85% com ≥ 2×), "uma norma só" (89,6%), concordância enunciado × alternativa (70%), transcrição na alternativa correta (61–83%).

**Sem modelo de linguagem.** O projeto fica só com métodos locais (regex, transcrição, BM25): nada depende de API paga. O reranking por LLM (etapa 4 do plano) foi implementado e removido a pedido; o que o BM25 sugere continua como sugestão, fora do mapa padrão, porque não passa de 90%.

**Painel (`painel.py`, comando `painel`, gerado também pelo `autopilot`).** HTML único, sem servidor: artigos e leis mais cobrados com filtros (banca, anos, lei, disciplina, cargo, incluir sugestões), clique no artigo para ver as questões, série por ano, tabela de confiança medida (lê `avaliacao_artigos.json` e refaz o teste de concordância) e lista de cadernos que pedem atenção.

---

## 18. Segunda rodada: os defeitos que o painel mostrou (2026-11-07)

Com 786 cadernos FGV e 155 da OAB, o painel mostrou três números abaixo do esperado: concordância do gabarito entre cargos 92,9% (45 cadernos discordantes), transcrição de artigo 89,5% e ~150 cadernos da OAB com alerta `[cruzada]`. Causas e correções:

### Gabarito do cargo certo (`bancas/fgv.py`, `pipeline.py`)

| Causa (caso real) | Correção |
|---|---|
| O pipeline parava no 1º PDF com seção "alta" (MPRJ: Técnico recebia o gabarito do Analista; EBSERH: Físicos recebia "Radioterapia" do PDF dos médicos) | avalia todos os PDFs; a nota do cargo vem antes de definitivo/preliminar |
| Erro de digitação tolerante demais: "Elétrica" ≈ "Eletrônica" (CPRM) | Levenshtein ≤ 1 com o mesmo começo, ou mesmo radical de 7 letras ("Defensor"/"Defensoria") |
| Palavra repetida contava uma vez: "Controle Externo - Controle Externo" empatava com "Ciências Jurídicas" (TCE-RR) | casamento palavra a palavra (multiconjunto) |
| Pedaço comum a todas as seções decidia: "Professor de Educação Básica" (SEDUC-MT), "Técnico em Geociências" | só pedaço que distingue a seção vale como evidência (ideia do IDF) |
| Título com metade das palavras fora da capa era aceito: "Procurador Municipal" para "PROFESSOR DE ARTES" só por "MUNICIPAL" da prefeitura (Canaã) | precisão mínima de 0,66 |
| Turno em linha sozinha na capa ("MANHÃ") e no começo do título ("MANHÃ - AUDITOR", "TURNO: MANHÃ"); tipo só na capa ("PROVA TIPO 1"); cor entre parênteses ("(BRANCA)") | lidos; se o turno elimina todas as seções, é ignorado (TRF5: capa "TARDE", gabarito "Manhã") |
| Cargo no começo do título ("Pediatria - Acesso Direto") | o começo do título também é testado |
| Código da prova ("PROVA A101", TRF3) | decide, como o CNS106 |
| **Impressão digital das respostas** | nas questões que o caderno compartilha com outros cargos (com gabarito definitivo), o gabarito candidato tem de acertar a resposta já conhecida: o de outra prova concorda ~20%, o certo ~100%. Abaixo de 50% com 8+ questões conhecidas, é vetado |

### OAB (`scrape_oab.py`)

| Causa | Correção |
|---|---|
| O "Questionário de percepção sobre a prova" do fim do caderno ("muito bom / bom / regular / ruim") virava as alternativas da última questão: a questão 80 de cada tipo ficava diferente e os tipos não se cruzavam (2 alertas `[cruzada]` em quase todo exame) | o texto é cortado no questionário |
| Rodapé colado no texto ("serviços. TIPO 1 – BRANCA – Página 10") e número de página no fim ("interessados. 2"): muda de tipo para tipo e a mesma questão virava duas (11548, 11549, 14709, 13415: 13 a 40 alertas) | removidos; "art. 5" e "inc. 2" ficam (só corta número depois de palavra de 4+ letras) |
| Gabarito que é só a tabela de correspondência (11545): lia só o tipo 1 | lê os quatro tipos (a OAB embaralha as questões, não as alternativas: mesma letra em 936 de 936) |

### Artigo por transcrição (`enrich/alinhamento.py`)

Com 799 questões de teste a regra caiu para 89,5%. A leitura dos erros mostrou o art. 1º ("Esta Lei dispõe sobre...") casando com a apresentação da lei no enunciado ("A Lei 14.133 dispõe sobre..."), não com o que se cobra: 4 de 9 certas. Sem o art. 1º: **92,0% em 137 questões** no `avaliar-artigos` (mediana 91,4% em metades sorteadas). Vários "erros" restantes são o artigo de outra lei também citada na questão (o teste só conhece os artigos citados explicitamente), então a precisão real é maior que a medida.

### Pendentes (medidos, não corrigidos)

- 51 questões FGV com "alternativas inválidas" (0,3%): alternativas desenhadas em vetor (símbolos, código) ou frações quebradas em linhas. Ficam `revisar`, fora do export padrão.
- Cadernos sem camada de texto ("as questões cobrem só 0% das palavras"): PDF escaneado, precisa de OCR.

### Resultado (cópia do banco, 12 concursos recoletados)

| | Antes | Depois |
|---|---|---|
| Cadernos discordantes nos 12 concursos (EBSERH, MPRJ, Canaã, TCE-RR, CPRM, SEDUC-MT, CGE-SP, TRF3, residência, Cuiabá, OAB 11545/11550) | 45 | **0** |
| Concordância geral entre cargos (alta) | 561/589 (95,2%) | 600/610 (**98,4%**); os 10 restantes são de concursos ainda não recoletados |
| Alertas `[cruzada]` da OAB recoletada | 2 por caderno | **0** |
| OAB 11545 tipos 2-4 / CGM Cuiabá | sem gabarito | com gabarito |
| Artigo `ok` por transcrição | 89,5% | **92,0%** |
| Releitura dos 773 cadernos do cache com a regra nova | — | só mudam os 14 vínculos errados (12 professores e nutricionista de Canaã com gabarito de outro cargo, TI do TCE-RR) e a Pediatria (estava com Psiquiatria da Infância) |

Erro evitado no caminho: a 1ª versão do corte do questionário apagava as 80 questões de toda prova da OAB (a capa diz "Além deste caderno... e o questionário de percepção"); a regressão pegou, e o corte passou a valer só na última menção, na metade final do texto. Outro: a impressão digital como veto se alimentava de respostas erradas antigas (o Técnico do MPRJ tinha as do Analista); virou só desempate.

### Aplicar no banco

`python -m provas recoletar` relê do cache todos os concursos do banco (os mesmos tipos que já estão lá), refaz o enriquecimento e o mapa.

---

## 19. Revisão humana dos artigos (2026-11-07)

`python -m provas revisar` abre a tela Revisão de artigos do app (`#/revisao`; código em `revisao.py`, rotas `/api/revisao/*`, e `web/src/Revisao.tsx`).

- **Fila** com filtros (situação, status, fonte, lei, banca, ano, disciplina, cargo) e duas ordens: **aleatória** (semente fixa por navegador; é a que mede) e **mais cobrados primeiro**.
- **Questão:** enunciado, texto de apoio, alternativas com a correta em destaque, citações achadas no texto, página do PDF com a questão destacada.
- **Sugestões:** os artigos do mapa e os candidatos seguintes do BM25, cada um com o **texto vigente do artigo** (`norma_dispositivo`) e a fonte. Botões Certo / Errado, "acrescentar artigo que faltou" (com prévia do texto da lei) e "não cobra artigo de lei". Teclado: ↑↓ escolhe, C certo, X errado, T texto, P PDF, Enter salva e vai à próxima, → pula.
- **Procurar o artigo certo na lei** (substitui o "acrescentar"; `revisao.buscar`, rota `/api/revisao/buscar`): procura nas leis da questão, numa lei escolhida ou em todas (~10 s na 1ª vez, para montar os índices; depois é instantâneo, pois ficam em memória). O texto da busca pode ser um trecho selecionado no enunciado ou numa alternativa (aparece o botão "Procurar na lei"), palavras digitadas, "art. 37" (o artigo vem primeiro) ou, vazio, a própria questão. A nota junta trecho transcrito (trincas iguais, peso 0,6) e vocabulário (BM25 normalizado pelo maior entre todas as leis). As palavras em comum ficam marcadas. "Ler artigo" abre o texto com ◀ ▶ para os artigos vizinhos (o certo costuma estar ao lado), a seção e o link do Planalto (`#artN`). "✓ É este" marca como certo. Não usa iframe do Planalto: o navegador não deixa ler uma página de outro site, e o texto já está no banco (`coletar-leis`).
- **Onde fica:** `questao_artigo_revisao` (decisão, fonte e status que a sugestão tinha, se foi na ordem aleatória). `mapa.aplicar_revisoes` aplica em toda reconstrução do mapa: confirmado vira `ok` (`questao_artigo.revisado = 1`), negado sai, acrescentado entra com fonte `revisado`, "sem artigo" tira a questão do mapa. A recoleta não apaga revisão.
- **Medição:** a página e o painel mostram a precisão de cada fonte segundo as revisões na ordem aleatória (a ordem escolhida por você enviesa para os casos duvidosos). Com ≥ 30 casos por fonte vira a medição mais confiável do projeto: é leitura humana, não só o teste com a citação apagada.

### Texto de outra lei transcrito (`enrich/leis.py`)

A revisão mostrou "art. 1.783-A — Estatuto da Pessoa com Deficiência": o art. 116 da Lei 13.146 manda o Código Civil "passar a vigorar acrescido" do art. 1.783-A e transcreve o texto entre aspas, que o divisor tomava como artigo da 13.146. Agora o trecho entre aspas (do “ até o ” (NR), ou até o artigo seguinte da própria lei se as aspas não fecham) fica de fora. Saem ~1.000 dispositivos de 27 leis (Crimes Hediondos transcrevia arts. 159, 213, 214... do CP; a Reforma Trabalhista é quase toda texto da CLT; o CPC transcreve o Código Eleitoral nas disposições finais), nenhum próprio da lei. Medição depois: transcrição `ok` 92,0% (138), BM25 no 1º 47,6% (era 47,2%).

## 20. Aprender com as revisões: questões parecidas já rotuladas (2026-11-07)

> A regra **forte** saiu e a **concorda** ficou mais exigente em 2026-12-28 (seção 47).

`enrich/vizinhos.py`, comando `python -m provas aprender`. Também roda dentro de `inferir-artigos`, de `autopilot` e de quem chama `_enriquecer`. Cada questão do mapa com artigo `ok` é um exemplo rotulado: citação explícita, transcrição confiável ou confirmação sua na página de revisão. Os rótulos que vieram do próprio kNN ficam de fora, para o sistema não se reforçar sozinho. Uma questão sem artigo `ok` recebe o artigo do vizinho mais parecido. A semelhança é o cosseno TF-IDF de palavras e pares de palavras, com as citações apagadas. Votam os 5 mais parecidos, e termos presentes em mais de 20% dos exemplos ficam fora. Funciona também nas questões que **não citam lei nenhuma**, que eram ~11,8 mil das ~20 mil jurídicas e que o resto do detector não alcança.

- **Calibração automática a cada execução**, deixando um de fora: cada exemplo, com as citações apagadas, é previsto pelos outros. Para cada regra, o limiar é o menor valor da grade 0,20…0,90 com precisão ≥ 90%, limite inferior de Wilson ≥ 87% (margem, porque o limiar sai da mesma amostra) e ≥ 30 casos. Sem isso a regra não dá `ok`. Há dois grupos, cada um medido como roda de verdade:
  - **com_lei**: a questão cita a lei. Os vizinhos ficam restritos a ela e o BM25 roda nas leis citadas.
  - **sem_lei**: vizinhos de qualquer lei e BM25 na lei do vizinho. É mais difícil.

  E duas regras: **concorda** (o vizinho e o BM25 põem o mesmo artigo em 1º, duas evidências independentes) e **forte** (similaridade alta sozinha). Fica tudo em `calibracao_vizinho`, e o painel mostra.
- **Medido em 2026-11-07**, numa cópia do banco com 1.703 exemplos:

  | Regra | Limiar | Precisão | Casos | Wilson |
  |---|---|---|---|---|
  | com_lei:concorda | 0,20 | 94,3% | 262 | 0,908 |
  | com_lei:forte | 0,50 | 94,9% | 98 | 0,886 |
  | sem_lei:concorda | 0,45 | 95,7% | 92 | 0,893 |
  | sem_lei:forte | 0,55 | 95,7% | 92 | 0,893 |

  Resultado: 162 questões ganharam artigo `ok` no mapa (15 delas sem lei citada) e 462 ganharam sugestão. Questões que já citam o artigo, mesmo como `revisar`, ficam de fora, como no mapa. Numa leitura minha de 20 casos sorteados entre os `ok`, 18 estavam certos. Os 2 erros eram de improbidade com similaridade ~0,20: a questão narra a conduta (arts. 10/11), mas pergunta a pena (art. 12) ou o foro (art. 17). No piloto, tirar as quase duplicatas (similaridade > 0,9) mudou pouco (concorda ≥ 0,2: 94,8% em 269), ou seja, não é só a mesma questão repetida em outra prova.
- **No mapa** (fonte `inferido_vizinho`), o resultado entra só quando é `ok` e a questão não tem outro artigo `ok`. Nesse caso substitui as sugestões `revisar` dela.
- **Na revisão**, a sugestão mostra "questão parecida já rotulada com este artigo (similaridade X%)" com um link que abre a vizinha, para comparar.
- **Ciclo:** revisar → `aprender` → mais exemplos → mais cobertura. O limiar se recalibra sozinho. Leva ~2 min no banco inteiro.

## 21. Lei provável, mapa por lei, peso dos mais cobrados e leis novas (2026-11-08)

Medição de partida, no banco real: das 14.052 questões jurídicas, só 1.905 (13,6%) tinham artigo `ok` e 7.748 não tinham nada; 6.104 não citam lei nenhuma. E o ranking "por lei" só contava quem tinha artigo.

- **Onde a lei aparece** (`normas.detectar`, tabela `questao_norma_papel`): para cada lei citada, guarda o lugar mais forte entre enunciado, apoio, correta, alternativa (sem gabarito) e distrator. Lei citada só numa alternativa errada costuma ser a pegadinha.
- **Mapa por lei** (`mapa.mapa_de_leis`, tabela `questao_lei`, view `v_mapa_leis`; `ranking(por="norma")` e a tabela de leis do painel usam essa view). Contam as seguintes fontes:
  - a lei citada no enunciado, no apoio ou na alternativa certa (`ok`);
  - a lei citada só numa alternativa (`revisar`);
  - a lei de um artigo do mapa;
  - a lei provável `ok`, para quem não tem lei `ok`.

  "Não cobra artigo de lei" tira a questão também daqui.
- **Lei provável** (`enrich/lei_provavel.py`, tabela `questao_norma_inferida`): a mesma base de vizinhos de `vizinhos.py`, com rótulo = a lei das questões que citam exatamente uma (no enunciado, no apoio ou na certa). A calibração deixa um de fora e usa as mesmas metas (≥ 90%, Wilson ≥ 87%, ≥ 30 casos), registrando em `calibracao_lei_provavel`. A confiança é a **soma dos votos** (as similaridades dos 5 vizinhos que têm a lei), não a similaridade do melhor vizinho. Medido em 6.503 exemplos: votos ≥ 0,5 dá 91,1% em 1.905 casos (Wilson 0,898), enquanto similaridade ≥ 0,35 dava 90,9% em só 618. Isso leva 769 questões sem lei para o mapa, contra 102. A lei `ok` também entra na busca do artigo (`alinhamento.classificar_banco` procura nela, como sugestão). Roda antes da inferência, em `inferir-artigos`, `aprender` e `autopilot`.
- **Peso dos artigos mais cobrados no BM25** (`alinhamento.PESO_PRIOR`): `nota = bm25/maior + 0,1·ln(1 + vezes)`. As vezes vêm só de citação `ok` e da revisão humana, nunca de inferência, para o sistema não se reforçar sozinho. Na avaliação e na calibração dos vizinhos, a própria questão não conta (`excluir`). Medido em 798 questões com a citação escondida: 1º lugar de 48,0% para 52,8% (peso 0,05: 50,5%; 0,2: 49,5%; 0,3: 44,1%).
- **Leis sem texto** (2.523 questões citavam lei sem texto baixado):
  - `coletar-leis` agora baixa a partir de 2 citações (era 5): +468 questões em leis federais.
  - Os decretos-leis e leis antigas também são procurados com 4 dígitos (`del0025.htm`): DL 25/1937 e DL 200/1967 não baixavam.
  - Lei com número fictício e sem ano ("Lei nº 123" do Município Alfa, 1.234, 1.111...) não é mais detectada como lei (`normas.NUMEROS_FICTICIOS`).
  - Entraram o Código de Ética e Disciplina da OAB (página do Conselho Federal, sem os 2 artigos da resolução que o aprova) e o Regulamento Geral do Estatuto (PDF oficial; `_html_da_fonte` converte, sem cabeçalho e número de página). São 87 questões, quase todas do Exame da OAB.

## 22. Revisão mais rápida e questão desatualizada (2026-11-08)

- **Lote por artigo** (botão "Lote por artigo" ou "Lote" em cada sugestão; `revisao.artigos_pendentes`, `lote`, `decidir_um`): o texto da lei aparece uma vez e, abaixo, todas as questões do mapa com aquele artigo. Cada uma mostra o enunciado e a alternativa certa, com ✓/✗, e há o atalho "marcar as não decididas como certas". `decidir_um` mexe só naquele artigo da questão. Não vale como amostra para medir as fontes (`aleatoria = 0`).
- **Desfazer** (botão ou Ctrl+Z; `revisao.desfazer`): cada gravação (individual ou em lote) guarda antes como a questão estava (`questao_artigo_revisao_historico`). Desfazer volta a última, quantas vezes quiser.
- **Backup**: a cada gravação, `data/revisoes_backup.json` é regravado com todas as decisões. Há também `python -m provas exportar-revisoes [--arquivo x.json]` e `importar-revisoes x.json`, que pula questões que não existem mais e refaz o mapa.
- **Questão possivelmente desatualizada** (etapa 5; `enrich/desatualizada.py`, tabela `questao_desatualizada`; roda no fim de `inferir-artigos`/`aprender`, em segundos). Para cada artigo `ok` do mapa, compara o ano da prova (a aplicação mais antiga) com o `ano_nota` dos dispositivos do artigo:
  - **alterado**: algum dispositivo vigente tem redação ou inclusão posterior à prova. Grava quais mudaram e a lei mais recente.
  - **revogado**: o artigo inteiro está revogado, depois da prova.

  É um aviso, não um veredito: pode ter mudado um inciso que a questão nem cobra. A revisão mostra o aviso no topo da questão e tem o filtro "só com artigo alterado depois da prova"; o painel mostra quantas são. Na cópia do banco, 202 das 1.958 questões com artigo `ok` têm o artigo alterado depois da prova. Exemplo: o art. 800 da CLT, cobrado em 2013, foi reescrito pela Reforma Trabalhista (Lei 13.467/2017).

## 23. Lei provável com a disciplina como segunda pista (2026-11-11)

Das 14.052 questões jurídicas "sim" do banco real, 5.604 não tinham nem lei nem artigo. São quase todas de lei de verdade (Processo Civil, Civil, Penal, Administrativo...), só que sem citação e sem vizinhos parecidos o bastante para a regra de votos (≥ 0,5).

A regra nova em `lei_provavel` é `disciplina` (`Disciplinas`, `concorda_disciplina`): a lei dos vizinhos é também a lei mais comum da disciplina da questão, e é ao menos metade das questões rotuladas da disciplina (`FRACAO_DISCIPLINA`). São duas pistas independentes.

Experimento no banco real, deixando um de fora:

| Regra | Precisão | Casos |
|---|---|---|
| Só a disciplina | 74–84% | — |
| Só os vizinhos, votos ≥ 0,5 | 90,5% | 1.837 |
| Vizinhos + disciplina, votos ≥ 0,1 | 91,5% | 1.293 |
| Vizinhos + disciplina, votos ≥ 0,3 | 94,2% | 792 |

A calibração da regra `disciplina` usa só os casos que a regra `votos` ainda não cobre, então o que ela acrescenta também fica medido. As duas regras ficam em `calibracao_lei_provavel`, e a coluna `regra` de `questao_norma_inferida` diz qual valeu.

## 24. Mapa visual de uma lei (2026-11-11)

`python -m provas lei [--norma cf:1988]` abre a tela Mapa das leis do app (`#/leis`). O código está em `lei_mapa.py` (API `/api/lei/*`) e `web/src/Leis.tsx`.

- **Mapa**: a lei dividida na sua estrutura (título > capítulo > seção, de `norma_dispositivo.secao`). Cada artigo é uma célula pintada pelo número de questões distintas que o cobram, em escala logarítmica de 5 tons.
  - Artigo revogado aparece hachurado.
  - Um ponto laranja indica questão com o artigo alterado depois da prova (`questao_desatualizada`).
  - Cada seção mostra quantas questões a cobram e quantos dos seus artigos já caíram, e pode ser recolhida.
  - "Fora do texto baixado" agrupa artigos citados que não estão na lei atual.
- **Números do topo**: questões que cobram a lei (`v_mapa_leis`), quantas têm artigo identificado, artigos cobrados entre todos os da lei e artigos com questão desatualizada. Abaixo vêm os 15 artigos mais cobrados, com a barra de confiáveis e sugestões, e a lista de questões que cobram a lei sem artigo identificado.
- **Filtros** (calculados no navegador sobre as linhas compactas de `estrutura`): banca, anos, cargo e "incluir sugestões". Por padrão só conta o que é `ok`.
- **Painel do artigo**: o texto por dispositivo (a redação antiga riscada, com a nota "Redação dada pela...") e a navegação ◀ ▶, também pelas setas do teclado. Mostra ainda o link do Planalto e as questões que cobram o artigo. Cada questão traz banca, ano, cargo e concurso, o enunciado e a alternativa certa, a fonte e o status, o aviso de desatualizada e o link "Abrir na revisão" (`#/revisao?id=...`).
- A URL guarda a lei e o artigo (`#/leis?norma=cf:1988&art=37`), dá para salvar como favorito.

Medido na cópia do banco: a CF tem 276 artigos, 78 seções, 1.708 questões que a cobram, 419 com artigo e 130 artigos cobrados; a página carrega em menos de 1 s.

### Só os quadrados e exportar imagem (2026-11-11)

- **"Só os quadrados (Art. N + cor)"**: mostra o mapa sem os títulos de seção. São quadrados grandes com "Art. N" e o número de questões, na ordem da lei ou dos mais cobrados. **Todos os artigos aparecem**: o nunca cobrado fica com a cor de zero (não some, para não parecer que o art. 2 não existe). "Esconder os nunca cobrados" é opcional, e a escolha fica guardada no navegador.
- **"Exportar imagem"**: desenha o mapa num `<canvas>` (sem biblioteca externa) e baixa como PNG ou copia para a área de transferência. A imagem usa os filtros da página (banca, anos, cargo, sugestões).
  - Formatos: Instagram feed 4:5 (1080×1350), quadrado (1080×1080), stories/reels/TikTok 9:16 (1080×1920), vídeo 16:9 (1920×1080) e 4K (3840×2160).
  - Opções: quais artigos (padrão: todos os da lei, na ordem da lei, com os nunca cobrados apagados e a legenda "nunca cobrado"; ou os 20/30/50 mais cobrados, ou só os já cobrados), a ordem, o tema escuro ou claro, mostrar o nº de questões e a posição (1º, 2º...), além de título, subtítulo e rodapé (o seu @) editáveis.
  - O tamanho dos quadrados é o maior que cabe no formato. A letra é a mesma em todos e ajusta-se ao rótulo mais largo. Se os quadrados ficam pequenos demais, a página avisa.

## 25. Banca Cebraspe (antigo Cespe) (2026-11-12)

`provas/bancas/cebraspe.py`. Coleta com `python -m provas coletar cebraspe --concurso PF_25`, `buscar cebraspe --ano 2025` ou `autopilot cebraspe --anos 2024-2025`.

- **Fonte:** a API pública que o próprio site usa, sem raspar HTML.
  - Lista de concursos: `apis.cebraspe.org.br/cebraspe/eventos/tipo/concursos/fase/encerrado` e `em-andamento`. Em 11/2026 eram 428 encerrados, de 2014 a 2026.
  - Arquivos de cada concurso: `eventos/<SLUG>`, com descrição e data de cada um.
  - PDFs: `cdn.cebraspe.org.br/concursos/<SLUG>/arquivos/<arquivo>`.
- **Classificação pela descrição:** "PROVA OBJETIVA…", "CADERNO DE PROVAS…" e "PROVA PREAMBULAR (OBJETIVA)" são provas. "GABARITO DEFINITIVO/PRELIMINAR…" são gabaritos. Discursiva, oral, curso de formação e padrão de resposta ficam de fora. As versões ampliada, adaptada e Braille também saem, porque repetem a prova comum.
- **Prova ↔ gabarito pela descrição (`chave`, `parear`):** o gabarito repete o que vem depois do tipo ("CONHECIMENTOS ESPECÍFICOS – CARGO 1"). Na falta de chave igual, vale a única quase igual letra a letra (erro de digitação do site: "RÉ-REQUISITO"), ou a única contida na outra com uma palavra que distingue. Há dois casos de gabarito em partes, lidas juntas (`gabaritos_do_caderno`, um gancho novo do pipeline que a FGV e a OAB não usam):
  - **prova única** com gabaritos de básicos + específicos (PC-DF 2019);
  - **caderno "CARGO N"** com o gabarito de básicos "para os cargos 13 e 14" + "específicos – cargo 14". Aqui o gabarito escolhido é o que cita o número do cargo; o genérico ("nível superior, exceto cargo 1") só entra se nenhum o cita (TJ-AM 2019).
- **Cada caderno é um "cargo" no banco:** "Conhecimentos Específicos – Cargo 1: Delegado de Polícia Federal", com o nome oficial vindo de `eventoCargos`. Os cadernos de básicos e de específicos do mesmo cargo são provas diferentes; se ficassem com o mesmo nome, o pipeline os trataria como versões um do outro.
- **Dois formatos de caderno:**
  - **Certo/Errado:** cada item vira uma questão com `{"C": "Certo", "E": "Errado"}` (`models.OPCOES_CERTO_ERRADO`). O comando ("Com base na Lei n.º 8.429/1992, julgue os itens a seguir."), com o texto e o caso que vêm antes dele, vai para o texto de apoio dos itens até o próximo comando.
  - **Múltipla escolha A–E:** cabeçalho "QUESTÃO N" (procurador, juiz, auditor fiscal). Dos 159 cadernos da amostra, 52 eram assim.
- **A leitura usa a posição das linhas (pymupdf):**
  - O número do item fica na margem da coluna, a continuação tem recuo de ~18 pt, e o comando e os textos começam na margem (ou com recuo de parágrafo, ~29 pt).
  - A margem de cada linha é a menor das vizinhas a até 120 pt, porque a coluna às vezes desloca no meio da página.
  - Os itens são a **maior sequência n, n+1, n+2…** entre as linhas que começam com número na margem. Isso descarta os números de linha dos textos (1, 5, 10…) e aceita o caderno de específicos que começa no 51.
  - Pedaços curtos de fórmula soltos à direita continuam o item.
  - A etiqueta "<IPAAM164010A01E3478>" ao lado de "Questão N" é removida.
- **Gabarito pela posição (`ler_respostas_pdf`):** a marca fica logo abaixo do número do item. Se o PDF perdeu uma marca (SEDUC-AL 2017, item 29), só aquele item fica sem resposta; pela ordem do texto o bloco inteiro de 20 se desalinharia. Também aceita marca com caractere grudado ("C\\"). A leitura pelo texto, em blocos ou em pares, fica de reserva. "X" é item anulado.
- **Ajustes no resto do sistema:**
  - `alternativas_validas` aceita C/E no banco, na auditoria e no dedupe.
  - A numeração só precisa ser sequencial a partir do primeiro item; começar fora do 1 continua alerta para as outras bancas.
  - "certo", "errado", "julgue" e "itens" viraram palavras vazias do BM25.
- **Formatos de 2024–2025:**
  - **"PROVA E GABARITO DEFINITIVO"** (AGSUS): o mesmo PDF é a prova e o gabarito, e cada item traz "B0703445 - CORRETO |" (ou "– CORRETO - ANULADO").
  - **"PROVA OBJETIVA (P1) E GABARITO PRELIMINAR COM JUSTIFICATIVAS"** (PC-DF, CAESB): depois de cada item vem "JUSTIFICATIVA - Errado. ...", ou "||JUSTIFICATIVAS|| ||C|| - Correta." na múltipla escolha. A resposta sai daí; o texto da justificativa não vira apoio, mas o comando que vem depois dele vira. Esses PDFs são lidos na ordem de gravação, porque o item às vezes continua no topo da coluna da direita depois da coluna da esquerda da página seguinte. A checagem de cobertura do texto (`CadernoLido.texto_extra`) não se aplica a eles.
  - **Tipos de caderno** ("Perfil 1 – Analista Técnico II - Tipo 3", SEBRAE): é o mesmo cargo com `caderno_tipo`, como na FGV. O pipeline lê um tipo e confere os outros.
  - Versões **"(Sem Efeito)"** e de acessibilidade ficam de fora.
  - Na múltipla escolha, o enunciado que começa com o artigo "A" ("A respeito de...") não é a alternativa A: ela é a última linha "A ..." antes da "B ...".
  - A sequência de itens é estendida com o número seguinte quando ele aparece uma vez só, fora da ordem das colunas.
- **Medido:**
  - Em 3 amostras aleatórias de concursos de 2015 a 2026, 209 de 210 cadernos bateram item a item com o gabarito (o que sobrou tinha 1 marca ausente no próprio PDF).
  - Busca completa de 2025 (`buscar cebraspe --ano 2025`, banco limpo): 50 concursos, **700 cadernos, 678 "ok" (96,9%)**, 22 em revisar, nenhum erro. São 32.419 questões (27.414 C/E e 5.005 A–E), 99,85% sem defeito, 96% com resposta e 3,5% anuladas.
  - O que ficou em revisar é de uma questão por caderno: alternativa que é fórmula (não existe como texto no PDF), item sem resposta no gabarito, ou divergência entre tipos.
  - A recoleta reconhece todas as questões, sem duplicar.

## 26. Citar não é cobrar: artigo cobrado x contexto do caso (2026-11-12)

O mapa contava como cobrado todo artigo citado no enunciado. Li 251 citações `ok` de enunciado, em duas amostras aleatórias (`avaliacao/funcao_citacao_a.csv` e `_b.csv`), e marquei à mão se a questão cobra aquele artigo. **Só 67,7% cobravam.** O resto era contexto:

- **o crime do caso:** "Antônio foi denunciado pelo roubo (art. 157 do CP)… De acordo com o CPP, a decisão do juiz está…";
- **a resposta em outro artigo:** "o art. 138 do CC dispõe que…", e a alternativa certa transcreve o art. 144;
- **a lei apresentada:** "A Lei 10.257/2001 regulamenta os arts. 182 e 183 da CF…";
- **a faixa:** "com base nos artigos 37 a 42 da CF" vira 6 artigos, e a resposta está em um.

**`enrich/interpretacao.py`** dá a cada citação do enunciado e do apoio uma função: `cobrado`, `contexto` ou `faixa`.

- **Sinais** (`sinais`, todos 0/1):
  - **a favor de cobrado:**
    - a citação está no comando da pergunta, ou num item I, II, III que o comando manda julgar;
    - a alternativa certa cita o mesmo artigo, ou o número dele aparece na pergunta;
    - a citação abre o enunciado;
    - o artigo é o 1º no BM25 da questão (sem as citações) ou da alternativa certa.
  - **contra:**
    - **tipificação:** "crime de furto (", "tipificado no", "incurso nas penas do", quando a pergunta não fala do crime. Se o comando diz "o crime", ou a resposta repete o nome do crime ("tráfico privilegiado"), o artigo é o cobrado;
    - o comando pergunta por outra lei;
    - a alternativa certa transcreve outro artigo da mesma lei (≥ 4 trincas e ≥ 50%);
    - a citação está no meio de um caso narrado ("foi denunciado", "ajuizou"…) ou entre parênteses;
    - o artigo fica fora dos 10 mais parecidos com a pergunta.
- **Modelo:** regressão logística em Python puro (`_ajustar`, sem dependência nova), com pesos em `enrich/modelo_funcao.json`. O limiar é escolhido por **validação cruzada em 10 partes**: cada citação é prevista por um modelo que não a viu. A régua é a mesma das outras regras `ok`: precisão ≥ 90%, limite de Wilson ≥ 0,87, ≥ 30 casos. O comando `calibrar-funcao` refaz tudo; basta acrescentar linhas aos CSVs de `avaliacao/`.
- **Medido (validação cruzada, 251 citações):** acima do limiar 0,686, **92,8% são cobradas de fato** (Wilson 0,876, 153 casos), e **90% das cobradas continuam `ok`**. Antes era 67,7%. Antes do modelo, as regras escritas à mão davam 90,7% na amostra usada para escrevê-las, mas só 80% na amostra nova. Por isso o modelo é medido sempre em dados que ele não viu.
- **Faixa:** só o artigo que o vocabulário da questão aponta (BM25 só entre os artigos da faixa) fica `cobrado`.
- **No resto do sistema:**
  - **Mapa:** `citado_contexto` e `citado_faixa` entram como `revisar`.
  - **Inferência:** a questão passa pela inferência de artigo (transcrição, BM25, questões parecidas) como se não citasse artigo. A transcrição que reencontra o próprio artigo de contexto (ele está transcrito no enunciado) não vira `ok`.
  - **Lei:** citada só como contexto (todas as citações dela são contexto, e ela não aparece no comando nem na alternativa certa) vira `citada_contexto` (`revisar`) no mapa por lei. Ela também sai da busca de artigo e dos rótulos da lei provável.
  - **Gabaritos internos:** o gabarito de `avaliar-artigos` e o peso dos mais cobrados (`carregar_prior`) só usam citações cobradas.
  - **Revisão:** a página mostra "só contexto" em cada citação, com o motivo.
- **Pergunta pela INCORRETA** (`alinhamento.texto_verdadeiro`, testado e **desligado**): em "assinale a incorreta" ou "exceto", a alternativa certa é a frase falsa, e a ideia era buscar o artigo nas outras alternativas, que são as verdadeiras. Medido: 1º lugar do BM25 52,6% → 52,5%. Só 10 das 833 questões de teste pedem a incorreta, pouco para concluir. Fica desligado (`USAR_POLARIDADE`) até haver mais exemplos.
- **No banco real (cópia, 2026-11-12):**
  - Das 1.238 citações de enunciado/apoio, 685 ficaram `cobrado`, 460 `contexto` e 93 `faixa`. Entre os motivos de contexto: tipificação 164, caso narrado 128, texto do artigo distante da pergunta 148, resposta em outro artigo 10.
  - No mapa, `citado:ok` caiu de 1.223 para 766 linhas: 407 viraram `citado_contexto` e 92 `citado_faixa`. Ao todo, as questões com artigo `ok` passaram de 3.533 para 3.290. Saiu do mapa o que, pela medição, era em grande parte contexto; o mapa diminuiu e ficou mais confiável.
  - Das questões com citação de contexto, 8 ganharam um artigo `ok` pela inferência e 204 ganharam sugestão para revisão. O artigo que de fato cobram costuma não estar transcrito, e aí só a revisão (ou mais rótulos para as questões parecidas) resolve.
  - 267 leis foram citadas só como contexto e saíram do "ok" no mapa por lei (questões com lei `ok`: 13.165 → 12.937).

## 27. Expansão dos artigos e reordenação aprendida (2026-11-12)

O ponto fraco era achar o artigo quando a questão não o cita: o BM25 acertava o 1º lugar em 62,9% e punha o certo entre os 10 primeiros em 87,3%. Isso foi medido nas 569 questões que citam o artigo **cobrado** (seção 26), com a citação apagada. É a mesma tarefa da competição COLIEE (artigos do Código Civil japonês para questões do exame da ordem), e lá a receita sem rede neural é BM25 seguido de uma reordenação aprendida. **`enrich/reranker.py`** faz isso em duas partes:

- **Expansão dos artigos (`Expansao`):** cada artigo ganha um segundo campo BM25 com as palavras das questões já rotuladas com ele. São as questões `ok` no mapa, tirando as que vieram das questões parecidas e as do próprio reordenador, para o sistema não se reforçar sozinho. Na medição, as palavras da própria questão saem do campo. Sozinha, somada ao BM25, a expansão piora (1º lugar 57,6%). Dentro do reordenador ela ajuda: sem ela, o 1º lugar cai de 72,2% para 71,4% e o `ok` cai de 245 para 214 casos. O ganho deve crescer com as revisões.
- **Reordenação (`Contexto.candidatos`, `ajustar`):** a regressão logística (Newton/IRLS em Python puro, sem dependência nova) recebe os 20 primeiros do BM25 e os 10 primeiros da expansão, com 12 sinais:
  - as notas do BM25 e da expansão;
  - quantas vezes o artigo já foi cobrado;
  - a transcrição no enunciado e na alternativa certa;
  - **em quantas alternativas o artigo fica entre os 3 primeiros** (os distratores costumam ser o mesmo artigo alterado);
  - os votos das questões parecidas;
  - o nome do artigo (rubrica) na questão.
- **`ok`:** o 1º lugar vira `ok` quando a probabilidade passa do limiar. A validação cruzada (5 partes por questão) é **repetida com 3 divisões**, e vale o limiar mais exigente entre elas. Perto de 90% a escolha oscilava de 0,75 a 0,85 conforme a divisão.
- **Reprodutibilidade:** os empates (artigos de leis diferentes com a mesma nota, somas em ordem de conjunto) dependiam da semente de hash do Python. Agora a ordem é fixa, e o mesmo banco dá o mesmo resultado.
- **Modelo por banco:** o modelo é refeito a cada `inferir-artigos` e fica gravado no próprio banco (`calibracao_reranker`). Banco sem calibração usa só o BM25.
- **Na inferência (`alinhamento._com_reordenacao`):** a transcrição `ok` continua em 1º (91% medido). Depois entram os 3 primeiros do reordenador (`inferido_rerank`) e, por fim, as outras transcrições como sugestão.
- **Medido (validação cruzada, 569 questões):**
  - **1º lugar 62,9% → 72,5%**, top 3 78,7% → 83,9%, top 10 87,3% → 91,6%;
  - `ok` acima do limiar 0,773: **90,9%** em 297 de 569 (Wilson 0,871).
- **No banco real (cópia):**
  - **questões com artigo `ok`: 3.265 → 4.991 (+53%)**, sendo 2.255 do reordenador;
  - as questões parecidas passaram a cobrir menos (722 → 191), porque o reordenador chega antes a muitas delas;
  - questões com lei `ok`: 12.921 → 13.007.
- **Cuidado:** a medição usa questões que citam o artigo (com a citação apagada). As que não citam podem ser mais difíceis. O painel mede a fonte "reordenador" pelas suas revisões; revisar algumas questões `inferido_rerank` confirma a precisão de verdade.

## 28. App web (Vite) para explorar o mapa (2026-11-13)

Em `web/` há um app em React + TypeScript (Vite). O backend é o mesmo servidor Python (`provas/servidor.py`), que
ganhou a API de leitura `provas/dados_api.py` (`/api/dados/*`).

- **Filtros (lateral, guardados na URL):** banca, anos (vários), prova (busca por nome, órgão ou cargo, mostrando o
  quanto de cada prova já tem artigo), cargo dentro da prova, lei e disciplina. "Incluir sugestões" soma o que ainda é
  `revisar`. Sem essa opção, só conta o que é `ok`.
- **Números do recorte:** questões, jurídicas, com lei, com artigo e artigos diferentes.
- **Abas:**
  - **artigos mais cobrados:** com o nome do artigo (rubrica), o nº de provas, os anos e a parte de sugestões;
  - **leis:** inclui as questões sem artigo;
  - **disciplinas:** um clique filtra pela disciplina;
  - **questões:** todas as do recorte, paginadas.
- **Detalhe de artigo ou lei:** o texto do artigo (com o link do Planalto e do mapa da lei), as questões por ano e
  as questões do recorte. Cada questão abre numa janela com o enunciado, o gabarito marcado, os artigos ligados (com a
  fonte e se é confiável) e as citações que são só contexto. De lá, "Revisar" abre a página de revisão.
- **Comando:** `python -m provas app` serve a API e o app compilado (`web/dist`) na porta 8765. Para desenvolver,
  `npm run dev` (porta 5173) repassa as rotas para o servidor Python.
- **Desempenho (banco com 69 mil questões):** lista de provas 0,4 s, artigos 1 s, resumo 2 s. A cobertura de cada
  prova é contada direto nas tabelas, porque pelas views levava 5 s.
- **Testes:** `tests/test_dados_api.py`, com um banco pequeno, verifica o recorte por prova, a busca pelo cargo,
  as questões de um artigo e a evolução por ano.

## 29. Tirar do mapa as disciplinas que não são de lei (2026-11-13)

Na aba **Disciplinas** do app, cada disciplina mostra quanto dela é de legislação: questões jurídicas ("sim") ou com lei/artigo `ok`. O botão **Remover** tira a disciplina inteira do mapa (`provas/exclusoes.py`).

- **Nada é apagado.** As questões vão para `questao_removida` com o motivo "disciplina: <nome>", o mesmo mecanismo do visualizador. Elas somem do mapa, do app, da revisão e do `exportar`. **Restaurar** devolve só essas; uma remoção manual feita antes continua.
- **A exclusão vale para o futuro.** Ela fica em `disciplina_excluida` e é reaplicada no fim de `inferir-artigos` e de cada coleta. As questões novas da disciplina também saem.
- **Proteção (ligada por padrão):** a questão de legislação da disciplina fica. Isso foi medido no banco: as 162 questões "com lei" de Raciocínio Lógico são quase todas de lei mal classificadas ("De acordo com a Lei 14.133…", "À luz da Constituição…"). A classificação de disciplina erra, e sem a proteção elas se perderiam. A confirmação mostra quantas saem e quantas ficam, e dá para desligar a proteção.
- **Exemplo (cópia do banco):** remover Medicina tira 4.160 questões e mantém 153 de legislação (Lei do SUS etc.). O total cai de 69.239 para 65.079.
- **API:** `GET /api/dados/previa_exclusao?disciplina=`, `POST /api/dados/disciplina {nome, acao: excluir|restaurar, proteger}`. Testes em `tests/test_exclusoes.py`.

## 30. Leitura de PDF mais fiel, sem LLM (2026-12-12)

Medido contra os 849 cadernos FGV (≤120 páginas) e as provas da OAB já baixadas: nenhum caderno piorou; 11 FGV e 4 OAB melhoraram.

| Defeito | Causa | Correção |
|---|---|---|
| Caderno só com específicas (começa na questão 41) lia 0 questões | o leitor exigia a sequência começando em 1 | `_inicios_das_questoes`: tenta outros números iniciais, vale a maior sequência (≥3). O número **impresso** é preservado (casa com o gabarito) |
| "Questão 17 – texto" e "40 A Norma…" na mesma linha | o número não ficava sozinho | `_desgrudar_numeros`: separa o número só quando é o próximo da sequência e alternativas vêm depois |
| Questão 11 antes da 9 / questão perdida | bloco com geometria absurda (matriz do PDF) e número de questão em coluna errada | `_blocos_da_pagina` recalcula o bbox pelas linhas normais; número que precede enunciado de largura total fica na coluna 0 |
| OAB 2010.2 lia 5 de 100 | o código da questão ("A00130") era cortado como cabeçalho, junto com o número | assinatura de cabeçalho precisa de ≥3 letras |
| Fórmulas viravam "( , ) = 1 − −" | fonte sem mapa para Unicode: o byte de controle era apagado em `limpar` sem aviso | `glifos_perdidos` conta antes de limpar; a questão vai para `revisar` com motivo `simbolos` |
| `θ`, `≤`, `±`, `Ω`, `µ` apareciam como U+F0xx | fonte Symbol/Wingdings | `core/simbolos.py` traduz (tabela padrão da Symbol); o que sobra sem tradução também marca `simbolos`. `Banco.decodificar_simbolos()` corrige as já gravadas (177 questões) |
| Página inteira ilegível (OAB `13415`: 56 de 80) | fonte sem mapa: nenhuma lib de PDF recupera as letras | `core/ocr.py`: só essa página vai para o Tesseract (idioma `por`; o RapidOCR perde espaços e acentos). Detector por densidade de palavras + proporção alfanumérica (0 falsos positivos em 2.787 páginas, incluindo gabaritos e folhas de rascunho). Sem Tesseract, nada muda |

Fica por fazer: recorte visual das questões com fórmula/figura (Cebraspe não extrai figuras), lacunas de numeração e nota de confiança por questão.

## 31. Mesa de conferência: novo front end e API `/api/conf/*` (2026-12-12)

O front (`web/`) foi refeito como ferramenta de verificação, não de exploração. Padrões de página: Painel = dashboard,
Conferir = split pane, Cadernos = lista/índice, Mapa = analítico (a tela anterior, reestilizada). Rotas no hash, o recorte
(filtros e questão aberta) fica no endereço.

- **`provas/conferencia.py`**: `opcoes`, `resumo` (cache 60 s), `cadernos`, `questoes` (uma linha por questão; junções só
  quando algum filtro pede; lista ordenada em cache por 5 min), `questao` (texto, alternativas, imagens, `sinais`
  de problema com nível erro/aviso/info, `edicao` para o editor) e `conferir` (POST). `invalidar()` roda em todo POST.
- **Tabela `conferencia`** (`questao_id`, `estado` ok|erro, `tipo`, `nota`, `conferida_em`) + índices; criada por `garantir`.
  Os tipos de erro: enunciado, alternativas, gabarito, figura, cargo, outro.
- **Fila padrão do Conferir**: leitor = revisar e conferência = pendente. "Está certa" (V) avança; tudo tem desfazer.
- Correção, remoção e restauração reaproveitam `/api/corrigir`, `/api/remover`, `/api/restaurar`.
- A página do PDF vem de `/api/localizar` + `/api/pagina` (retângulo destacado). Revisão de artigos e mapa das leis
  viraram telas do app na versão 2.0 (seção 36).
- Testes: `tests/test_conferencia.py`.

Conferência humana na exportação (2026-12-13): `exportar` inclui as questões que você marcou como certas (mesmo com
`qa_status = revisar` ou caderno com alerta) e deixa de fora as marcadas com erro, a não ser com `--incluir-revisar`.
Cada registro ganhou o campo `conferida` (ok | erro | null). O `qa_status` automático não é alterado. O mapa de artigos (views `v_mapa_*`,
`dados_api`, `lei_mapa`, `revisao`) trata questão com erro marcado como removida: ela sai das contagens até ser conferida como certa.
As views foram recriadas no banco real; a tabela `conferencia` agora é criada junto com `questao_removida`.

### Remoção em massa por filtro (Conferir)

O Conferir tem o filtro **Disciplina** (a classificada em `questao.disciplina_id`; "Sem disciplina" pega as 10 mil ainda
sem) e, com algum filtro que restrinja (disciplina, banca, concurso, caderno, motivo, busca...), o botão **Remover as N**.
`POST /api/conf/remover_filtro {filtros, esperadas, motivo, restaurar}` grava em `questao_removida` todas as questões que o
filtro mostra (nada é apagado). `esperadas` é a contagem que o usuário viu: se mudou, responde 409 e não remove. Sem filtro
que restrinja responde 422 (não remove o banco inteiro). O aviso traz "Desfazer", e `Mais filtros › Removidas › Só as
removidas` com o botão **Restaurar as N** devolve depois. Remover sai da lista, do mapa e da exportação, também as que
estavam conferidas como certas.

### Conferir: PDF fixo ao lado, gabarito e zoom

Em telas largas o detalhe tem duas colunas independentes: o texto lido (rola; com zoom de 80% a 240%, teclas `+`, `-`, `0`,
lembrado em localStorage) e o painel do PDF (fica parado; rola só por dentro). O painel alterna **Prova** (imagem da página
com a questão destacada, também com zoom) e **Gabarito** (tecla `T`): o PDF do gabarito do caderno num `<iframe>` já na
página da seção usada (`/api/pdf?cad=..&tipo=gabarito`, `/api/localizar?cad=..&n=..&tipo=gabarito`, ver
`pagina.pagina_do_gabarito`). Abaixo de 1280 px a divisão vira abas (Como foi lido / PDF).

## 32. Coleta desde 2019, áreas de interesse e mais bancas (2026-12-22)

**Período.** `buscar <banca> --ano 2019-` e o `autopilot` coletam de 2019 até o ano atual; o período é aberto no fim.

**Áreas de interesse** (`provas/areas.py`, comando `areas`, aba Disciplinas do Mapa). O padrão mantém todo o Direito e a
legislação. Questão fora das áreas é guardada, não apagada: sai do mapa, da exportação e das telas, e volta se a área voltar.
A escolha vale para as próximas coletas.

**Provas em sites oficiais** (`bancas/oficiais.py` + `bancas/catalogo.json`). Vunesp, AOCP, Fundatec e FCC não permitem coleta
automática no site delas. O tribunal, MP ou Defensoria que contratou a banca publica os mesmos PDFs: o catálogo aponta para
eles (14 concursos, 17 cadernos, 1.540 questões). Prova que o órgão também não libera entra por `importar-pdf`.
Ficaram de fora: TRF4 (robots.txt proíbe) e provas digitalizadas (MPRS 2025, MPMG 2019), em que o OCR troca palavras.

**Leitor genérico** (`core/leitor.py`). Descobre o estilo de numeração, monta colunas pela posição das palavras e só as aceita
com linhas largas dos dois lados: a tabela do gabarito ao lado do texto já fez a alternativa A receber o texto da B. Cada caderno
do catálogo foi comparado com o texto bruto do PDF.

**Cebraspe: provas que eram descartadas.** "PROVA ESCRITA OBJETIVA" (defensor, procurador, juiz) era tratada como discursiva por
causa da palavra "escrita". Agora entra, assim como "PROVAS OBJETIVAS E DISCURSIVA" (Codevasf 2020), sem a capa e sem a parte
discursiva. A mesma correção vale para cadernos antigos: em alguns (HUB 2020, Ministério da Economia 2020) as instruções da capa
tinham virado as questões 1 a 6, e a última trazia o texto da discursiva. Comparação em 48 cadernos (3.448 questões): só
mudaram os defeituosos. **Quem já coletou o Cebraspe precisa rodar `buscar cebraspe --ano 2019- --refazer`**: sem o
`--refazer`, concurso já no banco é pulado. As questões erradas são substituídas, não duplicadas.

## 33. Limpeza: questões sem lei nem artigo (2026-12-23)

Aba **Limpeza** do Mapa (`provas/limpeza.py`, `web/src/Limpeza.tsx`). Lista as questões visíveis sem nenhuma lei, artigo ou
norma citada (nem sugestão), em três grupos da classificação jurídica: não jurídicas, em dúvida e jurídicas sem lei. O último vem
desmarcado: nas provas de juiz e cartório da Vunesp são 508 de 920 questões, quase todas de doutrina ou jurisprudência.

- Remover (marcadas ou todas do filtro) grava em `questao_removida` com motivo próprio; restaurar só mexe nesse motivo.
- "Remover todas" manda a contagem vista na tela; se a lista mudou no meio, o servidor recusa (409).
- "Manter" (`questao_mantida`) tira da lista e protege do filtro de áreas nas próximas coletas.

## 34. Não jurídicas saem sozinhas e o que você removeu não volta (2026-12-23)

**Classificação sem lei citada** (`enrich/texto_juridico.py`, `modelo_juridica.json`). Regressão logística em Python puro sobre
palavras e pares de palavras, treinada com 7.600 questões de 78 concursos cujo assunto já era conhecido. Lê também o comando do
Cebraspe, que fica no texto de apoio. As regras antigas continuam; o modelo as confere. Texto curto demais fica em `revisar`.

Leitura à mão de questões sem lei citada (`avaliacao/juridica.csv`):

| Amostra | "não" | "sim" |
|---|---|---|
| ajuste (150, usada para acertar os limites) | nenhuma jurídica (antes: 4 em 25) | 61 das 71 jurídicas reconhecidas (antes: 34); 1 errada |
| teste (210, concursos fora do treino) | 120 lidas: nenhuma claramente jurídica, 4 a 5 de fronteira | 50 lidas: 48 certas, 1 errada, 1 de fronteira |

Para retreinar: `python -m provas.enrich.texto_juridico BANCO.db ...` (mostra a validação cruzada por concurso).

**Remoção automática** (`limpeza.aplicar`, ligada por padrão, chave na aba Limpeza). Depois de cada coleta, a não jurídica sem lei
nem artigo sai com motivo próprio. "Em dúvida" e "jurídica sem lei" esperam a pessoa. É refeita do zero: se a classificação
muda, a questão volta. Restaurar equivale a manter: não sai de novo. Escolher uma área fora do Direito a protege.

**O que foi removido não volta** (`core/db.py`, `_herdar_decisao`). Reler a mesma prova já mantinha a remoção; o furo era o leitor
melhorado, que muda o texto e dá outro id à questão. Agora a decisão (remover ou manter) passa para a nova leitura: mesma prova
e número com 60% das palavras em comum, ou outro lugar do mesmo concurso com 90%. Limite: não atravessa concursos diferentes.

## 35. Lei encontrada pela comparação com o texto das leis (2026-12-23)

`lei_provavel.py`, regra `comparacao`. A questão que não cita lei é comparada (BM25) com todos os artigos das leis baixadas. Uma
regressão logística junta essa nota com os votos das questões parecidas e a frequência da lei na disciplina.

- Validação cruzada por concurso, em 2.694 questões que citam uma lei só, com a citação apagada: no limiar 0,68, 90% de acerto em
  1.551. As regras anteriores somavam cerca de 660.
- Essa medição é otimista para quem **não** cita lei nenhuma, que é o uso real. Em 70 lidas à mão, no limiar 0,68, só 56 estavam certas
  (80%). Erros típicos: lei previdenciária, do estágio ou da Terra trocada pela CLT ou pela Constituição, porque a lei certa não
  está no banco. Por isso o piso é 0,90, só para questão `sim` e lei com texto baixado. Nele a validação cruzada
  dá 94% em 1.083, e é esse número que o painel mostra.
- Com o piso, outra amostra de 60 (`avaliacao/lei_provavel.csv`): 56 certas (93%; intervalo de 84% a 97%). O resto vira sugestão.
- Banco de teste (13.982 questões, 43 leis): as com lei inferida `ok` no mapa foram de 337 para 676.

O **artigo** exato continua com calibração própria. Procurar em mais leis deu mais sugestões (de 2.335 para 2.706 questões em
`revisar`), mas não mais artigos confirmados (650 antes, 641 depois). O próximo ganho deve vir de mais leis baixadas e de mais
questões com artigo conferido, que ensinam o reordenador.

## 36. Versão 2.0: só sai resposta provada (2026-12-23)

Auditoria de ponta a ponta no banco de teste (13.982 questões, 298 cadernos, 82 concursos), com releitura de todos os PDFs.

### Defeitos de gabarito encontrados e corrigidos

| Defeito | Efeito | Correção |
|---|---|---|
| A OAB anula questões em comunicado à parte, sem refazer o gabarito | 21 anuladas guardadas como válidas, em 10 exames | `Oab.atos_posteriores`: lê os comunicados e converte o número do tipo 1 para o caderno pela tabela oficial |
| Legenda "(*) Questão anulada" | gabarito definitivo do 37º e do 40º exame não era lido | `REGEX_LEGENDA_ANULADA` |
| FGV: definitivo com o cargo escrito de outro jeito | ficava o preliminar mesmo com o definitivo na página | `promover_definitivo`: usa a seção do definitivo que repete ao menos 85% das respostas, com folga sobre a segunda |
| FGV: turno escrito só no alto da página (STN 2024) | 10 cadernos presos em revisão | `_turnos_da_pagina` |
| Filtro "preliminar" do app procurava um valor inexistente | nunca mostrava nada | usa `caderno.gabarito_situacao` |

Na releitura: 17 respostas trocadas pelos recursos, 71 anulações e 450 respostas que faltavam. Nenhum caderno piorou.

`VERSAO_EXTRATOR` (pipeline.py) marca com que versão cada caderno foi lido. O `buscar`/`autopilot` relê sozinho o que veio de
versão anterior, com os PDFs do cache. **Ao corrigir a leitura ou o vínculo do gabarito, aumente essa versão.**

### Selo de confiança (`provas/confianca.py`, comando `confianca`)

Depois de cada coleta, cada resposta é procurada de novo nos PDFs, por um caminho que não usa o leitor principal:

1. **gabarito**: `core/gabarito_posicional.py` lê número e letra pela posição na página;
2. **número**: o número ao lado do enunciado no PDF da prova;
3. **letra**: a letra ao lado do texto da alternativa correta.

| Selo | Significa | Exportada |
|---|---|---|
| `confirmada` | as provas acima batem, gabarito definitivo, nenhum caderno discorda (ou você conferiu) | sim |
| `preliminar` | batem, mas só há gabarito preliminar | só com `--incluir-preliminares` |
| `conferir` | falta uma prova ou algo diverge; o motivo fica gravado | só com `--incluir-revisar` |
| `anulada`, `sem_gabarito` | sem resposta para ensinar | só com `--incluir-revisar` |

Uma divergência no gabarito segura o caderno inteiro. O resultado fica em `caderno_conferencia` e só é refeito quando o caderno
muda. No banco de teste: 11.709 confirmadas (84%), 992 preliminares, 566 a conferir, 372 anuladas, 343 sem gabarito.
Das 566, 371 são do Cebraspe, em que o gabarito vem dentro da prova com justificativas, sem tabela para a segunda leitura.

Limites: o selo prova que guardamos o que a banca publicou, não que a banca acertou. Leitura jurídica à mão de 24 confirmadas:
24 corretas (amostra pequena). Concurso nunca visto pelo código (juiz federal, TRF2 2026): 100 de 100 confirmadas, iguais ao
gabarito publicado pelo próprio tribunal.

A releitura que muda resposta, texto ou gabarito de uma questão apaga o selo dela na mesma gravação (`Banco._derrubar_selos`). Coleta
interrompida antes da etapa dos selos não exporta resposta nova com a prova da antiga; rode `confianca` (ou o `autopilot`) para provar.

### Velocidade

Resultado idêntico linha a linha ao anterior. Banco de teste (13.982 questões), 4 núcleos: disciplina 39,9 s → 10,9 s;
jurídica 40,5 s → 9,3 s; normas 25,3 s → 5,6 s.

- Disciplina, jurídica e normas usam vários núcleos (`core/paralelo.py`); lei provável e questões parecidas não ordenam mais
  listas inteiras para ficar com as 20 primeiras.
- OCR com 1 fio por página: antes o Tesseract disputava o processador consigo mesmo e uma página passava de 6 minutos; agora, 2 s.
- Questões parecidas: empate entre artigos agora se decide sempre igual (antes mudava de uma execução para outra).

### Bancas avaliadas

- **IBFC**: o caderno é público, mas o gabarito pós-recurso exige login. Sem gabarito público não há prova: ficou de fora.
- **TRF2, TRF3, TRF5 (juiz federal)**: aplicadas pela FGV, já cobertas pelo coletor dela.
- **MPMG LVII (2019) e MPRS 51º (2025)**: PDFs digitalizados; o OCR leu 11 de 80 e 11 de 100, e o selo recusou todas. Ficaram fora.
- Vunesp, AOCP, Fundatec e FCC seguem bloqueando coleta no site próprio: entram pelo site do órgão (`catalogo.json`) ou `importar-pdf`.

### Limpeza da arquitetura

- `scrape_fgv_questoes.py` e `scrape_oab.py` viraram `core/extrator_fgv.py` e `core/extrator_oab.py`, só com o que é usado.
- Saíram `gerar_visualizador.py` e `visualizar` (substituídos pelo app) e `legado.py` e `importar-legado` (migração já feita).
- Ficam `visualizador-oab.html` e `oab_dados/todas_questoes.json`: são a página publicada no GitHub Pages.

### Usabilidade do app (2026-12-23)

- **Conferir**: em 1280×800 o texto da questão começava a 619 px do alto; agora a 404. Filtros em uma linha, cabeçalho e barra do
  PDF compactos, menu só com ícones até 1440 px nessa tela. No celular, setas de anterior e próxima.
- **Painel**: "Exportar questões" (`/api/exportar`, grava em `data/exportacoes/`) e "Buscar provas novas" (`provas/tarefa.py`: roda o
  `autopilot` em outro processo, um por vez, com etapa, registro e botão de interromper).
- **Cadernos** no celular: cartões no lugar da tabela que rolava de lado.
- **Revisão de artigos e Mapa das leis** agora são telas do app (`Revisao.tsx`, `Leis.tsx`, `imagemMapa.ts`), com as mesmas funções. As
  páginas Python saíram; `/revisao.html?id=` e `/lei.html?norma=` redirecionam para a tela. `revisar` e `lei` abrem o app já nela e
  precisam dele compilado; o terminal avisa quando `web/src` é mais novo que `web/dist`.
- **Fila aleatória**: a posição de cada questão vem de um hash da semente com o id. Antes a lista era embaralhada, e ao sair uma revisada
  a ordem mudava inteira, então "carregar mais" podia pular ou repetir questões.
- Só conta como amostra de medição a questão aberta pela fila aleatória, não a aberta por um link.

### Cadernos do Cebraspe com justificativas (2026-12-23)

A SEPLAD-DF 2022 e a PC-PE 2023 saíram num PDF só: prova, gabarito preliminar e a justificativa da banca depois de cada questão.

| Defeito | Efeito | Correção |
|---|---|---|
| "JUSTIFICATIVAS" sem as barras `\|\|` não era reconhecido | o texto da banca entrava na última alternativa das 273 questões lidas | `REGEX_JUSTIFICATIVAS_ME`; `*/` marca onde a justificativa acaba |
| Sem ler a justificativa, letras soltas da prova viravam "gabarito" | respostas erradas nas duas provas (o selo `conferir` impediu a exportação) | `resposta_das_justificativas`: só responde com veredito em todas as alternativas e uma única certa |
| Definitivo em um arquivo por parte (P1, P2) e a prova num só | ficava o preliminar | `_definitivos_por_partes`: mesmo cargo e cada parte com exatamente um gabarito |
| "Questão 344" no lugar de 34 | a prova parava na 33 | `_sem_erro_de_digitacao` |
| Texto-base de português ou inglês herdado pelas questões de Direito | apoio sem relação com a questão (todos os cadernos A–E do Cebraspe) | `_usa_o_texto_base`: solta só o texto com código que a questão não cita |
| `limpar_orfas` não gravava | a limpeza do último concurso da coleta se perdia | grava na hora |

Trava: gabarito que concorda com menos de 80% das justificativas impressas na própria prova é recusado.

Medido com os PDFs em cache: SEPLAD-DF de 0 para 236 confirmadas (280 questões, 33 anuladas, 11 a conferir); PC-PE de 0 para 199 (220
questões, 15 anuladas, 6 a conferir). Das 247 respostas da SEPLAD que dá para comparar, a justificativa e o definitivo coincidem em
241; nas outras 6 vale o definitivo. Nos demais 16 concursos do Cebraspe em cache, só o texto-base mudou. `VERSAO_EXTRATOR` = `v3`.

### Provas que só existem no arquivo da web (2026-12-24)

A FGV tirou do ar provas antigas (`netstorage.fgv.br`); o coletor busca a cópia no web.archive.org.

- O arquivo da web devolve o endereço em `http://`, e a porta 80 não respondia: agora é sempre `https://` (`HOSTS_HTTPS`).
- Fora do ar, custava minutos por prova (60 s × 3). Agora espera 20 s para conectar e, depois da primeira falha, fica 10 minutos sem
  procurá-lo (`PAUSA_ARQUIVO`). "Não respondeu" (`ArquivoForaDoAr`) deixou de ser confundido com "não tem cópia".
- **Cargo que falhava era esquecido**: bastava outro cargo do concurso dar certo para ele contar como completo. `coleta_cargo` guarda como
  terminou cada tentativa e `busca.faltam_cargos` volta ao concurso quando a falha foi temporária, ou quando a prova publicada não está no
  banco e nunca foi anotada (coletas de versões anteriores). Falha definitiva (404 sem cópia) só com `--refazer`.

### Coleta em paralelo (2026-12-24)

Com 271 concursos só da FGV, o `autopilot` passava de 5 horas: um pedido por vez, 1,5 s de pausa fixa e um núcleo só.

- **Uma linha grava, o resto adianta** (`provas/adiantar.py`): páginas e PDFs em threads (até 4 por site), leitura dos PDFs em processos
  (núcleos menos um, no máximo 8). O banco recebe os cadernos na mesma ordem da fila, então o resultado é o mesmo. Conferido contra a versão
  anterior: 9 concursos, 110 cadernos, 4 bancas, todas as tabelas e imagens idênticas.
- **Ritmo por site** (`Cliente._vez`): os pedidos a um site saem com 0,5 s de intervalo (`--delay`), seja qual for o número de conexões. Se
  ele recusar (429/503) ou não responder, o intervalo dobra (até 8x) e volta ao normal com as respostas boas. Erro de uma página (404, 500)
  não conta: a Cebraspe tem 492 páginas, algumas sempre em erro 500, e contá-las deixou o autopilot horas parado na abertura. Seis pedidos
  seguidos sem resposta: o site caiu, e fica 5 minutos sem ser procurado. Espera longa mostra o andamento a cada 15 s. O arquivo da web tem fila própria: uma conexão, 4 s.
- **Falha guardada**: um PDF que não veio é pedido uma vez por concurso, não uma vez por cargo.
- **Contas**: alternativas idênticas não passam pela comparação letra a letra; o BM25 por lei só visita artigos que têm a palavra; lei
  provável e questões parecidas usam até 4 processos (`provas/paralelo.py`) a partir de 3.000 questões.
- Opções: `--conexoes`, `--delay`, `--processos` (0 = sem processos extras, para computador com pouca memória).

## 37. Uma rodada completa em produção: velocidade, leis e questões com figura (2026-12-25)

Medido no registro de uma execução com 738 concursos.

**Não refazer o que não mudou** (`busca.py`, tabela `coleta_vista`). Concurso com preliminar ou caderno com defeito era relido inteiro a
cada execução (789 cadernos). Agora cada página tem uma assinatura (documentos publicados + versão do leitor):
- completo: a página só é reaberta depois de 7 dias; só provas de outros anos: 30 dias;
- parado: ver a seção 43
- esperando (falta o definitivo, ou o PDF não dá para ler): a página é aberta sempre, e os cadernos só são relidos se ela mudou, se
  `VERSAO_LEITURA` subiu ou se um download falhou por rede.

`VERSAO_LEITURA` relê só os cadernos com problema; `VERSAO_EXTRATOR` relê todos.

**Gabarito do cargo errado.**
- `fgv.contradiz`: se a seção e o caderno dizem funções diferentes (Técnico x Analista) ou o caderno tem uma especialidade que a seção
  nega, o gabarito é recusado. O final igual do nome ("Sem Especialidade") dava nota 0,95 ao Técnico no caderno do Analista (TJ-RJ).
- A conferência passou a ser a etapa 2 do autopilot e recoleta sozinha o que estiver errado, repetindo até os avisos sumirem.
- Resposta guardada que nenhum caderno sustenta mais é trocada (`db._apoiada`). Antes, ela ficava e contradizia os cargos certos.

**Capa de 2026 da FGV.** "1", "2" e "5" sozinhos numa linha da capa viravam questões; `_sem_os_numeros_da_capa` os ignora.

**Leis** (`enrich/leis.py`).
- `_confere` exige número **e ano**: LC 70/2025 (estadual) recebia o texto da LC federal 70/1991. `plausivel` nem procura o que a
  numeração federal desmente. Texto errado já guardado sai do banco.
- Site fora do ar (`ForaDoAr`) não vira "lei inexistente". O que não existe no Planalto só é procurado de novo depois de 30 dias.
- Texto igual ao já dividido não é dividido outra vez; páginas em cache renovam depois de 90 dias, 40 por coleta.

**Imagem ou fórmula** (`figuras.py`, motivo "automática: imagem ou fórmula"). Questão com figura ou fórmula sai sozinha, com a mesma chave
das não jurídicas, e pode ser restaurada na aba Limpeza. Ficam: a que cita uma lei e a jurídica com um símbolo solto. O logotipo repetido
em 3 ou mais páginas do caderno não é figura da questão (`tirar_logotipos`).

## 38. Repetir sem mudar, gabarito pelo código do arquivo e contas em bloco (2026-12-25)

**Sem novidade, nada muda** (`rodada.py`). No fim de uma execução completa fica guardada a impressão digital do banco e do programa. Se a
próxima coleta não trouxer nada, as etapas de conferir, classificar e inferir são puladas. Ela não depende da ordem das linhas nem das datas
de gravação; revisão sua, área de interesse, lei baixada ou versão nova do programa mudam a impressão e refazem as contas. Para o resultado
não depender da execução anterior, os empates são decididos por chave fixa e a mistura final aprende só com as transcrições da própria
execução. Medido com 3 execuções seguidas (OAB e AOCP): 3 min, 7 s e 7 s, conteúdo idêntico.

**Contas em bloco** (`enrich/vetores.py`, numpy). Lei provável, artigo pelo texto e questões parecidas somavam as notas palavra a palavra em
Python. Agora cada palavra é um bloco de números, com o mesmo resultado (`tests/test_vetores.py`). A inferência roda uma vez por execução, não
duas. Cada etapa do autopilot imprime quanto levou.

Num banco de 154 mil questões, essas etapas foram de 1.362 s para 239 s, na mesma máquina.

**Leitura dos PDFs da Cebraspe.** `get_text("dict")` extrai cada imagem da página por padrão. Sem elas o texto é o mesmo e a leitura de 80
provas caiu de 72 s para 9 s (as 80 idênticas).

**De quem é o gabarito (Cebraspe).** O nome do arquivo traz o código que a banca imprime na prova (`561_RM_004`). `_conferir_pelo_codigo`
nunca usa o gabarito com o código de outra prova. No site havia 7 trocas em cerca de 560 pares (DEPEN 2020, HUB 2021, FUB 2022, COREN-SE,
MCOM, Barra dos Coqueiros), parte delas sem alerta nenhum. `gabarito_trocado` recoleta os concursos já gravados com a troca. O gabarito
único de básicos vale para todas as provas (`_parte_comum`); quando a página não diz de quem é cada parte, a questão fica sem gabarito.
Tabela de língua estrangeira antes da principal (INPI 2023): vale a maior sequência.

Prova "com justificativas" sem gabarito na página (PG-DF 2019) usa a resposta impressa nela, como preliminar.

**Gabarito com os tipos lado a lado (FGV, PBH 2023).** `_tipos_lado_a_lado` separa "1 D 1 A 1 B 1 D" em uma tabela por tipo e segue na página
seguinte.

**Segunda leitura do gabarito** (`core/gabarito_posicional.py`). Passou a ler a resposta impressa junto da questão: "N B0702934 - CORRETO |",
"JUSTIFICATIVAS ||A|| - Correta", "JUSTIFICATIVA - Certo". Só relê os cadernos em que algo ficou sem prova (`confianca.VERSAO_LEITURA`).

**Alternativa perdida.** "A) I, apenas." sem o "(" entrava no enunciado e as letras seguintes andavam uma casa. O leitor repõe o parêntese
quando a letra é a que falta, e questão com menos alternativas que o resto do caderno vai para revisão.

**O que relê um concurso já completo** (`busca._leitura_suspeita`): caderno sem nenhuma resposta provada e alternativa sumida.

**Nome da norma** (`enrich/normas.py`). "Lei 101/2000" é a LC 101; "Decreto 3.365/1941" é o Decreto-Lei; tribunal, assembleia e município
citados por sigla ou por extenso são a mesma norma; estado fictício ("Alfa") não vira lei real.

**O que não foi automatizado.** Remover por vocabulário (Excel, triângulo, tabela-verdade) as questões em que o classificador ficou em dúvida:
o teste pegou 115 de 6.234, e entre elas havia questões de previdência e de ato administrativo. Sem 100% de certeza, continuam esperando você.

## 39. Gabarito do outro turno e outros defeitos vistos na 1ª rodada completa (2026-12-25)

**Manhã com respostas da tarde** (`bancas/fgv.outro_turno`). Na Câmara dos Deputados 2023 o mesmo cargo fez prova nos dois turnos, os dois
PDFs de gabarito têm o mesmo título de seção e o turno só aparece no nome do arquivo ("...-edital-4-tarde.pdf"). Cadernos da manhã ficaram com
as respostas da tarde e vínculo "alta". Agora o PDF do turno contrário ao da capa é recusado. `conferir` usa a mesma regra, então o autopilot
acha e recoleta sozinho o que já estava gravado assim.

**Rede geral** (`pipeline._rival`). Se dois PDFs servem igualmente ao cargo (mesma situação, confiança e nota) e discordam em mais de 30% das
respostas, o caderno vai para revisão em vez de passar por bom, a não ser que respostas já conhecidas confirmem o escolhido.

**Menores.** "de 3ª Classe" no título é degrau da carreira, não outra especialidade (Perito Legista, PC-RJ 2021). Cargo de nome cortado ganha
um código na pasta do caderno: vários dividiam a mesma pasta de figuras. O erro do PyMuPDF volta do processo auxiliar com o motivo. A marca de
"letras perdidas" vale para o texto guardado, e `Banco.marcar_defeitos_soltos` marca o que tinha entrado sem ela.

**Título que casa pela metade.** Com nota abaixo de 0,60, uma especialidade alheia no título já derruba a seção: a Área XIII da tarde ficava com
o gabarito de "Informática Legislativa" porque um "c" minúsculo fazia a seção certa se perder (agora lida).

**Medido.** Banco da Câmara 2023 feito com o código anterior e consertado pelo autopilot novo: cadernos em revisão 23 -> 3 (de 68), questões em
revisão 84 -> 16, cadernos que concordam entre si 13 -> 34 (de 35). Em 272 pares caderno x gabarito de 22 concursos da FGV, a regra nova só
mudou 2, os dois vínculos errados da EBSERH 2024.

**Só o começo do título** (`fgv.especialidade_alheia`, `pipeline._discordam`). O médico de Emergência da Câmara (tarde) ficava com o gabarito da
"Técnica Legislativa": "Analista Legislativo" casava com uma linha da capa (nota 0,9, "alta") e vencia a seção certa (nota 1,0, "média"). Agora
o que vem depois do travessão precisa aparecer na página, no arquivo ou na capa, e nota menor só vence quando as respostas são as mesmas.
Em 520 pares caderno x gabarito de 58 concursos da FGV só um mudou, para melhor (SEADAP 2022: Bioquímico tinha o gabarito de Agrimensura).

## 40. Etapa de lei e artigo mais leve e artigo com mais certeza (2026-12-25)

**Memória** (`enrich/vetores.py`). Com 640 leis, o índice de trincas (dicionários de conjuntos de textos) ia copiado para cada processo auxiliar.
Agora são blocos de números (`Trechos`, `Vocabulario`), os vetores dos exemplos também (`Vetores`), e o texto de cada questão viaja com ela em
vez de ir inteiro para todos. O índice das leis é montado uma vez por rodada (`Indice.usar`), e a calibração da lei provável procura as vizinhas
uma vez só. **Medido** num banco artificial de 154 mil questões e 215 leis (176 mil dispositivos), 4 núcleos: 245 s -> 145 s e pico de memória
5,9 GB -> 2,4 GB, com as 8 tabelas de resultado idênticas linha a linha (medido antes da mudança de confiança abaixo). A etapa agora imprime o
tempo de cada parte.

**Confiança pela disputa** (`reranker.confianca`). A nota do 1º colocado não dizia se o 2º estava colado nele. Uma segunda regressão junta a
probabilidade do 1º, a folga sobre o 2º, a parte dele no total e quantas leis a questão cita. Em 182 questões que citam o artigo cobrado (citação
apagada, média de 12 divisões): questões que passam com 90% de acerto 30% -> 55%; com 95%, 23% -> 39%; deixando concursos inteiros de fora, 27% ->
53% e 22% -> 38%. Por isso a exigência do `ok` subiu de 90% (Wilson 0,87) para **95% (Wilson 0,90)**. No banco de 14 mil questões, as com artigo
`ok` foram de 642 para 1.256. Leitura de 60 sorteadas entre as que passavam ainda com a meta de 90%, 30 delas sem lei citada: 58 certas.
Erros: uma questão sobre Kant que só menciona o art. 1º da CF, e a alíquota da CBS (art. 195) atribuída ao art. 156-A.

**Releitura inútil** (`vinculo.recoletar`). Depois de trocar um gabarito, o concurso é relido até os avisos saírem. Uma divergência que é da
própria prova nunca sai: a Câmara 2023 era lida 3 vezes. Agora para quando a leitura não mudou nenhuma resposta.

**Página-índice do Planalto** (`leis._links_da_norma`). Algumas leis (10.639/2003, 10.778/2003) respondem com uma página que só tem o link para o
texto. O link com o número da lei, no mesmo site, passa a ser seguido (no máximo 6 por norma). Testado só com páginas simuladas.

## 41. Diagnóstico de cada rodada (2026-12-25)

O log dizia quanto faltava, não onde nem por quê. `diagnostico.py` (comando `diagnostico`, e no fim do `autopilot`) grava `diagnostico.txt`:
comparação com a rodada anterior (`rodada_historico`), tempo de cada parte, cadernos com falha e em revisão por causa, respostas sem selo por
motivo e concurso, o motivo de cada questão de Direito estar sem artigo, disciplinas e leis com mais falta, acerto medido de cada método e os
erros do reordenador na validação cruzada (`reranker._erros`), com exemplos. Só lê o banco: gerar não faz a rodada seguinte refazer as contas.

## 42. O que o primeiro diagnóstico mostrou, e o CNU 2024 (2026-12-26)

**Provas da FGV lidas pela metade.** Três causas: o número que abre a coluna, colado no cabeçalho, era cortado junto (PM-CE 2021: 4 de 80
questões; SEFAZ-ES: 3 de 60; oficiais da PM-RJ 2021: 3 de 70); o código interno impresso no lugar do número ("NMCB109-00_08": ALEP 2024, CM
Fortaleza, CBMERJ 2023) parava a numeração, e agora vale o número que falta quando a conta fecha; e "Questão 28 –" com o texto na linha de
baixo (IBGE 2021). Em 412 cadernos de tipo 1 só cinco mudaram, todos para melhor (26.979 -> 27.258 questões).

**AGSUS (Cebraspe).** O único arquivo é a prova com a resposta impressa em cada item, em dois formatos. No de 2026 o leitor guardava
"CORRETO | texto do item": o enunciado entregava a resposta. Quem tem esses cadernos no banco os relê sozinho (`busca._resposta_no_enunciado`).
Conferidos 49 arquivos, 20 itens em cada; nos outros 83 arquivos da Cebraspe comparados, nada mudou.

**Gabarito por sexo** (`fgv._sem_sexo_no_titulo`). "Soldado - Masculino" era recusado porque a capa não fala em sexo, e a PM-RJ 2024 era
relida em toda rodada. Vale quando as respostas são as mesmas e nem a capa nem a página citam o sexo.

**O que não é prova objetiva** (`pipeline.outro_documento`). Lista de resultados e caderno só discursivo não viram caderno vazio.

**Trabalho repetido.** Arquivo da web que não respondeu espera 24 h; página antiga da Cebraspe com erro 500 sai dos erros e volta a ser olhada em
30 dias; o aviso "nenhum caderno coletado" não aparece quando não havia nada novo. `VERSAO_LEITURA` 3 faz os cadernos com defeito serem relidos
uma vez.

**Leis de 2003.** A página-índice do Planalto guardada por versão antiga ficava no lugar do texto. Agora é trocada (10.639, 10.711, 10.778, 10.792).

**CNU 2024 (Cesgranrio)** no catálogo de sites oficiais: 10 cadernos do gabarito 1, 430 questões. O leitor genérico passou a ler página meio
larga meio em colunas, alternativas lado a lado e palavra partida por hífen invisível. A segunda leitura (`gabarito_posicional`) aprendeu
o gabarito por eixo: 420 respostas confirmadas, 8 anuladas, 2 a conferir. Noutros 298 cadernos, nenhum selo mudou.

**Outras bancas grandes: o que cada site respondeu em 26/12/2026.** Nenhuma barreira é contornada; essas provas entram por `importar-pdf`.

| banca | situação |
|---|---|
| FCC | robots.txt proíbe coleta |
| Vunesp, AOCP, Fundatec | não permitem coleta automática no site; o que há delas no catálogo vem de site de órgão |
| IBFC | caderno público, gabarito pós-recurso só com login; o TJMG publica os dois (2022, no catálogo) |
| Avalia | caderno na área do candidato, com inscrição e senha |
| Selecon (e quem publica no selecao.net.br) | robots.txt do servidor dos arquivos proíbe tudo |
| Cesgranrio, Consulplan, Quadrix, IDECAN | o site recusa acesso automático (403); da Cesgranrio há o CNU 2024, publicado pelo governo, e da Consulplan os cartórios do Acre, publicados no CNJ |
| IADES | robots.txt proíbe os robôs de IA, então não foi testado daqui |
| Fundep | página de concursos realizados fora do ar; os arquivos novos estão no selecao.net.br, que proíbe tudo |
| IBADE | site aberto, mas só 4 dos 96 concursos têm o caderno publicado: não compensa um leitor próprio |
| Fepese | não respondeu |

TRF3, TRF5 e TRT1 também recusam acesso automático.

## 43. Coleta mais rápida, leituras velhas e gabaritos que faltavam (2026-12-26)

**Velocidade.** O diagnóstico mostrou 4.251 s de coleta em 88 min de rodada.
- O PDF do gabarito era relido para cada cargo do concurso. Agora o texto e as seções ficam na memória enquanto o arquivo é o mesmo
  (`core/pdf.por_arquivo`, por caminho, tamanho e data). Em sefazam22, `coletar` com os arquivos já baixados caiu de 6,3 s para 2,5 s.
- `parado` (`busca.py`): falta algo, mas a última prova tem mais de um ano e nada falhou por rede. A página espera 7 dias, como a dos completos.
- A segunda passada de um concurso com gabarito trocado só acontece se, depois da primeira, ainda há divergência.
- `questao_alias` ganhou índice por questão: apagar questão órfã varria a tabela inteira.
- O relatório e o `diagnostico.txt` listam os concursos mais demorados.

**Leituras velhas** (`db.tirar_leituras_velhas`). A coleta lê um tipo de cada prova; os outros tipos deixados por versões antigas nunca eram
corrigidos e contradiziam a leitura nova. Sai o caderno antigo quando há outro da mesma prova (metade ou mais das questões em comum), inteiro, com
definitivo, lido 6 h ou mais depois, e os dois divergem. O que foi corrigido ou conferido à mão fica. Tipos da mesma coleta que divergem continuam
na revisão. Depois, `curar_gabaritos` libera as questões em que todos os cadernos concordam e troca a resposta guardada que nenhum deles dá mais.

**Gabarito x cargo (FGV, `versao_leitura` 2).** Código colado ao nome do arquivo ("enfermagemnm205"), jornada (30 h x 40 h), títulos que só
diferem numa palavra (TJ-RN 2023), especialidades listadas na capa (HUEM 2025) e "5 questões discursivas" tomado pelo total (TCE-PA 2024). Em 960
pares prova x gabarito, 950 ficaram iguais, 10 ganharam respostas e nenhum perdeu.

**Gabarito comum por nível (Cebraspe, `versao_leitura` 1).** DEPEN 2020: 8 cadernos tinham só as respostas dos específicos. A regra
(`_parte_por_nivel`) só vale quando a função do cargo separa os níveis sem dúvida.

**Sem solução nos arquivos publicados:** ApexBrasil 2021 (gabarito é imagem) e DPE-RS 2021 (a página não tem o gabarito em texto).

**Definitivo pelo nome do arquivo (Cebraspe).** Em 59 cadernos (TC-DF, PC-DF, CAESB 2024 e um da POLITEC-RO) o definitivo saiu com outro título e a
prova ficava com o preliminar. `_definitivo_pelo_arquivo` liga pelo código do arquivo, quando é único dos dois lados. Comparados 347 concursos, só
esses e o DEPEN mudaram.

**Bancas novas por sites oficiais dos órgãos** (o site da banca não é acessado):
- **IBFC**, TJMG servidores 2022: 4 cadernos com Direito (01, 02, 03 e 14), gabarito pós-recurso e as anulações de 12/06/2023 (`anuladas`). As
  "Noções de Direito" dos outros analistas são as mesmas do 03.
- **Consulplan**, cartórios do Acre 2023 (página do CNJ): só há gabarito preliminar e a lista de recursos. As questões com recurso aceito (6, 60 e 63
  do provimento) ou prejudicado (69 da remoção) ficam sem letra (`sem_resposta`); as demais, com selo de preliminar. As respostas dos quatro
  tipos foram comparadas pelo texto da alternativa: 598 pares, nenhuma divergência.
- **FAPEC**, Promotor MPMS 2026: 100 questões, 6 anuladas, definitivo.

Ficaram de fora: Promotor MPMS 2024 (o texto do PDF vem cifrado pela fonte), cartórios de MS e MT (sem caderno publicado). MPSC proíbe a coleta dos
documentos, MPSP recusa (403) e MPRO não respondeu.

`leitor.ler_respostas` aceita a seção como texto solto: antes, cada letra virava uma âncora e a leitura caía, calada, na tabela errada.

## 44. Leitura, filtro jurídico e artigo conferidos à mão (2026-12-26)

O banco de teste (28 mil questões) foi lido por amostras. Cada erro com causa geral virou regra; o que nenhuma regra resolve vai para a revisão.

**Leitura (FGV, `versao_leitura` 3).** Número de tabela ("Preto 4 7") ou de fração ("3/2") abria uma questão falsa e estragava as vizinhas.
`_sem_celulas_de_tabela` troca esses inícios quando a sequência não encurta e sobram menos questões vazias. Em 552 cadernos (36.868 questões), 23
foram consertados e os outros ficaram iguais. Dois jogos de alternativas na mesma questão (`misturada`) e a questão logo depois de uma vazia vão para
revisão. `marcar_defeitos_soltos` faz o mesmo com o que já está guardado, e com a justificativa da banca dentro de uma alternativa
(95 em SEPLAD-DF 2022).

**É de Direito? (`juridica.VERSAO` 4).**
- Sigla de outra matéria não é lei: CPC 01 (contabilidade), ECA (enzima), CPM (caminho crítico). Com artigo ao lado, é sempre a lei.
- Norma citada só confirma se a pergunta se apoia nela; senão, `norma_so_mencionada`.
- Regra e texto que se contradizem dão "revisar", nos dois sentidos.
- Amostras lidas à mão: de 170 "sim", 1 errada (defeito de leitura já corrigido) e 10 de fronteira; de 60 "nao", nenhuma errada. Os rótulos estão em
  `avaliacao/juridica.csv`. Os do grupo `novas` serviram para achar as regras, então o acerto neles é otimista; `novas_sim` e `novas_nao` são
  sorteios feitos depois.
- Bibliotecas: modelos do scikit-learn deram AUC de até 0,9907, contra 0,9897 do atual, e cobrem menos com 99% de precisão. Nenhuma foi adotada.

**Artigo.**
- "Referida norma" não aponta mais para a lei que só alterou a outra, nem escolhe quando há no meio um ato que não reconhecemos. Se o comando pergunta
  pela "referida norma" e ela é outra, o artigo citado antes é contexto (`referida_outra`).
- `alinhamento.contestar`: a transcrição perde a confirmação quando a resposta certa aponta outro artigo.
- `mapa.duvidas` (tabela `questao_artigo_duvida`) barra o `ok` de artigo que a lei não tem, que só aparece no texto de apoio, que está numa alternativa
  sem gabarito conhecido, ou que veio de questão parecida enquanto o enunciado cita outra lei.
- Sorteios lidos à mão: citado, 35 sem erro claro (3 discutíveis); questão parecida, 35 com 2 erros e 4 discutíveis (os dois sorteios já com as
  barreiras); transcrição, 35 com 1 erro (30 deles lidos antes das duas últimas barreiras, que não mexem nessa fonte). As amostras são pequenas:
  servem para achar defeitos, não para prometer uma taxa.

**Diagnóstico.** `diagnostico.txt` ganhou: vigias da extração (o certo é zero), como o filtro decidiu e as decisões mais fracas, comparação com as
questões lidas à mão, de onde veio cada artigo confirmado e o que foi barrado, e uma amostra sorteada a cada rodada para leitura.

## 45. Segunda conferência à mão, com o diagnóstico da rodada de 232 mil questões (2026-12-26)

Do sorteio que o diagnóstico traz foram lidas 41 questões: 16 decisões do filtro, sem erro, e 25 artigos, com 2 errados. Os dois viraram regra, e a
procura por casos parecidos no banco de teste (28 mil questões) achou o resto.

**Texto das leis (`leis.VERSAO` 3; as páginas guardadas são divididas de novo, sem baixar).** O artigo com rótulo fora do padrão sumia e o texto dele
ia para o anterior: "Art. . 195 -" (CLT), "Artigo 69." (Lei 4.320), "Ar. 337." (Código Eleitoral), "Art. 5 7.", "Arts. 52 a 58. (Revogados...)". A tabela
do anexo do Decreto 10.540 ("Art. 1º, § 1º Adesão...") era tomada pela lei recomeçando. Em 137 leis, 12 ganharam artigos e nenhuma perdeu. O diagnóstico
passou a listar as leis com número de artigo faltando.

**Leitura (Cebraspe).** O comentário da banca fechado por `<FimJust>` virava texto de apoio, e "...tema.JUSTIFICATIVA - Certo." ficava no enunciado e
entregava a resposta. O leitor separa os dois; `Banco.tirar_comentarios_da_banca` conserta o que já está guardado sem mudar o id da questão.

**É de Direito? (`juridica.VERSAO` 5).** Cerca de 300 questões em "revisar" foram lidas à mão. Com 35% ou menos, a regra e o texto já concordam que não é
Direito (70 lidas das que saíram, nenhuma de Direito); texto curto e disciplina só sugerida têm corte próprio, mais exigente. "Revisar" caiu 25% (4.757
para 3.582). Os rótulos à mão continuam com 1 erro em "nao" (345 certos) e 5 em "sim" (452 certos). Lei citada com "quando pertinente" não conta.

**Artigo.**
- `alinhamento.so_itens_certos`: em "I e III, apenas" ou "V - F - V", os itens que o gabarito dá como errados não participam da busca. O item errado
  costuma transcrever outro artigo da mesma lei. Das 16 questões que mudaram de artigo, 15 passaram para o do item certo e 1 piorou. O reordenador continua
  lendo o enunciado inteiro: sem os itens, confirmava 12% a menos e não errava menos.
- `mapa.duvidas` barra também lei sem dono ("Lei Orgânica do Município Alfa", `lei_sem_dono`) e lei que só aparece numa alternativa errada enquanto as
  questões parecidas apontam outra (`lei_so_na_errada`: 9 erradas ou duvidosas em 18, contra 1 em 31 quando apontam a mesma).

## 46. A régua passou a ser a leitura à mão, e o diagnóstico diz o que mudou (2026-12-27)

O diagnóstico da rodada anterior mostrava números caindo sem dizer por quê. Medidas no banco de teste (28 mil questões): questões com artigo confirmado,
2.402 para 3.103 (765 ganharam, 64 perderam, 9 trocaram). Num sorteio de 55 das que ganharam, feito antes da última regra, 52 ou 53 estavam certas.

**A régua.** `avaliacao/artigos.csv` tem 353 questões que não citam o artigo, lidas uma a uma (linha vazia = nenhum artigo de lei responde). Com 100 ou
mais delas no banco, o limiar do reordenador sai delas. Antes saía das que citam o artigo, que medem mal: em questão de vários itens a citação é a de um
item só, e na que pede a INCORRETA pode ser o artigo errado (`reranker.mede_direito` tira as duas). Parte dos rótulos veio de sorteio entre as
confirmadas, então o acerto conferido (205 de 211 pelo reordenador) é um pouco otimista.

**Artigo.**
- `Indice.melhor_trecho`: cada inciso e parágrafo é comparado sozinho e leva parte da nota do caput. No art. 5º da CF a nota do artigo inteiro se diluía.
- Com isso e as leis corrigidas, a 95% de acerto as confirmáveis entre as lidas à mão passaram de 99 para 180 de 299.
- `lei_provavel.normas_a_tentar`: a lei abaixo do limite (nota >= 0,70) passou a ser procurada. Só vale se um artigo dela tiver certeza >= 0,90; senão, nem
  aparece. Lidas 118: nesse corte, 1 erro em 60; com o artigo entre 0,85 e 0,90, 5 em 38; com a lei abaixo de 0,70, 4 em 20. Os cortes foram escolhidos
  nessa mesma leitura; o diagnóstico sorteia seis por rodada para continuar conferindo.

**Texto das leis (`leis.VERSAO` 4).** O artigo revogado ou com nota no fim engolia o título do seguinte, em 430 lugares: o art. 350 do Código Penal,
revogado, virava "Fuga de pessoa presa", valendo. As páginas guardadas são divididas de novo, sem baixar.

**Leitura.** Saem das alternativas a justificativa da banca e o título da parte seguinte da prova; "ex- marido" volta a ser "ex-marido". Também nas
questões já guardadas: 505 limpas no banco de teste, e as aprovadas foram de 27.686 para 27.946. Alternativa muito maior que as outras (engoliu o texto
seguinte) vai para conferência.

**É de Direito? (`juridica.VERSAO` 6).** Disciplina desconhecida ou texto fraco com menos de 20% e nenhum termo jurídico sai sozinha, se há palavras
bastantes para decidir. À mão: "sim" 452 de 457, "nao" 349 de 350.

**Diagnóstico.** O autopilot fotografa o banco no começo (`rodada_foto`). No fim, o arquivo lista cada tipo de troca de selo, de filtro e de artigo, com o
motivo e exemplos. Traz também acerto por faixa de certeza, as que quase foram confirmadas com o 1º e o 2º da disputa, as de Direito sem lei, e vigias novas.
Exemplos são sorteados. "Caiu, veja O QUE MUDOU" fica para números que podem cair porque a exigência subiu.

**Não feito.** Lei só citada pelo nome antigo (CPC de 1973), textos que o Planalto não tem (códigos de ética, leis estaduais e municipais).

## 47. A questão parecida só confirma com outra etapa junto, e citações que o leitor perdia (2026-12-28)

O diagnóstico do banco real mostrou a "questão parecida já rotulada" com 4 certas em 10 lidas à mão, e 3.450 artigos confirmados por ela, embora a
medição própria dissesse 0,90 a 0,97. A medição é otimista: usa questões que citam ou transcrevem o artigo, e o método serve às que não fazem isso.

**Questão parecida (`vizinhos.VERSAO` 2).** Foram lidas mais de 100 confirmações. Agora (`vizinhos.confere`):
- a parecida sozinha não confirma (a regra `forte` saiu); o BM25 tem de apontar o mesmo artigo;
- sem lei citada, a lei provável tem de ser a mesma, com nota >= 0,50: das 10 erradas desse tipo na primeira leitura, 9 não passavam;
- se o reordenador pôs outro artigo em 1º, vira sugestão;
- parecença mínima de 0,25: entre 0,20 e 0,25 a medição aceitava, mas 7 de 34 lidas estavam erradas.

Os cortes foram escolhidos nessa mesma leitura. No banco de teste, as confirmadas por ela caíram de 101 para 45.

**O que voltou por um caminho mais seguro.**
- `lei_provavel.normas_a_tentar` procura também nas questões em dúvida se são de Direito, com nota da lei >= 0,85 e certeza do artigo >= 0,90 (lidas 51:
  2 erros em 43 nesse corte, 1 em 8 abaixo).
- Defeito corrigido (`alinhamento.VERSAO` 4): com a lei só provável, a questão que TRANSCREVIA o artigo era descartada, porque a transcrição escondia a
  certeza que o reordenador deu ao mesmo artigo.
- Saldo no banco de teste: 3.103 para 3.121 questões com artigo (103 ganharam, 85 perderam, nenhuma trocou). Das que perderam pelo reordenador, a maior
  parte estava em cima do limite, que passou de 0,850 para 0,854.

**Citações (`normas.VERSAO` 3).** O leitor não via "Lei n.o 14.133/2021" e "n.°" (o PDF troca o º), "as Leis nº 8.437/1992 e nº 9.494/1997" (lista), nem o
número depois do nome ("Lei de Custeio da Previdência Social n.º 8.212/1991", "Lei do município de Maringá n.º 8.748/2010"). Em 28 mil questões, 143
citações a mais e nenhuma perdida.

**Conferência final.** `constituicao_ou_lei_local`: o enunciado pergunta pela constituição do estado, lei orgânica ou lei local e o texto parece com o de
uma lei federal. Vira sugestão.

**Leitura.** O título "CONHECIMENTOS SOBRE..." colado na alternativa sai. O que a limpeza não sabe cortar (comentário da banca, título, enunciado que começa
no meio da frase) vai para revisão em vez de ficar aprovado.

**Diagnóstico.** Mostra o que a questão parecida confirmou e o que as outras etapas barraram, com exemplos dos dois. `avaliacao/artigos_confirmados.csv`
guarda os 111 rótulos lidos nesta rodada: servem para conferir o resultado e ficam fora da régua do reordenador, porque saíram só de casos já
confirmados ou de certeza alta. Pelo mesmo motivo, o acerto medido sobre eles é otimista.

---

## 48. O limite do artigo conferido em amostra nova, e a emenda que aponta para a Constituição (2026-12-28)

O diagnóstico do banco real caiu de 22.136 para 20.194 questões com artigo. A maior parte era esperada (a questão parecida deixou de confirmar sozinha,
seção 47), mas 945 saíram porque o limite do reordenador subiu para 0,864, apoiado em pouca leitura perto do corte.

**Limite.** Foram lidas mais 230 questões, em três sorteios sem repetição:
1. 130 entre as que não citam o artigo, com certeza >= 0,78: 122 certas. Com elas o limite foi a 0,814, e a 0,825 com a regra da beira (abaixo).
2. 60 entre as que esse limite novo passaria a confirmar: só 50 certas (83%). O limite foi recusado e as 60 entraram na régua, que foi a 0,855.
3. 40 entre as que o limite final acrescenta: 38 certas (95%). Ficam em `artigos_confirmados.csv`, fora da régua, para a conferência ser independente.

A média escondia o problema: com muitos casos acima de 0,95 de certeza, os 95% de acerto se cumpriam mesmo com a faixa de baixo ruim. `reranker.limiar`
agora exige também 90% nos 40 casos logo acima do corte (`NA_BEIRA`, `META_NA_BEIRA`). **Ao mexer no limite, sorteie e leia as que ele acrescenta**, não
só a média.

**Emendas (`leis.VERSAO` 5, `alinhamento.VERSAO` 5).** A página da EC traz os artigos que ela muda na Constituição. Quando as aspas fechavam antes da hora,
o "Art. 156-B" da CF virava artigo da EC 132. A emenda numera os próprios artigos em sequência e sem letra: o que foge disso é texto citado. E quem cita só
a emenda agora é comparado também com a Constituição, que é onde está a regra cobrada.

**Alternativas iguais.** Uma questão aprovada com duas alternativas iguais (símbolo perdido na leitura) vai para revisão, também nas já guardadas. A vigia
do diagnóstico passou a ignorar maiúsculas, como a auditoria.

No banco de teste (28 mil questões): 3.121 para 3.317 questões com artigo; 206 ganharam, 10 perderam, 5 trocaram de artigo (todas citam emenda).

## 49. Artigos que o sistema já achava e não confirmava, e confirmações erradas que ele não via (2026-12-28)

Partiu do diagnóstico da rodada com 232 mil questões (20.990 com artigo confirmado). Quatro mudanças, todas conferidas lendo questões. Contagens no banco de teste
(28 mil questões).

**Artigo citado só numa alternativa errada.** Bastava uma alternativa errada citar um artigo para a questão ser tratada como "já tem artigo" e ficar fora da busca,
embora esse artigo nunca fosse confirmado. Agora `questoes_com_cobrado` só conta a citação do enunciado ou da alternativa certa. Entraram 26 confirmações; lidas as 26,
1 errada (honorários da associação: respondeu o CPC, é a Lei 7.347).

**Lei com nota baixa, artigo quase certo.** A lei provável com nota abaixo de 0,70 nem era procurada. Agora é, a partir de 0,30, mas só vale o artigo com certeza >= 0,97
(`PISO_TENTAR_BAIXO`, `CERTEZA_TENTAR_BAIXO`):

| nota da lei | certeza do artigo | lidas | erradas |
|---|---|---|---|
| 0,30 a 0,70 | 0,97 ou mais | 68 | 2 |
| 0,30 a 0,70 | 0,95 a 0,97 | 39 | 4 |
| 0,30 a 0,70 | 0,90 a 0,95 | 24 | 7 |
| abaixo de 0,30 | 0,95 ou mais | 42 | 9 |

Procurar nas quatro leis mais prováveis de uma vez também foi medido e ficou de fora: o que acrescentava era quase todo da última linha.

**Pergunta pela lei do estado, pelo nome.** "De acordo com o Regime Jurídico dos Servidores do Estado do Tocantins", "segundo as Normas de Serviço da Corregedoria", "conforme o Código
Tributário Estadual": sem o número da lei, a etapa de normas não a identificava, e o texto parecido da lei federal (8.112, 6.015) era confirmado. `mapa.duvidas` passa a barrar
(`_PERGUNTA_LEI_LOCAL`), salvo se o enunciado também cita a lei federal. Saíram 9 confirmações, as 9 desse tipo.

**Transcrição de um artigo, pergunta sobre outro.** "O enunciado transcreve o artigo" acertava 74 de 81 no banco real, abaixo do reordenador. O reordenador discorda em 94 de 953. Quase
todas são questões de itens (I, II, III), em que os dois artigos são cobrados, e aí nada muda. Nas de resposta única o começo transcreve um artigo e a resposta está em outro: o transcrito vira
sugestão, e o do reordenador é confirmado se a certeza dele for >= 0,90. São 9 no banco de teste: 4 trocaram para o artigo certo, 4 erradas viraram sugestão, 1 certa também virou.

Não ajudou: trocar a regressão do reordenador por árvores (gradient boosting do scikit-learn). Acerto em 1º de 0,860 para 0,867 nas lidas à mão, e menos cobertura com 95% de precisão nas que
citam o artigo. Não compensa uma biblioteca a mais.

**Log.** "mapa e limpeza" (142 s no PC, 3 s no banco de teste) aparece dividido em três partes, para a próxima rodada mostrar qual delas demora.

No banco de teste: 3.317 para 3.401 questões com artigo confirmado (99 ganharam, 15 perderam, 4 trocaram de artigo). A segunda execução não muda nada.

## 50. Régua maior perto do corte, servidor estadual não é da 8.112, e a limpeza em disco lento (2026-12-28)

Partiu do diagnóstico da rodada com 232 mil questões. O artigo confirmado caiu de 20.990 para 20.806, quando o banco de teste tinha subido 2,5%. Das que saíram, 268 foi só o limite do
reordenador andar de 0,868 para 0,872.

**Limite.** Com 520 questões lidas, o limite variava 0,024 (desvio padrão, sorteando de novo as mesmas leituras). Foram sorteadas 104 questões com certeza entre 0,80 e 0,94 que ninguém tinha lido;
99 entraram na régua (5 ficaram fora, por não ter uma resposta única clara):

| certeza | certas |
|---|---|
| 0,80 a 0,85 | 12 de 22 |
| 0,85 a 0,90 | 32 de 36 |
| 0,90 a 0,94 | 40 de 41 |

A variação caiu para 0,017 e o limite subiu de 0,854 para 0,860: a faixa logo acima do corte acertava menos do que se media. No banco de teste, 3.401 para 3.299 questões com artigo. Das 100
do reordenador que saíram, 51 estão lidas à mão, e 46 estavam certas (90%, abaixo dos 95% exigidos).

**Medido e recusado: calibrar a certeza (Platt) para as exigências fixas de `lei_provavel`.** A suspeita era que 0,97 fosse mais difícil de atingir no banco completo por mudança de escala. Não é: pelas
faixas do diagnóstico dele, 0,97 bruta vale 0,979 lá e 0,980 no de teste. A regra da "lei com nota baixa" (seção 49) rende pouco lá porque menos questões chegam a essa certeza, não por erro na exigência.

**Servidor de estado ou cidade.** "João, servidor público no Estado do Tocantins, foi aposentado…" era respondido com a Lei 8.112, que é só dos federais. `mapa._pede_lei_local` barra, salvo se o enunciado
fala em federal, União ou na própria 8.112.

**Tempo.** "limpeza e áreas" levou 122 s no PC e 6 s no container, com um banco de 154 mil. Lia as mesmas páginas repetidas vezes, com os 2 MB de cache do SQLite: 791 mil leituras, e 140 mil com 256 MB
(`PRAGMA cache_size`). As áreas eram aplicadas duas vezes seguidas; agora uma. No container o tempo não muda: o ganho no PC só a próxima rodada mostra, e por isso "disciplinas excluídas" tem tempo próprio no log.

## 51. Comparar melhor em vez de só exigir mais (2026-12-28)

Partiu da rodada em que o artigo confirmado caiu de 20.806 para 20.075. A causa foi a seção 50: o limite subiu de 0,872 para 0,881 e explica 636 das 735 mudanças. Subir o limite troca quantidade por
acerto; para ter os dois, a comparação tem de separar melhor o artigo certo do errado.

**O que entrou no reordenador.** O BM25 soma o que casa e não diz quanto da pergunta ficou sem par. Dois sinais novos dizem, sempre num dispositivo só (inciso ou parágrafo, com o caput), a palavra
rara valendo mais (`Indice.cobertura`):

- `cobre`: a parte da pergunta e da resposta certa que o dispositivo tem;
- `cobre_contraste`: idem, só com as palavras da resposta certa que nenhuma alternativa errada tem.

E a questão lida à mão pesa 3 no treino (`PESO_A_MAO`), porque é o uso real. Em 10 divisões diferentes da validação cruzada, os casos acima do limite, com os mesmos 95% de acerto, foram de 376 para 449 (+19%).

**Lei provável: procurar em três, com exigência por evidência.** Antes o artigo era procurado só na lei mais provável, com nota de 0,30 ou mais. Agora é procurado nas três primeiras (`questao_norma_candidata`),
e a escolha junta a nota da lei e a certeza do artigo: com a citação escondida em 1.500 questões, a lei certa foi de 87,1% para 88,9%. A exigência (`lei_provavel.ACEITA`) passou a olhar também `cobre`:

| regra | certas nas lidas | aceitas no banco de teste |
|---|---|---|
| a primeira escolhida, nas 152 lidas até ali | 46 de 48 | |
| a mesma, em 60 lidas depois | 52 de 60 (87%) | |
| a refeita, em 60 lidas depois dela | 55 de 60 (92%) | 367 |
| a final, com `cobre` de 0,25 também na lei de nota alta | 118 de 124 (95%) | 322 |

Os 95% da última linha são das mesmas questões que a escolheram, e podem estar um pouco altos. Regra escolhida e medida nas mesmas questões engana: a primeira perdeu 9 pontos na leitura seguinte.

**Régua.** Das confirmações que o modelo novo acrescentou perto do corte, 74 foram lidas (56 com a lei citada, 18 com a lei provável certa): 7 erradas. Entraram 46 em `avaliacao/artigos.csv`, com o artigo certo no lugar do errado. O limite oscila com
a régua: tirar 3 questões repetidas em `artigos_confirmados.csv` o levou de 0,856 para 0,850.

**Medido e recusado**, na régua de 614 lidas (acerto em 1º: BM25 81%, reordenador 85,4%):

- modelos neurais: embeddings e5-small 62,5%; cross-encoder mMARCO MiniLM 35,5%; bge-reranker-v2-m3 66%, a 6 a 8 pares por segundo. Somados ao reordenador, nenhum acrescentou acerto;
- LSA, votos entre os buscadores, mais sinais na confiança, treinar com as próprias confirmações, softmax por questão: sem ganho, ou pior;
- 9 divisões na validação cruzada em vez de 3: o limite desce para 0,846 a 0,857 e traz de volta a faixa que, lida, acerta menos.

**Tempo.** "disciplinas excluídas" levou 264 s no PC: para cada disciplina apagava e regravava todas as questões, com uma consulta por questão. Agora lê uma vez e grava só a diferença: 3,4 s para 0,5 s no
container, com o mesmo resultado em 69.796 linhas, e a data em que cada questão saiu se mantém. Procurar em três leis custa cerca de 15 s a mais no banco de teste (43 para 58 s no total).

**Log.** Lista as questões de lei provável que quase confirmaram, com a nota da lei, a certeza do artigo e `cobre`.

No banco de teste: 3.299 para 3.524 questões com artigo (300 ganharam, 75 perderam, 2 trocaram). A segunda execução não muda nada.

## 52. Falta de memória nos processos auxiliares (2026-12-28)

No PC, com 232 mil questões, a etapa 5 parou com `MemoryError` em dois processos auxiliares, ao receberem um lote de questões. Procurar em três leis (seção 51) triplicou o que ia e voltava. O que mudou:

- a questão vai uma vez, com as três leis juntas, e volta só o que se grava (`alinhamento._sugerir`);
- lotes de até 200 questões; antes eram 1/32 do total, milhares de uma vez;
- uma thread do OpenBLAS por processo: a memória reservada por processo caiu de 376 para 250 MB no banco de teste;
- `paralelo.cabem` abre só os processos que cabem na memória livre;
- se um processo morre, as partes prontas ficam e o resto é refeito com metade dos processos, e no fim sem nenhum. Antes a rodada inteira caía.

O resultado é o mesmo no banco de teste, também matando um processo no meio. O banco completo não está no container: a memória usada lá só aparece na rodada seguinte. O diagnóstico mostra a memória livre.

## 53. Etapa dos artigos com pouca memória, queda no meio e questões parecidas (2026-12-28)

A rodada seguinte à seção 52 terminou, mas a etapa 5 foi de 660 para 2.063 s: com 1,0 GB livre, só cabia um processo ou nenhum.

**Menos memória, mesmo resultado.** Medido num banco com 154 mil questões e 193 mil dispositivos:

- os blocos de números (numpy) vão num arquivo à parte, que todos os processos leem com `mmap`: uma cópia só, em vez de uma por processo (`paralelo._guardar`, `_ler`);
- só fica na memória o texto das questões que a parte vai usar (`_carregar(so=...)`, `Contexto(qs=...)`), e das leis só o começo de cada dispositivo depois de pronto o índice;
- a lei provável é escolhida dentro do processo auxiliar; antes voltavam os sinais de todas as leis de todas as questões;
- `cache_do_banco`: o cache do SQLite na limpeza é de 256 MB ou de um quarto da memória livre.

| | antes | depois |
|---|---|---|
| pico somado, lei provável | 2.452 MB | 1.724 MB |
| pico somado, artigos | 2.158 MB | 1.582 MB |
| processos que cabem com 1 GB livre, artigos | 1 | 2 |
| tempo da etapa, com memória de sobra | 290 s | 237 s |

**Tudo ou nada.** Matar a etapa no meio deixava o banco sem os artigos do reordenador até a rodada seguinte (3.564 para 1.305 no banco de teste). `mapa.ou_tudo_ou_nada` guarda as cinco tabelas antes de começar;
se a etapa cai, voltam na hora, ou no começo da rodada seguinte se o processo foi morto (`desfazer_pela_metade`).

**Questões parecidas.** O reordenador agora também tem de dar ao mesmo artigo certeza de 0,6 ou mais, inclusive quando a lei é só provável, caso que esta parte não olhava. No banco de teste saíram 6 confirmações: 3 erradas e 3 certas.
O corte foi escolhido nas mesmas questões lidas, então o ganho precisa ser conferido no próximo diagnóstico.

**Medido e recusado:** tratar "a Constituição do Estado Alfa" como lei inventada e procurar na CF, e procurar em leis prováveis quando a lei citada não tem texto. Ganhou 4 confirmações, 2 delas erradas.

**Log.** O fim da etapa e o diagnóstico dizem quantos processos couberam em cada parte e a memória livre na hora.

## 54. O que o gabarito dá como verdadeiro e copia a lei (2026-12-28)

O reordenador compara a questão inteira com o artigo. Só que muita resposta certa (ou item verdadeiro) é a própria frase da lei, e isso é prova direta. `enrich/copia.py` procura, em todas as leis com texto,
o dispositivo que repete a resposta certa, o enunciado com a resposta, cada item que o gabarito confirma (I/II/III ou V/F) ou o enunciado de quem é "Certo".
Exige 6 sequências de três palavras iguais, 60% da frase, e que o segundo artigo mais parecido fique longe. Perguntas que pedem a incorreta ou a exceção não valem.

**Quando não vale.** Lei estadual ou municipal costuma copiar a federal: com lei citada sem texto no banco, ou questão de servidor de estado, nada é confirmado fora das leis citadas.

**Medido no banco de teste (28 mil questões):** 3.518 para 3.562 questões com artigo confirmado (57 ganhas, 13 perdidas) e outras 48 com o artigo corrigido ou completado.
Das 44 ganhas pela cópia, lidas uma a uma, 1 está claramente errada (985081). Na régua lida à mão, 132 de 133 artigos dados pela cópia conferem; o acerto por questão ficou igual (97,3%), com mais questões.
A segunda rodada não muda nada. São 2 s por rodada.

**A cópia não ensina as outras etapas.** Usar as cópias como exemplo do reordenador, ou contar na lei provável as questões que viraram "de Direito" por elas, mexia no corte (0,841 a 0,859 em vez de 0,850):
no primeiro caso saíam 67 artigos, quase todos certos; no segundo entravam 30 questões da régua com 4 erradas. Também por isso `interpretacao.comando` não foi mudado para "…, à exceção de uma. Assinale-a.": só a cópia trata esse caso.

**Transcrições.** Trecho curto igual ao artigo perde para o reordenador quando ele aponta outro artigo, ou quando dá ao mesmo certeza abaixo de 0,50 numa pergunta de resposta única.
Das 13 questões perdidas, a maior parte vem daqui: saem erros lidos à mão e também algumas certas.

**Log.** O diagnóstico separa os tempos da etapa 3 (levou 228 s sem nada novo e não se sabia em quê), mostra as cópias por origem, quantas questões viraram de Direito por elas e 12 exemplos.

## 55. Mais provas pela cópia da lei e dois métodos no mesmo artigo (2026-12-29)

A cópia (§54) foi a parte que mais acertou na rodada com o banco grande: 129 de 133 na régua, e as 12 amostras do diagnóstico lidas estavam certas. Ela só olhava o que o gabarito dá como verdadeiro. Agora vale também:

- **outras**: quem pede a INCORRETA dá as outras alternativas como verdadeiras. Só conta com duas copiando o mesmo artigo;
- **trocada**: a própria alternativa incorreta, que é a lei com um detalhe mudado. Não vale a do "EXCETO": em 3 dos casos lidos ela vinha de outro artigo;
- **errado**: o enunciado de julgar com gabarito Errado (18 em 18 iguais ao artigo que já havia, e 2 novas);
- **item_falso**: cada item que o gabarito dá como errado.

`outras`, `trocada`, `item` e `item_falso` acrescentam o artigo e não derrubam o de outra etapa: cada alternativa pode cobrar o seu.

**Dois métodos no mesmo artigo (`inferido_apoio`).** O reordenador põe um artigo em 1º, mas abaixo do corte. Se esse mesmo artigo é, entre todas as leis baixadas, o que mais se parece com algo que a questão afirma
(4 sequências iguais, 30% da frase, o segundo com no máximo metade), ele é confirmado. Exige certeza de 0,30. Não ensina o reordenador nem as questões parecidas.

**Medido no banco de teste (28 mil questões):** 3.562 para 3.612 questões com artigo (52 ganhas, 2 perdidas) e outras 53 com artigo acrescentado ou corrigido. O corte do reordenador continuou em 0,850. A segunda rodada não muda nada.
As 52 ganhas foram lidas: 1 é duvidosa (71eb344) e em 1 a régua diz que nenhum artigo responde (4c8aa1d: o item falso é o art. 975 do CPC com o prazo trocado). Os limites do apoio foram escolhidos olhando as mesmas questões, então o próximo diagnóstico, que sorteia 12 delas, é que confere.

**Régua.** Ela listava só o artigo principal de algumas questões de itens. Nove artigos que a cópia acrescentou, e o art. 24 da CF em 19df8f1, foram lidos na questão e estão em `avaliacao/artigos_tambem.csv`.
Sem eles a cópia marcaria 152 de 162; os 9 "erros" novos eram todos artigos que a questão traz escritos. O arquivo é separado de propósito: juntos em `artigos.csv`, eles baixavam o corte do reordenador para 0,848 e entravam
36 questões a mais com menos precisão medida (95,3% em vez de 95,7%).

**Medido e recusado:** alternativa errada de pergunta comum (a banca tira a errada do artigo ao lado: 34 divergentes em 121, mesmo com duas copiando) e uma só das outras alternativas de quem pede a incorreta (56 divergentes em 100).

**Log.** O tempo da limpeza do texto das questões, dentro da etapa 3, passou a aparecer: a soma das partes deixava cerca de 66 s sem explicação.

## 56. Citações que não eram lidas, lei fora da época da prova e mais acordo entre métodos (2026-12-29)

A rodada com o banco grande depois da §55 deu 21.960 questões com artigo confirmado (+308) em 25 minutos. Três coisas saíram da leitura do diagnóstico:

**Formas de escrever o artigo (`normas.py`, versão 4).** "art. 5.º da CF", como o Cebraspe escreve, ficava em dúvida, e "art. 1852" sem ponto era lido como 185. Agora são lidos também: "§ 6.º", "Inc. VI, Al. d", "“caput”" entre aspas,
"147–A" com travessão, "CR/88", "Arts. 23, § 4º, inciso V e 39, § 7º, da Lei…" e "a Lei X preceitua que: Art. 75. …".

**Lei fora da época da prova (`vigencia.py`).** A questão 97a4ca3 (honorários contra a Fazenda Pública) tinha passado do CPC de 2015 para o de 1973, revogado, porque a frase é a mesma. A lei revogada antes da prova, ou posterior a ela, não conta na cópia
nem entre as leis prováveis, e a conferência final a barra (`lei_fora_do_tempo`). Não vale quando a questão cita a lei. Só a revogação da lei inteira está na lista, escrita à mão; quando só se sabe o ano do edital, a prova pode ter sido no seguinte.
O banco de teste não tem nenhum caso desses: a regra está conferida só pelos testes.

**Mais acordo entre métodos (`mapa.py`).** Nenhum destes ensina o reordenador nem as questões parecidas:

- citação que não diz de que lei é: confirma se o reordenador, sem ver a citação, põe o mesmo artigo em 1º com certeza de 0,50, ou se a cópia da lei é do mesmo artigo. Se continua em dúvida, não impede mais as inferências;
- questão sem gabarito com o artigo citado numa alternativa: confirma com certeza de 0,80;
- artigo citado como contexto: confirma só se for o 1º do reordenador e também o texto mais parecido;
- lei citada só numa alternativa errada: deixa de barrar se o artigo é também o texto mais parecido;
- questão que não cita lei: o apoio (§55) vale se a nota da lei provável é de pelo menos 0,20 (lidas: 37 de 39 certas; abaixo disso, muitos erros).

**Medido no banco de teste (28 mil questões):** 3.612 para 3.716 questões com artigo (118 ganhas, 14 perdidas). Na régua lida à mão, 702 de 720 (antes 687 de 704): a mesma precisão. O corte do reordenador foi de 0,850 para 0,847, e parte das ganhas
(e das perdidas) é só isso: questões que estavam na beirada. A segunda rodada não muda nada. Os limites foram escolhidos lendo as mesmas questões, então quem confere é o próximo diagnóstico.

**Erro conhecido:** bb50de6 (homicídio com recurso que dificultou a defesa) fica com o art. 61 do CP, que repete a frase do art. 121.

**Log.** O diagnóstico conta e sorteia 8 das citações confirmadas por outro método, e mostra as barradas por `lei_fora_do_tempo`.

## 57. Questões de Direito no Supabase do app de leis (2026-12-29)

`python -m provas enviar-supabase` (`provas/supabase.py`) manda para o app as questões com nível `sim` e selo `confirmada`, sem apagar nada daqui. Migrações no Supabase: `create_questions` e `questions_sync_batch`.

- `questions`: enunciado, alternativas (`options`), letra certa, disciplina, banca, órgão, cargo, ano. `question_texts`: o texto de apoio, uma vez só (no banco de teste 2.182 questões usam 537 textos). `question_articles`: só artigos confirmados, com `law_id` e `node_id`.
- `node_id` é o artigo na versão mais recente da lei, a que o app mostra. Artigo repetido na lei fica sem ligação. No banco de teste, 95% dos artigos confirmados são de leis que o app tem.
- O id é calculado do código da questão e `content_hash` diz se mudou: repetir só manda a diferença. O plano gratuito tem 500 MB, e regravar tudo a cada rodada incharia o banco.
- `sync_questions` grava 200 questões por vez numa transação; só a chave secreta a executa. A chave é pedida na hora e não fica guardada.
- A questão que deixa de valer vira `retired`. Se o banco local tem menos de 70% do que está publicado, nada é retirado.
- Caderno com 80% ou mais das respostas na mesma letra não vai: foi assim que saiu a PC-PE 2023 antes de o leitor ser corrigido, e o banco de teste ainda a tem.
- Quem está logado lê; anônimo não lê; só admin altera.

Não vai o aviso de artigo alterado depois da prova (`questao_desatualizada`): ficou para depois, a pedido.

## 58. O que não entra no app: imagem e o que só encosta no Direito (2026-12-29)

O primeiro envio (55.592 questões) mostrou três coisas, lidas no próprio Supabase:

- 9 questões com a marca `[[IMG:...]]` e umas 20 que falam de uma figura (o leitor do Cebraspe não guarda imagem, então só o texto denuncia). A que cita lei fica no banco local mesmo com imagem; no envio, `REGEX_FIGURA` e a tabela `imagem` barram todas.
- O nível `sim` inclui o que cita norma técnica de outra matéria. `certamente_juridica` pede mais uma prova: artigo confirmado, prova da OAB, disciplina jurídica com assunto a partir de 60%, pergunta apoiada numa lei, ou assunto a partir de 90% sem NR, NBR ou código de ética. No banco de teste saem 404 de 9.783 (4%). Das 50 barradas lidas, a maioria é ética profissional, NR, RDC e contabilidade; umas 15 são de Direito e saem por falta de prova. Das 50 que passam mais perto do limite, todas cobram lei, menos uma (OWASP com LGPD).
- A disciplina sugerida erra muito fora do Direito ("Língua Inglesa" num caso de servidor público, porque o cabeçalho é da seção ao lado). Só vai disciplina jurídica; as outras ficam em branco.

A tabela local `supabase_enviada` guarda os ids que já foram. O que foi apagado no app não é mandado de novo; se o app estiver vazio, vai tudo.

## 59. Texto de apoio só quando a questão o usa (2026-12-29)

No caderno do Cebraspe o texto de apoio vale até o próximo, e a múltipla escolha herdava o que viesse antes: título de seção ("GRUPO I"), texto de Português, caso clínico, sobra da questão anterior. Das 4.663 questões do Cebraspe de múltipla escolha com texto no app, só 44 citam o código dele ("texto 1A5-I"). As outras 4.619 foram procuradas por referência a um texto ("situação apresentada", "texto precedente"): nas lidas, a situação está no próprio enunciado.

`apoio_da_questao` (`provas/supabase.py`) decide no envio:

- Múltipla escolha do Cebraspe: o texto só vai se a questão cita o código e o texto o traz. Nas outras bancas ele continua indo (são 8, e todas avisam "o texto refere-se às próximas questões").
- Questão que cita um texto ausente (código, ou "no texto 1" da FGV) não vai: não dá para responder.
- Certo/errado: o comando e o caso ficam. Saem o título na frente, a sobra do item anterior e o comentário da banca, que conta a resposta.
- "Rascunho" com a marca de imagem, no fim da última alternativa da página, é apagado e a questão vai.

O banco local não muda: o texto entra no código da questão, e tirá-lo daqui criaria questões repetidas no app. O texto que fica sem questão continua em `question_texts`, sem aparecer.

Sem o texto herdado, a mesma questão de dois cargos passou a aparecer repetida no app: 52 grupos (121 questões) entre 51.772, todos com a mesma resposta. O envio compara enunciado, alternativas e o texto que vai, e manda uma só; as outras viram `retired`. Se um dia as respostas forem diferentes, a saída avisa "repetida com outra resposta (confira)".

## 60. As 20 bancas pedidas, de 2019 a 2026 (2026-12-29)

**O que cada site permite.** Nenhuma barreira é contornada.

| banca | como entra |
|---|---|
| Cebraspe, FGV | sozinhas, completas (coletor próprio) |
| FUNECE (CEV/UECE) | sozinha, pelo catálogo: 18 concursos, 91 cadernos (novo) |
| AOCP | sozinha, no site da banca (§61) |
| Vunesp, Fundatec, Cesgranrio, IBFC, Consulplan | só o que um órgão publicou (catálogo); o resto, à mão |
| FCC | robots.txt proíbe; à mão |
| IDECAN, Quadrix, IDCAP, ACCESS | o site barra robô (403 ou verificação de navegador); à mão |
| IADES, Selecon, ConsulPAM, IBAM-SP | robots.txt proíbe onde estão os PDFs; à mão |
| Fundep | a página de concursos realizados voltou, mas quase não tem anexo desde 2019, e os novos estão no selecao.net.br, que proíbe; à mão |
| IBAM (ibam-concursos), Nosso Rumo | nas páginas vistas publicam o gabarito, mas não o caderno |

**FUNECE.** Os quatro "gabaritos" são as mesmas questões embaralhadas: só o 1 entra. O definitivo sai em comunicado, uma tabela por
cargo e versão; cada âncora foi conferida com o gabarito preliminar (0 a 4 letras diferentes, as dos recursos). Sobral 2019 não tem
preliminar publicado para comparar (vale o código do cargo) e, na SEAS 2022, a lista preliminar traz uma letra sobrando, que desloca as
seguintes: vale o definitivo. Coleta real: 91 cadernos, 84 sem alerta e 3.063 respostas confirmadas nos PDFs; 609 questões passariam no
filtro jurídico do app. Ficaram de fora: matemática de Itapipoca, matemática da SEDUC indígena e engenharia civil de Sobral (leitura
incompleta) e os cursos de formação de certo/errado.

**Leitor.** Página de linhas curtas (contas, última página) de um caderno de duas colunas agora também se lê em colunas: em 230 PDFs,
217 iguais, 13 completados, nenhuma questão perdida. "²" solto num comunicado não derruba mais a leitura do gabarito.

**`importar-pasta`** (`bancas/pasta.py`). A pessoa solta os PDFs em `baixadas/<banca>/<concurso e ano>/`; o programa descobre o que é
caderno e o que é gabarito e casa os dois por número de questões, versão, código e cargo. Dúvida = fica fora, com o motivo. Um gabarito
que serviria a dois cadernos não entra em nenhum. Medido com 70 cadernos da FUNECE como se baixados à mão: 59 casados, 0 errados, 11 recusados
(a tabela não dizia o cargo). Gabarito que não se diz definitivo entra como preliminar. O autopilot lê a pasta sozinho; pasta já vista
é pulada. O formato da FCC só foi testado com PDFs montados, porque o site não pode ser lido daqui.

## 61. AOCP direto do site, e nova checagem de todas as bancas (2026-12-29)

**Coletor** (`bancas/aocp.py`). O §60 dizia que a AOCP não dava para coletar: errado. O robots.txt que proíbe é o de
`arquivos-site.institutoaocp.org.br` (editais). As provas estão em `link.institutoaocp.org.br`: a lista de concursos é um JSON aberto e o
concurso com prova publicada tem o link "Visualizar Cadernos de Questões e Gabarito Definitivo", sem login.

- A página só mostra a prova a quem entrou pelo link publicado, e guarda o concurso na sessão: cada concurso usa cookies próprios
  (`Cliente.isolado`), e a resposta é recusada se os cargos do menu não forem os do concurso pedido.
- O gabarito é a tabela da página: letra comum, letra em amarelo (trocada nos recursos; conferido refazendo três contas) e X vermelho
  (anulada). Número pulado, outra marca ou outra cor param a leitura do caderno. A tabela é guardada num PDF, com o endereço de origem.
- Número repetido é inglês/espanhol à escolha: fica sem resposta. O ano é o do comunicado de recursos, não o do edital.
- O PDF vem por endereço temporário do S3, dado pela própria página. O S3 responde 403 a tudo que não é assinado, até ao robots.txt; por isso
  vale o robots.txt da página (`get(..., assinado=True)`).
- Só concursos de 2023 em diante têm o link (nenhum dos anteriores, de 2020 a 2022, tem). Concurso encerrado sem prova volta a ser olhado em 30 dias
  (`ConcursoRef.encerrado`). Link que pede login do candidato fica de fora.

Coleta real: 18 concursos, 423 cadernos (410 sem alerta), 11.285 questões; 7.848 respostas confirmadas, 27 a conferir. 3.169 têm só o preliminar
(PC-BA, IFPA, Amapá) e não vão para o app até sair o definitivo.

**As outras, com o cliente identificado como robô.** Quadrix, Consulplan, IDCAP, ACCESS e os concursos do IDECAN: verificação de navegador do
Cloudflare. Vunesp e Cesgranrio: 403. Fundatec: página vazia de proteção. FCC: robots.txt proíbe `/concursos/` e PDFs. IBFC: o site abre, mas os
cadernos saem do ar depois de um tempo ("Este link não está mais disponível") ou pedem login; fica só o gabarito. Selecon: arquivos no selecao.net.br.

## 62. Falha de disco no meio da rodada (2026-12-29)

No PC, o autopilot morreu com `disk I/O error` no meio do Amapá: registrou o erro como se fosse do concurso, seguiu e caiu na consulta seguinte.
`provas/disco.py` reconhece falha de disco ou do arquivo do banco (pelo código do SQLite e do sistema, não pelo texto): a coleta para na hora,
diz o motivo, o espaço livre e o que fazer. Coleta não começa com menos de 1 GB livre. `verificar-banco` grava e relê 64 MB na pasta de dados e
roda `integrity_check`; não muda nada. Cada caderno é uma transação: medido com um disco cheio de verdade, a rodada parou, e a seguinte completou
os três cadernos sem repetir questão.

## 63. `baixar-provas`: a lista do PCI Concursos, com a pessoa baixando (2026-12-29)

O PCI Concursos tem as provas das bancas que não aceitam robô, mas o robots.txt proíbe programas em `*.pdf` e a página pede captcha para liberar os
arquivos. Isso não é contornado. A lista (cargo, órgão, ano e endereço) é aberta: `bancas/provas_pci.json` guarda as provas de cargos ligados ao
Direito, de 2019 em diante, das bancas de `SO_A_MAO`. `provas/guia.py` abre cada página no navegador, espera a pessoa baixar prova e gabarito e move
só os PDFs que chegaram depois disso para `baixadas/<banca>/<órgão - cargo ano>/`, de onde `importar-pasta` e o autopilot já leem. O que foi
guardado ou pulado não volta. Da FCC, o PCI quase não tem prova recente; do IDECAN, nenhuma de cargo jurídico foi achada.

## 64. Provas de MPs no site do próprio órgão, e leitor de certo/errado (2026-12-29)

Entraram no catálogo, com prova e gabarito definitivo no site oficial: MPT 21º, 22º e 23º (2020, 2022, 2024), MPF 30º e 31º (2022, 2025) e MPSC 41º e
44º (2019, 2024; dois cadernos de 200 itens cada). São 1.340 questões; 1.133 iriam para o app. O resto é português, criminologia, anulada ou sem
certeza de ser jurídica. Uma segunda rodada não mudou nada.

- `leitor.ler_itens` (`"formato": "certo_errado"`): o item começa no número da margem ou no "( )"; o que volta à margem entre dois itens é título ou
  comando. Item que não termina, texto que começa em minúscula ou "3ª QUESTÃO" fora de ordem param a leitura. O comando vale até o próximo, como
  impresso: o MPSC 2024 tem itens soltos depois de um comando que não é deles.
- V e F viram C e E. No MPSC 2019 uma nota de rodapé e o número da página, no meio da tabela, deslocavam as respostas a partir do item 5: apareceu
  comparando com uma leitura independente do PDF. Os nove gabaritos batem com ela em todas as respostas.
- `gabarito_posicional` lê páginas de V/F e emenda a coluna que continua na página seguinte (só nelas).
- `ler_questoes`: "- 5 -" e "GRUPO I" no alto de cada página do MPF não cortam mais a alternativa; afirmativas impressas depois das alternativas voltam
  ao enunciado; "(c)" entre maiúsculas é a alternativa C. Em 90 PDFs de outras provas (3.337 questões) a leitura ficou idêntica.
- MPT: a alternativa E é sempre "Não respondida" (deixar em branco) e não é guardada.

**Ficaram de fora.** TRF4: o robots.txt proíbe `/trf4/upload/`, onde estão as provas. MPPR: robots.txt responde 403. MPSP: verificação de navegador.
DPE-RJ: certificado não reconhecido daqui. TRF3, TRF5, MPRJ, MPGO e MPM: não responderam daqui, sem teste. MPSC 42º e 43º já vêm pelo Cebraspe.

## 65. Matéria das questões que o título da prova não resolve (2026-12-30)

No app, 15.501 das 54.311 questões estavam sem matéria e outras 28.897 tinham só a sugestão por vocabulário. Lidas 40 destas, umas 9 estavam erradas
("remédios constitucionais" em Direito Digital). `provas/enrich/materia.py` dá a matéria por um modelo aprendido (24 matérias e "fora"), reforçado
pelas questões vizinhas da prova e pelo artigo confirmado. A matéria vai se a certeza é de 80%, ou de 70% com o vocabulário de acordo; senão a
questão vai sem matéria, e a sugestão antiga também não vai mais. `discipline_confirmed` continua sendo só a confirmada pelo título.

Treino: 21.806 exemplos sem rótulo manual (título confirmado, artigo confirmado de lei de uma matéria só, texto das leis). Medido em concursos
inteiros que o modelo não viu, contra o título confirmado (3.058 questões):

| | acerto |
|---|---|
| Vocabulário (seção 11) | ~62% |
| Modelo, só o texto | 81% |
| Modelo com as vizinhas | 88% |
| O que passa no corte (81% das questões) | 94,6% |

Nas que o título não resolve, 66% passam no corte. Lidas à mão: 130 sorteadas (na faixa aceita, 1 ou 2 discutíveis em cerca de 88) e 90 do envio de
verdade (2 erradas, 1 ou 2 discutíveis). A faixa de 50 a 70% com o vocabulário de acordo tinha 5 ou 6 erros em 60 e ficou de fora. Não ajudaram:
treinar com as próprias previsões, vocabulário maior e vizinhança mais longa.

Só o envio usa o modelo: `questao_disciplina`, a classificação jurídica e a busca de artigos não mudaram. 154 mil questões: 30 s, 426 MB.
