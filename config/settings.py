"""Configuración del Mantenedor de Calificaciones Tributarias NUAM.

Todo lo sensible (claves, base de datos, HTTPS) se lee desde variables de
entorno; ver .env.example.
"""
import os
from pathlib import Path
from urllib.parse import urlparse

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(nombre, defecto=False):
    valor = os.environ.get(nombre, str(defecto))
    return valor.strip().lower() in ('1', 'true', 'si', 'sí', 'yes')


# Soporta tanto DEBUG como DJANGO_DEBUG
if 'DEBUG' in os.environ:
    DEBUG = env_bool('DEBUG', False)
else:
    DEBUG = env_bool('DJANGO_DEBUG', True)

USAR_HTTPS = env_bool('DJANGO_HTTPS', False)

CLAVE_DESARROLLO = 'inseguro-solo-desarrollo'
SECRET_KEY = (
    os.environ.get('SECRET_KEY')
    or os.environ.get('DJANGO_SECRET_KEY')
    or CLAVE_DESARROLLO
)
if not DEBUG and SECRET_KEY == CLAVE_DESARROLLO:
    raise ImproperlyConfigured('Defina SECRET_KEY o DJANGO_SECRET_KEY cuando DEBUG=False.')

# Soporta ALLOWED_HOSTS y DJANGO_ALLOWED_HOSTS + dominio de Render por defecto
_hosts_env = (
    os.environ.get('ALLOWED_HOSTS')
    or os.environ.get('DJANGO_ALLOWED_HOSTS')
    or 'localhost,127.0.0.1'
)
ALLOWED_HOSTS = [h.strip() for h in _hosts_env.split(',') if h.strip()]
for _host_render in ('nuam-mantenedor-euiq.onrender.com', '.onrender.com'):
    if _host_render not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_host_render)

# Orígenes confiables para formularios POST (login) en Render
CSRF_TRUSTED_ORIGINS = [
    'https://nuam-mantenedor-euiq.onrender.com',
]
if os.environ.get('RENDER_EXTERNAL_URL'):
    CSRF_TRUSTED_ORIGINS.append(os.environ['RENDER_EXTERNAL_URL'])

# Render termina SSL en su balanceador de carga y reenvía X-Forwarded-Proto
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

INSTALLED_APPS = [
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'apps.cuentas',
    'apps.auditoria',
    'apps.calificaciones',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'apps.cuentas.middleware.CabecerasSeguridadMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    # Seguridad propia: identifica el equipo y aplica bloqueos (ver apps/cuentas/middleware.py)
    'apps.cuentas.middleware.TerminalMiddleware',
    'apps.cuentas.middleware.InactividadMiddleware',
]

ROOT_URLCONF = 'config.urls'
WSGI_APPLICATION = 'config.wsgi.application'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'apps.cuentas.contexto.politica_seguridad',
            ],
        },
    },
]

# --- Base de datos: DATABASE_URL (Render), PostgreSQL manual o SQLite local ---
DATABASE_URL = os.environ.get('DATABASE_URL', '').strip()

if DATABASE_URL:
    _db = urlparse(DATABASE_URL)
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': _db.path.lstrip('/'),
            'USER': _db.username or '',
            'PASSWORD': _db.password or '',
            'HOST': _db.hostname or '',
            'PORT': str(_db.port or 5432),
        }
    }
elif os.environ.get('DB_ENGINE', 'sqlite') == 'postgres':
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ.get('DB_NAME', 'nuam'),
            'USER': os.environ.get('DB_USER', 'nuam'),
            'PASSWORD': os.environ.get('DB_PASSWORD', ''),
            'HOST': os.environ.get('DB_HOST', 'localhost'),
            'PORT': os.environ.get('DB_PORT', '5432'),
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

AUTH_USER_MODEL = 'cuentas.Usuario'
LOGIN_URL = 'ingresar'
LOGIN_REDIRECT_URL = 'inicio'

# --- Contraseñas: PBKDF2 (por defecto de Django) y largo mínimo de 12 ---
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
     'OPTIONS': {'min_length': 12}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# --- Sesión y cookies ---
_EN_HTTPS = USAR_HTTPS or bool(os.environ.get('RENDER'))
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Strict'
SESSION_COOKIE_SECURE = _EN_HTTPS
SESSION_COOKIE_AGE = 8 * 60 * 60          # tope absoluto; la inactividad la controla el middleware
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
CSRF_COOKIE_SAMESITE = 'Strict'
CSRF_COOKIE_SECURE = _EN_HTTPS
X_FRAME_OPTIONS = 'DENY'
SECURE_CONTENT_TYPE_NOSNIFF = True
if USAR_HTTPS:
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 31536000

SECURE_REDIRECT_EXEMPT = [r'^salud/$']        # el chequeo de salud responde también por HTTP
TERMINAL_COOKIE = 'nuam_terminal'

LANGUAGE_CODE = 'es-cl'
TIME_ZONE = 'America/Santiago'
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# --- Registro (logs) ---
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {'simple': {'format': '%(asctime)s %(levelname)s %(name)s %(message)s'}},
    'handlers': {'consola': {'class': 'logging.StreamHandler', 'formatter': 'simple'}},
    'loggers': {
        'nuam.auditoria': {'handlers': ['consola'], 'level': 'INFO', 'propagate': False},
        'django.request': {'handlers': ['consola'], 'level': 'ERROR', 'propagate': False},
    },
}