"""Generación de datos masivos de prueba con Faker (solo desarrollo y pruebas).

Produce archivos CSV con errores inyectados a propósito y la lista de lo que se
espera que el validador detecte, para comparar «esperado vs obtenido».
Con la misma semilla se obtiene siempre el mismo archivo (pruebas repetibles).
"""
import csv
import io
import random
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from dominio import carga_csv as csvc
from dominio import factores as fx

LETRAS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
EJERCICIOS = (2023, 2024, 2025)
SECUENCIA_INICIAL = 10001
DESCRIPCIONES = ('Dividendo definitivo', 'Dividendo provisorio', 'Dividendo mínimo obligatorio',
                 'Reparto de beneficios', 'Dividendo eventual')
TIPOS_ERROR = ('suma_excede', 'factor_mayor_a_1', 'nueve_decimales', 'formula',
               'secuencia_reservada', 'no_numerico', 'duplicada')


def crear_faker(semilla=None):
    try:
        from faker import Faker
    except ImportError as error:
        raise ImportError('Falta Faker. Instálelo con: pip install -r requirements-dev.txt') from error
    try:
        fake = Faker('es_CL')
    except AttributeError:          # versión sin localización chilena
        fake = Faker('es_ES')
    if semilla is not None:
        fake.seed_instance(semilla)
    return fake


def generar_nemotecnicos(fake, cantidad):
    codigos = set()
    while len(codigos) < cantidad:
        codigos.add(fake.lexify('????', letters=LETRAS))
    return sorted(codigos)


def factores_validos(rng):
    """{numero: Decimal} con todos entre 0 y 1 y suma 8..19 <= 1 (truncando a 8 decimales)."""
    factores = {n: fx.CERO for n in fx.NUMEROS}
    elegidos = rng.sample(fx.GRUPO_SUMA, k=rng.randint(1, 4))
    pesos = {n: rng.random() + 0.01 for n in elegidos}
    total, objetivo = sum(pesos.values()), rng.uniform(0.3, 0.99)
    for n, peso in pesos.items():
        factores[n] = fx.truncar(Decimal(str(peso / total * objetivo)))
    otros = [n for n in fx.NUMEROS if n not in fx.GRUPO_SUMA]
    for n in rng.sample(otros, k=rng.randint(0, 4)):
        factores[n] = fx.truncar(Decimal(str(rng.random())))
    return factores


def _fila(rng, nemotecnico, ejercicio, secuencia):
    fila = {'nemotecnico': nemotecnico, 'ejercicio': str(ejercicio), 'secuencia': str(secuencia)}
    fila.update({fx.nombre_columna(n): format(v, 'f') for n, v in factores_validos(rng).items()})
    return fila


@dataclass
class Esperado:
    linea: int
    columna: str
    tipo: str


def _inyectar_error(tipo, fila, primera):
    """Daña la fila según el tipo y devuelve la columna donde el validador debe reportar el error."""
    if tipo == 'suma_excede':
        for n in fx.GRUPO_SUMA:
            fila[fx.nombre_columna(n)] = '0.00000000'
        fila['factor_08'], fila['factor_09'] = '0.50000000', '0.50000001'
        return csvc.COLUMNA_SUMA
    if tipo == 'factor_mayor_a_1':
        fila['factor_20'] = '1.50000000'
        return 'factor_20'
    if tipo == 'nueve_decimales':
        fila['factor_21'] = '0.123456789'
        return 'factor_21'
    if tipo == 'formula':
        fila['nemotecnico'] = '=' + fila['nemotecnico']
        return 'nemotecnico'
    if tipo == 'secuencia_reservada':
        fila['secuencia'] = '9999'
        return 'secuencia'
    if tipo == 'no_numerico':
        fila['factor_22'] = 'abc'
        return 'factor_22'
    if tipo == 'duplicada':
        for columna in csvc.COLUMNAS_BASE:
            fila[columna] = primera[columna]
        return 'nemotecnico'
    raise ValueError(f'Tipo de error desconocido: {tipo}')


def generar_csv(filas, errores_pct=0.0, semilla=42):
    """Devuelve (texto_csv, [Esperado]) con `filas` filas y ~`errores_pct`% de ellas con un error."""
    fake = crear_faker(semilla)
    rng = random.Random(semilla)
    nemotecnicos = generar_nemotecnicos(fake, max(10, filas // 20))
    registros = [_fila(rng, rng.choice(nemotecnicos), rng.choice(EJERCICIOS), SECUENCIA_INICIAL + i)
                 for i in range(filas)]

    esperados = []
    cantidad = min(max(filas - 2, 0), round(filas * errores_pct / 100))
    if cantidad:
        # La fila 0 nunca se daña: sirve de original para las duplicadas.
        for orden, i in enumerate(sorted(rng.sample(range(1, filas), cantidad))):
            tipo = TIPOS_ERROR[orden % len(TIPOS_ERROR)]
            columna = _inyectar_error(tipo, registros[i], registros[0])
            esperados.append(Esperado(linea=i + 2, columna=columna, tipo=tipo))

    salida = io.StringIO()
    escritor = csv.DictWriter(salida, fieldnames=list(csvc.COLUMNAS_BASE + csvc.columnas_factor()), lineterminator='\n')
    escritor.writeheader()
    escritor.writerows(registros)
    return salida.getvalue(), esperados


@dataclass
class Comparacion:
    esperados: int = 0
    detectados_ok: int = 0
    no_detectados: list = field(default_factory=list)     # esperado pero el validador no lo vio
    inesperados: list = field(default_factory=list)       # el validador reportó algo no inyectado

    @property
    def coincide(self):
        return not self.no_detectados and not self.inesperados


def comparar(esperados, resultado):
    """Compara los errores inyectados contra los que detectó el validador."""
    previstos = {(e.linea, e.columna) for e in esperados}
    obtenidos = {(e.linea, e.columna) for e in resultado.errores}
    return Comparacion(
        esperados=len(previstos), detectados_ok=len(previstos & obtenidos),
        no_detectados=sorted(previstos - obtenidos), inesperados=sorted(obtenidos - previstos))


def datos_calificacion(fake, rng):
    """Campos de texto/fecha de una calificación ficticia (para poblar la base)."""
    ejercicio = rng.choice(EJERCICIOS)
    return {
        'ejercicio': ejercicio,
        'fecha_pago': fake.date_between(start_date=date(ejercicio, 1, 1), end_date=date(ejercicio, 12, 28)),
        'descripcion': f'{rng.choice(DESCRIPCIONES)} N° {fake.numerify("##")}',
        'isfut': rng.random() < 0.25,
    }
