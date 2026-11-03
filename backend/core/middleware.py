from .correlation import set_correlation_id

HEADER = "X-Correlation-ID"


class CorrelationIdMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        correlation_id = set_correlation_id(request.headers.get(HEADER))
        response = self.get_response(request)
        response[HEADER] = correlation_id
        return response
