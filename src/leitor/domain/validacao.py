"""Validações determinísticas aplicadas depois da extração.

Nada aqui corrige valores: as funções só apontam problemas, que mandam o
documento para revisão humana com o motivo.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from leitor.domain.models import DadosDocumento, Moeda, TipoDocumento
from leitor.domain.normalizacao import so_digitos

TOLERANCIA = Decimal("0.01")


def cnpj_valido(cnpj: str) -> bool:
    d = so_digitos(cnpj)
    if len(d) != 14 or d == d[0] * 14:
        return False
    nums = [int(c) for c in d]
    for tamanho in (12, 13):
        pesos = list(range(tamanho - 7, 1, -1)) + list(range(9, 1, -1))
        soma = sum(n * p for n, p in zip(nums[:tamanho], pesos, strict=True))
        resto = soma % 11
        dv = 0 if resto < 2 else 11 - resto
        if nums[tamanho] != dv:
            return False
    return True


def cpf_valido(cpf: str) -> bool:
    d = so_digitos(cpf)
    if len(d) != 11 or d == d[0] * 11:
        return False
    nums = [int(c) for c in d]
    for tamanho in (9, 10):
        soma = sum(n * p for n, p in zip(nums[:tamanho], range(tamanho + 1, 1, -1), strict=True))
        dv = (soma * 10) % 11 % 10
        if nums[tamanho] != dv:
            return False
    return True


def uid_suico_valido(uid: str) -> bool:
    """UID suíço CHE-123.456.789: o último dígito é verificador (módulo 11)."""
    if not uid.strip().upper().startswith("CHE"):
        return False
    d = so_digitos(uid)
    if len(d) != 9:
        return False
    pesos = [5, 4, 3, 2, 7, 6, 5, 4]
    soma = sum(int(c) * p for c, p in zip(d[:8], pesos, strict=True))
    dv = 11 - (soma % 11)
    if dv == 11:
        dv = 0
    if dv == 10:
        return False
    return dv == int(d[8])


def iban_valido(iban: str) -> bool:
    s = iban.replace(" ", "").upper()
    if (
        not s.isascii()
        or not s.isalnum()
        or len(s) < 15
        or len(s) > 34
        or not s[:2].isalpha()
        or not s[2:4].isdigit()
    ):
        return False
    rearranjado = s[4:] + s[:4]
    numerico = "".join(str(int(c, 36)) for c in rearranjado)
    return int(numerico) % 97 == 1


def identificador_valido(identificador: str) -> bool:
    if identificador.strip().upper().startswith("CHE"):
        return uid_suico_valido(identificador)
    d = so_digitos(identificador)
    if len(d) == 14:
        return cnpj_valido(d)
    if len(d) == 11:
        return cpf_valido(d)
    return False


def validar(dados: DadosDocumento, hoje: date | None = None) -> list[str]:
    """Retorna a lista de motivos para revisão. Lista vazia significa documento consistente."""
    hoje = hoje or date.today()
    motivos: list[str] = []

    if dados.emissor.identificador:
        if not identificador_valido(dados.emissor.identificador):
            motivos.append(f"identificador do emissor inválido: {dados.emissor.identificador}")
    elif dados.tipo_documento in {TipoDocumento.NFE, TipoDocumento.NOTA_FISCAL}:
        motivos.append("emissor sem CNPJ/CPF")

    if (
        dados.destinatario
        and dados.destinatario.identificador
        and not identificador_valido(dados.destinatario.identificador)
    ):
        motivos.append(
            f"identificador do destinatário inválido: {dados.destinatario.identificador}"
        )

    if not dados.emissor.nome:
        motivos.append("emissor sem nome")

    if dados.total is None:
        motivos.append("total ausente")
    elif dados.total <= 0:
        motivos.append(f"total não positivo: {dados.total}")

    if dados.moeda is None:
        motivos.append("moeda ausente ou fora de BRL/CHF/EUR")
    elif dados.moeda not in set(Moeda):
        motivos.append(f"moeda inválida: {dados.moeda}")

    for i, item in enumerate(dados.itens, start=1):
        if item.valor_unitario is not None:
            esperado = item.quantidade * item.valor_unitario
            if abs(esperado - item.valor_total) > TOLERANCIA:
                motivos.append(
                    f"item {i}: quantidade x unitário ({esperado}) difere do total da linha "
                    f"({item.valor_total})"
                )

    if dados.itens and dados.total is not None:
        soma_itens = sum((i.valor_total for i in dados.itens), Decimal("0"))
        soma_impostos = sum((i.valor for i in dados.impostos), Decimal("0"))
        bate_sem_imposto = abs(soma_itens - dados.total) <= TOLERANCIA
        bate_com_imposto = abs(soma_itens + soma_impostos - dados.total) <= TOLERANCIA
        if not (bate_sem_imposto or bate_com_imposto):
            motivos.append(
                f"soma dos itens ({soma_itens}) + impostos ({soma_impostos}) não bate com o "
                f"total ({dados.total})"
            )

    if dados.data_emissao is None:
        motivos.append("data de emissão ausente")
    else:
        if dados.data_emissao > hoje:
            motivos.append(f"data de emissão no futuro: {dados.data_emissao}")
        if dados.data_emissao.year < 2000:
            motivos.append(f"data de emissão improvável: {dados.data_emissao}")
        if dados.data_vencimento and dados.data_vencimento < dados.data_emissao:
            motivos.append("vencimento anterior à emissão")

    if dados.iban and not iban_valido(dados.iban):
        motivos.append(f"IBAN inválido: {dados.iban}")

    return motivos
