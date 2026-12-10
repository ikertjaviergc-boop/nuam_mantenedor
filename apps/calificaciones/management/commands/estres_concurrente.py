import http.client
import threading
import time
from http.cookies import SimpleCookie
from importlib import import_module
from urllib.parse import urlparse

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.cuentas.models import Usuario

RUTAS = ['/calificaciones/', '/calificaciones/?ejercicio=2025', '/calificaciones/?origen=bolsa',
         '/calificaciones/?q=a', '/historico/', '/comparador/']


class Command(BaseCommand):
    help = ('Prueba de estrés: N usuarios simultáneos consultando el sistema (que debe estar en marcha con runserver '
            'o Docker). Mide percentil 95 y tasa de error contra el criterio de aceptación.')

    def add_arguments(self, parser):
        parser.add_argument('--url', default='http://127.0.0.1:8000')
        parser.add_argument('--usuarios', type=int, default=50)
        parser.add_argument('--segundos', type=int, default=30)
        parser.add_argument('--usuario', default='corredor_a', help='Usuario existente cuya sesión se usa.')

    def handle(self, *args, **opciones):
        usuario = Usuario.objects.filter(username=opciones['usuario'], is_active=True).first()
        if usuario is None:
            self.stderr.write(f'No existe el usuario «{opciones["usuario"]}». Ejecute crear_demo.')
            return
        destino = urlparse(opciones['url'])
        motor = import_module(settings.SESSION_ENGINE)
        sesion = motor.SessionStore()
        sesion['_auth_user_id'] = str(usuario.pk)
        sesion['_auth_user_backend'] = 'django.contrib.auth.backends.ModelBackend'
        sesion['_auth_user_hash'] = usuario.get_session_auth_hash()
        sesion['ultima_actividad'] = time.time()
        sesion.create()

        tiempos, errores, cerrojo = [], [], threading.Lock()
        fin = time.monotonic() + opciones['segundos']

        def trabajador(indice):
            cookies = {'sessionid': sesion.session_key}
            conexion = http.client.HTTPConnection(destino.hostname, destino.port or 80, timeout=30)
            numero = indice
            while time.monotonic() < fin:
                ruta = RUTAS[numero % len(RUTAS)]
                numero += 1
                inicio = time.perf_counter()
                try:
                    conexion.request('GET', ruta, headers={'Cookie': '; '.join(f'{k}={v}' for k, v in cookies.items())})
                    respuesta = conexion.getresponse()
                    respuesta.read()
                    duracion = time.perf_counter() - inicio
                    for cabecera in respuesta.headers.get_all('Set-Cookie') or []:
                        galleta = SimpleCookie()
                        galleta.load(cabecera)
                        cookies.update({k: m.value for k, m in galleta.items()})
                    with cerrojo:
                        (tiempos if respuesta.status == 200 else errores).append(
                            duracion if respuesta.status == 200 else (ruta, respuesta.status))
                except Exception as error:               # tiempo de espera, conexión rechazada, etc.
                    with cerrojo:
                        errores.append((ruta, type(error).__name__))
                    conexion.close()
                    conexion = http.client.HTTPConnection(destino.hostname, destino.port or 80, timeout=30)

        inicio_total = time.monotonic()
        hilos = [threading.Thread(target=trabajador, args=(i,)) for i in range(opciones['usuarios'])]
        for hilo in hilos:
            hilo.start()
        for hilo in hilos:
            hilo.join()
        duracion_total = time.monotonic() - inicio_total
        sesion.delete()

        total = len(tiempos) + len(errores)
        if not total:
            self.stderr.write('No se completó ninguna solicitud. ¿Está el servidor en marcha?')
            return
        ordenados = sorted(tiempos)
        p = lambda q: ordenados[min(len(ordenados) - 1, int(len(ordenados) * q))] if ordenados else float('nan')
        tasa_error = 100 * len(errores) / total
        self.stdout.write(f'Usuarios simultáneos: {opciones["usuarios"]} | duración: {duracion_total:.0f} s | solicitudes: {total}')
        self.stdout.write(f'Rendimiento: {total / duracion_total:.1f} solicitudes/s')
        self.stdout.write(f'Tiempo de respuesta: mediana {p(0.5):.3f} s | p95 {p(0.95):.3f} s | máximo {max(ordenados, default=float("nan")):.3f} s')
        self.stdout.write(f'Errores: {len(errores)} ({tasa_error:.2f} %) {sorted(set(map(str, errores)))[:3]}')
        cumple = tasa_error < 1 and ordenados and p(0.95) < 2
        estilo = self.style.SUCCESS if cumple else self.style.ERROR
        self.stdout.write(estilo(f'Criterio (p95 < 2 s y errores < 1 %): {"CUMPLE" if cumple else "NO CUMPLE"}'))
