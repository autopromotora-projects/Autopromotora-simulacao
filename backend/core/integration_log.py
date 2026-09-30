"""Gravação de IntegrationLog com mascaramento obrigatório."""

import json
import logging
from typing import Any

from .correlation import get_correlation_id
from .masking import mask_payload, mask_text
from .models import IntegrationLog

logger = logging.getLogger(__name__)

_MAX_TEXT = 20_000


def _prepare(body: Any) -> Any:
    if body is None:
        return None
    if isinstance(body, bytes):
        body = body.decode("utf-8", errors="replace")
    if isinstance(body, str):
        try:
            body = json.loads(body) if body.strip() else None
        except ValueError:
            return {"raw": mask_text(body[:_MAX_TEXT])}
    # JSONField não aceita Decimal: normaliza passando por json com default=str.
    return json.loads(json.dumps(mask_payload(body), default=str))


def record(
    *,
    partner: str,
    operation: str,
    direction: str,
    http_method: str = "",
    url: str = "",
    status_code: int | None = None,
    duration_ms: int | None = None,
    request_body: Any = None,
    response_body: Any = None,
    error_code: str = "",
    error_message: str = "",
) -> IntegrationLog | None:
    """Grava o log. Falha ao logar nunca derruba o fluxo de negócio."""
    try:
        return IntegrationLog.objects.create(
            partner=partner,
            operation=operation,
            direction=direction,
            http_method=http_method,
            url=mask_text(url)[:512],
            status_code=status_code,
            duration_ms=duration_ms,
            request_body=_prepare(request_body),
            response_body=_prepare(response_body),
            error_code=error_code,
            error_message=mask_text(error_message or "")[:_MAX_TEXT],
            correlation_id=get_correlation_id(),
        )
    except Exception:  # pragma: no cover - defensivo
        logger.exception("Falha ao gravar IntegrationLog (%s/%s)", partner, operation)
        return None
