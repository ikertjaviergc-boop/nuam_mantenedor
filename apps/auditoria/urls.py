from django.urls import path

from . import views

urlpatterns = [
    path('auditoria/', views.registro_cambios, name='registro_cambios'),
]
