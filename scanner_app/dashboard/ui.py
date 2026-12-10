"""Presentación común de Glover, sin alterar cálculos de producción."""

import base64
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from sqlalchemy import text

from scanner_app.db import get_conn
from scanner_app.repository import drive_repo

ASSETS = Path(__file__).resolve().parents[2] / "assets"


def numero(valor, decimales=1):
    if valor is None or pd.isna(valor):
        return "—"
    return f"{valor:,.{decimales}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def delta(actual, anterior, unidad="%"):
    if anterior is None:
        return None
    diferencia = actual - anterior
    return f"{'+' if diferencia > 0 else ''}{numero(diferencia)} {unidad}"


def periodo_anterior(desde, hasta):
    fin = desde - timedelta(days=1)
    return fin - (hasta - desde), fin


def encabezado(titulo, ayuda):
    st.html(f'<header class="scope-heading"><h2>{escape(titulo)}</h2>'
            f'<p>{escape(frescura())}</p><p class="section-description">{escape(ayuda)}</p></header>')


@st.cache_data(ttl=120)
def ultima_produccion():
    with get_conn().session as conn:
        return conn.execute(text("SELECT max(fecha) FROM runs WHERE NOT es_rechazo")).scalar()


@st.cache_data(ttl=120)
def estado_carga():
    """Lectura del estado existente; no inicia una sincronización."""
    with get_conn().session as conn:
        return drive_repo.estado(conn)


def frescura():
    try:
        ultima = ultima_produccion()
        run = f"RUN hasta {ultima:%d-%m-%Y}" if ultima else "Sin RUN de producción"
    except Exception:
        run = "Fecha del último RUN no disponible"
    try:
        estado = estado_carga()
        final = estado.get("finalizado_en") if estado else None
        carga = final.astimezone(ZoneInfo("America/Santiago")).strftime("%d-%m-%Y %H:%M") if final else "sin carga registrada"
    except Exception:
        carga = "no disponible"
    return f"{run} · Última carga automática: {carga} · Hora de Chile"


@st.cache_data
def _css():
    return Path(__file__).with_name("estilo.css").read_text(encoding="utf-8-sig")


def marca():
    st.html(f"<style>{_css()}</style>")
    logo = base64.b64encode((ASSETS / "glover_logo.png").read_bytes()).decode("ascii")
    st.html('<header class="masthead"><div class="brand">'
            f'<span class="mark"><img src="data:image/png;base64,{logo}" alt="Glover"></span>'
            '<div class="brandtxt"><div class="eyebrow">PLANTA GLOVER · TROZADO · SCANNER WEINIG EASYSCAN+</div>'
            '<h1>Indicadores de Trozado</h1></div></div></header>')


def pestanas(paginas, activa):
    with st.container(horizontal=True, key="pestanas", gap="small"):
        for grupo in paginas.values():
            for pagina in grupo:
                clase = "pestana-activa" if pagina.url_path == activa.url_path else "pestana"
                with st.container(key=f"{clase}-{pagina.url_path or 'inicio'}", width="content"):
                    st.page_link(pagina, label=pagina.title)
    st.html('<div class="brand-rule" aria-hidden="true"></div>')


def kpi(etiqueta, valor, unidad="", nota="", estado="neutral"):
    estado = estado if estado in {"neutral", "good", "warn", "crit"} else "neutral"
    return (f'<article class="kpi {estado}"><div class="kpi-label">{escape(etiqueta)}</div>'
            f'<div class="kpi-value">{escape(str(valor))}<small>{escape(unidad)}</small></div>'
            f'<p class="kpi-note">{escape(nota)}</p></article>')


def tarjetas(items):
    st.html('<section class="kpis" aria-label="Indicadores del período">' +
            "".join(kpi(**item) for item in items) + '</section>')


def pildora(texto, estado="neutral"):
    estado = estado if estado in {"neutral", "good", "warn", "crit"} else "neutral"
    st.html(f'<span class="badge {estado}"><span aria-hidden="true">●</span> {escape(texto)}</span>')


def estado_referencia(real, meta):
    if pd.isna(real) or pd.isna(meta):
        return
    cumple = real >= meta
    escala = max(100.0, real, meta)
    ancho = max(0, min(100, real / escala * 100))
    marca = max(0, min(100, meta / escala * 100))
    texto = "Cumple la referencia histórica" if cumple else "Bajo la meta histórica"
    estado = "good" if cumple else "warn"
    st.html(f'<div class="status-card {estado}"><span class="badge {estado}">● {texto}</span>'
            f'<div class="meter" role="meter" aria-label="Rendimiento nominal" aria-valuemin="0" '
            f'aria-valuemax="{escala}" aria-valuenow="{max(0, real)}" '
            f'aria-valuetext="{numero(real)} %, referencia {numero(meta)} %">'
            f'<span style="width:{ancho:.3f}%"></span><i style="left:{marca:.3f}%"></i></div>'
            f'<p class="scope-note">Rendimiento {numero(real)} % · Referencia {numero(meta)} %</p></div>')


@contextmanager
def fila_filtros(prefijo):
    with st.container(key=f"filtros-{prefijo}"):
        yield st.columns([1.65, 1.15, 1.15, 1.15, .85, 1.05, 1.05], vertical_alignment="bottom")


@contextmanager
def seccion(titulo, descripcion=""):
    with st.container(key=f"seccion-{titulo}"):
        st.html(f'<header class="sect"><h2>{escape(titulo)}</h2><p>{escape(descripcion)}</p></header>')
        yield


def tabla(datos, *, ajustar_texto=False):
    """Tabla de consulta con números chilenos, sin alterar el DataFrame original."""
    datos = datos.copy()
    etiquetas = {"valor": "Rendimiento (%)", "periodo": "Período", "fecha": "Fecha",
                 "volumen_nominal_m3": "Volumen nominal (m³)", "largo_m": "Largo (m)",
                 "total_cortes": "Cortes", "serie": "Serie", "asignacion": "Asignación",
                 "escuadria": "Escuadría", "operador": "Operador", "tipo": "Tipo",
                 "destino_recuperacion": "Destino de recuperación", "rendimiento_pct": "Rendimiento (%)",
                 "referencia": "Referencia", "estado": "Estado", "indice_rendimiento": "Índice de rendimiento (%)"}
    for campo in datos:
        if campo in {"fecha", "periodo"}:
            datos[campo] = pd.to_datetime(datos[campo], errors="coerce").dt.strftime("%d-%m-%Y").fillna("—")
        elif pd.api.types.is_numeric_dtype(datos[campo]) and not pd.api.types.is_bool_dtype(datos[campo]):
            entero = campo in {"run_id", "run_numero", "cantidad_pcs", "total_cortes", "turno"}
            porcentaje = campo in {"valor", "rendimiento_pct", "indice_rendimiento"} or "(%)" in campo
            datos[campo] = datos[campo].map(
                lambda v: numero(v, 0 if entero else 2) + (" %" if porcentaje and pd.notna(v) else ""))
        else:
            datos[campo] = datos[campo].map(
                lambda v: "—" if pd.isna(v) or v == "None" else
                v.strftime("%d-%m-%Y %H:%M" if isinstance(v, datetime) else "%d-%m-%Y")
                if isinstance(v, (date, datetime)) else v)
    datos = datos.rename(columns=etiquetas)
    clase = "table-wrap table-wrap-texto" if ajustar_texto else "table-wrap"
    st.html(f'<div class="{clase}" tabindex="0" role="region" aria-label="Tabla de datos">' +
            datos.to_html(index=False, escape=True, na_rep="—", border=0) + '</div>')


def tabla_en_columnas(datos, columnas=3):
    """Lista corta ya formateada, repartida en columnas que se leen de arriba
    abajo y luego hacia la derecha, en vez de estirar dos columnas a todo el ancho."""
    columnas = max(1, min(columnas, len(datos)))
    por_columna = -(-len(datos) // columnas) or 1
    bloques = [datos.iloc[i:i + por_columna] for i in range(0, max(len(datos), 1), por_columna)]
    st.html('<div class="table-grid" tabindex="0" role="region" aria-label="Tabla de datos">' + "".join(
        '<div class="table-wrap">' + bloque.to_html(index=False, escape=True, na_rep="—", border=0) + "</div>"
        for bloque in bloques) + "</div>")


def grafico(titulo, descripcion, chart):
    from scanner_app.dashboard import charts

    with seccion(titulo, descripcion):
        st.altair_chart(charts.presentar(chart), width="stretch", theme=None)
        with st.expander("Ver detalle"):
            for datos in charts.datos_grafico(chart):
                tabla(datos)


def foco_revision(df, desde, hasta):
    """Avisos de presentación basados en la selección y la trazabilidad existente."""
    avisos = []
    try:
        with get_conn().session as conn:
            archivos = drive_repo.archivos(conn)
        errores = sum(a.get("estado") == "error" for a in archivos)
        conflictos = sum(a.get("estado") == "conflicto" for a in archivos)
        if errores:
            avisos.append(f"{errores} {'archivo con error' if errores == 1 else 'archivos con error'}")
        if conflictos:
            avisos.append(f"{conflictos} {'conflicto pendiente' if conflictos == 1 else 'conflictos pendientes'}")
        numeros = set(df["run_numero"].dropna()) if "run_numero" in df else set()
        calculados = {a.get("run_numero") for a in archivos
                      if a.get("run_numero") in numeros and a.get("estado") in {"cargado", "ya_cargado"}
                      and "Volumen Nominal [%] calculado" in (a.get("detalle") or "")}
        if calculados:
            avisos.append(f"{len(calculados)} RUN con el % de volumen nominal calculado en el período")
    except Exception:
        st.caption("No se pudo consultar la integridad de las cargas.")
    fechas = set(pd.to_datetime(df["fecha"]).dt.date) if "fecha" in df else set()
    dias_sin = sum(d.date() not in fechas for d in pd.date_range(desde, hasta))
    if dias_sin:
        avisos.append(f"{dias_sin} días calendario sin RUN en la selección; pueden incluir días sin operación")
    if avisos:
        with st.container(key="foco-revision"):
            texto, accion = st.columns([5, 1], vertical_alignment="center")
            with texto:
                st.html('<aside class="attention"><h2>Foco de revisión</h2>'
                        f'<p>{escape(" · ".join(avisos))}.</p></aside>')
            with accion:
                if st.button("Revisar cargas", type="primary", width="stretch"):
                    st.switch_page("app_pages/datos.py")


def columnas(*, archivos=False):
    textos = {
        "nombre": "Producto", "nombre_archivo": "Archivo", "escuadria": "Escuadría",
        "escuadria_archivo": "Escuadría del archivo", "tipo": "Tipo", "asignacion": "Asignación",
        "calidad": "Calidad", "destino_recuperacion": "Destino de recuperación", "operador": "Operador",
        "detalle": "Detalle", "ruta_carpeta": "Carpeta", "estado": "Estado",
        "fuente": "Origen", "drive_file_id": "ID de Drive", "md5": "Huella MD5",
    }
    config = {k: st.column_config.TextColumn(v) for k, v in textos.items()}
    if archivos:
        config["nombre"] = st.column_config.TextColumn("Archivo")
    enteros = {"id": "ID", "run_id": "ID del RUN", "run_numero": "N.º RUN", "turno": "Turno",
               "cantidad_total_pcs": "Piezas totales", "cantidad_pcs": "Piezas", "total_cortes": "Cortes",
               "filas_activas": "Filas incluidas", "filas_excluidas": "Filas excluidas", "productos_nuevos": "Productos nuevos"}
    config.update({k: st.column_config.NumberColumn(v, format="localized", step=1) for k, v in enteros.items()})
    medidas = {"espesor_mm": "Espesor (mm)", "ancho_mm": "Ancho (mm)", "largo_total_m": "Largo total (m)",
               "largo_m": "Largo (m)", "volumen_total_m3": "Volumen total (m³)",
               "volumen_nominal_total_m3": "Volumen nominal (m³)", "volumen_nominal_m3": "Volumen nominal (m³)"}
    config.update({k: st.column_config.NumberColumn(v, format="localized") for k, v in medidas.items()})
    config.update({k: st.column_config.DateColumn(v, format="DD-MM-YYYY") for k, v in {"fecha": "Fecha de producción", "fecha_referencia": "Fecha de referencia"}.items()})
    config.update({k: st.column_config.DatetimeColumn(v, format="DD-MM-YYYY HH:mm") for k, v in {
        "creado_en": "Cargado el", "actualizado_en": "Actualizado el", "procesado_en": "Revisado el",
        "modified_time": "Modificado en Drive", "hora_comienzo": "Inicio", "hora_fin": "Término"}.items()})
    config["es_rechazo"] = st.column_config.CheckboxColumn("¿Rechazo?")
    return config
