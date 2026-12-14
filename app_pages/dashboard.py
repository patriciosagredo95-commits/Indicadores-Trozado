import pandas as pd
import streamlit as st

from scanner_app.dashboard import charts, kpis
from scanner_app.dashboard.filtros import filtros_produccion, nota_seleccion
from scanner_app.dashboard.rendimiento import (
    calcular_rendimiento_mensual, indice_rendimiento_por_escuadria,
    promedio_por_lote, serie_diaria_por_asignacion, serie_diaria_rendimiento,
)
from scanner_app.dashboard.ui import (
    composicion_rendimiento, delta, encabezado, grafico, numero,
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

# Incluye los días con solo rechazos para que todos los gráficos diarios calcen en fechas.
fechas = pd.to_datetime(df["fecha"])
dominio_fechas = [fechas.min().isoformat(), fechas.max().isoformat()]
grafico("Rendimiento diario", "Rendimiento total (promedio por RUN) y rendimiento a Block y a CTK (% del volumen) de cada día. Línea punteada: meta (promedio histórico).",
        charts.rendimiento_diario(serie_diaria_rendimiento(df), meta, rotulo="Meta", dominio_fechas=dominio_fechas))
grafico("Volumen por día", "Volumen de producción de cada día; excluye siempre las corridas de rechazo.",
        charts.volumen_en_el_tiempo(df, dominio_fechas=dominio_fechas))
if "total_cortes" in df.columns:
    grafico("Cortes por día", "Cortes de cada día, contando cada RUN una sola vez.",
            charts.cortes_en_el_tiempo(df, dominio_fechas=dominio_fechas))
grafico("Metros lineales consumidos por día", "Largo consumido cada día en los RUN de producción.",
        charts.metros_lineales_en_el_tiempo(df, dominio_fechas=dominio_fechas))

with seccion("Composición del rendimiento", "Cómo se reparte el rendimiento total entre las asignaciones. Variación en pp respecto del período anterior."):
    campos = ["producto_principal", "co_producto_principal", "co_producto_secundario", "recuperacion"]
    items = []
    for campo, asignacion, color in zip(campos, charts._COLOR_ASIGNACION.domain, charts._COLOR_ASIGNACION.range):
        seleccion = df[df["asignacion"] == asignacion]
        disponible = seleccion["run_id"].notna().any() and seleccion["volumen_nominal_pct"].notna().any()
        seleccion_previa = previo[previo["asignacion"] == asignacion] if anterior else previo
        base = getattr(anterior, campo) if anterior and seleccion_previa["volumen_nominal_pct"].notna().any() else None
        items.append(dict(nombre=charts._ETIQUETAS[asignacion], color=color,
                          valor=getattr(r, campo) if disponible else None, anterior=base))
    composicion_rendimiento(items)

grafico("Comportamiento por asignación en el tiempo",
        "Rendimiento por asignación, día a día, con la metodología del reporte histórico. "
        "Clic en una curva o en la leyenda para destacarla; Mayús + clic para sumar otra; doble clic para ver todas.",
        charts.rendimiento_por_asignacion_diario(serie_diaria_por_asignacion(df), dominio_fechas=dominio_fechas))
if "destino_recuperacion" in df and df["destino_recuperacion"].notna().any():
    grafico("Destino de la recuperación", "Volumen recuperado por destino, de mayor a menor.",
            charts.pareto_destino_recuperacion(df))

with seccion("Escuadrías del período", "Rendimiento de cada escuadría comparado con su propio promedio histórico."):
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
        filas.append({
            "Escuadría": fila.escuadria,
            "RUN": numero(produccion.loc[fila.escuadria, "run"], 0),
            "Volumen (m³)": numero(produccion.loc[fila.escuadria, "volumen"], 2),
            "Rendimiento del período (%)": f"{numero(fila.indice_rendimiento, 1)} %",
            "Meta (%)": f"{numero(meta_escuadria, 1)} %" if tiene_historial else "—",
            "Diferencia (pp)": delta(diferencia, 0, "pp", decimales=1) if tiene_historial else "—",
            "Estado": ("Cumple" if diferencia >= 0 else "Bajo meta") if tiene_historial else "Sin historial",
        })
    tabla_escuadrias(pd.DataFrame(filas))
