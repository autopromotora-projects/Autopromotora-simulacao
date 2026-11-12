from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core import operators
from core.api.exceptions import errors
from core.masking import mask_cpf
from core.models import Operator
from integrations.base import registry


class PartnerSerializer(serializers.Serializer):
    slug = serializers.CharField()
    name = serializers.CharField()
    providers = inline_serializer("Provider", {"slug": serializers.CharField(), "name": serializers.CharField()},
                                  many=True)
    capabilities = inline_serializer("Capabilities", {
        "balance_mode": serializers.ChoiceField(["sync", "webhook", "polling"]),
        "requires_fee_table": serializers.BooleanField(),
        "min_installments": serializers.IntegerField(),
        "max_installments": serializers.IntegerField(),
        "proposal": serializers.BooleanField(),
        "consult_fields": serializers.ListField(child=serializers.ChoiceField(
            ["name", "gender", "birth_date", "email", "phone"])),
    })


EMPTY = inline_serializer("Empty", {})


@extend_schema(tags=["Parceiros"], summary="Parceiros utilizáveis pelo operador",
               parameters=[OpenApiParameter("product", str, default="clt")],
               responses={200: PartnerSerializer(many=True), **errors()})
@api_view(["GET"])
def partners(request):
    """Parceiros do produto que o operador pode usar: sem login ou com login salvo (os pulados ficam de fora)."""
    product = request.query_params.get("product", "clt")
    connected = operators.connected(operators.current_id())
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


@extend_schema(tags=["Operador"], summary="Login do operador (CPF + senha)", auth=[{"ApiKey": []}],
               description="Devolve o token de sessão (12 h) para o header X-Operator-Session. Primeiro acesso: "
                           "`create: true` (senha ≥ 8). 5 falhas seguidas bloqueiam o CPF por 15 min. "
                           "Erros: INVALID_REQUEST 400, INVALID_LOGIN 401, OPERATOR_NOT_FOUND 404.",
               request=OperatorLoginSerializer,
               responses={200: inline_serializer("Session", {"session": serializers.CharField()}), **errors(400, 404)})
@api_view(["POST"])
def login(request):
    data = OperatorLoginSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    return Response({"session": operators.login(**data.validated_data)})


@extend_schema(tags=["Operador"], summary="Logout", request=None, responses={200: EMPTY, **errors()})
@api_view(["POST"])
def logout(request):
    operators.logout(request.headers.get("X-Operator-Session", ""))
    return Response({})


@extend_schema(tags=["Operador"], summary="Operador atual e bancos com login", responses={
    200: inline_serializer("Me", {
        "cpf_masked": serializers.CharField(),
        "partners": inline_serializer("PartnerLoginForm", {
            "slug": serializers.CharField(), "name": serializers.CharField(),
            "login_labels": inline_serializer("LoginLabels", {"login": serializers.CharField(),
                                                               "senha": serializers.CharField()}),
            "login_fields": inline_serializer("LoginField", {"name": serializers.CharField(),
                                                              "label": serializers.CharField()}, many=True),
            "connected": serializers.BooleanField(),
        }, many=True),
    }), **errors()})
@api_view(["GET"])
def me(request):
    """Operador da sessão e os bancos com login, marcando em quais ele já entrou."""
    operator = Operator.objects.get(pk=operators.current_id())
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


@extend_schema(tags=["Logins nos bancos"], summary="Testar e salvar o login do operador no banco",
               description="Além de login/senha, envie os campos extras do banco (`login_fields` de GET /auth/me/): "
                           "V8 `client_id`; C6 `typist_code`, `certificate_cpf`; Unno `operator_cpf`. "
                           "Erros: INVALID_REQUEST/PARTNER_NOT_AVAILABLE 400, PARTNER_AUTH_ERROR 502, "
                           "PARTNER_UNAVAILABLE 503.",
               request=PartnerLoginSerializer, responses={200: EMPTY, **errors(400, 502, 503)})
@api_view(["POST"])
def partner_login(request, slug):
    """Testa o login no banco e, se o banco aceitar, salva (criptografado) para o operador."""
    operator_id = operators.current_id()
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


@extend_schema(tags=["Logins nos bancos"], summary="Testar o login salvo no banco", request=None,
               responses={200: EMPTY, **errors(400, 502, 503)})
@api_view(["POST"])
def partner_login_test(request, slug):
    """Entra no banco com o login salvo, para a tela mostrar bloqueio ou senha trocada antes da consulta."""
    operators.current_id()
    registry.saved_login(registry.get_partner(slug))
    return Response({})
