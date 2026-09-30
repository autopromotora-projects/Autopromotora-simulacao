"""Erros normalizados de parceiros: código estável + mensagem pt-BR pronta para exibir.

A mensagem original do parceiro vai só para o IntegrationLog (`original`).
"""

from enum import StrEnum

from core.errors import AppError


class ErrorCode(StrEnum):
    PARTNER_AUTH_ERROR = "PARTNER_AUTH_ERROR"
    PARTNER_UNAVAILABLE = "PARTNER_UNAVAILABLE"
    CLIENT_NOT_AUTHORIZED = "CLIENT_NOT_AUTHORIZED"
    INSUFFICIENT_BALANCE = "INSUFFICIENT_BALANCE"
    CREDIT_REJECTED = "CREDIT_REJECTED"
    INVALID_REQUEST = "INVALID_REQUEST"
    UNKNOWN = "UNKNOWN"


MESSAGES = {
    ErrorCode.PARTNER_AUTH_ERROR: "Falha de autenticação com o parceiro. Tente novamente mais tarde.",
    ErrorCode.PARTNER_UNAVAILABLE: "O parceiro está indisponível no momento. Tente novamente em alguns minutos.",
    ErrorCode.CLIENT_NOT_AUTHORIZED: "O cliente não autorizou a instituição financeira no app FGTS.",
    ErrorCode.INSUFFICIENT_BALANCE: "O cliente não possui saldo FGTS suficiente para a operação.",
    ErrorCode.CREDIT_REJECTED: "O cliente não foi aprovado na análise de crédito.",
    ErrorCode.INVALID_REQUEST: "Os dados enviados ao parceiro são inválidos.",
    ErrorCode.UNKNOWN: "Não foi possível concluir a operação com o parceiro.",
}

HTTP_STATUS = {
    ErrorCode.PARTNER_AUTH_ERROR: 502,
    ErrorCode.PARTNER_UNAVAILABLE: 503,
    ErrorCode.CLIENT_NOT_AUTHORIZED: 422,
    ErrorCode.INSUFFICIENT_BALANCE: 422,
    ErrorCode.CREDIT_REJECTED: 422,
    ErrorCode.INVALID_REQUEST: 400,
    ErrorCode.UNKNOWN: 502,
}


class PartnerError(AppError):
    def __init__(self, code: ErrorCode, original: str = "", message: str | None = None):
        super().__init__(message or MESSAGES[code], code=code.value, http_status=HTTP_STATUS[code])
        self.original = original
