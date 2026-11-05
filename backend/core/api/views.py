from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core import operators
from core.correlation import get_partner_session
from core.masking import mask_cpf
from core.models import Operator
from integrations.base import registry


def _operator_id() -> int:
    if operator_id := operators.operator_id_of(get_partner_session()):
        return operator_id
    raise operators.NotLoggedIn()


@api_view(["GET"])
def partners(request):
    """Parceiros do produto que o operador pode usar: sem login ou com login salvo (os pulados ficam de fora)."""
    product = request.query_params.get("product", "clt")
    connected = operators.connected(_operator_id())
    result = []
    for partner in registry.partners_for(product):
        if partner.login and partner.slug not in connected:
            continue
        caps = partner.adapters[product]().capabilities
        result.append({
            "slug": partner.slug,
            "name": partner.name,
            "providers": [{"slug": p.slug, "name": p.name} for p in caps.providers],
            "capabilities": {
                "balance_mode": caps.balance_mode.value,
                "requires_fee_table": caps.requires_fee_table,
                "min_installments": caps.min_installments,
                "max_installments": caps.max_installments,
                "proposal": caps.proposal,
                "consult_fields": sorted(caps.consult_fields),
            },
        })
    return Response(result)


class OperatorLoginSerializer(serializers.Serializer):
    cpf = serializers.CharField(max_length=14)
    password = serializers.CharField(max_length=128, trim_whitespace=False)
    create = serializers.BooleanField(default=False)


@api_view(["POST"])
def login(request):
    data = OperatorLoginSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    return Response({"session": operators.login(**data.validated_data)})


@api_view(["POST"])
def logout(request):
    operators.logout(request.headers.get("X-Operator-Session", ""))
    return Response({})


@api_view(["GET"])
def me(request):
    """Operador da sessão e os bancos com login, marcando em quais ele já entrou."""
    operator = Operator.objects.get(pk=_operator_id())
    connected = operators.connected(operator.pk)
    return Response({
        "cpf_masked": mask_cpf(operator.cpf),
        "partners": [{
            "slug": p.slug,
            "name": p.name,
            "login_labels": {"login": p.login_labels[0], "senha": p.login_labels[1]},
            "login_fields": [{"name": k, "label": v} for k, v in p.login_fields.items()],
            "connected": p.slug in connected,
        } for p in registry.enabled_partners() if p.login],
    })


class PartnerLoginSerializer(serializers.Serializer):
    login = serializers.CharField(max_length=256)
    senha = serializers.CharField(max_length=256, trim_whitespace=False)


@api_view(["POST"])
def partner_login(request, slug):
    """Testa o login no banco e, se o banco aceitar, salva (criptografado) para o operador."""
    operator_id = _operator_id()
    partner = registry.get_partner(slug)
    if partner.login is None:
        raise registry.PartnerNotAvailable()
    fields = {name: serializers.CharField(max_length=256) for name in partner.login_fields}
    data = type("Serializer", (PartnerLoginSerializer,), fields)(data=request.data)
    data.is_valid(raise_exception=True)
    login_, senha = data.validated_data.pop("login"), data.validated_data.pop("senha")
    partner.login(login_, senha, **data.validated_data)
    operators.save_credential(operator_id, slug, {"login": login_, "senha": senha, "extras": data.validated_data})
    return Response({})


@api_view(["POST"])
def partner_login_test(request, slug):
    """Entra no banco com o login salvo, para a tela mostrar bloqueio ou senha trocada antes da consulta."""
    _operator_id()
    registry.saved_login(registry.get_partner(slug))
    return Response({})
