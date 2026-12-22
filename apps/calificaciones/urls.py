from django.urls import path

from . import views, views_cargas, views_extra

urlpatterns = [
    path('calificaciones/', views.lista, name='calificaciones_lista'),
    path('calificaciones/nueva/', views.crear, name='calificaciones_crear'),
    path('calificaciones/<int:pk>/editar/', views.editar, name='calificaciones_editar'),
    path('calificaciones/<int:pk>/eliminar/', views.eliminar, name='calificaciones_eliminar'),
    path('cargas/', views_cargas.cargas_lista, name='cargas_lista'),
    path('cargas/subir/', views_cargas.cargas_subir, name='cargas_subir'),
    path('cargas/plantilla/<str:modo>/', views_cargas.cargas_plantilla, name='cargas_plantilla'),
    path('cargas/<int:pk>/', views_cargas.cargas_detalle, name='cargas_detalle'),
    path('cargas/<int:pk>/confirmar/', views_cargas.cargas_confirmar, name='cargas_confirmar'),
    path('calificaciones/nueva-por-montos/', views_extra.crear_por_montos, name='calificaciones_crear_montos'),
    path('historico/', views_extra.historico, name='historico'),
    path('historico/exportar/', views_extra.historico_exportar, name='historico_exportar'),
    path('comparador/', views_extra.comparador, name='comparador'),
    path('instrumentos/', views_extra.instrumentos_lista, name='instrumentos_lista'),
    path('instrumentos/nuevo/', views_extra.instrumento_crear, name='instrumento_crear'),
    path('instrumentos/<int:pk>/editar/', views_extra.instrumento_editar, name='instrumento_editar'),
]
