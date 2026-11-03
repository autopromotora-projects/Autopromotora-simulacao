from django.urls import path

from . import views

urlpatterns = [
    path("consults/", views.consult_create),
    path("consults/<uuid:pk>/", views.consult_detail),
    path("fee-tables/", views.fee_tables),
    path("simulations/", views.simulation_create),
    path("proposals/", views.proposal_create),
]
