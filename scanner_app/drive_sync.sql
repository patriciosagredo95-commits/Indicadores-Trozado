-- Control de Drive: migración aditiva e idempotente, sin modificar los RUN.
CREATE TABLE IF NOT EXISTS drive_sync_archivos (
    drive_file_id TEXT PRIMARY KEY,
    nombre TEXT NOT NULL,
    ruta_carpeta TEXT NOT NULL,
    modified_time TIMESTAMPTZ NOT NULL,
    md5 TEXT,
    estado TEXT NOT NULL CHECK (estado IN ('cargado', 'ya_cargado', 'conflicto', 'error', 'descartado')),
    run_numero INTEGER,
    detalle TEXT,
    procesado_en TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_drive_sync_estado ON drive_sync_archivos(estado);

-- 'descartado': archivo revisado que no se cargará (agregado el 21-12-2026). No se
-- reintenta ni se muestra en Datos y cargas; vuelve a procesarse solo si cambia en Drive.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conname = 'drive_sync_archivos_estado_check'
                     AND strpos(pg_get_constraintdef(oid), 'descartado') > 0) THEN
        ALTER TABLE drive_sync_archivos DROP CONSTRAINT IF EXISTS drive_sync_archivos_estado_check;
        ALTER TABLE drive_sync_archivos ADD CONSTRAINT drive_sync_archivos_estado_check
            CHECK (estado IN ('cargado', 'ya_cargado', 'conflicto', 'error', 'descartado'));
    END IF;
END $$;

-- Una fila conserva el último intento incluso cuando no hay archivos nuevos.
CREATE TABLE IF NOT EXISTS drive_sync_estado (
    id SMALLINT PRIMARY KEY CHECK (id = 1),
    iniciado_en TIMESTAMPTZ,
    finalizado_en TIMESTAMPTZ,
    detalle TEXT,
    cargados INTEGER NOT NULL DEFAULT 0
);
