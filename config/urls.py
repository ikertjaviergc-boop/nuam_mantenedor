from django.urls import include, path

urlpatterns = [
    path('', include('apps.cuentas.urls')),
    path('', include('apps.calificaciones.urls')),
    path('', include('apps.auditoria.urls')),
]
