from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from integrations.base import registry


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
    fields = {name: serializers.CharField(max_length=256) for name in partner.login_fields}
    data = type("PartnerLoginSerializer", (LoginSerializer,), fields)(data=request.data)
    data.is_valid(raise_exception=True)
    login, senha = data.validated_data.pop("login"), data.validated_data.pop("senha")
    return Response({"session": partner.login(login, senha, **data.validated_data)})


@api_view(["POST"])
def partner_logout(request, slug):
    partner = registry.get_partner(slug)
    if partner.logout is None:
        raise registry.PartnerNotAvailable()
    partner.logout()
    return Response({})
