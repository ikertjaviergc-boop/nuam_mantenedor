from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.auditoria.models import LogAuditoria
from apps.auditoria.servicios import registrar
from dominio import factores as fx

from .forms import CalificacionForm
from .models import CalificacionTributaria as C
from .models import Instrumento
from .servicios import ambito_edicion, calificaciones_visibles, instantanea, puede_editar, puede_eliminar

PERMISOS_VER = ('calificaciones.ver_propias', 'calificaciones.ver_bolsa', 'calificaciones.ver_todas')


def _denegar(request, motivo):
    registrar(request, 'acceso_denegado', detalle={'ruta': request.path, 'motivo': motivo})
    return render(request, '403.html', status=403)


def _auditar(request, accion, calificacion, antes=None, despues=None):
    registrar(request, accion, categoria=LogAuditoria.Categoria.DATOS, detalle={
        'entidad': 'calificacion', 'id': calificacion.pk, 'antes': antes, 'despues': despues})


@login_required
def lista(request):
    if not any(request.user.tiene_permiso(p) for p in PERMISOS_VER):
        return _denegar(request, 'sin permiso de lectura de calificaciones')

    consulta = calificaciones_visibles(request.user).select_related('instrumento', 'corredor')
    q = request.GET.get('q', '').strip()
    mercado = request.GET.get('mercado', '')
    origen = request.GET.get('origen', '')
    ejercicio = request.GET.get('ejercicio', '').strip()
    if q:
        consulta = consulta.filter(instrumento__nemotecnico__icontains=q)
    if mercado in Instrumento.Mercado.values:
        consulta = consulta.filter(instrumento__mercado=mercado)
    if origen in C.Origen.values:
        consulta = consulta.filter(origen=origen)
    if ejercicio.isdigit():
        consulta = consulta.filter(ejercicio=int(ejercicio))

    pagina = Paginator(consulta.order_by('-ejercicio', 'instrumento__nemotecnico', 'secuencia'), 25).get_page(
        request.GET.get('page'))
    for fila in pagina:
            fila.editable = puede_editar(request.user, fila)
            fila.eliminable = puede_eliminar(request.user, fila)
            
    sin_pagina = request.GET.copy()
    sin_pagina.pop('page', None)
    return render(request, 'calificaciones/lista.html', {
        'pagina': pagina,
        'filtros': {'q': q, 'mercado': mercado, 'origen': origen, 'ejercicio': ejercicio},
        'mercados': Instrumento.Mercado.choices,
        'origenes': C.Origen.choices,
        'qs_filtros': sin_pagina.urlencode(),
        'puede_crear': ambito_edicion(request.user) is not None,
    })


@login_required
def crear(request):
    ambito = ambito_edicion(request.user)
    if ambito is None:
        return _denegar(request, 'sin permiso de escritura de calificaciones')
    form = CalificacionForm(request.POST or None, ambito=ambito)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            calificacion = form.save(commit=False)
            calificacion.fuente = C.Fuente.MANUAL
            calificacion.creado_por = calificacion.actualizado_por = request.user
            calificacion.save()
            _auditar(request, 'calificacion_creada', calificacion, despues=instantanea(calificacion))
        messages.success(request, 'Calificación creada.')
        return redirect('calificaciones_lista')
    return render(request, 'calificaciones/formulario.html', {'form': form, 'titulo': 'Nueva calificación'})


def _obtener_editable(request, pk):
    """Devuelve (calificacion, None) o (None, respuesta_de_error). 404 si no la ve; 403 si no la puede editar."""
    calificacion = get_object_or_404(calificaciones_visibles(request.user), pk=pk)
    if not puede_editar(request.user, calificacion):
        return None, _denegar(request, f'calificación {pk} de solo lectura')
    return calificacion, None


@login_required
def editar(request, pk):
    calificacion, error = _obtener_editable(request, pk)
    if error:
        return error
    antes = instantanea(calificacion)
    form = CalificacionForm(request.POST or None, instance=calificacion, ambito=ambito_edicion(request.user))
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            calificacion = form.save(commit=False)
            calificacion.actualizado_por = request.user
            calificacion.save()
            _auditar(request, 'calificacion_editada', calificacion, antes=antes, despues=instantanea(calificacion))
        messages.success(request, 'Calificación actualizada.')
        return redirect('calificaciones_lista')
    return render(request, 'calificaciones/formulario.html', {'form': form, 'titulo': 'Editar calificación'})


@login_required
def eliminar(request, pk):
    calificacion = get_object_or_404(calificaciones_visibles(request.user), pk=pk)
    if not puede_eliminar(request.user, calificacion):
        return _denegar(request, f'sin permiso para eliminar calificación {pk}')
    if request.method == 'POST':
        with transaction.atomic():
            antes = instantanea(calificacion)
            identificador = calificacion.pk
            calificacion.delete()
            registrar(request, 'calificacion_eliminada', categoria=LogAuditoria.Categoria.DATOS,
                      detalle={'entidad': 'calificacion', 'id': identificador, 'antes': antes, 'despues': None})
        messages.success(request, 'Calificación eliminada.')
        return redirect('calificaciones_lista')
    return render(request, 'calificaciones/confirmar_eliminar.html', {'calificacion': calificacion})
