import time
from functools import wraps

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
import hmac
import json
import os
import uuid

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST   

from apps.auditoria.models import LogAuditoria
from apps.auditoria.servicios import registrar
from seguridad import politica, totp

from .forms import UsuarioCrearForm
from .models import Terminal, Usuario

VIGENCIA_PASO_CLAVE = 5 * 60  # segundos entre la contraseña y el código de 2FA


# ---------------------------------------------------------------- utilidades

def permiso_requerido(permiso):
    """Exige sesión iniciada y que el rol tenga el permiso (si no, 403 y registro)."""
    def decorador(vista):
        @wraps(vista)
        def envoltura(request, *args, **kwargs):
            if not request.user.tiene_permiso(permiso):
                registrar(request, 'acceso_denegado', detalle={'permiso': permiso, 'ruta': request.path})
                return render(request, '403.html', status=403)
            return vista(request, *args, **kwargs)
        return login_required(envoltura)
    return decorador


def _limpiar_pre2fa(request):
    request.session.pop('pre2fa_usuario', None)
    request.session.pop('pre2fa_ts', None)


def _usuario_pre2fa(request):
    """Usuario que ya validó su contraseña y falta su segundo factor."""
    uid = request.session.get('pre2fa_usuario')
    if not uid or time.time() - request.session.get('pre2fa_ts', 0) > VIGENCIA_PASO_CLAVE:
        _limpiar_pre2fa(request)
        return None
    return Usuario.objects.filter(pk=uid, is_active=True).first()


def _registrar_fallo(request, accion, usuario_texto='', usuario=None):
    """Cuenta un intento fallido en el equipo. Devuelve True si el equipo quedó bloqueado."""
    quedo_bloqueado = request.terminal.registrar_fallo()
    registrar(request, accion, usuario=usuario, usuario_texto=usuario_texto,
              detalle={'intentos_en_el_equipo': request.terminal.intentos_fallidos})
    if quedo_bloqueado:
        registrar(request, 'terminal_bloqueado_intentos', usuario=usuario, usuario_texto=usuario_texto,
                  detalle={'max_intentos': politica.MAX_INTENTOS_FALLIDOS})
    return quedo_bloqueado


def _completar_login(request, usuario, paso):
    usuario.totp_ultimo_paso = paso
    usuario.save(update_fields=['totp_ultimo_paso'])
    _limpiar_pre2fa(request)
    login(request, usuario)
    request.session['ultima_actividad'] = time.time()
    request.terminal.reiniciar_intentos()
    registrar(request, 'login_exitoso', usuario=usuario)
    return redirect('inicio')


# ---------------------------------------------------------------- acceso

def ingresar(request):
    if request.user.is_authenticated:
        return redirect('inicio')
    error = None
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        usuario = authenticate(request, username=username, password=request.POST.get('password', ''))
        if usuario is None:
            if _registrar_fallo(request, 'login_fallido', usuario_texto=username):
                return redirect('bloqueado')
            error = ('Usuario o contraseña incorrectos. Intentos restantes en este equipo: '
                     f'{request.terminal.intentos_restantes}.')
        else:
            request.session['pre2fa_usuario'] = usuario.pk
            request.session['pre2fa_ts'] = time.time()
            registrar(request, 'login_clave_correcta', usuario=usuario)
            return redirect('verificar_2fa' if usuario.totp_confirmado else 'configurar_2fa')
    return render(request, 'ingresar.html', {'error': error})


def verificar_2fa(request):
    usuario = _usuario_pre2fa(request)
    if usuario is None:
        return redirect('ingresar')
    if not usuario.totp_confirmado:
        return redirect('configurar_2fa')
    error = None
    if request.method == 'POST':
        paso = totp.verificar(usuario.totp_secreto, request.POST.get('codigo', ''), usuario.totp_ultimo_paso)
        if paso is None:
            if _registrar_fallo(request, 'verificacion_2fa_fallida', usuario=usuario):
                _limpiar_pre2fa(request)
                return redirect('bloqueado')
            error = ('Código incorrecto o ya utilizado. Intentos restantes en este equipo: '
                     f'{request.terminal.intentos_restantes}.')
        else:
            return _completar_login(request, usuario, paso)
    return render(request, 'verificar_2fa.html', {'error': error, 'usuario_pre': usuario})


def configurar_2fa(request):
    """Primer ingreso: enlaza la app autenticadora y confirma con un código."""
    usuario = _usuario_pre2fa(request)
    if usuario is None:
        return redirect('ingresar')
    if usuario.totp_confirmado:
        return redirect('verificar_2fa')
    if not usuario.totp_secreto:
        usuario.totp_secreto = totp.generar_secreto()
        usuario.save(update_fields=['totp_secreto'])
    error = None
    if request.method == 'POST':
        paso = totp.verificar(usuario.totp_secreto, request.POST.get('codigo', ''), usuario.totp_ultimo_paso)
        if paso is None:
            if _registrar_fallo(request, 'configuracion_2fa_fallida', usuario=usuario):
                _limpiar_pre2fa(request)
                return redirect('bloqueado')
            error = ('Código incorrecto. Intentos restantes en este equipo: '
                     f'{request.terminal.intentos_restantes}.')
        else:
            usuario.totp_confirmado = True
            usuario.save(update_fields=['totp_confirmado'])
            registrar(request, '2fa_activado', usuario=usuario)
            return _completar_login(request, usuario, paso)
    return render(request, 'configurar_2fa.html', {
        'error': error,
        'secreto': usuario.totp_secreto,
        'uri': totp.uri_aprovisionamiento(usuario.totp_secreto, usuario.get_username()),
    })


@require_POST
def salir(request):
    if request.user.is_authenticated:
        registrar(request, 'logout')
    logout(request)
    return redirect('ingresar')


@require_POST
@login_required
def actividad(request):
    """Latido del navegador: el middleware ya refrescó la última actividad."""
    return HttpResponse(status=204)


# ---------------------------------------------------------------- bloqueo del equipo

def _requisito_desbloqueo(terminal):
    bloqueado = terminal.usuario_bloqueado
    if bloqueado is None:
        return 'un Supervisor/Auditor o un Administrador'
    if bloqueado.rol == politica.ADMIN:
        return 'otro Administrador'
    if bloqueado.rol == politica.SUPERVISOR:
        return 'un Administrador'
    return 'un Supervisor/Auditor o un Administrador'


def bloqueado(request):
    """Pantalla del equipo bloqueado: solo un usuario de mayor rango, presente, lo reactiva."""
    terminal = request.terminal
    if not terminal.bloqueado:
        return redirect('ingresar')
    error = None
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        autorizador = authenticate(request, username=username, password=request.POST.get('password', ''))
        if autorizador is None or not autorizador.totp_confirmado:
            error = 'Credenciales no válidas para reactivar este equipo.'
            registrar(request, 'desbloqueo_fallido', usuario_texto=username, detalle={'causa': 'credenciales'})
        else:
            paso = totp.verificar(autorizador.totp_secreto, request.POST.get('codigo', ''),
                                  autorizador.totp_ultimo_paso)
            bloqueado_usuario = terminal.usuario_bloqueado
            if paso is None:
                error = 'Código de verificación incorrecto o ya utilizado.'
                registrar(request, 'desbloqueo_fallido', usuario=autorizador, detalle={'causa': 'codigo_2fa'})
            elif not politica.puede_desbloquear(
                    autorizador.rol, autorizador.pk,
                    bloqueado_usuario.rol if bloqueado_usuario else None,
                    bloqueado_usuario.pk if bloqueado_usuario else None):
                error = f'Para reactivar este equipo se requiere {_requisito_desbloqueo(terminal)}.'
                registrar(request, 'desbloqueo_rechazado_rango', usuario=autorizador,
                          detalle={'rol_autorizador': autorizador.rol})
            else:
                autorizador.totp_ultimo_paso = paso
                autorizador.save(update_fields=['totp_ultimo_paso'])
                motivo = terminal.motivo
                terminal.desbloquear(autorizador)
                registrar(request, 'terminal_desbloqueado', usuario=autorizador, detalle={'motivo_bloqueo': motivo})
                messages.success(request, 'Equipo reactivado. Ya se puede iniciar sesión.')
                return redirect('ingresar')
    return render(request, 'bloqueado.html', {
        'terminal': terminal,
        'requisito': _requisito_desbloqueo(terminal),
        'error': error,
    })


# ---------------------------------------------------------------- inicio y administración

@login_required
def inicio(request):
    return render(request, 'inicio.html', {
        'permisos': sorted(politica.PERMISOS[request.user.rol]),
        'puede_usuarios': request.user.tiene_permiso('usuarios.gestionar'),
    })


@permiso_requerido('usuarios.gestionar')
def usuarios_lista(request):
    usuarios = Usuario.objects.select_related('corredor').order_by('username')
    return render(request, 'usuarios_lista.html', {'usuarios': usuarios})


@permiso_requerido('usuarios.gestionar')
def usuario_crear(request):
    form = UsuarioCrearForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        nuevo = form.save()
        registrar(request, 'usuario_creado', categoria=LogAuditoria.Categoria.ADMINISTRACION,
                  detalle={'usuario': nuevo.username, 'rol': nuevo.rol})
        messages.success(request, f'Usuario {nuevo.username} creado. Configurará su verificación en dos pasos al ingresar.')
        return redirect('usuarios_lista')
    return render(request, 'usuario_form.html', {'form': form})


@require_POST
@permiso_requerido('usuarios.gestionar')
def usuario_estado(request, pk):
    objetivo = get_object_or_404(Usuario, pk=pk)
    if objetivo.pk == request.user.pk:
        messages.error(request, 'No puede desactivar su propia cuenta.')
    else:
        objetivo.is_active = not objetivo.is_active
        objetivo.save(update_fields=['is_active'])
        registrar(request, 'usuario_activado' if objetivo.is_active else 'usuario_desactivado',
                  categoria=LogAuditoria.Categoria.ADMINISTRACION, detalle={'usuario': objetivo.username})
    return redirect('usuarios_lista')


@require_POST
@permiso_requerido('2fa.restablecer')
def usuario_reset_2fa(request, pk):
    objetivo = get_object_or_404(Usuario, pk=pk)
    objetivo.totp_secreto = ''
    objetivo.totp_confirmado = False
    objetivo.totp_ultimo_paso = 0
    objetivo.save(update_fields=['totp_secreto', 'totp_confirmado', 'totp_ultimo_paso'])
    registrar(request, '2fa_restablecido', categoria=LogAuditoria.Categoria.ADMINISTRACION,
              detalle={'usuario': objetivo.username})
    messages.success(request, f'Verificación en dos pasos de {objetivo.username} restablecida.')
    return redirect('usuarios_lista')


def salud(request):
    """Chequeo de salud para Docker y monitoreo: verifica la conexión con la base de datos."""
    try:
        connection.ensure_connection()
    except Exception:
        return JsonResponse({'estado': 'error'}, status=503)
    return JsonResponse({'estado': 'ok'})

@csrf_exempt
@require_POST
def desbloquear_externo(request):
    """Recuperación fuera de banda protegida por X-Unlock-Token (variable UNLOCK_TOKEN)."""
    token_esperado = os.environ.get('UNLOCK_TOKEN', '').strip()
    if len(token_esperado) < 16:
        return JsonResponse(
            {'ok': False, 'error': 'Recuperación externa no configurada.'},
            status=503,
        )

    token_recibido = request.headers.get('X-Unlock-Token', '').strip()
    if not token_recibido or not hmac.compare_digest(token_recibido, token_esperado):
        registrar(
            request,
            'terminal_desbloqueo_externo_rechazado',
            detalle={'motivo': 'token_invalido'},
        )
        return JsonResponse({'ok': False, 'error': 'No autorizado.'}, status=403)

    equipo_id = ''
    if request.body:
        try:
            datos = json.loads(request.body.decode('utf-8'))
            equipo_id = str(datos.get('equipo', '')).strip()
        except (ValueError, UnicodeDecodeError):
            equipo_id = ''

    qs = Terminal.objects.filter(bloqueado=True).select_related('usuario_bloqueado')
    if equipo_id:
        try:
            identificador = uuid.UUID(equipo_id)
        except ValueError:
            return JsonResponse({'ok': False, 'error': 'ID de equipo inválido.'}, status=400)
        bloqueados = list(qs.filter(id=identificador))
    else:
        bloqueados = list(qs)

    for terminal in bloqueados:
        detalle = {
            'motivo_bloqueo': terminal.motivo,
            'usuario_bloqueado': terminal.usuario_bloqueado.get_username() if terminal.usuario_bloqueado else None,
        }
        terminal.desbloquear(None)
        registrar(
            request,
            'terminal_desbloqueado_externo',
            detalle=detalle,
        )

    return JsonResponse({'ok': True, 'reactivados': len(bloqueados)})