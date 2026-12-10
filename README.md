# Mantenedor de Calificaciones Tributarias · NUAM

Implementación (Unidad 3) del diseño de la Unidad 2: aplicación web en Django con
PostgreSQL, control de acceso por roles y verificación en dos pasos.

Bloques implementados: **seguridad y cuentas**, **reglas de negocio de factores**
(cálculo y validación a 8 decimales, validador de CSV) y **calificaciones** (listado con
filtros, alta, edición y baja con auditoría y aislamiento por corredora).

## Política de seguridad implementada

| Aspecto | Regla |
|---|---|
| Intentos fallidos | A los **3** intentos (contraseña o código de 2FA) se bloquea el **equipo**, no la cuenta |
| Inactividad | A los **10 minutos** sin actividad se cierra la sesión y se bloquea el equipo |
| Reactivación | Presencial: un usuario de mayor rango ingresa sus credenciales y su código de 2FA en ese equipo |
| Administrador | Su cuenta nunca se bloquea. Por inactividad se **cierra su sesión** (sin bloquear el equipo) y debe volver a entrar con 2FA; así siempre puede reactivar equipos. Recuperación desde el servidor: `python manage.py desbloquear_equipos --todos` |
| 2FA | TOTP (RFC 6238) obligatorio para **todos** los roles |
| Contraseñas | PBKDF2, mínimo 12 caracteres, validadores de Django |
| Auditoría | `LogAuditoria` de solo inserción (modelo + trigger en PostgreSQL) |

Roles: Corredor (1) < Analista Nuam (2) < Supervisor/Auditor (3) < Administrador (4).
El Administrador crea usuarios y asigna roles, restablece el 2FA y reactiva equipos,
pero **no** tiene permisos sobre calificaciones ni cargas (ver `seguridad/politica.py`).

El «equipo» es el navegador identificado por una cookie firmada (`nuam_terminal`).

## Requisitos

- Python 3.11 o superior
- (Opcional) Docker y Docker Compose para PostgreSQL

## Puesta en marcha rápida (SQLite, sin Docker)

```bash
python -m venv venv
venv\Scripts\activate            # Windows  (Linux/Mac: source venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env           # Linux/Mac: cp .env.example .env
python manage.py makemigrations cuentas auditoria calificaciones   # incluye el índice calif_busqueda_idx
python manage.py migrate
python manage.py crear_demo                  # usuarios de ejemplo; imprime su contraseña inicial
python manage.py crear_demo_calificaciones   # instrumentos y calificaciones de ejemplo
python manage.py runserver
```

Abrir http://localhost:8000. En el primer ingreso cada usuario enlaza su app
autenticadora con la clave que muestra la pantalla.

> Las migraciones generadas (`apps/*/migrations/`) deben subirse al repositorio.

## Puesta en marcha con PostgreSQL (Docker)

```bash
copy .env.example .env
docker compose up --build
docker compose exec web python manage.py crear_demo
docker compose exec web python manage.py crear_demo_calificaciones
```

Al arrancar con Docker se ejecuta `aplicar_restricciones_pg`, que instala en PostgreSQL el trigger de
solo inserción de la auditoría y la restricción «suma de factores 8 al 19 ≤ 1».

## Módulos del mantenedor

| Menú | Qué hace | Roles |
|---|---|---|
| Calificaciones | Listado con filtros, alta (por factores o por montos), edición y baja con auditoría | Corredor y Analista (editan); Supervisor (lectura) |
| Histórico | Consulta de ejercicios en solo lectura y extracción de la declaración en CSV | Corredor, Analista, Supervisor |
| Origen de datos | Comparación lado a lado Corredor vs Bolsa (prevalece el Corredor) | Corredor, Supervisor; el Analista ve solo el conteo |
| Cargas | Carga masiva CSV: subir, previsualizar, confirmar | Corredor y Analista |
| Instrumentos | Registro de instrumentos; los de un corredor quedan «No inscritos» hasta que el Analista los inscribe | Corredor y Analista |
| Registro de cambios | Consulta de solo lectura de la auditoría (el Administrador solo ve seguridad y administración) | Supervisor y Administrador |
| Usuarios | Alta de usuarios, roles, activación y restablecimiento de 2FA | Administrador |

Medidas de seguridad de la aplicación: Content-Security-Policy con nonce, cookies HttpOnly + SameSite Strict,
CSRF en todos los formularios, escape automático de plantillas, exportación CSV que neutraliza fórmulas,
validación de tipo, extensión y tamaño (10 MB) de los archivos, y `/salud/` para el chequeo de salud de Docker.

## Carga masiva de CSV

Menú **Cargas** (roles Corredor y Analista). Flujo: subir → previsualizar → confirmar.
Si una sola fila tiene error no se guarda nada; el detalle muestra fila, columna y motivo.

- Obligatorias: `nemotecnico`, `ejercicio`, `secuencia`. Opcionales: `fecha_pago`, `descripcion`, `isfut`.
- Tipo *Factores*: `factor_08` … `factor_37`. Tipo *Montos*: `monto_dividendo` y `monto_08` … `monto_37`.
- Si la calificación existe (mismo instrumento, ejercicio y secuencia en el ámbito del usuario) se actualiza; si no, se crea.
- Cada carga conserva el archivo original, su huella SHA-256 y queda registrada en la auditoría.
- Ejemplos listos en `ejemplos/`: `carga_demo_corredor_a.csv` (válido) y `carga_demo_con_errores.csv`.

## Datos masivos con Faker

Las pruebas masivas usan datos ficticios generados con [Faker](https://faker.readthedocs.io/).
Con la misma semilla se obtiene siempre el mismo resultado (pruebas repetibles).

```bash
pip install -r requirements-dev.txt
python manage.py generar_csv_masivo --filas 1000 --errores 5 --semilla 42   # CSV + comparación esperado vs obtenido
python manage.py poblar_masivo --calificaciones 10000 --semilla 42          # carga la base con datos ficticios
python manage.py medir_rendimiento                                          # tiempos reales vs criterio de aceptación
```

Prueba de estrés (con el servidor en marcha en otra terminal; para resultados fieles use PostgreSQL con Docker):

```bash
python manage.py estres_concurrente --usuarios 50 --segundos 60
```

Mide solicitudes por segundo, mediana, percentil 95 y tasa de error; el criterio es p95 < 2 s y errores < 1 %.

`generar_csv_masivo` inyecta siete tipos de error (suma mayor a 1, factor mayor a 1, nueve decimales,
fórmula maliciosa, secuencia reservada, valor no numérico y fila duplicada), guarda el archivo en
`ejemplos/` junto con un `*_esperados.json` y verifica que el validador detecte exactamente lo inyectado.

## Pruebas

```bash
python -m unittest seguridad.test_seguridad dominio.test_dominio -v   # lógica pura (TOTP, política, factores, CSV)
python manage.py test                                                # flujos completos (Django)
```

## Estructura

```
config/            configuración y URLs
seguridad/         política, roles/permisos y TOTP (Python puro, probado aparte)
dominio/           cálculo de factores y validación de CSV (Python puro, probado aparte)
ejemplos/          CSV de ejemplo: válido, con errores y por montos
apps/cuentas/      usuarios, corredoras, equipos (terminales), 2FA, bloqueo y administración
apps/auditoria/    registro de auditoría de solo inserción
apps/calificaciones/  instrumentos, calificaciones, documentos de carga y sus pantallas
templates/         pantallas
scripts/sql/       trigger de solo inserción para PostgreSQL
```

## Flujo de trabajo del equipo

- Rama `main` protegida; cada tarea en una rama `feature/<tarea>` y Pull Request con revisión de otro integrante.
- Mensajes de commit en infinitivo y con el código de la historia de usuario (ej.: `Agregar bloqueo de equipo por inactividad (HU-09)`).
