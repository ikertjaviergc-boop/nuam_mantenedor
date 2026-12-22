"""Reglas de acceso a calificaciones: qué ve y qué puede modificar cada rol."""
from django.db.models import Count, Exists, IntegerField, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce

from dominio import factores as fx

from .models import CalificacionTributaria as C


def calificaciones_visibles(usuario):
    """Consulta base según el rol (aislamiento por corredora incluido)."""
    if usuario.tiene_permiso('calificaciones.ver_todas'):                 # Supervisor/Auditor
        return C.objects.all()
    if usuario.tiene_permiso('calificaciones.ver_propias'):               # Corredor
        locales = C.objects.filter(
            origen=C.Origen.CORREDOR, corredor_id=usuario.corredor_id,
            instrumento_id=OuterRef('instrumento_id'), ejercicio=OuterRef('ejercicio'),
            secuencia=OuterRef('secuencia'))
        # Lo propio, más lo de Bolsa que no tenga una versión propia (la propia tiene prioridad)
        return C.objects.annotate(tiene_local=Exists(locales)).filter(
            Q(origen=C.Origen.CORREDOR, corredor_id=usuario.corredor_id)
            | Q(origen=C.Origen.BOLSA, tiene_local=False))
    if usuario.tiene_permiso('calificaciones.ver_bolsa'):                 # Analista Nuam
        return C.objects.filter(origen=C.Origen.BOLSA)
    return C.objects.none()                                               # Administrador: sin acceso


def ambito_edicion(usuario):
    """(origen, corredor) donde el usuario puede crear/editar, o None si es solo lectura."""
    if usuario.tiene_permiso('calificaciones.editar_propias') and usuario.corredor_id:
        return C.Origen.CORREDOR, usuario.corredor
    if usuario.tiene_permiso('calificaciones.editar_bolsa'):
        return C.Origen.BOLSA, None
    return None


def puede_editar(usuario, calificacion):
    ambito = ambito_edicion(usuario)
    if ambito is None:
        return False
    origen, corredor = ambito
    if calificacion.origen != origen:
        return False
    return origen == C.Origen.BOLSA or calificacion.corredor_id == corredor.pk

def puede_eliminar(usuario, calificacion):
    """Solo el Analista Nuam / Bolsa puede eliminar registros de origen Bolsa."""
    return (
        usuario.tiene_permiso('calificaciones.eliminar_bolsa')
        and calificacion.origen == C.Origen.BOLSA
    )

def instantanea(calificacion):
    """Foto de una calificación para el registro de auditoría (solo factores distintos de cero)."""
    return {
        'id': calificacion.pk,
        'instrumento': calificacion.instrumento.nemotecnico,
        'ejercicio': calificacion.ejercicio,
        'secuencia': calificacion.secuencia,
        'origen': calificacion.origen,
        'fecha_pago': calificacion.fecha_pago.isoformat(),
        'descripcion': calificacion.descripcion,
        'isfut': calificacion.isfut,
        'factores': {str(n): str(v) for n, v in calificacion.factores.items() if v},
    }


SECUENCIA_MINIMA = {C.Origen.CORREDOR: fx.SECUENCIA_MINIMA_CORREDOR, C.Origen.BOLSA: 1}


def _misma_llave(origen):
    return C.objects.filter(origen=origen, instrumento_id=OuterRef('instrumento_id'),
                            ejercicio=OuterRef('ejercicio'), secuencia=OuterRef('secuencia'))


def locales_con_bolsa(usuario):
    """Calificaciones de corredor que tienen homólogo en Bolsa (el corredor solo ve las suyas)."""
    consulta = C.objects.filter(origen=C.Origen.CORREDOR).annotate(
        hay_bolsa=Exists(_misma_llave(C.Origen.BOLSA))).filter(hay_bolsa=True)
    if not usuario.tiene_permiso('calificaciones.ver_todas'):
        consulta = consulta.filter(corredor_id=usuario.corredor_id)
    return consulta


def bolsa_con_versiones_locales():
    """Registros de Bolsa y cuántas corredoras tienen versión propia (solo el conteo, nunca sus valores)."""
    cuenta = _misma_llave(C.Origen.CORREDOR).order_by().values('instrumento_id').annotate(n=Count('pk')).values('n')
    return C.objects.filter(origen=C.Origen.BOLSA).annotate(
        n_locales=Coalesce(Subquery(cuenta, output_field=IntegerField()), Value(0))).filter(n_locales__gt=0)


def diferencias(local, bolsa):
    """[(numero_factor, valor_local, valor_bolsa)] solo donde los valores difieren."""
    resultado = []
    for n in fx.NUMEROS:
        columna = fx.nombre_columna(n)
        if getattr(local, columna) != getattr(bolsa, columna):
            resultado.append((n, getattr(local, columna), getattr(bolsa, columna)))
    return resultado
