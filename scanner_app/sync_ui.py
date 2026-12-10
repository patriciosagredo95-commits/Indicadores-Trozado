"""Adaptador Streamlit; el motor de sincronización también funciona desde CLI."""

import ast
from datetime import datetime, timedelta, timezone
import re

import streamlit as st

from scanner_app.db import get_conn
from scanner_app.drive_sync import DEFAULT_FOLDER_ID, FuenteCarpetaLocal, FuenteDriveAPI, sincronizar
from scanner_app.repository import drive_repo


def describir_problema(detalle: str | None) -> str:
    """Presenta los detalles persistidos sin exponer errores de bibliotecas en inglés."""
    if not detalle or not detalle.strip():
        return "Sin detalle registrado."
    detalle = detalle.strip()
    clase, separador, mensaje = detalle.partition(":")
    if not separador or not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", clase):
        return detalle
    clase = clase.rsplit(".", 1)[-1]
    if clase == "ValueError":
        mensaje = mensaje.strip()
        # El parser lista también todas las columnas encontradas; basta con las que faltan.
        faltan = re.match(r"La tabla '([^']+)' no tiene todas las columnas necesarias\.\s*Faltan: (\[.*?\])\.", mensaje)
        if faltan:
            try:
                nombres = ", ".join(map(str, ast.literal_eval(faltan.group(2))))
            except (ValueError, SyntaxError):
                nombres = faltan.group(2).strip("[]")
            return f"Faltan columnas en la tabla '{faltan.group(1)}': {nombres}."
        # El motor conserva este nombre anterior en un aviso de reemplazo.
        return mensaje.replace("página Cargas", "página Datos y cargas") or "Sin detalle registrado."
    if clase in {"BadZipFile", "InvalidFileException"}:
        return "El archivo está dañado o no es un Excel válido (.xlsx)."
    if clase == "PermissionError":
        return "No se pudo abrir el archivo: está en uso o sin permisos."
    if clase == "FileNotFoundError":
        return "El archivo ya no está en la carpeta."
    return "No se pudo leer el archivo."


def configuracion_drive():
    try:
        drive = st.secrets.get("drive", {})
        if drive.get("carpeta_local"):
            try:
                return FuenteCarpetaLocal(drive["carpeta_local"], incluir=drive.get("incluir"))
            except ValueError:
                pass
        if "gcp_service_account" not in st.secrets:
            return None
        creds = dict(st.secrets["gcp_service_account"])
        if not creds.get("private_key") or not creds.get("client_email"):
            return None
        return FuenteDriveAPI(folder_id=drive.get("folder_id", DEFAULT_FOLDER_ID), credenciales=creds)
    except (FileNotFoundError, KeyError):
        return None


def motor():
    with get_conn().session as session:
        return session.get_bind()


def ejecutar_sync(*, automatico=False, reemplazo=None):
    barra = None
    fuente = None
    try:
        fuente = configuracion_drive()
        if fuente is None:
            return
        engine = motor()
        if automatico:
            with engine.connect() as conn:
                ultimo = drive_repo.estado(conn)
            if ultimo and ultimo["iniciado_en"] > datetime.now(timezone.utc) - timedelta(minutes=10):
                return
        barra = st.progress(0, text="Revisando archivos nuevos en Drive…")
        resultado = sincronizar(
            engine, fuente, automatico=automatico, reemplazo=reemplazo,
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
                st.warning("Hay archivos que requieren revisión. Consulte los detalles en Datos y cargas.")
        return resultado
    except ValueError as exc:
        st.warning(describir_problema(f"ValueError: {exc}"))
    except Exception:
        st.warning("No se pudo sincronizar con Drive. Revise la conexión y el acceso a la fuente de archivos en el PC de planta. Puede seguir consultando los datos cargados.")
    finally:
        # También refrescar si un fallo de conexión interrumpió una tanda
        # después de confirmar alguno de sus archivos.
        if barra is not None:
            st.cache_data.clear()
            barra.empty()
        if fuente is not None:
            fuente.close()
