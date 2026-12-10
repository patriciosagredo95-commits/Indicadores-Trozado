import streamlit as st

from scanner_app.dashboard import charts
from scanner_app.dashboard.filtros import filtros_produccion, nota_seleccion
from scanner_app.dashboard.ui import delta, encabezado, numero, periodo_anterior, tarjetas, grafico
from scanner_app.dashboard.rendimiento import (
    calcular_rendimiento_mensual,
    serie_diaria_por_asignacion,
    serie_diaria_rendimiento,
)
from scanner_app.db import sesion_lectura
from scanner_app.repository import facts_repo, master_repo
from scanner_app.config import (
    ASIGNACION_PRODUCTO_PRINCIPAL, ASIGNACION_CO_PRODUCTO_PRINCIPAL,
    ASIGNACION_CO_PRODUCTO_SECUNDARIO, ASIGNACION_RECUPERACION,
)

encabezado("Rendimiento Mensual", "Rendimiento nominal: promedio por RUN. Los turnos y asignaciones mantienen la metodología del reporte histórico.")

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
    "rm", _cargar_escuadrias()
)
escuadria_param = None if escuadria_sel == "Todas" else escuadria_sel

df = cargar_datos(fecha_desde, fecha_hasta, escuadria_param, incluir_rechazo, turno_param)
nota_seleccion(df, "rm")

if df.empty:
    st.info("No hay datos de producción para los filtros seleccionados.")
    st.stop()

r = calcular_rendimiento_mensual(df)
desde_anterior, hasta_anterior = periodo_anterior(fecha_desde, fecha_hasta)
previo = cargar_datos(desde_anterior, hasta_anterior, escuadria_param, incluir_rechazo, turno_param)
anterior = calcular_rendimiento_mensual(previo) if not previo.empty else None
st.caption("Variaciones en puntos porcentuales respecto de un período anterior de igual duración.")

def datos_indicador(datos, campo):
    """Selecciona las entradas del KPI únicamente para indicar disponibilidad."""
    if datos.empty:
        return datos
    if campo in {"blank", "ctk"}:
        return datos[datos["tipo"] == {"blank": "BLANK", "ctk": "CTK"}[campo]]
    asignaciones = {
        "producto_principal": ASIGNACION_PRODUCTO_PRINCIPAL,
        "co_producto_principal": ASIGNACION_CO_PRODUCTO_PRINCIPAL,
        "co_producto_secundario": ASIGNACION_CO_PRODUCTO_SECUNDARIO,
        "recuperacion": ASIGNACION_RECUPERACION,
    }
    return datos[datos["asignacion"] == asignaciones[campo]] if campo in asignaciones else datos


def tiene_valores(datos, campo):
    seleccion = datos_indicador(datos, campo)
    metrica = "volumen_nominal_m3" if campo in {"blank", "ctk"} else "volumen_nominal_pct"
    return not seleccion.empty and seleccion[metrica].notna().any()


def indicador(etiqueta, campo):
    seleccion = datos_indicador(df, campo)
    if seleccion.empty or not seleccion["run_id"].notna().any():
        return dict(etiqueta=etiqueta, valor="Sin RUN", nota="No hay RUN para este indicador en la selección.")
    if not tiene_valores(df, campo):
        return dict(etiqueta=etiqueta, valor="Sin datos", nota="Los RUN seleccionados no tienen valores para este indicador.")
    valor = getattr(r, campo)
    cambio = delta(valor, getattr(anterior, campo) if anterior and tiene_valores(previo, campo) else None, "pp")
    return dict(etiqueta=etiqueta, valor=numero(valor), unidad="%",
                nota=f"{cambio} respecto del período anterior." if cambio else "Promedio del período seleccionado.")

tarjetas([indicador(etiqueta, campo) for etiqueta, campo in [
    ("Rendimiento total", "total"), ("Rendimiento a Blank", "blank"), ("Rendimiento a CTK", "ctk")]])
serie = serie_diaria_rendimiento(df)
grafico("Rendimiento diario", "Rendimiento total (promedio por RUN) y rendimiento a Blank y a CTK "
        "(% del volumen nominal) de cada día. Referencia: rendimiento total del período.",
        charts.rendimiento_diario(serie, r.total if tiene_valores(df, "total") else None))
tarjetas([indicador(etiqueta, campo) for etiqueta, campo in [
    ("Producto principal", "producto_principal"), ("Co-producto principal", "co_producto_principal"),
    ("Co-producto secundario", "co_producto_secundario"), ("Recuperación", "recuperacion")]])
serie_asignacion = serie_diaria_por_asignacion(df)
grafico("Comportamiento por asignación en el tiempo", "Rendimiento por asignación, día a día, con la misma metodología del reporte histórico.",
        charts.rendimiento_por_asignacion_diario(serie_asignacion))
