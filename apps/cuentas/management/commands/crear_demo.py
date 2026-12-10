import os
import secrets

from django.core.management.base import BaseCommand

from apps.cuentas.models import Corredor, Rol, Usuario


class Command(BaseCommand):
    help = 'Crea corredoras y un usuario de ejemplo por rol (solo para desarrollo y pruebas).'

    def handle(self, *args, **opciones):
        clave = os.environ.get('DEMO_PASSWORD') or secrets.token_urlsafe(12)
        corredora_a, _ = Corredor.objects.get_or_create(rut='76.111.111-1', defaults={'nombre': 'Corredora Demo A'})
        corredora_b, _ = Corredor.objects.get_or_create(rut='76.222.222-2', defaults={'nombre': 'Corredora Demo B'})
        ejemplos = [
            ('corredor_a', Rol.CORREDOR, corredora_a),
            ('corredor_b', Rol.CORREDOR, corredora_b),
            ('analista', Rol.ANALISTA, None),
            ('supervisor', Rol.SUPERVISOR, None),
            ('admin_nuam', Rol.ADMIN, None),
        ]
        for username, rol, corredora in ejemplos:
            usuario, creado = Usuario.objects.get_or_create(
                username=username,
                defaults={'email': f'{username}@demo.nuam.local', 'rol': rol, 'corredor': corredora},
            )
            if creado:
                usuario.set_password(clave)
                usuario.save()
                self.stdout.write(f'Creado {username} ({rol})')
            else:
                self.stdout.write(f'Ya existía {username}; no se modificó.')
        self.stdout.write(self.style.SUCCESS(
            f'Contraseña inicial de los usuarios nuevos: {clave}\n'
            'Cada uno configurará su verificación en dos pasos en el primer ingreso.'))
