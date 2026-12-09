import streamlit as st

from scanner_app.dashboard import charts
from scanner_app.dashboard.filtros import filtros_produccion
from scanner_app.dashboard.ui import delta, encabezado, numero, periodo_anterior
from scanner_app.dashboard.rendimiento import (
    indice_rendimiento_por_escuadria,
    promedio_por_lote,
    serie_periodo_rendimiento,
)
from scanner_app.db import sesion_lectura
from scanner_app.repository import facts_repo, master_repo

encabezado("Índice de Rendimiento", "Compare el rendimiento del período con la referencia histórica de cada escuadría.")
st.caption(
    "Rendimiento real = rendimiento nominal (promedio por RUN) del período y la escuadría filtrados. "
    "Rendimiento meta = rendimiento nominal promedio histórico de la escuadría seleccionada, "
    "considerando todos los datos disponibles en la base de datos (no depende del filtro de fechas)."
)

@st.cache_data(ttl="2m")
def _cargar_escuadrias() -> list[str]:
    with sesion_lectura() as s:
        return master_repo.get_escuadrias_distintas(s)


@st.cache_data(ttl="2m")
def cargar_datos(fecha_desde, fecha_hasta, escuadria, incluir_rechazo):
    with sesion_lectura() as s:
        return facts_repo.load_production(
            s, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta, escuadria=escuadria, incluir_rechazo=incluir_rechazo
        )


fecha_desde, fecha_hasta, escuadria_sel, incluir_rechazo, turno_param, agrupacion = filtros_produccion(
    "ir", _cargar_escuadrias(), agrupacion=True
)
escuadria_param = None if escuadria_sel == "Todas" else escuadria_sel

df_periodo = cargar_datos(fecha_desde, fecha_hasta, escuadria_param, incluir_rechazo)
df_historico = cargar_datos(None, None, escuadria_param, incluir_rechazo)

if df_periodo.empty:
    st.info("No hay datos de producción para los filtros seleccionados.")
    st.stop()

rendimiento_meta = promedio_por_lote(df_historico)
serie_real = serie_periodo_rendimiento(df_periodo, agrupacion)

st.caption(f"Período: {fecha_desde:%d-%m-%Y} a {fecha_hasta:%d-%m-%Y}  |  Escuadría: {escuadria_sel}")

col1, col2 = st.columns(2)
desde_anterior, hasta_anterior = periodo_anterior(fecha_desde, fecha_hasta)
previo = cargar_datos(desde_anterior, hasta_anterior, escuadria_param, incluir_rechazo)
col1.metric("Rendimiento real", f"{numero(promedio_por_lote(df_periodo))} %", delta(promedio_por_lote(df_periodo), promedio_por_lote(previo) if not previo.empty else None, "pp"), border=True, help="Promedio por RUN del período. La variación se expresa en puntos porcentuales respecto de un período anterior de igual duración.")
col2.metric(
    "Rendimiento Meta", f"{numero(rendimiento_meta)} %", border=True,
    help="Promedio por RUN de la escuadría seleccionada, con todos los datos históricos disponibles.",
)

with st.container(border=True):
    st.subheader("Rendimiento Real vs Meta en el tiempo")
    st.altair_chart(charts.presentar(charts.rendimiento_real_vs_meta(serie_real, rendimiento_meta, agrupacion)), width="stretch")

with st.container(border=True):
    st.subheader("Índice de rendimiento por escuadría")
    df_todas_escuadrias = cargar_datos(fecha_desde, fecha_hasta, None, incluir_rechazo)
    tabla_escuadrias = indice_rendimiento_por_escuadria(df_todas_escuadrias).rename(
        columns={"escuadria": "Escuadría", "indice_rendimiento": "Índice de Rendimiento"}
    )
    st.dataframe(
        tabla_escuadrias,
        column_config={
            "Índice de Rendimiento": st.column_config.NumberColumn(format="%.1f%%"),
        },
        hide_index=True,
        width="stretch",
    )
