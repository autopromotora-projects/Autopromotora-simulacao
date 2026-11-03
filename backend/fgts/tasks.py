import logging

from celery import shared_task
from django.conf import settings

from core.correlation import set_partner_session
from integrations.base import registry
from integrations.base.errors import ErrorCode, PartnerError
from integrations.base.types import BalanceResult, BalanceStatus

from .models import BalanceQuery

logger = logging.getLogger(__name__)


@shared_task
def poll_balance_query(query_id: str, attempt: int, session: str = "") -> None:
    """Polling com backoff exponencial para parceiros sem webhook. `session`: a do operador que abriu a consulta."""
    set_partner_session(session)
    from .services import PRODUCT, apply_balance_result, polling_delay

    query = BalanceQuery.objects.filter(pk=query_id, status=BalanceQuery.Status.PENDING).first()
    if query is None:
        return
    try:
        result = registry.get_adapter(PRODUCT, query.partner).get_balance_result(query.cpf, query.provider)
    except PartnerError as exc:  # erro transitório: tenta de novo na próxima rodada
        logger.warning("Polling %s tentativa %s falhou: %s", query_id, attempt, exc.original)
        result = BalanceResult(BalanceStatus.PENDING, query.cpf, query.provider)

    if apply_balance_result(query, result) or result.status != BalanceStatus.PENDING:
        return
    if attempt >= settings.BALANCE_POLLING_MAX_ATTEMPTS:
        apply_balance_result(query, BalanceResult(BalanceStatus.FAIL, query.cpf, query.provider,
                                                  error_code=ErrorCode.PARTNER_UNAVAILABLE))
        return
    poll_balance_query.apply_async(args=[query_id, attempt + 1, session], countdown=polling_delay(attempt))
