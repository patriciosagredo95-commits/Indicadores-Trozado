"""Presentación común de Glover, sin alterar cálculos de producción."""

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from sqlalchemy import text

from scanner_app.db import get_conn

ASSETS = Path(__file__).resolve().parents[2] / "assets"
ROJO = "#DD0000"


def numero(valor, decimales=1):
    if valor is None or pd.isna(valor):
        return "—"
    return f"{valor:,.{decimales}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def delta(actual, anterior, unidad="%"):
    if anterior is None:
        return None
    diferencia = actual - anterior
    return f"{'+' if diferencia > 0 else ''}{numero(diferencia)} {unidad}"


def periodo_anterior(desde, hasta):
    fin = desde - timedelta(days=1)
    return fin - (hasta - desde), fin


def encabezado(titulo, ayuda):
    st.caption("GLOVER · OPERACIONES / TROZADO")
    st.title(titulo)
    st.caption(ayuda)


@st.cache_data(ttl=120)
def ultima_produccion():
    with get_conn().session as conn:
        return conn.execute(text("SELECT max(fecha) FROM runs WHERE NOT es_rechazo")).scalar()


def marca():
    st.logo(str(ASSETS / "glover_logo.png"), size="large", icon_image=str(ASSETS / "glover_logo.png"))
    with st.sidebar:
        st.caption("INDICADORES DE TROZADO")
        try:
            ultima = ultima_produccion()
            if ultima is None:
                st.info("Aún no hay RUN de producción.")
            else:
                hoy = datetime.now(ZoneInfo("America/Santiago")).date()
                mensaje = f"Datos al {ultima:%d-%m-%Y}"
                if (hoy - ultima).days > 2:
                    st.warning(mensaje, icon=":material/schedule:")
                else:
                    st.success(mensaje, icon=":material/check_circle:")
        except Exception:
            st.caption("No se pudo consultar la fecha de los datos.")


def columnas():
    textos = {
        "nombre": "Producto", "nombre_archivo": "Archivo", "escuadria": "Escuadría",
        "escuadria_archivo": "Escuadría del archivo", "tipo": "Tipo", "asignacion": "Asignación",
        "calidad": "Calidad", "destino_recuperacion": "Destino de recuperación", "operador": "Operador",
        "detalle": "Detalle", "ruta_carpeta": "Carpeta", "estado": "Estado",
        "fuente": "Origen", "drive_file_id": "ID de Drive", "md5": "Huella MD5",
    }
    config = {k: st.column_config.TextColumn(v) for k, v in textos.items()}
    enteros = {"id": "ID", "run_id": "ID del RUN", "run_numero": "N.º RUN", "turno": "Turno",
               "cantidad_total_pcs": "Piezas totales", "cantidad_pcs": "Piezas", "total_cortes": "Cortes",
               "filas_activas": "Filas incluidas", "filas_excluidas": "Filas excluidas", "productos_nuevos": "Productos nuevos"}
    config.update({k: st.column_config.NumberColumn(v, format="localized", step=1) for k, v in enteros.items()})
    medidas = {"espesor_mm": "Espesor (mm)", "ancho_mm": "Ancho (mm)", "largo_total_m": "Largo total (m)",
               "largo_m": "Largo (m)", "volumen_total_m3": "Volumen total (m³)",
               "volumen_nominal_total_m3": "Volumen nominal (m³)", "volumen_nominal_m3": "Volumen nominal (m³)"}
    config.update({k: st.column_config.NumberColumn(v, format="localized") for k, v in medidas.items()})
    config.update({k: st.column_config.DateColumn(v, format="DD-MM-YYYY") for k, v in {"fecha": "Fecha de producción", "fecha_referencia": "Fecha de referencia"}.items()})
    config.update({k: st.column_config.DatetimeColumn(v, format="DD-MM-YYYY HH:mm") for k, v in {
        "creado_en": "Cargado el", "actualizado_en": "Actualizado el", "procesado_en": "Revisado el",
        "modified_time": "Modificado en Drive", "hora_comienzo": "Inicio", "hora_fin": "Término"}.items()})
    config["es_rechazo"] = st.column_config.CheckboxColumn("¿Rechazo?")
    return config
