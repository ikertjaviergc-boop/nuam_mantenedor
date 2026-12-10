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

application = get_wsgi_application()