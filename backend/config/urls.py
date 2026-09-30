from django.urls import include, path

from core.webhooks.views import partner_webhook

urlpatterns = [
    path("api/", include("core.api.urls")),
    path("api/fgts/", include("fgts.urls")),
    path("api/clt/", include("clt.urls")),
    path("webhooks/<slug:partner>/<slug:event>/<str:secret>/", partner_webhook, name="partner-webhook"),
]
