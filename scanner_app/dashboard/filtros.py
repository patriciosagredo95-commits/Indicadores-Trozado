"""Selector de rango de fechas amigable, con presets rápidos en español.

st.date_input en modo rango tiene un bug de renderizado dentro de contenedores
angostos (como el sidebar): el calendario de dos meses se corta y no deja
navegar al mes siguiente. Por eso acá se usan presets + dos st.date_input de
un solo mes cada uno (modo "Personalizado"), que no tienen ese problema.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import streamlit as st


def selector_rango_fechas(key_prefix: str, presets: dict[str, int | None], default: str) -> tuple[date, date]:
    """Presets (días atrás desde hoy; None = "este mes") + modo Personalizado."""
    hoy = datetime.now(ZoneInfo("America/Santiago")).date()
    presets = {"Últimos 7 días": 7, "Últimos 30 días": 30, "Este mes": None, "Mes anterior": None, **presets}
    preset = st.segmented_control(
        "Período", [*presets.keys(), "Personalizado"], default=default, key=f"{key_prefix}_preset"
    ) or default

    if preset == "Personalizado":
        col_desde, col_hasta = st.columns(2)
        fecha_desde = col_desde.date_input(
            "Desde", value=hoy - timedelta(days=presets[default] or 30),
            format="DD-MM-YYYY", key=f"{key_prefix}_desde",
        )
        fecha_hasta = col_hasta.date_input("Hasta", value=hoy, format="DD-MM-YYYY", key=f"{key_prefix}_hasta")
        if fecha_desde > fecha_hasta:
            st.warning("La fecha Desde debe ser anterior o igual a Hasta.")
            st.stop()
        return fecha_desde, fecha_hasta

    if preset == "Mes anterior":
        ultimo = hoy.replace(day=1) - timedelta(days=1)
        return ultimo.replace(day=1), ultimo
    dias = presets[preset]
    if dias is None:
        return hoy.replace(day=1), hoy
    return hoy - timedelta(days=dias - 1), hoy


def filtros_produccion(prefijo, escuadrias, *, rechazo=False, turno=False, agrupacion=False):
    """Misma ubicación, orden y atajos para todas las vistas de indicadores."""
    with st.sidebar:
        st.divider()
        st.subheader("Filtros")
        desde, hasta = selector_rango_fechas(prefijo, {}, default="Este mes")
        esc = st.selectbox("Escuadría", ["Todas", *escuadrias], key=f"{prefijo}_escuadria")
        seleccion_turno = st.selectbox("Turno", ["Todos", "Día", "Tarde", "Noche"], key=f"{prefijo}_turno") if turno else "Todos"
        incluir = st.checkbox("Incluir corridas de rechazo", value=rechazo, key=f"{prefijo}_rechazo")
        grupo = (st.segmented_control("Agrupar por", ["Día", "Semana", "Mes"], default="Día", key=f"{prefijo}_grupo") or "Día") if agrupacion else "Día"
        if st.button("Actualizar indicadores", icon=":material/refresh:", key=f"{prefijo}_actualizar"):
            st.cache_data.clear()
            st.rerun()
    return desde, hasta, esc, incluir, {"Día": 1, "Noche": 2, "Tarde": 3}.get(seleccion_turno), grupo
