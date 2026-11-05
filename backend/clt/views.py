from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from integrations.base.types import Address, BankAccount, ConsultRequest, Device, Phone, ProposalRequest

from . import services
from .models import MarginConsult, Simulation
from .serializers import (
    ConsultCreateSerializer, ProposalCreateSerializer, SimulationCreateSerializer, _str, consult_data, simulation_data,
)


@api_view(["POST"])
def consult_create(request):
    s = ConsultCreateSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    d = s.validated_data
    consult = services.create_consult(d["partner"], ConsultRequest(
        cpf=d["cpf"], provider=d["provider"], name=d["name"], gender=d["gender"], birth_date=d["birth_date"],
        email=d["email"], device=Device(**d["device"]),
        phone=Phone(country_code="55", area_code=d["phone"][:2], number=d["phone"][2:]) if d["phone"] else None,
    ))
    return Response({"id": str(consult.id), "status": consult.status}, status=status.HTTP_202_ACCEPTED)


@api_view(["GET"])
def consult_detail(request, pk):
    return Response(consult_data(services.refresh_consult(get_object_or_404(MarginConsult, pk=pk))))


@api_view(["GET"])
def fee_tables(request):
    partner = request.query_params.get("partner", "")
    provider = (request.query_params.get("provider") or "").lower() or None
    return Response([
        {"id": t.id, "label": t.label, "monthly_rate": _str(t.monthly_rate), "annual_rate": _str(t.annual_rate),
         "is_default": t.is_default, "installment_options": list(t.installment_options)}
        for t in services.list_fee_tables(partner, provider)
    ])


@api_view(["POST"])
def simulation_create(request):
    s = SimulationCreateSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    d = s.validated_data
    simulation = services.create_simulation(
        get_object_or_404(MarginConsult, pk=d["consult_id"]), fee_table_id=d["fee_table_id"],
        installments=d["installments"], disbursed_amount=d["disbursed_amount"],
        installment_value=d["installment_value"],
    )
    return Response(simulation_data(simulation), status=status.HTTP_201_CREATED)


@api_view(["POST"])
def proposal_create(request):
    s = ProposalCreateSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    d = s.validated_data
    proposal = services.create_proposal(
        get_object_or_404(Simulation.objects.select_related("consult"), pk=d["simulation_id"]),
        ProposalRequest(simulation_external_id="", cpf="",
                        phone=Phone(country_code="55", area_code=d["phone"][:2], number=d["phone"][2:]),
                        address=Address(**d["address"]), bank_account=BankAccount(**d["bank_account"])),
    )
    return Response({"id": str(proposal.id), "number": proposal.number}, status=status.HTTP_201_CREATED)
