from django.urls import path

from . import views

urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('salud/', views.salud, name='salud'),
    path('ingresar/', views.ingresar, name='ingresar'),
    path('verificar/', views.verificar_2fa, name='verificar_2fa'),
    path('2fa/configurar/', views.configurar_2fa, name='configurar_2fa'),
    path('salir/', views.salir, name='salir'),
    path('bloqueado/', views.bloqueado, name='bloqueado'),
    path('actividad/', views.actividad, name='actividad'),
    path('administracion/usuarios/', views.usuarios_lista, name='usuarios_lista'),
    path('administracion/usuarios/nuevo/', views.usuario_crear, name='usuario_crear'),
    path('administracion/usuarios/<int:pk>/estado/', views.usuario_estado, name='usuario_estado'),
    path('administracion/usuarios/<int:pk>/reset-2fa/', views.usuario_reset_2fa, name='usuario_reset_2fa'),
    path('ops/desbloquear/', views.desbloquear_externo, name='desbloquear_externo'),
]
