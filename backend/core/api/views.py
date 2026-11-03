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
            "capabilities": {
                "balance_mode": caps.balance_mode.value,
                "requires_fee_table": caps.requires_fee_table,
                "min_installments": caps.min_installments,
                "max_installments": caps.max_installments,
            },
        })
    return Response(result)

