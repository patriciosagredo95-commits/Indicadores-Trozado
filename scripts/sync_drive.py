#!/usr/bin/env python
"""Sincroniza RUN desde Drive API o la carpeta local de Google Drive."""

import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import sys
from pathlib import Path
from time import monotonic
import tomllib

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scanner_app.drive_sync import DEFAULT_FOLDER_ID, FuenteCarpetaLocal, FuenteDriveAPI, ResultadoSync, cambio, sincronizar
from scanner_app.repository import drive_repo

LOG = logging.getLogger("indicadores_trozado.sync_drive")


def configurar_registro():
    LOG.setLevel(logging.INFO)
    LOG.propagate = False
    for handler in LOG.handlers[:]:
        handler.close()
        LOG.removeHandler(handler)
    carpeta = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "IndicadoresTrozado"
    carpeta.mkdir(parents=True, exist_ok=True)
    archivo = RotatingFileHandler(carpeta / "sync_drive.log", maxBytes=1024 * 1024, backupCount=3, encoding="utf-8")
    archivo.setFormatter(logging.Formatter("%(asctime)s · %(levelname)s · %(message)s"))
    LOG.addHandler(archivo)
    if sys.stdout is not None:
        consola = logging.StreamHandler(sys.stdout)
        consola.setFormatter(logging.Formatter("%(message)s"))
        LOG.addHandler(consola)


def resolver_database_url(argumento=None):
    if argumento:
        return argumento
    if os.environ.get("TROZADO_DATABASE_URL"):
        return os.environ["TROZADO_DATABASE_URL"]
    secretos = ROOT / ".streamlit" / "secrets.toml"
    if not secretos.exists():
        return None
    with secretos.open("rb") as archivo:
        return tomllib.load(archivo).get("connections", {}).get("postgresql", {}).get("url")


def verificar_base(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT to_regclass('runs')")).scalar() is not None


def estados_reproceso(valor):
    estados = frozenset(e.strip().casefold() for e in valor.split(","))
    permitidos = {"cargado", "ya_cargado", "conflicto", "error", "descartado"}
    if not estados or not estados <= permitidos:
        raise argparse.ArgumentTypeError("Use estados separados por coma: cargado, ya_cargado, conflicto, error, descartado.")
    return estados


def simular(engine, fuente, reprocesar=()):
    """Solo SELECT y metadatos: nunca descarga, migra ni registra estados."""
    candidatos = fuente.listar()
    with engine.connect() as conn:
        existe = conn.execute(text("SELECT to_regclass('drive_sync_archivos')")).scalar() is not None
        filas = conn.execute(text("SELECT * FROM drive_sync_archivos")).mappings() if existe else []
        anteriores = {r["drive_file_id"]: dict(r) for r in filas}
    grupos = dict(nuevos=[], modificados=[], reintentos=[], omitidos=[])
    for item in candidatos:
        previo = anteriores.get(item["id"])
        if previo is None:
            grupo = "nuevos"
        elif previo.get("estado") == "error" or previo.get("estado") in reprocesar:
            grupo = "reintentos"
        elif cambio(item, previo):
            grupo = "modificados"
        else:
            grupo = "omitidos"
        grupos[grupo].append(item["name"])
    LOG.info("Simulación: no se descargan archivos ni se escribe en la base.")
    for grupo, nombres in grupos.items():
        total = len(nombres) + (fuente.omitidos if grupo == "omitidos" else 0)
        LOG.info("%s: %s%s", grupo.capitalize(), total, " · " + ", ".join(nombres[:5]) if nombres else "")
    if fuente.omitidos:
        LOG.info("Omitidos por modificación hace menos de 60 segundos: %s", fuente.omitidos)
    return grupos


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", help="URL SQLAlchemy; luego TROZADO_DATABASE_URL y los secretos del repositorio.")
    parser.add_argument("--carpeta-local", default=os.getenv("TROZADO_CARPETA_LOCAL"), help="Carpeta de Drive para escritorio; alternativa: TROZADO_CARPETA_LOCAL.")
    parser.add_argument("--incluir", default=os.getenv("TROZADO_INCLUIR"), help='Con --carpeta-local: patrón de subcarpetas de primer nivel a recorrer, ej. "Run *".')
    parser.add_argument("--service-account-json", default=os.getenv("GOOGLE_APPLICATION_CREDENTIALS"), help="Ruta al JSON; alternativa: GOOGLE_APPLICATION_CREDENTIALS.")
    parser.add_argument("--folder-id", default=os.getenv("DRIVE_FOLDER_ID", DEFAULT_FOLDER_ID))
    parser.add_argument("--crear-esquema", action="store_true", help="Aplica el esquema completo antes de sincronizar; útil para una base nueva.")
    parser.add_argument("--dry-run", action="store_true", help="Solo lista y compara metadatos, sin descargar ni escribir en la base.")
    parser.add_argument("--reprocesar", type=estados_reproceso, default=frozenset(), metavar="ESTADOS",
                        help='Reevalúa una vez archivos en estos estados aunque no cambien, ej. "conflicto,error". También cuenta en --dry-run.')
    args = parser.parse_args(argv)
    inicio = monotonic()
    engine = fuente = None
    resultado = ResultadoSync()
    try:
        configurar_registro()
        url = resolver_database_url(args.database_url)
        if not url:
            LOG.error("Indique --database-url, TROZADO_DATABASE_URL o connections.postgresql.url en los secretos del repositorio.")
            return 1
        if not args.carpeta_local and not args.service_account_json:
            LOG.error("Indique --carpeta-local o --service-account-json, o su variable de entorno correspondiente.")
            return 1
        engine = create_engine(url, pool_pre_ping=True)
        # Comprobar el destino antes de cualquier escritura, incluso la migración.
        if not args.dry_run and not args.crear_esquema and not verificar_base(engine):
            LOG.error("La base seleccionada no contiene la tabla runs. Se abortó sin escribir. Revise la base de Trozado; use --crear-esquema solo para una base nueva.")
            return 2
        if args.carpeta_local:
            fuente = FuenteCarpetaLocal(args.carpeta_local, incluir=args.incluir)
        else:
            creds = json.loads(Path(args.service_account_json).read_text(encoding="utf-8"))
            fuente = FuenteDriveAPI(folder_id=args.folder_id, credenciales=creds)
        if args.dry_run:
            grupos = simular(engine, fuente, reprocesar=args.reprocesar)
            resultado.omitidos = len(grupos["omitidos"]) + fuente.omitidos
            return 0
        if args.crear_esquema:
            # No usar el seed: su salida por print no funciona con pythonw.
            with engine.begin() as conn:
                conn.exec_driver_sql((ROOT / "scanner_app" / "schema.sql").read_text(encoding="utf-8"))
                drive_repo.crear_esquema(conn)
        resultado = sincronizar(engine, fuente, reprocesar=args.reprocesar,
                                progreso=lambda i, total, nombre: LOG.info("[%s/%s] %s", i, total, nombre))
        if resultado.ocupado:
            LOG.info("Otra sesión está sincronizando; esta ejecución termina sin cambios.")
        return 1 if resultado.estados["error"] else 0
    except Exception as exc:
        # Nunca registrar excepciones de conexión, URLs ni credenciales.
        LOG.error("No se pudo completar la sincronización (%s). Revise la configuración, la conexión y el acceso a la fuente. Duración: %.1f s", type(exc).__name__, monotonic() - inicio)
        return 1
    finally:
        LOG.info("Resumen: %s · omitidos: %s · duración: %.1f s",
                 " · ".join(f"{k}: {v}" for k, v in resultado.estados.items()),
                 resultado.omitidos,
                 monotonic() - inicio)
        if fuente is not None:
            fuente.close()
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
