import uuid

from django.core.management.base import BaseCommand

from apps.auditoria.models import LogAuditoria
from apps.cuentas.models import Terminal


class Command(BaseCommand):
    help = ('Recuperación desde el servidor: lista los equipos bloqueados y reactiva los que se indiquen. '
            'Sin opciones solo lista. Queda registrado en la auditoría.')

    def add_arguments(self, parser):
        parser.add_argument('--todos', action='store_true', help='Reactiva todos los equipos bloqueados.')
        parser.add_argument('--equipo', default='', help='ID (UUID) de un equipo a reactivar.')

    def handle(self, *args, **opciones):
        bloqueados = list(Terminal.objects.filter(bloqueado=True).select_related('usuario_bloqueado'))
        if not bloqueados:
            self.stdout.write('No hay equipos bloqueados.')
            return
        for t in bloqueados:
            persona = t.usuario_bloqueado.get_username() if t.usuario_bloqueado else '(sin usuario identificado)'
            self.stdout.write(f'{t.id} | motivo: {t.get_motivo_display()} | usuario: {persona} | desde: {t.bloqueado_en:%d-%m-%Y %H:%M}')

        if opciones['equipo']:
            try:
                identificador = uuid.UUID(opciones['equipo'])
            except ValueError:
                self.stderr.write('El ID del equipo no es válido.')
                return
            seleccion = [t for t in bloqueados if t.id == identificador]
        elif opciones['todos']:
            seleccion = bloqueados
        else:
            self.stdout.write('Use --todos o --equipo <id> para reactivar.')
            return

        for t in seleccion:
            detalle = {'motivo_bloqueo': t.motivo, 'usuario_bloqueado': t.usuario_bloqueado.get_username() if t.usuario_bloqueado else None}
            t.desbloquear(None)
            LogAuditoria.objects.create(
                usuario=None, usuario_texto='consola-servidor', categoria=LogAuditoria.Categoria.SEGURIDAD,
                accion='terminal_desbloqueado_consola', detalle_json=detalle, terminal=t.id)
        self.stdout.write(self.style.SUCCESS(f'Equipos reactivados: {len(seleccion)}.'))
