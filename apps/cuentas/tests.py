"""Pruebas de la política de seguridad: bloqueo por equipo, 2FA y roles.

Ejecutar:  python manage.py test
"""
import time
from io import StringIO

from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

from apps.auditoria.models import LogAuditoria
from seguridad import totp

from .models import Corredor, Rol, Terminal, Usuario
from .utiles_pruebas import CLAVE, codigo_valido, crear_usuario, iniciar_sesion


def bloquear_por_inactividad(client, usuario):
    iniciar_sesion(client, usuario)
    sesion = client.session
    sesion['ultima_actividad'] = time.time() - 700   # más de 10 minutos
    sesion.save()
    return client.get(reverse('inicio'))


def desbloquear(client, autorizador):
    return client.post(reverse('bloqueado'), {
        'username': autorizador.username, 'password': CLAVE, 'codigo': codigo_valido(autorizador)})


class BasePruebas(TestCase):
    def setUp(self):
        self.corredora, _ = Corredor.objects.get_or_create(
            rut='76.111.111-1',
            defaults={'nombre': 'Corredora A'},
        )


class PruebasIntentosFallidos(BasePruebas):
    def test_tres_intentos_bloquean_el_equipo_y_no_la_cuenta(self):
        usuario = crear_usuario('cor1', Rol.CORREDOR, self.corredora)
        for _ in range(2):
            r = self.client.post(reverse('ingresar'), {'username': 'cor1', 'password': 'incorrecta'})
            self.assertEqual(r.status_code, 200)
        r = self.client.post(reverse('ingresar'), {'username': 'cor1', 'password': 'incorrecta'})
        self.assertRedirects(r, reverse('bloqueado'))

        usuario.refresh_from_db()
        self.assertTrue(usuario.is_active)                       # la cuenta sigue activa
        # En este equipo ya no se puede ingresar, ni con la clave correcta
        r = self.client.post(reverse('ingresar'), {'username': 'cor1', 'password': CLAVE})
        self.assertRedirects(r, reverse('bloqueado'))
        # Desde otro equipo la misma cuenta ingresa sin problemas
        otro_equipo = Client(REMOTE_ADDR='10.0.0.2', HTTP_USER_AGENT='OtroEquipo/1.0')
        self.assertRedirects(iniciar_sesion(otro_equipo, usuario), reverse('inicio'))

    def test_dos_intentos_no_bloquean(self):
        crear_usuario('cor1', Rol.CORREDOR, self.corredora)
        for _ in range(2):
            self.client.post(reverse('ingresar'), {'username': 'cor1', 'password': 'incorrecta'})
        self.assertFalse(Terminal.objects.get().bloqueado)

    def test_el_codigo_2fa_incorrecto_tambien_cuenta_como_intento(self):
        usuario = crear_usuario('cor1', Rol.CORREDOR, self.corredora)
        self.client.post(reverse('ingresar'), {'username': 'cor1', 'password': CLAVE})
        for _ in range(3):
            r = self.client.post(reverse('verificar_2fa'), {'codigo': '000000'})
        self.assertRedirects(r, reverse('bloqueado'))
        self.assertTrue(Terminal.objects.get().bloqueado)


class PruebasVerificacionDosPasos(BasePruebas):
    def test_todos_los_roles_exigen_segundo_factor(self):
        for i, rol in enumerate(Rol.values):
            with self.subTest(rol=rol):
                usuario = crear_usuario(f'u{i}', rol, self.corredora if rol == Rol.CORREDOR else None)
                cliente = Client()
                r = cliente.post(reverse('ingresar'), {'username': usuario.username, 'password': CLAVE})
                self.assertRedirects(r, reverse('verificar_2fa'))
                self.assertEqual(cliente.get(reverse('inicio')).status_code, 302)   # aún sin sesión
                r = cliente.post(reverse('verificar_2fa'), {'codigo': codigo_valido(usuario)})
                self.assertRedirects(r, reverse('inicio'))

    def test_primer_ingreso_obliga_a_configurar_2fa(self):
        usuario = Usuario(username='nuevo', email='nuevo@prueba.cl', rol=Rol.ANALISTA)
        usuario.set_password(CLAVE)
        usuario.save()
        r = self.client.post(reverse('ingresar'), {'username': 'nuevo', 'password': CLAVE})
        self.assertRedirects(r, reverse('configurar_2fa'))
        usuario.refresh_from_db()
        r = self.client.post(reverse('configurar_2fa'), {'codigo': totp.codigo(usuario.totp_secreto)})
        self.assertRedirects(r, reverse('inicio'))
        usuario.refresh_from_db()
        self.assertTrue(usuario.totp_confirmado)

    def test_un_codigo_no_se_puede_reutilizar(self):
        usuario = crear_usuario('cor1', Rol.CORREDOR, self.corredora)
        codigo = codigo_valido(usuario)
        self.client.post(reverse('ingresar'), {'username': 'cor1', 'password': CLAVE})
        self.client.post(reverse('verificar_2fa'), {'codigo': codigo})
        self.client.post(reverse('salir'))
        self.client.post(reverse('ingresar'), {'username': 'cor1', 'password': CLAVE})
        r = self.client.post(reverse('verificar_2fa'), {'codigo': codigo})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Código incorrecto')


class PruebasInactividadYDesbloqueo(BasePruebas):
    def test_inactividad_bloquea_el_equipo_no_la_cuenta(self):
        usuario = crear_usuario('cor1', Rol.CORREDOR, self.corredora)
        r = bloquear_por_inactividad(self.client, usuario)
        self.assertRedirects(r, reverse('bloqueado'))
        terminal = Terminal.objects.get()
        self.assertTrue(terminal.bloqueado)
        self.assertEqual(terminal.motivo, Terminal.Motivo.INACTIVIDAD)
        usuario.refresh_from_db()
        self.assertTrue(usuario.is_active)

    def test_desbloqueo_exige_un_rango_superior(self):
        corredor = crear_usuario('cor1', Rol.CORREDOR, self.corredora)
        analista = crear_usuario('ana1', Rol.ANALISTA)
        supervisor = crear_usuario('sup1', Rol.SUPERVISOR)
        bloquear_por_inactividad(self.client, corredor)

        self.assertEqual(desbloquear(self.client, corredor).status_code, 200)   # no puede reactivarse a sí mismo
        self.assertEqual(desbloquear(self.client, analista).status_code, 200)   # sin permiso de desbloqueo
        self.assertTrue(Terminal.objects.get().bloqueado)

        self.assertRedirects(desbloquear(self.client, supervisor), reverse('ingresar'))
        terminal = Terminal.objects.get()
        self.assertFalse(terminal.bloqueado)
        self.assertEqual(terminal.desbloqueado_por, supervisor)

    def test_supervisor_bloqueado_solo_lo_reactiva_un_admin(self):
        supervisor = crear_usuario('sup1', Rol.SUPERVISOR)
        otro_supervisor = crear_usuario('sup2', Rol.SUPERVISOR)
        admin = crear_usuario('adm1', Rol.ADMIN)
        bloquear_por_inactividad(self.client, supervisor)
        self.assertEqual(desbloquear(self.client, otro_supervisor).status_code, 200)
        self.assertEqual(desbloquear(self.client, supervisor).status_code, 200)
        self.assertRedirects(desbloquear(self.client, admin), reverse('ingresar'))

    def test_bloqueo_por_intentos_lo_reactiva_supervisor_o_admin(self):
        crear_usuario('cor1', Rol.CORREDOR, self.corredora)
        analista = crear_usuario('ana1', Rol.ANALISTA)
        supervisor = crear_usuario('sup1', Rol.SUPERVISOR)
        for _ in range(3):
            self.client.post(reverse('ingresar'), {'username': 'cor1', 'password': 'incorrecta'})
        self.assertEqual(desbloquear(self.client, analista).status_code, 200)
        self.assertRedirects(desbloquear(self.client, supervisor), reverse('ingresar'))
        self.assertEqual(Terminal.objects.get().intentos_fallidos, 0)


class PruebasRoles(BasePruebas):
    def test_solo_el_admin_gestiona_usuarios(self):
        corredor = crear_usuario('cor1', Rol.CORREDOR, self.corredora)
        iniciar_sesion(self.client, corredor)
        self.assertEqual(self.client.get(reverse('usuarios_lista')).status_code, 403)
        self.assertTrue(LogAuditoria.objects.filter(accion='acceso_denegado').exists())

        admin = crear_usuario('adm1', Rol.ADMIN)
        cliente_admin = Client()
        iniciar_sesion(cliente_admin, admin)
        self.assertEqual(cliente_admin.get(reverse('usuarios_lista')).status_code, 200)

    def test_admin_crea_un_usuario_y_queda_registrado(self):
        admin = crear_usuario('adm1', Rol.ADMIN)
        iniciar_sesion(self.client, admin)
        r = self.client.post(reverse('usuario_crear'), {
            'username': 'nuevo', 'email': 'nuevo@prueba.cl', 'first_name': 'Nueva', 'last_name': 'Persona',
            'rol': Rol.CORREDOR, 'corredor': self.corredora.pk, 'password': 'Temporal-Clave-2026'})
        self.assertRedirects(r, reverse('usuarios_lista'))
        nuevo = Usuario.objects.get(username='nuevo')
        self.assertEqual(nuevo.rol, Rol.CORREDOR)
        self.assertFalse(nuevo.totp_confirmado)
        self.assertTrue(LogAuditoria.objects.filter(accion='usuario_creado').exists())

    def test_contrasena_corta_es_rechazada(self):
        admin = crear_usuario('adm1', Rol.ADMIN)
        iniciar_sesion(self.client, admin)
        r = self.client.post(reverse('usuario_crear'), {
            'username': 'nuevo', 'email': 'nuevo@prueba.cl', 'rol': Rol.ANALISTA, 'password': 'Corta1!'})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Usuario.objects.filter(username='nuevo').exists())

    def test_un_corredor_exige_corredora(self):
        admin = crear_usuario('adm1', Rol.ADMIN)
        iniciar_sesion(self.client, admin)
        r = self.client.post(reverse('usuario_crear'), {
            'username': 'sin_corredora', 'email': 'x@prueba.cl', 'rol': Rol.CORREDOR,
            'password': 'Temporal-Clave-2026'})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Usuario.objects.filter(username='sin_corredora').exists())


class PruebasAuditoria(BasePruebas):
    def test_el_registro_es_de_solo_insercion(self):
        registro = LogAuditoria.objects.create(accion='prueba')
        registro.accion = 'alterado'
        with self.assertRaises(PermissionError):
            registro.save()
        with self.assertRaises(PermissionError):
            registro.delete()
        with self.assertRaises(PermissionError):
            LogAuditoria.objects.all().update(accion='x')
        with self.assertRaises(PermissionError):
            LogAuditoria.objects.all().delete()

    def test_el_ingreso_exitoso_queda_registrado(self):
        usuario = crear_usuario('cor1', Rol.CORREDOR, self.corredora)
        iniciar_sesion(self.client, usuario)
        self.assertTrue(LogAuditoria.objects.filter(accion='login_exitoso', usuario=usuario).exists())


class PruebasAdministradorSinBloqueoDeEquipo(BasePruebas):
    def test_la_inactividad_cierra_la_sesion_del_admin_pero_no_bloquea_el_equipo(self):
        admin = crear_usuario('adm1', Rol.ADMIN)
        iniciar_sesion(self.client, admin)
        sesion = self.client.session
        sesion['ultima_actividad'] = time.time() - 700            # más de 10 minutos
        sesion.save()
        r = self.client.get(reverse('inicio'))
        self.assertRedirects(r, reverse('ingresar'))
        self.assertFalse(Terminal.objects.get().bloqueado)
        self.assertEqual(self.client.get(reverse('inicio')).status_code, 302)      # la sesión ya no existe
        evento = LogAuditoria.objects.get(accion='sesion_cerrada_inactividad')
        self.assertEqual((evento.usuario, evento.detalle_json['equipo_bloqueado']), (admin, False))
        self.assertFalse(LogAuditoria.objects.filter(accion='terminal_bloqueado_inactividad').exists())
        self.assertRedirects(iniciar_sesion(self.client, admin), reverse('inicio'))   # vuelve a entrar en el mismo equipo

    def test_los_demas_roles_siguen_bloqueando_el_equipo_por_inactividad(self):
        supervisor = crear_usuario('sup1', Rol.SUPERVISOR)
        bloquear_por_inactividad(self.client, supervisor)
        self.assertTrue(Terminal.objects.get().bloqueado)

    def test_el_admin_reactiva_el_equipo_bloqueado_de_otros(self):
        corredor = crear_usuario('cor1', Rol.CORREDOR, self.corredora)
        admin = crear_usuario('adm1', Rol.ADMIN)
        bloquear_por_inactividad(self.client, corredor)
        self.assertRedirects(desbloquear(self.client, admin), reverse('ingresar'))
        self.assertFalse(Terminal.objects.get().bloqueado)

    def test_el_admin_reactiva_su_propio_equipo_tras_fallos_de_ingreso(self):
        admin = crear_usuario('adm1', Rol.ADMIN)
        for _ in range(3):
            self.client.post(reverse('ingresar'), {'username': 'adm1', 'password': 'incorrecta'})
        self.assertTrue(Terminal.objects.get().bloqueado)
        self.assertRedirects(desbloquear(self.client, admin), reverse('ingresar'))
        self.assertFalse(Terminal.objects.get().bloqueado)

    def test_la_cuenta_del_admin_nunca_se_bloquea(self):
        admin = crear_usuario('adm1', Rol.ADMIN)
        for _ in range(6):
            self.client.post(reverse('ingresar'), {'username': 'adm1', 'password': 'incorrecta'})
        admin.refresh_from_db()
        self.assertTrue(admin.is_active)
        self.assertRedirects(iniciar_sesion(Client(REMOTE_ADDR='10.0.0.2', HTTP_USER_AGENT='OtroEquipo/1.0'), admin), reverse('inicio'))     # desde otro equipo entra

    def test_comando_de_recuperacion_reactiva_equipos_y_deja_registro(self):
        bloquear_por_inactividad(self.client, crear_usuario('cor1', Rol.CORREDOR, self.corredora))
        salida = StringIO()
        call_command('desbloquear_equipos', stdout=salida)                 # sin opciones: solo lista
        self.assertTrue(Terminal.objects.get().bloqueado)
        self.assertIn('inactividad', salida.getvalue().lower())
        call_command('desbloquear_equipos', '--todos', stdout=salida)
        self.assertFalse(Terminal.objects.get().bloqueado)
        self.assertTrue(LogAuditoria.objects.filter(accion='terminal_desbloqueado_consola').exists())