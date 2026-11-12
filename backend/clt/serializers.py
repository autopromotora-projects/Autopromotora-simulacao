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
    # Opcionais aqui: cada parceiro exige os seus (capabilities.consult_fields, conferido em services.create_consult).
    name = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    gender = serializers.ChoiceField(choices=["male", "female"], required=False, allow_blank=True, default="")
    birth_date = serializers.DateField(required=False, allow_null=True, default=None)
    email = serializers.EmailField(required=False, allow_blank=True, default="")
    phone = serializers.CharField(required=False, allow_blank=True, default="")  # DDD + número (com ou sem máscara)
    device = DeviceSerializer()
    consent_accepted = serializers.BooleanField()

    def validate_cpf(self, value):
        if not is_valid_cpf(value):
            raise serializers.ValidationError("CPF inválido.")
        return normalize_cpf(value)

    def validate_provider(self, value):
        return value.lower() if value else None

    def validate_phone(self, value):
        if not value:  # consulta de parceiro que não pede celular (na proposta o campo é obrigatório)
            return ""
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


class AddressSerializer(serializers.Serializer):
    street = serializers.CharField(max_length=200)
    number = serializers.CharField(max_length=20)
    zip_code = serializers.RegexField(r"^\d{5}-?\d{3}$", error_messages={"invalid": "CEP inválido."})
    district = serializers.CharField(max_length=100)
    city = serializers.CharField(max_length=100)
    state = serializers.RegexField(r"^[A-Za-z]{2}$", error_messages={"invalid": "Informe a UF (ex.: SP)."})

    def validate(self, data):
        return {**data, "zip_code": re.sub(r"\D", "", data["zip_code"]), "state": data["state"].upper()}


class BankAccountSerializer(serializers.Serializer):
    account_type = serializers.ChoiceField(choices=["checking", "savings", "salary"])
    bank = serializers.RegexField(r"^\d{1,4}$", error_messages={"invalid": "Código do banco inválido."})
    branch = serializers.RegexField(r"^\d{1,6}$", error_messages={"invalid": "Agência inválida."})
    branch_digit = serializers.CharField(max_length=2, required=False, allow_blank=True, default="")
    account = serializers.RegexField(r"^\d{1,20}$", error_messages={"invalid": "Conta inválida."})
    account_digit = serializers.CharField(max_length=2)


class ProposalCreateSerializer(serializers.Serializer):
    simulation_id = serializers.UUIDField()
    phone = serializers.CharField()
    address = AddressSerializer()
    bank_account = BankAccountSerializer()

    validate_phone = ConsultCreateSerializer.validate_phone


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


# --- Respostas (só para o OpenAPI; as views montam os dicts em consult_data/simulation_data) ---

class ConsultCreatedSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    status = serializers.ChoiceField(["pending", "success", "fail"])


class LimitsSerializer(serializers.Serializer):
    installments_min = serializers.IntegerField(allow_null=True)
    installments_max = serializers.IntegerField(allow_null=True)
    value_min = serializers.DecimalField(14, 2, allow_null=True)
    value_max = serializers.DecimalField(14, 2, allow_null=True)


class ConsultErrorSerializer(serializers.Serializer):
    code = serializers.CharField()
    message = serializers.CharField()


class ConsultSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    partner = serializers.CharField()
    provider = serializers.CharField(allow_null=True)
    cpf_masked = serializers.CharField()
    status = serializers.ChoiceField(["pending", "success", "fail"])
    available_margin = serializers.DecimalField(14, 2, allow_null=True)
    limits = LimitsSerializer(allow_null=True)
    action_url = serializers.URLField(allow_null=True, help_text="Pendente: link que o cliente precisa abrir.")
    error = ConsultErrorSerializer(allow_null=True)


class FeeTableSerializer(serializers.Serializer):
    id = serializers.CharField()
    label = serializers.CharField()
    monthly_rate = serializers.DecimalField(12, 6, allow_null=True, help_text="% a.m.")
    annual_rate = serializers.DecimalField(12, 6, allow_null=True, help_text="% a.a.")
    is_default = serializers.BooleanField()
    installment_options = serializers.ListField(child=serializers.IntegerField(), help_text="Vazio = sem restrição.")


class SimulationSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    partner = serializers.CharField()
    provider = serializers.CharField(allow_null=True)
    installments = serializers.IntegerField(allow_null=True)
    first_due_date = serializers.DateField(allow_null=True)
    bank = serializers.CharField(allow_null=True, help_text="Banco da oferta em parceiros agregadores.")
    installment_value = serializers.DecimalField(14, 2, allow_null=True)
    disbursed_amount = serializers.DecimalField(14, 2, allow_null=True, help_text="Valor líquido ao cliente.")
    operation_amount = serializers.DecimalField(14, 2, allow_null=True)
    issue_amount = serializers.DecimalField(14, 2, allow_null=True)
    iof = serializers.DecimalField(14, 2, allow_null=True)
    cet = serializers.DecimalField(12, 6, allow_null=True, help_text="% a.m.")
    monthly_rate = serializers.DecimalField(12, 6, allow_null=True, help_text="% a.m.")


class ProposalCreatedSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField(help_text="Número da proposta no parceiro.")
