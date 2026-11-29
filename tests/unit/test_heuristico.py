from leitor.adapters.heuristico import LLMHeuristico
from leitor.extraction.pipeline import converter_llm

TEXTO = """NOTA FISCAL DE SERVIÇOS
Empresa Fictícia Ltda
Número da nota: 5847
Data de emissão: 02/04/2026
CNPJ: 11.222.333/0001-81
Vencimento: 17/04/2026
TOMADOR DE SERVIÇOS
Cliente Fictício Ltda
CNPJ: 65.916.444/0001-17
Discriminação Qtd. Valor unit. (R$) Total (R$)
Consultoria (horas) 4,5 95,00 427,50
Suporte mensal 10 1.228,68 12.286,80
ISS (5,00%) - informativo: R$ 635,72
Total: R$ 12.714,30
IBAN: CH93 0076 2011 6238 5295 7
Empresa Fictícia Ltda, São Paulo
"""


def test_extrai_campos_rotulados() -> None:
    e = LLMHeuristico().extrair(TEXTO)
    assert e.tipo_documento == "nota_fiscal"
    assert e.emissor.nome == "Empresa Fictícia Ltda"
    assert e.emissor.identificador == "11.222.333/0001-81"
    assert e.destinatario is not None
    assert e.destinatario.nome == "Cliente Fictício Ltda"
    assert e.numero == "5847"
    assert e.data_emissao == "02/04/2026"
    assert e.data_vencimento == "17/04/2026"
    assert [i.valor_total for i in e.itens] == ["427,50", "12.286,80"]
    assert e.impostos[0].tipo == "ISS"
    assert e.total == "12.714,30"
    assert e.moeda == "BRL"
    assert e.iban == "CH93 0076 2011 6238 5295 7"  # não engole a linha seguinte
    assert e.confianca == 1.0


def test_transcricao_passa_pela_normalizacao() -> None:
    dados, motivos = converter_llm(LLMHeuristico().extrair(TEXTO))
    assert motivos == []
    assert str(dados.total) == "12714.30"
    assert dados.iban == "CH9300762011623852957"


def test_texto_vazio_tem_confianca_zero() -> None:
    assert LLMHeuristico().extrair("").confianca == 0.0
