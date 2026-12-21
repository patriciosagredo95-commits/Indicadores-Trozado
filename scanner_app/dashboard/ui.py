"""Presentación común de Glover, sin alterar cálculos de producción."""

import base64
import re
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from sqlalchemy import text

from scanner_app.db import get_conn
from scanner_app.repository import drive_repo

ASSETS = Path(__file__).resolve().parents[2] / "assets"


def redondear(valor, decimales=0):
    if valor is None or pd.isna(valor):
        return None
    resultado = Decimal(str(valor)).quantize(Decimal(1).scaleb(-decimales), rounding=ROUND_HALF_UP)
    return abs(resultado) if resultado == 0 else resultado


def numero(valor, decimales=0):
    if valor is None or pd.isna(valor):
        return "—"
    return f"{redondear(valor, decimales):,.{decimales}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def numero_pequeno(valor):
    """Enteros chilenos, distinguiendo los aportes positivos que redondean a 0."""
    return "<1" if pd.notna(valor) and 0 < valor < .5 else numero(valor)


def delta(actual, anterior, unidad="%", decimales=0):
    if anterior is None:
        return None
    diferencia = redondear(Decimal(str(actual)) - Decimal(str(anterior)), decimales)
    return f"{'+' if diferencia > 0 else ''}{numero(diferencia, decimales)} {unidad}"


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


@contextmanager
def fila_filtros(prefijo):
    with st.container(key=f"filtros-{prefijo}"):
        yield st.columns([1.65, 1.15, 1.15, 1.15, .85, 1.05, 1.05], vertical_alignment="bottom")


@contextmanager
def seccion(titulo, descripcion="", *, control_etiquetas=False):
    with st.container(key=f"seccion-{titulo}"):
        if control_etiquetas:
            encabezado_col, control_col = st.columns([3, 1], vertical_alignment="top")
            with encabezado_col:
                st.html(f'<header class="sect"><h2>{escape(titulo)}</h2><p>{escape(descripcion)}</p></header>')
            with control_col:
                etiquetas = st.toggle("Etiquetas de datos", value=False, key=f"etiquetas-{titulo}")
        else:
            st.html(f'<header class="sect"><h2>{escape(titulo)}</h2><p>{escape(descripcion)}</p></header>')
            etiquetas = False
        yield etiquetas


def tabla(datos, *, ajustar_texto=False, completa=False, clase=""):
    """Tabla de consulta con números chilenos, sin alterar el DataFrame original."""
    datos = datos.copy()
    etiquetas = {"valor": "Rendimiento (%)", "periodo": "Período", "fecha": "Fecha",
                 "volumen_nominal_m3": "Volumen (m³)", "largo_m": "Metros lineales (m)",
                 "total_cortes": "Cortes", "serie": "Serie", "asignacion": "Asignación",
                 "escuadria": "Escuadría", "operador": "Operador", "tipo": "Tipo",
                 "destino_recuperacion": "Destino de recuperación", "rendimiento_pct": "Rendimiento (%)",
                 "referencia": "Referencia", "estado": "Estado", "indice_rendimiento": "Índice de rendimiento (%)",
                 "productos": "Productos", "rendimiento_total": "Rendimiento total (%)",
                 "diferencia_meta": "Diferencia con la meta (pp)", "block": "Block (%)", "ctk": "CTK (%)",
                 "recuperacion": "Recuperación (%)", "otros": "Otros (%)", "num_runs": "N.º RUN"}
    for campo in datos:
        if campo in {"fecha", "periodo"}:
            datos[campo] = pd.to_datetime(datos[campo], errors="coerce").dt.strftime("%d-%m-%Y").fillna("—")
        elif pd.api.types.is_numeric_dtype(datos[campo]) and not pd.api.types.is_bool_dtype(datos[campo]):
            porcentaje = campo in {"valor", "rendimiento_pct", "indice_rendimiento", "rendimiento_total",
                                   "block", "ctk", "recuperacion", "otros"} or "(%)" in campo
            datos[campo] = datos[campo].map(
                lambda v: delta(v, 0, "pp", decimales=1).replace("-", "−") if campo == "diferencia_meta" and pd.notna(v)
                else numero(v) + (" %" if porcentaje and pd.notna(v) else ""))
        else:
            datos[campo] = datos[campo].map(
                lambda v: "—" if pd.isna(v) or v == "None" else
                v.strftime("%d-%m-%Y %H:%M" if isinstance(v, datetime) else "%d-%m-%Y")
                if isinstance(v, (date, datetime)) else v)
    datos = datos.rename(columns=etiquetas)
    # completa: sin alto máximo, para tablas principales que deben verse enteras.
    clases = ("table-wrap" + (" table-wrap-texto" if ajustar_texto else "")
              + (" table-wrap-completa" if completa else "") + (f" {escape(clase)}" if clase else ""))
    st.html(f'<div class="{clases}" tabindex="0" role="region" aria-label="Tabla de datos">' +
            datos.to_html(index=False, escape=True, na_rep="—", border=0) + '</div>')


def tabla_escuadrias(datos):
    """Presenta las filas ya calculadas y formateadas, conservando sus decimales."""
    bajo_meta = datos[datos["Estado"] == "Bajo meta"]
    con_historial = datos[datos["Estado"] != "Sin historial"]
    if not bajo_meta.empty:
        nombres = [f'{f["Escuadría"]} ({f["Diferencia (pp)"]})' for _, f in bajo_meta.iterrows()]
        lista = ", ".join(nombres[:-1]) + " y " + nombres[-1] if len(nombres) > 1 else nombres[0]
        resumen = f"{numero(len(bajo_meta))} de {numero(len(con_historial))} escuadrías bajo la meta: {lista}."
        tono, icono = "crit", "▼"
    elif not con_historial.empty:
        resumen = "Todas las escuadrías con historial cumplen la meta."
        tono, icono = "good", "▲"
    else:
        resumen = "No hay escuadrías con historial para comparar."
        tono, icono = "neutral", "–"
    filas = []
    for _, fila in datos.iterrows():
        estado = fila["Estado"]
        tono_estado, simbolo = {"Cumple": ("good", "▲"), "Bajo meta": ("crit", "▼"),
                               "Sin historial": ("neutral", "–")}[estado]
        celdas = []
        for campo, valor in fila.items():
            texto = escape(str(valor))
            if campo == "Estado":
                texto = f'<span class="badge {tono_estado}">{simbolo} {texto}</span>'
            elif campo == "Diferencia (pp)":
                clase = "diferencia-negativa" if estado == "Bajo meta" else "diferencia-positiva" if str(valor).startswith("+") else ""
                if clase:
                    texto = f'<span class="{clase}">{texto}</span>'
            elif campo == "Causa":
                # Lista de (texto, valor): una línea por parte; «—» si no aplica.
                if isinstance(valor, list):
                    texto = '<span class="causa">' + "".join(
                        f'<span>{escape(t)}{f" <strong>{escape(v)}</strong>" if v else ""}</span>' for t, v in valor) + '</span>'
                else:
                    texto = f'<span class="sin-causa">{texto}</span>'
            celdas.append(f'<td>{texto}</td>')
        clase = ' class="escuadria-bajo-meta"' if estado == "Bajo meta" else ""
        filas.append(f'<tr{clase}>' + "".join(celdas) + '</tr>')
    # La unidad del encabezado va en una segunda línea, más chica.
    encabezados = [re.sub(r" (\(.*\))$", r"<small>\1</small>", escape(str(c))) for c in datos.columns]
    st.html(f'<div class="escuadrias-periodo"><p class="escuadrias-resumen {tono}">{icono} {escape(resumen)}</p>'
            '<div class="table-wrap table-wrap-completa tabla-escuadrias" tabindex="0" role="region" aria-label="Escuadrías del período">'
            '<table><thead><tr>' + "".join(f'<th>{c}</th>' for c in encabezados) + '</tr></thead>'
            '<tbody>' + "".join(filas) + '</tbody></table></div></div>')


def grafico(titulo, descripcion, chart, *, datos=None, contenido_extra=None):
    from scanner_app.dashboard import charts

    varios = isinstance(chart, (list, tuple))
    if varios and datos is None:
        raise ValueError("Una tarjeta con varios gráficos necesita su tabla de detalle.")
    graficos = chart if varios else [chart]
    with seccion(titulo, descripcion, control_etiquetas=True) as etiquetas:
        for figura in graficos:
            st.altair_chart(charts.presentar(charts.con_etiquetas(figura) if etiquetas else figura), width="stretch", theme=None)
        if contenido_extra is not None:
            contenido_extra()
        with st.expander("Ver detalle"):
            if datos is not None:
                tabla(datos)
            else:
                for detalle in charts.datos_grafico(chart):
                    tabla(detalle)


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
               "volumen_nominal_total_m3": "Volumen (m³)", "volumen_nominal_m3": "Volumen (m³)"}
    config.update({k: st.column_config.NumberColumn(v, format="localized") for k, v in medidas.items()})
    config.update({k: st.column_config.DateColumn(v, format="DD-MM-YYYY") for k, v in {"fecha": "Fecha de producción", "fecha_referencia": "Fecha de referencia"}.items()})
    config.update({k: st.column_config.DatetimeColumn(v, format="DD-MM-YYYY HH:mm") for k, v in {
        "creado_en": "Cargado el", "actualizado_en": "Actualizado el", "procesado_en": "Revisado el",
        "modified_time": "Modificado en Drive", "hora_comienzo": "Inicio", "hora_fin": "Término"}.items()})
    config["es_rechazo"] = st.column_config.CheckboxColumn("¿Rechazo?")
    return config
