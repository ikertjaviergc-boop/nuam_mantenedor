from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = 'Aplica en PostgreSQL las restricciones que Django no expresa (trigger de auditoría y suma de factores).'

    def handle(self, *args, **opciones):
        if connection.vendor != 'postgresql':
            self.stdout.write('La base de datos no es PostgreSQL: no se aplican scripts SQL.')
            return
        for ruta in sorted(Path(settings.BASE_DIR, 'scripts', 'sql').glob('*.sql')):
            with connection.cursor() as cursor:
                cursor.execute(ruta.read_text(encoding='utf-8'))
            self.stdout.write(self.style.SUCCESS(f'Aplicado {ruta.name}'))
