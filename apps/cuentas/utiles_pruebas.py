"""Funciones compartidas por las pruebas de las distintas apps."""
from django.urls import reverse

from seguridad import totp

from .models import Usuario

CLAVE = 'Clave-Segura-2026!'


def crear_usuario(username, rol, corredor=None):
    usuario = Usuario(username=username, email=f'{username}@prueba.cl', rol=rol, corredor=corredor,
                      totp_secreto=totp.generar_secreto(), totp_confirmado=True)
    usuario.set_password(CLAVE)
    usuario.save()
    return usuario


def codigo_valido(usuario):
    # Se reinicia el último paso usado para poder iniciar sesión varias veces en la misma prueba.
    Usuario.objects.filter(pk=usuario.pk).update(totp_ultimo_paso=0)
    return totp.codigo(usuario.totp_secreto)


def iniciar_sesion(client, usuario):
    client.post(reverse('ingresar'), {'username': usuario.username, 'password': CLAVE})
    return client.post(reverse('verificar_2fa'), {'codigo': codigo_valido(usuario)})
