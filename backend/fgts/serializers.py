from decimal import Decimal

from rest_framework import serializers

from core.cpf import is_valid_cpf, normalize_cpf
from core.masking import mask_cpf


class BalanceQueryCreateSerializer(serializers.Serializer):
    partner = serializers.CharField()
    provider = serializers.CharField(required=False, allow_null=True, allow_blank=True, default=None)
    cpf = serializers.CharField()

    def validate_cpf(self, value):
        if not is_valid_cpf(value):
            raise serializers.ValidationError("CPF inválido.")
        return normalize_cpf(value)

    def validate_provider(self, value):
        return value.lower() if value else None


class InstallmentSerializer(serializers.Serializer):
    due_date = serializers.DateField()
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))


class SimulationCreateSerializer(serializers.Serializer):
    balance_query_id = serializers.UUIDField()
    fee_table_id = serializers.CharField(required=False, allow_null=True, allow_blank=True, default=None)
    target_amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0"), required=False,
                                             default=Decimal("0"))
    installments = InstallmentSerializer(many=True, allow_empty=False)


def _str(value):
    return None if value is None else str(value)


def balance_query_data(q) -> dict:
    return {
        "id": str(q.id),
        "partner": q.partner,
        "provider": q.provider,
        "cpf_masked": mask_cpf(q.cpf),
        "status": q.status,
        "amount": _str(q.amount),
        "installments": q.installments,
        "error": {"code": q.error_code, "message": q.error_message} if q.error_code else None,
    }


def simulation_data(s) -> dict:
    data = {"id": str(s.id), "partner": s.partner, "provider": s.provider, "bank": s.bank or None}
    for field in ("available_balance", "emission_amount", "iof", "tc", "cet", "annual_cet", "monthly_rate",
                  "total_balance"):
        data[field] = _str(getattr(s, field))
    data["total_installments"] = s.total_installments
    return data
