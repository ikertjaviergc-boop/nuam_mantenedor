import os

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.http import HttpResponse

from apps.auditoria.models import LogAuditoria
from apps.auditoria.servicios import registrar
from dominio import carga_csv as csvc

from .carga import aplicar, planificar, resumen
from .models import DocumentoCarga
from .servicios import ambito_edicion
from .views import _denegar

DATOS = LogAuditoria.Categoria.DATOS
TIPOS_MIME_CSV = {'text/csv', 'application/csv', 'text/plain', 'application/vnd.ms-excel', 'text/x-csv'}


def _ambito_carga(usuario):
    """(origen, corredor) si el usuario puede cargar archivos; None si no."""
    if usuario.tiene_permiso('cargas.subir_propias') or usuario.tiene_permiso('cargas.subir_bolsa'):
        return ambito_edicion(usuario)
    return None


def _documentos(ambito):
    """Documentos del ámbito del usuario: los de su corredora, o los de Bolsa (sin corredora)."""
    return DocumentoCarga.objects.filter(corredor=ambito[1])


@login_required
def cargas_lista(request):
    ambito = _ambito_carga(request.user)
    if ambito is None:
        return _denegar(request, 'sin permiso para cargar archivos')
    documentos = _documentos(ambito).select_related('usuario')[:50]
    return render(request, 'cargas/lista.html', {
        'documentos': documentos, 'modos': DocumentoCarga.Modo.choices, 'max_mb': csvc.MAX_BYTES // (1024 * 1024)})


@require_POST
@login_required
def cargas_subir(request):
    ambito = _ambito_carga(request.user)
    if ambito is None:
        return _denegar(request, 'sin permiso para cargar archivos')

    modo = request.POST.get('modo', '')
    archivo = request.FILES.get('archivo')
    error = None
    if modo not in DocumentoCarga.Modo.values:
        error = 'Elija el tipo de carga.'
    elif archivo is None or not archivo.name.lower().endswith('.csv'):
        error = 'Suba un archivo con extensión .csv.'
    elif archivo.content_type not in TIPOS_MIME_CSV:
        error = 'El tipo de archivo no es CSV.'
    elif archivo.size > csvc.MAX_BYTES:
        error = f'El archivo supera el máximo de {csvc.MAX_BYTES // (1024 * 1024)} MB.'
    if error:
        messages.error(request, error)
        return redirect('cargas_lista')

    contenido = archivo.read()
    plan = planificar(contenido, modo, ambito)
    documento = DocumentoCarga.objects.create(
        corredor=ambito[1], usuario=request.user, modo=modo,
        nombre_archivo=os.path.basename(archivo.name)[:255],
        hash_sha256=plan.resultado.hash_sha256, tamano_bytes=len(contenido),
        contenido=contenido.decode('utf-8-sig', errors='replace').replace('\x00', ''),
        resumen_json=resumen(plan))
    registrar(request, 'carga_previsualizada', categoria=DATOS, detalle={
        'entidad': 'documento_carga', 'id': documento.pk, 'archivo': documento.nombre_archivo,
        'hash_sha256': documento.hash_sha256, 'filas': plan.resultado.total_filas,
        'errores': len(plan.resultado.errores)})
    return redirect('cargas_detalle', pk=documento.pk)


@login_required
def cargas_detalle(request, pk):
    ambito = _ambito_carga(request.user)
    if ambito is None:
        return _denegar(request, 'sin permiso para cargar archivos')
    documento = get_object_or_404(_documentos(ambito), pk=pk)
    datos = documento.resumen_json
    puede_confirmar = (datos.get('estado') == 'previsualizado' and datos.get('errores_total', 1) == 0
                       and datos.get('filas_validas', 0) > 0)
    return render(request, 'cargas/detalle.html', {
        'documento': documento, 'datos': datos, 'puede_confirmar': puede_confirmar,
        'hay_mas_errores': datos.get('errores_total', 0) > len(datos.get('errores', []))})


@require_POST
@login_required
def cargas_confirmar(request, pk):
    ambito = _ambito_carga(request.user)
    if ambito is None:
        return _denegar(request, 'sin permiso para cargar archivos')
    get_object_or_404(_documentos(ambito), pk=pk)           # 404 si el documento no es de su ámbito

    with transaction.atomic():
        documento = _documentos(ambito).select_for_update().get(pk=pk)
        if documento.resumen_json.get('estado') == 'confirmado':
            messages.info(request, 'Esta carga ya fue aplicada; no se repite.')
            return redirect('cargas_detalle', pk=pk)

        plan = planificar(documento.contenido.encode('utf-8'), documento.modo, ambito)   # se revalida
        if not plan.es_aplicable:
            documento.resumen_json = resumen(plan)
            documento.save(update_fields=['resumen_json'])
            messages.error(request, 'El archivo tiene errores: no se guardó nada.')
            return redirect('cargas_detalle', pk=pk)

        creadas, ids_actualizadas = aplicar(plan, documento, request.user, ambito)
        documento.resumen_json = {
            **resumen(plan, 'confirmado'), 'creadas': creadas, 'actualizadas': len(ids_actualizadas),
            'confirmado_por': request.user.get_username(), 'confirmado_en': timezone.now().isoformat()}
        documento.save(update_fields=['resumen_json'])
        registrar(request, 'carga_confirmada', categoria=DATOS, detalle={
            'entidad': 'documento_carga', 'id': documento.pk, 'archivo': documento.nombre_archivo,
            'hash_sha256': documento.hash_sha256, 'creadas': creadas, 'actualizadas': len(ids_actualizadas),
            'ids_actualizadas': ids_actualizadas[:500]})
    messages.success(request, f'Carga aplicada: {creadas} creadas y {len(ids_actualizadas)} actualizadas.')
    return redirect('cargas_detalle', pk=pk)
@login_required
def cargas_plantilla(request, modo):
    """Descarga un CSV de ejemplo (UTF-8 con BOM) listo para llenar en Excel."""
    if _ambito_carga(request.user) is None:
        return _denegar(request, 'sin permiso para descargar plantillas')
    if modo not in DocumentoCarga.Modo.values:
        messages.error(request, 'Tipo de plantilla inválido.')
        return redirect('cargas_lista')

    if modo == DocumentoCarga.Modo.FACTORES:
        columnas = ['nemotecnico', 'ejercicio', 'secuencia', 'fecha_pago', 'descripcion', 'isfut']
        columnas += [f'factor_{n:02d}' for n in range(8, 38)]
        ejemplo = ['AESANDES', '2025', '20001', '2025-05-02', 'Dividendo ejemplo (factores)', 'Sí']
        ejemplo += ['0.45000000', '0.30000000', '0.10000000'] + ['0'] * 27
        nombre = 'plantilla_carga_factores.csv'
    else:
        columnas = ['nemotecnico', 'ejercicio', 'secuencia', 'fecha_pago', 'descripcion', 'isfut', 'monto_dividendo']
        columnas += [f'monto_{n:02d}' for n in range(8, 38)]
        ejemplo = ['AESANDES', '2025', '30001', '2025-05-02', 'Dividendo ejemplo (montos)', 'Sí', '1000']
        ejemplo += ['450', '300', '100'] + ['0'] * 27
        nombre = 'plantilla_carga_montos.csv'

    contenido = '\ufeff' + ','.join(columnas) + '\n' + ','.join(ejemplo) + '\n'
    respuesta = HttpResponse(contenido, content_type='text/csv; charset=utf-8')
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre}"'
    return respuesta