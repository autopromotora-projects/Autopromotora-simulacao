import logging

import pytest

from core import integration_log
from core.cpf import is_valid_cpf, normalize_cpf
from core.logging import MaskSensitiveDataFilter
from core.masking import mask_cpf, mask_payload, mask_text
from core.models import IntegrationLog


@pytest.mark.parametrize(
    "value,expected",
    [
        ("529.982.247-25", True),
        ("52998224725", True),
        ("11144477735", True),
        ("52998224724", False),
        ("11111111111", False),
        ("123", False),
        ("", False),
        (None, False),
    ],
)
def test_is_valid_cpf(value, expected):
    assert is_valid_cpf(value) is expected


def test_normalize_cpf():
    assert normalize_cpf(" 529.982.247-25 ") == "52998224725"


def test_mask_cpf():
    assert mask_cpf("52998224725") == "529.***.***-25"
    assert mask_cpf("529.982.247-25") == "529.***.***-25"


def test_mask_text_masks_cpf_bearer_and_webhook_secret():
    text = "GET /clt/consult?search=52998224725 Authorization: Bearer abc.def-ghi /webhooks/v8/balance/s3cr3t/"
    masked = mask_text(text)
    assert "52998224725" not in masked
    assert "abc.def-ghi" not in masked
    assert "s3cr3t" not in masked
    assert "529.***.***-25" in masked


def test_mask_payload_recursive():
    payload = {
        "documentNumber": "52998224725",
        "password": "secret",
        "nested": [{"access_token": "tok", "cpf": "52998224725", "amount": 10}],
        "message": "cpf 529.982.247-25 inválido",
    }
    masked = mask_payload(payload)
    assert masked["documentNumber"] == "529.***.***-25"
    assert masked["password"] == "***"
    assert masked["nested"][0] == {"access_token": "***", "cpf": "529.***.***-25", "amount": 10}
    assert "982" not in masked["message"]


def test_logging_filter_masks_message():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "cpf=%s", ("52998224725",), None)
    MaskSensitiveDataFilter().filter(record)
    assert record.getMessage() == "cpf=529.***.***-25"


@pytest.mark.django_db
def test_integration_log_is_masked():
    log = integration_log.record(
        partner="v8",
        operation="clt.consult.create",
        direction="outbound",
        url="https://x/clt/consult/52998224725",
        request_body=b'{"documentNumber": "52998224725", "password": "p"}',
        response_body={"access_token": "abc"},
    )
    stored = IntegrationLog.objects.get(pk=log.pk)
    assert "52998224725" not in stored.url
    assert stored.request_body == {"documentNumber": "529.***.***-25", "password": "***"}
    assert stored.response_body == {"access_token": "***"}
    assert stored.correlation_id


def test_swagger_and_schema_are_public(client):
    assert client.get("/api/docs/").status_code == 200
    schema = client.get("/api/schema/?format=json").json()
    assert "/api/clt/consults/" in schema["paths"]
    assert schema["paths"]["/api/auth/login/"]["post"]["security"] == [{"ApiKey": []}]
