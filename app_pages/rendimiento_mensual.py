import streamlit as st

from scanner_app.dashboard import charts
from scanner_app.dashboard.filtros import filtros_produccion
from scanner_app.dashboard.ui import delta, encabezado, numero, periodo_anterior
from scanner_app.dashboard.rendimiento import (
    calcular_rendimiento_mensual,
    serie_diaria_por_asignacion,
    serie_diaria_rendimiento,
)
from scanner_app.db import sesion_lectura
from scanner_app.repository import facts_repo, master_repo

encabezado("Rendimiento Mensual", "Rendimiento nominal: promedio por RUN. Los turnos y asignaciones mantienen la metodología del reporte histórico.")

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
    "rm", _cargar_escuadrias()
)
escuadria_param = None if escuadria_sel == "Todas" else escuadria_sel

df = cargar_datos(fecha_desde, fecha_hasta, escuadria_param, incluir_rechazo)

if df.empty:
    st.info("No hay datos de producción para los filtros seleccionados.")
    st.stop()

st.caption(f"Período: {fecha_desde:%d-%m-%Y} a {fecha_hasta:%d-%m-%Y}")

r = calcular_rendimiento_mensual(df)
desde_anterior, hasta_anterior = periodo_anterior(fecha_desde, fecha_hasta)
previo = cargar_datos(desde_anterior, hasta_anterior, escuadria_param, incluir_rechazo)
anterior = calcular_rendimiento_mensual(previo) if not previo.empty else None
st.caption("Variaciones en puntos porcentuales respecto de un período anterior de igual duración.")

st.metric("Rendimiento Total", f"{numero(r.total)} %", delta(r.total, anterior.total if anterior else None, "pp"), border=True)

col1, col2, col3, col4, col5 = st.columns(5)
col1.metric("Turno día", f"{numero(r.turno_1)} %", delta(r.turno_1, anterior.turno_1 if anterior else None, "pp"), border=True)
col2.metric("Turno noche", f"{numero(r.turno_2)} %", delta(r.turno_2, anterior.turno_2 if anterior else None, "pp"), border=True)
col3.metric("Turno tarde", f"{numero(r.turno_3)} %", delta(r.turno_3, anterior.turno_3 if anterior else None, "pp"), border=True)
col4.metric("Rendimiento a Blank", f"{numero(r.blank)} %", delta(r.blank, anterior.blank if anterior else None, "pp"), border=True)
col5.metric("Rendimiento a CTK", f"{numero(r.ctk)} %", delta(r.ctk, anterior.ctk if anterior else None, "pp"), border=True)

st.divider()

col_izq, col_der = st.columns([3, 1])
with col_izq:
    st.subheader("Rendimiento diario")
    serie = serie_diaria_rendimiento(df)
    st.altair_chart(charts.presentar(charts.rendimiento_diario(serie)), width="stretch")
with col_der:
    st.subheader("Por Asignación")
    st.metric("Producto Principal", f"{numero(r.producto_principal)} %", delta(r.producto_principal, anterior.producto_principal if anterior else None, "pp"), border=True, help="Promedio por RUN del período")
    st.metric("Co-Producto Principal", f"{numero(r.co_producto_principal)} %", delta(r.co_producto_principal, anterior.co_producto_principal if anterior else None, "pp"), border=True, help="Promedio por RUN del período")
    st.metric("Co-Producto Secundario", f"{numero(r.co_producto_secundario)} %", delta(r.co_producto_secundario, anterior.co_producto_secundario if anterior else None, "pp"), border=True, help="Promedio por RUN del período")
    st.metric("Recuperación", f"{numero(r.recuperacion)} %", delta(r.recuperacion, anterior.recuperacion if anterior else None, "pp"), border=True, help="Promedio por RUN del período")

st.divider()

with st.container(border=True):
    st.subheader("Comportamiento por Asignación en el tiempo")
    st.caption("Producto Principal / Co-Producto Principal / Co-Producto Secundario / Recuperación, día a día.")
    serie_asignacion = serie_diaria_por_asignacion(df)
    st.altair_chart(charts.presentar(charts.rendimiento_por_asignacion_diario(serie_asignacion)), width="stretch")
