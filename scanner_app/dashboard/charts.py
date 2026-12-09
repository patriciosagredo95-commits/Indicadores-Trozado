"""Gráficos de Glover con paleta común y etiquetas numéricas chilenas."""

import altair as alt
import pandas as pd

from scanner_app.config import (
    ASIGNACION_CO_PRODUCTO_PRINCIPAL,
    ASIGNACION_CO_PRODUCTO_SECUNDARIO,
    ASIGNACION_PRODUCTO_PRINCIPAL,
    ASIGNACION_RECUPERACION,
)
from scanner_app.dashboard.rendimiento import agrupar_periodo

# Rojo extraído del logo; contexto en grises y azul petróleo.
_PALETTE = {
    "destacado": "#DD0000", "contexto": "#567985",
    "gris": "#66717C", "gris_claro": "#9CA6AD",
}
# Color fijo por asignación, independiente del orden o los filtros.
_COLOR_ASIGNACION = alt.Scale(
    domain=[
        ASIGNACION_PRODUCTO_PRINCIPAL,
        ASIGNACION_CO_PRODUCTO_PRINCIPAL,
        ASIGNACION_CO_PRODUCTO_SECUNDARIO,
        ASIGNACION_RECUPERACION,
    ],
    range=[_PALETTE["destacado"], _PALETTE["gris"], _PALETTE["contexto"], _PALETTE["gris_claro"]],
)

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
    for columna in datos.select_dtypes(include="number").columns:
        for decimales in (0, 1, 2):
            datos[f"{columna}_cl_{decimales}"] = datos[columna].map(lambda v: numero(v, decimales))
    return alt.Chart(datos)


def _tooltip(campo, titulo, decimales=1):
    return alt.Tooltip(f"{campo}_cl_{decimales}:N", title=titulo)


def presentar(grafico):
    # Vega-Lite no expone formatLocale en st.altair_chart. La expresión de
    # los ejes y los campos de texto de tooltips usan separadores chilenos.
    expresion = "isNumber(datum.value) ? replace(replace(replace(datum.label, /,/g, ' '), '.', ','), / /g, '.') : datum.label"
    return (grafico.configure_view(stroke=None)
            .configure_axis(labelColor="#66717C", titleColor="#30343B", gridColor="#ECEEF0", labelExpr=expresion, format=",.2~f")
            .configure_legend(orient="bottom", title=None, labelColor="#30343B")
            .configure(background="#FFFFFF"))


def _axis_fecha(agrupacion: str = "Día") -> alt.Axis:
    label_expr = {"Semana": _LABEL_EXPR_SEMANA, "Mes": _LABEL_EXPR_MES}.get(agrupacion, _LABEL_EXPR_DIA)
    return alt.Axis(title="Fecha", labelExpr=label_expr)


def _escala_categorica(dominio: list[str]) -> alt.Scale:
    fijos = {
        ASIGNACION_PRODUCTO_PRINCIPAL: _PALETTE["destacado"],
        ASIGNACION_CO_PRODUCTO_PRINCIPAL: _PALETTE["gris"],
        ASIGNACION_CO_PRODUCTO_SECUNDARIO: _PALETTE["contexto"],
        ASIGNACION_RECUPERACION: _PALETTE["gris_claro"],
        "BLANK": _PALETTE["destacado"], "CTK": _PALETTE["contexto"], "RECUP": _PALETTE["gris"],
    }
    colores = [fijos.get(valor, _PALETTE["gris_claro"]) for valor in dominio]
    return alt.Scale(domain=dominio, range=colores)


_TEXT_MUTED = "#44474d"  # tinta neutra -- las etiquetas nunca llevan el color de la serie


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
    importar el filtro 'Incluir corridas de Rechazo' del sidebar (ese filtro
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
    importar el filtro 'Incluir corridas de Rechazo' del sidebar (ese filtro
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


def rendimiento_en_el_tiempo(serie_diaria: pd.DataFrame) -> alt.Chart:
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
            y=alt.Y("valor:Q", title="Rendimiento Total Nominal [%]"),
            tooltip=[alt.Tooltip("fecha:T", title="Fecha", format="%d-%m-%Y"),
                     _tooltip("valor", "Rendimiento [%]", 1)],
        )
    )
    etiquetas = (
        _chart(datos)
        .mark_text(dy=-12, fontSize=11, color=_TEXT_MUTED)
        .encode(x="fecha:T", y="valor:Q", text="valor_label:N")
    )
    return (alt.layer(linea, etiquetas) if len(datos) <= 15 else linea).properties(height=300)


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
            tooltip=[alt.Tooltip(f"{dimension}:N", title="Asignación" if dimension == "asignacion" else "Tipo"), _tooltip(metrica, "Volumen nominal (m³)", 2)],
        )
        .properties(height=max(200, 32 * len(agregado)))
    )


def rendimiento_diario(serie_larga: pd.DataFrame) -> alt.Chart:
    """serie_larga: columnas fecha, serie ('Total'/'Turno 1'/'Turno 2'/'Turno 3'),
    valor [%]. Total en rojo (como en el reporte de referencia), turnos en azul/naranja/aqua."""
    dominio = ["Total", "Turno 1", "Turno 2", "Turno 3"]
    escala = alt.Scale(
        domain=dominio, range=[_PALETTE["destacado"], _PALETTE["contexto"], _PALETTE["gris"], _PALETTE["gris_claro"]]
    )

    return (
        _chart(serie_larga)
        .mark_line(point=True, strokeWidth=2)
        .encode(
            x=alt.X("fecha:T", axis=_axis_fecha("Día")),
            y=alt.Y("valor:Q", title="Rendimiento [%]"),
            color=alt.Color("serie:N", title="", scale=escala),
            tooltip=[alt.Tooltip("fecha:T", title="Fecha", format="%d-%m-%Y"), alt.Tooltip("serie:N", title="Serie"),
                     _tooltip("valor", "Rendimiento [%]", 1)],
        )
        .properties(height=350)
    )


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
        .mark_line(point=True, strokeWidth=2, color=_PALETTE["gris"])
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
            x=alt.X("volumen_nominal_m3:Q", title="Participación del Volumen Nominal", stack="normalize", axis=alt.Axis(format="%")),
            y=alt.Y("escuadria:N", sort=top, title="Escuadría"),
            color=alt.Color("asignacion:N", title="Asignación", scale=_COLOR_ASIGNACION),
            order=alt.Order("asignacion:N"),
            tooltip=[
                alt.Tooltip("escuadria:N", title="Escuadría"),
                alt.Tooltip("asignacion:N", title="Asignación"),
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
        .mark_bar(color=_PALETTE["gris_claro"], cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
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
            y=alt.Y("valor:Q", title="Rendimiento [%]"),
            color=alt.Color("asignacion:N", title="Asignación", scale=_COLOR_ASIGNACION),
            tooltip=[
                alt.Tooltip("fecha:T", title="Fecha", format="%d-%m-%Y"),
                alt.Tooltip("asignacion:N", title="Asignación"),
                _tooltip("valor", "Rendimiento [%]", 1),
            ],
        )
        .properties(height=350)
    )


_ESCALA_REAL_VS_META = alt.Scale(domain=["Rendimiento Real", "Rendimiento Meta"], range=[_PALETTE["contexto"], _PALETTE["destacado"]])


def rendimiento_real_vs_meta(serie_real: pd.DataFrame, meta_pct: float, agrupacion: str = "Día") -> alt.Chart:
    """serie_real: salida de rendimiento.serie_periodo_rendimiento (columnas
    periodo, valor) -- Rendimiento Real por período. meta_pct: rendimiento
    nominal promedio histórico de la escuadria seleccionada, calculado sobre
    TODOS los datos disponibles -- por eso se dibuja como una línea de
    referencia constante (mark_rule), no como una serie por período."""
    real = serie_real.assign(serie="Rendimiento Real")
    linea_real = (
        _chart(real)
        .mark_line(point=True, strokeWidth=2)
        .encode(
            x=alt.X("periodo:T", axis=_axis_fecha(agrupacion)),
            y=alt.Y("valor:Q", title="Rendimiento [%]"),
            color=alt.Color("serie:N", title="", scale=_ESCALA_REAL_VS_META),
            tooltip=[alt.Tooltip("periodo:T", title="Fecha", format="%d-%m-%Y"),
                     _tooltip("valor", "Rendimiento Real [%]", 1)],
        )
    )

    meta = pd.DataFrame({"valor": [meta_pct], "serie": ["Rendimiento Meta"]})
    linea_meta = (
        _chart(meta)
        .mark_rule(strokeWidth=2, strokeDash=[6, 4])
        .encode(
            y="valor:Q",
            color=alt.Color("serie:N", scale=_ESCALA_REAL_VS_META),
            tooltip=[_tooltip("valor", "Rendimiento Meta [%]", 1)],
        )
    )

    return alt.layer(linea_real, linea_meta).properties(height=350)
