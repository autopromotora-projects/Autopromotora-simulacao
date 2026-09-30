from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from integrations.base.types import Installment

from . import services
from .models import BalanceQuery
from .serializers import (
    BalanceQueryCreateSerializer, SimulationCreateSerializer, _str, balance_query_data, simulation_data,
)


@api_view(["POST"])
def balance_query_create(request):
    s = BalanceQueryCreateSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    query = services.create_balance_query(**s.validated_data)
    return Response({"id": str(query.id), "status": query.status}, status=status.HTTP_202_ACCEPTED)


@api_view(["GET"])
def balance_query_detail(request, pk):
    return Response(balance_query_data(get_object_or_404(BalanceQuery, pk=pk)))


@api_view(["POST"])
def balance_query_refresh(request, pk):
    query = services.refresh_balance_query(get_object_or_404(BalanceQuery, pk=pk))
    return Response({"id": str(query.id), "status": query.status}, status=status.HTTP_202_ACCEPTED)


@api_view(["GET"])
def fee_tables(request):
    partner = request.query_params.get("partner", "")
    provider = (request.query_params.get("provider") or "").lower() or None
    tables = services.list_fee_tables(partner, provider)
    return Response([
        {"id": t.id, "label": t.label, "monthly_rate": _str(t.monthly_rate), "annual_rate": _str(t.annual_rate),
         "is_default": t.is_default}
        for t in tables
    ])


@api_view(["POST"])
def simulation_create(request):
    s = SimulationCreateSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    data = s.validated_data
    simulation = services.create_simulation(
        get_object_or_404(BalanceQuery, pk=data["balance_query_id"]),
        fee_table_id=data["fee_table_id"] or None,
        target_amount=data["target_amount"],
        installments=[Installment(i["due_date"], i["amount"]) for i in data["installments"]],
    )
    return Response(simulation_data(simulation), status=status.HTTP_201_CREATED)

