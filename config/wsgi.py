import os
import django
from django.core.management import call_command
from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

try:
    call_command('migrate', interactive=False)
    demo_pw = os.environ.get('DEMO_PASSWORD')
    if demo_pw:
        from apps.cuentas.models import Usuario
        call_command('crear_demo')
        for u in Usuario.objects.filter(
            username__in=['corredor_a', 'corredor_b', 'analista', 'supervisor', 'admin_nuam']
        ):
            u.set_password(demo_pw)
            u.save(update_fields=['password'])
except Exception as e:
    print(f"Error en inicialización al inicio: {e}")

application = get_wsgi_application()