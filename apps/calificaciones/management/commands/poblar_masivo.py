import random
import time

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.calificaciones import datos_prueba as dp
from apps.calificaciones.models import CalificacionTributaria as C
from apps.calificaciones.models import Instrumento
from apps.cuentas.models import Corredor
from dominio import factores as fx


class Command(BaseCommand):
    help = 'Puebla la base con calificaciones ficticias (Faker) para pruebas de volumen. Solo desarrollo.'

    def add_arguments(self, parser):
        parser.add_argument('--calificaciones', type=int, default=10000)
        parser.add_argument('--semilla', type=int, default=42)

    def handle(self, *args, **opciones):
        total, semilla = opciones['calificaciones'], opciones['semilla']
        fake = dp.crear_faker(semilla)
        rng = random.Random(semilla)
        inicio = time.perf_counter()

        corredoras = list(Corredor.objects.all())
        if not corredoras:
            corredoras = [Corredor.objects.create(nombre=fake.company(), rut=fake.numerify('76.###.###-#'))
                          for _ in range(3)]

        mercados = Instrumento.Mercado.values
        codigos = dp.generar_nemotecnicos(fake, max(20, total // 50))
        Instrumento.objects.bulk_create(
            [Instrumento(nemotecnico=f'{c}X', nombre=fake.company()[:150], mercado=rng.choice(mercados),
                         inscrito=rng.random() < 0.9) for c in codigos],
            ignore_conflicts=True)
        instrumentos = list(Instrumento.objects.filter(nemotecnico__in=[f'{c}X' for c in codigos]))

        # Secuencias únicas y crecientes: ninguna llave se repite.
        secuencia = (C.objects.order_by('-secuencia').values_list('secuencia', flat=True).first() or 20000) + 1
        lote, creadas = [], 0
        with transaction.atomic():
            for _ in range(total):
                es_corredor = rng.random() < 0.7
                datos = dp.datos_calificacion(fake, rng)
                lote.append(C(
                    origen=C.Origen.CORREDOR if es_corredor else C.Origen.BOLSA,
                    corredor=rng.choice(corredoras) if es_corredor else None,
                    instrumento=rng.choice(instrumentos), secuencia=secuencia, fuente=C.Fuente.SISTEMA,
                    **datos, **{fx.nombre_columna(n): v for n, v in dp.factores_validos(rng).items()}))
                secuencia += 1
                if len(lote) == 1000:
                    C.objects.bulk_create(lote)
                    creadas += len(lote)
                    lote = []
            if lote:
                C.objects.bulk_create(lote)
                creadas += len(lote)

        self.stdout.write(self.style.SUCCESS(
            f'{creadas} calificaciones creadas en {time.perf_counter() - inicio:.1f} s '
            f'(semilla {semilla}). Total en la base: {C.objects.count()}.'))
