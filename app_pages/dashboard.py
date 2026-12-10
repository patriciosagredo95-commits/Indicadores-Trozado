import streamlit as st

from scanner_app.dashboard import charts, kpis
from scanner_app.dashboard.filtros import filtros_produccion, nota_seleccion, selector_agrupacion
from scanner_app.dashboard.ui import delta, encabezado, numero, periodo_anterior, tarjetas, grafico, seccion, foco_revision, tabla
from scanner_app.dashboard.rendimiento import serie_diaria_rendimiento
from scanner_app.db import sesion_lectura
from scanner_app.repository import facts_repo, master_repo

encabezado("Resultados del período", "Producción, rendimiento y distribución de los RUN del período seleccionado.")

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

nota_seleccion(df, "dash")
if df.empty:
    st.info("No hay datos de producción para los filtros seleccionados.")
    foco_revision(df, fecha_desde, fecha_hasta)
    st.stop()

resumen = kpis.calcular_kpis(df)
desde_anterior, hasta_anterior = periodo_anterior(fecha_desde, fecha_hasta)
previo = cargar_datos(desde_anterior, hasta_anterior, escuadria_param, turno_param, incluir_rechazo)
anterior = kpis.calcular_kpis(previo) if not previo.empty else None
historico = cargar_datos(None, None, escuadria_param, turno_param, incluir_rechazo)
meta = kpis.calcular_kpis(historico).rendimiento_pct if not historico.empty else None
cumple = meta is not None and resumen.rendimiento_pct >= meta
estado = "good" if cumple else "warn" if meta is not None else "neutral"
nota_meta = f"{'Cumple' if cumple else 'Bajo la meta'} · Referencia histórica {numero(meta)} %. " if meta is not None else ""

def variacion(campo, unidad):
    diferencia = delta(getattr(resumen, campo), getattr(anterior, campo) if anterior else None, unidad)
    return f"{diferencia} respecto del período anterior." if diferencia else "Sin período anterior para comparar."

tarjetas([
    dict(etiqueta="Volumen nominal", valor=numero(resumen.volumen_nominal_m3, 2), unidad="m³",
         nota=variacion("volumen_nominal_m3", "m³")),
    dict(etiqueta="Rendimiento nominal", valor=numero(resumen.rendimiento_pct), unidad="%", estado=estado,
         nota=nota_meta + variacion("rendimiento_pct", "pp")),
    dict(etiqueta="RUN procesados", valor=numero(resumen.num_runs, 0),
         nota=variacion("num_runs", "RUN")),
])
foco_revision(df, fecha_desde, fecha_hasta)
agrupacion = selector_agrupacion("dash")

grafico("Volumen nominal en el tiempo", "Volumen de producción por período; excluye siempre las corridas de rechazo.",
        charts.volumen_en_el_tiempo(df, agrupacion=agrupacion))
grafico("Metros lineales consumidos en el tiempo", "Largo consumido por período en los RUN de producción.",
        charts.metros_lineales_en_el_tiempo(df, agrupacion=agrupacion))
serie_rendimiento = serie_diaria_rendimiento(df)
grafico("Rendimiento en el tiempo", "Rendimiento nominal diario, calculado como promedio por RUN.",
        charts.rendimiento_en_el_tiempo(serie_rendimiento, meta))
if "total_cortes" in df.columns:
    grafico("Cortes en el tiempo", "Cortes por período, contando cada RUN una sola vez.",
            charts.cortes_en_el_tiempo(df, agrupacion=agrupacion))

izquierda, derecha = st.columns(2)
with izquierda:
    with seccion("Distribución", "Volumen nominal por asignación o tipo de producto."):
        dimension = st.selectbox("Distribuir por", ["asignacion", "tipo"],
            format_func=lambda x: {"asignacion": "Asignación", "tipo": "Tipo"}[x], key="dimension_distribucion")
        chart = charts.distribucion_por_dimension(df, dimension)
        st.altair_chart(charts.presentar(chart), width="stretch", theme=None)
        with st.expander("Ver detalle"):
            for datos in charts.datos_grafico(chart):
                tabla(datos)
with derecha:
    grafico("Escuadrías con mayor volumen nominal", "Las diez escuadrías de mayor volumen en la selección.",
            charts.top_escuadrias(df))
if df["destino_recuperacion"].notna().any():
    grafico("Destino de la recuperación", "Volumen nominal recuperado por destino, de mayor a menor.",
            charts.pareto_destino_recuperacion(df))
