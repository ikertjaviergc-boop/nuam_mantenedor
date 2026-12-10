"""Pruebas de la carga masiva: previsualizar, confirmar, aislamiento y reglas.

Ejecutar:  python manage.py test apps.calificaciones.tests_cargas
"""
import datetime
import time
import unittest
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.auditoria.models import LogAuditoria
from dominio import carga_csv as csvc

from .models import CalificacionTributaria as C
from .models import DocumentoCarga, Instrumento
from .tests import BaseCalificaciones

try:
    import faker  # noqa: F401
except ImportError:
    faker = None

CABECERA = 'nemotecnico,ejercicio,secuencia,fecha_pago,descripcion,isfut,factor_08,factor_09'


def csv_de(*filas):
    return CABECERA + '\n' + '\n'.join(filas) + '\n'


def subir(cliente, texto, modo='factores', nombre='carga.csv'):
    archivo = SimpleUploadedFile(nombre, texto.encode('utf-8'), content_type='text/csv')
    return cliente.post(reverse('cargas_subir'), {'modo': modo, 'archivo': archivo})


class PruebasCargaMasiva(BaseCalificaciones):
    def test_previsualizar_no_guarda_y_confirmar_crea_y_actualiza(self):
        cliente = self.sesion(self.cor_a)
        texto = csv_de('AESANDES,2025,10482,2025-05-02,Dividendo corregido,No,0.50000000,0.10000000',
                       'BCI,2025,20001,25-04-2025,Dividendo nuevo,Sí,0.30000000,0')
        r = subir(cliente, texto)
        documento = DocumentoCarga.objects.get()
        self.assertRedirects(r, reverse('cargas_detalle', args=[documento.pk]))
        self.assertEqual(C.objects.count(), 4)                          # aún no se guardó nada
        self.assertEqual((documento.resumen_json['nuevas'], documento.resumen_json['actualizadas']), (1, 1))
        self.assertEqual(documento.corredor, self.corredora_a)
        self.assertEqual(len(documento.hash_sha256), 64)

        r = cliente.post(reverse('cargas_confirmar', args=[documento.pk]))
        self.assertRedirects(r, reverse('cargas_detalle', args=[documento.pk]))
        self.assertEqual(C.objects.count(), 5)
        self.de_a.refresh_from_db()
        self.assertEqual(self.de_a.factor_08, Decimal('0.50000000'))
        self.assertEqual((self.de_a.fuente, self.de_a.documento, self.de_a.descripcion),
                         ('carga_archivo', documento, 'Dividendo corregido'))
        nueva = C.objects.get(secuencia=20001)
        self.assertEqual((nueva.origen, nueva.corredor, nueva.fecha_pago, nueva.isfut),
                         ('corredor', self.corredora_a, datetime.date(2025, 4, 25), True))
        documento.refresh_from_db()
        self.assertEqual(documento.resumen_json['estado'], 'confirmado')
        registro = LogAuditoria.objects.get(accion='carga_confirmada')
        self.assertEqual((registro.detalle_json['creadas'], registro.detalle_json['actualizadas']), (1, 1))
        self.assertEqual(registro.detalle_json['hash_sha256'], documento.hash_sha256)

    def test_valores_por_defecto_en_filas_nuevas_sin_fecha_ni_descripcion(self):
        cliente = self.sesion(self.cor_a)
        subir(cliente, csv_de('BCI,2025,20001,,,,0.30000000,0'))
        cliente.post(reverse('cargas_confirmar', args=[DocumentoCarga.objects.get().pk]))
        nueva = C.objects.get(secuencia=20001)
        self.assertEqual((nueva.fecha_pago, nueva.descripcion, nueva.isfut),
                         (timezone.localdate(), 'Carga masiva', False))

    def test_un_archivo_con_errores_no_guarda_nada(self):
        cliente = self.sesion(self.cor_a)
        texto = csv_de('AESANDES,2025,10482,,,,0.50000000,0.10000000',
                       'BCI,2025,20001,,,,0.50000000,0.50000001')           # suma 1.00000001
        subir(cliente, texto)
        documento = DocumentoCarga.objects.get()
        self.assertEqual(documento.resumen_json['errores_total'], 1)
        self.assertEqual(documento.resumen_json['errores'][0]['columna'], csvc.COLUMNA_SUMA)
        cliente.post(reverse('cargas_confirmar', args=[documento.pk]))
        self.assertEqual(C.objects.count(), 4)
        self.de_a.refresh_from_db()
        self.assertEqual(self.de_a.factor_08, Decimal('0.42150000'))        # la fila buena tampoco se aplicó
        self.assertNotEqual(DocumentoCarga.objects.get().resumen_json['estado'], 'confirmado')

    def test_instrumento_no_registrado_es_error(self):
        subir(self.sesion(self.cor_a), csv_de('ZZZZ,2025,20001,,,,0.1,0'))
        errores = DocumentoCarga.objects.get().resumen_json['errores']
        self.assertIn('no está registrado', errores[0]['mensaje'])

    def test_secuencia_reservada_para_corredores(self):
        subir(self.sesion(self.cor_a), csv_de('BCI,2025,10000,,,,0.1,0'))
        self.assertEqual(DocumentoCarga.objects.get().resumen_json['errores'][0]['columna'], 'secuencia')

    def test_confirmar_dos_veces_no_duplica(self):
        cliente = self.sesion(self.cor_a)
        subir(cliente, csv_de('BCI,2025,20001,,,,0.3,0'))
        pk = DocumentoCarga.objects.get().pk
        cliente.post(reverse('cargas_confirmar', args=[pk]))
        cliente.post(reverse('cargas_confirmar', args=[pk]))
        self.assertEqual(C.objects.filter(secuencia=20001).count(), 1)
        self.assertEqual(LogAuditoria.objects.filter(accion='carga_confirmada').count(), 1)

    def test_un_corredor_no_ve_ni_confirma_cargas_de_otra_corredora(self):
        subir(self.sesion(self.cor_a), csv_de('BCI,2025,20001,,,,0.3,0'))
        pk = DocumentoCarga.objects.get().pk
        cliente_b = self.sesion(self.cor_b)
        self.assertEqual(cliente_b.get(reverse('cargas_detalle', args=[pk])).status_code, 404)
        self.assertEqual(cliente_b.post(reverse('cargas_confirmar', args=[pk])).status_code, 404)
        self.assertEqual(C.objects.filter(secuencia=20001).count(), 0)

    def test_el_corredor_no_modifica_registros_de_bolsa_ni_de_otra_corredora(self):
        # La misma llave que un registro de Bolsa: para el corredor es una calificación NUEVA (propia), no toca la de Bolsa.
        cliente = self.sesion(self.cor_a)
        subir(cliente, csv_de('BCI,2025,10831,,,,0.9,0'))
        cliente.post(reverse('cargas_confirmar', args=[DocumentoCarga.objects.get().pk]))
        self.bolsa_bci.refresh_from_db()
        self.assertEqual(self.bolsa_bci.factor_08, Decimal('0.65000000'))
        self.assertEqual(C.objects.filter(origen='corredor', corredor=self.corredora_a, secuencia=10831).count(), 1)

    def test_el_analista_carga_en_bolsa(self):
        cliente = self.sesion(self.analista)
        subir(cliente, csv_de('BCI,2025,10831,,,,0.70000000,0', 'AESANDES,2025,500,,,,0.1,0'))
        documento = DocumentoCarga.objects.get()
        self.assertIsNone(documento.corredor)
        cliente.post(reverse('cargas_confirmar', args=[documento.pk]))
        self.bolsa_bci.refresh_from_db()
        self.assertEqual(self.bolsa_bci.factor_08, Decimal('0.70000000'))
        self.assertEqual(C.objects.get(secuencia=500).origen, 'bolsa')

    def test_supervisor_y_administrador_no_cargan_archivos(self):
        for usuario in (self.supervisor, self.admin):
            cliente = self.sesion(usuario)
            self.assertEqual(cliente.get(reverse('cargas_lista')).status_code, 403)
            self.assertEqual(subir(cliente, csv_de('BCI,2025,20001,,,,0.3,0')).status_code, 403)
        self.assertEqual(DocumentoCarga.objects.count(), 0)

    def test_solo_se_aceptan_archivos_csv(self):
        cliente = self.sesion(self.cor_a)
        subir(cliente, csv_de('BCI,2025,20001,,,,0.3,0'), nombre='carga.xlsx')
        subir(cliente, csv_de('BCI,2025,20001,,,,0.3,0'), modo='otro')
        self.assertEqual(DocumentoCarga.objects.count(), 0)

    def test_carga_por_montos(self):
        cliente = self.sesion(self.cor_a)
        texto = ('nemotecnico,ejercicio,secuencia,monto_dividendo,monto_08,monto_09\n'
                 'BCI,2025,20001,10000000,4215000,3000000\n')
        subir(cliente, texto, modo='montos')
        pk = DocumentoCarga.objects.get().pk
        cliente.post(reverse('cargas_confirmar', args=[pk]))
        nueva = C.objects.get(secuencia=20001)
        self.assertEqual((nueva.factor_08, nueva.factor_09), (Decimal('0.42150000'), Decimal('0.30000000')))

    def test_la_lista_de_cargas_responde(self):
        cliente = self.sesion(self.cor_a)
        subir(cliente, csv_de('BCI,2025,20001,,,,0.3,0'))
        self.assertContains(cliente.get(reverse('cargas_lista')), 'carga.csv')


@unittest.skipIf(faker is None, 'Instale Faker: pip install -r requirements-dev.txt')
class PruebaCargaMasivaConFaker(BaseCalificaciones):
    def test_ciclo_completo_con_1000_filas_generadas_con_faker(self):
        from . import datos_prueba as dp
        texto, _ = dp.generar_csv(1000, 0, semilla=5)
        for fila in csvc.procesar_csv(texto, csvc.MODO_FACTORES).filas:
            Instrumento.objects.get_or_create(nemotecnico=fila.nemotecnico, defaults={'mercado': 'acciones'})
        cliente = self.sesion(self.cor_a)
        inicio = time.perf_counter()
        subir(cliente, texto)
        documento = DocumentoCarga.objects.get()
        self.assertEqual(documento.resumen_json['filas_validas'], 1000)
        cliente.post(reverse('cargas_confirmar', args=[documento.pk]))
        duracion = time.perf_counter() - inicio
        print(f'\n  [medición] carga completa (subir + validar + confirmar + guardar) de 1000 filas: {duracion:.2f} s')
        self.assertEqual(C.objects.filter(documento=documento).count(), 1000)
        self.assertLess(duracion, 15)
