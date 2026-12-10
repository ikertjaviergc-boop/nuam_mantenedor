"""Carga masiva: planificar (validar + clasificar) y aplicar (guardar) un CSV."""
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

from dominio import carga_csv as csvc
from dominio import factores as fx

from .models import CalificacionTributaria as C
from .models import Instrumento
from .servicios import SECUENCIA_MINIMA

DESCRIPCION_CARGA = 'Carga masiva'
MAX_ERRORES_GUARDADOS = 200
CAMPOS_FACTOR = [fx.nombre_columna(n) for n in fx.NUMEROS]
CAMPOS_ACTUALIZABLES = CAMPOS_FACTOR + [
    'fecha_pago', 'descripcion', 'isfut', 'fuente', 'documento', 'actualizado_por', 'fecha_actualizacion']


@dataclass
class Plan:
    resultado: csvc.ResultadoCarga
    nuevas: list = field(default_factory=list)            # [(FilaValida, Instrumento)]
    actualizaciones: list = field(default_factory=list)   # [(FilaValida, CalificacionTributaria)]

    @property
    def es_aplicable(self):
        return self.resultado.es_valido


def planificar(contenido, modo, ambito):
    """Valida el archivo y decide, fila por fila, si crea o actualiza. No toca la base de datos."""
    origen, corredor = ambito
    resultado = csvc.procesar_csv(contenido, modo, secuencia_minima=SECUENCIA_MINIMA[origen])
    plan = Plan(resultado)
    if not resultado.filas:
        return plan

    nemotecnicos = {fila.nemotecnico for fila in resultado.filas}
    instrumentos = {i.nemotecnico: i for i in Instrumento.objects.filter(nemotecnico__in=nemotecnicos)}
    validas = []
    for fila in resultado.filas:
        if fila.nemotecnico in instrumentos:
            validas.append(fila)
        else:
            resultado.errores.append(csvc.ErrorFila(
                fila.linea, 'nemotecnico', f'El instrumento «{fila.nemotecnico}» no está registrado.'))
    if not validas:
        return plan

    consulta = C.objects.filter(
        origen=origen, instrumento__in=list(instrumentos.values()),
        ejercicio__in={f.ejercicio for f in validas}, secuencia__in={f.secuencia for f in validas})
    if origen == C.Origen.CORREDOR:
        consulta = consulta.filter(corredor=corredor)
    existentes = {(c.instrumento_id, c.ejercicio, c.secuencia): c for c in consulta}

    for fila in validas:
        instrumento = instrumentos[fila.nemotecnico]
        existente = existentes.get((instrumento.pk, fila.ejercicio, fila.secuencia))
        if existente:
            plan.actualizaciones.append((fila, existente))
        else:
            plan.nuevas.append((fila, instrumento))
    return plan


def resumen(plan, estado='previsualizado'):
    r = plan.resultado
    return {
        'estado': estado,
        'total_filas': r.total_filas,
        'filas_validas': len(plan.nuevas) + len(plan.actualizaciones),
        'filas_con_error': len(r.lineas_con_error),
        'errores_total': len(r.errores),
        'errores': [{'linea': e.linea, 'columna': e.columna, 'mensaje': e.mensaje}
                    for e in r.errores[:MAX_ERRORES_GUARDADOS]],
        'nuevas': len(plan.nuevas),
        'actualizadas': len(plan.actualizaciones),
    }


def aplicar(plan, documento, usuario, ambito):
    """Guarda el plan en una sola transacción. Devuelve (cantidad_creadas, ids_actualizadas)."""
    origen, corredor = ambito
    ahora, hoy = timezone.now(), timezone.localdate()

    nuevas = [
        C(origen=origen, corredor=corredor, instrumento=instrumento, ejercicio=fila.ejercicio,
          secuencia=fila.secuencia, fecha_pago=fila.fecha_pago or hoy,
          descripcion=fila.descripcion or DESCRIPCION_CARGA, isfut=bool(fila.isfut),
          fuente=C.Fuente.ARCHIVO, documento=documento, creado_por=usuario, actualizado_por=usuario,
          **{fx.nombre_columna(n): valor for n, valor in fila.factores.items()})
        for fila, instrumento in plan.nuevas
    ]

    actualizadas = []
    for fila, existente in plan.actualizaciones:
        for n, valor in fila.factores.items():
            setattr(existente, fx.nombre_columna(n), valor)
        if fila.fecha_pago:
            existente.fecha_pago = fila.fecha_pago
        if fila.descripcion:
            existente.descripcion = fila.descripcion
        if fila.isfut is not None:
            existente.isfut = fila.isfut
        existente.fuente = C.Fuente.ARCHIVO
        existente.documento = documento
        existente.actualizado_por = usuario
        existente.fecha_actualizacion = ahora
        actualizadas.append(existente)

    with transaction.atomic():
        C.objects.bulk_create(nuevas, batch_size=500)
        C.objects.bulk_update(actualizadas, CAMPOS_ACTUALIZABLES, batch_size=500)
    return len(nuevas), [c.pk for c in actualizadas]
