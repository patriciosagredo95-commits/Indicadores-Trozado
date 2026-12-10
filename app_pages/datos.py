from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from scanner_app.dashboard.ui import columnas, encabezado, pildora, redondear, seccion, tabla
from scanner_app.db import get_conn
from scanner_app.repository import drive_repo, master_repo, runs_repo
from scanner_app.sync_ui import configuracion_drive, describir_problema, ejecutar_sync


# El tipo de prefijo BL se llama «Block» en pantalla, pero en la base sigue el
# código BLANK, que usan la clasificación automática y los cálculos.
_TIPO_EN_PANTALLA = {"BLANK": "BLOCK"}
_TIPO_EN_BASE = {"BLOCK": "BLANK"}


def _fila_a_registro(fila: pd.Series) -> dict:
    registro = {}
    for campo, valor in fila.to_dict().items():
        if campo in ("creado_en", "actualizado_en"):
            continue
        if pd.isna(valor):
            valor = None
        elif hasattr(valor, "item"):
            valor = valor.item()
        if campo == "tipo" and isinstance(valor, str):
            valor = _TIPO_EN_BASE.get(valor.strip().upper(), valor)
        registro[campo] = valor
    return registro


def mostrar_maestra(df):
    st.caption(
        "Se completa sola con cada RUN cargado. Una edición manual se mantiene "
        "hasta que un nuevo RUN vuelva a incluir el producto."
    )
    if df.empty:
        st.info("Aún no hay productos. Aparecerán cuando se cargue el primer RUN.")
        return

    with st.container(key="filtros-maestra"):
        buscar_col, esc_col = st.columns([2, 1.4], vertical_alignment="bottom")
        with buscar_col:
            busqueda = st.text_input("Buscar producto", placeholder="Nombre o parte del nombre", key="maestra_buscar")
        with esc_col:
            escuadria = st.selectbox("Escuadría", ["Todas", *sorted(df["escuadria"].dropna().unique())], key="maestra_escuadria")
    if busqueda:
        df = df[df["nombre"].str.contains(busqueda, case=False, regex=False, na=False)]
    if escuadria != "Todas":
        df = df[df["escuadria"] == escuadria]
    st.caption(f"{len(df)} productos")

    # Solo se retiran las fechas de auditoría, que upsert no recibe. Todos los
    # campos del producto viajan al editor y vuelven por nombre al guardar.
    editable = df.drop(columns=["creado_en", "actualizado_en"], errors="ignore")
    if "tipo" in editable:
        editable["tipo"] = editable["tipo"].replace(_TIPO_EN_PANTALLA)
    editado = st.data_editor(
        editable, key="editor_tabla_maestra", hide_index=True, num_rows="fixed",
        disabled=["nombre"], width="stretch", column_config=columnas(), placeholder="—",
    )
    if st.button("Guardar cambios", type="primary", icon=":material/save:"):
        try:
            with get_conn().session as conn:
                for _, fila in editado.iterrows():
                    master_repo.upsert(conn, _fila_a_registro(fila))
                conn.commit()
        except Exception:
            st.error("No se pudieron guardar los cambios. Revise la conexión y vuelva a intentarlo.")
            return
        st.cache_data.clear()
        st.success("Cambios guardados.")
        st.rerun()


@st.dialog("Confirmar reemplazo del RUN", dismissible=False)
def confirmar_reemplazo(archivo):
    st.warning(f"Se reemplazarán todos los datos de RUN_{archivo['run_numero']} con la versión de Drive. Esta acción cambia sus indicadores de producción.")
    st.write(archivo["nombre"])
    st.caption(archivo["ruta_carpeta"])
    aceptar, cancelar = st.columns(2)
    if aceptar.button("Confirmar reemplazo", type="primary"):
        resultado = ejecutar_sync(reemplazo=archivo)
        if resultado is not None and not resultado.ocupado:
            st.session_state.pop("datos_reemplazo", None)
            st.rerun()
    if cancelar.button("Cancelar"):
        st.session_state.pop("datos_reemplazo", None)
        st.rerun()


encabezado("Datos y cargas", "Carga automática de los RUN desde Google Drive y clasificación de productos.")

configurada = configuracion_drive() is not None
if configurada and st.button("Sincronizar ahora", icon=":material/sync:", type="primary"):
    ejecutar_sync()

try:
    with get_conn().session as conn:
        estado = drive_repo.estado(conn)
        archivos = drive_repo.archivos(conn)
        historial = runs_repo.list_runs(conn, limite=500)
        maestra = master_repo.get_all(conn)
except Exception:
    st.error("No se pudo consultar la información de datos y cargas. Revise la conexión a la base de datos.")
    st.stop()

ultima = estado.get("finalizado_en") if estado else None
if ultima is None:
    pildora("Aún no se ha realizado una sincronización; verifique que el PC de planta esté encendido.", "warn")
elif datetime.now(timezone.utc) - ultima > timedelta(hours=2):
    pildora("La última sincronización tiene más de 2 horas; verifique que el PC de planta esté encendido.", "warn")
else:
    fecha = ultima.astimezone(ZoneInfo("America/Santiago")).strftime("%d-%m-%Y %H:%M")
    pildora(f"Carga al día · última sincronización {fecha} (hora de Chile)", "good")
if estado:
    if ultima is None or estado["iniciado_en"] > ultima:
        st.info("Hay una revisión en curso o interrumpida.")
    if estado.get("detalle"):
        st.warning(describir_problema(estado["detalle"]))

conflictos = [a for a in archivos if a["estado"] == "conflicto"]
errores = [a for a in archivos if a["estado"] == "error"]
if conflictos or errores:
    with seccion("Archivos que requieren revisión"):
        resumen = []
        if conflictos:
            resumen.append(f"{len(conflictos)} {'conflicto' if len(conflictos) == 1 else 'conflictos'}")
        if errores:
            resumen.append(f"{len(errores)} {'archivo con error' if len(errores) == 1 else 'archivos con error'}")
        st.caption(" · ".join(resumen))
        tabla(pd.DataFrame([
            {"Archivo": a["nombre"], "Carpeta": a["ruta_carpeta"],
             "Problema": describir_problema(a.get("detalle"))}
            for a in [*conflictos, *errores]
        ]), ajustar_texto=True)
        if errores:
            st.caption("Corrija el archivo en Drive; se reintenta en cada sincronización.")
        if conflictos and not configurada:
            st.caption("Los conflictos se resuelven desde la app en el PC de planta.")
        if configurada:
            for archivo in conflictos:
                st.caption(f"{archivo['nombre']} · {archivo['ruta_carpeta']}")
                if st.button("Reemplazar con la versión de Drive", key=f"reemplazar_{archivo['drive_file_id']}"):
                    st.session_state["datos_reemplazo"] = archivo
else:
    pildora("Sin archivos pendientes de revisión", "good")

if configurada and st.session_state.get("datos_reemplazo"):
    confirmar_reemplazo(st.session_state["datos_reemplazo"])

productos, runs = st.tabs(["Tabla maestra", "Historial de RUN"])
with productos:
    mostrar_maestra(maestra)
with runs:
    buscar = st.text_input("Buscar RUN", placeholder="N.º de RUN o nombre de archivo", key="datos_buscar_run")
    if buscar and not historial.empty:
        historial = historial[
            historial["nombre_archivo"].str.contains(buscar, case=False, regex=False, na=False)
            | historial["run_numero"].astype(str).str.contains(buscar, regex=False, na=False)
        ]
    if historial.empty:
        st.info("No hay RUN para mostrar. Revise la búsqueda o la sincronización de Trozado.")
    else:
        vista = historial[["run_numero", "nombre_archivo", "fecha", "turno", "volumen_nominal_total_m3", "creado_en"]].copy()
        vista["volumen_nominal_total_m3"] = vista["volumen_nominal_total_m3"].map(
            lambda v: int(redondear(v)) if pd.notna(v) else None).astype("Int64")
        # La base guarda la hora de carga en UTC; se muestra en hora de Chile.
        vista["creado_en"] = pd.to_datetime(vista["creado_en"], utc=True).dt.tz_convert("America/Santiago")
        vista["turno"] = vista["turno"].map({1: "Día", 2: "Noche", 3: "Tarde"}).fillna("—")
        configuracion = columnas()
        configuracion["turno"] = st.column_config.TextColumn("Turno")
        st.dataframe(vista, column_config=configuracion, hide_index=True, width="stretch")
