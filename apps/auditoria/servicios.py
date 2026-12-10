import logging

from .models import LogAuditoria

logger = logging.getLogger('nuam.auditoria')


def registrar(request, accion, *, categoria=LogAuditoria.Categoria.SEGURIDAD,
              usuario=None, usuario_texto='', detalle=None):
    """Guarda un evento en LogAuditoria con IP y equipo (terminal) de origen."""
    if usuario is None and getattr(request, 'user', None) is not None and request.user.is_authenticated:
        usuario = request.user
    terminal = getattr(request, 'terminal', None)
    entrada = LogAuditoria.objects.create(
        usuario=usuario,
        usuario_texto=usuario_texto or (usuario.get_username() if usuario else ''),
        categoria=categoria,
        accion=accion,
        detalle_json=detalle or {},
        ip=request.META.get('REMOTE_ADDR') or None,
        terminal=terminal.id if terminal else None,
    )
    logger.info('%s usuario=%s ip=%s detalle=%s', accion, entrada.usuario_texto or '-', entrada.ip, entrada.detalle_json)
    return entrada
