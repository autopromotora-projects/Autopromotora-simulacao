import uuid

from django.db import models


class IntegrationLog(models.Model):
    """Registro de toda comunicação com parceiros. Payloads sempre mascarados."""

    class Direction(models.TextChoices):
        OUTBOUND = "outbound", "Saída"
        INBOUND = "inbound", "Entrada"

    partner = models.CharField(max_length=32, db_index=True)
    operation = models.CharField(max_length=64)
    direction = models.CharField(max_length=8, choices=Direction.choices)
    http_method = models.CharField(max_length=8, blank=True)
    url = models.CharField(max_length=512, blank=True)
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    duration_ms = models.PositiveIntegerField(null=True, blank=True)
    request_body = models.JSONField(null=True, blank=True)
    response_body = models.JSONField(null=True, blank=True)
    error_code = models.CharField(max_length=40, blank=True)
    error_message = models.TextField(blank=True)
    correlation_id = models.CharField(max_length=64, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.partner}:{self.operation} ({self.direction}) {self.status_code}"


class InboundWebhook(models.Model):
    """Inbox de webhooks: persistido antes de responder 200 e processado por uma task.

    A unicidade (partner, idempotency_key) garante que entregas repetidas não sejam
    reprocessadas. O payload fica aqui (e não no broker) porque contém CPF.
    """

    class Status(models.TextChoices):
        RECEIVED = "received", "Recebido"
        PROCESSED = "processed", "Processado"
        IGNORED = "ignored", "Ignorado"
        FAILED = "failed", "Falhou"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    partner = models.CharField(max_length=32)
    event = models.CharField(max_length=64)
    idempotency_key = models.CharField(max_length=64)
    payload = models.JSONField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RECEIVED)
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.TextField(blank=True)
    duplicates = models.PositiveIntegerField(default=0)
    log = models.ForeignKey(IntegrationLog, null=True, blank=True, on_delete=models.SET_NULL)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["partner", "idempotency_key"], name="uniq_inbound_webhook"),
        ]


class PartnerLoginFields(models.Model):
    """Campos extras do login (ex.: client_id/audience da V8) de cada usuário do parceiro.

    Gravados só depois de um login aceito pelo parceiro; nos próximos o usuário digita apenas login e senha.
    A senha nunca é gravada.
    """

    partner = models.CharField(max_length=32)
    username = models.CharField(max_length=128)
    fields = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["partner", "username"], name="uniq_partner_login_fields"),
        ]
