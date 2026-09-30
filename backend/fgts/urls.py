from django.urls import path

from . import views

urlpatterns = [
    path("balance-queries/", views.balance_query_create),
    path("balance-queries/<uuid:pk>/", views.balance_query_detail),
    path("balance-queries/<uuid:pk>/refresh/", views.balance_query_refresh),
    path("fee-tables/", views.fee_tables),
    path("simulations/", views.simulation_create),
]
