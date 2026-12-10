"""Pruebas unitarias de las reglas de negocio (no requieren Django).

Ejecutar:  python -m unittest dominio.test_dominio -v
"""
import time
import unittest
from decimal import Decimal

from dominio import carga_csv as csvc
from dominio import exportar
from dominio import factores as fx


def encabezado_factores(extra=()):
    return ','.join(csvc.COLUMNAS_BASE + tuple(extra))


def csv_factores(filas, columnas=('factor_08', 'factor_09', 'factor_10')):
    cuerpo = '\n'.join(filas)
    return f"{','.join(csvc.COLUMNAS_BASE + tuple(columnas))}\n{cuerpo}\n"


class PruebasFactores(unittest.TestCase):
    def test_hay_30_factores_del_8_al_37(self):
        self.assertEqual(len(fx.NUMEROS), 30)
        self.assertEqual((fx.NUMEROS[0], fx.NUMEROS[-1]), (8, 37))

    def test_suma_exactamente_uno_es_valida(self):
        self.assertEqual(fx.validar_factores({8: Decimal('0.50000000'), 9: Decimal('0.50000000')}), [])

    def test_suma_099999999_es_valida(self):
        self.assertEqual(fx.validar_factores({8: Decimal('0.50000000'), 9: Decimal('0.49999999')}), [])

    def test_suma_100000001_es_rechazada(self):
        errores = fx.validar_factores({8: Decimal('0.50000000'), 9: Decimal('0.50000001')})
        self.assertEqual(len(errores), 1)
        self.assertIsNone(errores[0][0])
        self.assertIn('1.00000001', errores[0][1])

    def test_la_suma_solo_considera_factores_8_a_19(self):
        # el factor 20 no entra en la suma de control
        self.assertEqual(fx.validar_factores({8: Decimal('1'), 20: Decimal('1')}), [])

    def test_factor_fuera_de_rango(self):
        for malo in (Decimal('-0.1'), Decimal('1.00000001')):
            errores = fx.validar_factores({25: malo})
            self.assertEqual([e[0] for e in errores], [25])

    def test_mas_de_8_decimales(self):
        errores = fx.validar_factores({8: Decimal('0.123456789')})
        self.assertEqual([e[0] for e in errores], [8])

    def test_calculo_desde_montos_trunca_a_8_decimales(self):
        factores = fx.calcular_factores({8: Decimal(1)}, Decimal(3))
        self.assertEqual(factores[8], Decimal('0.33333333'))
        self.assertEqual(factores[9], Decimal('0.00000000'))

    def test_el_truncamiento_nunca_hace_superar_uno(self):
        factores = fx.calcular_factores({8: Decimal(1), 9: Decimal(1), 10: Decimal(1)}, Decimal(3))
        self.assertLessEqual(fx.suma_grupo(factores), Decimal(1))
        self.assertEqual(fx.validar_factores(factores), [])

    def test_calculo_con_decimal_exacto(self):
        factores = fx.calcular_factores({8: Decimal('4215000')}, Decimal('10000000'))
        self.assertEqual(factores[8], Decimal('0.42150000'))

    def test_dividendo_cero_es_error(self):
        with self.assertRaises(ValueError):
            fx.calcular_factores({8: Decimal(1)}, Decimal(0))

    def test_a_decimal_rechaza_no_numeros(self):
        for malo in ('abc', 'NaN', 'Infinity', ''):
            with self.assertRaises(ValueError):
                fx.a_decimal(malo)


class PruebasCargaFactores(unittest.TestCase):
    def procesar(self, filas, **kw):
        return csvc.procesar_csv(csv_factores(filas), csvc.MODO_FACTORES, **kw)

    def test_archivo_valido(self):
        res = self.procesar(['AESANDES,2025,10482,0.42150000,0.30000000,0.20000000'])
        self.assertTrue(res.es_valido)
        self.assertEqual(res.filas[0].factores[8], Decimal('0.42150000'))
        self.assertEqual(res.filas[0].factores[37], Decimal('0'))     # columnas ausentes valen 0

    def test_suma_099999999_pasa_y_100000001_falla(self):
        ok = self.procesar(['BCI,2025,10831,0.50000000,0.49999999,0'])
        malo = self.procesar(['BCI,2025,10831,0.50000000,0.50000001,0'])
        self.assertTrue(ok.es_valido)
        self.assertFalse(malo.es_valido)
        self.assertEqual(malo.errores[0].columna, csvc.COLUMNA_SUMA)
        self.assertEqual(malo.errores[0].linea, 2)

    def test_error_indica_fila_y_columna(self):
        res = self.procesar(['BCI,2025,10831,0.1,0.1,0.1', 'FALABELLA,2025,11209,1.5,0.1,0.1'])
        self.assertFalse(res.es_valido)
        self.assertEqual([(e.linea, e.columna) for e in res.errores], [(3, 'factor_08')])
        self.assertEqual(len(res.filas), 1)        # la fila buena se lee, pero el archivo no se confirma

    def test_inyeccion_de_formulas_es_rechazada(self):
        for peligro in ('=CMD()', '+1+1', '-2', '@SUM(A1)'):
            with self.subTest(celda=peligro):
                res = self.procesar([f'{peligro},2025,10482,0.1,0.1,0.1'])
                self.assertFalse(res.es_valido)
                self.assertEqual(res.errores[0].columna, 'nemotecnico')

    def test_formula_en_una_celda_numerica(self):
        res = self.procesar(['BCI,2025,10831,=1+1,0.1,0.1'])
        self.assertFalse(res.es_valido)
        self.assertEqual(res.errores[0].columna, 'factor_08')

    def test_mas_de_8_decimales(self):
        res = self.procesar(['BCI,2025,10831,0.123456789,0,0'])
        self.assertEqual((res.errores[0].columna, res.errores[0].mensaje), ('factor_08', 'Máximo 8 decimales por factor.'))

    def test_valores_no_numericos(self):
        res = self.procesar(['BCI,2025,10831,abc,0,0'])
        self.assertEqual(res.errores[0].columna, 'factor_08')

    def test_filas_duplicadas(self):
        res = self.procesar(['BCI,2025,10831,0.1,0,0', 'bci,2025,10831,0.2,0,0'])
        self.assertFalse(res.es_valido)
        self.assertIn('fila 2', res.errores[0].mensaje)

    def test_secuencia_minima_para_corredores(self):
        res = self.procesar(['BCI,2025,10000,0.1,0,0'], secuencia_minima=fx.SECUENCIA_MINIMA_CORREDOR)
        self.assertEqual(res.errores[0].columna, 'secuencia')
        ok = self.procesar(['BCI,2025,10001,0.1,0,0'], secuencia_minima=fx.SECUENCIA_MINIMA_CORREDOR)
        self.assertTrue(ok.es_valido)

    def test_columna_faltante_o_desconocida(self):
        res = csvc.procesar_csv('nemotecnico,ejercicio\nBCI,2025\n', csvc.MODO_FACTORES)
        self.assertEqual(res.errores[0].columna, 'secuencia')
        res = csvc.procesar_csv('nemotecnico,ejercicio,secuencia,otra\nBCI,2025,10001,1\n', csvc.MODO_FACTORES)
        self.assertIn('no reconocida', res.errores[0].mensaje)

    def test_archivo_vacio_y_binario(self):
        self.assertFalse(csvc.procesar_csv('', csvc.MODO_FACTORES).es_valido)
        self.assertFalse(csvc.procesar_csv(b'\xff\xfe\x00\x01', csvc.MODO_FACTORES).es_valido)

    def test_archivo_solo_con_encabezado_no_es_valido(self):
        self.assertFalse(self.procesar([]).es_valido)

    def test_limite_de_tamano(self):
        grande = b'a' * (csvc.MAX_BYTES + 1)
        res = csvc.procesar_csv(grande, csvc.MODO_FACTORES)
        self.assertIn('10 MB', res.errores[0].mensaje)

    def test_punto_y_coma_con_coma_decimal(self):
        texto = 'nemotecnico;ejercicio;secuencia;factor_08\nAESANDES;2025;10482;0,42150000\n'
        res = csvc.procesar_csv(texto, csvc.MODO_FACTORES)
        self.assertTrue(res.es_valido)
        self.assertEqual(res.filas[0].factores[8], Decimal('0.42150000'))

    def test_acepta_bom_utf8(self):
        texto = '\ufeffnemotecnico,ejercicio,secuencia,factor_08\nBCI,2025,10831,0.5\n'
        self.assertTrue(csvc.procesar_csv(texto.encode('utf-8'), csvc.MODO_FACTORES).es_valido)

    def test_hash_es_estable(self):
        a = self.procesar(['BCI,2025,10831,0.1,0,0']).hash_sha256
        b = self.procesar(['BCI,2025,10831,0.1,0,0']).hash_sha256
        self.assertEqual(a, b)
        self.assertEqual(len(a), 64)

    def test_rendimiento_1000_filas_menos_de_un_segundo(self):
        columnas = csvc.columnas_factor()
        filas = [f'INS{i},2025,{10001 + i},' + ','.join(['0.05000000'] * len(columnas)) for i in range(1000)]
        texto = f"{','.join(csvc.COLUMNAS_BASE + columnas)}\n" + '\n'.join(filas)
        inicio = time.perf_counter()
        res = csvc.procesar_csv(texto, csvc.MODO_FACTORES)
        duracion = time.perf_counter() - inicio
        print(f'\n  [medición] 1000 filas x 30 factores validadas en {duracion:.3f} s')
        # 12 factores x 0.05 = 0.60 <= 1: todas válidas
        self.assertTrue(res.es_valido, res.errores[:3])
        self.assertEqual(len(res.filas), 1000)
        self.assertLess(duracion, 1.0)


class PruebasCargaMontos(unittest.TestCase):
    def procesar(self, filas, columnas=('monto_dividendo', 'monto_08', 'monto_09')):
        cuerpo = '\n'.join(filas)
        texto = f"{','.join(csvc.COLUMNAS_BASE + tuple(columnas))}\n{cuerpo}\n"
        return csvc.procesar_csv(texto, csvc.MODO_MONTOS)

    def test_calcula_factores_desde_montos(self):
        res = self.procesar(['AESANDES,2025,10482,10000000,4215000,3000000'])
        self.assertTrue(res.es_valido)
        self.assertEqual(res.filas[0].factores[8], Decimal('0.42150000'))
        self.assertEqual(res.filas[0].factores[9], Decimal('0.30000000'))

    def test_montos_que_superan_el_dividendo(self):
        res = self.procesar(['AESANDES,2025,10482,1000,700,400'])
        self.assertFalse(res.es_valido)
        self.assertEqual(res.errores[0].columna, csvc.COLUMNA_SUMA)

    def test_dividendo_cero(self):
        res = self.procesar(['AESANDES,2025,10482,0,0,0'])
        self.assertEqual(res.errores[0].columna, 'monto_dividendo')

    def test_falta_el_monto_del_dividendo(self):
        res = csvc.procesar_csv('nemotecnico,ejercicio,secuencia,monto_08\nBCI,2025,10001,5\n', csvc.MODO_MONTOS)
        self.assertEqual(res.errores[0].columna, 'monto_dividendo')


class PruebasColumnasOpcionales(unittest.TestCase):
    CABECERA = 'nemotecnico,ejercicio,secuencia,fecha_pago,descripcion,isfut,factor_08\n'

    def procesar(self, fila, modo=csvc.MODO_FACTORES, cabecera=None):
        return csvc.procesar_csv((cabecera or self.CABECERA) + fila + '\n', modo)

    def test_fecha_en_ambos_formatos(self):
        import datetime
        for texto in ('2025-04-25', '25-04-2025', '25/04/2025'):
            with self.subTest(fecha=texto):
                res = self.procesar(f'BCI,2025,10001,{texto},Dividendo,Sí,0.5')
                self.assertTrue(res.es_valido, res.errores)
                self.assertEqual(res.filas[0].fecha_pago, datetime.date(2025, 4, 25))

    def test_fecha_invalida(self):
        for texto in ('31-02-2025', '2025-13-01', '25.04.2025', 'ayer', '1800-01-01'):
            with self.subTest(fecha=texto):
                res = self.procesar(f'BCI,2025,10001,{texto},Dividendo,No,0.5')
                self.assertEqual([e.columna for e in res.errores], ['fecha_pago'])

    def test_isfut_acepta_si_y_no(self):
        for texto, esperado in (('Sí', True), ('si', True), ('1', True), ('No', False), ('0', False)):
            with self.subTest(isfut=texto):
                res = self.procesar(f'BCI,2025,10001,2025-04-25,D,{texto},0.5')
                self.assertEqual(res.filas[0].isfut, esperado)
        self.assertEqual(self.procesar('BCI,2025,10001,2025-04-25,D,quizas,0.5').errores[0].columna, 'isfut')

    def test_columnas_opcionales_vacias(self):
        res = self.procesar('BCI,2025,10001,,,,0.5')
        self.assertTrue(res.es_valido)
        fila = res.filas[0]
        self.assertEqual((fila.fecha_pago, fila.descripcion, fila.isfut), (None, '', None))

    def test_descripcion_larga_y_formula_en_descripcion(self):
        self.assertEqual(self.procesar('BCI,2025,10001,,' + 'a' * 201 + ',No,0.5').errores[0].columna, 'descripcion')
        self.assertEqual(self.procesar('BCI,2025,10001,,=HYPERLINK(),No,0.5').errores[0].columna, 'descripcion')

    def test_descripcion_con_comas_entre_comillas(self):
        res = self.procesar('BCI,2025,10001,,"Dividendo N° 4, definitivo",No,0.5')
        self.assertEqual(res.filas[0].descripcion, 'Dividendo N° 4, definitivo')

    def test_las_columnas_opcionales_tambien_valen_en_modo_montos(self):
        cabecera = 'nemotecnico,ejercicio,secuencia,fecha_pago,monto_dividendo,monto_08\n'
        res = self.procesar('BCI,2025,10001,2025-04-25,1000,500', modo=csvc.MODO_MONTOS, cabecera=cabecera)
        self.assertTrue(res.es_valido, res.errores)
        self.assertEqual(res.filas[0].factores[8], Decimal('0.50000000'))


class PruebasRobustezDelCSV(unittest.TestCase):
    def test_campo_gigante_no_provoca_error_interno(self):
        res = csvc.procesar_csv('a' * 300_000, csvc.MODO_FACTORES)
        self.assertFalse(res.es_valido)
        self.assertEqual(res.errores[0].columna, 'archivo')

    def test_comillas_sin_cerrar_no_provocan_error_interno(self):
        texto = 'nemotecnico,ejercicio,secuencia,descripcion\nBCI,2025,10001,"sin cerrar\n'
        res = csvc.procesar_csv(texto, csvc.MODO_FACTORES)
        self.assertFalse(res.es_valido)

    def test_descripcion_con_salto_de_linea_se_rechaza(self):
        texto = 'nemotecnico,ejercicio,secuencia,descripcion\nBCI,2025,10001,"línea 1\nlínea 2"\n'
        res = csvc.procesar_csv(texto, csvc.MODO_FACTORES)
        self.assertEqual([e.columna for e in res.errores], ['descripcion'])

    def test_archivo_de_un_solo_byte_en_el_limite(self):
        res = csvc.procesar_csv(b'a' * csvc.MAX_BYTES, csvc.MODO_FACTORES)
        self.assertFalse(res.es_valido)                  # procesado (no rechazado por tamaño) pero inválido
        self.assertNotIn('10 MB', res.errores[0].mensaje)


class PruebasExportacion(unittest.TestCase):
    def fila(self, **cambios):
        base = {'nemotecnico': 'BCI', 'ejercicio': 2025, 'secuencia': 10831, 'fecha_pago': '2025-03-28',
                'descripcion': 'Dividendo', 'isfut': 'No', 'factor_08': '0.65000000'}
        base.update(cambios)
        return base

    def test_celda_segura_neutraliza_formulas(self):
        for peligro in ('=1+1', '+1', '-1', '@SUM(A1)', '\tcmd', ' =x'):
            self.assertTrue(exportar.celda_segura(peligro).startswith("'"), peligro)
        self.assertEqual(exportar.celda_segura('Dividendo'), 'Dividendo')
        self.assertEqual(exportar.celda_segura(None), '')

    def test_la_exportacion_se_puede_volver_a_cargar(self):
        texto = exportar.a_csv([self.fila(), self.fila(nemotecnico='AESANDES', secuencia=10482)])
        res = csvc.procesar_csv(texto, csvc.MODO_FACTORES)
        self.assertTrue(res.es_valido, res.errores)
        self.assertEqual(len(res.filas), 2)
        self.assertEqual(res.filas[0].factores[8], Decimal('0.65000000'))

    def test_una_formula_en_la_descripcion_queda_neutralizada_y_sigue_siendo_cargable(self):
        texto = exportar.a_csv([self.fila(descripcion='=HYPERLINK("http://x")')])
        self.assertIn("'=HYPERLINK", texto)
        self.assertTrue(csvc.procesar_csv(texto, csvc.MODO_FACTORES).es_valido)

    def test_encabezado_completo(self):
        self.assertEqual(exportar.a_csv([]).split('\r\n')[0].split(',')[:3], ['nemotecnico', 'ejercicio', 'secuencia'])
        self.assertEqual(len(exportar.COLUMNAS), 3 + 3 + 30)


if __name__ == '__main__':
    unittest.main()
