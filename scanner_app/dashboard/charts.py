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
from scanner_app.dashboard.rendimiento import agrupar_periodo, resumen_diario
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
    """Etiquetas con halo, salvo las barras apiladas: texto dentro del segmento."""
    spec = grafico.to_dict()

    def agregar(nodo):
        marca = nodo.get("mark", {})
        tipo = marca if isinstance(marca, str) else marca.get("type")
        if tipo in {"line", "bar"}:
            encoding = nodo.pop("encoding")
            horizontal = tipo == "bar" and encoding.get("x", {}).get("type") == "quantitative"
            apilada = tipo == "bar" and encoding.get("y2", {}).get("field") == "_inicio"
            eje = encoding["x" if horizontal else "y"]
            campo = "_porcentaje" if apilada else eje["field"]
            sufijo = "_pct" if "%" in eje.get("title", "") else ""
            texto = deepcopy(encoding)
            texto.pop("color", None)
            texto.pop("order", None)
            texto.pop("tooltip", None)
            texto["text"] = {"field": f"{campo}{sufijo}_cl_0", "type": "nominal"}
            estilo = dict(type="text", color="#142126", fontSize=11)
            estilo.update(dict(align="left", baseline="middle", dx=6) if horizontal else dict(dy=-10))
            filtro = []
            if apilada:
                texto.pop("y2")
                texto["y"]["field"] = "_centro"
                texto["color"] = {"value": {"expr": "datum._color_texto"}}
                texto["text"]["field"] = "_porcentaje_cl_0"
                texto.pop("opacity", None)
                ancho = marca["width"]["expr"]
                estilo.update(dy=0, baseline="middle", fontSize=11, clip=True,
                              opacity={"expr": f"({ancho}) >= 18 ? 1 : 0"})
                filtro = [{"filter": "datum._porcentaje >= 10"}]
            # Conservar el nombre de la vista donde se captura la selección.
            nombre = nodo.pop("name", None)
            parametros = nodo.pop("params", None)
            if parametros:
                nombre = nombre or "vista_marca"
                nodo["params"] = [dict(p, views=[nombre]) if "select" in p else p for p in parametros]
            nodo["layer"] = [
                {"mark": nodo.pop("mark"), "encoding": encoding, **({"name": nombre} if nombre else {})},
            ]
            if not apilada:
                nodo["layer"].append({"mark": dict(estilo, stroke="#ffffff", strokeWidth=3),
                                      "encoding": deepcopy(texto)})
            nodo["layer"].append({"mark": estilo, "encoding": texto, **({"transform": filtro} if filtro else {})})
        else:
            for capa in nodo.get("layer", []):
                agregar(capa)

    agregar(spec)
    return alt.LayerChart.from_dict(spec)


def presentar(grafico):
    # Retirar títulos dentro de los ejes, conservando la unidad como rótulo
    # horizontal. El locale formatea las cifras una sola vez, sin reemplazos.
    spec = grafico.to_dict(validate=False)
    if spec.get("padding") == _PADDING_DIARIO:
        # Autosize mide los rótulos externos: reservar el mismo límite en todas las filas.
        cabecera = {c: spec.pop(c) for c in ("$schema", "datasets", "config", "height", "padding", "params") if c in spec}
        if "mark" in spec:
            spec.setdefault("name", "datos_diarios")
            for parametro in cabecera.get("params", []):
                if "select" in parametro:
                    parametro.setdefault("views", [spec["name"]])
        margen = dict(name="margen_diario", data={"values": [{}]},
                      mark=dict(type="point", size=0, opacity=0, strokeWidth=0, filled=True, aria=False),
                      encoding={"x": {"value": {"expr": "width + 80"}}, "y": {"value": 0}})
        spec = dict(**cabecera, layer=[spec, margen])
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
            columnas = [c for c in df if not c.startswith("_") and "_cl_" not in c and c != "valor_label"
                        and not c.endswith(("_etiqueta", "_eje"))]
            if columnas:
                yield df[columnas].drop_duplicates().reset_index(drop=True)
        for capa in nodo.get("layer", []):
            yield from recorrer(capa)
    yield from recorrer(spec)


_DIAS_ES = "['do','lu','ma','mi','ju','vi','sá']"
_LABEL_DIA = f"[{_DIAS_ES}[utcday(toDate(datum.value))], utcFormat(toDate(datum.value), '%d/%m')]"


def _axis_fecha(agrupacion: str = "Día", *, mostrar=True) -> alt.Axis:
    expresion = "utcFormat(toDate(datum.value), '%m/%Y')" if agrupacion == "Mes" else _LABEL_DIA
    return alt.Axis(title=None, labelExpr=expresion, grid=False, labelAngle=0,
                    labelOverlap="greedy", labelLineHeight=14, labels=mostrar, ticks=False)


def _datos_diarios(datos, campo="fecha"):
    # La banda conserva texto ISO. La ficha también usa texto, sin parseo local.
    datos = datos.copy()
    fechas = pd.to_datetime(datos[campo])
    datos[campo] = fechas.dt.strftime("%Y-%m-%d")
    datos["_fecha_tooltip"] = fechas.dt.strftime("%d-%m-%Y")
    return datos


def _tooltip_fecha():
    return alt.Tooltip("_fecha_tooltip:N", title="Fecha")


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


def _con_referencia(grafico, referencia, rotulo="Referencia", unidad="%"):
    """Línea recortada y rótulo de dos líneas en el margen derecho común."""
    from scanner_app.dashboard.ui import numero

    if referencia is None or pd.isna(referencia) or not math.isfinite(referencia):
        return grafico
    valor_formateado = numero(referencia) + (f" {unidad}" if unidad else "")
    datos = pd.DataFrame({"valor": [referencia], "referencia": [rotulo], "_referencia_valor": [valor_formateado]})
    base = _chart(datos)
    regla = base.mark_rule(color="#7d8b91", strokeWidth=1.5, strokeDash=[6, 4], clip=True).encode(
        y=alt.Y("valor:Q", axis=_eje_y()))
    texto = base.mark_text(align="left", baseline="middle", color="#52636b", fontSize=11).encode(
        x=alt.value(alt.ExprRef(expr="width + 8")), y="valor:Q")
    nombre = texto.mark_text(align="left", baseline="middle", color="#52636b", fontSize=11, dy=-7).encode(text="referencia:N")
    etiqueta_valor = texto.mark_text(align="left", baseline="middle", color="#52636b", fontSize=11, dy=7).encode(text="_referencia_valor:N")
    return alt.layer(regla, grafico, nombre, etiqueta_valor).properties(padding=_PADDING_DIARIO)


def _escala_fecha(dominio_fechas=None):
    dominio = [pd.Timestamp(f).strftime("%Y-%m-%d") for f in dominio_fechas] if dominio_fechas is not None else alt.Undefined
    return alt.Scale(type="band", domain=dominio, paddingInner=.2, paddingOuter=.1)


def _eje_y():
    # Mismo espacio en píxeles para alinear los trazados apilados en Inicio.
    return alt.Axis(minExtent=70, maxExtent=70)


# Mismo margen en todos los gráficos diarios de Inicio, para que las fechas calcen.
_PADDING_DIARIO = {"top": 18, "left": 12, "right": 80, "bottom": 8}


def _dominio_barras(datos, campo, dominio_fechas):
    fechas = dominio_fechas if dominio_fechas is not None else datos[campo]
    return sorted({pd.Timestamp(f).strftime("%Y-%m-%d") for f in fechas})


def _ancho_barra():
    return alt.ExprRef(expr="min(24, bandwidth('x') * 0.7)")


def _barras_periodo(agregado, campo, titulo, agrupacion, dominio_fechas, *, mostrar_fechas=True):
    dominio = _dominio_barras(agregado, "periodo", dominio_fechas)
    hover = alt.selection_point(name=f"barra_{campo}", fields=["periodo"], on="pointerover", clear="pointerout", empty=False)
    tooltips = [_tooltip_fecha()]
    for columna, etiqueta in (("volumen_nominal_m3", "Volumen (m³)"), ("total_cortes", "Cortes"),
                              ("largo_m", "Metros lineales (m)"), ("num_runs", "N.º RUN")):
        if columna in agregado:
            tooltips.append(_tooltip(columna, etiqueta))
    barras = (_chart(_datos_diarios(agregado, "periodo"))
              .mark_bar(color=_PALETTE["destacado"], width=_ancho_barra(),
                        cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
              .add_params(hover)
              .encode(
                  x=alt.X("periodo:O", bandPosition=.5, axis=_axis_fecha(agrupacion, mostrar=mostrar_fechas), scale=_escala_fecha(dominio)),
                  y=alt.Y(f"{campo}:Q", title=titulo, axis=_eje_y(), scale=alt.Scale(zero=True), stack=None),
                  opacity=alt.condition(hover, alt.value(.85), alt.value(1)), tooltip=tooltips))
    unidad = {"volumen_nominal_m3": "m³", "largo_m": "m"}.get(campo, "")
    return _con_referencia(barras, agregado[campo].mean(), "Promedio", unidad).properties(
        height=170, padding=_PADDING_DIARIO)


def produccion_diaria(resumen, campo, *, dominio_fechas=None, mostrar_fechas=True):
    titulos = {"volumen_nominal_m3": "Volumen (m³)", "total_cortes": "Cortes", "largo_m": "Metros lineales consumidos (m)"}
    columnas = [c for c in ("fecha", "volumen_nominal_m3", "total_cortes", "largo_m", "num_runs") if c in resumen]
    datos = resumen[columnas].rename(columns={"fecha": "periodo"})
    return _barras_periodo(datos, campo, titulos[campo], "Día", dominio_fechas, mostrar_fechas=mostrar_fechas)


def volumen_en_el_tiempo(df: pd.DataFrame, agrupacion: str = "Día", *, dominio_fechas=None) -> alt.Chart:
    """Volumen de producción; excluye siempre las corridas de rechazo."""
    if agrupacion == "Día":
        return produccion_diaria(resumen_diario(df), "volumen_nominal_m3", dominio_fechas=dominio_fechas)
    datos = df[~df["es_rechazo"]].copy()
    datos["periodo"] = agrupar_periodo(datos, agrupacion)
    agregado = datos.groupby("periodo", as_index=False).agg(
        volumen_nominal_m3=("volumen_nominal_m3", "sum"), num_runs=("run_id", "nunique"))
    return _barras_periodo(agregado, "volumen_nominal_m3", "Volumen (m³)", agrupacion, dominio_fechas)


def metros_lineales_en_el_tiempo(df: pd.DataFrame, agrupacion: str = "Día", *, dominio_fechas=None) -> alt.Chart:
    """Largo consumido en producción; excluye siempre las corridas de rechazo."""
    if agrupacion == "Día":
        return produccion_diaria(resumen_diario(df), "largo_m", dominio_fechas=dominio_fechas)
    datos = df[~df["es_rechazo"]].copy()
    datos["periodo"] = agrupar_periodo(datos, agrupacion)
    agregado = datos.groupby("periodo", as_index=False).agg(
        largo_m=("largo_m", "sum"), num_runs=("run_id", "nunique"))
    return _barras_periodo(agregado, "largo_m", "Metros lineales consumidos (m)", agrupacion, dominio_fechas)


def _con_tooltip_diario(lineas, base, campos, tooltips, nombre, puntos=None):
    """Una captura por fecha, con Voronoi sobre X para cubrir todo el alto."""
    hover = alt.selection_point(name=f"dia_{nombre}", fields=["fecha"], nearest=True,
                                on="pointermove", clear="view:pointerleave", toggle=False, empty=False)
    diario = base.transform_aggregate(groupby=["fecha", "_fecha_tooltip", *campos])
    captura = (diario.mark_point(opacity=0, size=64)
               .encode(x=lineas.encoding["x"], tooltip=tooltips)
               .add_params(hover).properties(name=f"captura_{nombre}"))
    regla = (diario.mark_rule(color="#9aa7ab", strokeWidth=1)
             .encode(x=lineas.encoding["x"])
             .transform_filter(hover))
    if nombre == "asignacion":
        # Conservar el clic en las curvas y sus puntos.
        puntos = (lineas.mark_point(filled=True, size=64).encode(tooltip=tooltips)
                  .properties(name="puntos_asignacion", params=[]))
        # Un solo parámetro escucha los clics en el ámbito común de ambas capas.
        return alt.layer(regla, captura, lineas, puntos)
    return alt.layer(lineas, puntos, regla, captura) if puntos is not None else alt.layer(lineas, regla, captura)


def rendimiento_diario(serie_larga: pd.DataFrame, referencia: float | None = None,
                       rotulo: str = "Referencia", *, dominio_fechas=None, mostrar_fechas=False) -> alt.Chart:
    """Total y puntos bajo meta; la mezcla se muestra en otra fila de la tarjeta."""
    if "rendimiento_total" in serie_larga:
        total = serie_larga.copy()
    else:
        total = serie_larga[serie_larga["serie"] == "Total"].rename(columns={"valor": "rendimiento_total"}).copy()
    campos = [c for c in ("fecha", "rendimiento_total", "block", "ctk", "volumen_nominal_m3", "num_runs") if c in total]
    datos = total[campos].copy()
    tooltips = [_tooltip_fecha(), _tooltip("rendimiento_total", "Rendimiento total (%)", 1)]
    tiene_meta = referencia is not None and pd.notna(referencia) and math.isfinite(referencia)
    if tiene_meta:
        from scanner_app.dashboard.ui import delta

        datos["diferencia_meta"] = datos["rendimiento_total"] - referencia
        datos["_diferencia_meta"] = datos["diferencia_meta"].map(
            lambda v: delta(v, 0, "pp", decimales=1).replace("-", "−"))
        tooltips.append(alt.Tooltip("_diferencia_meta:N", title="Diferencia con la meta (pp)"))
    for campo, titulo in (("block", "Block (%)"), ("ctk", "CTK (%)"),
                          ("volumen_nominal_m3", "Volumen (m³)"), ("num_runs", "N.º RUN")):
        if campo in datos:
            tooltips.append(_tooltip(campo, titulo, 1 if campo in {"block", "ctk"} else 0))
    dominio = _dominio_barras(datos, "fecha", dominio_fechas)
    base = _chart(_datos_diarios(datos))
    linea = base.mark_line(strokeWidth=2, color="#142126").encode(
        x=alt.X("fecha:O", bandPosition=.5, axis=_axis_fecha(mostrar=mostrar_fechas), scale=_escala_fecha(dominio)),
        y=alt.Y("rendimiento_total:Q", title="Rendimiento (%)", axis=_eje_y(),
                scale=_escala_porcentaje(total.rename(columns={"rendimiento_total": "valor"}), referencia)))
    # Opacidad 1: Vega-Lite deja los puntos al 0,7 por defecto y se ven desteñidos.
    puntos = base.mark_point(filled=True, size=64, color="#142126", opacity=1).encode(x=linea.encoding["x"], y=linea.encoding["y"])
    if tiene_meta:
        puntos = puntos.encode(color=alt.condition(alt.datum.rendimiento_total < referencia,
                                                   alt.value("#d03b3b"), alt.value("#142126")))
    grafico = _con_tooltip_diario(linea, base, [t.to_dict()["field"] for t in tooltips[1:]], tooltips, "rendimiento", puntos)
    return _con_referencia(grafico, referencia, rotulo).properties(height=240, padding=_PADDING_DIARIO)


_MEZCLA = ["CTK", "Block", "Recuperación"]
_COLORES_MEZCLA = ["#eb6834", "#2a78d6", "#eda100"]
_ALTO_APILADAS = 280


def _segmentos_apilados(datos, campos, etiquetas, colores):
    segmentos = []
    inicio = pd.Series(0., index=datos.index)
    for campo, etiqueta, color in zip(campos, etiquetas, colores):
        segmentos.append(datos.assign(_segmento=etiqueta, _porcentaje=datos[campo],
                                      _inicio=inicio, _fin=inicio + datos[campo], _centro=inicio + datos[campo] / 2,
                                      _color_texto="#ffffff" if color == "#2a78d6" else "#142126"))
        inicio = inicio + datos[campo]
    return pd.concat(segmentos, ignore_index=True)


def _barras_apiladas(datos, etiquetas, colores, titulo, dominio_fechas, tooltips):
    return (_chart(_datos_diarios(datos)).mark_bar(width=_ancho_barra(), stroke="#ffffff", strokeWidth=2, clip=True)
            .encode(
                x=alt.X("fecha:O", bandPosition=.5, axis=_axis_fecha(), scale=_escala_fecha(dominio_fechas)),
                y=alt.Y("_fin:Q", title=titulo, axis=_eje_y(), scale=alt.Scale(domain=[0, 100], nice=False)),
                y2=alt.Y2("_inicio:Q"),
                color=alt.Color("_segmento:N", scale=alt.Scale(domain=etiquetas, range=colores), sort=etiquetas),
                tooltip=tooltips,
            ).properties(height=_ALTO_APILADAS, padding=_PADDING_DIARIO))


def mezcla_diaria(df: pd.DataFrame, *, dominio_fechas=None) -> alt.Chart:
    serie = df if "rendimiento_total" in df else resumen_diario(df)
    datos = serie.loc[serie["volumen_dia_m3"] > 0,
                      ["fecha", "ctk", "block", "recuperacion", "volumen_dia_m3", "num_runs"]]
    datos = datos.rename(columns={"volumen_dia_m3": "volumen_nominal_m3"})
    campos = ["ctk", "block", "recuperacion"]
    largo = _segmentos_apilados(datos, campos, _MEZCLA, _COLORES_MEZCLA)
    dominio = _dominio_barras(serie, "fecha", dominio_fechas)
    tooltips = [_tooltip_fecha(), *[_tooltip(c, t + " (%)", 1) for c, t in zip(campos, _MEZCLA)],
                _tooltip("volumen_nominal_m3", "Volumen (m³)"), _tooltip("num_runs", "N.º RUN")]
    hover = alt.selection_point(name="segmento_mezcla", fields=["fecha", "_segmento"], on="pointerover", clear="pointerout", empty=False)
    return (_barras_apiladas(largo, _MEZCLA, _COLORES_MEZCLA, "Parte del volumen (%)", dominio, tooltips)
            .add_params(hover).encode(opacity=alt.condition(hover, alt.value(.85), alt.value(1))))


def cortes_en_el_tiempo(df: pd.DataFrame, agrupacion: str = "Día", *, dominio_fechas=None) -> alt.Chart:
    """total_cortes es por RUN: deduplicar antes de sumar los períodos."""
    if agrupacion == "Día":
        return produccion_diaria(resumen_diario(df), "total_cortes", dominio_fechas=dominio_fechas)
    datos = df.dropna(subset=["run_id", "total_cortes"]).drop_duplicates("run_id").copy()
    datos["periodo"] = agrupar_periodo(datos, agrupacion)
    agregado = datos.groupby("periodo", as_index=False).agg(
        total_cortes=("total_cortes", "sum"), num_runs=("run_id", "nunique"))
    return _barras_periodo(agregado, "total_cortes", "Cortes", agrupacion, dominio_fechas)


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
    """Curvas seleccionables y una sola ficha con las cuatro asignaciones."""
    seleccion = alt.selection_point(name="asignacion_destacada", fields=["asignacion"], bind="legend",
                                    on="click[event.item && event.item.datum && event.item.datum.asignacion]", clear="dblclick", toggle="event.shiftKey")
    from scanner_app.dashboard.ui import numero

    def ficha(fila):
        porcentaje = f"{numero(fila['valor'], 1)} %" if pd.notna(fila["valor"]) else "—"
        productos = fila.get("productos")
        if isinstance(productos, str):
            productos = productos.strip()
            if productos and productos not in {"—", "Sin productos en el período."}:
                return f"{porcentaje} — {productos}"
        return porcentaje

    campos = [f"_asignacion_{i}" for i in range(4)]
    fichas = serie.assign(_ficha=[ficha(fila) for fila in serie.to_dict("records")])
    diario = (fichas.pivot(index="fecha", columns="asignacion", values="_ficha")
              .reindex(columns=_COLOR_ASIGNACION.domain).astype(object).fillna("—"))
    diario.columns = campos
    datos = serie.merge(diario, on="fecha", how="left")
    dominio = _dominio_barras(datos, "fecha", dominio_fechas)
    base = _chart(_datos_diarios(datos))
    linea = (base.mark_line(strokeWidth=2)
             .add_params(seleccion)
             .encode(
                 opacity=alt.condition(seleccion, alt.value(1), alt.value(.12)),
                 x=alt.X("fecha:O", bandPosition=.5, axis=_axis_fecha(), scale=_escala_fecha(dominio)),
                 y=alt.Y("valor:Q", title="Rendimiento (%)", axis=_eje_y(), scale=_escala_porcentaje(serie)),
                 color=alt.Color("asignacion:N", title="Asignación", scale=_COLOR_ASIGNACION),
             ).properties(name="curvas_asignacion"))
    tooltips = [_tooltip_fecha(),
                *[alt.Tooltip(f"{campo}:N", title=_ETIQUETAS[a]) for campo, a in zip(campos, _COLOR_ASIGNACION.domain)]]
    return _con_tooltip_diario(linea, base, [t.to_dict()["field"] for t in tooltips[1:]], tooltips, "asignacion").properties(
        height=350, padding=_PADDING_DIARIO)
