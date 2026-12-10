from datetime import datetime, timedelta, timezone
from html import escape

import pandas as pd
import streamlit as st

from scanner_app.dashboard.ui import columnas, encabezado, tarjetas, seccion, pildora
from scanner_app.dashboard.filtros import selector_rango_fechas
from scanner_app.db import get_conn
from scanner_app.repository import drive_repo, runs_repo
from scanner_app.sync_ui import configuracion_drive, ejecutar_sync

encabezado("Integridad de datos y carga", "Estado de la carga automática de los archivos RUN de Trozado desde Google Drive.")

configurada = configuracion_drive() is not None
if not configurada:
    st.caption("La carga automática se ejecuta desde el PC de planta cada 15 minutos")

if configurada and st.button("Sincronizar ahora", icon=":material/sync:", type="primary"):
    ejecutar_sync()

try:
    with get_conn().session as conn:
        estado = drive_repo.estado(conn)
        archivos = drive_repo.archivos(conn)
        historial = runs_repo.list_runs(conn, limite=500)
except Exception:
    st.error("No se pudo consultar el historial de cargas. Revise la conexión a la base de datos.")
    st.stop()

if estado:
    from zoneinfo import ZoneInfo

    final = estado["finalizado_en"]
    fecha = final.astimezone(ZoneInfo("America/Santiago")).strftime("%d-%m-%Y %H:%M") if final else "en curso"
    st.caption(f"Última sincronización finalizada: {fecha} · Hora de Chile")
    if final is None or estado["iniciado_en"] > final:
        st.info("Hay una revisión en curso o interrumpida.")
    if estado["detalle"]:
        st.warning(estado["detalle"])
else:
    st.caption("Última sincronización: aún no se ha realizado.")

if not configurada:
    ultima = estado.get("finalizado_en") if estado else None
    if ultima is None:
        st.warning("Aún no se ha realizado una sincronización; verifique que el PC de planta esté encendido.")
    elif datetime.now(timezone.utc) - ultima > timedelta(hours=2):
        st.warning("La última sincronización tiene más de 2 horas; verifique que el PC de planta esté encendido.")

conflictos = [a for a in archivos if a["estado"] == "conflicto"]
errores = [a for a in archivos if a["estado"] == "error"]
tarjetas([
    dict(etiqueta="Archivos nuevos · última revisión", valor=str(estado["cargados"] if estado else 0),
         nota="Archivos incorporados por la última carga automática."),
    dict(etiqueta="Conflictos pendientes", valor=str(len(conflictos)), estado="warn" if conflictos else "good",
         nota="Requieren revisión de la versión del RUN." if conflictos else "Sin conflictos pendientes."),
    dict(etiqueta="Archivos con error", valor=str(len(errores)), estado="crit" if errores else "good",
         nota="Se reintentan en cada sincronización." if errores else "Sin errores pendientes."),
])
if not conflictos and not errores:
    pildora("Sin conflictos ni errores pendientes", "good")



@st.dialog("Confirmar reemplazo del RUN", dismissible=False)
def confirmar_reemplazo(archivo):
    st.warning(f"Se reemplazarán todos los datos de RUN_{archivo['run_numero']} con la versión de Drive. Esta acción cambia sus indicadores de producción.")
    st.write(archivo["nombre"])
    st.caption(archivo["ruta_carpeta"])
    aceptar, cancelar = st.columns(2)
    if aceptar.button("Confirmar reemplazo", type="primary"):
        resultado = ejecutar_sync(reemplazo=archivo)
        if resultado is not None and not resultado.ocupado:
            st.session_state.pop("cargas_reemplazo", None)
            st.rerun()
    if cancelar.button("Cancelar"):
        st.session_state.pop("cargas_reemplazo", None)
        st.rerun()


pendientes, registro = st.tabs(["Requieren revisión", "Archivos de Drive"])
with pendientes:
    if not conflictos and not errores:
        st.success("No hay conflictos ni errores pendientes.")
    for archivo in conflictos:
        with st.container(border=True):
            st.markdown(f"**{archivo['nombre']}**")
            st.caption(f"Carpeta: {archivo['ruta_carpeta']}")
            st.warning(archivo["detalle"])
            if not configurada:
                st.caption("Para reemplazar, use la app en el PC de planta")
            elif st.button("Reemplazar con la versión de Drive", key=f"reemplazar_{archivo['drive_file_id']}"):
                st.session_state["cargas_reemplazo"] = archivo
    if errores:
        with seccion("Archivos con error", "Corrija el archivo en Drive. Los archivos con error se reintentan en cada sincronización."):
            st.dataframe(pd.DataFrame(errores)[["nombre", "ruta_carpeta", "detalle", "procesado_en"]], column_config=columnas(archivos=True), hide_index=True, width="stretch", placeholder="—")
            for archivo in errores:
                with st.expander(f"Ver detalle: {archivo['nombre']}"):
                    st.html(f'<p class="detalle-carga">{escape(archivo.get("detalle") or "Sin detalle registrado.")}</p>')
with registro:
    if archivos:
        tabla_archivos = pd.DataFrame(archivos)
        tabla_archivos["estado"] = tabla_archivos["estado"].map({"cargado": "Cargado", "ya_cargado": "Ya cargado", "conflicto": "Conflicto", "error": "Error"})
        st.dataframe(tabla_archivos[["nombre", "ruta_carpeta", "estado", "run_numero", "detalle", "procesado_en"]], column_config=columnas(archivos=True), hide_index=True, width="stretch", placeholder="—")
    else:
        st.info("Los archivos aparecerán después de la primera sincronización.")

if configurada and st.session_state.get("cargas_reemplazo"):
    confirmar_reemplazo(st.session_state["cargas_reemplazo"])

st.html('<header class="sect"><h2>Historial de RUN</h2><p>Últimos 500 RUN cargados, incluidos los archivos históricos.</p></header>')
with st.container(key="filtros-cargas"):
    buscar_col, fechas_col, reset_col = st.columns([2, 2, 1], vertical_alignment="bottom")
    with buscar_col:
        buscar = st.text_input("Buscar en el historial", placeholder="N.º RUN o nombre de archivo", key="cargas_buscar")
    with fechas_col:
        filtrar_fechas = st.checkbox("Filtrar historial por fecha de producción", key="cargas_filtrar_fechas")
    def restablecer():
        for sufijo in ("buscar", "filtrar_fechas", "preset", "desde", "hasta"):
            st.session_state.pop(f"cargas_{sufijo}", None)
    with reset_col:
        st.button("Restablecer", on_click=restablecer)
    if filtrar_fechas:
        desde, hasta = selector_rango_fechas("cargas", {}, default="Últimos 30 días")
if not historial.empty:
    if buscar:
        historial = historial[historial["nombre_archivo"].str.contains(buscar, case=False, regex=False, na=False)
                              | historial["run_numero"].astype(str).str.contains(buscar, regex=False)]
    if filtrar_fechas:
        fechas = pd.to_datetime(historial["fecha"]).dt.date
        historial = historial[(fechas >= desde) & (fechas <= hasta)]
if historial.empty:
    st.info("No hay RUN para mostrar. Revise los filtros o la sincronización de Trozado.")
else:
    with seccion("RUN cargados", "Fecha de producción, archivo de origen y volumen nominal registrado."):
        st.dataframe(historial, column_config=columnas(), hide_index=True, width="stretch")
