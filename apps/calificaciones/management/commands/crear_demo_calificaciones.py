import datetime
from decimal import Decimal

from django.core.management.base import BaseCommand

from apps.calificaciones.models import CalificacionTributaria as C
from apps.calificaciones.models import Instrumento
from apps.cuentas.models import Corredor


class Command(BaseCommand):
    help = 'Crea instrumentos y calificaciones de ejemplo (corredor A y B + Bolsa). Solo desarrollo.'

    def handle(self, *args, **opciones):
        corredora_a, _ = Corredor.objects.get_or_create(rut='76.111.111-1', defaults={'nombre': 'Corredora Demo A'})
        corredora_b, _ = Corredor.objects.get_or_create(rut='76.222.222-2', defaults={'nombre': 'Corredora Demo B'})
        M = Instrumento.Mercado
        instrumentos = {}
        for nemo, nombre, mercado, inscrito in [
            ('AESANDES', 'AES Andes', M.ACCIONES, True), ('BCI', 'Banco de Crédito e Inversiones', M.ACCIONES, True),
            ('FALABELLA', 'Falabella', M.ACCIONES, False), ('CFIBCHBLEND', 'CFI BCH Blend', M.CFI, True)]:
            instrumentos[nemo], _ = Instrumento.objects.get_or_create(
                nemotecnico=nemo, defaults={'nombre': nombre, 'mercado': mercado, 'inscrito': inscrito})

        def crear(origen, corredora, nemo, secuencia, descripcion, dia, factores, isfut=False):
            calificacion, creada = C.objects.get_or_create(
                origen=origen, corredor=corredora, instrumento=instrumentos[nemo], ejercicio=2025, secuencia=secuencia,
                defaults={'fecha_pago': dia, 'descripcion': descripcion, 'isfut': isfut,
                          **{f'factor_{n:02d}': Decimal(v) for n, v in factores.items()}})
            self.stdout.write(f'{"Creada" if creada else "Ya existía"}: {calificacion}')

        d = datetime.date
        crear('corredor', corredora_a, 'AESANDES', 10482, 'Dividendo definitivo N° 42', d(2025, 4, 25),
              {8: '0.42150000', 9: '0.30000000'}, isfut=True)
        crear('bolsa', None, 'AESANDES', 10482, 'Dividendo definitivo N° 42', d(2025, 4, 25), {8: '0.40000000', 9: '0.30000000'}, True)
        crear('bolsa', None, 'BCI', 10831, 'Dividendo mínimo obligatorio', d(2025, 3, 28), {8: '0.65000000'})
        crear('corredor', corredora_b, 'FALABELLA', 11209, 'Dividendo provisorio', d(2025, 5, 15), {8: '0.30480000'})
        crear('bolsa', None, 'CFIBCHBLEND', 11504, 'Reparto de beneficios', d(2025, 6, 12), {8: '0.71240000'}, True)
        self.stdout.write(self.style.SUCCESS('Datos de ejemplo listos.'))
