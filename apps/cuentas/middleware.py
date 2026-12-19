import secrets
import time
import uuid

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse

from apps.auditoria.servicios import registrar
from seguridad import politica

from .models import Terminal

SALT_TERMINAL = 'nuam.terminal'
NAMESPACE_TERMINAL = uuid.UUID('6f8c2a1e-4b3d-4e9a-9c7b-2f5a8d1e3b4c')
CINCO_ANIOS = 60 * 60 * 24 * 365 * 5


class TerminalMiddleware:
    """Identifica el equipo por huella IP + User-Agent y cookie firmada.

    Así, abrir una pestaña de incógnito o borrar cookies no reinicia los
    intentos fallidos ni salta un bloqueo vigente.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path in ('/salud/', '/ops/desbloquear/'):   # no crean equipos ni bloquean recuperación
            return self.get_response(request)
        terminal, es_nuevo = self._obtener(request)
        request.terminal = terminal

        if terminal.bloqueado and request.path != reverse('bloqueado'):
            if request.user.is_authenticated:
                logout(request)
            response = redirect('bloqueado')
        else:
            response = self.get_response(request)

        if es_nuevo:
            response.set_signed_cookie(
                settings.TERMINAL_COOKIE, str(terminal.id), salt=SALT_TERMINAL,
                max_age=CINCO_ANIOS, httponly=True, samesite='Strict',
                secure=settings.SESSION_COOKIE_SECURE,
            )
        return response

    @staticmethod
    def _ip_cliente(request):
        reenviada = request.META.get('HTTP_X_FORWARDED_FOR', '')
        if reenviada:
            return reenviada.split(',')[0].strip()
        return request.META.get('REMOTE_ADDR', 'desconocida').strip()

    @classmethod
    def _id_por_red(cls, request):
        ip = cls._ip_cliente(request)
        agente = request.META.get('HTTP_USER_AGENT', '').strip()
        return uuid.uuid5(NAMESPACE_TERMINAL, f'{ip}|{agente}')

    @classmethod
    def _obtener(cls, request):
        id_red = cls._id_por_red(request)
        terminal_red = Terminal.objects.filter(id=id_red).first()
        if terminal_red and terminal_red.bloqueado:
            return terminal_red, False

        valor = request.get_signed_cookie(settings.TERMINAL_COOKIE, default=None, salt=SALT_TERMINAL)
        if valor:
            try:
                terminal, _ = Terminal.objects.get_or_create(id=uuid.UUID(valor))
                return terminal, False
            except ValueError:
                pass

        terminal, creado = Terminal.objects.get_or_create(id=id_red)
        return terminal, creado


class InactividadMiddleware:
    """Tras INACTIVIDAD_SEGUNDOS sin actividad bloquea el equipo (no la cuenta)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            ahora = time.time()
            ultima = request.session.get('ultima_actividad')
            if ultima is not None and ahora - ultima > politica.INACTIVIDAD_SEGUNDOS:
                usuario = request.user
                segundos = int(ahora - ultima)
                if not politica.bloquea_equipo_por_inactividad(usuario.rol):
                    # Administrador: se cierra la sesión pero el equipo NO se bloquea (siempre puede volver a entrar).
                    registrar(request, 'sesion_cerrada_inactividad', usuario=usuario,
                              detalle={'segundos_inactivo': segundos, 'equipo_bloqueado': False})
                    logout(request)
                    messages.info(request, 'Su sesión se cerró por inactividad. Ingrese nuevamente con su '
                                           'contraseña y su código de dos pasos.')
                    return redirect('ingresar')
                request.terminal.bloquear(Terminal.Motivo.INACTIVIDAD, usuario)
                registrar(request, 'terminal_bloqueado_inactividad', usuario=usuario,
                          detalle={'segundos_inactivo': segundos})
                logout(request)
                return redirect('bloqueado')
            request.session['ultima_actividad'] = ahora
        return self.get_response(request)


class CabecerasSeguridadMiddleware:
    """Content-Security-Policy con nonce por solicitud y cabeceras de endurecimiento."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.csp_nonce = secrets.token_urlsafe(16)
        response = self.get_response(request)
        response.headers.setdefault('Content-Security-Policy', (
            f"default-src 'self'; script-src 'self' 'nonce-{request.csp_nonce}'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'self'; object-src 'none'"))
        response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        response.headers.setdefault('Cross-Origin-Opener-Policy', 'same-origin')
        return response