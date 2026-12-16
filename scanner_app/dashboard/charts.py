"""Gráficos de Glover con paleta común y etiquetas numéricas chilenas."""

import json
import math
import re
from copy import deepcopy
from datetime import date

import altair as alt
import pandas as pd

from scanner_app.config import (
    ASIGNACION_CO_PRODUCTO_PRINCIPAL,
    ASIGNACION_CO_PRODUCTO_SECUNDARIO,
    ASIGNACION_PRODUCTO_PRINCIPAL,
    ASIGNACION_RECUPERACION,
)
from scanner_app.dashboard.rendimiento import agrupar_periodo
from scanner_app.dashboard.nombres import unificar_nombres

# Colores operativos de gerencia.css.html; el rojo de marca no codifica datos.
_PALETTE = {
    "destacado": "#38679e", "contexto": "#38679e",
}
# Color fijo por asignación, independiente del orden o los filtros.
_COLOR_ASIGNACION = alt.Scale(
    domain=[
        ASIGNACION_PRODUCTO_PRINCIPAL,
        ASIGNACION_CO_PRODUCTO_PRINCIPAL,
        ASIGNACION_CO_PRODUCTO_SECUNDARIO,
        ASIGNACION_RECUPERACION,
    ],
    range=["#2a78d6", "#eb6834", "#1baf7a", "#eda100"],
)

TURNOS = {1: "Turno día", 2: "Turno noche", 3: "Turno tarde"}
_ETIQUETAS = {
    **{f"Turno {numero}": nombre for numero, nombre in TURNOS.items()},
    ASIGNACION_PRODUCTO_PRINCIPAL: "Producto principal",
    ASIGNACION_CO_PRODUCTO_PRINCIPAL: "Co-producto principal",
    ASIGNACION_CO_PRODUCTO_SECUNDARIO: "Co-producto secundario",
    ASIGNACION_RECUPERACION: "Recuperación",
}
_LEYENDA_EXPR = f"({json.dumps(_ETIQUETAS, ensure_ascii=True)})[datum.label] || datum.label"

# Vega expression functions (day/date/month/year) leen la fecha en hora local,
# igual que el formato por defecto que reemplazan -- Vega-Lite no trae nombres
# de día/mes en español y Streamlit no reenvía la opción timeFormatLocale de
# vega-embed, así que se arman los labels a mano con estos arreglos.
_MESES_ES = "['ene','feb','mar','abr','may','jun','jul','ago','sep','oct','nov','dic']"
_LABEL_EXPR_DIA = f"date(datum.value) + ' ' + {_MESES_ES}[month(datum.value)]"
_LABEL_EXPR_SEMANA = f"date(datum.value) + ' ' + {_MESES_ES}[month(datum.value)]"
_LABEL_EXPR_MES = f"{_MESES_ES}[month(datum.value)] + ' ' + year(datum.value)"


def _chart(datos):
    from scanner_app.dashboard.ui import numero

    datos = datos.copy()
    # presentar() serializa con to_dict(): Altair convierte cada datetime.date
    # suelto en {year, month, date}, que Vega no lee como fecha dentro de los
    # datos y descarta los puntos. Como datetime64 viajan en texto ISO.
    for columna in datos.columns[datos.dtypes == object]:
        valores = datos[columna].dropna()
        if not valores.empty and valores.map(lambda v: isinstance(v, date)).all():
            datos[columna] = pd.to_datetime(datos[columna])
    for columna in datos.select_dtypes(include="number").columns:
        for decimales in (0, 1, 2):
            datos[f"{columna}_cl_{decimales}"] = datos[columna].map(lambda v: numero(v, decimales))
            datos[f"{columna}_pct_cl_{decimales}"] = datos[columna].map(
                lambda v: f"{numero(v, decimales)} %" if pd.notna(v) else "—")
    for columna in ("serie", "asignacion"):
        if columna in datos:
            datos[f"{columna}_etiqueta"] = datos[columna].replace(_ETIQUETAS)
    return alt.Chart(datos)


def _tooltip(campo, titulo, decimales=0):
    sufijo = "_pct" if "%" in titulo else ""
    return alt.Tooltip(f"{campo}{sufijo}_cl_{decimales}:N", title=titulo)


def con_etiquetas(grafico):
    """Una etiqueta por dato de líneas o barras, conservando la referencia."""
    spec = grafico.to_dict()

    def agregar(nodo):
        marca = nodo.get("mark", {})
        tipo = marca if isinstance(marca, str) else marca.get("type")
        if tipo in {"line", "bar"}:
            encoding = nodo.pop("encoding")
            horizontal = tipo == "bar" and encoding.get("x", {}).get("type") == "quantitative"
            eje = encoding["x" if horizontal else "y"]
            campo = eje["field"]
            sufijo = "_pct" if "%" in eje.get("title", "") else ""
            texto = deepcopy(encoding)
            # El color sigue identificando las series en la línea y su leyenda.
            # Cada fila conserva su posición, también cuando hay varias series.
            texto.pop("color", None)
            texto["text"] = {"field": f"{campo}{sufijo}_cl_0", "type": "nominal"}
            estilo = dict(type="text", color="#142126", fontSize=11)
            estilo.update(dict(align="left", baseline="middle", dx=6) if horizontal else dict(dy=-10))
            # Una selección (p. ej. destacar una curva) en un gráfico por capas
            # debe indicar en qué vista se captura: la capa de la marca original.
            parametros = nodo.pop("params", None)
            if parametros:
                nodo["params"] = [dict(p, views=["vista_marca"]) if "select" in p else p for p in parametros]
            nodo["layer"] = [
                {"mark": nodo.pop("mark"), "encoding": encoding, **({"name": "vista_marca"} if parametros else {})},
                {"mark": dict(estilo, stroke="#ffffff", strokeWidth=3), "encoding": deepcopy(texto)},
                {"mark": estilo, "encoding": texto},
            ]
        else:
            for capa in nodo.get("layer", []):
                agregar(capa)

    agregar(spec)
    return alt.LayerChart.from_dict(spec)


def presentar(grafico):
    # Retirar títulos dentro de los ejes, conservando la unidad como rótulo
    # horizontal. El locale formatea las cifras una sola vez, sin reemplazos.
    spec = grafico.to_dict(validate=False)
    unidades = []

    def preparar(nodo):
        for canal, eje in nodo.get("encoding", {}).items():
            if canal in {"x", "y"} and ("field" in eje or "datum" in eje):
                if eje.get("type") == "quantitative" and eje.get("title"):
                    unidades.append(eje["title"])
                eje["title"] = None
                if eje.get("axis", {}) is not None:
                    eje.setdefault("axis", {}).update(title=None, grid=canal == "y", labelOverlap="greedy")
                    if eje.get("type") == "quantitative":
                        eje["axis"].update(format=",.0f", tickMinStep=1)
                    if eje.get("field") in {"asignacion", "serie"}:
                        eje["axis"]["labelExpr"] = _LEYENDA_EXPR
            elif canal == "color" and "field" in eje and eje.get("legend", {}) is not None:
                eje["title"] = None
                eje.setdefault("legend", {}).update(orient="bottom", direction="horizontal", title=None,
                    labelExpr=_LEYENDA_EXPR, symbolType="square")
        for capa in nodo.get("layer", []):
            preparar(capa)

    preparar(spec)
    if unidades:
        spec["title"] = dict(text=unidades[0], anchor="start", fontSize=12,
                             fontWeight="normal", color="#52636b", offset=20)
    clase = alt.LayerChart if "layer" in spec else alt.Chart
    grafico = clase.from_dict(spec, validate=False)
    # configure() crea la configuración; los ajustes específicos van después
    # para que no se pierdan la grilla, las fuentes ni la posición de leyendas.
    return (grafico.configure(font="IBM Plex Sans", background="#ffffff", numberFormat=",.0f",
                       locale={"number": {"decimal": ",", "thousands": ".", "grouping": [3], "currency": ["$", ""]}})
            .configure_view(stroke=None)
            .configure_axis(labelColor="#52636b", titleColor="#52636b", gridColor="#e2e7e7",
                            domain=False, tickSize=0, labelPadding=10, titlePadding=14,
                            labelFont="IBM Plex Sans", titleFont="IBM Plex Sans", labelFontSize=12,
                            titleFontSize=12, titleFontWeight="normal")
            .configure_axisX(grid=False, title=None)
            .configure_axisY(grid=True, title=None)
            .configure_legend(orient="bottom", direction="horizontal", title=None, symbolType="square",
                              labelColor="#52636b", labelFont="IBM Plex Sans", labelFontSize=12)
            .configure_text(font="IBM Plex Sans", color="#142126"))


def datos_grafico(grafico):
    """Tablas del mismo conjunto agregado que dibuja Altair, sin recalcularlo."""
    spec = grafico.to_dict(validate=False)
    datasets = spec.get("datasets", {})
    vistos = set()

    def recorrer(nodo):
        if not isinstance(nodo, dict):
            return
        data = nodo.get("data", {})
        nombre = data.get("name")
        if nombre and nombre not in vistos and nombre in datasets:
            vistos.add(nombre)
            df = pd.DataFrame(datasets[nombre])
            yield df[[c for c in df if "_cl_" not in c and c != "valor_label"
                      and not c.endswith(("_etiqueta", "_eje"))]]
        for capa in nodo.get("layer", []):
            yield from recorrer(capa)
    yield from recorrer(spec)


def _axis_fecha(agrupacion: str = "Día") -> alt.Axis:
    label_expr = {"Semana": _LABEL_EXPR_SEMANA, "Mes": _LABEL_EXPR_MES}.get(agrupacion, _LABEL_EXPR_DIA)
    return alt.Axis(title=None, labelExpr=label_expr, grid=False, labelAngle=0, labelOverlap="greedy", tickCount=8)


def _escala_porcentaje(datos, referencia=None):
    valores = pd.to_numeric(datos["valor"], errors="coerce").dropna()
    valores = valores[valores.map(math.isfinite)]
    if referencia is not None and pd.notna(referencia) and math.isfinite(referencia):
        valores = pd.concat([valores, pd.Series([referencia])], ignore_index=True)
    if valores.empty:
        return alt.Scale(zero=False)
    minimo, maximo = float(valores.min()), float(valores.max())
    margen = max(2.0, (maximo - minimo) * .12)
    return alt.Scale(domain=[minimo - margen, maximo + margen], zero=False, nice=False)


def _con_referencia(grafico, referencia, rotulo="Referencia"):
    """Referencia ya calculada por la página; el rótulo queda fuera del trazado."""
    from scanner_app.dashboard.ui import numero

    if referencia is None or pd.isna(referencia) or not math.isfinite(referencia):
        return grafico
    meta = pd.DataFrame({"valor": [referencia], "referencia": [f"{rotulo} {numero(referencia)} %"]})
    regla = _chart(meta).mark_rule(color="#7d8b91", strokeDash=[4, 5]).encode(y="valor:Q")
    rotulo = _chart(meta).mark_text(align="right", baseline="bottom", dy=-16, color="#52636b", fontSize=12).encode(
        x=alt.value(alt.ExprRef(expr="width")), y=alt.value(0), text="referencia:N")
    # Conservar la capa original: Altair puede haber elevado los datos comunes
    # a ella. Aplanar sus hijos descartaría ese conjunto de datos.
    return alt.layer(grafico, regla, rotulo).properties(padding=_PADDING_DIARIO)


def _escala_fecha(dominio_fechas=None):
    return alt.Scale(domain=dominio_fechas, nice=False) if dominio_fechas is not None else alt.Scale()


def _eje_y():
    # Mismo espacio en píxeles para alinear los trazados apilados en Inicio.
    return alt.Axis(minExtent=70, maxExtent=70)


# Mismo margen en todos los gráficos diarios de Inicio, para que las fechas calcen.
_PADDING_DIARIO = {"top": 35, "left": 12, "right": 12, "bottom": 8}


def volumen_en_el_tiempo(df: pd.DataFrame, agrupacion: str = "Día", *, dominio_fechas=None) -> alt.Chart:
    """Solo Producción -- las corridas de Rechazo se excluyen siempre, sin
    importar el filtro 'Incluir corridas de Rechazo' de la selección (ese filtro
    solo controla los demás gráficos/KPIs de la página)."""
    datos = df[~df["es_rechazo"]].copy()
    datos["periodo"] = agrupar_periodo(datos, agrupacion)
    agregado = datos.groupby("periodo", as_index=False)["volumen_nominal_m3"].sum()

    linea = (
        _chart(agregado)
        .mark_line(point=True, strokeWidth=2, color=_PALETTE["destacado"])
        .encode(
            x=alt.X("periodo:T", axis=_axis_fecha(agrupacion), scale=_escala_fecha(dominio_fechas)),
            y=alt.Y("volumen_nominal_m3:Q", title="Volumen [m³]", axis=_eje_y()),
            tooltip=[alt.Tooltip("periodo:T", title="Fecha", format="%d-%m-%Y"),
                     _tooltip("volumen_nominal_m3", "Volumen [m³]")],
        )
    )
    return linea.properties(height=300, padding=_PADDING_DIARIO)


def metros_lineales_en_el_tiempo(df: pd.DataFrame, agrupacion: str = "Día", *, dominio_fechas=None) -> alt.Chart:
    """Solo Producción -- las corridas de Rechazo se excluyen siempre, sin
    importar el filtro 'Incluir corridas de Rechazo' de la selección (ese filtro
    solo controla los demás gráficos/KPIs de la página)."""
    datos = df[~df["es_rechazo"]].copy()
    datos["periodo"] = agrupar_periodo(datos, agrupacion)
    agregado = datos.groupby("periodo", as_index=False)["largo_m"].sum()

    linea = (
        _chart(agregado)
        .mark_line(point=True, strokeWidth=2, color=_PALETTE["contexto"])
        .encode(
            x=alt.X("periodo:T", axis=_axis_fecha(agrupacion), scale=_escala_fecha(dominio_fechas)),
            y=alt.Y("largo_m:Q", title="Metros Lineales consumidos [m]", axis=_eje_y()),
            tooltip=[alt.Tooltip("periodo:T", title="Fecha", format="%d-%m-%Y"),
                     _tooltip("largo_m", "Metros Lineales consumidos [m]")],
        )
    )
    return linea.properties(height=300, padding=_PADDING_DIARIO)


def rendimiento_diario(serie_larga: pd.DataFrame, referencia: float | None = None,
                       rotulo: str = "Referencia", *, dominio_fechas=None) -> alt.Chart:
    """serie_larga: columnas fecha, serie ('Total'/'Block'/'CTK'), valor [%].
    Block y CTK llevan el mismo color que en la distribución por tipo; el
    total va en tinta para distinguirlo de ambos."""
    dominio = ["Total", "Block", "CTK"]
    escala = alt.Scale(domain=dominio, range=["#142126", "#2a78d6", "#eb6834"])

    grafico = (
        _chart(serie_larga)
        .mark_line(point=True, strokeWidth=2)
        .encode(
            x=alt.X("fecha:T", axis=_axis_fecha("Día"), scale=_escala_fecha(dominio_fechas)),
            y=alt.Y("valor:Q", title="Rendimiento (%)", axis=_eje_y(), scale=_escala_porcentaje(serie_larga, referencia)),
            color=alt.Color("serie:N", title="", scale=escala),
            tooltip=[alt.Tooltip("fecha:T", title="Fecha", format="%d-%m-%Y"), alt.Tooltip("serie_etiqueta:N", title="Serie"),
                     _tooltip("valor", "Rendimiento [%]")],
        )
    )
    return _con_referencia(grafico, referencia, rotulo).properties(
        height=350, padding=_PADDING_DIARIO)


def cortes_en_el_tiempo(df: pd.DataFrame, agrupacion: str = "Día", *, dominio_fechas=None) -> alt.Chart:
    """Evolución del Total Cortes por período. total_cortes es un dato por RUN
    (no por fila de producto) -- se deduplica por run_id antes de agrupar por
    fecha para no contarlo una vez por cada producto de ese run."""
    datos = df.dropna(subset=["run_id", "total_cortes"]).drop_duplicates("run_id").copy()
    datos["periodo"] = agrupar_periodo(datos, agrupacion)
    agregado = datos.groupby("periodo", as_index=False)["total_cortes"].sum()

    linea = (
        _chart(agregado)
        .mark_line(point=True, strokeWidth=2, color=_PALETTE["contexto"])
        .encode(
            x=alt.X("periodo:T", axis=_axis_fecha(agrupacion), scale=_escala_fecha(dominio_fechas)),
            y=alt.Y("total_cortes:Q", title="Cortes", axis=_eje_y()),
            tooltip=[alt.Tooltip("periodo:T", title="Fecha", format="%d-%m-%Y"),
                     _tooltip("total_cortes", "Cortes", 0)],
        )
    )
    return linea.properties(height=300, padding=_PADDING_DIARIO)


# Nombres de destino que llegan en los RUN y corresponden a otro destino
# (clave en minúsculas, ya sin medidas -> nombre que se muestra).
_DESTINO_SINONIMOS = {
    "base": "Base", "base americana": "Base", "base rec": "Base",
    "rectangular": "Pata rectangular", "board": "Board",
}
# Restos de escuadría o largo dentro del destino: "75BASE", "X709 Base", "Mueble 35".
_MEDIDA_EN_DESTINO = re.compile(r"(?:(?<![^\W\d_])[xX])?\d+(?:[.,]\d+)*")
_SIN_DESTINO = "Sin destino"


def _limpiar_destino(valor) -> str | None:
    """Quita medidas, guiones sueltos y espacios repetidos, y aplica los
    sinónimos. Un nombre que solo trae medidas ("X410") queda como "Sin destino"
    para no perder su volumen; un valor vacío sigue vacío."""
    if pd.isna(valor) or not str(valor).strip():
        return None
    palabras = (p.strip("-_.,") for p in _MEDIDA_EN_DESTINO.sub(" ", str(valor)).split())
    limpio = " ".join(p for p in palabras if p)
    return _DESTINO_SINONIMOS.get(limpio.casefold(), limpio) or _SIN_DESTINO


def unificar_destinos(destinos: pd.Series, volumen: pd.Series) -> pd.Series:
    """Une los destinos que solo cambian en mayúsculas, espacios o medidas
    ("mueble", "-Mueble" y "Mueble 35") y los sinónimos de _DESTINO_SINONIMOS
    ("Base Americana" -> "Base").
    Fuera de los sinónimos, se muestra la variante de mayor volumen que parte
    con mayúscula; si ninguna parte con mayúscula, se capitaliza la primera letra."""
    unificados = unificar_nombres(destinos.map(_limpiar_destino), volumen, preferir_mayuscula=True)
    fijos = {nombre.casefold(): nombre for nombre in _DESTINO_SINONIMOS.values()}
    return unificados.map(lambda v: fijos.get(v.casefold(), v) if isinstance(v, str) else v)


def pareto_destino_recuperacion(df: pd.DataFrame) -> alt.Chart:
    """Volumen Nominal recuperado por Destino Recuperación, de mayor a menor,
    con los nombres repetidos de los RUN unificados (ver unificar_destinos)."""
    datos = df.assign(destino_recuperacion=unificar_destinos(df["destino_recuperacion"], df["volumen_nominal_m3"]))
    agregado = (
        datos.loc[datos["destino_recuperacion"].notna()]
        .groupby("destino_recuperacion", as_index=False)["volumen_nominal_m3"]
        .sum()
        .sort_values("volumen_nominal_m3", ascending=False)
    )

    return (
        _chart(agregado)
        .mark_bar(color=_PALETTE["contexto"], cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
        .encode(
            x=alt.X("volumen_nominal_m3:Q", title="Volumen [m³]"),
            y=alt.Y("destino_recuperacion:N", sort="-x", title="Destino Recuperación"),
            tooltip=[
                alt.Tooltip("destino_recuperacion:N", title="Destino Recuperación"),
                _tooltip("volumen_nominal_m3", "Volumen [m³]"),
            ],
        )
        .properties(height=max(200, 28 * len(agregado)))
    )


def rendimiento_por_asignacion_diario(serie: pd.DataFrame, *, dominio_fechas=None) -> alt.Chart:
    """serie: salida de rendimiento.serie_diaria_por_asignacion -- comportamiento
    en el tiempo de Producto Principal / Co-Producto Principal / Co-Producto
    Secundario / Recuperación. Un clic en una curva o en la leyenda la destaca
    (Mayús + clic suma otra; doble clic vuelve a mostrar todas)."""
    seleccion = alt.selection_point(name="asignacion_destacada", fields=["asignacion"], bind="legend")
    return (
        _chart(serie)
        .mark_line(point=True, strokeWidth=2)
        .add_params(seleccion)
        .encode(
            opacity=alt.condition(seleccion, alt.value(1), alt.value(.12)),
            x=alt.X("fecha:T", axis=_axis_fecha("Día"), scale=_escala_fecha(dominio_fechas)),
            y=alt.Y("valor:Q", title="Rendimiento (%)", axis=_eje_y(), scale=_escala_porcentaje(serie)),
            color=alt.Color("asignacion:N", title="Asignación", scale=_COLOR_ASIGNACION),
            tooltip=[
                alt.Tooltip("fecha:T", title="Fecha", format="%d-%m-%Y"),
                alt.Tooltip("asignacion_etiqueta:N", title="Asignación"),
                _tooltip("valor", "Rendimiento [%]"),
                alt.Tooltip("productos:N", title="Productos"),
            ],
        )
        .properties(height=350, padding=_PADDING_DIARIO)
    )
