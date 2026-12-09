-- Control de Drive: migración aditiva e idempotente, sin modificar los RUN.
CREATE TABLE IF NOT EXISTS drive_sync_archivos (
    drive_file_id TEXT PRIMARY KEY,
    nombre TEXT NOT NULL,
    ruta_carpeta TEXT NOT NULL,
    modified_time TIMESTAMPTZ NOT NULL,
    md5 TEXT,
    estado TEXT NOT NULL CHECK (estado IN ('cargado', 'ya_cargado', 'conflicto', 'error')),
    run_numero INTEGER,
    detalle TEXT,
    procesado_en TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_drive_sync_estado ON drive_sync_archivos(estado);

-- Una fila conserva el último intento incluso cuando no hay archivos nuevos.
CREATE TABLE IF NOT EXISTS drive_sync_estado (
    id SMALLINT PRIMARY KEY CHECK (id = 1),
    iniciado_en TIMESTAMPTZ,
    finalizado_en TIMESTAMPTZ,
    detalle TEXT,
    cargados INTEGER NOT NULL DEFAULT 0
);
