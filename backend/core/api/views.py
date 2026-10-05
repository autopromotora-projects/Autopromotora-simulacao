from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.errors import AppError
from core.models import PartnerLoginFields
from integrations.base import registry

LOGIN_FIELDS_REQUIRED = "LOGIN_FIELDS_REQUIRED"


@api_view(["GET"])
def partners(request):
    product = request.query_params.get("product", "fgts")
    result = []
    for partner in registry.partners_for(product):
        caps = partner.adapters[product]().capabilities
        result.append({
            "slug": partner.slug,
            "name": partner.name,
            "providers": [{"slug": p.slug, "name": p.name} for p in caps.providers],
            "requires_login": partner.login is not None,
            "login_fields": [{"name": k, "label": v} for k, v in partner.login_fields.items()],
            "login_labels": {"login": partner.login_labels[0], "senha": partner.login_labels[1]},
            "capabilities": {
                "balance_mode": caps.balance_mode.value,
                "requires_fee_table": caps.requires_fee_table,
                "min_installments": caps.min_installments,
                "max_installments": caps.max_installments,
            },
        })
    return Response(result)


class LoginSerializer(serializers.Serializer):
    login = serializers.CharField(max_length=128)
    senha = serializers.CharField(max_length=128, trim_whitespace=False)


@api_view(["POST"])
def partner_login(request, slug):
    partner = registry.get_partner(slug)
    if partner.login is None:
        raise registry.PartnerNotAvailable()
    fields = {name: serializers.CharField(max_length=256, required=False) for name in partner.login_fields}
    data = type("PartnerLoginSerializer", (LoginSerializer,), fields)(data=request.data)
    data.is_valid(raise_exception=True)
    login, senha = data.validated_data.pop("login"), data.validated_data.pop("senha")
    saved = PartnerLoginFields.objects.filter(partner=slug, username=login).first()
    extra = {**(saved.fields if saved else {}), **data.validated_data}
    if set(partner.login_fields) - set(extra):
        raise AppError("Primeiro acesso: preencha também os campos abaixo.", code=LOGIN_FIELDS_REQUIRED, http_status=400)
    session = partner.login(login, senha, **extra)
    if partner.login_fields:  # só depois do login aceito: nos próximos basta login e senha
        PartnerLoginFields.objects.update_or_create(partner=slug, username=login, defaults={"fields": extra})
    return Response({"session": session})


@api_view(["POST"])
def partner_logout(request, slug):
    partner = registry.get_partner(slug)
    if partner.logout is None:
        raise registry.PartnerNotAvailable()
    partner.logout()
    return Response({})
