import statistics
import time

from django.core.management.base import BaseCommand
from django.core.paginator import Paginator
from django.db import transaction

from apps.calificaciones import datos_prueba as dp
from apps.calificaciones.models import CalificacionTributaria as C
from apps.calificaciones.carga import aplicar, planificar
from apps.calificaciones.models import DocumentoCarga, Instrumento
from apps.calificaciones.servicios import calificaciones_visibles
from apps.cuentas.models import Rol, Usuario
from dominio import carga_csv as csvc
from dominio import factores as fx


def medir(funcion, repeticiones):
    tiempos = []
    for _ in range(repeticiones):
        inicio = time.perf_counter()
        funcion()
        tiempos.append(time.perf_counter() - inicio)
    return tiempos


def primera_pagina(usuario, **filtros):
    consulta = calificaciones_visibles(usuario).select_related('instrumento', 'corredor').filter(**filtros)
    pagina = Paginator(consulta.order_by('-ejercicio', 'instrumento__nemotecnico', 'secuencia'), 25).get_page(1)
    return len(list(pagina)), pagina.paginator.count


def ciclo_carga(usuario, texto):
    """Valida y guarda un CSV completo; al final deshace todo (no deja datos en la base)."""
    contenido = texto.encode('utf-8')
    ambito = (C.Origen.CORREDOR, usuario.corredor)
    with transaction.atomic():
        for fila in csvc.procesar_csv(texto, csvc.MODO_FACTORES).filas:
            Instrumento.objects.get_or_create(nemotecnico=fila.nemotecnico, defaults={'mercado': 'acciones'})
        plan = planificar(contenido, csvc.MODO_FACTORES, ambito)
        documento = DocumentoCarga.objects.create(
            corredor=usuario.corredor, usuario=usuario, modo='factores', nombre_archivo='medicion.csv',
            hash_sha256=plan.resultado.hash_sha256, tamano_bytes=len(contenido), contenido=texto)
        aplicar(plan, documento, usuario, ambito)
        transaction.set_rollback(True)


class Command(BaseCommand):
    help = 'Mide tiempos reales (validación de CSV y consultas) y los compara con el criterio de aceptación.'

    def add_arguments(self, parser):
        parser.add_argument('--filas-csv', type=int, default=1000)
        parser.add_argument('--repeticiones', type=int, default=5)
        parser.add_argument('--semilla', type=int, default=42)

    def handle(self, *args, **opciones):
        rep, filas = opciones['repeticiones'], opciones['filas_csv']
        texto, _ = dp.generar_csv(filas, 0, opciones['semilla'])
        casos = [(f'Validar CSV de {filas} filas x 30 factores',
                  lambda: csvc.procesar_csv(texto, csvc.MODO_FACTORES, secuencia_minima=fx.SECUENCIA_MINIMA_CORREDOR), 1.0)]

        supervisor = Usuario.objects.filter(rol=Rol.SUPERVISOR).first()
        corredor = Usuario.objects.filter(rol=Rol.CORREDOR).first()
        total = C.objects.count()
        if supervisor and corredor and total:
            casos += [
                ('Listado (1ª página) · Supervisor, sin filtros', lambda: primera_pagina(supervisor), 0.5),
                ('Listado · Supervisor, filtro ejercicio 2025', lambda: primera_pagina(supervisor, ejercicio=2025), 0.5),
                ('Listado · Supervisor, filtro origen Bolsa', lambda: primera_pagina(supervisor, origen='bolsa'), 0.5),
                ('Listado · Corredor (aislamiento + prioridad)', lambda: primera_pagina(corredor), 0.5),
                (f'Carga completa de {filas} filas (validar + guardar)', lambda: ciclo_carga(corredor, texto), 5.0),
            ]
        else:
            self.stdout.write('Aviso: sin usuarios o sin calificaciones; solo se mide la validación del CSV. '
                              'Ejecute crear_demo y poblar_masivo para medir las consultas.')

        self.stdout.write(f'Calificaciones en la base: {total} | repeticiones: {rep}')
        self.stdout.write(f'{"Prueba":<52}{"mín":>8}{"mediana":>10}{"máx":>8}{"criterio":>10}  resultado')
        for nombre, funcion, criterio in casos:
            funcion()                                   # calentamiento (no se cuenta)
            t = medir(funcion, rep)
            mediana = statistics.median(t)
            veredicto = 'CUMPLE' if mediana < criterio else 'NO CUMPLE'
            self.stdout.write(f'{nombre:<52}{min(t):>7.3f}s{mediana:>9.3f}s{max(t):>7.3f}s{criterio:>9.1f}s  {veredicto}')
