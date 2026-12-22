from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from dominio import factores as fx


class Instrumento(models.Model):
    class Mercado(models.TextChoices):
        ACCIONES = 'acciones', 'Acciones'
        CFI = 'cfi', 'CFI'
        FONDOS_MUTUOS = 'fondos_mutuos', 'Fondos Mutuos'

    nemotecnico = models.CharField(max_length=20, unique=True)
    nombre = models.CharField(max_length=150, blank=True)
    mercado = models.CharField(max_length=20, choices=Mercado.choices)
    inscrito = models.BooleanField(default=True)
    class TipoSociedad(models.TextChoices):
        ABIERTA = 'A', 'Abierta'
        CERRADA = 'C', 'Cerrada'

    tipo_sociedad = models.CharField('tipo de sociedad', max_length=1, choices=TipoSociedad.choices, blank=True)

    class Meta:
        ordering = ['nemotecnico']

    def __str__(self):
        return self.nemotecnico


class DocumentoCarga(models.Model):
    """Archivo CSV cargado: se conserva el original y su huella para trazabilidad."""

    class Modo(models.TextChoices):
        FACTORES = 'factores', 'Factores'
        MONTOS = 'montos', 'Montos (DJ 1948)'

    corredor = models.ForeignKey('cuentas.Corredor', null=True, blank=True, on_delete=models.PROTECT, related_name='+')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    modo = models.CharField(max_length=10, choices=Modo.choices)
    nombre_archivo = models.CharField(max_length=255)
    hash_sha256 = models.CharField(max_length=64, db_index=True)
    tamano_bytes = models.PositiveIntegerField()
    contenido = models.TextField()
    resumen_json = models.JSONField(default=dict, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-creado_en']

    def __str__(self):
        return f'{self.nombre_archivo} ({self.creado_en:%Y-%m-%d %H:%M})'


def _campos_factor():
    """Un DecimalField(12, 8) por cada factor 8..37, con tope 0..1."""
    return {
        fx.nombre_columna(n): models.DecimalField(
            f'Factor {n}', max_digits=12, decimal_places=fx.DECIMALES, default=Decimal('0'),
            validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('1'))],
        )
        for n in fx.NUMEROS
    }


def _restricciones():
    restricciones = [
        # Un registro de corredor pertenece a una corredora; uno de Bolsa a ninguna.
        models.CheckConstraint(
            condition=Q(origen='corredor', corredor__isnull=False) | Q(origen='bolsa', corredor__isnull=True),
            name='calif_origen_segun_corredor',
            violation_error_message='Un registro de corredor requiere una corredora; uno de Bolsa no puede tenerla.',
        ),
        # Llave única por ámbito. Se separa porque en SQL los NULL no chocan entre sí.
        models.UniqueConstraint(
            fields=['corredor', 'instrumento', 'ejercicio', 'secuencia'],
            condition=Q(origen='corredor'), name='calif_unica_corredor'),
        models.UniqueConstraint(
            fields=['instrumento', 'ejercicio', 'secuencia'],
            condition=Q(origen='bolsa'), name='calif_unica_bolsa'),
    ]
    for n in fx.NUMEROS:
        columna = fx.nombre_columna(n)
        restricciones.append(models.CheckConstraint(
            condition=Q(**{f'{columna}__gte': 0, f'{columna}__lte': 1}),
            name=f'calif_{columna}_entre_0_y_1'))
    return restricciones


class CalificacionTributaria(models.Model):
    class Origen(models.TextChoices):
        CORREDOR = 'corredor', 'Corredor'
        BOLSA = 'bolsa', 'Bolsa'

    class Fuente(models.TextChoices):
        MANUAL = 'ingreso_manual', 'Ingreso manual'
        ARCHIVO = 'carga_archivo', 'Carga archivo'
        SISTEMA = 'sistema', 'Sistema'

    corredor = models.ForeignKey('cuentas.Corredor', null=True, blank=True, on_delete=models.PROTECT,
                                 related_name='calificaciones')
    instrumento = models.ForeignKey(Instrumento, on_delete=models.PROTECT, related_name='calificaciones')
    ejercicio = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1990), MaxValueValidator(2100)])
    fecha_pago = models.DateField('fecha de pago')
    descripcion = models.CharField('descripción', max_length=200)
    secuencia = models.PositiveIntegerField()
    isfut = models.BooleanField('ISFUT', default=False)
    numero_dividendo = models.PositiveIntegerField('número de dividendo', null=True, blank=True)
    valor_historico = models.DecimalField('valor histórico', max_digits=18, decimal_places=4, null=True, blank=True)
    factor_actualizacion = models.DecimalField(
        'factor de actualización', max_digits=12, decimal_places=fx.DECIMALES, default=Decimal('0'))
    origen = models.CharField(max_length=10, choices=Origen.choices)
    fuente = models.CharField(max_length=15, choices=Fuente.choices, default=Fuente.MANUAL)
    documento = models.ForeignKey(DocumentoCarga, null=True, blank=True, on_delete=models.PROTECT,
                                  related_name='calificaciones')
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    actualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name='+')
    creado_en = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField('fecha de actualización', auto_now=True)

    locals().update(_campos_factor())          # factor_08 ... factor_37

    class Meta:
        ordering = ['-ejercicio', 'instrumento__nemotecnico', 'secuencia']
        constraints = _restricciones()
        indexes = [
            models.Index(fields=['ejercicio', 'instrumento'], name='calif_ejercicio_instr_idx'),
            models.Index(fields=['corredor', 'ejercicio'], name='calif_corredor_ej_idx'),
            models.Index(fields=['origen', 'ejercicio', 'instrumento'], name='calif_busqueda_idx'),
        ]

    def __str__(self):
        return f'{self.instrumento} {self.ejercicio} #{self.secuencia} ({self.get_origen_display()})'

    @property
    def factores(self):
        return {n: getattr(self, fx.nombre_columna(n)) for n in fx.NUMEROS}

    @property
    def suma_8_19(self):
        return fx.suma_grupo(self.factores)
