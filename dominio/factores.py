"""Reglas de negocio de los factores tributarios (Python puro, sin Django).

Decisiones de diseño documentadas:
- Todo se calcula con Decimal (nunca float) para no perder precisión.
- Al calcular factores desde montos se TRUNCA a 8 decimales: así el error de
  redondeo jamás puede hacer que la suma de los factores 8 al 19 supere 1.
"""
from decimal import ROUND_DOWN, Decimal, InvalidOperation, localcontext

DECIMALES = 8
CUANTO = Decimal('0.00000001')
CERO = Decimal('0.00000000')
NUMEROS = tuple(range(8, 38))        # factores 8 al 37 (30 factores)
GRUPO_SUMA = tuple(range(8, 20))     # factores 8 al 19: su suma no puede superar 1
TOPE_SUMA = Decimal('1')
SECUENCIA_MINIMA_CORREDOR = 10001    # secuencias <= 10.000 quedan reservadas


def nombre_columna(numero):
    return f'factor_{numero:02d}'


def a_decimal(valor):
    """Convierte a Decimal exacto. Lanza ValueError si no es un número finito."""
    if isinstance(valor, Decimal):
        resultado = valor
    else:
        try:
            resultado = Decimal(str(valor).strip())
        except InvalidOperation:
            raise ValueError('No es un número válido')
    if not resultado.is_finite():
        raise ValueError('No es un número válido')
    return resultado


def decimales(valor):
    """Cantidad de decimales significativos de un Decimal."""
    return max(0, -valor.as_tuple().exponent)


def truncar(valor):
    return valor.quantize(CUANTO, rounding=ROUND_DOWN)


def calcular_factores(montos, monto_dividendo):
    """factor_n = monto_n / monto_dividendo, truncado a 8 decimales.

    `montos` es un dict {numero_factor: Decimal}; los que falten valen 0.
    """
    if monto_dividendo <= 0:
        raise ValueError('El monto del dividendo debe ser mayor que cero.')
    with localcontext() as contexto:
        contexto.prec = 60
        return {n: truncar(montos.get(n, Decimal(0)) / monto_dividendo) for n in NUMEROS}


def suma_grupo(factores):
    return sum((factores.get(n, CERO) for n in GRUPO_SUMA), CERO)


def validar_factores(factores):
    """Devuelve una lista de (numero_factor | None, mensaje). Vacía si todo está bien."""
    errores = []
    for n in NUMEROS:
        valor = factores.get(n)
        if valor is None:
            continue
        if valor < 0 or valor > 1:
            errores.append((n, f'El factor {n} debe estar entre 0 y 1.'))
        elif decimales(valor) > DECIMALES:
            errores.append((n, f'El factor {n} admite como máximo 8 decimales.'))
    suma = suma_grupo(factores)
    if suma > TOPE_SUMA:
        errores.append((None, f'La suma de los factores 8 al 19 es {suma:.8f} y excede 1.'))
    return errores
