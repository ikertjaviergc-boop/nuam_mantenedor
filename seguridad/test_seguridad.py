"""Pruebas unitarias de la lógica de seguridad (no requieren Django).

Ejecutar:  python -m unittest seguridad.test_seguridad -v
"""
import unittest

from seguridad import politica, totp

# Vectores de prueba oficiales del RFC 6238 (HMAC-SHA1, 8 dígitos)
SECRETO_RFC = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'  # "12345678901234567890" en base32
VECTORES_RFC = [
    (59, '94287082'),
    (1111111109, '07081804'),
    (1111111111, '14050471'),
    (1234567890, '89005924'),
    (2000000000, '69279037'),
    (20000000000, '65353130'),
]


class PruebasTOTP(unittest.TestCase):
    def test_vectores_oficiales_rfc_6238(self):
        for instante, esperado in VECTORES_RFC:
            with self.subTest(instante=instante):
                self.assertEqual(totp._hotp(SECRETO_RFC, instante // 30, 8), esperado)

    def test_secreto_generado_es_base32_de_32_caracteres(self):
        secreto = totp.generar_secreto()
        self.assertEqual(len(secreto), 32)
        self.assertEqual(len(totp.codigo(secreto)), 6)

    def test_acepta_codigo_vigente_y_ventana_de_un_paso(self):
        ahora = 1_700_000_000
        for desfase in (-30, 0, 30):
            cod = totp.codigo(SECRETO_RFC, ahora + desfase)
            self.assertIsNotNone(totp.verificar(SECRETO_RFC, cod, ahora=ahora))

    def test_rechaza_codigo_fuera_de_la_ventana(self):
        ahora = 1_700_000_000
        viejo = totp.codigo(SECRETO_RFC, ahora - 90)
        self.assertIsNone(totp.verificar(SECRETO_RFC, viejo, ahora=ahora))

    def test_rechaza_reutilizacion_del_mismo_codigo(self):
        ahora = 1_700_000_000
        cod = totp.codigo(SECRETO_RFC, ahora)
        paso = totp.verificar(SECRETO_RFC, cod, ahora=ahora)
        self.assertIsNotNone(paso)
        self.assertIsNone(totp.verificar(SECRETO_RFC, cod, ultimo_paso=paso, ahora=ahora))

    def test_rechaza_formatos_invalidos(self):
        for malo in ('', '12345', '1234567', 'abcdef', None):
            self.assertIsNone(totp.verificar(SECRETO_RFC, malo, ahora=1_700_000_000))

    def test_acepta_codigo_con_espacios(self):
        ahora = 1_700_000_000
        cod = totp.codigo(SECRETO_RFC, ahora)
        self.assertIsNotNone(totp.verificar(SECRETO_RFC, f'{cod[:3]} {cod[3:]}', ahora=ahora))

    def test_uri_de_aprovisionamiento(self):
        uri = totp.uri_aprovisionamiento('ABC234', 'jperez')
        self.assertTrue(uri.startswith('otpauth://totp/'))
        self.assertIn('secret=ABC234', uri)
        self.assertIn('digits=6', uri)


class PruebasPolitica(unittest.TestCase):
    def test_parametros_de_bloqueo(self):
        self.assertEqual(politica.MAX_INTENTOS_FALLIDOS, 3)
        self.assertEqual(politica.INACTIVIDAD_SEGUNDOS, 600)

    def test_admin_no_tiene_permisos_sobre_calificaciones(self):
        permisos = politica.PERMISOS[politica.ADMIN]
        self.assertFalse(any(p.startswith(('calificaciones.', 'cargas.')) for p in permisos))

    def test_admin_gestiona_usuarios_y_los_demas_no(self):
        self.assertTrue(politica.tiene_permiso(politica.ADMIN, 'usuarios.gestionar'))
        for rol in (politica.CORREDOR, politica.ANALISTA, politica.SUPERVISOR):
            self.assertFalse(politica.tiene_permiso(rol, 'usuarios.gestionar'))

    def test_supervisor_es_solo_lectura(self):
        for permiso in politica.PERMISOS[politica.SUPERVISOR]:
            self.assertFalse(permiso.endswith(('editar_propias', 'editar_bolsa')))
            self.assertFalse(permiso.startswith('cargas.'))

    def test_instrumentos_los_registran_corredor_y_analista_pero_solo_el_analista_los_gestiona(self):
        self.assertTrue(politica.tiene_permiso(politica.CORREDOR, 'instrumentos.registrar'))
        self.assertFalse(politica.tiene_permiso(politica.CORREDOR, 'instrumentos.gestionar'))
        self.assertTrue(politica.tiene_permiso(politica.ANALISTA, 'instrumentos.gestionar'))
        for rol in (politica.SUPERVISOR, politica.ADMIN):
            self.assertFalse(politica.tiene_permiso(rol, 'instrumentos.registrar'))

    def test_el_admin_no_ve_datos_de_negocio(self):
        for permiso in ('comparador.ver', 'historico.ver', 'auditoria.ver', 'instrumentos.registrar'):
            self.assertFalse(politica.tiene_permiso(politica.ADMIN, permiso), permiso)

    def test_el_equipo_del_admin_no_se_bloquea_por_inactividad_pero_el_de_los_demas_si(self):
        self.assertFalse(politica.bloquea_equipo_por_inactividad(politica.ADMIN))
        for rol in (politica.CORREDOR, politica.ANALISTA, politica.SUPERVISOR):
            self.assertTrue(politica.bloquea_equipo_por_inactividad(rol), rol)

    def test_rol_desconocido_no_tiene_permisos(self):
        self.assertFalse(politica.tiene_permiso('intruso', 'usuarios.gestionar'))

    def test_desbloqueo_por_intentos_fallidos(self):
        d = politica.puede_desbloquear
        self.assertTrue(d(politica.SUPERVISOR, 1))
        self.assertTrue(d(politica.ADMIN, 1))
        self.assertFalse(d(politica.ANALISTA, 1))
        self.assertFalse(d(politica.CORREDOR, 1))

    def test_desbloqueo_por_inactividad_exige_rango_superior(self):
        d = politica.puede_desbloquear
        C, A, S, D = politica.CORREDOR, politica.ANALISTA, politica.SUPERVISOR, politica.ADMIN
        self.assertTrue(d(S, 10, C, 20))
        self.assertTrue(d(S, 10, A, 20))
        self.assertFalse(d(S, 10, S, 20))      # mismo rango
        self.assertTrue(d(D, 10, S, 20))
        self.assertFalse(d(A, 10, C, 20))      # el analista no tiene permiso de desbloqueo

    def test_nadie_se_desbloquea_a_si_mismo(self):
        self.assertFalse(politica.puede_desbloquear(politica.ADMIN, 5, politica.ADMIN, 5))
        self.assertFalse(politica.puede_desbloquear(politica.SUPERVISOR, 5, politica.CORREDOR, 5))

    def test_admin_bloqueado_solo_lo_reactiva_otro_admin(self):
        d = politica.puede_desbloquear
        self.assertTrue(d(politica.ADMIN, 2, politica.ADMIN, 1))
        self.assertFalse(d(politica.SUPERVISOR, 2, politica.ADMIN, 1))


if __name__ == '__main__':
    unittest.main()
