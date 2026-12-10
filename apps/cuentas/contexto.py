from seguridad import politica


def politica_seguridad(request):
    """Expone los parámetros de bloqueo a las plantillas."""
    return {
        'max_intentos': politica.MAX_INTENTOS_FALLIDOS,
        'inactividad_minutos': politica.INACTIVIDAD_SEGUNDOS // 60,
        'inactividad_ms': politica.INACTIVIDAD_SEGUNDOS * 1000,
    }
