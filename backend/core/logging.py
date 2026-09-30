import logging

from .correlation import get_correlation_id
from .masking import mask_text


class MaskSensitiveDataFilter(logging.Filter):
    """Garante que CPFs e tokens nunca cheguem completos aos logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = mask_text(record.getMessage())
        record.args = None
        return True


class CorrelationIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = get_correlation_id()
        return True
