# Indicadores de Trozado · Glover

Aplicación Streamlit con PostgreSQL (Neon). Los cálculos y la clasificación
usan los módulos existentes de `scanner_app`; no hay carga manual de Excel.

## Configuración

Instalar `requirements.txt` y ejecutar `streamlit run streamlit_app.py`.
La configuración de ejemplo está en `.streamlit/secrets.toml.example`:

- `connections.postgresql`: URL SQLAlchemy de la base.
- `drive.carpeta_local`: ruta de Drive para escritorio en el PC de planta (opcional).
- `gcp_service_account`: campos del JSON de una cuenta de servicio como tabla TOML.
- `drive.folder_id`: carpeta Trozado; valor predeterminado
  `11bpT2cnen50C1BMORTKMiiUoecSO-bWn`.

Habilitar Drive API v3 en el proyecto Google y dar acceso de **lector** a la
cuenta de servicio en la unidad compartida o carpeta. El cliente solicita
solo `drive.readonly`. Nunca versionar el JSON ni el archivo real de secretos.
La carpeta local tiene prioridad cuando es accesible; en ese caso no se requiere
cuenta de servicio. Sin ninguna fuente, por ejemplo en Streamlit Cloud, se muestran
el estado de sincronización, los conflictos, los errores y el historial de la base.

## Sincronización

Al usar la app con una fuente accesible se revisa Drive si pasaron 10 minutos desde el último intento.
No es un servicio en segundo plano: para actualizar sin sesiones abiertas,
programar el CLI. **Cargas → Sincronizar ahora** permite revisar en cualquier momento.

Se recorren las subcarpetas, excepto `Defectos` (sin distinguir mayúsculas).
Se aceptan nombres `RUN_*.xlsx` y se omiten reportes que contengan `-Defects`
y los temporales de Excel (`~$…`).
El número de RUN, fecha y turno provienen del contenido del Excel, igual que
en la carga manual anterior. Los nombres irregulares siguen la tolerancia del
parser existente; un error real de lectura o validación se registra por archivo.

`drive_sync_archivos` guarda la versión (`modified_time`, MD5), ruta y resultado.
Solo se reprocesan archivos nuevos o modificados, incluidos los que antes
fallaron. Un RUN existente con el mismo nombre se registra como `ya_cargado`.
Si el nombre es distinto queda como `conflicto`; el reemplazo exige confirmar
en un diálogo y vuelve a comprobar la versión de Drive antes de escribir.

Cada archivo se confirma en una transacción independiente. Los errores revierten
el archivo completo y no interrumpen los demás. Un advisory lock común a la
app y el CLI impide dos sincronizaciones simultáneas. El lock mantiene una
transacción dedicada abierta para funcionar también con el pool de Neon.
Se requieren al menos dos conexiones disponibles durante la sincronización.

La migración aditiva `scanner_app/drive_sync.sql` se aplica automáticamente al
sincronizar, y también mediante el script de carga inicial. El estado del último
intento se conserva incluso cuando no hay archivos nuevos.

## Carga desde la carpeta local y tarea programada

En el PC de planta, instalar Google Drive para escritorio e iniciar sesión con
un usuario que tenga acceso a Trozado. Agregar un acceso directo a la carpeta
de la unidad compartida en **Mi unidad**, por ejemplo `G:\Mi unidad\Trozado`.
La unidad `G:` pertenece a esa sesión: el PC debe estar encendido, con la sesión
iniciada y Drive para escritorio en ejecución.

Para habilitar también la sincronización y los reemplazos desde la app del PC,
agregar en la sección `[drive]` de sus secretos (ver el archivo de ejemplo):

```toml
[drive]
carpeta_local = 'G:\Mi unidad\Trozado'
```

La fuente local recorre nombres y fechas sin leer el contenido ni calcular MD5,
para evitar descargar cientos de archivos en modo streaming. Los archivos
modificados hace menos de 60 segundos se omiten hasta la próxima revisión, sin
registrar errores. Solo al procesar un archivo se lee su contenido. Su identidad
es `local:` más la ruta relativa; la versión usa la fecha UTC truncada a segundos.
Los archivos con error se reintentan aunque la versión no cambie. Al cambiar de
Drive API a la fuente local habrá una primera revisión de todos los archivos:
los RUN existentes conservan las reglas de duplicados y conflictos.

Desde la raíz del repositorio, revisar primero sin descargar ni escribir en la base:

```powershell
python scripts/sync_drive.py --carpeta-local 'G:\Mi unidad\Trozado' --dry-run
```

El modo de simulación consulta la base y cuenta nuevos, modificados, reintentos
de error y omitidos, mostrando los primeros nombres. Si no existe la tabla de
seguimiento, todos los candidatos se consideran nuevos. No crea tablas, incluso
si se combina con `--crear-esquema`. No valida el contenido de los Excel.

Carga inicial en la base existente de Trozado:

```powershell
python scripts/sync_drive.py --carpeta-local 'G:\Mi unidad\Trozado'
```

La URL se resuelve en este orden: `--database-url`, `TROZADO_DATABASE_URL`,
`connections.postgresql.url` en `.streamlit/secrets.toml` relativo a la raíz
del repositorio, independiente del directorio actual. Este CLI **ignora
`DATABASE_URL`**, que puede pertenecer a otro proyecto. La carpeta también se
puede indicar mediante `TROZADO_CARPETA_LOCAL`.

Antes de cualquier escritura se comprueba `to_regclass('runs')`. Si falta `runs`,
se aborta sin cambios con código 2. Solo para una base nueva y elegida expresamente,
usar `--crear-esquema` para aplicar también `scanner_app/schema.sql`.

Instalar o reemplazar la tarea para el usuario actual, desde Windows PowerShell 5.1:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\instalar_tarea.ps1 -CarpetaLocal 'G:\Mi unidad\Trozado'
```

La tarea **Indicadores Trozado - Sincronizar RUN** ejecuta `pythonw.exe` cada
15 minutos indefinidamente desde ahora y desde el inicio de sesión, solo con
la sesión de ese usuario iniciada. Usa la raíz del repositorio como directorio
de trabajo y evita instancias simultáneas. Detecta `pythonw.exe` junto al
`python.exe` del PATH; se puede indicar otra instalación con
`-Python 'C:\ruta\pythonw.exe'` (también acepta `python.exe`).
La repetición no tiene duración final, según la
[documentación del Programador de tareas](https://learn.microsoft.com/en-us/windows/win32/taskschd/repetitionpattern-duration).

Para eliminarla:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\instalar_tarea.ps1 -Desinstalar
```

El registro queda en `%LOCALAPPDATA%\IndicadoresTrozado\sync_drive.log`, con
rotación de 1 MB y tres respaldos, además de la consola cuando existe.
Incluye cargados, ya cargados, conflictos, errores, omitidos y duración; no
registra la URL de conexión ni credenciales. Códigos de salida: `0` revisión
terminada u otra sesión con el lock, `1` falla (incluye archivos con error),
`2` base sin la tabla `runs`.

En Streamlit Cloud, omitir las fuentes en los secretos. **Cargas** muestra la
última sincronización y advierte si nunca se ha realizado o tiene más de dos
horas. Los reemplazos se confirman desde la app en el PC de planta.

## CLI con Drive API (alternativa)

```powershell
python scripts/sync_drive.py --database-url "postgresql+psycopg2://..." --service-account-json "C:\ruta\cuenta.json"
```

Como alternativa, definir `TROZADO_DATABASE_URL`, `GOOGLE_APPLICATION_CREDENTIALS`
(ruta al JSON) y, opcionalmente, `DRIVE_FOLDER_ID`; luego ejecutar:

```powershell
python scripts/sync_drive.py
```

Sin `--carpeta-local` ni `TROZADO_CARPETA_LOCAL` se conserva el uso de la
cuenta de servicio con acceso de solo lectura. El CLI nunca fuerza reemplazos;
los conflictos se consultan y resuelven en Cargas desde una instancia con fuente.

La app limpia su caché al sincronizar. Las cargas realizadas desde un proceso
CLI externo se ven al vencer la caché de lectura (2 minutos) o al presionar
**Actualizar indicadores**.

## Verificación local

```powershell
python -m pytest -q
```

Las pruebas usan Drive simulado, carpetas temporales fuera del repositorio y SQLite en memoria para comprobar rollback,
sin abrir conexiones reales. AppTest recorre todas las páginas con datos y
estados vacíos. `pytest` es una dependencia de desarrollo.

La paleta usa `#DD0000`, el rojo más frecuente del recorte original del logo.
El logo está en `assets/glover_logo.png` y la portada comprimida en
`assets/glover_portada.webp` (menos de 300 KB).
Los documentos de entrega de septiembre de 2026 describen la versión histórica.
