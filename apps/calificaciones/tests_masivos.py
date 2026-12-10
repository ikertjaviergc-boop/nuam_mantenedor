"""Pruebas del generador de datos masivos (Faker). No usan base de datos.

Si Faker no está instalado se omiten:  pip install -r requirements-dev.txt
"""
import unittest

from django.test import SimpleTestCase

from dominio import carga_csv as csvc
from dominio import factores as fx

try:
    import faker  # noqa: F401
except ImportError:
    faker = None

if faker is not None:
    from apps.calificaciones import datos_prueba as dp


@unittest.skipIf(faker is None, 'Instale Faker: pip install -r requirements-dev.txt')
class PruebasDatosMasivos(SimpleTestCase):
    def validar(self, texto):
        return csvc.procesar_csv(texto, csvc.MODO_FACTORES, secuencia_minima=fx.SECUENCIA_MINIMA_CORREDOR)

    def test_csv_sin_errores_es_completamente_valido(self):
        texto, esperados = dp.generar_csv(500, 0, semilla=7)
        resultado = self.validar(texto)
        self.assertTrue(resultado.es_valido, resultado.errores[:3])
        self.assertEqual(len(resultado.filas), 500)
        self.assertEqual(esperados, [])

    def test_errores_inyectados_se_detectan_exactamente(self):
        texto, esperados = dp.generar_csv(1000, 5, semilla=7)
        comparacion = dp.comparar(esperados, self.validar(texto))
        self.assertEqual(len(esperados), 50)
        self.assertEqual(comparacion.no_detectados, [])
        self.assertEqual(comparacion.inesperados, [])
        self.assertTrue(comparacion.coincide)

    def test_se_cubren_todos_los_tipos_de_error(self):
        _, esperados = dp.generar_csv(1000, 5, semilla=7)
        self.assertEqual({e.tipo for e in esperados}, set(dp.TIPOS_ERROR))

    def test_misma_semilla_genera_el_mismo_archivo(self):
        self.assertEqual(dp.generar_csv(200, 5, semilla=3), dp.generar_csv(200, 5, semilla=3))
        self.assertNotEqual(dp.generar_csv(200, 5, semilla=3)[0], dp.generar_csv(200, 5, semilla=4)[0])
