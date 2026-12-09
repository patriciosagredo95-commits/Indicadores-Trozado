"""Adaptador Streamlit; el motor de sincronización también funciona desde CLI."""

from datetime import datetime, timedelta, timezone

import streamlit as st

from scanner_app.db import get_conn
from scanner_app.drive_sync import DEFAULT_FOLDER_ID, crear_servicio, sincronizar
from scanner_app.repository import drive_repo


def configuracion_drive():
    try:
        if "gcp_service_account" not in st.secrets:
            return None
        creds = dict(st.secrets["gcp_service_account"])
        if not creds.get("private_key") or not creds.get("client_email"):
            return None
        folder = st.secrets.get("drive", {}).get("folder_id", DEFAULT_FOLDER_ID)
        return creds, folder
    except (FileNotFoundError, KeyError):
        return None


def motor():
    with get_conn().session as session:
        return session.get_bind()


def ejecutar_sync(*, automatico=False, reemplazo=None):
    config = configuracion_drive()
    if config is None:
        return
    barra = None
    service = None
    try:
        engine = motor()
        if automatico:
            with engine.connect() as conn:
                ultimo = drive_repo.estado(conn)
            if ultimo and ultimo["iniciado_en"] > datetime.now(timezone.utc) - timedelta(minutes=10):
                return
        barra = st.progress(0, text="Revisando archivos nuevos en Drive…")
        service = crear_servicio(config[0])
        resultado = sincronizar(
            engine, service, config[1], automatico=automatico, reemplazo=reemplazo,
            progreso=lambda i, total, nombre: barra.progress(i / total if total else 1.0, text=f"{i}/{total} · {nombre}"),
        )
        if resultado.ocupado:
            st.info("Otra sesión está sincronizando los archivos. Puede seguir consultando los indicadores.")
        elif not resultado.reciente:
            if resultado.estados["cargado"]:
                st.success(f"Se cargaron {resultado.estados['cargado']} archivos nuevos desde Drive.")
            elif not automatico:
                st.info("Revisión terminada. No se cargaron archivos nuevos.")
            if resultado.estados["conflicto"] or resultado.estados["error"]:
                st.warning("Hay archivos que requieren revisión. Consulte los detalles en Cargas.")
        return resultado
    except ValueError as exc:
        st.warning(str(exc))
    except Exception:
        st.warning("No se pudo sincronizar con Drive. Revise la conexión, las credenciales y el acceso de la cuenta de servicio a Trozado. Puede seguir consultando los datos cargados.")
    finally:
        # También refrescar si un fallo de conexión interrumpió una tanda
        # después de confirmar alguno de sus archivos.
        if barra is not None:
            st.cache_data.clear()
            barra.empty()
        if service is not None:
            service.close()
