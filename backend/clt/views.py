from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core import operators
from core.api.exceptions import errors
from integrations.base.types import Address, BankAccount, ConsultRequest, Device, Phone, ProposalRequest

from . import services
from .models import MarginConsult, Simulation
from .serializers import (
    ConsultCreatedSerializer, ConsultCreateSerializer, ConsultSerializer, FeeTableSerializer,
    ProposalCreatedSerializer, ProposalCreateSerializer, SimulationCreateSerializer, SimulationSerializer, _str,
    consult_data, simulation_data,
)

TAG = ["CLT"]


@extend_schema(tags=TAG, summary="Criar consulta de margem (aceite do termo)",
               description="Deduplica consultas `pending` do mesmo parceiro + provider + CPF. Falha do parceiro não "
                           "vira erro HTTP: a consulta volta com `status: fail` e o motivo em GET /consults/{id}/. "
                           "Campos do cliente são obrigatórios conforme `capabilities.consult_fields`; `provider` "
                           "conforme `providers` do parceiro. Erros: INVALID_REQUEST/PARTNER_NOT_AVAILABLE 400.",
               request=ConsultCreateSerializer, responses={202: ConsultCreatedSerializer, **errors(400)})
@api_view(["POST"])
def consult_create(request):
    s = ConsultCreateSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    d = s.validated_data
    consult = services.create_consult(operators.current_id(), d["partner"], ConsultRequest(
        cpf=d["cpf"], provider=d["provider"], name=d["name"], gender=d["gender"], birth_date=d["birth_date"],
        email=d["email"], device=Device(**d["device"]),
        phone=Phone(country_code="55", area_code=d["phone"][:2], number=d["phone"][2:]) if d["phone"] else None,
    ))
    return Response({"id": str(consult.id), "status": consult.status}, status=status.HTTP_202_ACCEPTED)


@extend_schema(tags=TAG, summary="Status da consulta de margem",
               description="Faça polling até `status` ≠ `pending`. Em parceiros `polling`, cada GET avança o estado.",
               responses={200: ConsultSerializer, **errors(404)})
@api_view(["GET"])
def consult_detail(request, pk):
    return Response(consult_data(services.refresh_consult(get_object_or_404(MarginConsult, pk=pk, operator_id=operators.current_id()))))


@extend_schema(tags=TAG, summary="Tabelas de juros do parceiro",
               parameters=[OpenApiParameter("partner", str, required=True),
                           OpenApiParameter("provider", str, description="Só para parceiros com providers.")],
               responses={200: FeeTableSerializer(many=True), **errors(400, 502, 503)})
@api_view(["GET"])
def fee_tables(request):
    partner = request.query_params.get("partner", "")
    provider = (request.query_params.get("provider") or "").lower() or None
    return Response([
        {"id": t.id, "label": t.label, "monthly_rate": _str(t.monthly_rate), "annual_rate": _str(t.annual_rate),
         "is_default": t.is_default, "installment_options": list(t.installment_options)}
        for t in services.list_fee_tables(partner, provider)
    ])


@extend_schema(tags=TAG, summary="Simular operação",
               description="Exige consulta `success`. Informe exatamente um entre `disbursed_amount` e "
                           "`installment_value`. O prazo precisa estar na tabela e em `limits` da consulta. "
                           "Erros: INVALID_REQUEST 400, NOT_FOUND 404, CONSULT_NOT_READY 409, "
                           "INSUFFICIENT_BALANCE/CREDIT_REJECTED/CLIENT_NOT_AUTHORIZED 422, "
                           "PARTNER_AUTH_ERROR/UNKNOWN 502, PARTNER_UNAVAILABLE 503.",
               request=SimulationCreateSerializer,
               responses={201: SimulationSerializer, **errors(400, 404, 409, 422, 502, 503)})
@api_view(["POST"])
def simulation_create(request):
    s = SimulationCreateSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    d = s.validated_data
    simulation = services.create_simulation(
        get_object_or_404(MarginConsult, pk=d["consult_id"], operator_id=operators.current_id()), fee_table_id=d["fee_table_id"],
        installments=d["installments"], disbursed_amount=d["disbursed_amount"],
        installment_value=d["installment_value"],
    )
    return Response(simulation_data(simulation), status=status.HTTP_201_CREATED)


@extend_schema(tags=TAG, summary="Digitar proposta no parceiro",
               description="Só parceiros com `capabilities.proposal` (hoje C6). Uma proposta por simulação "
                           "(PROPOSAL_EXISTS 409).",
               request=ProposalCreateSerializer,
               responses={201: ProposalCreatedSerializer, **errors(400, 404, 409, 422, 502, 503)})
@api_view(["POST"])
def proposal_create(request):
    s = ProposalCreateSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    d = s.validated_data
    proposal = services.create_proposal(
        get_object_or_404(Simulation.objects.select_related("consult"), pk=d["simulation_id"],
                          consult__operator_id=operators.current_id()),
        ProposalRequest(simulation_external_id="", cpf="",
                        phone=Phone(country_code="55", area_code=d["phone"][:2], number=d["phone"][2:]),
                        address=Address(**d["address"]), bank_account=BankAccount(**d["bank_account"])),
    )
    return Response({"id": str(proposal.id), "number": proposal.number}, status=status.HTTP_201_CREATED)
