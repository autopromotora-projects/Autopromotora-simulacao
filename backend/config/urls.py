from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from core.webhooks.views import partner_webhook

urlpatterns = [
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger"),
    path("api/", include("core.api.urls")),
    path("api/clt/", include("clt.urls")),
    path("webhooks/<slug:partner>/<slug:event>/<str:secret>/", partner_webhook, name="partner-webhook"),
]
