"""Disciplina de cada questão, num vocabulário fechado (`disciplina.id`), com confiança e motivo.

Origens de uma decisão 'ok' (ver `decidir`, `validar_blocos`, `suavizar`):

  cabecalho           rótulo da seção no PDF ("Direito Penal"), canonizado (caixa, acento, "Noções
                      de", rótulo truncado na quebra de linha) E confirmado pelo texto da questão
  cabecalho+conteudo  rótulo composto ("Direito Civil e Processual Civil") que o texto desempata
  cargo               "Conhecimentos Específicos" de "Professor de Biologia", confirmado pelo texto
  vizinhas            a banca agrupa as questões por disciplina: lacuna curta entre duas âncoras
                      da mesma disciplina, sem texto contrário

O texto (vocabulário do enunciado e das alternativas, mais as leis citadas) só CONFIRMA ou
CONTESTA: sozinho, acerta ~62% da disciplina exata no banco real, então sem cabeçalho/cargo a
questão fica 'revisar' com a sugestão dele. O cabeçalho também não é aceito às cegas: quando o
parser perde o título de uma seção, o anterior "vaza" sobre ela (saúde sob "Raciocínio Lógico",
agropecuária sob "Direito Constitucional"). Regra de ouro: na dúvida, 'revisar', nunca um chute
com cara de certeza.

A tabela `questao_disciplina` é a fonte; `questao.disciplina_id` é preenchido a partir dela.
"""
import json
import re
import sqlite3
from dataclasses import dataclass

from ..core.normalize import normalizar
from ..core.paralelo import mapear

VERSAO = 1

ESQUEMA = """
CREATE TABLE IF NOT EXISTS questao_disciplina (
  questao_id TEXT PRIMARY KEY REFERENCES questao(id) ON DELETE CASCADE,
  disciplina_id TEXT,                 -- NULL: nenhuma evidência
  status TEXT NOT NULL CHECK (status IN ('ok','revisar')),
  confianca REAL NOT NULL,
  origem TEXT NOT NULL,               -- cabecalho | norma | conteudo | cargo | vizinhas | nenhuma
  motivos TEXT NOT NULL DEFAULT '[]',
  alternativa TEXT,                   -- 2ª opção quando há conflito (para quem for revisar)
  versao INTEGER NOT NULL
);
"""


@dataclass
class Disciplina:
    id: str
    nome: str
    grupo: str
    rotulo: str                  # regex (texto normalizado) do cabeçalho; casa a linha inteira
    termos: str = ""             # regex de vocabulário do conteúdo
    cargo: str | None = None     # regex que, no nome do cargo, aponta esta disciplina
    juridica: bool = False


def _d(id, nome, grupo, rotulo, termos="", cargo=None):
    return Disciplina(id, nome, grupo, rotulo, termos, cargo, grupo == "direito")


# Termos em texto normalizado (minúsculas, sem acento, pontuação = espaço). Cada termo distinto
# que aparece vale 1 ponto; termo de várias palavras vale 2 (é mais específico).
DISCIPLINAS = [
    # ---------------------------------------------------------------- linguagens
    _d("lingua_portuguesa", "Língua Portuguesa", "linguagens",
       r"(lingua )?portugues(a)?|redacao( oficial)?|interpretacao de textos?|lingua portuguesa e redacao( oficial)?",
       r"\bpronome|\bsubstantiv|\badjetiv|\badverbi|\bconjuncao|\bpreposicao|\boracao\b|\boracoes\b|\bsintatic|"
       r"\bsujeito\b|\bpredicado|\bconcordancia (verbal|nominal)|\bregencia|\bcrase|\bpontuacao|\bvirgula|"
       r"\bsinonim|\bantonim|\bsentido figurado|\bfigura de linguagem|\bmetafora|\bmetonimia|\bironia\b|"
       r"\bcoesao|\bcoerencia|\bconectivo|\bvoz passiva|\bmodo subjuntivo|\btempo verbal|\bforma verbal|"
       r"\bsegmento sublinhado|\bsegmento destacado|\bvocabulo|\btermo sublinhado|\bpalavra sublinhada|"
       r"\bno texto\b|\bdo texto\b|\bfrase\b|\bfrases\b|\btipologia textual|\bgenero textual|"
       r"\bortografi|\bacentuacao|\bhifen|\bparagrafo do texto|\bsignificado|\bsemantic|\bvariedade culta|"
       r"\bnorma culta|\bredacao oficial|\bdiscurso (direto|indireto)|\bderivacao|\bprefixo|\bsufixo",
       r"lingua portuguesa|\bportugues\b|\bletras\b|\brevisao\b|\brevisor"),
    _d("lingua_inglesa", "Língua Inglesa", "linguagens", r"(lingua )?ingles(a)?",
       r"\bthe\b|\bwhich\b|\bthat\b|\bwith\b|\bfrom\b|\bshould\b|\bwould\b|\bthe text\b|\bunderlined",
       r"\bingles\b|lingua inglesa"),
    _d("lingua_espanhola", "Língua Espanhola", "linguagens", r"(lingua )?espanhol(a)?",
       r"\bel texto\b|\bsegun\b|\bpuede\b|\bestan\b|\bpalabra\b|\btambien\b", r"espanhol"),
    _d("libras", "Libras", "linguagens", r"libras|lingua brasileira de sinais",
       r"\blibras\b|lingua brasileira de sinais|\bsurd[oa]s?\b|\binterprete\b|\bsinalizante|\bclassificador",
       r"libras|lingua brasileira de sinais|brailista|braille"),
    # ---------------------------------------------------------------- exatas e ciências
    _d("raciocinio_logico", "Raciocínio Lógico", "exatas", r"raciocinio logico( matematico| quantitativo| analitico)?",
       r"\bproposic|\btabela verdade|\bnegacao\b|\bequivalente logic|\btautologia|\bcontradicao\b|\bsilogism|"
       r"\bse e somente se\b|\bconectivo logico|\bargumento valido|\bverdadeira[s]?\b.*\bfalsa|\bsequencia\b|"
       r"\bprobabilidade|\bpermutac|\bcombinac|\bquantas maneiras|\bde quantos modos|\banagrama|\bconjuntos?\b|"
       r"\bdiagrama de venn|\btodo\b.*\balgum\b|\bnenhum\b.*\balgum\b|\bmentir|\bdados? (honesto|comum)|\bmoeda"),
    _d("matematica", "Matemática", "exatas", r"matematica( basica| e raciocinio logico)?|nocoes de matematica",
       r"\bequacao|\bfuncao (do|afim|quadratica|exponencial)|\bpolinomio|\bfracao|\bporcentagem|\bpercentual|"
       r"\bregra de tres|\bmedia aritmetica|\btriangulo|\bcircunferencia|\bperimetro|\bangulo|"
       r"\bnumero inteiro|\bnumeros inteiros|\bdivisivel|\bmmc\b|\bmdc\b|\bprogressao (aritmetica|geometrica)|"
       r"\bdeterminante|\blogaritmo|\braiz quadrada|\bcentimetros|\bmetros quadrados",
       r"\bmatematica\b"),
    _d("matematica_financeira", "Matemática Financeira", "exatas", r"matematica financeira",
       r"\bjuros (simples|compostos)|\btaxa de juros|\bcapitalizacao|\bmontante\b|\bdesconto (comercial|racional)|"
       r"\bvalor presente|\bvalor futuro|\bamortizacao|\btabela price|\bsistema sac\b|\btaxa equivalente|"
       r"\btaxa nominal|\btaxa efetiva|\btaxa interna de retorno|\bvalor presente liquido|\banuidade"),
    _d("estatistica", "Estatística", "exatas", r"estatistica( descritiva| aplicada)?|nocoes de estatistica",
       r"\bmediana\b|\bmoda\b|\bdesvio padrao|\bvariancia|\bdistribuicao normal|\bamostra|\bamostragem|"
       r"\bintervalo de confianca|\bteste de hipotese|\bregressao|\bcorrelacao|\bquartil|\bpercentil|"
       r"\bhistograma|\bvariavel aleatoria|\besperanca matematica|\bdistribuicao binomial|\bestimador|\bp valor",
       r"estatistic"),
    _d("fisica", "Física", "exatas", r"fisica",
       r"\bvelocidade\b|\baceleracao|\bforca resultante|\bmassa\b|\benergia cinetica|\benergia potencial|"
       r"\bnewton|\bjoule|\bwatt\b|\bcampo eletrico|\bcampo magnetico|\bcorrente eletrica|\bresistor|"
       r"\bonda[s]?\b|\bfrequencia\b|\bcomprimento de onda|\btermodinamic|\bpressao\b|\bmovimento uniforme|"
       r"\bquantidade de movimento|\blente[s]?\b|\brefracao|\breflexao da luz|\bgravidade", r"\bfisica\b"),
    _d("quimica", "Química", "exatas", r"quimica",
       r"\bmol\b|\bmols\b|\bmolar|\bestequiometri|\bligacao (ionica|covalente)|\bph\b|\bacido|\bbase[s]? fort|"
       r"\breacao quimica|\bequilibrio quimico|\boxidacao|\breducao\b.*\beletron|\bisomer|\bhidrocarbonet|"
       r"\btabela periodica|\beletronegatividade|\bsolucao aquosa|\bconcentracao molar|\bcatalisador|\bfuncao organica",
       r"\bquimica\b"),
    _d("biologia", "Biologia", "exatas", r"biologia|ciencias( naturais)?",
       r"\bcelula|\bmitocondri|\bdna\b|\brna\b|\bgenetic|\bgene\b|\bgenes\b|\bcromossom|\bevolucao|\bespecie[s]?\b|"
       r"\becossistema|\bcadeia alimentar|\bfotossintese|\bbioma|\borganismo|\bprotein|\benzima|\bmeiose|\bmitose|"
       r"\bseres vivos|\bbacteria|\bfungo|\bvirus\b|\bhereditari|\bselecao natural",
       r"biologia|professor (ii )?de ciencias|\bciencias\b"),
    # ---------------------------------------------------------------- humanas
    _d("historia", "História", "humanas",
       r"historia( do brasil| geral| do [a-z ]+| de [a-z ]+)?",
       r"\bseculo (x|v|i)|\bcolonial|\bcolonizacao|\bimperio\b|\brepublica velha|\bera vargas|\bditadura militar|"
       r"\bescravid|\bescraviz|\bindependencia do brasil|\brevolucao (francesa|industrial|russa|de 1930)|"
       r"\bguerra mundial|\bguerra fria|\bidade media|\bfeudal|\bcapitanias|\bjesuita|\bbandeirante|\bquilombo|"
       r"\bcabanagem|\bbalaiada|\bfarroupilha|\bhistoriograf|\bperiodo regencial|\bsegundo reinado|\bcoronelismo",
       r"historia"),
    _d("geografia", "Geografia", "humanas",
       r"geografia( do brasil| geral| do [a-z ]+| de [a-z ]+)?",
       r"\brelevo|\bclima\b|\bclimatic|\bbacia hidrografica|\brio [a-z]+\b.*\bbacia|\bvegetacao|\bbioma|"
       r"\burbanizacao|\bmigracao|\bpopulacao\b.*\b(censo|ibge)|\bcartografi|\bescala\b|\blatitude|\blongitude|"
       r"\bfuso horario|\bregiao (norte|nordeste|sul|sudeste|centro oeste)|\bmesorregi|\bmicrorregi|"
       r"\bagropecuaria\b.*\bregiao|\bhidrografi|\bplanalto|\bplanicie|\bamazonia legal|\bmunicipios? do estado",
       r"geografia"),
    _d("atualidades", "Atualidades", "humanas", r"atualidades|realidade (brasileira|do [a-z ]+)|conhecimentos? gerais e atualidades",
       r"\bpandemia|\bcovid|\bmudancas climaticas|\bcop ?\d\d|\bonu\b|\bbrics\b|\bg20\b|"
       r"\binteligencia artificial\b.*\bsociedade|\beleicoes de 20"),
    _d("filosofia_sociologia", "Filosofia e Sociologia", "humanas", r"filosofia|sociologia",
       r"\bplatao|\baristoteles|\bkant\b|\bhegel|\bmarx\b|\bdurkheim|\bweber\b|\bnietzsche|\bdescartes|\bsocrat|"
       r"\bepistemolog|\bmetafisic|\bfato social|\bluta de classes|\bcontrato social|\bexistencialis",
       r"filosofia|sociologia"),
    # ---------------------------------------------------------------- tecnologia
    _d("informatica", "Noções de Informática", "tecnologia",
       r"(nocoes de |conhecimentos de |conhecimentos basicos de )?informatica( basica)?",
       r"\bwindows|\bmicrosoft (word|excel|powerpoint|outlook|edge|teams)|\bexcel\b|\bword\b|\bpowerpoint|"
       r"\blibreoffice|\bcalc\b|\bwriter\b|\bplanilha|\bcelula [a-z]\d|\bnavegador|\bgoogle chrome|\bfirefox|"
       r"\bcorreio eletronico|\be ?mail\b|\banexo\b|\bpasta[s]?\b.*\barquivo|\batalho de teclado|\bctrl\b|"
       r"\bnuvem\b|\bonedrive|\bgoogle drive|\bbackup|\bmalware|\bvirus de computador|\bphishing|\bfirewall|"
       r"\bantivirus|\bsistema operacional|\bexplorador de arquivos|\bwindows explorer|\burl\b|\bintranet"),
    _d("tecnologia_informacao", "Tecnologia da Informação", "tecnologia",
       r"tecnologia da informacao|engenharia de software|banco de dados|redes de computadores|"
       r"desenvolvimento de sistemas?|seguranca da informacao|governanca de ti|analise de sistemas?",
       r"\balgoritmo|\bpython|\bjava\b|\bjavascript|\bc sharp|\bsql\b|\bselect\b.*\bfrom\b|\bbanco de dados|"
       r"\bchave primaria|\bnormalizacao\b|\bmodelo relacional|\bapi\b|\brest\b|\bhttp|\btcp\b|\bip\b|\bdns\b|"
       r"\broteador|\bswitch\b|\bcamada de (rede|transporte|aplicacao)|\bmodelo osi|\bcriptografi|\bhash\b|"
       r"\bcompilador|\bclasse\b.*\bobjeto|\borientacao a objetos|\bheranca\b.*\bclasse|\buml\b|\bscrum|"
       r"\bkanban|\bitil\b|\bcobit|\bdevops|\bcontainer|\bdocker|\bkubernetes|\bmachine learning|"
       r"\baprendizado de maquina|\bredes neurais|\bbig data|\bdata warehouse|\betl\b|\bgit\b|\blinux\b|"
       r"\bestrutura de dados|\bpilha\b|\bfila\b|\barvore binaria|\bcomplexidade|\bhtml\b|\bcss\b|\bweb service|"
       r"\bvirtualizacao|\bmicrosservic|\bcloud\b|\blgpd\b.*\bdados pessoais",
       r"\bsistemas?\b|informatica|tecnologia da informacao|\bti\b|desenvolvimento|\bsuporte\b|\bredes?\b|"
       r"web designer|\bdados\b|programador|ciencia da computacao|engenharia de software"),
    # ---------------------------------------------------------------- gestão e finanças
    _d("administracao", "Administração Geral e Pública", "gestao",
       r"administracao( geral| publica| geral e publica)?|gestao( de pessoas| publica| governamental| de pessoas na administracao"
       r"| patrimonial e logistica| de materiais| de parcerias| e fiscalizacao de contratos| de processos| de projetos)?"
       r"|nocoes de administracao( publica)?",
       r"\bplanejamento estrategico|\bgestao de pessoas|\blideranca|\bmotivacao|\bclima organizacional|"
       r"\bcultura organizacional|\bestrutura organizacional|\borganograma|\bdepartamentalizacao|\bswot|"
       r"\bbalanced scorecard|\bbsc\b|\bprocesso decisorio|\bgestao por competencias|\bavaliacao de desempenho|"
       r"\bnova gestao publica|\bgerencialismo|\bburocracia|\bpatrimonialismo|\bgovernanca publica|"
       r"\bgestao de projetos|\bpmbok|\bgestao da qualidade|\bciclo pdca|\bbenchmarking|\bgestao de processos|"
       r"\bmapeamento de processos|\bgestao de materiais|\bestoque|\bcurva abc|\blogistica|\bcompras publicas|"
       r"\bfiscal do contrato|\bgestor do contrato|\bparceria[s]? (com|voluntaria)|\bmarco regulatorio das osc|"
       r"\btermo de colaboracao|\btermo de fomento|\bteoria (classica|das relacoes humanas|contingencial)",
       r"professor (ii )?de administracao|administrador\b"),
    _d("arquivologia", "Arquivologia", "gestao", r"arquivologia|nocoes de arquivologia|gestao documental",
       r"\barquivo (corrente|intermediario|permanente)|\btabela de temporalidade|\bciclo vital dos documentos|"
       r"\bteoria das tres idades|\bprotocolo\b|\bgestao documental|\bplano de classificacao|\barquivistic|"
       r"\bconarq|\bfundo arquivistico|\bproveniencia|\bavaliacao de documentos", r"arquivolog|arquivista"),
    _d("contabilidade", "Contabilidade", "gestao",
       r"contabilidade( geral| publica| governamental| aplicada ao setor publico| geral e governamental| de custos"
       r"| e orcamento publico| avancada| societaria)?|ciencias contabeis|custos",
       r"\bativo (circulante|nao circulante)|\bpassivo\b|\bpatrimonio liquido|\bbalanco patrimonial|"
       r"\bdemonstracao do resultado|\bdre\b|\bdfc\b|\bdemonstracao dos fluxos de caixa|\bdepreciacao|"
       r"\blancamento contabil|\bdebito\b.*\bcredito\b|\bpartidas dobradas|\bplano de contas|\bcpc \d|"
       r"\bnbc\b|\bmcasp|\bpcasp|\bregime de competencia|\bprovisao|\bcusto (fixo|variavel|direto|indireto)|"
       r"\bcusteio|\bmargem de contribuicao|\bponto de equilibrio|\bestoques\b.*\b(peps|ueps|media)|"
       r"\breceita bruta|\blucro (liquido|bruto)|\bbalancete|\bescrituracao|\bativo imobilizado|\bintangivel|"
       r"\bimpairment|\bvalor justo|\bconsolidacao das demonstracoes", r"contab|contador|ciencias contabeis"),
    _d("auditoria", "Auditoria", "gestao",
       r"auditoria( governamental| interna| e controle( interno)?| contabil| do setor publico)?|controle externo|controle interno",
       r"\bauditor|\bauditoria|\bparecer (com|sem) ressalva|\bopiniao (modificada|adversa)|\babstencao de opiniao|"
       r"\bamostragem em auditoria|\brisco de auditoria|\bpapeis de trabalho|\bevidencia de auditoria|"
       r"\bnbc ta|\bissai|\bnbasp|\bcontrole interno|\bcoso\b|\blinhas de defesa|\btribunal de contas",
       r"auditor|controle interno|controle externo"),
    _d("economia", "Economia", "gestao", r"economia( e financas| do setor publico| brasileira)?|macroeconomia|microeconomia|ciencias economicas",
       r"\boferta e demanda|\bcurva de (oferta|demanda)|\belasticidade|\bequilibrio de mercado|\bmonopolio|"
       r"\boligopolio|\bconcorrencia perfeita|\bcusto marginal|\breceita marginal|\butilidade marginal|"
       r"\bpib\b|\binflacao|\btaxa selic|\bpolitica (monetaria|fiscal|cambial)|\bbalanco de pagamentos|"
       r"\bcambio\b|\bmultiplicador|\bkeynes|\bis lm|\bcurva de phillips|\bdesemprego|\bexternalidade|"
       r"\bbens publicos|\bfalhas de mercado|\bteoria dos jogos|\bequilibrio de nash", r"econom"),
    _d("afo", "Administração Financeira e Orçamentária", "gestao",
       r"administracao financeira( e orcamentaria)?|afo|orcamento publico|gestao (orcamentaria|financeira)|"
       r"financas publicas|planejamento e orcamento",
       r"\blei orcamentaria anual|\bloa\b|\bldo\b|\bppa\b|\bplano plurianual|\bcredito (suplementar|especial|"
       r"extraordinario)|\bcreditos adicionais|\bempenho|\bliquidacao da despesa|\brestos a pagar|"
       r"\breceita (corrente|de capital|orcamentaria)|\bdespesa (corrente|de capital)|\bprincipio orcamentario|"
       r"\bprincipio da (anualidade|universalidade|exclusividade)|\bciclo orcamentario|\bsiafi|\bconta unica|"
       r"\breserva de contingencia|\bdotacao", r"orcament"),
    # ---------------------------------------------------------------- direito
    _d("direito_constitucional", "Direito Constitucional", "direito",
       r"(nocoes de )?direito constitucional",
       r"\bemenda constitucional|\bpoder constituinte|"
       r"\bcontrole de constitucionalidade|\bacao direta de inconstitucionalidade|\badi\b|\badpf\b|\badc\b|"
       r"\bclausula petrea|\bdireitos fundamentais|\bremedios constitucionais|\bmandado de injuncao|"
       r"\bhabeas data|\bmandado de seguranca|\bacao popular|\borganizacao dos poderes|\bprocesso legislativo|"
       r"\bmedida provisoria|\bcompetencia (privativa|concorrente|comum) da uniao|\bcongresso nacional|"
       r"\bsenado federal|\bcamara dos deputados|\bpresidente da republica|\bsupremo tribunal federal|"
       r"\bnacionalidade|\bdireitos politicos|\bintervencao federal|\bestado de (defesa|sitio)|\bfederacao|"
       r"\bmunicipios\b.*\bautonomia|\bsumula vinculante|\brepercussao geral|\bdireitos sociais",
       None),
    _d("direito_administrativo", "Direito Administrativo", "direito",
       r"(nocoes de )?direito administrativo",
       r"\bato administrativo|\batos administrativos|\badministracao publica (direta|indireta)|\bautarquia|"
       r"\bfundacao publica|\bempresa publica|\bsociedade de economia mista|\bagencia reguladora|"
       r"\bpoder de policia|\bpoder (hierarquico|disciplinar|regulamentar)|\blicitacao|\bpregao|\bconcorrencia\b|"
       r"\bdispensa de licitacao|\binexigibilidade|\bcontrato administrativo|\bconcessao de servico|"
       r"\bpermissao de servico|\bservico publico|\bservidor(es)? publico|\bestagio probatorio|\bestabilidade\b|"
       r"\bprocesso administrativo disciplinar|\bpad\b|\bsindicancia|\bimprobidade|\bresponsabilidade civil do estado|"
       r"\bdesapropriacao|\btombamento|\bservidao administrativa|\brequisicao administrativa|\banulacao\b|"
       r"\brevogacao\b|\bconvalidacao|\bdiscricionari|\bvinculad[oa]\b|\bprincipio da (legalidade|impessoalidade|"
       r"moralidade|publicidade|eficiencia)|\bbens publicos|\blei 14 133|\blei 8 112|\blei 9 784|\blei 8 429|"
       r"\bcargo em comissao|\bfuncao de confianca|\bprovimento\b|\bvacancia|\bremocao\b|\bredistribuicao",
       None),
    _d("direito_civil", "Direito Civil", "direito", r"direito civil",
       r"\bcodigo civil|\bnegocio juridico|\bpessoa (natural|juridica)|\bcapacidade civil|\bpersonalidade civil|"
       r"\bdomicilio|\bprescricao\b|\bdecadencia|\bobrigacao de (dar|fazer|nao fazer)|\binadimplemento|"
       r"\bcontrato de (compra e venda|locacao|doacao|mutuo|comodato|fianca|mandato|seguro|empreitada)|"
       r"\bresponsabilidade civil\b|\bdano moral|\bposse\b|\bpossuidor|\bpropriedade\b|\busucapiao|\bcondominio|"
       r"\bdireito real|\bhipoteca|\bpenhor|\bservidao\b|\bsuperficie|\bcasamento|\buniao estavel|\bregime de bens|"
       r"\bdivorcio|\bguarda\b.*\bfilho|\balimentos\b|\bpoder familiar|\bfiliacao|\bsucessao|\bheranca|\bherdeir|"
       r"\btestamento|\blegitima\b|\binventario|\bdoacao\b|\bevicao|\bvicio redibitorio|\bboa fe objetiva",
       None),
    _d("direito_processual_civil", "Direito Processual Civil", "direito",
       r"direitos? processual civil|processo civil",
       r"\bcodigo de processo civil|\bcpc\b|\bpeticao inicial|\bcontestacao|\breconvencao|\brevelia|"
       r"\btutela (provisoria|de urgencia|de evidencia|antecipada|cautelar)|\bcitacao|\bintimacao|\bprazo processual|"
       r"\blitisconsorcio|\bintervencao de terceiros|\bdenunciacao da lide|\bchamamento ao processo|\bassistencia\b|"
       r"\bamicus curiae|\bsentenca\b|\bcoisa julgada|\bapelacao|\bagravo de instrumento|\bembargos de declaracao|"
       r"\brecurso especial|\brecurso extraordinario|\bcumprimento de sentenca|\bexecucao de titulo|\bpenhora|"
       r"\bembargos a execucao|\bprocedimento comum|\baudiencia de conciliacao|\bjuizo competente|\bcompetencia\b.*\bjuizo|"
       r"\bacao rescisoria|\bincidente de resolucao de demandas|\birdr\b|\bprecedente|\bhonorarios|\bpartes?\b.*\bprocesso",
       None),
    _d("direito_penal", "Direito Penal", "direito", r"direito penal( militar)?",
       r"\bcodigo penal|\bcrime\b|\bcrimes\b|\bdelito|\btipicidade|\bilicitude|\bantijuridic|\bculpabilidade|"
       r"\bdolo\b|\bdolos[oa]\b|\bculpos[oa]\b|\btentativa\b|\bconsumacao|\barrependimento (eficaz|posterior)|"
       r"\bdesistencia voluntaria|\blegitima defesa|\bestado de necessidade|\bimputabilidade|\binimputavel|"
       r"\bconcurso de (pessoas|crimes|agentes)|\bconcurso (material|formal)|\bcrime continuado|\bdosimetria|"
       r"\bpena privativa|\breclusao|\bdetencao\b|\bregime (fechado|semiaberto|aberto)|\bsursis|\blivramento condicional|"
       r"\bextincao da punibilidade|\bhomicidio|\bfurto|\broubo\b|\bestelionato|\bextorsao|\breceptacao|\bpeculato|"
       r"\bcorrupcao (passiva|ativa)|\bconcussao|\bprevaricacao|\blatrocinio|\bestupro|\btrafico de drogas|"
       r"\blei de drogas|\blei maria da penha|\bcrime hediondo|\breincidencia|\bprincipio da insignificancia",
       None),
    _d("direito_processual_penal", "Direito Processual Penal", "direito", r"direito processual penal( militar)?|processo penal",
       r"\bcodigo de processo penal|\bcpp\b|\binquerito policial|\bdenuncia\b|\bqueixa crime|\bacao penal|"
       r"\bprisao (em flagrante|preventiva|temporaria)|\bflagrante\b|\baudiencia de custodia|\bliberdade provisoria|"
       r"\bfianca\b.*\b(delegado|juiz|crime)|\bmedidas cautelares diversas|\btribunal do juri|\bjuri\b|\bpronuncia|"
       r"\bimpronuncia|\babsolvicao sumaria|\bhabeas corpus|\brevisao criminal|\bacordo de nao persecucao|"
       r"\bcadeia de custodia|\bjuiz das garantias|\bprova ilicita|\binterceptacao telefonica|\bcolaboracao premiada|"
       r"\bcompetencia\b.*\b(crime|criminal)|\bmuneus? publico|\bassistente de acusacao|\bacusado|\breu\b",
       None),
    _d("direito_trabalho", "Direito do Trabalho", "direito",
       r"direito (individual |coletivo |constitucional )?do trabalho|legislacao trabalhista",
       r"\bclt\b|\bconsolidacao das leis do trabalho|\bempregad[oa]\b|\bempregador|\bcontrato de trabalho|"
       r"\bjornada de trabalho|\bhoras extras|\bhora extra|\badicional (noturno|de insalubridade|de periculosidade)|"
       r"\bferias\b|\bdecimo terceiro|\baviso previo|\bjusta causa|\bfgts\b|\brescisao\b.*\btrabalh|"
       r"\bsalario\b|\bremuneracao\b.*\bempregad|\bterceirizacao|\bconvencao coletiva|\bacordo coletivo|"
       r"\bsindicato|\bgreve\b|\bestabilidade (provisoria|da gestante)|\bcipa\b|\breforma trabalhista|\bteletrabalho",
       r"\btrabalho\b"),
    _d("direito_processual_trabalho", "Direito Processual do Trabalho", "direito", r"direito processual do trabalho|processo do trabalho",
       r"\breclamacao trabalhista|\breclamante|\breclamad[oa]\b|\bjustica do trabalho|\bvara do trabalho|"
       r"\brecurso ordinario|\brecurso de revista|\bagravo de peticao|\bdeposito recursal|\btst\b|\btrt\b|"
       r"\brito sumarissimo|\bdissidio coletivo|\bexecucao trabalhista|\bjus postulandi"),
    _d("direito_tributario", "Direito Tributário", "direito", r"direito tributario|legislacao tributaria",
       r"\bctn\b|\bcodigo tributario|\btributo|\btributari|\bimposto|\btaxa\b.*\b(poder de policia|servico)|"
       r"\bcontribuicao de melhoria|\bcontribuic(ao|oes) (sociais|especiais)|\bfato gerador|\bbase de calculo|"
       r"\baliquota|\bsujeito passivo|\bcontribuinte\b|\bresponsavel tributario|\blancamento\b|\bcredito tributario|"
       r"\bisencao|\bimunidade|\banistia|\bremissao|\bcompensacao tributaria|\bexecucao fiscal|\bdivida ativa|"
       r"\bicms\b|\biss\b|\biptu\b|\bipva\b|\bitcmd|\bitbi\b|\bipi\b|\birpj|\bcsll|\bpis\b|\bcofins|\bsimples nacional|"
       r"\banterioridade|\blegalidade tributaria|\bconfisco",
       r"fiscal|tribut|fazenda"),
    _d("direito_financeiro", "Direito Financeiro", "direito", r"direito financeiro",
       r"\blei de responsabilidade fiscal|\blrf\b|\blei 4 320|\bprecatorio|\bdivida publica|\boperacao de credito|"
       r"\breceita corrente liquida|\blimite de gastos com pessoal|\brenuncia de receita|\btransferencias voluntarias"),
    _d("direito_empresarial", "Direito Empresarial", "direito", r"direito (empresarial|comercial)",
       r"\bempresari[oa]\b|\bsociedade (limitada|anonima|simples|em comandita|em nome coletivo|empresaria)|"
       r"\bacionista|\bacoes\b.*\bcompanhia|\bassembleia geral|\bconselho de administracao|\bquotas?\b|\bcotista|"
       r"\bfalencia|\brecuperacao (judicial|extrajudicial)|\btitulos? de credito|\bcheque\b|\bnota promissoria|"
       r"\bduplicata|\bletra de cambio|\bendosso|\baval\b|\bprotesto\b|\bnome empresarial|\bestabelecimento empresarial|"
       r"\btrespasse|\bpropriedade industrial|\bmarca\b.*\b(registro|inpi)|\bpatente|\bmicroempresa"),
    _d("direito_consumidor", "Direito do Consumidor", "direito", r"direito do consumidor",
       r"\bcodigo de defesa do consumidor|\bcdc\b|\bconsumidor|\bfornecedor|\brelacao de consumo|\bvicio do produto|"
       r"\bfato do produto|\bfato do servico|\bpublicidade enganosa|\bpublicidade abusiva|\bpratica abusiva|"
       r"\bclausula abusiva|\bdireito de arrependimento|\brecall\b|\bprocon"),
    _d("direito_ambiental", "Direito Ambiental", "direito", r"direito ambiental|legislacao ambiental",
       r"\bmeio ambiente|\bambiental|\blicenciamento ambiental|\bestudo de impacto ambiental|\beia\b|\brima\b|"
       r"\bunidade[s]? de conservacao|\bsnuc\b|\barea de preservacao permanente|\breserva legal|\bcodigo florestal|"
       r"\bconama|\bibama|\bcrimes ambientais|\bpoluidor pagador|\bresiduos solidos|\brecursos hidricos",
       r"ambiental|meio ambiente"),
    _d("direito_eleitoral", "Direito Eleitoral", "direito", r"direito eleitoral",
       r"\beleitoral|\bjustica eleitoral|\btse\b|\btre\b|\bcandidat|\binelegibil|\bpartido politico|\bpropaganda eleitoral|"
       r"\bdiplomacao|\bprestacao de contas de campanha|\bficha limpa|\bcoligac|\bquociente eleitoral"),
    _d("direito_previdenciario", "Direito Previdenciário", "direito", r"direito previdenciario|legislacao previdenciaria",
       r"\bprevidencia social|\bprevidenciari|\bregime geral|\brgps\b|\brpps\b|\binss\b|\bsegurado|\bdependente[s]?\b.*\bsegurad|"
       r"\baposentadoria|\bauxilio (doenca|acidente|reclusao)|\bbeneficio por incapacidade|\bpensao por morte|"
       r"\bsalario de contribuicao|\bsalario de beneficio|\bcarencia\b|\bperiodo de graca|\bseguridade social|\bloas\b|"
       r"\bbeneficio de prestacao continuada"),
    _d("direitos_humanos", "Direitos Humanos", "direito", r"direitos humanos( e direitos humanos)?",
       r"\bdireitos humanos|\bdeclaracao universal|\bconvencao americana|\bpacto de sao jose|\bcorte interamericana|"
       r"\bcomissao interamericana|\bsistema interamericano|\bpacto internacional|\bonu\b.*\bdireitos|\btortura|"
       r"\bgeracoes de direitos|\bdignidade da pessoa humana|\bcontrole de convencionalidade|\bigualdade racial|"
       r"\bpovos indigenas|\bquilombola|\bdiscriminacao"),
    _d("direito_crianca_adolescente", "Direito da Criança e do Adolescente", "direito",
       r"direito da crianca( do adolescente)?( e do( jovem)?)?|estatuto da crianca e d[oa] adolescen[a-z]+|eca",
       r"\bestatuto da crianca|\beca\b|\bcrianca|\badolescente|\bato infracional|\bmedida socioeducativa|"
       r"\binternacao\b.*\badolescente|\bconselho tutelar|\bguarda\b.*\bcrianca|\btutela\b.*\bcrianca|\badocao|"
       r"\bacolhimento (institucional|familiar)|\bsinase|\bprotecao integral"),
    _d("direito_internacional", "Direito Internacional", "direito", r"direito internacional( publico| privado| e comunitario)?",
       r"\btratado internacional|\bconvencao de viena|\bdireito internacional|\bcorte internacional|\bimunidade de jurisdicao|"
       r"\bextradicao|\bhomologacao de sentenca estrangeira|\bcarta rogatoria|\bmercosul|\buniao europeia|"
       r"\borganizacao mundial do comercio|\bomc\b|\basilo\b|\brefugiad|\bnacionalidade\b.*\bestrangeir"),
    _d("direito_notarial_registral", "Direito Notarial e Registral", "direito", r"direito notarial( e registral)?|registros publicos",
       r"\btabeli|\bnotari|\bregistrador|\bregistro de imoveis|\bregistro civil|\bcartorio|\bserventia|\bescritura publica|"
       r"\bmatricula do imovel|\bprotesto de titulos|\blei 6 015|\blei 8 935|\bemolumento",
       r"cartorio|notarial|registral"),
    _d("direito_digital", "Direito Digital", "direito", r"direito digital",
       r"\bmarco civil da internet|\blgpd\b|\blei geral de protecao de dados|\bdados pessoais|\bcontrolador\b.*\bdados|"
       r"\bencarregado\b.*\bdados|\bautoridade nacional de protecao de dados|\banpd\b|\bprovedor de aplicacao"),
    _d("etica_filosofia_direito", "Ética e Filosofia do Direito", "direito",
       r"etica( profissional| no servico publico| e (legislacao|disciplina))?|filosofia do direito|estatuto da advocacia",
       r"\bcodigo de etica|\betica profissional|\bestatuto da advocacia|\boab\b|\badvogad|\bsigilo profissional|"
       r"\bhonorarios advocaticios|\binfracao disciplinar|\bconduta etica|\bservidor\b.*\betica|\bkelsen|\bdworkin|"
       r"\balexy|\bjusnaturalismo|\bpositivismo juridico|\bhermeneutica|\bteoria do direito|\bfilosofia do direito|"
       r"\bconflito de interesses|\bnepotismo"),
    _d("legislacao_especifica", "Legislação Específica/Institucional", "direito",
       r"legislacao( institucional| especifica| estadual| municipal| aplicada| pertinente| do [a-z ]+| de [a-z ]+)?|"
       r"lei organica( do [a-z ]+| de [a-z ]+)?|estatuto dos servidores( [a-z ]+)?|regimento interno",
       r"\blei organica|\bregimento interno|\bestatuto dos (servidores|funcionarios|policiais)|\blei complementar estadual|"
       r"\blei estadual|\blei municipal|\bassembleia legislativa|\bcamara municipal|\btribunal de justica\b.*\borganizacao"),
    _d("legislacao_educacional", "Legislação Educacional", "educacao",
       r"legislacao (educacional|da educacao)|politicas educacionais",
       r"\bldb\b|\blei de diretrizes e bases|\bbncc\b|\bbase nacional comum curricular|\bplano nacional de educacao|"
       r"\bpne\b|\bfundeb|\bconselho (nacional|municipal|estadual) de educacao|\beducacao basica\b.*\blei|"
       r"\bdiretrizes curriculares nacionais|\bgestao democratica|\bprojeto politico pedagogico|\bppp\b"),
    _d("seguranca_publica", "Segurança Pública e Legislação Policial", "direito",
       r"seguranca publica|legislacao (policial|militar|de transito)|direito militar|policiamento",
       r"\bpolicia militar|\bpolicial militar|\bpolicia civil|\bpolicia ostensiva|\buso (progressivo|diferenciado) da forca|"
       r"\babordagem|\bpolicia comunitaria|\bregulamento disciplinar|\bhierarquia e disciplina|\btransgressao disciplinar|"
       r"\bcodigo de transito|\bctb\b|\binfracao de transito|\bestatuto do desarmamento|\bporte de arma|\bsusp\b"),
    # ---------------------------------------------------------------- educação
    _d("pedagogia", "Pedagogia e Didática", "educacao",
       r"pedagogia|didatica|fundamentos da educacao|conhecimentos pedagogicos|praticas pedagogicas|educacao( especial| inclusiva)?",
       r"\bdidatic|\bpedagogic|\bensino aprendizagem|\bprocesso de ensino|\bavaliacao (formativa|diagnostica|somativa)|"
       r"\bcurriculo|\bplanejamento (de ensino|escolar)|\bplano de aula|\bpiaget|\bvygotsky|\bvigotski|\bpaulo freire|"
       r"\bwallon|\bemilia ferreiro|\bzona de desenvolvimento proximal|\bconstrutivis|\bsociointeracion|\bletramento|"
       r"\balfabetizacao|\beducacao inclusiva|\beducacao especial|\batendimento educacional especializado|\baee\b|"
       r"\bestudantes\b|\balunos\b|\bprofessor[a]?\b.*\b(turma|aula|escola)|\bsala de aula|\bescola\b|"
       r"\bmetodologias ativas|\binterdisciplinar|\bproposta pedagogica|\bcoordenacao pedagogica",
       r"pedagog|professor i\b|professor de educacao basica|orientador educacional|supervisor escolar"),
    # ---------------------------------------------------------------- saúde
    _d("saude_publica", "Saúde Pública e SUS", "saude", r"saude publica|sus|politicas de saude|saude coletiva|legislacao do sus",
       r"\bsus\b|\bsistema unico de saude|\blei 8 080|\blei 8 142|\batencao (basica|primaria)|\bestrategia saude da familia|"
       r"\besf\b|\bvigilancia (epidemiologica|sanitaria)|\bnotificacao compulsoria|\bepidemiolog|"
       r"\bprevalencia|\bconselho de saude|\bconferencia de saude|\bregionalizacao|\bpnab\b",
       r"agente comunitario|sanitarista"),
    _d("medicina", "Medicina", "saude", r"medicina|clinica medica|conhecimentos medicos",
       r"\bpaciente|\bdiagnostico|\bsintoma|\bdoenca|\bsindrome|\binfeccao|\bfarmaco|"
       r"\bexame (fisico|clinico|laboratorial)|\bpressao arterial|\bhipertensao|\bdiabetes|\binsuficiencia|"
       r"\bantibiotic|\bcirurgia|\bpos operatorio|\bfratura|\bneoplasia|\bcancer|\bgestante|\bpediatri|\bobstetri|"
       r"\bcardiac|\bpulmonar|\brenal\b|\bhepatic|\bmiocardio|\bavc\b|\bsepse",
       r"medic[oa]\b|medicina|clinico geral|cirurgiao|psiquiatra|pediatra|anestesiolog|cardiolog|ginecolog|ortoped"),
    _d("enfermagem", "Enfermagem", "saude", r"enfermagem",
       r"\benfermagem|\benfermeir|\btecnico de enfermagem|\bsae\b|\bsistematizacao da assistencia|\bcuidados de enfermagem|"
       r"\bcurativo|\bpuncao venosa|\bsonda (vesical|nasogastrica)|\bcofen\b|\bcoren\b|\bescala de (braden|glasgow)|"
       r"\blesao por pressao|\bsinais vitais|\badministracao de medicamentos|\bbiosseguranca|\besterilizacao",
       r"enferm"),
    _d("psicologia", "Psicologia", "saude", r"psicologia",
       r"\bpsicolog|\bpsicoterap|\bpsicanalise|\bfreud|\blacan|\bwinnicott|\bskinner|\bcomportamental|\bcognitiv|"
       r"\bpsicodiagnostic|\bavaliacao psicologica|\bteste projetivo|\bsaude mental|\bcaps\b|\breforma psiquiatrica|"
       r"\btranstorno (de ansiedade|depressivo|bipolar|do espectro)|\bdsm\b|\bcid 1[01]",
       r"psicolog"),
    _d("servico_social", "Serviço Social", "saude", r"servico social",
       r"\bassistente social|\bservico social|\bassistencia social|\bsuas\b|\bcras\b|\bcreas\b|\bloas\b|"
       r"\bcodigo de etica do assistente|\bquestao social|\bpolitica de assistencia|\bbolsa familia|\bcadunico",
       r"assistente social|servico social"),
    _d("nutricao", "Nutrição", "saude", r"nutricao",
       r"\bnutricion|\bnutricao|\bdieta\b|\bdietetic|\bcaloria|\bmacronutriente|\bmicronutriente|\bimc\b|"
       r"\bestado nutricional|\balimentacao escolar|\bpnae\b|\bunidade de alimentacao", r"nutricion"),
    _d("farmacia", "Farmácia", "saude", r"farmacia|farmacologia",
       r"\bfarmacia|\bfarmaceutic|\bfarmacocinetic|\bfarmacodinamic|\bassistencia farmaceutica|\bdispensacao|"
       r"\bmedicamento generico|\banvisa\b.*\bmedicament|\bboas praticas de manipulacao", r"farmac"),
    _d("odontologia", "Odontologia", "saude", r"odontologia",
       r"\bodontolog|\bdente[s]?\b|\bdentari|\bcarie|\bperiodont|\bendodont|\bortodont|\bprotese dentaria|\bgengiv",
       r"odontolog|dentista|cirurgiao dentista"),
    _d("fisioterapia", "Fisioterapia", "saude", r"fisioterapia",
       r"\bfisioterap|\bcinesioterap|\breabilitacao motora|\bamplitude de movimento|\beletroterap|\bmarcha\b",
       r"fisioterap"),
    _d("educacao_fisica", "Educação Física", "saude", r"educacao fisica",
       r"\beducacao fisica|\btreinamento (fisico|esportivo)|\batividade fisica|\bmodalidade esportiva|\besporte[s]?\b|"
       r"\bcapacidades fisicas|\bpsicomotricidade|\bjogos? (cooperativos|pre desportivos)|\bdanca\b|\bginastica",
       r"educacao fisica"),
    # ---------------------------------------------------------------- áreas técnicas
    _d("engenharia", "Engenharia", "tecnicas", r"engenharia( [a-z ]+)?",
       r"\bconcreto armado|\bviga\b|\bpilar\b|\blaje\b|\bfundacao (rasa|profunda)|\bestaca|\bsolo\b.*\b(compactacao|"
       r"recalque)|\bpavimento|\bpavimentacao|\basfalt|\bdrenagem|\bhidraulic|\bsaneamento|\btopografi|\borcamento de obra|"
       r"\bbdi\b|\bsinapi|\bnbr \d|\babnt|\bresistencia dos materiais|\bmomento fletor|\besforco cortante|\btensao\b.*\b(mpa|normal)|"
       r"\bcircuito eletrico|\btransformador|\bmotor eletrico|\btermodinamica|\bvazao|\bperda de carga|\bestrutura metalica",
       r"engenh"),
    _d("arquitetura", "Arquitetura e Urbanismo", "tecnicas", r"arquitetura( e urbanismo)?|urbanismo",
       r"\barquitet|\burbanis|\bplano diretor|\bestatuto da cidade|\bzoneamento|\bconforto (termico|ambiental)|"
       r"\bacessibilidade\b.*\bnbr 9050|\bnbr 9050|\bpatrimonio historico|\bprojeto arquitetonico|\bparcelamento do solo",
       r"arquitet|urbanis"),
    _d("seguranca_trabalho", "Segurança do Trabalho", "tecnicas", r"seguranca do trabalho|saude e seguranca do trabalho",
       r"\bnr \d|\bnorma regulamentadora|\bepi\b|\bequipamento de protecao individual|\bcipa\b|\bppra\b|\bpgr\b|"
       r"\bpcmso|\bacidente de trabalho|\binsalubridade|\bpericulosidade|\bergonomi|\bspda\b",
       r"seguranca do trabalho"),
    _d("agropecuaria", "Ciências Agrárias e Veterinárias", "tecnicas",
       r"defesa (sanitaria|agropecuaria)( [a-z ]+)?|agronomia|medicina veterinaria|zootecnia|ciencias agrarias",
       r"\bagropecuari|\bagronom|\bveterinari|\bpraga|\bdefensivo agricola|\bagrotoxico|\bfitossanit|\bcultura agricola|"
       r"\bsolo\b.*\b(adubacao|calagem)|\badubacao|\bsementes?\b|\brebanho|\bbovin|\bsuin|\baves\b|\bfebre aftosa|"
       r"\bbrucelose|\btuberculose bovina|\binfluenza aviaria|\bsanidade animal|\binspecao de produtos de origem animal|"
       r"\bmapa\b.*\bagricultura|\bzoonose|\babate\b|\bgado\b|\bvacinacao\b.*\banimais",
       r"agropecuari|agronom|veterinari|zootecn|defesa sanitaria"),
    _d("comunicacao", "Comunicação Social", "tecnicas",
       r"comunicacao( social| institucional)?|jornalismo|publicidade( e propaganda)?|relacoes publicas|cerimonial( e protocolo)?|marketing",
       r"\bjornalis|\bnoticia|\breportagem|\bpauta\b|\blead\b|\bassessoria de imprensa|\bpublicidade\b|\bpropaganda\b|"
       r"\bcampanha publicitaria|\bmarketing|\brelacoes publicas|\bcerimonial|\bprotocolo\b.*\b(precedencia|autoridades)|"
       r"\bordem de precedencia|\bredes sociais|\bcomunicacao (organizacional|institucional|publica)|\bmidia",
       r"jornalis|publicidade|relacoes publicas|cerimonial|comunicacao social|marketing"),
    _d("artes_design", "Artes, Design e Audiovisual", "tecnicas", r"artes?( visuais)?|design( grafico)?|audiovisual|fotografia",
       r"\bdesign\b|\btipografi|\bcomposicao visual|\bpaleta de cores|\bcmyk|\brgb\b|\bphotoshop|\billustrator|"
       r"\bfotograf|\bdiafragma|\bobturador|\bobjetiva\b.*\b(mm|lente)|\benquadramento|\bcinegraf|\bmontagem\b|"
       r"\baudio\b|\bmicrofone|\bmixagem|\bhistoria da arte|\bmodernismo|\bbarroco|\brenascimento|\bmusica\b",
       r"\bartes?\b|design|fotograf|cinegraf|audio|audioeditor"),
]
POR_ID = {d.id: d for d in DISCIPLINAS}
_ROTULOS = [(re.compile(rf"(?:{d.rotulo})"), d.id) for d in DISCIPLINAS]
_TERMOS = [(re.compile(d.termos), d.id) for d in DISCIPLINAS if d.termos]
_CARGOS = [(re.compile(d.cargo), d.id) for d in DISCIPLINAS if d.cargo]

# Rótulos que não dizem a disciplina: o conteúdo decide
GENERICOS = re.compile(
    r"conhecimentos? (especificos?|gerais|basicos|tecnicos|profissionais|complementares|comuns|do cargo|da area)"
    r"( [a-z ]+)?|conhecimentos|objetiva p\d.*|prova objetiva.*|parte (geral|especifica)|bloco [a-z0-9 ]+|modulo [a-z0-9 ]+")
# Cargos jurídicos e policiais: "Conhecimentos Específicos" desses cargos é legislação de várias
# áreas do Direito; o cargo não diz qual, então a subárea fica com o texto (e vai para revisão)
CARGO_JURIDICO = re.compile(
    r"\bjuiz|\bjuiza|\bmagistrad|\bprocurador|\bpromotor|\bdefensor|\badvogad|\bdelegado|\boficial de justica|"
    r"\banalista judiciari|\btecnico judiciari|\bjuridic|\bdireito\b|\bnotari|\bregistr|\bcartorio|\btabeli|\bdefensoria|"
    r"\bpm\b|\bpolicia|\bpolicial|\bsoldado|\bcabo\b|\bsargento|\bbombeiro|\bguarda (civil|municipal)|\bagente penitenciari")

# Lei citada -> disciplina (pelos identificadores do detector de normas do projeto)
NORMA_DISCIPLINA = {
    "Lei 10.406/2002": "direito_civil", "Lei 13.105/2015": "direito_processual_civil",
    "Decreto-Lei 2.848/1940": "direito_penal", "Decreto-Lei 3.689/1941": "direito_processual_penal",
    "Decreto-Lei 1.001/1969": "seguranca_publica", "Decreto-Lei 1.002/1969": "seguranca_publica",
    "Lei 8.078/1990": "direito_consumidor", "Lei 9.503/1997": "seguranca_publica",
    "Decreto-Lei 5.452/1943": "direito_trabalho", "Lei 5.172/1966": "direito_tributario",
    "Lei 8.069/1990": "direito_crianca_adolescente", "Lei 8.906/1994": "etica_filosofia_direito",
    "Lei 10.826/2003": "seguranca_publica", "Lei 8.112/1990": "direito_administrativo",
    "Decreto-Lei 4.657/1942": "direito_civil", "Lei 7.210/1984": "direito_penal",
    "Lei 8.429/1992": "direito_administrativo", "Lei 14.133/2021": "direito_administrativo",
    "Lei 8.666/1993": "direito_administrativo", "Lei 9.784/1999": "direito_administrativo",
    "LC 101/2000": "direito_financeiro", "Lei 4.320/1964": "direito_financeiro",
    "Lei 12.527/2011": "direito_administrativo", "Lei 13.709/2018": "direito_digital", "Lei 12.965/2014": "direito_digital",
    "LC 35/1979": "legislacao_especifica", "Lei 11.340/2006": "direito_penal", "Lei 11.343/2006": "direito_penal",
    "Lei 13.869/2019": "direito_penal", "Lei 9.099/1995": "direito_processual_penal", "Lei 8.072/1990": "direito_penal",
    "Lei 9.455/1997": "direito_penal", "Lei 7.716/1989": "direito_penal", "Lei 12.850/2013": "direito_processual_penal",
    "Lei 9.296/1996": "direito_processual_penal", "Lei 13.964/2019": "direito_penal",
    "Lei 12.594/2012": "direito_crianca_adolescente", "Lei 14.344/2022": "direito_crianca_adolescente",
    "Lei 8.245/1991": "direito_civil", "Lei 6.015/1973": "direito_notarial_registral", "Lei 8.935/1994": "direito_notarial_registral",
    "Lei 7.347/1985": "direito_processual_civil", "Lei 12.016/2009": "direito_processual_civil",
    "Lei 11.101/2005": "direito_empresarial", "Lei 14.112/2020": "direito_empresarial", "Lei 9.492/1997": "direito_notarial_registral",
    "Lei 8.213/1991": "direito_previdenciario", "Lei 8.212/1991": "direito_previdenciario",
    "Lei 6.938/1981": "direito_ambiental", "Lei 9.605/1998": "direito_ambiental", "Lei 12.651/2012": "direito_ambiental",
    "Lei 9.394/1996": "legislacao_educacional", "Lei 13.005/2014": "legislacao_educacional",
    "Lei 8.080/1990": "saude_publica", "Lei 8.142/1990": "saude_publica", "Lei 8.742/1993": "servico_social",
    "Lei 9.504/1997": "direito_eleitoral", "Lei 4.737/1965": "direito_eleitoral", "LC 64/1990": "direito_eleitoral",
    "Lei 10.257/2001": "arquitetura", "Lei 6.766/1979": "arquitetura", "Lei 13.019/2014": "administracao",
    "DUDH/1948": "direitos_humanos", "Lei 10.741/2003": "direitos_humanos", "Lei 13.146/2015": "direitos_humanos",
    "Lei 12.288/2010": "direitos_humanos",
}

# ------------------------------------------------------------------ rótulos
def _limpo(texto):
    t = normalizar(texto)
    t = re.sub(r"^(nocoes|nocao|conhecimentos|conhecimento) (basicos |basicas )?(de|sobre) ", "", t)
    while True:                     # rótulo cortado na quebra de linha: "... do Adolescente e do"
        curto = re.sub(r"\s*\b(de|do|da|dos|das|e|a|o)$", "", t).strip()
        if curto == t:
            return t
        t = curto


def _um_rotulo(t):
    if not t:
        return None
    for rx, did in _ROTULOS:
        if rx.fullmatch(t):
            return did
    return None


def canonizar_rotulo(raw):
    """Rótulo do PDF -> ('generico', []) | ('especifico', [id]) | ('composto', [id, id...]) | ('desconhecido', [])."""
    if not raw or not raw.strip():
        return "generico", []
    t = _limpo(raw)
    if GENERICOS.fullmatch(t):
        return "generico", []
    unico = _um_rotulo(t)
    if unico:
        return "especifico", [unico]
    # composto: "direito civil e processual civil", "historia e geografia de rondonia",
    # "direito administrativo e constitucional", "contabilidade e orcamento publico"
    partes = [p.strip() for p in re.split(r",| e ", t) if p.strip()]
    if len(partes) > 1:
        prefixo = partes[0].split()[0] if partes[0].startswith(("direito", "direitos")) else ""
        ids = []
        for p in partes:
            did = _um_rotulo(p) or (prefixo and _um_rotulo(f"direito {p}"))
            if did and did not in ids:
                ids.append(did)
        if ids:
            return ("especifico" if len(ids) == 1 else "composto"), ids
    return "desconhecido", []


def disciplinas_do_cargo(nome_cargo):
    """Disciplinas que o nome do cargo indica (para 'Conhecimentos Específicos'), ou ['@direito']."""
    t = normalizar(nome_cargo or "")
    ids = [did for rx, did in _CARGOS if rx.search(t)]
    if not ids and CARGO_JURIDICO.search(t):
        return ["@direito"]
    return ids


# ------------------------------------------------------------------ conteúdo
def pontuar(enunciado, alternativas, texto_apoio=None, normas=()):
    """{disciplina_id: pontos} pelo vocabulário da questão e pelas leis citadas."""
    corpo = normalizar(" ".join([enunciado or "", *(alternativas or {}).values()]))
    pontos = {}
    for rx, did in _TERMOS:
        achados = {m.group(0) for m in rx.finditer(corpo)}
        if achados:
            pontos[did] = sum(2 if " " in a.strip() else 1 for a in achados)
    if texto_apoio and pontos.get("lingua_portuguesa"):
        pontos["lingua_portuguesa"] += 2       # gramática/interpretação sobre um texto-base
    for ident in normas:
        did = NORMA_DISCIPLINA.get(ident)
        if did:
            pontos[did] = pontos.get(did, 0) + 3
    return pontos


def _normas_citadas(enunciado, alternativas):
    from ..core import extrator_fgv as _fgv     # detector de normas do projeto (reuso)
    from .texto_juridico import sem_siglas, siglas_alheias
    texto = " ".join([enunciado or "", *(alternativas or {}).values()])
    texto = sem_siglas(texto, siglas_alheias(texto))        # "CPC 01" contábil não é o Código de Processo Civil
    return [n["identificacao"] for n in _fgv.identificar_leis(texto)]


@dataclass
class Decisao:
    disciplina_id: str | None
    status: str                  # ok | revisar
    confianca: float
    origem: str
    motivos: list
    alternativa: str | None = None


# Limiares calibrados no banco real (FGV, 819 questões com cabeçalho específico e conferido): o
# vocabulário sozinho acerta ~62% da disciplina exata e ~87% do grupo (Direito, Saúde...), e a lei
# citada sozinha, 42%. Por isso o texto NUNCA decide sozinho: ele confirma ou contesta o
# cabeçalho/cargo e, sem eles, só deixa uma sugestão para quem for revisar.
SUGESTAO_MIN = 3      # pontos para a sugestão ser "forte" (o status continua 'revisar')
MARGEM_MIN = 2        # vantagem sobre a 2ª disciplina para a sugestão ser "forte"
CONTRA_FORTE = 6      # texto de outro grupo que contesta o cabeçalho/cargo (que não aparece no texto)
DESEMPATE_MIN = 3     # vantagem para escolher entre as partes de um cabeçalho composto
LACUNA_MAX = 3        # nº de questões indecisas que as vizinhas podem preencher
BLOCO_MIN = 6         # bloco de cabeçalho a partir deste tamanho...
CONFIRMACAO_MIN = 0.4  # ...com menos que esta fração confirmada pelo texto é suspeito


def _ranking(pontos, restringir=None):
    itens = [(p, did) for did, p in pontos.items() if restringir is None or did in restringir]
    itens.sort(reverse=True)
    p1, d1 = itens[0] if itens else (0, None)
    p2, d2 = itens[1] if len(itens) > 1 else (0, None)
    return p1, d1, p2, d2


def _sugestao(pontos, restringir=None, motivo=None):
    """Só o texto: sempre 'revisar'; a confiança diz se a sugestão é forte."""
    p1, d1, p2, d2 = _ranking(pontos, restringir)
    extra = [motivo] if motivo else []
    if not d1:
        return Decisao(None, "revisar", 0.0, "nenhuma", ["nenhum vocabulário reconhecido", *extra])
    forte = p1 >= SUGESTAO_MIN and p1 - p2 >= MARGEM_MIN
    return Decisao(d1, "revisar", 0.6 if forte else 0.35, "conteudo",
                   [f"só pelo texto: {d1}={p1}, 2ª {d2 or '-'}={p2}", *extra], d2)


def _contesta(pontos, alvo):
    """O texto aponta forte para outro grupo e não traz nada de `alvo`? Devolve a disciplina."""
    p1, d1, _, _ = _ranking(pontos)
    if (d1 and d1 != alvo and p1 >= CONTRA_FORTE and pontos.get(alvo, 0) == 0
            and POR_ID[d1].grupo != POR_ID[alvo].grupo):
        return d1
    return None


def decidir(disciplina_raw, cargos, pontos):
    """Decisão para uma questão isolada (as vizinhas entram depois, em `suavizar`)."""
    tipo, ids = canonizar_rotulo(disciplina_raw)

    if tipo == "especifico":
        r = ids[0]
        if pontos.get(r, 0) > 0:
            return Decisao(r, "ok", 0.97, "cabecalho", [f"cabeçalho '{disciplina_raw}' confirmado pelo texto"])
        outra = _contesta(pontos, r)
        if outra:     # o cabeçalho se propaga pela página e às vezes erra de seção
            return Decisao(outra, "revisar", 0.6, "conteudo",
                           [f"cabeçalho '{disciplina_raw}', mas o texto indica {outra} ({pontos[outra]} pontos)"], r)
        return Decisao(r, "ok", 0.9, "cabecalho", [f"cabeçalho '{disciplina_raw}' (texto neutro)"])

    if tipo == "composto":
        p1, d1, p2, d2 = _ranking(pontos, set(ids))
        if d1 and p1 - p2 >= DESEMPATE_MIN:
            return Decisao(d1, "ok", 0.85, "cabecalho+conteudo",
                           [f"cabeçalho composto '{disciplina_raw}'; texto: {d1}={p1}, {d2 or '-'}={p2}"])
        escolhida = d1 if d1 and p1 > p2 else ids[0]
        return Decisao(escolhida, "revisar", 0.5, "cabecalho",
                       [f"cabeçalho composto '{disciplina_raw}' e o texto não desempata"],
                       next(i for i in ids if i != escolhida))

    # rótulo genérico ("Conhecimentos Específicos"), ausente ou não catalogado: o cargo indica
    extra = f"rótulo não catalogado: '{disciplina_raw}'" if tipo == "desconhecido" else None
    sugeridos = list(dict.fromkeys(x for c in cargos for x in disciplinas_do_cargo(c)))
    if sugeridos == ["@direito"]:
        juridicas = {d.id for d in DISCIPLINAS if d.juridica}
        return _sugestao(pontos, juridicas, "cargo jurídico: a subárea do Direito vem só do texto")
    sugeridos = [s for s in sugeridos if s != "@direito"]
    if len(sugeridos) == 1:
        alvo = sugeridos[0]
        outra = _contesta(pontos, alvo)
        if outra:
            return Decisao(outra, "revisar", 0.5, "conteudo",
                           [f"o cargo ({', '.join(cargos)}) indica {alvo}, mas o texto indica {outra}"], alvo)
        if pontos.get(alvo, 0) > 0:
            return Decisao(alvo, "ok", 0.9, "cargo",
                           [f"conhecimentos específicos do cargo ({', '.join(cargos)}), confirmado pelo texto"])
        return Decisao(alvo, "revisar", 0.7, "cargo",
                       [f"o cargo ({', '.join(cargos)}) indica {alvo}; o texto não confirma"])
    return _sugestao(pontos, set(sugeridos) or None, extra)


def _ancora(d):
    return d.status == "ok" and d.origem in ("cabecalho", "cabecalho+conteudo", "cargo")


def suavizar(decisoes, pontos):
    """A banca agrupa as questões por disciplina. Uma sequência curta (até LACUNA_MAX) de questões
    indecisas entre duas âncoras 'ok' da MESMA disciplina herda essa disciplina, se o texto de cada
    uma não aponta forte para outra área."""
    saida = list(decisoes)
    i = 0
    while i < len(decisoes):
        if decisoes[i].status != "revisar":
            i += 1
            continue
        j = i
        while j < len(decisoes) and decisoes[j].status == "revisar":
            j += 1
        if 0 < i and j < len(decisoes) and j - i <= LACUNA_MAX:
            a, b = decisoes[i - 1], decisoes[j]
            alvo = a.disciplina_id
            if _ancora(a) and _ancora(b) and alvo and alvo == b.disciplina_id:
                for k in range(i, j):
                    p1, d1, _, _ = _ranking(pontos[k])
                    if (d1 in (None, alvo) or pontos[k].get(alvo, 0) > 0 or p1 < SUGESTAO_MIN) \
                            and not _contesta(pontos[k], alvo):
                        saida[k] = Decisao(alvo, "ok", 0.8, "vizinhas",
                                           [f"entre questões de {alvo}", *decisoes[k].motivos],
                                           decisoes[k].disciplina_id)
        i = j
    return saida


def validar_blocos(rotulos, decisoes):
    """O erro típico do cabeçalho: o título da seção seguinte não foi lido e o anterior "vaza" para
    ela (medido: 201 questões de saúde sob "Raciocínio Lógico", 84 de agropecuária sob "Direito
    Constitucional"). Por isso o cabeçalho só vale sozinho quando o texto o CONFIRMA. Questão de texto
    neutro herda o cabeçalho só se estiver entre duas confirmadas do mesmo bloco ou colada a uma
    confirmada, e nunca num bloco grande em que o texto quase não confirma o rótulo."""
    saida = list(decisoes)
    i = 0
    while i < len(rotulos):
        j = i
        while j < len(rotulos) and rotulos[j] == rotulos[i]:
            j += 1
        confirmadas = [k for k in range(i, j) if decisoes[k].origem == "cabecalho" and decisoes[k].confianca >= 0.97]
        suspeito = j - i >= BLOCO_MIN and len(confirmadas) < CONFIRMACAO_MIN * (j - i)
        for k in range(i, j):
            d = decisoes[k]
            if d.status != "ok" or d.origem != "cabecalho" or d.confianca >= 0.97:
                continue
            entre = any(c < k for c in confirmadas) and any(c > k for c in confirmadas)
            colada = any(abs(c - k) <= 1 for c in confirmadas)
            if suspeito:
                motivo = (f"bloco de {j - i} questões sob '{rotulos[k]}' e só {len(confirmadas)} confirmadas "
                          "pelo texto: o título de outra seção pode não ter sido lido")
            elif not (entre or colada):
                motivo = f"o texto não confirma '{rotulos[k]}' e a questão não está entre questões que confirmam"
            else:
                continue
            saida[k] = Decisao(d.disciplina_id, "revisar", 0.5, "cabecalho", [*d.motivos, motivo])
        i = j
    return saida


# ------------------------------------------------------------------ banco
def garantir_tabela(con):
    con.executescript(ESQUEMA)
    con.executemany("INSERT OR REPLACE INTO disciplina (id, nome, grupo, juridica) VALUES (?,?,?,?)",
                    [(d.id, d.nome, d.grupo, int(d.juridica)) for d in DISCIPLINAS])


def _pontos_da_questao(item):
    enunciado, alternativas, apoio = item
    return pontuar(enunciado, alternativas, apoio, _normas_citadas(enunciado, alternativas))


def classificar_banco(caminho_db, refazer=True, log=print):
    """Classifica as questões caderno a caderno (para usar a ordem e o cargo). Devolve contagens."""
    con = sqlite3.connect(str(caminho_db))
    con.row_factory = sqlite3.Row
    garantir_tabela(con)
    ja = set() if refazer else {r[0] for r in con.execute(
        "SELECT questao_id FROM questao_disciplina WHERE versao=?", (VERSAO,))}
    questoes = {r["id"]: r for r in con.execute("SELECT id, enunciado, texto_apoio, disciplina_raw FROM questao")}
    alts = {}
    for r in con.execute("SELECT questao_id, ordem, texto FROM alternativa ORDER BY questao_id, ordem"):
        alts.setdefault(r["questao_id"], {})[chr(65 + r["ordem"])] = r["texto"]
    cadernos = {}
    for r in con.execute("""SELECT a.caderno_id, a.numero, a.questao_id, g.nome AS cargo FROM aplicacao a
                            JOIN caderno k ON k.id = a.caderno_id JOIN cargo g ON g.id = k.cargo_id
                            ORDER BY a.caderno_id, a.numero"""):
        cadernos.setdefault(r["caderno_id"], []).append(r)

    melhor = {}
    pendentes = list(dict.fromkeys(r["questao_id"] for linhas in cadernos.values()
                                   if not all(x["questao_id"] in ja for x in linhas) for r in linhas))
    cache_pontos = dict(zip(pendentes, mapear(_pontos_da_questao, [
        (questoes[i]["enunciado"], alts.get(i, {}), questoes[i]["texto_apoio"]) for i in pendentes])))
    for linhas in cadernos.values():
        if all(r["questao_id"] in ja for r in linhas):
            continue
        pts, decs = [], []
        for r in linhas:
            q = questoes[r["questao_id"]]
            pts.append(cache_pontos[q["id"]])
            cargo = r["cargo"] if r["cargo"] and r["cargo"] != "Único" else ""
            decs.append(decidir(q["disciplina_raw"], [cargo] if cargo else [], pts[-1]))
        rotulos = [questoes[r["questao_id"]]["disciplina_raw"] for r in linhas]
        for r, d in zip(linhas, suavizar(validar_blocos(rotulos, decs), pts)):
            atual = melhor.get(r["questao_id"])
            if atual is None or (d.status == "ok", d.confianca) > (atual.status == "ok", atual.confianca):
                melhor[r["questao_id"]] = d

    contagem = {"ok": 0, "revisar": 0}
    for qid, d in melhor.items():
        if qid in ja:
            continue
        con.execute("INSERT OR REPLACE INTO questao_disciplina VALUES (?,?,?,?,?,?,?,?)",
                    (qid, d.disciplina_id, d.status, d.confianca, d.origem,
                     json.dumps(d.motivos, ensure_ascii=False), d.alternativa, VERSAO))
        con.execute("UPDATE questao SET disciplina_id=? WHERE id=?", (d.disciplina_id, qid))
        contagem[d.status] += 1
    con.commit()
    con.close()
    return contagem
