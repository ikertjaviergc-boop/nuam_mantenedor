import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models
from django.db.models import Q
from django.utils import timezone

from seguridad import politica


class Corredor(models.Model):
    """Corredora de bolsa. Cada dato de un corredor queda aislado por esta entidad."""

    nombre = models.CharField(max_length=150)
    rut = models.CharField(max_length=12, unique=True)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ['nombre']

    def __str__(self):
        return self.nombre


class Rol(models.TextChoices):
    CORREDOR = politica.CORREDOR, politica.NOMBRES_ROL[politica.CORREDOR]
    ANALISTA = politica.ANALISTA, politica.NOMBRES_ROL[politica.ANALISTA]
    SUPERVISOR = politica.SUPERVISOR, politica.NOMBRES_ROL[politica.SUPERVISOR]
    ADMIN = politica.ADMIN, politica.NOMBRES_ROL[politica.ADMIN]


class UsuarioManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault('rol', Rol.ADMIN)
        return super().create_superuser(username, email, password, **extra_fields)


class Usuario(AbstractUser):
    email = models.EmailField('correo electrónico', unique=True)
    rol = models.CharField(max_length=12, choices=Rol.choices, default=Rol.CORREDOR)
    corredor = models.ForeignKey(Corredor, null=True, blank=True, on_delete=models.PROTECT, related_name='usuarios')

    # Verificación en dos pasos (obligatoria para todos los roles)
    totp_secreto = models.CharField(max_length=32, blank=True)
    totp_confirmado = models.BooleanField(default=False)
    totp_ultimo_paso = models.BigIntegerField(default=0)

    objects = UsuarioManager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(rol='corredor', corredor__isnull=False)
                    | (~Q(rol='corredor') & Q(corredor__isnull=True))
                ),
                name='usuario_corredor_segun_rol',
                violation_error_message='El rol Corredor requiere una corredora; los demás roles no pueden tener una.',
            ),
        ]

    @property
    def rango(self):
        return politica.RANGO[self.rol]

    def tiene_permiso(self, permiso):
        return politica.tiene_permiso(self.rol, permiso)


class Terminal(models.Model):
    """Equipo (navegador) desde el que se accede, identificado por una cookie firmada.

    Los bloqueos por intentos fallidos o inactividad se aplican a este equipo y
    NO a la cuenta: el usuario puede seguir trabajando desde otro equipo.
    """

    class Motivo(models.TextChoices):
        INTENTOS = 'intentos_fallidos', 'Intentos fallidos'
        INACTIVIDAD = 'inactividad', 'Inactividad'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    creado_en = models.DateTimeField(auto_now_add=True)
    intentos_fallidos = models.PositiveSmallIntegerField(default=0)
    bloqueado = models.BooleanField(default=False)
    motivo = models.CharField(max_length=20, choices=Motivo.choices, blank=True)
    usuario_bloqueado = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    bloqueado_en = models.DateTimeField(null=True, blank=True)
    desbloqueado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    desbloqueado_en = models.DateTimeField(null=True, blank=True)

    @property
    def intentos_restantes(self):
        return max(0, politica.MAX_INTENTOS_FALLIDOS - self.intentos_fallidos)

    def registrar_fallo(self):
        """Suma un intento fallido. Devuelve True si el equipo quedó bloqueado."""
        self.intentos_fallidos += 1
        if self.intentos_fallidos >= politica.MAX_INTENTOS_FALLIDOS:
            self.bloquear(self.Motivo.INTENTOS)
            return True
        self.save(update_fields=['intentos_fallidos'])
        return False

    def reiniciar_intentos(self):
        if self.intentos_fallidos:
            self.intentos_fallidos = 0
            self.save(update_fields=['intentos_fallidos'])

    def bloquear(self, motivo, usuario=None):
        self.bloqueado = True
        self.motivo = motivo
        self.usuario_bloqueado = usuario
        self.bloqueado_en = timezone.now()
        self.save()

    def desbloquear(self, por):
        self.bloqueado = False
        self.intentos_fallidos = 0
        self.desbloqueado_por = por
        self.desbloqueado_en = timezone.now()
        self.save()
