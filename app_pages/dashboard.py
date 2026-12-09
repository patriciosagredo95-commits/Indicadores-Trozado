import streamlit as st

from scanner_app.dashboard import charts, kpis
from scanner_app.dashboard.filtros import filtros_produccion
from scanner_app.dashboard.ui import columnas, delta, encabezado, numero, periodo_anterior
from scanner_app.dashboard.rendimiento import serie_diaria_rendimiento
from scanner_app.db import sesion_lectura
from scanner_app.repository import facts_repo, master_repo, runs_repo

encabezado("Dashboard", "Producción, rendimiento y distribución de los RUN del período seleccionado.")

@st.cache_data(ttl="2m")
def _cargar_escuadrias() -> list[str]:
    with sesion_lectura() as s:
        return master_repo.get_escuadrias_distintas(s)


@st.cache_data(ttl="2m")
def cargar_datos(fecha_desde, fecha_hasta, escuadria, turno, incluir_rechazo):
    with sesion_lectura() as s:
        return facts_repo.load_production(
            s,
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
            escuadria=escuadria,
            turno=turno,
            incluir_rechazo=incluir_rechazo,
        )


fecha_desde, fecha_hasta, escuadria_sel, incluir_rechazo, turno_param, agrupacion = filtros_produccion(
    "dash", _cargar_escuadrias(), rechazo=True, turno=True, agrupacion=True
)
escuadria_param = None if escuadria_sel == "Todas" else escuadria_sel

df = cargar_datos(fecha_desde, fecha_hasta, escuadria_param, turno_param, incluir_rechazo)

if df.empty:
    st.info("No hay datos de producción para los filtros seleccionados.")
    st.stop()

resumen = kpis.calcular_kpis(df)

desde_anterior, hasta_anterior = periodo_anterior(fecha_desde, fecha_hasta)
previo = cargar_datos(desde_anterior, hasta_anterior, escuadria_param, turno_param, incluir_rechazo)
anterior = kpis.calcular_kpis(previo) if not previo.empty else None
st.caption(f"Período: {fecha_desde:%d-%m-%Y} al {fecha_hasta:%d-%m-%Y}. Variación respecto del período anterior de igual duración.")
col1, col2, col3 = st.columns(3)
col1.metric("Volumen nominal", f"{numero(resumen.volumen_nominal_m3, 2)} m³", delta(resumen.volumen_nominal_m3, anterior.volumen_nominal_m3 if anterior else None, "m³"), border=True)
col2.metric("Rendimiento nominal", f"{numero(resumen.rendimiento_pct)} %", delta(resumen.rendimiento_pct, anterior.rendimiento_pct if anterior else None, "pp"), border=True)
col3.metric("RUN procesados", numero(resumen.num_runs, 0), delta(resumen.num_runs, anterior.num_runs if anterior else None, "RUN"), border=True)

st.divider()

with st.container(border=True):
    st.subheader("Volumen Nominal en el tiempo")
    st.altair_chart(charts.presentar(charts.volumen_en_el_tiempo(df, agrupacion=agrupacion)), width="stretch")

with st.container(border=True):
    st.subheader("Metros Lineales consumidos en el tiempo")
    st.altair_chart(charts.presentar(charts.metros_lineales_en_el_tiempo(df, agrupacion=agrupacion)), width="stretch")

with st.container(border=True):
    st.subheader("Rendimiento en el tiempo")
    serie_rendimiento = serie_diaria_rendimiento(df)
    st.altair_chart(charts.presentar(charts.rendimiento_en_el_tiempo(serie_rendimiento)), width="stretch")

if "total_cortes" in df.columns:  # ausente si la base no corrió aún la migración de schema.sql
    with st.container(border=True):
        st.subheader("Cortes en el tiempo")
        st.caption("Total Cortes por RUN, agrupado según el período elegido en los filtros.")
        st.altair_chart(charts.presentar(charts.cortes_en_el_tiempo(df, agrupacion=agrupacion)), width="stretch")

col_izq2, col_der2 = st.columns(2)
with col_izq2:
    with st.container(border=True):
        st.subheader("Distribución")
        dimension = st.selectbox(
            "Agrupar por", ["asignacion", "tipo"], format_func=lambda x: {"asignacion": "Asignación", "tipo": "Tipo"}[x], key="dimension_distribucion"
        )
        st.altair_chart(charts.presentar(charts.distribucion_por_dimension(df, dimension)), width="stretch")
with col_der2:
    with st.container(border=True):
        st.subheader("Escuadrías con mayor volumen nominal")
        st.altair_chart(charts.presentar(charts.top_escuadrias(df)), width="stretch")

col_izq3, col_der3 = st.columns(2)
with col_izq3:
    with st.container(border=True):
        st.subheader("Distribución de asignación por escuadría")
        st.altair_chart(charts.presentar(charts.mix_asignacion_por_escuadria(df)), width="stretch")
with col_der3:
    with st.container(border=True):
        st.subheader("Producción y Rendimiento por Operador")
        ranking = kpis.ranking_operador(df)
        if ranking.empty:
            st.info("No hay operador registrado para los filtros seleccionados.")
        else:
            metrica_operador = st.segmented_control(
                "Métrica", ["volumen_nominal_m3", "rendimiento_pct"],
                format_func=lambda m: "Volumen Nominal [m³]" if m == "volumen_nominal_m3" else "Rendimiento [%]",
                default="volumen_nominal_m3", key="metrica_operador",
            )
            st.altair_chart(charts.presentar(charts.ranking_operador(ranking, metrica_operador or "volumen_nominal_m3")), width="stretch")

if df["destino_recuperacion"].notna().any():
    with st.container(border=True):
        st.subheader("Destino de la Recuperación")
        st.altair_chart(charts.presentar(charts.pareto_destino_recuperacion(df)), width="stretch")

st.divider()
st.subheader("RUNs recientes")
with sesion_lectura() as s:
    df_runs = runs_repo.list_runs(s, limite=20)
st.dataframe(df_runs, column_config=columnas(), width="stretch", hide_index=True)
