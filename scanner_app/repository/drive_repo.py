"""Control de sincronización; recibe conexiones SQLAlchemy, sin Streamlit."""

from pathlib import Path

from sqlalchemy import text


def crear_esquema(conn):
    sql = Path(__file__).resolve().parents[1].joinpath("drive_sync.sql").read_text(encoding="utf-8")
    conn.exec_driver_sql(sql)


def disponible(conn):
    return conn.execute(text("SELECT to_regclass('drive_sync_estado')")).scalar() is not None


def estado(conn):
    if not disponible(conn):
        return None
    row = conn.execute(text("SELECT * FROM drive_sync_estado WHERE id = 1")).mappings().first()
    return dict(row) if row else None


def archivos(conn):
    if not disponible(conn):
        return []
    return [dict(r) for r in conn.execute(text(
        "SELECT * FROM drive_sync_archivos ORDER BY procesado_en DESC, nombre"
    )).mappings()]


def guardar(conn, registro):
    conn.execute(text("""
        INSERT INTO drive_sync_archivos
            (drive_file_id, nombre, ruta_carpeta, modified_time, md5, estado, run_numero, detalle)
        VALUES (:drive_file_id, :nombre, :ruta_carpeta, :modified_time, :md5, :estado, :run_numero, :detalle)
        ON CONFLICT (drive_file_id) DO UPDATE SET
            nombre = EXCLUDED.nombre, ruta_carpeta = EXCLUDED.ruta_carpeta,
            modified_time = EXCLUDED.modified_time, md5 = EXCLUDED.md5,
            estado = EXCLUDED.estado, run_numero = EXCLUDED.run_numero,
            detalle = EXCLUDED.detalle, procesado_en = now()
    """), registro)


def iniciar(conn):
    conn.execute(text("""
        INSERT INTO drive_sync_estado (id, iniciado_en, detalle, cargados)
        VALUES (1, now(), NULL, 0)
        ON CONFLICT (id) DO UPDATE SET iniciado_en = now(), detalle = NULL, cargados = 0
    """))


def finalizar(conn, cargados, detalle=None):
    conn.execute(text("""
        UPDATE drive_sync_estado SET finalizado_en = now(), cargados = :cargados,
            detalle = :detalle WHERE id = 1
    """), {"cargados": cargados, "detalle": detalle})
