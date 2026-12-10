"""Pruebas de instrumentos, ingreso por montos, histórico, comparador, registro de cambios y seguridad.

Ejecutar:  python manage.py test apps.calificaciones.tests_modulos
"""
import datetime
import re
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.auditoria.models import LogAuditoria
from apps.cuentas.models import Terminal
from apps.cuentas.utiles_pruebas import CLAVE
from dominio import carga_csv as csvc
from dominio import factores as fx

from .models import CalificacionTributaria as C
from .models import DocumentoCarga, Instrumento
from .tests import BaseCalificaciones, datos_formulario
from .tests_cargas import csv_de, subir


def datos_montos(instrumento, secuencia=20001, **montos):
    datos = {'instrumento': instrumento.pk, 'ejercicio': 2025, 'fecha_pago': '2025-04-25',
             'descripcion': 'Dividendo por montos', 'secuencia': secuencia, 'monto_dividendo': '10000000'}
    datos.update({f'monto_{n:02d}': '' for n in fx.NUMEROS})
    datos.update(montos)
    return datos


class PruebasInstrumentos(BaseCalificaciones):
    def datos(self, **cambios):
        base = {'nemotecnico': 'enelchile', 'nombre': 'Enel Chile', 'mercado': 'acciones', 'inscrito': 'on'}
        base.update(cambios)
        return base

    def test_el_corredor_registra_instrumentos_solo_como_no_inscritos(self):
        r = self.sesion(self.cor_a).post(reverse('instrumento_crear'), self.datos())
        self.assertRedirects(r, reverse('instrumentos_lista'))
        instrumento = Instrumento.objects.get(nemotecnico='ENELCHILE')           # se normaliza a mayúsculas
        self.assertFalse(instrumento.inscrito)                                   # aunque haya enviado «inscrito»

    def test_el_analista_inscribe_y_edita(self):
        cliente = self.sesion(self.analista)
        cliente.post(reverse('instrumento_crear'), self.datos())
        self.assertTrue(Instrumento.objects.get(nemotecnico='ENELCHILE').inscrito)
        r = cliente.post(reverse('instrumento_editar', args=[self.fala.pk]),
                         {'nemotecnico': 'FALABELLA', 'nombre': 'Falabella S.A.', 'mercado': 'acciones', 'inscrito': 'on'})
        self.assertRedirects(r, reverse('instrumentos_lista'))
        self.fala.refresh_from_db()
        self.assertTrue(self.fala.inscrito)

    def test_el_corredor_no_edita_instrumentos(self):
        self.assertEqual(self.sesion(self.cor_a).get(reverse('instrumento_editar', args=[self.bci.pk])).status_code, 403)

    def test_nemotecnico_repetido_o_invalido(self):
        cliente = self.sesion(self.cor_a)
        self.assertEqual(cliente.post(reverse('instrumento_crear'), self.datos(nemotecnico='bci')).status_code, 200)
        self.assertEqual(cliente.post(reverse('instrumento_crear'), self.datos(nemotecnico='=CMD()')).status_code, 200)
        self.assertEqual(Instrumento.objects.count(), 3)

    def test_supervisor_y_administrador_no_acceden(self):
        for usuario in (self.supervisor, self.admin):
            self.assertEqual(self.sesion(usuario).get(reverse('instrumentos_lista')).status_code, 403)

    def test_un_instrumento_no_inscrito_se_ve_en_la_grilla_y_admite_calificacion(self):
        cliente = self.sesion(self.cor_b)
        self.assertContains(cliente.get(reverse('calificaciones_lista')), 'No inscrito')
        r = cliente.post(reverse('calificaciones_crear'), datos_formulario(self.fala, secuencia=20001, factor_08='0.1'))
        self.assertRedirects(r, reverse('calificaciones_lista'))

    def test_el_registro_queda_auditado(self):
        self.sesion(self.cor_a).post(reverse('instrumento_crear'), self.datos())
        registro = LogAuditoria.objects.get(accion='instrumento_creado')
        self.assertEqual(registro.detalle_json['despues']['nemotecnico'], 'ENELCHILE')


class PruebasIngresoPorMontos(BaseCalificaciones):
    def crear(self, cliente, **montos):
        return cliente.post(reverse('calificaciones_crear_montos'), datos_montos(self.bci, **montos))

    def test_calcula_los_factores_desde_los_montos(self):
        cliente = self.sesion(self.cor_a)
        r = self.crear(cliente, monto_08='4215000', monto_09='3000000')
        self.assertRedirects(r, reverse('calificaciones_lista'))
        nueva = C.objects.get(secuencia=20001)
        self.assertEqual((nueva.factor_08, nueva.factor_09), (Decimal('0.42150000'), Decimal('0.30000000')))
        self.assertEqual((nueva.origen, nueva.corredor, nueva.fuente), ('corredor', self.corredora_a, 'ingreso_manual'))
        registro = LogAuditoria.objects.get(accion='calificacion_creada')
        self.assertEqual(registro.detalle_json['despues']['via'], 'montos')

    def test_montos_8_a_19_que_superan_el_dividendo(self):
        r = self.crear(self.sesion(self.cor_a), monto_dividendo='1000', monto_08='700', monto_09='400')
        self.assertContains(r, 'superan el monto del dividendo')
        self.assertFalse(C.objects.filter(secuencia=20001).exists())

    def test_un_monto_mayor_que_el_dividendo(self):
        r = self.crear(self.sesion(self.cor_a), monto_dividendo='1000', monto_20='2000')
        self.assertContains(r, 'supera el monto del dividendo')

    def test_dividendo_cero_o_secuencia_reservada(self):
        cliente = self.sesion(self.cor_a)
        self.assertEqual(self.crear(cliente, monto_dividendo='0').status_code, 200)
        r = cliente.post(reverse('calificaciones_crear_montos'), datos_montos(self.bci, secuencia=10000, monto_08='1'))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(C.objects.filter(secuencia__in=[20001, 10000]).exists())

    def test_los_roles_de_solo_lectura_no_ingresan(self):
        for usuario in (self.supervisor, self.admin):
            self.assertEqual(self.sesion(usuario).get(reverse('calificaciones_crear_montos')).status_code, 403)


class PruebasReglasDeBordeAdicionales(BaseCalificaciones):
    def crear(self, cliente, **factores):
        return cliente.post(reverse('calificaciones_crear'), datos_formulario(self.bci, secuencia=20001, **factores))

    def test_suma_exactamente_uno_se_acepta(self):
        r = self.crear(self.sesion(self.cor_a), factor_08='0.50000000', factor_09='0.50000000')
        self.assertRedirects(r, reverse('calificaciones_lista'))

    def test_factor_negativo_se_rechaza(self):
        self.assertEqual(self.crear(self.sesion(self.cor_a), factor_20='-0.10000000').status_code, 200)
        self.assertFalse(C.objects.filter(secuencia=20001).exists())

    def test_campos_obligatorios_vacios_y_fecha_invalida(self):
        datos = datos_formulario(self.bci, secuencia=20001)
        datos.update({'descripcion': '', 'fecha_pago': '2025-02-31'})
        r = self.sesion(self.cor_a).post(reverse('calificaciones_crear'), datos)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(sorted(r.context['form'].errors), ['descripcion', 'fecha_pago'])

    def test_recargar_el_mismo_archivo_actualiza_sin_duplicar(self):
        cliente = self.sesion(self.cor_a)
        texto = csv_de('BCI,2025,20001,,,,0.3,0')
        subir(cliente, texto)
        cliente.post(reverse('cargas_confirmar', args=[DocumentoCarga.objects.get().pk]))
        subir(cliente, texto)
        segundo = DocumentoCarga.objects.order_by('-pk').first()
        self.assertEqual((segundo.resumen_json['nuevas'], segundo.resumen_json['actualizadas']), (0, 1))
        cliente.post(reverse('cargas_confirmar', args=[segundo.pk]))
        self.assertEqual(C.objects.filter(secuencia=20001).count(), 1)


class PruebasHistorico(BaseCalificaciones):
    def setUp(self):
        super().setUp()
        self.de_a.descripcion = 'Dividendo AESANDES'
        self.de_a.save()

    def test_el_historico_es_de_solo_lectura(self):
        r = self.sesion(self.cor_a).get(reverse('historico'), {'ejercicio': 2025})
        self.assertContains(r, 'AESANDES')
        self.assertNotContains(r, 'Editar')
        self.assertNotContains(r, 'Eliminar')
        self.assertNotContains(r, 'FALABELLA')                       # aislamiento: es de la Corredora B

    def test_el_historico_no_permite_modificar(self):
        self.assertEqual(self.sesion(self.cor_a).post(reverse('historico'), {}).status_code, 405)

    def test_el_administrador_no_accede(self):
        self.assertEqual(self.sesion(self.admin).get(reverse('historico')).status_code, 403)

    def test_ejercicio_inexistente_cae_en_uno_valido(self):
        r = self.sesion(self.supervisor).get(reverse('historico'), {'ejercicio': '1999'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['elegido'], 2025)

    def test_exportar_declaracion_en_csv(self):
        r = self.sesion(self.cor_a).get(reverse('historico_exportar'), {'ejercicio': 2025})
        self.assertEqual(r.status_code, 200)
        self.assertIn('text/csv', r['Content-Type'])
        self.assertIn('declaracion_2025.csv', r['Content-Disposition'])
        texto = r.content.decode('utf-8-sig')
        self.assertIn('AESANDES', texto)
        self.assertNotIn('FALABELLA', texto)
        self.assertTrue(LogAuditoria.objects.filter(accion='exportacion_historico').exists())

    def test_lo_exportado_se_puede_volver_a_cargar(self):
        r = self.sesion(self.cor_a).get(reverse('historico_exportar'), {'ejercicio': 2025})
        resultado = csvc.procesar_csv(r.content, csvc.MODO_FACTORES)
        self.assertTrue(resultado.es_valido, resultado.errores[:3])

    def test_la_exportacion_neutraliza_formulas(self):
        self.de_a.descripcion = '=HYPERLINK("http://x")'
        self.de_a.save()
        texto = self.sesion(self.cor_a).get(reverse('historico_exportar'), {'ejercicio': 2025}).content.decode('utf-8-sig')
        self.assertIn("'=HYPERLINK", texto)
        self.assertNotIn(',=HYPERLINK', texto)


class PruebasComparador(BaseCalificaciones):
    def test_el_corredor_ve_la_diferencia_con_bolsa(self):
        r = self.sesion(self.cor_a).get(reverse('comparador'))
        self.assertEqual(len(r.context['filas']), 1)
        fila = r.context['filas'][0]
        self.assertEqual(fila['local'], self.de_a)
        self.assertEqual(fila['bolsa'], self.bolsa_aes)
        self.assertEqual(fila['diferencias'], [(8, Decimal('0.42150000'), Decimal('0.40000000'))])

    def test_otra_corredora_no_ve_pares_ajenos(self):
        r = self.sesion(self.cor_b).get(reverse('comparador'))
        self.assertEqual(r.context['filas'], [])

    def test_el_supervisor_ve_todos_los_pares(self):
        r = self.sesion(self.supervisor).get(reverse('comparador'))
        self.assertEqual(len(r.context['filas']), 1)

    def test_el_analista_solo_ve_el_conteo_nunca_los_valores_de_la_corredora(self):
        r = self.sesion(self.analista).get(reverse('comparador'))
        self.assertTrue(r.context['modo_analista'])
        self.assertEqual([b.n_locales for b in r.context['pagina']], [1])
        self.assertNotContains(r, '0,42150000')
        self.assertNotContains(r, '0.42150000')

    def test_el_administrador_no_accede(self):
        self.assertEqual(self.sesion(self.admin).get(reverse('comparador')).status_code, 403)

    def test_registros_identicos_no_muestran_diferencias(self):
        self.de_a.factor_08 = Decimal('0.40000000')
        self.de_a.save()
        r = self.sesion(self.cor_a).get(reverse('comparador'))
        self.assertEqual(r.context['filas'][0]['diferencias'], [])


class PruebasRegistroDeCambios(BaseCalificaciones):
    def test_el_supervisor_consulta_y_filtra(self):
        self.sesion(self.cor_a)                                               # genera eventos de ingreso
        cliente = self.sesion(self.supervisor)
        url = reverse('registro_cambios')
        self.assertContains(cliente.get(url, {'accion': 'login_exitoso'}), 'login_exitoso')
        solo_a = cliente.get(url, {'usuario': 'cor_a'}).context['pagina']
        self.assertTrue(solo_a.paginator.count >= 1)
        self.assertTrue(all('cor_a' in f.usuario_texto for f in solo_a))
        hoy = timezone.localdate()
        self.assertTrue(cliente.get(url, {'desde': hoy.isoformat()}).context['pagina'].paginator.count > 0)
        manana = (hoy + datetime.timedelta(days=1)).isoformat()
        self.assertEqual(cliente.get(url, {'desde': manana}).context['pagina'].paginator.count, 0)

    def test_fechas_invalidas_no_provocan_errores(self):
        r = self.sesion(self.supervisor).get(reverse('registro_cambios'), {'desde': 'ayer', 'hasta': '31-02', 'page': 'x'})
        self.assertEqual(r.status_code, 200)

    def test_el_administrador_no_ve_eventos_de_datos(self):
        cliente = self.sesion(self.cor_a)
        cliente.post(reverse('calificaciones_editar', args=[self.de_a.pk]),
                     datos_formulario(self.aes, secuencia=10482, factor_08='0.55000000'))
        url = reverse('registro_cambios')
        self.assertContains(self.sesion(self.supervisor).get(url), 'calificacion_editada')
        self.assertNotContains(self.sesion(self.admin).get(url), 'calificacion_editada')

    def test_corredor_y_analista_no_acceden(self):
        for usuario in (self.cor_a, self.analista):
            self.assertEqual(self.sesion(usuario).get(reverse('registro_cambios')).status_code, 403)

    def test_el_registro_es_de_solo_lectura(self):
        self.assertEqual(self.sesion(self.supervisor).post(reverse('registro_cambios'), {}).status_code, 405)


class PruebasSeguridadDeAplicacion(BaseCalificaciones):
    def test_content_security_policy_con_nonce(self):
        r = self.sesion(self.cor_a).get(reverse('inicio'))
        politica = r['Content-Security-Policy']
        self.assertIn("frame-ancestors 'none'", politica)
        self.assertIn("object-src 'none'", politica)
        nonce = re.search(r"'nonce-([^']+)'", politica).group(1)
        self.assertContains(r, f'nonce="{nonce}"')
        self.assertIn('Permissions-Policy', r)

    def test_salud_no_requiere_sesion_ni_crea_equipos(self):
        antes = Terminal.objects.count()
        r = Client().get('/salud/')
        self.assertEqual((r.status_code, r.json()), (200, {'estado': 'ok'}))
        self.assertEqual(Terminal.objects.count(), antes)

    def test_pagina_404_generica(self):
        r = Client().get('/no-existe/')
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, 'no encontrada', status_code=404)
        self.assertNotContains(r, 'Traceback', status_code=404)

    def test_post_sin_token_csrf_es_rechazado(self):
        cliente = self.sesion(self.cor_a)
        sin_csrf = Client(enforce_csrf_checks=True)
        sin_csrf.cookies = cliente.cookies
        r = sin_csrf.post(reverse('calificaciones_crear'), datos_formulario(self.bci, secuencia=20001, factor_08='0.1'))
        self.assertEqual(r.status_code, 403)
        self.assertFalse(C.objects.filter(secuencia=20001).exists())

    def test_xss_en_la_descripcion_se_muestra_escapado(self):
        cliente = self.sesion(self.cor_a)
        datos = datos_formulario(self.bci, secuencia=20001, factor_08='0.1')
        datos['descripcion'] = '<script>alert(1)</script>'
        cliente.post(reverse('calificaciones_crear'), datos)
        r = cliente.get(reverse('calificaciones_lista'))
        self.assertContains(r, '&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertNotContains(r, '<script>alert(1)</script>')

    def test_cookies_de_sesion_y_de_equipo_son_httponly_y_samesite_strict(self):
        r = Client().post(reverse('ingresar'), {'username': self.cor_a.username, 'password': CLAVE})
        for nombre in ('sessionid', 'nuam_terminal'):
            self.assertTrue(r.cookies[nombre]['httponly'], nombre)
            self.assertEqual(r.cookies[nombre]['samesite'], 'Strict', nombre)

    def test_archivo_con_tipo_mime_no_permitido(self):
        cliente = self.sesion(self.cor_a)
        archivo = SimpleUploadedFile('carga.csv', b'nemotecnico,ejercicio,secuencia\n', content_type='application/x-msdownload')
        cliente.post(reverse('cargas_subir'), {'modo': 'factores', 'archivo': archivo})
        self.assertEqual(DocumentoCarga.objects.count(), 0)

    def test_limite_de_10_mb(self):
        cliente = self.sesion(self.cor_a)
        pasado = SimpleUploadedFile('grande.csv', b'a' * (csvc.MAX_BYTES + 1), content_type='text/csv')
        r = cliente.post(reverse('cargas_subir'), {'modo': 'factores', 'archivo': pasado}, follow=True)
        self.assertContains(r, 'supera el máximo')
        self.assertEqual(DocumentoCarga.objects.count(), 0)

    def test_archivo_justo_en_el_limite_se_procesa_sin_romper_el_servicio(self):
        cliente = self.sesion(self.cor_a)
        en_el_limite = SimpleUploadedFile('limite.csv', b'a' * csvc.MAX_BYTES, content_type='text/csv')
        r = cliente.post(reverse('cargas_subir'), {'modo': 'factores', 'archivo': en_el_limite})
        self.assertEqual(r.status_code, 302)
        documento = DocumentoCarga.objects.get()
        self.assertGreaterEqual(documento.resumen_json['errores_total'], 1)     # inválido, pero sin error interno
