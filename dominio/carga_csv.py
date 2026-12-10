"""Lectura y validación de archivos CSV de carga masiva (Python puro).

Dos modos:
- factores: el archivo trae los factores ya calculados (factor_08 ... factor_37).
- montos:   el archivo trae montos (DJ 1948); los factores se calculan a 8 decimales.

Si UNA fila tiene error, nada se guarda: el resultado lista cada error con su
fila y columna para mostrarlos en la previsualización.
"""
import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from . import factores as fx

MAX_BYTES = 10 * 1024 * 1024
MAX_FILAS = 5000
MODO_FACTORES = 'factores'
MODO_MONTOS = 'montos'

# Una celda que empieza así podría ejecutarse como fórmula al abrirla en Excel.
PREFIJOS_PELIGROSOS = ('=', '+', '-', '@', '\t', '\r')

RE_NEMOTECNICO = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,19}$')
RE_NUMERO = re.compile(r'^\d{1,18}(\.\d+)?$')
RE_ENTERO = re.compile(r'^\d{1,10}$')

COLUMNAS_BASE = ('nemotecnico', 'ejercicio', 'secuencia')
COLUMNAS_OPCIONALES = ('fecha_pago', 'descripcion', 'isfut')
RE_FECHA_ISO = re.compile(r'^(\d{4})-(\d{2})-(\d{2})$')
RE_FECHA_CL = re.compile(r'^(\d{2})[-/](\d{2})[-/](\d{4})$')
VALORES_SI = {'si', 'sí', 's', '1', 'true', 'x'}
VALORES_NO = {'no', 'n', '0', 'false'}
COLUMNA_SUMA = 'factor_08..factor_19'


def columnas_factor():
    return tuple(fx.nombre_columna(n) for n in fx.NUMEROS)


def columnas_monto():
    return tuple(f'monto_{n:02d}' for n in fx.NUMEROS)


def columnas_requeridas(modo):
    return COLUMNAS_BASE + (('monto_dividendo',) if modo == MODO_MONTOS else ())


def columnas_permitidas(modo):
    extra = ('monto_dividendo',) + columnas_monto() if modo == MODO_MONTOS else columnas_factor()
    return COLUMNAS_BASE + COLUMNAS_OPCIONALES + extra


@dataclass
class ErrorFila:
    linea: int
    columna: str
    mensaje: str


@dataclass
class FilaValida:
    linea: int
    nemotecnico: str
    ejercicio: int
    secuencia: int
    factores: dict
    fecha_pago: object = None      # date o None si la columna no viene
    descripcion: str = ''
    isfut: object = None           # True/False o None si la columna no viene


@dataclass
class ResultadoCarga:
    filas: list = field(default_factory=list)
    errores: list = field(default_factory=list)
    total_filas: int = 0
    hash_sha256: str = ''

    @property
    def es_valido(self):
        return self.total_filas > 0 and not self.errores

    @property
    def lineas_con_error(self):
        return sorted({e.linea for e in self.errores if e.linea > 1})


def procesar_csv(contenido, modo, *, secuencia_minima=1):
    datos = contenido if isinstance(contenido, bytes) else contenido.encode('utf-8')
    res = ResultadoCarga(hash_sha256=hashlib.sha256(datos).hexdigest())

    if len(datos) > MAX_BYTES:
        res.errores.append(ErrorFila(0, 'archivo', 'El archivo supera el máximo de 10 MB.'))
        return res
    try:
        texto = datos.decode('utf-8-sig')
    except UnicodeDecodeError:
        res.errores.append(ErrorFila(0, 'archivo', 'El archivo debe estar codificado en UTF-8.'))
        return res
    if '\x00' in texto:
        res.errores.append(ErrorFila(0, 'archivo', 'El archivo no es un CSV de texto válido.'))
        return res
    if not texto.strip():
        res.errores.append(ErrorFila(0, 'archivo', 'El archivo está vacío.'))
        return res

    primera = texto.splitlines()[0]
    delimitador = ';' if primera.count(';') > primera.count(',') else ','
    try:
        _leer(texto, delimitador, modo, secuencia_minima, res)
    except csv.Error as error:
        res.errores.append(ErrorFila(0, 'archivo', f'El archivo no es un CSV válido: {error}.'))
    return res


def _leer(texto, delimitador, modo, secuencia_minima, res):
    lector = csv.reader(io.StringIO(texto, newline=''), delimiter=delimitador, strict=True)
    encabezado = [c.strip().lower() for c in next(lector)]
    if not _encabezado_valido(encabezado, modo, res):
        return

    vistos = {}
    for linea, celdas in enumerate(lector, start=2):
        if not any(c.strip() for c in celdas):
            continue                                   # fila en blanco
        res.total_filas += 1
        if res.total_filas > MAX_FILAS:
            res.errores.append(ErrorFila(linea, 'archivo', f'El archivo supera las {MAX_FILAS} filas permitidas.'))
            break
        if len(celdas) != len(encabezado):
            res.errores.append(ErrorFila(linea, 'fila', 'La cantidad de columnas no coincide con el encabezado.'))
            continue
        fila = _procesar_fila(linea, dict(zip(encabezado, celdas)), modo, delimitador, secuencia_minima, res)
        if fila is None:
            continue
        llave = (fila.nemotecnico.upper(), fila.ejercicio, fila.secuencia)
        if llave in vistos:
            res.errores.append(ErrorFila(linea, 'nemotecnico', f'Fila duplicada: misma llave que la fila {vistos[llave]}.'))
        else:
            vistos[llave] = linea
            res.filas.append(fila)


def _encabezado_valido(encabezado, modo, res):
    correcto = True
    for columna in columnas_requeridas(modo):
        if columna not in encabezado:
            res.errores.append(ErrorFila(1, columna, f'Falta la columna obligatoria «{columna}».'))
            correcto = False
    permitidas = set(columnas_permitidas(modo))
    for columna in encabezado:
        if columna not in permitidas:
            res.errores.append(ErrorFila(1, columna, f'Columna no reconocida «{columna}».'))
            correcto = False
    if len(set(encabezado)) != len(encabezado):
        res.errores.append(ErrorFila(1, 'encabezado', 'El encabezado tiene columnas repetidas.'))
        correcto = False
    return correcto


def _texto_seguro(crudo, columna, linea, errores):
    """Devuelve la celda limpia, o None si es peligrosa (inyección de fórmulas)."""
    if crudo.lstrip(' ').startswith(PREFIJOS_PELIGROSOS):
        errores.append(ErrorFila(linea, columna, 'Celda no permitida: no puede comenzar con = + - @.'))
        return None
    return crudo.strip()


def _numero(texto, columna, linea, delimitador, errores):
    if texto == '':
        return Decimal(0)
    if delimitador == ';':
        texto = texto.replace(',', '.')
    if not RE_NUMERO.match(texto):
        errores.append(ErrorFila(linea, columna, 'Valor no numérico: use solo dígitos y punto (o coma con «;»).'))
        return None
    return Decimal(texto)


def _procesar_fila(linea, celdas, modo, delimitador, secuencia_minima, res):
    errores = []
    limpias = {}
    for columna, crudo in celdas.items():
        limpias[columna] = _texto_seguro(crudo, columna, linea, errores)
    if errores:                                         # celdas peligrosas: no se sigue leyendo
        res.errores.extend(errores)
        return None

    nemotecnico = limpias['nemotecnico']
    if not RE_NEMOTECNICO.match(nemotecnico):
        errores.append(ErrorFila(linea, 'nemotecnico', 'Nemotécnico inválido (letras, números, punto o guion; máx. 20).'))

    ejercicio = secuencia = None
    if RE_ENTERO.match(limpias['ejercicio']) and 1990 <= int(limpias['ejercicio']) <= 2100:
        ejercicio = int(limpias['ejercicio'])
    else:
        errores.append(ErrorFila(linea, 'ejercicio', 'El ejercicio debe ser un año entre 1990 y 2100.'))

    if RE_ENTERO.match(limpias['secuencia']) and secuencia_minima <= int(limpias['secuencia']) <= 2_147_483_647:
        secuencia = int(limpias['secuencia'])
    else:
        errores.append(ErrorFila(linea, 'secuencia', f'La secuencia debe ser un entero mayor o igual a {secuencia_minima}.'))

    fecha_pago = _fecha(limpias.get('fecha_pago', ''), linea, errores)
    descripcion = limpias.get('descripcion', '')
    if len(descripcion) > 200:
        errores.append(ErrorFila(linea, 'descripcion', 'La descripción admite como máximo 200 caracteres.'))
    elif any(ord(caracter) < 32 for caracter in descripcion):
        errores.append(ErrorFila(linea, 'descripcion', 'La descripción no admite saltos de línea ni caracteres de control.'))
    isfut = _booleano(limpias.get('isfut', ''), linea, errores)

    factores = None
    if modo == MODO_FACTORES:
        factores = _factores_directos(linea, limpias, delimitador, errores)
    else:
        factores = _factores_desde_montos(linea, limpias, delimitador, errores)

    if errores:
        res.errores.extend(errores)
        return None
    return FilaValida(linea, nemotecnico.upper(), ejercicio, secuencia, factores,
                      fecha_pago=fecha_pago, descripcion=descripcion, isfut=isfut)


def _fecha(texto, linea, errores):
    """AAAA-MM-DD o DD-MM-AAAA (también con /). Vacío = None."""
    if not texto:
        return None
    try:
        coincide = RE_FECHA_ISO.match(texto)
        if coincide:
            anio, mes, dia = (int(g) for g in coincide.groups())
        else:
            coincide = RE_FECHA_CL.match(texto)
            if not coincide:
                raise ValueError
            dia, mes, anio = (int(g) for g in coincide.groups())
        valor = date(anio, mes, dia)
        if not 1990 <= valor.year <= 2100:
            raise ValueError
        return valor
    except ValueError:
        errores.append(ErrorFila(linea, 'fecha_pago', 'Fecha inválida: use AAAA-MM-DD o DD-MM-AAAA.'))
        return None


def _booleano(texto, linea, errores):
    """Sí/No para ISFUT. Vacío = None (no se modifica)."""
    if not texto:
        return None
    valor = texto.lower()
    if valor in VALORES_SI:
        return True
    if valor in VALORES_NO:
        return False
    errores.append(ErrorFila(linea, 'isfut', 'ISFUT debe ser Sí o No.'))
    return None


def _factores_directos(linea, limpias, delimitador, errores):
    factores, hubo_error = {}, False
    for n in fx.NUMEROS:
        columna = fx.nombre_columna(n)
        if columna not in limpias:
            factores[n] = fx.CERO
            continue
        valor = _numero(limpias[columna], columna, linea, delimitador, errores)
        if valor is None:
            hubo_error = True
            continue
        if fx.decimales(valor) > fx.DECIMALES:
            errores.append(ErrorFila(linea, columna, 'Máximo 8 decimales por factor.'))
            hubo_error = True
        elif valor > 1:
            errores.append(ErrorFila(linea, columna, f'El factor {n} no puede ser mayor que 1.'))
            hubo_error = True
        factores[n] = valor
    if not hubo_error:
        for numero, mensaje in fx.validar_factores(factores):
            errores.append(ErrorFila(linea, COLUMNA_SUMA if numero is None else fx.nombre_columna(numero), mensaje))
    return factores


def _factores_desde_montos(linea, limpias, delimitador, errores):
    dividendo = _numero(limpias['monto_dividendo'], 'monto_dividendo', linea, delimitador, errores)
    if dividendo is not None and dividendo <= 0:
        errores.append(ErrorFila(linea, 'monto_dividendo', 'El monto del dividendo debe ser mayor que cero.'))
        dividendo = None
    montos, hubo_error = {}, dividendo is None
    for n in fx.NUMEROS:
        columna = f'monto_{n:02d}'
        if columna in limpias:
            valor = _numero(limpias[columna], columna, linea, delimitador, errores)
            if valor is None:
                hubo_error = True
            else:
                montos[n] = valor
    if hubo_error:
        return None
    factores = fx.calcular_factores(montos, dividendo)
    for numero, mensaje in fx.validar_factores(factores):
        columna = COLUMNA_SUMA if numero is None else f'monto_{numero:02d}'
        errores.append(ErrorFila(linea, columna, mensaje.replace('factor', 'monto/dividendo', 1) if numero else mensaje))
    return factores
