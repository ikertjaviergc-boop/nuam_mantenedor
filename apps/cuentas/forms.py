from django import forms
from django.contrib.auth import password_validation

from .models import Corredor, Rol, Usuario


class UsuarioCrearForm(forms.ModelForm):
    password = forms.CharField(
        label='Contraseña temporal', strip=False, widget=forms.PasswordInput,
        help_text='Mínimo 12 caracteres. La persona configurará su verificación en dos pasos en el primer ingreso.',
    )

    class Meta:
        model = Usuario
        fields = ['username', 'email', 'first_name', 'last_name', 'rol', 'corredor']
        labels = {'username': 'Usuario', 'first_name': 'Nombre', 'last_name': 'Apellido',
                  'rol': 'Rol', 'corredor': 'Corredora (solo para el rol Corredor)'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['corredor'].queryset = Corredor.objects.filter(activo=True)
        self.fields['corredor'].required = False

    def clean(self):
        datos = super().clean()
        rol, corredor = datos.get('rol'), datos.get('corredor')
        if rol == Rol.CORREDOR and not corredor:
            self.add_error('corredor', 'Un corredor debe pertenecer a una corredora.')
        if rol and rol != Rol.CORREDOR and corredor:
            self.add_error('corredor', 'Solo el rol Corredor se asocia a una corredora.')
        clave = datos.get('password')
        if clave:
            try:
                password_validation.validate_password(
                    clave, user=Usuario(username=datos.get('username', ''), email=datos.get('email', '')))
            except forms.ValidationError as error:
                self.add_error('password', error)
        return datos

    def save(self, commit=True):
        usuario = super().save(commit=False)
        usuario.set_password(self.cleaned_data['password'])
        if commit:
            usuario.save()
        return usuario
