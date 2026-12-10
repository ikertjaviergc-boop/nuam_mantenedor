import datetime
import json

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render
from django.views.decorators.http import require_safe

from .models import LogAuditoria
from .servicios import registrar


def _fecha(texto):
    try:
        return datetime.date.fromisoformat(texto)
    except ValueError:
        return None


@login_required
@require_safe
def registro_cambios(request):
    """Consulta de solo lectura del registro de auditoría. El Supervisor ve todo; el Administrador, solo
    los eventos de seguridad y administración (no los datos de negocio)."""
    usuario = request.user
    if usuario.tiene_permiso('auditoria.ver'):
        consulta = LogAuditoria.objects.all()
    elif usuario.tiene_permiso('seguridad.ver_registro'):
        consulta = LogAuditoria.objects.filter(
            categoria__in=[LogAuditoria.Categoria.SEGURIDAD, LogAuditoria.Categoria.ADMINISTRACION])
    else:
        registrar(request, 'acceso_denegado', detalle={'ruta': request.path, 'motivo': 'sin permiso de auditoría'})
        return render(request, '403.html', status=403)

    persona = request.GET.get('usuario', '').strip()
    accion = request.GET.get('accion', '').strip()
    categoria = request.GET.get('categoria', '')
    desde, hasta = _fecha(request.GET.get('desde', '')), _fecha(request.GET.get('hasta', ''))
    if persona:
        consulta = consulta.filter(usuario_texto__icontains=persona)
    if accion:
        consulta = consulta.filter(accion__icontains=accion)
    if categoria in LogAuditoria.Categoria.values:
        consulta = consulta.filter(categoria=categoria)
    if desde:
        consulta = consulta.filter(fecha_hora__date__gte=desde)
    if hasta:
        consulta = consulta.filter(fecha_hora__date__lte=hasta)

    pagina = Paginator(consulta.order_by('-fecha_hora', '-pk'), 50).get_page(request.GET.get('page'))
    for fila in pagina:
        fila.resumen = json.dumps(fila.detalle_json, ensure_ascii=False)[:300]
    sin_pagina = request.GET.copy()
    sin_pagina.pop('page', None)
    return render(request, 'auditoria/registro.html', {
        'pagina': pagina, 'categorias': LogAuditoria.Categoria.choices, 'qs_filtros': sin_pagina.urlencode(),
        'filtros': {'usuario': persona, 'accion': accion, 'categoria': categoria,
                    'desde': request.GET.get('desde', ''), 'hasta': request.GET.get('hasta', '')}})
