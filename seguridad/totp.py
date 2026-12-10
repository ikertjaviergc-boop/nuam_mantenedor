"""Verificación en dos pasos (TOTP, RFC 6238) en Python puro.

Compatible con Google Authenticator, Microsoft Authenticator y Authy
(HMAC-SHA1, 6 dígitos, paso de 30 s).
"""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

PASO_SEGUNDOS = 30
DIGITOS = 6


def generar_secreto():
    """Secreto aleatorio de 160 bits en base32 (32 caracteres)."""
    return base64.b32encode(secrets.token_bytes(20)).decode('ascii').rstrip('=')


def _hotp(secreto, contador, digitos=DIGITOS):
    relleno = '=' * (-len(secreto) % 8)
    clave = base64.b32decode(secreto + relleno, casefold=True)
    mac = hmac.new(clave, struct.pack('>Q', contador), hashlib.sha1).digest()
    desplazamiento = mac[-1] & 0x0F
    numero = struct.unpack('>I', mac[desplazamiento:desplazamiento + 4])[0] & 0x7FFFFFFF
    return str(numero % (10 ** digitos)).zfill(digitos)


def paso_actual(ahora=None):
    ahora = time.time() if ahora is None else ahora
    return int(ahora // PASO_SEGUNDOS)


def codigo(secreto, ahora=None):
    """Código vigente para el instante dado (útil en pruebas)."""
    return _hotp(secreto, paso_actual(ahora))


def verificar(secreto, codigo_ingresado, ultimo_paso=0, ahora=None, ventana=1):
    """Devuelve el paso de tiempo validado o None si el código no sirve.

    - Tolera +-`ventana` pasos por desfase de reloj.
    - Rechaza pasos <= `ultimo_paso`: un código ya usado no se puede reutilizar.
    """
    limpio = ''.join(ch for ch in str(codigo_ingresado) if ch.isdigit())
    if len(limpio) != DIGITOS or not secreto:
        return None
    actual = paso_actual(ahora)
    for paso in range(actual - ventana, actual + ventana + 1):
        if paso > ultimo_paso and hmac.compare_digest(_hotp(secreto, paso), limpio):
            return paso
    return None


def uri_aprovisionamiento(secreto, cuenta, emisor='NUAM Mantenedor'):
    """URI otpauth:// para apps autenticadoras (se puede mostrar como QR)."""
    return (
        f'otpauth://totp/{quote(emisor)}:{quote(cuenta)}'
        f'?secret={secreto}&issuer={quote(emisor)}&digits={DIGITOS}&period={PASO_SEGUNDOS}'
    )
