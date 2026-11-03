import re
from decimal import Decimal

from rest_framework import serializers

from core.cpf import is_valid_cpf, normalize_cpf
from core.masking import mask_cpf


class DeviceSerializer(serializers.Serializer):
    os = serializers.CharField(max_length=100)
    model = serializers.CharField(max_length=100)
    name = serializers.CharField(max_length=100)
    type = serializers.ChoiceField(choices=["mobile", "desktop", "tablet"])


class ConsultCreateSerializer(serializers.Serializer):
    partner = serializers.CharField()
    provider = serializers.CharField(required=False, allow_null=True, allow_blank=True, default=None)
    cpf = serializers.CharField()
    name = serializers.CharField(max_length=200)
    gender = serializers.ChoiceField(choices=["male", "female"])
    birth_date = serializers.DateField()
    email = serializers.EmailField()
    phone = serializers.CharField()  # DDD + número, só dígitos (com ou sem máscara)
    device = DeviceSerializer()
    consent_accepted = serializers.BooleanField()

    def validate_cpf(self, value):
        if not is_valid_cpf(value):
            raise serializers.ValidationError("CPF inválido.")
        return normalize_cpf(value)

    def validate_provider(self, value):
        return value.lower() if value else None

    def validate_phone(self, value):
        digits = re.sub(r"\D", "", value)
        if len(digits) not in (10, 11):
            raise serializers.ValidationError("Informe o celular com DDD.")
        return digits

    def validate_consent_accepted(self, value):
        if not value:
            raise serializers.ValidationError("O cliente precisa aceitar o termo de autorização.")
        return value


class SimulationCreateSerializer(serializers.Serializer):
    consult_id = serializers.UUIDField()
    fee_table_id = serializers.CharField()
    installments = serializers.IntegerField(min_value=1)
    disbursed_amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"),
                                                required=False, allow_null=True, default=None)
    installment_value = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"),
                                                 required=False, allow_null=True, default=None)

    def validate(self, data):
        if (data["disbursed_amount"] is None) == (data["installment_value"] is None):
            raise serializers.ValidationError("Informe o valor desejado ou o valor da parcela (apenas um).")
        return data


def _str(value):
    return None if value is None else str(value)


def consult_data(c) -> dict:
    return {
        "id": str(c.id),
        "partner": c.partner,
        "provider": c.provider,
        "cpf_masked": mask_cpf(c.cpf),
        "status": c.status,
        "available_margin": _str(c.available_margin),
        "limits": c.limits,
        "action_url": c.action_url or None,
        "error": {"code": c.error_code, "message": c.error_message} if c.error_code else None,
    }


def simulation_data(s) -> dict:
    data = {"id": str(s.id), "partner": s.partner, "provider": s.provider, "installments": s.installments,
            "first_due_date": s.first_due_date and s.first_due_date.isoformat(), "bank": s.bank or None}
    for field in ("installment_value", "disbursed_amount", "operation_amount", "issue_amount", "iof", "cet",
                  "monthly_rate"):
        data[field] = _str(getattr(s, field))
    return data
