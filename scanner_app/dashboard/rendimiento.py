"""Cálculo del 'Rendimiento' al estilo del reporte de referencia
('Reporte Scanner a la fecha.xlsx', hoja 'Dashboard Escuadria'/'Analisis Mes').

Fórmulas reconstruidas a partir de las fórmulas reales del Excel (GETPIVOTDATA
y AVERAGE sobre pivots):

- Rendimiento Total/Turno = promedio, entre todos los RUN, de la SUMA de
  Volumen Nominal [%] de ese RUN (las filas incluidas de un mismo RUN suman
  ~100% de su propio volumen nominal). Los RUN sin filas de la categoría
  cuentan como 0 (no se excluyen del promedio) -- así reproduce el
  comportamiento de un pivot con AVERAGE sobre una columna de SUMIFS.
  IMPORTANTE: la unidad de "lote" es el RUN (run_id), no la combinación
  (Fecha, Turno, Escuadria) -- dos RUN distintos pueden compartir esa misma
  combinación (ej. dos cargas separadas el mismo día/turno/escuadria), y
  sumar sus % antes de promediar da un "rendimiento" que supera el 100%.
- Rendimiento a Block/CTK = % del Volumen Nominal total atribuible a ese Tipo
  (Block = código interno BLANK, prefijo BL; en pantalla siempre «Block»)
  (fracción simple, no promedio por RUN).
- Rendimiento por Asignación = igual método que Total/Turno, pero filtrando a
  esa Asignación antes de sumar por RUN.
"""

import re
from dataclasses import dataclass

import pandas as pd

from scanner_app.dashboard.nombres import unificar_nombres

from scanner_app.config import (
    ASIGNACION_CO_PRODUCTO_PRINCIPAL,
    ASIGNACION_CO_PRODUCTO_SECUNDARIO,
    ASIGNACION_PRODUCTO_PRINCIPAL,
    ASIGNACION_RECUPERACION,
)


@dataclass
class RendimientoMensual:
    total: float
    turno_1: float
    turno_2: float
    turno_3: float
    blank: float
    ctk: float
    producto_principal: float
    co_producto_principal: float
    co_producto_secundario: float
    recuperacion: float


def promedio_por_lote(
    df: pd.DataFrame,
    agrupar_por: tuple[str, ...] = ("run_id",),
    filtro_col: str | None = None,
    filtro_val: str | None = None,
) -> float:
    """Promedio, entre todos los RUN presentes en `df`, de la SUMA de
    Volumen Nominal [%] de ese RUN (o de la porción filtrada por
    filtro_col/filtro_val). `agrupar_por` por defecto es ("run_id",) -- cada
    RUN es un lote; no cambiar a columnas como (fecha, turno, escuadria), que
    no identifican un RUN de forma única (ver docstring del módulo)."""
    if df.empty:
        return 0.0
    agrupar_por = [c for c in agrupar_por if c in df.columns]
    todos_lotes = list(df.groupby(agrupar_por).groups.keys())
    datos = df if filtro_col is None else df[df[filtro_col] == filtro_val]
    suma_por_lote = datos.groupby(agrupar_por)["volumen_nominal_pct"].sum()
    suma_por_lote = suma_por_lote.reindex(todos_lotes, fill_value=0)
    return float(suma_por_lote.mean() * 100) if len(suma_por_lote) else 0.0


def porcentaje_del_volumen(df: pd.DataFrame, columna: str, valor: str) -> float:
    """% del Volumen Nominal total de `df` atribuible a `columna == valor`
    (fracción simple, no promedio por RUN): método de Rendimiento a Block/CTK."""
    vol_total = float(df["volumen_nominal_m3"].sum()) if not df.empty else 0.0
    if vol_total <= 0:
        return 0.0
    return float(df.loc[df[columna] == valor, "volumen_nominal_m3"].sum() / vol_total * 100)


def calcular_rendimiento_mensual(df: pd.DataFrame) -> RendimientoMensual:
    if df.empty:
        return RendimientoMensual(*([0.0] * 11))

    def pct_del_volumen(columna: str, valor: str) -> float:
        return porcentaje_del_volumen(df, columna, valor)

    return RendimientoMensual(
        total=promedio_por_lote(df),
        turno_1=promedio_por_lote(df[df["turno"] == 1]),
        turno_2=promedio_por_lote(df[df["turno"] == 2]),
        turno_3=promedio_por_lote(df[df["turno"] == 3]),
        blank=pct_del_volumen("tipo", "BLANK"),
        ctk=pct_del_volumen("tipo", "CTK"),
        producto_principal=promedio_por_lote(df, filtro_col="asignacion", filtro_val=ASIGNACION_PRODUCTO_PRINCIPAL),
        co_producto_principal=promedio_por_lote(df, filtro_col="asignacion", filtro_val=ASIGNACION_CO_PRODUCTO_PRINCIPAL),
        co_producto_secundario=promedio_por_lote(df, filtro_col="asignacion", filtro_val=ASIGNACION_CO_PRODUCTO_SECUNDARIO),
        recuperacion=promedio_por_lote(df, filtro_col="asignacion", filtro_val=ASIGNACION_RECUPERACION),
    )


_ESCUADRIA = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*x\s*(\d+(?:[.,]\d+)?)\s*$", re.IGNORECASE)
_ESPESOR_DELGADO_MAX_MM = 25


def orden_escuadria(escuadria) -> tuple:
    """Orden del reporte de referencia: primero las escuadrías delgadas
    (≤ 25 mm de espesor) y luego las gruesas; dentro de cada grupo, espesor y
    ancho de mayor a menor (20,5x143 … 20,5x52, 17x68, 48x84 … 32x84, 32x64).
    Las que no siguen el formato «espesor x ancho» quedan al final."""
    coincidencia = _ESCUADRIA.match(str(escuadria))
    if not coincidencia:
        return (2, 0.0, 0.0, str(escuadria))
    espesor, ancho = (float(v.replace(",", ".")) for v in coincidencia.groups())
    return (int(espesor > _ESPESOR_DELGADO_MAX_MM), -espesor, -ancho, "")


ASIGNACIONES = (
    ASIGNACION_PRODUCTO_PRINCIPAL,
    ASIGNACION_CO_PRODUCTO_PRINCIPAL,
    ASIGNACION_CO_PRODUCTO_SECUNDARIO,
    ASIGNACION_RECUPERACION,
)


def rendimiento_por_asignacion(df: pd.DataFrame) -> pd.Series:
    """Rendimiento de cada asignación con el método del total (promedio por RUN,
    los RUN sin esa asignación cuentan 0): juntas suman el rendimiento total."""
    return pd.Series({a: promedio_por_lote(df, filtro_col="asignacion", filtro_val=a) for a in ASIGNACIONES},
                     dtype=float)


def producto_y_recuperacion(df: pd.DataFrame) -> dict[str, float]:
    """Rendimiento a producto (principal y co-productos juntos) y a recuperación.
    Los productos se suman porque uno mismo puede cambiar de asignación entre RUN
    (la asignación depende del mix de cada RUN)."""
    rendimientos = rendimiento_por_asignacion(df)
    return {"producto": float(rendimientos.drop(ASIGNACION_RECUPERACION).sum()),
            "recuperación": float(rendimientos[ASIGNACION_RECUPERACION])}


def indice_rendimiento_por_escuadria(df: pd.DataFrame) -> pd.DataFrame:
    """Índice de Rendimiento (promedio_por_lote) de cada escuadria presente en
    `df`, una fila por escuadria, en el orden del reporte (orden_escuadria)."""
    if df.empty:
        return pd.DataFrame(columns=["escuadria", "indice_rendimiento"])

    filas = [
        {"escuadria": escuadria, "indice_rendimiento": promedio_por_lote(grupo)}
        for escuadria, grupo in df.groupby("escuadria")
    ]
    filas.sort(key=lambda fila: orden_escuadria(fila["escuadria"]))
    return pd.DataFrame(filas)


def agrupar_periodo(df: pd.DataFrame, agrupacion: str) -> pd.Series:
    """Bucket de fecha según agrupación (Día/Semana/Mes), como el inicio del
    período correspondiente para las agregaciones de volumen y cortes."""
    fechas = pd.to_datetime(df["fecha"])
    if agrupacion == "Semana":
        return fechas.dt.to_period("W").dt.start_time
    if agrupacion == "Mes":
        return fechas.dt.to_period("M").dt.start_time
    return fechas


def resumen_diario(df: pd.DataFrame, referencia: float | None = None) -> pd.DataFrame:
    """Una fila por día; conserva las fórmulas y exclusiones de cada indicador."""
    columnas = ["fecha", "rendimiento_total", "diferencia_meta", "ctk", "block", "recuperacion", "otros",
                "volumen_nominal_m3", "largo_m", "num_runs", "volumen_dia_m3"]
    if "total_cortes" in df:
        columnas.append("total_cortes")
    if df.empty:
        return pd.DataFrame(columns=columnas)
    cortes = None
    if "total_cortes" in df:
        runs = df.dropna(subset=["run_id", "total_cortes"]).drop_duplicates("run_id")
        cortes = runs.groupby("fecha")["total_cortes"].sum()
    filas = []
    for fecha, grupo in df.groupby("fecha", sort=True):
        volumen = float(grupo["volumen_nominal_m3"].sum())
        total = promedio_por_lote(grupo)
        partes = {campo: porcentaje_del_volumen(grupo, "tipo", tipo) if volumen > 0 else float("nan")
                  for campo, tipo in (("ctk", "CTK"), ("block", "BLANK"), ("recuperacion", "RECUP"))}
        otros = grupo.loc[~grupo["tipo"].isin(["CTK", "BLANK", "RECUP"]), "volumen_nominal_m3"].sum()
        produccion = grupo[~grupo["es_rechazo"]]
        fila = dict(fecha=fecha, rendimiento_total=total,
                    diferencia_meta=total - referencia if referencia is not None else float("nan"),
                    **partes, otros=float(otros / volumen * 100) if volumen > 0 else float("nan"),
                    volumen_nominal_m3=float(produccion["volumen_nominal_m3"].sum()),
                    largo_m=float(produccion["largo_m"].sum()), num_runs=grupo["run_id"].nunique(),
                    volumen_dia_m3=volumen)
        if cortes is not None:
            fila["total_cortes"] = float(cortes.get(fecha, 0))
        filas.append(fila)
    return pd.DataFrame(filas, columns=columnas)


def serie_diaria_rendimiento(df: pd.DataFrame) -> pd.DataFrame:
    """Vista larga del resumen diario, con los mismos Total, Block y CTK."""
    filas = []
    for fila in resumen_diario(df).to_dict("records"):
        contexto = {c: v for c, v in fila.items() if c not in {"rendimiento_total", "diferencia_meta", "total_cortes", "largo_m"}}
        filas.append(dict(**contexto, serie="Total", valor=fila["rendimiento_total"]))
        if fila["volumen_dia_m3"] > 0:
            filas.extend(dict(**contexto, serie=etiqueta, valor=fila[campo])
                         for campo, etiqueta in (("block", "Block"), ("ctk", "CTK")))
    return pd.DataFrame(filas) if filas else pd.DataFrame(columns=["fecha", "serie", "valor"])


def productos_por_asignacion(df: pd.DataFrame) -> pd.DataFrame:
    """Volumen y aporte al promedio de TODOS los RUN del período por producto.

    Sumar los porcentajes por RUN y dividir por el total de RUN equivale a
    promedio_por_lote con filtro, incluyendo los RUN sin ese producto como 0.
    Los nombres ausentes se incluyen para que los aportes sigan sumando el total.
    """
    columnas = ["asignacion", "nombre", "volumen_nominal_m3", "valor"]
    if df.empty or "nombre" not in df:
        return pd.DataFrame(columns=columnas)
    datos = df.assign(nombre=unificar_nombres(df["nombre"], df["volumen_nominal_m3"]).fillna("Sin nombre"))
    claves = ["asignacion", "nombre"]
    volumenes = datos.groupby(claves)["volumen_nominal_m3"].sum()
    con_run = datos[datos["run_id"].notna()]
    lotes = con_run["run_id"].nunique()
    aportes = con_run.groupby(claves)["volumen_nominal_pct"].sum() * 100 / lotes if lotes else pd.Series(dtype=float)
    return (volumenes.to_frame().assign(valor=aportes).fillna({"valor": 0.0}).reset_index()
            .sort_values("volumen_nominal_m3", ascending=False, kind="stable")[columnas])


def serie_diaria_por_asignacion(df: pd.DataFrame) -> pd.DataFrame:
    """Formato largo (fecha, asignacion, valor) -- mismo método que
    serie_diaria_rendimiento (promedio por RUN) pero desglosado por categoría
    de Asignación, con los tres productos de mayor volumen de cada día."""
    from scanner_app.dashboard.ui import numero_pequeno

    if df.empty:
        return pd.DataFrame(columns=["fecha", "asignacion", "valor", "productos"])

    categorias = [
        ASIGNACION_PRODUCTO_PRINCIPAL,
        ASIGNACION_CO_PRODUCTO_PRINCIPAL,
        ASIGNACION_CO_PRODUCTO_SECUNDARIO,
        ASIGNACION_RECUPERACION,
    ]
    filas = []
    for fecha, grupo in df.groupby("fecha"):
        productos = productos_por_asignacion(grupo)
        for categoria in categorias:
            sub = grupo[grupo["asignacion"] == categoria]
            if not sub.empty:
                principales = productos[productos["asignacion"] == categoria].head(3)
                detalle = " · ".join(f"{p.nombre} ({numero_pequeno(p.volumen_nominal_m3)} m³)"
                                     for p in principales.itertuples(index=False))
                filas.append({"fecha": fecha, "asignacion": categoria, "valor": promedio_por_lote(sub),
                              "productos": detalle or "Sin productos en el período."})
    return pd.DataFrame(filas)
