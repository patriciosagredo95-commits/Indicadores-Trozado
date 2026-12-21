import pandas as pd
import streamlit as st

from scanner_app.dashboard import charts, kpis
from scanner_app.dashboard.filtros import filtros_produccion, nota_seleccion
from scanner_app.dashboard.rendimiento import (
    calcular_rendimiento_mensual, indice_rendimiento_por_escuadria,
    producto_y_recuperacion, promedio_por_lote, serie_diaria_por_asignacion, resumen_diario,
)
from scanner_app.dashboard.ui import (
    delta, encabezado, grafico, numero,
    periodo_anterior, redondear, seccion, tabla_escuadrias, tarjetas,
)
from scanner_app.db import sesion_lectura
from scanner_app.repository import facts_repo, master_repo

encabezado("Resultados del período", "Rendimiento nominal (promedio por RUN), producción y escuadrías del período seleccionado.")


@st.cache_data(ttl="2m", show_spinner="Cargando escuadrías…")
def _cargar_escuadrias() -> list[str]:
    with sesion_lectura() as s:
        return master_repo.get_escuadrias_distintas(s)


@st.cache_data(ttl="2m", show_spinner="Cargando los RUN…")
def cargar_datos(fecha_desde, fecha_hasta, escuadria, turno, incluir_rechazo):
    with sesion_lectura() as s:
        return facts_repo.load_production(
            s, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta,
            escuadria=escuadria, turno=turno, incluir_rechazo=incluir_rechazo,
        )


fecha_desde, fecha_hasta, escuadria_sel, incluir_rechazo, turno_param, _ = filtros_produccion(
    "dash", _cargar_escuadrias(), rechazo=False, turno=True
)
escuadria_param = None if escuadria_sel == "Todas" else escuadria_sel
df = cargar_datos(fecha_desde, fecha_hasta, escuadria_param, turno_param, incluir_rechazo)
nota_seleccion(df, "dash")
if df.empty:
    st.info("No hay datos de producción para los filtros seleccionados.")
    st.stop()

resumen = kpis.calcular_kpis(df)
r = calcular_rendimiento_mensual(df)
desde_anterior, hasta_anterior = periodo_anterior(fecha_desde, fecha_hasta)
previo = cargar_datos(desde_anterior, hasta_anterior, escuadria_param, turno_param, incluir_rechazo)
anterior = calcular_rendimiento_mensual(previo) if not previo.empty else None
historico = cargar_datos(None, None, escuadria_param, turno_param, incluir_rechazo)
meta = promedio_por_lote(historico) if not historico.empty else None
cumple = meta is not None and redondear(r.total) >= redondear(meta)
estado = "good" if cumple else "warn" if meta is not None else "neutral"


def variacion(actual, anterior, unidad):
    cambio = delta(actual, anterior, unidad)
    return f"{cambio} respecto del período anterior." if cambio else "Sin período anterior para comparar."


def indicador(etiqueta, campo):
    tipo = {"blank": "BLANK", "ctk": "CTK"}[campo]
    seleccion = df[df["tipo"] == tipo]
    if seleccion.empty or not seleccion["run_id"].notna().any():
        return dict(etiqueta=etiqueta, valor="Sin RUN", nota="No hay RUN para este indicador en la selección.")
    if not seleccion["volumen_nominal_m3"].notna().any():
        return dict(etiqueta=etiqueta, valor="Sin datos", nota="Los RUN seleccionados no tienen valores para este indicador.")
    seleccion_previa = previo[previo["tipo"] == tipo] if anterior else previo
    valor_previo = getattr(anterior, campo) if anterior and seleccion_previa["volumen_nominal_m3"].notna().any() else None
    cambio = delta(getattr(r, campo), valor_previo, "pp")
    return dict(etiqueta=etiqueta, valor=numero(getattr(r, campo)), unidad="%",
                nota=f"{cambio} respecto del período anterior." if cambio else "Promedio del período seleccionado.")


nota_meta = (
    f"{'Cumple la meta' if cumple else 'Bajo la meta'} · promedio histórico {numero(meta)} %. "
    + variacion(r.total, anterior.total if anterior else None, "pp")
    if meta is not None else "Sin promedio histórico para comparar."
)
tarjetas([
    dict(etiqueta="Rendimiento total", valor=numero(r.total), unidad="%", estado=estado, nota=nota_meta),
    dict(etiqueta="Volumen", valor=numero(resumen.volumen_nominal_m3), unidad="m³",
         nota=f"{numero(resumen.num_runs, 0)} RUN · " + variacion(
             resumen.volumen_nominal_m3, float(previo["volumen_nominal_m3"].sum()) if anterior else None, "m³")),
    indicador("Rendimiento a Block", "blank"),
    indicador("Rendimiento a CTK", "ctk"),
])

# Los días presentes, incluso los de solo rechazo, comparten banda en todas las filas.
diario = resumen_diario(df, meta)
dominio_fechas = pd.to_datetime(diario["fecha"]).dt.strftime("%Y-%m-%d").tolist()

grafico("Rendimiento y mezcla por día",
        "Rendimiento total de cada día (promedio por RUN) frente a la meta (promedio histórico, línea punteada); "
        "en rojo, los días bajo la meta. Debajo, qué parte del volumen de cada día fue CTK, Block o Recuperación.",
        [charts.rendimiento_diario(diario, meta, rotulo="Meta", dominio_fechas=dominio_fechas),
         charts.mezcla_diaria(diario, dominio_fechas=dominio_fechas)],
        datos=diario[["fecha", "rendimiento_total", "diferencia_meta", "ctk", "block", "recuperacion",
                      "volumen_nominal_m3", "num_runs"]])

campos_produccion = [c for c in ("volumen_nominal_m3", "total_cortes", "largo_m") if c in diario]
grafico("Producción por día",
        "Volumen, cortes y metros lineales consumidos de cada día. Volumen y metros excluyen siempre las corridas de rechazo. "
        "Línea punteada: promedio diario del período.",
        [charts.produccion_diaria(diario, campo, dominio_fechas=dominio_fechas,
                                 mostrar_fechas=i == len(campos_produccion) - 1)
         for i, campo in enumerate(campos_produccion)],
        datos=diario[["fecha", *campos_produccion, "num_runs"]])

grafico("Comportamiento por asignación en el tiempo",
        "Rendimiento por asignación, día a día, con la metodología del reporte histórico. "
        "Clic en una curva o en la leyenda para destacarla; Mayús + clic para sumar otra; doble clic para ver todas.",
        charts.rendimiento_por_asignacion_diario(serie_diaria_por_asignacion(df), dominio_fechas=dominio_fechas))
if "destino_recuperacion" in df and df["destino_recuperacion"].notna().any():
    grafico("Destino de la recuperación", "Volumen recuperado por destino, de mayor a menor.",
            charts.pareto_destino_recuperacion(df))


def causa(escuadria):
    """Cómo cambiaron el producto y la recuperación respecto del promedio histórico
    de la escuadría; juntos (más la pérdida) explican la diferencia con la meta."""
    actual = producto_y_recuperacion(df[df["escuadria"] == escuadria])
    base = producto_y_recuperacion(historico[historico["escuadria"] == escuadria])
    cambios = sorted(((parte, actual[parte] - base[parte]) for parte in actual), key=lambda c: -abs(c[1]))
    cambios = [(parte, cambio) for parte, cambio in cambios if redondear(cambio, 1) != 0]
    if not cambios:
        return [("Sin cambios en producto ni recuperación", "")]
    # El cambio mayor siempre; el otro solo si también pesa (1 pp o más). Una línea por parte.
    cambios = cambios[:1] + [c for c in cambios[1:] if abs(redondear(c[1], 1)) >= 1]
    return [(f"{'Menos' if cambio < 0 else 'Más'} {parte}", delta(cambio, 0, "pp", decimales=1))
            for parte, cambio in cambios]


with seccion("Escuadrías del período", "Rendimiento de cada escuadría comparado con su propio promedio histórico. "
             "Causa: cambio del producto (principal y co-productos) y de la recuperación respecto de ese promedio."):
    indice = indice_rendimiento_por_escuadria(df)
    metas = indice_rendimiento_por_escuadria(historico).set_index("escuadria")["indice_rendimiento"]
    produccion = df.groupby("escuadria").agg(run=("run_id", "nunique"), volumen=("volumen_nominal_m3", "sum"))
    filas = []
    for fila in indice.itertuples(index=False):
        meta_escuadria = metas.get(fila.escuadria)
        tiene_historial = meta_escuadria is not None and pd.notna(meta_escuadria)
        # Única tabla con decimales (pedido del usuario): diferencia y estado salen de
        # los valores ya redondeados a 1 decimal, para que cuadren con lo que se ve.
        diferencia = redondear(fila.indice_rendimiento, 1) - redondear(meta_escuadria, 1) if tiene_historial else None
        bajo_meta = tiene_historial and diferencia < 0
        filas.append({
            "Escuadría": fila.escuadria,
            "RUN": numero(produccion.loc[fila.escuadria, "run"], 0),
            "Volumen (m³)": numero(produccion.loc[fila.escuadria, "volumen"], 2),
            "Rendimiento del período (%)": f"{numero(fila.indice_rendimiento, 1)} %",
            "Meta (%)": f"{numero(meta_escuadria, 1)} %" if tiene_historial else "—",
            "Diferencia (pp)": delta(diferencia, 0, "pp", decimales=1) if tiene_historial else "—",
            "Estado": ("Bajo meta" if bajo_meta else "Cumple") if tiene_historial else "Sin historial",
            "Causa": causa(fila.escuadria) if bajo_meta else "—",
        })
    tabla_escuadrias(pd.DataFrame(filas))
