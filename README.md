# Indicadores de Trozado · Glover

Aplicación Streamlit con PostgreSQL (Neon). Los cálculos y la clasificación
usan los módulos existentes de `scanner_app`; no hay carga manual de Excel.

## Configuración

Instalar `requirements.txt` y ejecutar `streamlit run streamlit_app.py`.
La configuración de ejemplo está en `.streamlit/secrets.toml.example`:

- `connections.postgresql`: URL SQLAlchemy de la base.
- `gcp_service_account`: campos del JSON de una cuenta de servicio como tabla TOML.
- `drive.folder_id`: carpeta Trozado; valor predeterminado
  `11bpT2cnen50C1BMORTKMiiUoecSO-bWn`.

Habilitar Drive API v3 en el proyecto Google y dar acceso de **lector** a la
cuenta de servicio en la unidad compartida o carpeta. El cliente solicita
solo `drive.readonly`. Nunca versionar el JSON ni el archivo real de secretos.
Sin cuenta de servicio configurada se pueden consultar los datos existentes.

## Sincronización

Al usar la app se revisa Drive si pasaron 10 minutos desde el último intento.
No es un servicio en segundo plano: para actualizar sin sesiones abiertas,
programar el CLI. **Cargas → Sincronizar ahora** permite revisar en cualquier momento.

Se recorren las subcarpetas, excepto `Defectos` (sin distinguir mayúsculas).
Se aceptan nombres `RUN_*.xlsx` y se omiten reportes que contengan `-Defects`.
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

## CLI y tareas programadas

```powershell
python scripts/sync_drive.py --database-url "postgresql+psycopg2://..." --service-account-json "C:\ruta\cuenta.json"
```

Como alternativa, definir `DATABASE_URL`, `GOOGLE_APPLICATION_CREDENTIALS`
(ruta al JSON) y, opcionalmente, `DRIVE_FOLDER_ID`; luego ejecutar:

```powershell
python scripts/sync_drive.py
```

Para una base nueva, agregar `--crear-esquema` para aplicar también
`scanner_app/schema.sql`. Sin ese argumento se presupone el esquema de
producción existente. El CLI nunca fuerza reemplazos.
Código de salida: `0` revisión terminada, `1` error, `2` otra sesión sincronizando.
Los conflictos se consultan y resuelven en Cargas.

La app limpia su caché al sincronizar. Las cargas realizadas desde un proceso
CLI externo se ven al vencer la caché de lectura (2 minutos) o al presionar
**Actualizar indicadores**.

## Verificación local

```powershell
python -m pytest -q -p no:cacheprovider
```

Las pruebas usan Drive simulado y SQLite en memoria para comprobar rollback,
sin abrir conexiones reales. AppTest recorre todas las páginas con datos y
estados vacíos. `pytest` es una dependencia de desarrollo.

La paleta usa `#DD0000`, el rojo más frecuente del recorte original del logo.
El logo está en `assets/glover_logo.png` y la portada comprimida en
`assets/glover_portada.webp` (menos de 300 KB).
Los documentos de entrega de septiembre de 2026 describen la versión histórica.
