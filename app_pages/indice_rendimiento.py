import pandas as pd
import streamlit as st

from scanner_app.dashboard import charts
from scanner_app.dashboard.filtros import filtros_produccion, nota_seleccion, selector_agrupacion
from scanner_app.dashboard.ui import (delta, encabezado, numero, periodo_anterior, tarjetas, grafico, seccion,
                                      tabla_en_columnas, estado_referencia)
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
def cargar_datos(fecha_desde, fecha_hasta, escuadria, incluir_rechazo, turno=None):
    with sesion_lectura() as s:
        return facts_repo.load_production(
            s, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta, escuadria=escuadria, incluir_rechazo=incluir_rechazo, turno=turno
        )


fecha_desde, fecha_hasta, escuadria_sel, incluir_rechazo, turno_param, agrupacion = filtros_produccion(
    "ir", _cargar_escuadrias(), agrupacion=True
)
escuadria_param = None if escuadria_sel == "Todas" else escuadria_sel

df_periodo = cargar_datos(fecha_desde, fecha_hasta, escuadria_param, incluir_rechazo, turno_param)
df_historico = cargar_datos(None, None, escuadria_param, incluir_rechazo, turno_param)

nota_seleccion(df_periodo, "ir")
if df_periodo.empty:
    st.info("No hay datos de producción para los filtros seleccionados.")
    st.stop()

rendimiento_meta = promedio_por_lote(df_historico)

desde_anterior, hasta_anterior = periodo_anterior(fecha_desde, fecha_hasta)
previo = cargar_datos(desde_anterior, hasta_anterior, escuadria_param, incluir_rechazo, turno_param)
real = promedio_por_lote(df_periodo)
cumple = real >= rendimiento_meta
variacion = delta(real, promedio_por_lote(previo) if not previo.empty else None, "pp")
tarjetas([
    dict(etiqueta="Rendimiento real", valor=numero(real), unidad="%", estado="good" if cumple else "warn",
         nota=f"{'Cumple' if cumple else 'Bajo la meta'}. " + (f"{variacion} respecto del período anterior." if variacion else "Sin comparación anterior.")),
    dict(etiqueta="Rendimiento meta", valor=numero(rendimiento_meta), unidad="%",
         nota="Promedio histórico de los RUN de la escuadría seleccionada."),
])
estado_referencia(real, rendimiento_meta)
agrupacion = selector_agrupacion("ir")
serie_real = serie_periodo_rendimiento(df_periodo, agrupacion)
grafico("Rendimiento real y meta en el tiempo", "Verde: cumple. Rojo suave: bajo la meta. La línea punteada muestra la referencia histórica.",
        charts.rendimiento_real_vs_meta(serie_real, rendimiento_meta, agrupacion))
with seccion("Índice de rendimiento por escuadría", "Promedio por RUN de cada escuadría en el período y turno seleccionados."):
    df_todas_escuadrias = cargar_datos(fecha_desde, fecha_hasta, None, incluir_rechazo, turno_param)
    indice = indice_rendimiento_por_escuadria(df_todas_escuadrias)
    tabla_en_columnas(pd.DataFrame({
        "Escuadría": indice["escuadria"],
        "Índice de rendimiento": indice["indice_rendimiento"].map(lambda v: f"{numero(v, 1)} %"),
    }))
