from decimal import Decimal

from django import forms

from dominio import carga_csv as csvc
from dominio import factores as fx

from .models import CalificacionTributaria as C
from .models import Instrumento
from .servicios import SECUENCIA_MINIMA


def validar_secuencia(origen, secuencia):
    minimo = SECUENCIA_MINIMA[origen]
    if secuencia < minimo:
        raise forms.ValidationError(f'La secuencia debe ser mayor o igual a {minimo}.')


def existe_duplicada(origen, corredor, instrumento, ejercicio, secuencia, excluir_pk=None):
    """Llave única por ámbito (el formulario no incluye origen ni corredora)."""
    repetidas = C.objects.filter(origen=origen, instrumento=instrumento, ejercicio=ejercicio, secuencia=secuencia)
    if origen == C.Origen.CORREDOR:
        repetidas = repetidas.filter(corredor=corredor)
    return repetidas.exclude(pk=excluir_pk).exists()


MENSAJE_DUPLICADA = 'Ya existe una calificación con el mismo instrumento, ejercicio y secuencia.'
CAMPOS_BASE = (
    'instrumento', 'ejercicio', 'fecha_pago', 'descripcion', 'secuencia', 'isfut',
    'numero_dividendo', 'valor_historico', 'factor_actualizacion',
)


class CalificacionForm(forms.ModelForm):
    class Meta:
        model = C
        fields = list(CAMPOS_BASE) + [fx.nombre_columna(n) for n in fx.NUMEROS]
        widgets = {'fecha_pago': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')}

    def __init__(self, *args, ambito, **kwargs):
        super().__init__(*args, **kwargs)
        self.origen, self.corredor = ambito
        for opcional in ('numero_dividendo', 'valor_historico', 'factor_actualizacion'):
            self.fields[opcional].required = False
        for n in fx.NUMEROS:
            self.fields[fx.nombre_columna(n)].required = False          # vacío = 0
        self.campos_base = [self[n] for n in CAMPOS_BASE]
        self.grupo_suma = [self[fx.nombre_columna(n)] for n in fx.GRUPO_SUMA]
        self.grupo_otros = [self[fx.nombre_columna(n)] for n in fx.NUMEROS if n not in fx.GRUPO_SUMA]

    def clean_secuencia(self):
        secuencia = self.cleaned_data['secuencia']
        validar_secuencia(self.origen, secuencia)
        return secuencia

    def clean(self):
        datos = super().clean()
        for n in fx.NUMEROS:                                             # vacío = 0
            columna = fx.nombre_columna(n)
            if columna not in self.errors and datos.get(columna) is None:
                datos[columna] = Decimal('0')
        if not any(fx.nombre_columna(n) in self.errors for n in fx.NUMEROS):
            factores = {n: datos[fx.nombre_columna(n)] for n in fx.NUMEROS}
            for numero, mensaje in fx.validar_factores(factores):
                self.add_error(None if numero is None else fx.nombre_columna(numero), mensaje)
        if all(k in datos for k in ('instrumento', 'ejercicio', 'secuencia')):
            if existe_duplicada(self.origen, self.corredor, datos['instrumento'], datos['ejercicio'],
                                datos['secuencia'], self.instance.pk):
                self.add_error(None, MENSAJE_DUPLICADA)
        return datos

    def save(self, commit=True):
        calificacion = super().save(commit=False)
        calificacion.origen = self.origen
        calificacion.corredor = self.corredor
        if commit:
            calificacion.save()
        return calificacion


class CalificacionPorMontosForm(forms.Form):
    """Ingreso asistido: se digitan montos y el sistema calcula los factores (monto / dividendo, truncado a 8 decimales)."""

    instrumento = forms.ModelChoiceField(queryset=Instrumento.objects.order_by('nemotecnico'))
    ejercicio = forms.IntegerField(min_value=1990, max_value=2100)
    fecha_pago = forms.DateField(label='Fecha de pago', widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'))
    descripcion = forms.CharField(label='Descripción', max_length=200)
    secuencia = forms.IntegerField(min_value=1, max_value=2_147_483_647)
    isfut = forms.BooleanField(label='ISFUT', required=False)
    numero_dividendo = forms.IntegerField(label='Número de dividendo', required=False, min_value=0)
    valor_historico = forms.DecimalField(label='Valor histórico', required=False, min_value=Decimal('0'),
                                         max_digits=18, decimal_places=4)
    factor_actualizacion = forms.DecimalField(label='Factor de actualización', required=False,
                                              min_value=Decimal('0'), max_digits=12, decimal_places=fx.DECIMALES,
                                              initial=Decimal('0'))
    monto_dividendo = forms.DecimalField(label='Monto del dividendo', min_value=Decimal('0.00000001'),
                                         max_digits=24, decimal_places=8)

    def __init__(self, *args, ambito, **kwargs):
        super().__init__(*args, **kwargs)
        self.origen, self.corredor = ambito
        self.factores = None
        for n in fx.NUMEROS:
            self.fields[f'monto_{n:02d}'] = forms.DecimalField(
                label=f'Monto {n}', required=False, min_value=Decimal('0'), max_digits=24, decimal_places=8)
        self.campos_base = [self[n] for n in CAMPOS_BASE]
        self.campo_dividendo = self['monto_dividendo']
        self.grupo_suma = [self[f'monto_{n:02d}'] for n in fx.GRUPO_SUMA]
        self.grupo_otros = [self[f'monto_{n:02d}'] for n in fx.NUMEROS if n not in fx.GRUPO_SUMA]

    def clean_secuencia(self):
        secuencia = self.cleaned_data['secuencia']
        validar_secuencia(self.origen, secuencia)
        return secuencia

    def clean(self):
        datos = super().clean()
        columnas = [f'monto_{n:02d}' for n in fx.NUMEROS]
        if datos.get('monto_dividendo') is not None and not any(c in self.errors for c in columnas):
            montos = {n: datos.get(f'monto_{n:02d}') or Decimal('0') for n in fx.NUMEROS}
            self.factores = fx.calcular_factores(montos, datos['monto_dividendo'])
            for numero, mensaje in fx.validar_factores(self.factores):
                if numero is None:
                    self.add_error(None, 'Los montos 8 al 19 superan el monto del dividendo. ' + mensaje)
                else:
                    self.add_error(f'monto_{numero:02d}', f'El monto {numero} supera el monto del dividendo.')
        if all(k in datos for k in ('instrumento', 'ejercicio', 'secuencia')):
            if existe_duplicada(self.origen, self.corredor, datos['instrumento'], datos['ejercicio'], datos['secuencia']):
                self.add_error(None, MENSAJE_DUPLICADA)
        return datos


class InstrumentoForm(forms.ModelForm):
    class Meta:
        model = Instrumento
        fields = ['nemotecnico', 'nombre', 'mercado', 'tipo_sociedad', 'inscrito']
        labels = {'nemotecnico': 'Nemotécnico', 'inscrito': 'Inscrito en Nuam'}

    def __init__(self, *args, puede_inscribir, **kwargs):
        super().__init__(*args, **kwargs)
        if not puede_inscribir:
            del self.fields['inscrito']       # un corredor solo registra instrumentos «no inscritos»

    def clean_nemotecnico(self):
        valor = self.cleaned_data['nemotecnico'].strip().upper()
        if not csvc.RE_NEMOTECNICO.match(valor):
            raise forms.ValidationError('Use letras, números, punto o guion (máximo 20 caracteres).')
        return valor
