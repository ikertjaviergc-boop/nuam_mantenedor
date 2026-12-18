import os
import django
from django.core.management import call_command
from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

try:
    call_command('migrate', interactive=False)
except Exception as e:
    print(f"Error ejecutando migraciones al inicio: {e}")

demo_password = os.environ.get('DEMO_PASSWORD', '').strip()
if len(demo_password) >= 12:
    try:
        call_command('crear_demo')
        from apps.cuentas.models import Usuario
        for username in ('corredor_a', 'corredor_b', 'analista', 'supervisor', 'admin_nuam'):
            usuario = Usuario.objects.filter(username=username).first()
            if usuario:
                usuario.set_password(demo_password)
                usuario.is_active = True
                usuario.save(update_fields=['password', 'is_active'])
        call_command('desbloquear_equipos', '--todos')
        print("Usuarios demo sincronizados con DEMO_PASSWORD y equipos desbloqueados.")
    except Exception as e:
        print(f"Error sincronizando usuarios demo al inicio: {e}")

application = get_wsgi_application()