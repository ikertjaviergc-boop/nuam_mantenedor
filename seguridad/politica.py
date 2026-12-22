"""Política de seguridad del Mantenedor NUAM (Python puro, sin Django).

Reúne en un solo lugar los parámetros y las reglas de acceso para poder
probarlos de forma aislada y citarlos en el informe.
"""

# --- Parámetros de bloqueo (se bloquea el EQUIPO, nunca la cuenta) ---
MAX_INTENTOS_FALLIDOS = 3
INACTIVIDAD_SEGUNDOS = 10 * 60

# --- Roles ---
CORREDOR = 'corredor'
ANALISTA = 'analista'
SUPERVISOR = 'supervisor'
ADMIN = 'admin'

NOMBRES_ROL = {
    CORREDOR: 'Corredor de bolsa',
    ANALISTA: 'Analista Nuam / Bolsa',
    SUPERVISOR: 'Supervisor / Auditor',
    ADMIN: 'Administrador',
}

# Rango jerárquico: define quién puede reactivar el equipo bloqueado de quién.
RANGO = {CORREDOR: 1, ANALISTA: 2, SUPERVISOR: 3, ADMIN: 4}

# --- Matriz de permisos (mínimo privilegio) ---
# El Administrador gestiona cuentas y seguridad, pero NO toca calificaciones.
PERMISOS = {
    CORREDOR: frozenset({
        'calificaciones.ver_propias', 'calificaciones.editar_propias',
        'cargas.subir_propias', 'historico.ver_propio',
        'comparador.ver', 'instrumentos.registrar',
    }),
ANALISTA: frozenset({
        'calificaciones.ver_bolsa', 'calificaciones.editar_bolsa',
        'calificaciones.eliminar_bolsa',
        'cargas.subir_bolsa', 'comparador.ver', 'historico.ver_bolsa',
        'instrumentos.registrar', 'instrumentos.gestionar',
    }),
    SUPERVISOR: frozenset({
        'calificaciones.ver_todas', 'historico.ver', 'auditoria.ver',
        'comparador.ver', 'terminales.desbloquear',
    }),
    ADMIN: frozenset({
        'usuarios.gestionar', 'corredoras.gestionar', '2fa.restablecer',
        'terminales.desbloquear', 'seguridad.ver_registro',
    }),
}


# El Administrador es el rango más alto: nadie por encima puede reactivar su equipo. Para que nunca quede
# inutilizado, su inactividad CIERRA la sesión (se exige volver a autenticarse con 2FA) en vez de bloquear el equipo.
ROLES_SIN_BLOQUEO_POR_INACTIVIDAD = frozenset({ADMIN})


def bloquea_equipo_por_inactividad(rol):
    return rol not in ROLES_SIN_BLOQUEO_POR_INACTIVIDAD


def tiene_permiso(rol, permiso):
    return permiso in PERMISOS.get(rol, frozenset())


def puede_desbloquear(rol_desbloqueador, id_desbloqueador, rol_bloqueado=None, id_bloqueado=None):
    """¿Puede este usuario reactivar un equipo bloqueado?

    - Equipo bloqueado por intentos fallidos (no hay usuario identificado):
      basta un Supervisor/Auditor o un Administrador.
    - Equipo bloqueado por inactividad: el usuario debe tener rango superior
      al del usuario bloqueado, y nunca puede ser el mismo usuario.
    - Si el bloqueado es Administrador, solo otro Administrador lo reactiva.
    """
    if not tiene_permiso(rol_desbloqueador, 'terminales.desbloquear'):
        return False
    if rol_bloqueado is None:
        return True
    if id_desbloqueador == id_bloqueado:
        return False
    if rol_bloqueado == ADMIN:
        return rol_desbloqueador == ADMIN
    return RANGO[rol_desbloqueador] > RANGO[rol_bloqueado]
