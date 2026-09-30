"""Formato único de erro da API: {"error": {"code", "message"}}."""

import logging

from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler

from core.errors import AppError

logger = logging.getLogger(__name__)


def error_response(code: str, message: str, http_status: int) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def _first_message(detail) -> str:
    """Extrai a primeira mensagem legível de um ValidationError do DRF."""
    if isinstance(detail, dict):
        for field, value in detail.items():
            message = _first_message(value)
            if field in ("non_field_errors", "detail"):
                return message
            return f"{field}: {message}"
    if isinstance(detail, (list, tuple)) and detail:
        return _first_message(detail[0])
    return str(detail)


def api_exception_handler(exc, context):
    if isinstance(exc, AppError):
        return error_response(exc.code, exc.message, exc.http_status)
    if isinstance(exc, exceptions.ValidationError):
        return error_response("INVALID_REQUEST", _first_message(exc.detail), status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, (exceptions.NotAuthenticated, exceptions.AuthenticationFailed, exceptions.PermissionDenied)):
        return error_response("UNAUTHORIZED", "Chave de API interna ausente ou inválida.", status.HTTP_401_UNAUTHORIZED)
    if isinstance(exc, (exceptions.NotFound, Http404)):
        return error_response("NOT_FOUND", "Recurso não encontrado.", status.HTTP_404_NOT_FOUND)
    if isinstance(exc, exceptions.MethodNotAllowed):
        return error_response("METHOD_NOT_ALLOWED", "Método não permitido.", status.HTTP_405_METHOD_NOT_ALLOWED)
    if isinstance(exc, exceptions.ParseError):
        return error_response("INVALID_REQUEST", "Corpo da requisição inválido.", status.HTTP_400_BAD_REQUEST)

    response = exception_handler(exc, context)
    if response is not None:
        return error_response("UNKNOWN", "Não foi possível processar a requisição.", response.status_code)

    logger.exception("Erro não tratado na API")
    return error_response("UNKNOWN", "Ocorreu um erro inesperado. Tente novamente.", 500)
