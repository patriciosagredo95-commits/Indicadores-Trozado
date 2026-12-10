"""Filtros comunes en línea; las ventanas móviles terminan en el último RUN."""

from datetime import date, datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from scanner_app.dashboard import ui

PERIODOS = {"Últimos 7 días": 7, "Últimos 30 días": 30, "Últimos 90 días": 90,
            "Este mes": None, "Mes anterior": None}


def ultimo_registro():
    try:
        ultima = ui.ultima_produccion()
    except Exception:
        st.error("No se pudo consultar la fecha de los RUN. Revise la conexión e intente actualizar la página.")
        st.stop()
    return pd.Timestamp(ultima).date() if ultima is not None else datetime.now(ZoneInfo("America/Santiago")).date()


def rango_periodo(periodo, ultimo, hoy=None):
    hoy = hoy or datetime.now(ZoneInfo("America/Santiago")).date()
    if periodo == "Mes anterior":
        fin = hoy.replace(day=1) - timedelta(days=1)
        return fin.replace(day=1), fin
    if periodo == "Este mes":
        return hoy.replace(day=1), hoy
    return ultimo - timedelta(days=(PERIODOS.get(periodo) or 30) - 1), ultimo


def _cambiar_periodo(prefijo, ultimo):
    periodo = st.session_state[f"{prefijo}_preset"]
    if periodo != "Personalizado":
        desde, hasta = rango_periodo(periodo, ultimo)
        st.session_state[f"{prefijo}_desde"] = desde
        st.session_state[f"{prefijo}_hasta"] = hasta


def _personalizado(prefijo):
    st.session_state[f"{prefijo}_preset"] = "Personalizado"


def _restablecer(prefijo):
    for sufijo in ("preset", "desde", "hasta", "escuadria", "turno", "rechazo", "grupo"):
        st.session_state.pop(f"{prefijo}_{sufijo}", None)


def selector_rango_fechas(key_prefix: str, presets: dict[str, int | None], default: str,
                          *, celdas=None, ultimo=None, validar=True) -> tuple[date, date]:
    ultimo = ultimo or ultimo_registro()
    opciones = {**PERIODOS, **presets}
    inicio, fin = rango_periodo(default, ultimo)
    if celdas is None:
        celdas = st.columns([1.5, 1, 1])
    with celdas[0]:
        st.selectbox("Período", [*opciones, "Personalizado"], index=list(opciones).index(default),
                     key=f"{key_prefix}_preset", on_change=_cambiar_periodo, args=(key_prefix, ultimo))
    with celdas[1]:
        desde = st.date_input("Desde", value=inicio, format="DD-MM-YYYY", key=f"{key_prefix}_desde",
                              on_change=_personalizado, args=(key_prefix,))
    with celdas[2]:
        hasta = st.date_input("Hasta", value=fin, format="DD-MM-YYYY", key=f"{key_prefix}_hasta",
                              on_change=_personalizado, args=(key_prefix,))
    if validar and desde > hasta:
        st.warning("La fecha Desde debe ser anterior o igual a Hasta.")
        st.stop()
    return desde, hasta


def filtros_produccion(prefijo, escuadrias, *, rechazo=False, turno=False, agrupacion=False):
    with ui.fila_filtros(prefijo) as celdas:
        desde, hasta = selector_rango_fechas(prefijo, {}, "Últimos 30 días", celdas=celdas, validar=False)
        with celdas[3]:
            esc = st.selectbox("Escuadría", ["Todas", *escuadrias], key=f"{prefijo}_escuadria")
        with celdas[4]:
            seleccion_turno = st.selectbox("Turno", ["Todos", "Día", "Tarde", "Noche"], key=f"{prefijo}_turno")
        with celdas[5]:
            incluir = st.checkbox("Incluir rechazos", value=rechazo, key=f"{prefijo}_rechazo")
        with celdas[6]:
            st.button("Restablecer", key=f"{prefijo}_restablecer", on_click=_restablecer, args=(prefijo,))
    if desde > hasta:
        st.warning("La fecha Desde debe ser anterior o igual a Hasta.")
        st.stop()
    return desde, hasta, esc, incluir, {"Día": 1, "Noche": 2, "Tarde": 3}.get(seleccion_turno), "Día"


def nota_seleccion(df, prefijo):
    cantidad = df["run_id"].nunique() if "run_id" in df else 0
    periodo = st.session_state.get(f"{prefijo}_preset", "Últimos 30 días")
    nota = f"{cantidad} RUN en la selección."
    if periodo in PERIODOS and PERIODOS[periodo]:
        nota += (f" Los {PERIODOS[periodo]} días terminan en el último registro disponible: "
                 f"{ultimo_registro():%d-%m-%Y}.")
    st.html(f'<p class="scope-note" role="status">{escape(nota)}</p>')


def selector_agrupacion(prefijo):
    return st.segmented_control("Agrupar por", ["Día", "Semana", "Mes"], default="Día", key=f"{prefijo}_grupo") or "Día"
