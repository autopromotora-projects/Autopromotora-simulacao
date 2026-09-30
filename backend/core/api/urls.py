from django.urls import path

from . import views

urlpatterns = [
    path("partners/", views.partners),
    path("partners/<slug:slug>/login/", views.partner_login),
    path("partners/<slug:slug>/logout/", views.partner_logout),
]
