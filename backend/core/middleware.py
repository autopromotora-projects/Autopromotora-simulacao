from . import operators
from .correlation import set_correlation_id, set_partner_session

HEADER = "X-Correlation-ID"
SESSION_HEADER = "X-Operator-Session"  # token do login do operador, injetado pelo BFF a partir do cookie


class CorrelationIdMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        correlation_id = set_correlation_id(request.headers.get(HEADER))
        operator_id = operators.operator_for(request.headers.get(SESSION_HEADER, ""))
        set_partner_session(operators.partner_session(operator_id) if operator_id else None)
        response = self.get_response(request)
        response[HEADER] = correlation_id
        return response
