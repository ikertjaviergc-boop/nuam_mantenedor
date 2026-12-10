from django.conf import settings
from django.db import models


class LogAuditoriaQuerySet(models.QuerySet):
    def update(self, *args, **kwargs):
        raise PermissionError('El registro de auditoría es de solo inserción.')

    def delete(self):
        raise PermissionError('El registro de auditoría es de solo inserción.')


class LogAuditoria(models.Model):
    """Registro inmutable (append-only) de eventos de seguridad y de datos.

    Se protege en dos capas: este modelo rechaza UPDATE/DELETE y, en
    PostgreSQL, un trigger hace lo mismo (scripts/sql/auditoria_solo_insercion.sql).
    """

    class Categoria(models.TextChoices):
        SEGURIDAD = 'seguridad', 'Seguridad'
        ADMINISTRACION = 'administracion', 'Administración'
        DATOS = 'datos', 'Datos'

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.PROTECT, related_name='+',
    )
    usuario_texto = models.CharField(max_length=150, blank=True)
    categoria = models.CharField(max_length=20, choices=Categoria.choices, default=Categoria.SEGURIDAD)
    accion = models.CharField(max_length=60)
    detalle_json = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    terminal = models.UUIDField(null=True, blank=True)
    fecha_hora = models.DateTimeField(auto_now_add=True)

    objects = LogAuditoriaQuerySet.as_manager()

    class Meta:
        ordering = ['-fecha_hora']
        indexes = [
            models.Index(fields=['categoria', 'fecha_hora']),
            models.Index(fields=['accion']),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError('El registro de auditoría es de solo inserción.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError('El registro de auditoría es de solo inserción.')

    def __str__(self):
        return f'{self.fecha_hora:%Y-%m-%d %H:%M:%S} {self.accion} ({self.usuario_texto or "-"})'
