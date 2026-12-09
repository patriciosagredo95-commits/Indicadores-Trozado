#!/usr/bin/env python
"""Sincroniza RUN desde Drive. No requiere Streamlit ni lee st.secrets."""

import argparse
import json
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scanner_app.drive_sync import DEFAULT_FOLDER_ID, crear_servicio, sincronizar


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"), help="URL SQLAlchemy; alternativa: DATABASE_URL.")
    parser.add_argument("--service-account-json", default=os.getenv("GOOGLE_APPLICATION_CREDENTIALS"), help="Ruta al JSON; alternativa: GOOGLE_APPLICATION_CREDENTIALS.")
    parser.add_argument("--folder-id", default=os.getenv("DRIVE_FOLDER_ID", DEFAULT_FOLDER_ID))
    parser.add_argument("--crear-esquema", action="store_true", help="Aplica el esquema completo antes de sincronizar; útil para una base nueva.")
    args = parser.parse_args()
    if not args.database_url or not args.service_account_json:
        parser.error("Indique la URL de la base y la ruta al JSON por argumentos o variables de entorno.")
    engine = None
    service = None
    try:
        creds = json.loads(Path(args.service_account_json).read_text(encoding="utf-8"))
        service = crear_servicio(creds)
        engine = create_engine(args.database_url, pool_pre_ping=True)
        if args.crear_esquema:
            from scripts.seed_inicial import aplicar_schema

            aplicar_schema(engine)
        resultado = sincronizar(engine, service, args.folder_id,
                                progreso=lambda i, total, nombre: print(f"[{i}/{total}] {nombre}"))
        if resultado.ocupado:
            print("Otra sesión está sincronizando. Intente más tarde.")
            return 2
        print(" · ".join(f"{k}: {v}" for k, v in resultado.estados.items()))
        return 1 if resultado.estados["error"] else 0
    except Exception as exc:
        # No imprimir URLs, credenciales ni excepciones de conexión.
        print(f"No se pudo completar la sincronización ({type(exc).__name__}). Revise la configuración y los permisos.", file=sys.stderr)
        return 1
    finally:
        if service is not None:
            service.close()
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
