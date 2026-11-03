import uuid

from django.db import models
from django.db.models import Q

from core.masking import mask_cpf


class BalanceQuery(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pendente"
        SUCCESS = "success", "Sucesso"
        FAIL = "fail", "Falha"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    partner = models.CharField(max_length=32)
    provider = models.CharField(max_length=32, null=True, blank=True)
    cpf = models.CharField(max_length=11, db_index=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    external_id = models.CharField(max_length=128, blank=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    installments = models.JSONField(default=list, blank=True)  # [{"due_date": "YYYY-MM-DD", "amount": "0.00"}]
    error_code = models.CharField(max_length=40, blank=True)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            # Deduplicação: no máximo uma consulta pendente por partner+provider+cpf.
            models.UniqueConstraint(
                fields=["partner", "provider", "cpf"], condition=Q(status="pending"),
                nulls_distinct=False, name="uniq_pending_balance_query",
            ),
        ]

    def __str__(self):
        return f"{self.partner}/{self.provider} {mask_cpf(self.cpf)} {self.status}"


class Simulation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    balance_query = models.ForeignKey(BalanceQuery, on_delete=models.PROTECT, related_name="simulations")
    partner = models.CharField(max_length=32)
    provider = models.CharField(max_length=32, null=True, blank=True)
    fee_table_id = models.CharField(max_length=128, blank=True)
    target_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    installments = models.JSONField(default=list)  # parcelas enviadas
    external_id = models.CharField(max_length=128, blank=True)
    available_balance = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    emission_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    iof = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    tc = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    cet = models.DecimalField(max_digits=12, decimal_places=6, null=True)
    annual_cet = models.DecimalField(max_digits=12, decimal_places=6, null=True)
    monthly_rate = models.DecimalField(max_digits=12, decimal_places=6, null=True)
    total_balance = models.DecimalField(max_digits=14, decimal_places=2, null=True)
    total_installments = models.PositiveSmallIntegerField(null=True)
    bank = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
