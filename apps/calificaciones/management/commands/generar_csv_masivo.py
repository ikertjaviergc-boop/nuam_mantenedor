import json
import time
from pathlib import Path

from django.core.management.base import BaseCommand

from apps.calificaciones import datos_prueba as dp
from dominio import carga_csv as csvc
from dominio import factores as fx


class Command(BaseCommand):
    help = 'Genera un CSV masivo con Faker (con errores inyectados) y compara lo esperado contra lo detectado.'

    def add_arguments(self, parser):
        parser.add_argument('--filas', type=int, default=1000)
        parser.add_argument('--errores', type=float, default=5.0, help='Porcentaje de filas con error (0 a 100).')
        parser.add_argument('--semilla', type=int, default=42, help='Misma semilla = mismo archivo.')
        parser.add_argument('--salida', default='', help='Ruta del CSV (por defecto ejemplos/masivo_<filas>.csv).')

    def handle(self, *args, **opciones):
        filas, errores, semilla = opciones['filas'], opciones['errores'], opciones['semilla']
        if filas < 3:
            self.stderr.write('Use al menos 3 filas.')
            return
        texto, esperados = dp.generar_csv(filas, errores, semilla)

        ruta = Path(opciones['salida'] or f'ejemplos/masivo_{filas}.csv')
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(texto, encoding='utf-8', newline='')
        ruta.with_name(ruta.stem + '_esperados.json').write_text(
            json.dumps([e.__dict__ for e in esperados], ensure_ascii=False, indent=2), encoding='utf-8')

        inicio = time.perf_counter()
        resultado = csvc.procesar_csv(texto, csvc.MODO_FACTORES, secuencia_minima=fx.SECUENCIA_MINIMA_CORREDOR)
        duracion = time.perf_counter() - inicio
        c = dp.comparar(esperados, resultado)

        por_tipo = {}
        for e in esperados:
            por_tipo[e.tipo] = por_tipo.get(e.tipo, 0) + 1
        self.stdout.write(f'Archivo generado: {ruta}  (semilla {semilla})')
        self.stdout.write(f'Filas: {filas} | errores inyectados: {len(esperados)} {por_tipo}')
        self.stdout.write('--- ESPERADO vs OBTENIDO ---')
        self.stdout.write(f'Errores esperados:            {c.esperados}')
        self.stdout.write(f'Detectados correctamente:     {c.detectados_ok}')
        self.stdout.write(f'No detectados (faltan):       {len(c.no_detectados)} {c.no_detectados[:5]}')
        self.stdout.write(f'Falsos positivos (sobran):    {len(c.inesperados)} {c.inesperados[:5]}')
        self.stdout.write(f'Tiempo de validación:         {duracion:.3f} s')
        veredicto = 'APROBADO' if c.coincide else 'RECHAZADO'
        estilo = self.style.SUCCESS if c.coincide else self.style.ERROR
        self.stdout.write(estilo(f'Resultado: {veredicto}'))
