import uuid

from django.db import models
from django.db.models import Q

from core.masking import mask_cpf


class MarginConsult(models.Model):
    """Termo de consentimento + consulta de margem. Nome, e-mail e telefone vão só para o parceiro."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pendente"
        SUCCESS = "success", "Sucesso"
        FAIL = "fail", "Falha"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Dono da consulta: só ele a lê, simula e digita proposta (null só em consultas anteriores a esta regra).
    operator = models.ForeignKey("core.Operator", null=True, on_delete=models.PROTECT, related_name="consults")
    partner = models.CharField(max_length=32)
    provider = models.CharField(max_length=32, null=True, blank=True)
    cpf = models.CharField(max_length=11, db_index=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    external_id = models.CharField(max_length=128, blank=True, db_index=True)
    available_margin = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    # {"installments_min", "installments_max", "value_min", "value_max"} (valores como string)
    limits = models.JSONField(null=True, blank=True)
    error_code = models.CharField(max_length=40, blank=True)
    error_message = models.TextField(blank=True)
    action_url = models.URLField(max_length=500, blank=True)  # pendente: link que o cliente precisa abrir
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["operator", "partner", "provider", "cpf"], condition=Q(status="pending"),
                nulls_distinct=False, name="uniq_pending_margin_consult",
            ),
        ]

    def __str__(self):
        return f"{self.partner}/{self.provider} {mask_cpf(self.cpf)} {self.status}"


class Simulation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    consult = models.ForeignKey(MarginConsult, on_delete=models.PROTECT, related_name="simulations")
    partner = models.CharField(max_length=32)
    provider = models.CharField(max_length=32, null=True, blank=True)
    fee_table_id = models.CharField(max_length=128)
    requested_installments = models.PositiveSmallIntegerField()
    requested_disbursed_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    requested_installment_value = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    external_id = models.CharField(max_length=128, blank=True)
    installments = models.PositiveSmallIntegerField(null=True)
    installment_value = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    disbursed_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    operation_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    issue_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    iof = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    cet = models.DecimalField(max_digits=12, decimal_places=6, null=True)
    monthly_rate = models.DecimalField(max_digits=12, decimal_places=6, null=True)
    first_due_date = models.DateField(null=True)
    bank = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class Proposal(models.Model):
    """Proposta digitada no parceiro a partir de uma simulação. Endereço e conta vão só para o parceiro."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    simulation = models.OneToOneField(Simulation, on_delete=models.PROTECT, related_name="proposal")
    partner = models.CharField(max_length=32)
    number = models.CharField(max_length=64)  # número da proposta no parceiro
    created_at = models.DateTimeField(auto_now_add=True)
