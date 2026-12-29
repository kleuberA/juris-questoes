"""A lei valia no dia da prova? Uma prova de 2024 não cobra o Código de Processo Civil de 1973, nem uma de 2019 a Lei nº 14.133/2021.

As leis revogadas continuam no banco (há prova que as cita), e a nova costuma repetir a antiga: sem olhar a data, a frase copiada da lei revogada
ganhava da lei em vigor ("honorários … apreciação equitativa", CPC de 1973), ou as duas empatavam e nenhuma era confirmada.
Só vale para a lei que a questão NÃO cita: quem cita a lei antiga fala dela mesmo."""

# último ano em que a lei inteira valeu (revogada por outra). A prova desse ano ainda pode cobrá-la: a dúvida fica a favor da questão.
REVOGADAS = {
    "lei:3071:1916": 2003,          # Código Civil de 1916 -> Lei 10.406/2002
    "lei:5869:1973": 2016,          # CPC de 1973 -> Lei 13.105/2015
    "lei:8666:1993": 2023, "lei:10520:2002": 2023, "lei:12462:2011": 2023,      # licitações, pregão e RDC -> Lei 14.133/2021
    "lei:4771:1965": 2012,          # Código Florestal de 1965 -> Lei 12.651/2012
    "lei:6368:1976": 2006, "lei:10409:2002": 2006,      # drogas -> Lei 11.343/2006
    "lei:9437:1997": 2003,          # armas -> Lei 10.826/2003
    "dl:7661:1945": 2005,           # falências -> Lei 11.101/2005
    "lei:4898:1965": 2020,          # abuso de autoridade -> Lei 13.869/2019
    "lei:6815:1980": 2017,          # Estatuto do Estrangeiro -> Lei 13.445/2017
    "lei:9034:1995": 2013,          # crime organizado -> Lei 12.850/2013
    "lei:1533:1951": 2009,          # mandado de segurança -> Lei 12.016/2009
    "lei:5772:1971": 1997,          # propriedade industrial -> Lei 9.279/1996
    "lei:1711:1952": 1990,          # servidores federais -> Lei 8.112/1990
    "decreto:5450:2005": 2019,      # pregão eletrônico -> Decreto 10.024/2019
    "decreto:7892:2013": 2023,      # registro de preços -> Decreto 11.462/2023
    "decreto:8420:2015": 2022,      # Lei Anticorrupção -> Decreto 11.129/2022
    "decreto:6170:2007": 2023,      # convênios -> Decreto 11.531/2023
}


def anos_das_provas(con):
    """{questão: (primeiro, último ano em que caiu)}. Sem data conhecida, a questão não entra e nenhuma lei é descartada.
    Quando só se sabe o ano do edital, a prova pode ter sido no ano seguinte."""
    if con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN ('aplicacao', 'caderno', 'concurso')").fetchone()[0] < 3:
        return {}
    return {q: (a, b) for q, a, b in con.execute(
        """SELECT questao_id, MIN(ano), MAX(ano + folga) FROM (
             SELECT a.questao_id, CAST(COALESCE(substr(c.data_aplicacao, 1, 4), k.ano) AS INTEGER) AS ano, c.data_aplicacao IS NULL AS folga
             FROM aplicacao a JOIN caderno c ON c.id = a.caderno_id JOIN concurso k ON k.id = c.concurso_id)
           WHERE ano > 1900 GROUP BY 1""")}


def fora_do_tempo(norma, anos):
    """A lei já estava revogada, ou ainda não existia, em todas as provas em que a questão caiu? `anos`: ver `anos_das_provas`."""
    if not anos:
        return False
    if anos[0] > REVOGADAS.get(norma, 9999):
        return True
    ano = norma.rsplit(":", 1)[-1]
    return len(ano) == 4 and ano.isdigit() and int(ano) > anos[1]
