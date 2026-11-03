from django.urls import path

from . import views

urlpatterns = [
    path("partners/", views.partners),
    path("auth/login/", views.login),
    path("auth/logout/", views.logout),
    path("auth/me/", views.me),
    path("auth/partners/<slug:slug>/", views.partner_login),
]
