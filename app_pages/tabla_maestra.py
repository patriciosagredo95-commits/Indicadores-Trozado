import pandas as pd
import streamlit as st

from scanner_app.db import get_conn, sesion_lectura
from scanner_app.repository import master_repo
from scanner_app.dashboard.ui import columnas, encabezado
from scanner_app.dashboard.filtros import selector_rango_fechas

encabezado("Tabla Maestra", "Productos y clasificación de la última carga que incluyó cada nombre.")
st.caption(
    "Clasificación por nombre de producto (Escuadría, Tipo, Asignación, etc.), calculada "
    "automáticamente a partir del contenido de cada RUN cargado. Refleja siempre la última "
    "carga que incluyó ese nombre. Una edición manual es temporal: se "
    "recalculará apenas se cargue un nuevo RUN que vuelva a incluir ese producto."
)

with sesion_lectura() as s:
    df = master_repo.get_all(s)

if df.empty:
    st.info("Aún no hay productos. Revise la sincronización de archivos RUN en Cargas.")
    st.stop()

with st.sidebar:
    st.divider()
    st.subheader("Filtros")
    busqueda = st.text_input("Buscar producto", placeholder="Nombre o parte del nombre")
    escuadria = st.selectbox("Escuadría", ["Todas", *sorted(df["escuadria"].dropna().unique())])
    filtrar_fechas = st.checkbox("Filtrar por fecha de referencia")
    if filtrar_fechas:
        desde, hasta = selector_rango_fechas("maestra", {}, default="Este mes")
if busqueda:
    df = df[df["nombre"].str.contains(busqueda, case=False, regex=False, na=False)]
if escuadria != "Todas":
    df = df[df["escuadria"] == escuadria]
if filtrar_fechas:
    fechas = pd.to_datetime(df["fecha_referencia"]).dt.date
    df = df[(fechas >= desde) & (fechas <= hasta)]
st.caption(f"{len(df)} productos en la selección.")

columnas_no_editables = ["nombre", "creado_en", "actualizado_en"]
editado = st.data_editor(
    df,
    key="editor_tabla_maestra",
    hide_index=True,
    num_rows="fixed",
    disabled=columnas_no_editables,
    width="stretch",
    column_config=columnas(),
)


def _fila_a_registro(fila: pd.Series) -> dict:
    registro = {}
    for campo, valor in fila.to_dict().items():
        if campo in ("creado_en", "actualizado_en"):
            continue
        if isinstance(valor, float) and pd.isna(valor):
            valor = None
        elif hasattr(valor, "item"):
            valor = valor.item()
        registro[campo] = valor
    return registro


if st.button("Guardar cambios", type="primary", icon=":material/save:"):
    try:
        with get_conn().session as s:
            for _, fila in editado.iterrows():
                master_repo.upsert(s, _fila_a_registro(fila))
            s.commit()
    except Exception:
        st.error("No se pudieron guardar los cambios. Revise la conexión y vuelva a intentarlo.")
        st.stop()
    st.cache_data.clear()
    st.success("Cambios guardados.")
    st.rerun()
