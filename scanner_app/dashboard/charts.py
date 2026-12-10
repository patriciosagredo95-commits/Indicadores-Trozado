"""Gráficos de Glover con paleta común y etiquetas numéricas chilenas."""

import json
import math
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

# Colores operativos de gerencia.css.html; el rojo de marca no codifica datos.
_PALETTE = {
    "destacado": "#38679e", "contexto": "#38679e",
    "gris": "#63747d", "gris_claro": "#9aa7ab",
    "cumple": "#19744d", "bajo_meta": "#e06666",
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


def _tooltip(campo, titulo, decimales=1):
    sufijo = "_pct" if "%" in titulo else ""
    return alt.Tooltip(f"{campo}{sufijo}_cl_{decimales}:N", title=titulo)


def presentar(grafico):
    # Las etiquetas y tooltips se formatean explícitamente en español de Chile.
    tipo_marca = (grafico.mark if isinstance(grafico.mark, str) else getattr(grafico.mark, "type", None)) if isinstance(grafico, alt.Chart) else None
    if tipo_marca == "bar":
        eje = grafico.encoding.x.to_dict()
        campo = eje.get("field")
        if isinstance(campo, str) and eje.get("stack") != "normalize":
            etiquetas = grafico.mark_text(align="left", dx=6, color="#142126", fontSize=12).encode(
                text=alt.Text(f"{campo}_cl_2:N"))
            grafico = alt.layer(grafico, etiquetas)
        elif isinstance(campo, str) and isinstance(grafico.data, pd.DataFrame):
            # En el mix, cada barra representa el 100 %: se rotula su volumen
            # total al extremo derecho para no superponer cifras en segmentos pequeños.
            dimension = grafico.encoding.y.to_dict()["field"]
            totales = grafico.data.groupby(dimension, as_index=False)[campo].sum()
            etiquetas = _chart(totales).mark_text(align="left", dx=6, color="#142126", fontSize=12).encode(
                x=alt.value(alt.ExprRef(expr="width")), y=grafico.encoding.y,
                text=alt.Text(f"{campo}_cl_2:N"))
            grafico = alt.layer(grafico, etiquetas)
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
    return (grafico.configure(font="IBM Plex Sans", background="#ffffff", numberFormat=",.2~f",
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


def _con_referencia(grafico, referencia):
    """Referencia ya calculada por la página; el rótulo queda fuera del trazado."""
    from scanner_app.dashboard.ui import numero

    if referencia is None or pd.isna(referencia) or not math.isfinite(referencia):
        return grafico
    meta = pd.DataFrame({"valor": [referencia], "referencia": [f"Referencia {numero(referencia)} %"]})
    regla = _chart(meta).mark_rule(color="#7d8b91", strokeDash=[4, 5]).encode(y="valor:Q")
    rotulo = _chart(meta).mark_text(align="right", baseline="bottom", dy=-16, color="#52636b", fontSize=12).encode(
        x=alt.value(alt.ExprRef(expr="width")), y=alt.value(0), text="referencia:N")
    # Conservar la capa original: Altair puede haber elevado los datos comunes
    # a ella. Aplanar sus hijos descartaría ese conjunto de datos.
    return alt.layer(grafico, regla, rotulo).properties(padding={"top": 35, "left": 12, "right": 12, "bottom": 8})


def _escala_categorica(dominio: list[str]) -> alt.Scale:
    fijos = {
        ASIGNACION_PRODUCTO_PRINCIPAL: "#2a78d6",
        ASIGNACION_CO_PRODUCTO_PRINCIPAL: "#eb6834",
        ASIGNACION_CO_PRODUCTO_SECUNDARIO: "#1baf7a",
        ASIGNACION_RECUPERACION: "#eda100",
        "BLANK": "#2a78d6", "CTK": "#eb6834", "RECUP": "#1baf7a",
    }
    colores = [fijos.get(valor, _PALETTE["gris_claro"]) for valor in dominio]
    return alt.Scale(domain=dominio, range=colores)


_TEXT_MUTED = "#142126"  # tinta neutra -- las etiquetas nunca llevan el color de la serie


def _capa_etiquetas(agregado: pd.DataFrame, x: str, y: str, formato: str, x_tipo: str = "T") -> alt.Chart:
    """Etiqueta de valor sobre cada punto, en tinta neutra (nunca el color de
    la serie) y desplazada arriba del punto para no toparse con la línea."""
    return (
        _chart(agregado)
        .mark_text(dy=-12, fontSize=11, color=_TEXT_MUTED)
        .encode(x=f"{x}:{x_tipo}", y=f"{y}:Q", text=alt.Text(f"{y}_cl_{2 if formato.endswith('2f') else 0}:N"))
    )


def volumen_en_el_tiempo(df: pd.DataFrame, agrupacion: str = "Día") -> alt.Chart:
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
            x=alt.X("periodo:T", axis=_axis_fecha(agrupacion)),
            y=alt.Y("volumen_nominal_m3:Q", title="Volumen Nominal [m³]"),
            tooltip=[alt.Tooltip("periodo:T", title="Fecha", format="%d-%m-%Y"),
                     _tooltip("volumen_nominal_m3", "Volumen Nominal [m³]", 2)],
        )
    )
    etiquetas = _capa_etiquetas(agregado, "periodo", "volumen_nominal_m3", ".2f")
    return (alt.layer(linea, etiquetas) if len(agregado) <= 15 else linea).properties(height=300)


def metros_lineales_en_el_tiempo(df: pd.DataFrame, agrupacion: str = "Día") -> alt.Chart:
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
            x=alt.X("periodo:T", axis=_axis_fecha(agrupacion)),
            y=alt.Y("largo_m:Q", title="Metros Lineales consumidos [m]"),
            tooltip=[alt.Tooltip("periodo:T", title="Fecha", format="%d-%m-%Y"),
                     _tooltip("largo_m", "Metros Lineales consumidos [m]", 2)],
        )
    )
    etiquetas = _capa_etiquetas(agregado, "periodo", "largo_m", ",.0f")
    return (alt.layer(linea, etiquetas) if len(agregado) <= 15 else linea).properties(height=300)


def rendimiento_en_el_tiempo(serie_diaria: pd.DataFrame, referencia: float | None = None) -> alt.Chart:
    """serie_diaria: salida de rendimiento.serie_diaria_rendimiento -- se
    grafica solo la serie 'Total' (rendimiento nominal promedio entre los
    RUN/lotes de cada día), no un promedio ponderado por fila."""
    datos = serie_diaria[serie_diaria["serie"] == "Total"].copy()
    datos["valor_label"] = datos["valor"].map(lambda v: f"{v:.1f}".replace(".", ",")) + " %"

    linea = (
        _chart(datos)
        .mark_line(point=True, strokeWidth=2, color=_PALETTE["destacado"])
        .encode(
            x=alt.X("fecha:T", axis=_axis_fecha("Día")),
            y=alt.Y("valor:Q", title="Rendimiento nominal (%)", scale=_escala_porcentaje(datos, referencia)),
            tooltip=[alt.Tooltip("fecha:T", title="Fecha", format="%d-%m-%Y"),
                     _tooltip("valor", "Rendimiento [%]", 1)],
        )
    )
    etiquetas = (
        _chart(datos)
        .mark_text(dy=-12, fontSize=11, color=_TEXT_MUTED)
        .encode(x="fecha:T", y="valor:Q", text="valor_label:N")
    )
    return _con_referencia(alt.layer(linea, etiquetas) if len(datos) <= 15 else linea, referencia).properties(height=300)


def distribucion_por_dimension(df: pd.DataFrame, dimension: str, metrica: str = "volumen_nominal_m3") -> alt.Chart:
    agregado = (
        df.groupby(dimension, as_index=False)[metrica]
        .sum()
        .sort_values(metrica, ascending=False)
    )
    dominio = agregado[dimension].astype(str).tolist()

    return (
        _chart(agregado)
        .mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
        .encode(
            x=alt.X(f"{metrica}:Q", title="Volumen nominal (m³)"),
            y=alt.Y(f"{dimension}:N", sort="-x", title="Asignación" if dimension == "asignacion" else "Tipo"),
            color=alt.Color(f"{dimension}:N", legend=None, scale=_escala_categorica(dominio)),
            tooltip=[alt.Tooltip(f"{dimension}_etiqueta:N" if dimension == "asignacion" else f"{dimension}:N",
                                 title="Asignación" if dimension == "asignacion" else "Tipo"),
                     _tooltip(metrica, "Volumen nominal (m³)", 2)],
        )
        .properties(height=max(200, 32 * len(agregado)))
    )


def rendimiento_diario(serie_larga: pd.DataFrame, referencia: float | None = None) -> alt.Chart:
    """serie_larga: columnas fecha, serie ('Total'/'Blank'/'CTK'), valor [%].
    Blank y CTK llevan el mismo color que en la distribución por tipo; el
    total va en tinta para distinguirlo de ambos."""
    dominio = ["Total", "Blank", "CTK"]
    escala = alt.Scale(domain=dominio, range=["#142126", "#2a78d6", "#eb6834"])

    grafico = (
        _chart(serie_larga)
        .mark_line(point=True, strokeWidth=2)
        .encode(
            x=alt.X("fecha:T", axis=_axis_fecha("Día")),
            y=alt.Y("valor:Q", title="Rendimiento (%)", scale=_escala_porcentaje(serie_larga, referencia)),
            color=alt.Color("serie:N", title="", scale=escala),
            tooltip=[alt.Tooltip("fecha:T", title="Fecha", format="%d-%m-%Y"), alt.Tooltip("serie_etiqueta:N", title="Serie"),
                     _tooltip("valor", "Rendimiento [%]", 1)],
        )
    )
    return _con_referencia(grafico, referencia).properties(height=350)


def top_escuadrias(df: pd.DataFrame, n: int = 10, metrica: str = "volumen_nominal_m3") -> alt.Chart:
    agregado = (
        df.groupby("escuadria", as_index=False)[metrica]
        .sum()
        .sort_values(metrica, ascending=False)
        .head(n)
    )

    return (
        _chart(agregado)
        .mark_bar(color=_PALETTE["destacado"], cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
        .encode(
            x=alt.X(f"{metrica}:Q", title="Volumen nominal (m³)"),
            y=alt.Y("escuadria:N", sort="-x", title="Escuadría"),
            tooltip=[alt.Tooltip("escuadria:N", title="Escuadría"), _tooltip(metrica, "Volumen nominal (m³)", 2)],
        )
        .properties(height=max(200, 28 * len(agregado)))
    )


def cortes_en_el_tiempo(df: pd.DataFrame, agrupacion: str = "Día") -> alt.Chart:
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
            x=alt.X("periodo:T", axis=_axis_fecha(agrupacion)),
            y=alt.Y("total_cortes:Q", title="Cortes"),
            tooltip=[alt.Tooltip("periodo:T", title="Fecha", format="%d-%m-%Y"),
                     _tooltip("total_cortes", "Cortes", 0)],
        )
    )
    etiquetas = _capa_etiquetas(agregado, "periodo", "total_cortes", ",.0f")
    return (alt.layer(linea, etiquetas) if len(agregado) <= 15 else linea).properties(height=300)


def mix_asignacion_por_escuadria(df: pd.DataFrame, n: int = 12) -> alt.Chart:
    """Barras 100% apiladas: participación de cada Asignación dentro del
    Volumen Nominal de cada Escuadría (las n escuadrías de mayor volumen)."""
    top = (
        df.groupby("escuadria", as_index=False)["volumen_nominal_m3"]
        .sum()
        .sort_values("volumen_nominal_m3", ascending=False)
        .head(n)["escuadria"]
        .tolist()
    )
    agregado = (
        df[df["escuadria"].isin(top)]
        .groupby(["escuadria", "asignacion"], as_index=False)["volumen_nominal_m3"]
        .sum()
    )

    return (
        _chart(agregado)
        .mark_bar()
        .encode(
            x=alt.X("volumen_nominal_m3:Q", title="Participación del volumen nominal (%)", stack="normalize", axis=alt.Axis(format=".0%")),
            y=alt.Y("escuadria:N", sort=top, title="Escuadría"),
            color=alt.Color("asignacion:N", title="Asignación", scale=_COLOR_ASIGNACION),
            order=alt.Order("asignacion:N"),
            tooltip=[
                alt.Tooltip("escuadria:N", title="Escuadría"),
                alt.Tooltip("asignacion_etiqueta:N", title="Asignación"),
                _tooltip("volumen_nominal_m3", "Volumen Nominal [m³]", 2),
            ],
        )
        .properties(height=max(200, 32 * len(top)))
    )


def pareto_destino_recuperacion(df: pd.DataFrame) -> alt.Chart:
    """Volumen Nominal recuperado por Destino Recuperación, de mayor a menor."""
    agregado = (
        df.loc[df["destino_recuperacion"].notna()]
        .groupby("destino_recuperacion", as_index=False)["volumen_nominal_m3"]
        .sum()
        .sort_values("volumen_nominal_m3", ascending=False)
    )

    return (
        _chart(agregado)
        .mark_bar(color=_PALETTE["contexto"], cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
        .encode(
            x=alt.X("volumen_nominal_m3:Q", title="Volumen Nominal [m³]"),
            y=alt.Y("destino_recuperacion:N", sort="-x", title="Destino Recuperación"),
            tooltip=[
                alt.Tooltip("destino_recuperacion:N", title="Destino Recuperación"),
                _tooltip("volumen_nominal_m3", "Volumen Nominal [m³]", 2),
            ],
        )
        .properties(height=max(200, 28 * len(agregado)))
    )


def ranking_operador(df_ranking: pd.DataFrame, metrica: str = "volumen_nominal_m3") -> alt.Chart:
    """df_ranking: salida de kpis.ranking_operador."""
    titulos = {"volumen_nominal_m3": "Volumen Nominal [m³]", "rendimiento_pct": "Rendimiento [%]"}
    agregado = df_ranking.sort_values(metrica, ascending=False)

    return (
        _chart(agregado)
        .mark_bar(color=_PALETTE["destacado"], cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
        .encode(
            x=alt.X(f"{metrica}:Q", title=titulos[metrica]),
            y=alt.Y("operador:N", sort="-x", title="Operador"),
            tooltip=[
                alt.Tooltip("operador:N", title="Operador"),
                _tooltip(metrica, titulos[metrica], 2 if metrica == "volumen_nominal_m3" else 1),
            ],
        )
        .properties(height=max(200, 28 * len(agregado)))
    )


def rendimiento_por_asignacion_diario(serie: pd.DataFrame) -> alt.Chart:
    """serie: salida de rendimiento.serie_diaria_por_asignacion -- comportamiento
    en el tiempo de Producto Principal / Co-Producto Principal / Co-Producto
    Secundario / Recuperación."""
    return (
        _chart(serie)
        .mark_line(point=True, strokeWidth=2)
        .encode(
            x=alt.X("fecha:T", axis=_axis_fecha("Día")),
            y=alt.Y("valor:Q", title="Rendimiento (%)", scale=_escala_porcentaje(serie)),
            color=alt.Color("asignacion:N", title="Asignación", scale=_COLOR_ASIGNACION),
            tooltip=[
                alt.Tooltip("fecha:T", title="Fecha", format="%d-%m-%Y"),
                alt.Tooltip("asignacion_etiqueta:N", title="Asignación"),
                _tooltip("valor", "Rendimiento [%]", 1),
            ],
        )
        .properties(height=350)
    )


def rendimiento_real_vs_meta(serie_real: pd.DataFrame, meta_pct: float, agrupacion: str = "Día") -> alt.Chart:
    """Mismos valores y referencia; una banda por fecha disponible, sin días vacíos."""
    real = serie_real.sort_values("periodo").copy()
    real["periodo_eje"] = pd.to_datetime(real["periodo"]).dt.strftime("%Y-%m-%d")
    real["estado"] = real["valor"].map(lambda v: "Cumple" if v >= meta_pct else "Bajo la meta")
    periodos = real["periodo_eje"].tolist()
    salto = max(1, math.ceil(len(periodos) / 10))
    expresion = {"Semana": _LABEL_EXPR_SEMANA, "Mes": _LABEL_EXPR_MES}.get(agrupacion, _LABEL_EXPR_DIA)
    expresion = expresion.replace("datum.value", "toDate(datum.value + 'T12:00:00')")
    base = _chart(real).encode(
        x=alt.X("periodo_eje:O", sort=periodos,
                scale=alt.Scale(paddingInner=.22, paddingOuter=.35),
                axis=alt.Axis(title=None, labelExpr=expresion, labelAngle=0,
                              values=periodos[::salto], labelOverlap="greedy", grid=False)),
        y=alt.Y("valor:Q", title="Rendimiento (%)", scale=alt.Scale(zero=True)),
    )
    barras = base.mark_bar(cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(
        color=alt.Color("estado:N", title=None, scale=alt.Scale(
            domain=["Cumple", "Bajo la meta"], range=[_PALETTE["cumple"], _PALETTE["bajo_meta"]])),
        tooltip=[alt.Tooltip("periodo:T", title="Fecha", format="%d-%m-%Y"),
                 _tooltip("valor", "Rendimiento real (%)", 1), alt.Tooltip("estado:N", title="Estado")],
    )
    if len(real) <= 15:
        etiquetas = base.mark_text(dy=-10, fontSize=12).encode(text="valor_cl_1:N")
        barras = alt.layer(barras, etiquetas)
    return _con_referencia(barras, meta_pct).properties(height=350)
