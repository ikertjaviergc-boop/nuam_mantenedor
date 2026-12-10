"""Ingreso por montos, histórico, comparador y mantenedor de instrumentos."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_safe

from apps.auditoria.models import LogAuditoria
from apps.auditoria.servicios import registrar
from dominio import exportar
from dominio import factores as fx

from .forms import CalificacionPorMontosForm, InstrumentoForm
from .models import CalificacionTributaria as C
from .models import Instrumento
from .servicios import (ambito_edicion, bolsa_con_versiones_locales, calificaciones_visibles, diferencias,
                        instantanea, locales_con_bolsa)
from .views import _auditar, _denegar

PERMISOS_HISTORICO = ('historico.ver_propio', 'historico.ver', 'historico.ver_bolsa')


# ------------------------------------------------------------------ ingreso por montos (HU-02)

@login_required
def crear_por_montos(request):
    ambito = ambito_edicion(request.user)
    if ambito is None:
        return _denegar(request, 'sin permiso de escritura de calificaciones')
    form = CalificacionPorMontosForm(request.POST or None, ambito=ambito)
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            calificacion = C(
                origen=ambito[0], corredor=ambito[1], instrumento=d['instrumento'], ejercicio=d['ejercicio'],
                fecha_pago=d['fecha_pago'], descripcion=d['descripcion'], secuencia=d['secuencia'],
                isfut=d['isfut'], fuente=C.Fuente.MANUAL, creado_por=request.user, actualizado_por=request.user,
                **{fx.nombre_columna(n): valor for n, valor in form.factores.items()})
            calificacion.save()
            _auditar(request, 'calificacion_creada', calificacion, despues={
                **instantanea(calificacion), 'via': 'montos', 'monto_dividendo': str(d['monto_dividendo'])})
        messages.success(request, 'Calificación creada con factores calculados desde los montos.')
        return redirect('calificaciones_lista')
    return render(request, 'calificaciones/formulario_montos.html', {'form': form})


# ------------------------------------------------------------------ histórico (HU-10)

def _ejercicio_elegido(request, ejercicios):
    pedido = request.GET.get('ejercicio', '')
    if pedido.isdigit() and int(pedido) in ejercicios:
        return int(pedido)
    anteriores = [e for e in ejercicios if e < timezone.localdate().year]
    return anteriores[0] if anteriores else (ejercicios[0] if ejercicios else None)


def _contexto_historico(request):
    base = calificaciones_visibles(request.user)
    ejercicios = list(base.order_by().values_list('ejercicio', flat=True).distinct().order_by('-ejercicio'))
    elegido = _ejercicio_elegido(request, ejercicios)
    consulta = base.filter(ejercicio=elegido) if elegido else base.none()
    return ejercicios, elegido, consulta.select_related('instrumento', 'corredor').order_by(
        'instrumento__nemotecnico', 'secuencia')


@login_required
@require_safe
def historico(request):
    if not any(request.user.tiene_permiso(p) for p in PERMISOS_HISTORICO):
        return _denegar(request, 'sin permiso de consulta histórica')
    ejercicios, elegido, consulta = _contexto_historico(request)
    pagina = Paginator(consulta, 25).get_page(request.GET.get('page'))
    return render(request, 'calificaciones/historico.html', {
        'ejercicios': ejercicios, 'elegido': elegido, 'pagina': pagina})


@login_required
@require_safe
def historico_exportar(request):
    if not any(request.user.tiene_permiso(p) for p in PERMISOS_HISTORICO):
        return _denegar(request, 'sin permiso de consulta histórica')
    _, elegido, consulta = _contexto_historico(request)
    if elegido is None:
        messages.error(request, 'No hay ejercicios para exportar.')
        return redirect('historico')
    filas = []
    for c in consulta:
        fila = {'nemotecnico': c.instrumento.nemotecnico, 'ejercicio': c.ejercicio, 'secuencia': c.secuencia,
                'fecha_pago': c.fecha_pago.isoformat(), 'descripcion': c.descripcion,
                'isfut': 'Sí' if c.isfut else 'No'}
        fila.update({fx.nombre_columna(n): format(v, 'f') for n, v in c.factores.items()})
        filas.append(fila)
    registrar(request, 'exportacion_historico', categoria=LogAuditoria.Categoria.DATOS,
              detalle={'entidad': 'historico', 'ejercicio': elegido, 'filas': len(filas)})
    respuesta = HttpResponse('\ufeff' + exportar.a_csv(filas), content_type='text/csv; charset=utf-8')
    respuesta['Content-Disposition'] = f'attachment; filename="declaracion_{elegido}.csv"'
    return respuesta


# ------------------------------------------------------------------ comparador Corredor vs Bolsa (HU-09, HU-12)

@login_required
@require_safe
def comparador(request):
    usuario = request.user
    if not usuario.tiene_permiso('comparador.ver'):
        return _denegar(request, 'sin permiso para comparar origenes')

    if usuario.tiene_permiso('calificaciones.ver_bolsa'):                 # Analista: solo Bolsa + conteo
        pagina = Paginator(bolsa_con_versiones_locales().select_related('instrumento').order_by(
            '-ejercicio', 'instrumento__nemotecnico', 'secuencia'), 10).get_page(request.GET.get('page'))
        return render(request, 'calificaciones/comparador.html', {'modo_analista': True, 'pagina': pagina})

    pagina = Paginator(locales_con_bolsa(usuario).select_related('instrumento', 'corredor').order_by(
        '-ejercicio', 'instrumento__nemotecnico', 'secuencia'), 10).get_page(request.GET.get('page'))
    claves = Q()
    for local in pagina:
        claves |= Q(instrumento_id=local.instrumento_id, ejercicio=local.ejercicio, secuencia=local.secuencia)
    bolsas = {}
    if len(pagina):
        bolsas = {(b.instrumento_id, b.ejercicio, b.secuencia): b
                  for b in C.objects.filter(origen=C.Origen.BOLSA).filter(claves)}
    filas = []
    for local in pagina:
        bolsa = bolsas[(local.instrumento_id, local.ejercicio, local.secuencia)]
        filas.append({'local': local, 'bolsa': bolsa, 'diferencias': diferencias(local, bolsa)})
    return render(request, 'calificaciones/comparador.html', {'modo_analista': False, 'pagina': pagina, 'filas': filas})


# ------------------------------------------------------------------ instrumentos (HU-11)

def _auditar_instrumento(request, accion, instrumento, antes=None):
    despues = {'id': instrumento.pk, 'nemotecnico': instrumento.nemotecnico, 'nombre': instrumento.nombre,
               'mercado': instrumento.mercado, 'inscrito': instrumento.inscrito}
    registrar(request, accion, categoria=LogAuditoria.Categoria.DATOS, detalle={
        'entidad': 'instrumento', 'id': instrumento.pk, 'antes': antes, 'despues': despues})
    return despues


@login_required
@require_safe
def instrumentos_lista(request):
    if not request.user.tiene_permiso('instrumentos.registrar'):
        return _denegar(request, 'sin permiso para registrar instrumentos')
    consulta = Instrumento.objects.all()
    q = request.GET.get('q', '').strip()
    if q:
        consulta = consulta.filter(Q(nemotecnico__icontains=q) | Q(nombre__icontains=q))
    pagina = Paginator(consulta, 25).get_page(request.GET.get('page'))
    return render(request, 'instrumentos/lista.html', {
        'pagina': pagina, 'q': q, 'puede_gestionar': request.user.tiene_permiso('instrumentos.gestionar')})


@login_required
def instrumento_crear(request):
    if not request.user.tiene_permiso('instrumentos.registrar'):
        return _denegar(request, 'sin permiso para registrar instrumentos')
    puede_inscribir = request.user.tiene_permiso('instrumentos.gestionar')
    form = InstrumentoForm(request.POST or None, puede_inscribir=puede_inscribir)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            instrumento = form.save(commit=False)
            if not puede_inscribir:
                instrumento.inscrito = False
            instrumento.save()
            _auditar_instrumento(request, 'instrumento_creado', instrumento)
        messages.success(request, f'Instrumento {instrumento.nemotecnico} registrado'
                                  + ('' if instrumento.inscrito else ' como «No inscrito»') + '.')
        return redirect('instrumentos_lista')
    return render(request, 'instrumentos/formulario.html', {'form': form, 'titulo': 'Registrar instrumento'})


@login_required
def instrumento_editar(request, pk):
    if not request.user.tiene_permiso('instrumentos.gestionar'):
        return _denegar(request, 'sin permiso para gestionar instrumentos')
    instrumento = get_object_or_404(Instrumento, pk=pk)
    antes = {'id': pk, 'nemotecnico': instrumento.nemotecnico, 'nombre': instrumento.nombre,
             'mercado': instrumento.mercado, 'inscrito': instrumento.inscrito}
    form = InstrumentoForm(request.POST or None, instance=instrumento, puede_inscribir=True)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            instrumento = form.save()
            _auditar_instrumento(request, 'instrumento_editado', instrumento, antes=antes)
        messages.success(request, 'Instrumento actualizado.')
        return redirect('instrumentos_lista')
    return render(request, 'instrumentos/formulario.html', {'form': form, 'titulo': 'Editar instrumento'})
