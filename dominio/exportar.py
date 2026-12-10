"""Exportación de calificaciones a CSV (Python puro).

El formato es el mismo de la carga masiva (se puede volver a cargar) y neutraliza
la inyección de fórmulas: una celda que empiece con = + - @ se antepone con «'».
"""
import csv
import io

from . import factores as fx
from .carga_csv import COLUMNAS_BASE, COLUMNAS_OPCIONALES, PREFIJOS_PELIGROSOS

COLUMNAS = COLUMNAS_BASE + COLUMNAS_OPCIONALES + tuple(fx.nombre_columna(n) for n in fx.NUMEROS)


def celda_segura(valor):
    texto = '' if valor is None else str(valor)
    return "'" + texto if texto.lstrip(' ').startswith(PREFIJOS_PELIGROSOS) else texto


def a_csv(filas):
    """`filas`: iterable de dict con las claves de COLUMNAS. Devuelve el texto CSV."""
    salida = io.StringIO()
    escritor = csv.DictWriter(salida, fieldnames=list(COLUMNAS), lineterminator='\r\n')
    escritor.writeheader()
    for fila in filas:
        escritor.writerow({columna: celda_segura(fila.get(columna, '')) for columna in COLUMNAS})
    return salida.getvalue()
