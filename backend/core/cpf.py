"""Normalização e validação de CPF (dígitos verificadores)."""

import re

_NON_DIGITS = re.compile(r"\D")


def normalize_cpf(value: str | None) -> str:
    """Remove tudo que não for dígito."""
    return _NON_DIGITS.sub("", value or "")


def _check_digit(digits: str) -> int:
    weight = len(digits) + 1
    total = sum(int(d) * (weight - i) for i, d in enumerate(digits))
    rest = (total * 10) % 11
    return 0 if rest == 10 else rest


def is_valid_cpf(value: str | None) -> bool:
    cpf = normalize_cpf(value)
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    first = _check_digit(cpf[:9])
    second = _check_digit(cpf[:9] + str(first))
    return cpf[-2:] == f"{first}{second}"
