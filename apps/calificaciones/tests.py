"""Pruebas del módulo de calificaciones: aislamiento por corredora, roles y reglas de negocio.

Ejecutar:  python manage.py test apps.calificaciones
"""
import datetime
from decimal import Decimal

from django.test import Client, TestCase
from django.urls import reverse

from apps.auditoria.models import LogAuditoria
from apps.cuentas.models import Corredor, Rol
from apps.cuentas.utiles_pruebas import crear_usuario, iniciar_sesion
from dominio import factores as fx

from .models import CalificacionTributaria as C
from .models import Instrumento


def crear_calificacion(origen, corredor, instrumento, secuencia, ejercicio=2025, **factores):
    return C.objects.create(
        origen=origen, corredor=corredor, instrumento=instrumento, ejercicio=ejercicio, secuencia=secuencia,
        fecha_pago=datetime.date(2025, 4, 25), descripcion=f'Dividendo {instrumento.nemotecnico}',
        **{nombre: Decimal(v) for nombre, v in factores.items()})


def datos_formulario(instrumento, secuencia=10482, ejercicio=2025, **factores):
    datos = {'instrumento': instrumento.pk, 'ejercicio': ejercicio, 'fecha_pago': '2025-04-25',
             'descripcion': 'Dividendo de prueba', 'secuencia': secuencia}
    for n in fx.NUMEROS:
        datos[f'factor_{n:02d}'] = ''
    datos.update(factores)
    return datos


class BaseCalificaciones(TestCase):
    def setUp(self):
        self.corredora_a = Corredor.objects.create(nombre='Corredora A', rut='76.111.111-1')
        self.corredora_b = Corredor.objects.create(nombre='Corredora B', rut='76.222.222-2')
        self.aes = Instrumento.objects.create(nemotecnico='AESANDES', mercado='acciones')
        self.bci = Instrumento.objects.create(nemotecnico='BCI', mercado='acciones')
        self.fala = Instrumento.objects.create(nemotecnico='FALABELLA', mercado='acciones', inscrito=False)
        self.cor_a = crear_usuario('cor_a', Rol.CORREDOR, self.corredora_a)
        self.cor_b = crear_usuario('cor_b', Rol.CORREDOR, self.corredora_b)
        self.analista = crear_usuario('ana', Rol.ANALISTA)
        self.supervisor = crear_usuario('sup', Rol.SUPERVISOR)
        self.admin = crear_usuario('adm', Rol.ADMIN)
        self.de_a = crear_calificacion('corredor', self.corredora_a, self.aes, 10482, factor_08='0.42150000')
        self.de_b = crear_calificacion('corredor', self.corredora_b, self.fala, 11209, factor_08='0.30480000')
        self.bolsa_bci = crear_calificacion('bolsa', None, self.bci, 10831, factor_08='0.65000000')
        self.bolsa_aes = crear_calificacion('bolsa', None, self.aes, 10482, factor_08='0.40000000')

    def sesion(self, usuario):
        cliente = Client()
        iniciar_sesion(cliente, usuario)
        return cliente


class PruebasAislamiento(BaseCalificaciones):
    def test_un_corredor_no_ve_las_calificaciones_de_otra_corredora(self):
        r = self.sesion(self.cor_a).get(reverse('calificaciones_lista'))
        self.assertContains(r, 'AESANDES')
        self.assertNotContains(r, 'FALABELLA')

    def test_acceso_directo_por_url_a_un_registro_ajeno_da_404(self):
        cliente = self.sesion(self.cor_a)
        self.assertEqual(cliente.get(reverse('calificaciones_editar', args=[self.de_b.pk])).status_code, 404)
        self.assertEqual(cliente.post(reverse('calificaciones_eliminar', args=[self.de_b.pk])).status_code, 404)
        self.assertTrue(C.objects.filter(pk=self.de_b.pk).exists())

    def test_la_version_propia_tiene_prioridad_sobre_la_de_bolsa(self):
        r = self.sesion(self.cor_a).get(reverse('calificaciones_lista'))
        filas = list(r.context['pagina'])
        aes = [f for f in filas if f.instrumento.nemotecnico == 'AESANDES']
        self.assertEqual(len(aes), 1)                              # solo la propia, no la de Bolsa
        self.assertEqual(aes[0].origen, 'corredor')

    def test_el_corredor_ve_la_referencia_de_bolsa_cuando_no_tiene_version_propia(self):
        r = self.sesion(self.cor_a).get(reverse('calificaciones_lista'))
        self.assertIn('BCI', [f.instrumento.nemotecnico for f in r.context['pagina']])

    def test_el_corredor_no_puede_editar_un_registro_de_bolsa(self):
        r = self.sesion(self.cor_a).get(reverse('calificaciones_editar', args=[self.bolsa_bci.pk]))
        self.assertEqual(r.status_code, 403)


class PruebasRoles(BaseCalificaciones):
    def test_el_analista_ve_solo_bolsa(self):
        r = self.sesion(self.analista).get(reverse('calificaciones_lista'))
        self.assertTrue(all(f.origen == 'bolsa' for f in r.context['pagina']))
        self.assertEqual(r.context['pagina'].paginator.count, 2)

    def test_el_analista_edita_bolsa_pero_no_registros_de_corredores(self):
        cliente = self.sesion(self.analista)
        self.assertEqual(cliente.get(reverse('calificaciones_editar', args=[self.bolsa_bci.pk])).status_code, 200)
        self.assertEqual(cliente.get(reverse('calificaciones_editar', args=[self.de_a.pk])).status_code, 404)

    def test_el_supervisor_ve_todo_pero_es_solo_lectura(self):
        cliente = self.sesion(self.supervisor)
        r = cliente.get(reverse('calificaciones_lista'))
        self.assertEqual(r.context['pagina'].paginator.count, 4)
        self.assertEqual(cliente.get(reverse('calificaciones_crear')).status_code, 403)
        self.assertEqual(cliente.get(reverse('calificaciones_editar', args=[self.de_a.pk])).status_code, 403)

    def test_el_administrador_no_accede_a_calificaciones(self):
        cliente = self.sesion(self.admin)
        self.assertEqual(cliente.get(reverse('calificaciones_lista')).status_code, 403)
        self.assertEqual(cliente.get(reverse('calificaciones_crear')).status_code, 403)

    def test_sin_sesion_se_redirige_al_login(self):
        r = Client().get(reverse('calificaciones_lista'))
        self.assertEqual(r.status_code, 302)


class PruebasReglasDeNegocio(BaseCalificaciones):
    def crear(self, cliente, **kw):
        return cliente.post(reverse('calificaciones_crear'), datos_formulario(self.bci, **kw))

    def test_crear_una_calificacion_valida(self):
        cliente = self.sesion(self.cor_a)
        r = self.crear(cliente, secuencia=20001, factor_08='0.42150000', factor_09='0.30000000')
        self.assertRedirects(r, reverse('calificaciones_lista'))
        nueva = C.objects.get(secuencia=20001)
        self.assertEqual((nueva.origen, nueva.corredor, nueva.fuente), ('corredor', self.corredora_a, 'ingreso_manual'))
        self.assertEqual(nueva.factor_08, Decimal('0.42150000'))
        self.assertEqual(nueva.factor_37, Decimal('0'))              # vacío = 0

    def test_suma_099999999_se_acepta_y_100000001_se_rechaza(self):
        cliente = self.sesion(self.cor_a)
        r = self.crear(cliente, secuencia=20001, factor_08='0.50000000', factor_09='0.49999999')
        self.assertRedirects(r, reverse('calificaciones_lista'))
        r = self.crear(cliente, secuencia=20002, factor_08='0.50000000', factor_09='0.50000001')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'excede 1')
        self.assertFalse(C.objects.filter(secuencia=20002).exists())

    def test_factor_mayor_que_uno_o_con_mas_de_8_decimales(self):
        cliente = self.sesion(self.cor_a)
        self.assertEqual(self.crear(cliente, secuencia=20003, factor_20='1.5').status_code, 200)
        self.assertEqual(self.crear(cliente, secuencia=20004, factor_20='0.123456789').status_code, 200)
        self.assertFalse(C.objects.filter(secuencia__in=[20003, 20004]).exists())

    def test_secuencia_reservada_para_corredores(self):
        r = self.crear(self.sesion(self.cor_a), secuencia=10000, factor_08='0.1')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '10001')

    def test_el_analista_no_tiene_la_restriccion_de_secuencia(self):
        r = self.crear(self.sesion(self.analista), secuencia=500, factor_08='0.1')
        self.assertRedirects(r, reverse('calificaciones_lista'))
        self.assertEqual(C.objects.get(secuencia=500).origen, 'bolsa')

    def test_duplicado_se_informa_sin_error_de_base_de_datos(self):
        cliente = self.sesion(self.cor_a)
        r = cliente.post(reverse('calificaciones_crear'), datos_formulario(self.aes, secuencia=10482, factor_08='0.1'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Ya existe')

    def test_dos_corredoras_pueden_usar_la_misma_llave(self):
        r = self.sesion(self.cor_b).post(
            reverse('calificaciones_crear'), datos_formulario(self.aes, secuencia=10482, factor_08='0.2'))
        self.assertRedirects(r, reverse('calificaciones_lista'))

    def test_editar_y_eliminar(self):
            cliente_cor = self.sesion(self.cor_a)
            r = cliente_cor.post(reverse('calificaciones_editar', args=[self.de_a.pk]),
                                datos_formulario(self.aes, secuencia=10482, factor_08='0.55000000'))
            self.assertRedirects(r, reverse('calificaciones_lista'))
            self.de_a.refresh_from_db()
            self.assertEqual(self.de_a.factor_08, Decimal('0.55000000'))
            # El corredor no puede eliminar ni siquiera sus propios registros
            r = cliente_cor.post(reverse('calificaciones_eliminar', args=[self.de_a.pk]))
            self.assertEqual(r.status_code, 403)
            self.assertTrue(C.objects.filter(pk=self.de_a.pk).exists())
            # El analista sí puede eliminar registros de Bolsa
            cliente_ana = self.sesion(self.analista)
            r = cliente_ana.post(reverse('calificaciones_eliminar', args=[self.bolsa_bci.pk]))
            self.assertRedirects(r, reverse('calificaciones_lista'))
            self.assertFalse(C.objects.filter(pk=self.bolsa_bci.pk).exists())

class PruebasFiltrosYAuditoria(BaseCalificaciones):
    def test_filtros_por_instrumento_origen_y_ejercicio(self):
        cliente = self.sesion(self.supervisor)
        url = reverse('calificaciones_lista')
        self.assertEqual(cliente.get(url, {'q': 'bci'}).context['pagina'].paginator.count, 1)
        self.assertEqual(cliente.get(url, {'origen': 'bolsa'}).context['pagina'].paginator.count, 2)
        self.assertEqual(cliente.get(url, {'ejercicio': '2024'}).context['pagina'].paginator.count, 0)
        self.assertEqual(cliente.get(url, {'mercado': 'cfi'}).context['pagina'].paginator.count, 0)

    def test_entradas_raras_en_los_filtros_no_provocan_errores(self):
        cliente = self.sesion(self.supervisor)
        r = cliente.get(reverse('calificaciones_lista'), {'q': "' OR 1=1 --", 'ejercicio': 'abc', 'origen': 'x', 'page': 'zzz'})
        self.assertEqual(r.status_code, 200)

    def test_cada_cambio_queda_en_la_auditoria_con_antes_y_despues(self):
        cliente = self.sesion(self.cor_a)
        cliente.post(reverse('calificaciones_editar', args=[self.de_a.pk]),
                     datos_formulario(self.aes, secuencia=10482, factor_08='0.55000000'))
        registro = LogAuditoria.objects.get(accion='calificacion_editada')
        self.assertEqual(registro.categoria, 'datos')
        self.assertEqual(registro.usuario, self.cor_a)
        self.assertEqual(registro.detalle_json['antes']['factores']['8'], '0.42150000')
        self.assertEqual(registro.detalle_json['despues']['factores']['8'], '0.55000000')
        self.sesion(self.analista).post(reverse('calificaciones_eliminar', args=[self.bolsa_bci.pk]))
        self.assertTrue(LogAuditoria.objects.filter(accion='calificacion_eliminada').exists())
        self.assertEqual(registro.usuario, self.cor_a)
        self.assertEqual(registro.detalle_json['antes']['factores']['8'], '0.42150000')
        self.assertEqual(registro.detalle_json['despues']['factores']['8'], '0.55000000')
        cliente.post(reverse('calificaciones_eliminar', args=[self.de_a.pk]))
        self.assertTrue(LogAuditoria.objects.filter(accion='calificacion_eliminada').exists())

    def test_la_creacion_queda_auditada(self):
        self.sesion(self.analista).post(
            reverse('calificaciones_crear'), datos_formulario(self.bci, secuencia=700, factor_08='0.3'))
        self.assertTrue(LogAuditoria.objects.filter(accion='calificacion_creada').exists())

    def test_el_intento_de_acceso_indebido_queda_registrado(self):
        self.sesion(self.cor_a).get(reverse('calificaciones_editar', args=[self.bolsa_bci.pk]))
        self.assertTrue(LogAuditoria.objects.filter(accion='acceso_denegado').exists())
