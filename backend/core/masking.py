"""Mascaramento de dados sensíveis (LGPD): CPF, tokens, senhas, segredos."""

import re
from typing import Any

MASK = "***"

# Chaves cujo valor é sempre substituído por completo.
_SECRET_KEYS = {
    "access_token",
    "refresh_token",
    "id_token",
    "token",
    "password",
    "senha",
    "client_secret",
    "secret",
    "authorization",
    "x-internal-api-key",
    "api_key",
}
# Chaves cujo valor é um CPF.
_CPF_KEYS = {"cpf", "documentnumber", "document_number", "document"}

# 11 dígitos isolados (com ou sem pontuação) — cobre CPFs em URLs, mensagens e query strings.
_CPF_PATTERN = re.compile(r"(?<!\d)(\d{3})\.?(\d{3})\.?(\d{3})-?(\d{2})(?!\d)")
_BEARER_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
# Segmento de segredo na rota de webhook: /webhooks/<partner>/<event>/<secret>/
_WEBHOOK_SECRET_PATTERN = re.compile(r"(/webhooks/[^/]+/[^/]+/)[^/?#]+")


def mask_cpf(value: str | None) -> str:
    """'12345678909' -> '123.***.***-09'."""
    digits = re.sub(r"\D", "", value or "")
    if len(digits) != 11:
        return MASK if value else ""
    return f"{digits[:3]}.***.***-{digits[-2:]}"


def mask_text(text: str) -> str:
    if not text:
        return text
    text = _BEARER_PATTERN.sub(r"\1" + MASK, text)
    text = _WEBHOOK_SECRET_PATTERN.sub(r"\1" + MASK, text)
    return _CPF_PATTERN.sub(lambda m: f"{m.group(1)}.***.***-{m.group(4)}", text)


def mask_payload(data: Any) -> Any:
    """Retorna uma cópia de `data` com CPFs e segredos mascarados (recursivo)."""
    if isinstance(data, dict):
        masked = {}
        for key, value in data.items():
            lowered = str(key).lower()
            if lowered in _SECRET_KEYS:
                masked[key] = MASK if value else value
            elif lowered in _CPF_KEYS and isinstance(value, (str, int)):
                masked[key] = mask_cpf(str(value))
            else:
                masked[key] = mask_payload(value)
        return masked
    if isinstance(data, (list, tuple)):
        return [mask_payload(item) for item in data]
    if isinstance(data, str):
        return mask_text(data)
    return data
