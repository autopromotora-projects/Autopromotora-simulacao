from core.cpf import _check_digit


def make_cpf(first9: str) -> str:
    """Gera um CPF válido a partir dos 9 primeiros dígitos."""
    d1 = _check_digit(first9)
    return f"{first9}{d1}{_check_digit(first9 + str(d1))}"
