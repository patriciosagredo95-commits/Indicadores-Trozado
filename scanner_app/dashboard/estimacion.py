"""Estimación de la mezcla de productos, con igual peso para cada RUN."""

import re
from dataclasses import dataclass
from math import isfinite

import pandas as pd

from scanner_app.dashboard.nombres import unificar_nombres


COINCIDENCIA_MINIMA = 0.5
MAXIMO_RUN = 10
RUN_MINIMOS_PARA_PERCENTILES = 4
RUN_CONFIANZA_ALTA = 6
COINCIDENCIA_CONFIANZA_ALTA = 0.75
RUN_CONFIANZA_MEDIA = 3
COINCIDENCIA_CONFIANZA_MEDIA = 0.6


def nivel_confianza(runs, parecido_promedio):
    if runs >= RUN_CONFIANZA_ALTA and parecido_promedio >= COINCIDENCIA_CONFIANZA_ALTA:
        return "Alta"
    if runs >= RUN_CONFIANZA_MEDIA and parecido_promedio >= COINCIDENCIA_CONFIANZA_MEDIA:
        return "Media"
    return "Baja"


def limites_habituales(datos, medida, runs):
    """Mitad central con al menos cuatro RUN; extremos con muestras menores."""
    inferior, superior = ("p25", "p75") if runs >= RUN_MINIMOS_PARA_PERCENTILES else ("min", "max")
    return datos[f"{medida}_{inferior}"], datos[f"{medida}_{superior}"]


# Agregar (familia, condición(nombre, palabras, tipo)) antes del caso general
# correspondiente. Se usa la primera condición verdadera; el orden importa.
REGLAS_FAMILIA = [
    ("Recuperación", lambda n, p, t: t == "RECUP"),
    ("Pallet y taco", lambda n, p, t: t in {"TACO", "PALLET"} or bool(p & {"pallet", "taco"})),
    ("Block puerta", lambda n, p, t: _es_block(n, t) and "puerta" in n),
    ("Block pata", lambda n, p, t: _es_block(n, t) and any(v.startswith("pata") for v in p)),
    ("Block mueble", lambda n, p, t: _es_block(n, t) and ("mueble" in n or "mue" in p)),
    ("Block base", lambda n, p, t: _es_block(n, t) and "base" in n),
    ("Block board", lambda n, p, t: _es_block(n, t) and "board" in n),
    ("Block blanks EE.UU.", lambda n, p, t: _es_block(n, t) and ("blank" in n or "ee_uu" in n)),
    ("Block FC", lambda n, p, t: _es_block(n, t) and "fc" in p),
    ("Block otros", lambda n, p, t: _es_block(n, t)),
    ("Peinazo", lambda n, p, t: "peinazo" in n or "pnz" in p),
    ("Batiente", lambda n, p, t: "batiente" in n),
    ("Fleje", lambda n, p, t: "flej" in n),
    ("Masonite", lambda n, p, t: "masonite" in n),
    ("Sofá", lambda n, p, t: any(v.startswith("sof") for v in p)),
    ("Larguero", lambda n, p, t: "larguer" in n),
    ("Base", lambda n, p, t: "base" in n),
    ("Cub", lambda n, p, t: "cub" in p),
    ("FC", lambda n, p, t: "fc" in p),
    ("Pierna", lambda n, p, t: "pierna" in n),
    ("Pata", lambda n, p, t: "pata" in n or "cilindrica" in n),
    ("PS", lambda n, p, t: "ps" in p),
    ("Panel exp.", lambda n, p, t: "panel" in n),
    ("Tabla de picar", lambda n, p, t: "picar" in n),
    ("Muestras y pruebas", lambda n, p, t: "muestra" in n or "prueba" in n),
    ("Otros CTK", lambda n, p, t: True),
]


def _es_block(nombre, tipo):
    return tipo in {"BLANK", "BLOCK"} or nombre.startswith("bl_")


def familia_producto(nombre, tipo="") -> str:
    nombre = str(nombre).strip().lower() if pd.notna(nombre) else ""
    tipo = str(tipo).strip().upper() if pd.notna(tipo) else ""
    palabras = set(re.split(r"[_\-\s]+", nombre))
    return next(familia for familia, condicion in REGLAS_FAMILIA if condicion(nombre, palabras, tipo))


def es_subproducto(familia) -> bool:
    return familia in {"Recuperación", "Pallet y taco"} or str(familia).startswith("Block")


def _tipos_productos(base):
    """Resuelve tipos discordantes por el volumen observado, con desempate estable."""
    if base.empty:
        return {}
    tipos = base.groupby(["producto", "tipo"])["volumen_nominal_m3"].sum()
    return (tipos.sort_values(ascending=False, kind="stable").reset_index()
            .drop_duplicates("producto").set_index("producto")["tipo"].to_dict())


def base_produccion(df: pd.DataFrame) -> pd.DataFrame:
    """Copia y unifica el historial de producción que pertenece a un RUN."""
    if df.empty:
        return df.copy()
    valido = df["run_id"].notna()
    if "es_rechazo" in df:
        valido &= ~df["es_rechazo"].fillna(False).astype(bool)
    base = df.loc[valido].copy()
    for campo in ["volumen_nominal_m3", "volumen_nominal_pct", "cantidad_pcs"]:
        base[campo] = pd.to_numeric(base[campo], errors="coerce").fillna(0)
    base["largo_m"] = pd.to_numeric(base.get("largo_m", float("nan")), errors="coerce")
    base["producto"] = unificar_nombres(base["nombre"], base["volumen_nominal_m3"]).fillna("Sin nombre")
    base["tipo"] = base["tipo"].fillna("").astype(str).str.strip().str.upper()
    return base


def informacion_productos(df: pd.DataFrame) -> pd.DataFrame:
    """Familia, mediana del largo por pieza y RUN del historial recibido."""
    base = base_produccion(df)
    tipos = _tipos_productos(base)
    largo = base["largo_m"] / base["cantidad_pcs"].where(base["cantidad_pcs"] > 0) * 1000
    base["largo_mm"] = largo.where((largo > 0) & (largo < float("inf")))
    productos = base.groupby("producto").agg(runs=("run_id", "nunique"), largo_mm=("largo_mm", "median"))
    productos["familia"] = [familia_producto(n, tipos.get(n, "")) for n in productos.index]
    return productos


def programas_por_run(df: pd.DataFrame) -> pd.DataFrame:
    """Programa observado y rendimiento de cada RUN, sin contar filas dos veces."""
    base = base_produccion(df)
    columnas = ["run_id", "run_numero", "fecha", "turno", "productos", "rendimiento"]
    if base.empty:
        return pd.DataFrame(columns=columnas)
    if "run_numero" not in base:
        base["run_numero"] = base["run_id"]
    base["run_numero"] = base["run_numero"].fillna(base["run_id"])
    if "turno" not in base:
        base["turno"] = None
    base["fecha"] = pd.to_datetime(base["fecha"], errors="coerce")
    programas = base.groupby("run_id", sort=False).agg(
        run_numero=("run_numero", "first"), fecha=("fecha", "max"),
        turno=("turno", "first"), productos=("producto", frozenset),
        rendimiento=("volumen_nominal_pct", "sum"),
    ).reset_index()
    programas["rendimiento"] *= 100
    return programas.sort_values("fecha", ascending=False, kind="stable", na_position="last")


def _programa_unificado(base, programa):
    nombres = {n.casefold(): n for n in base.get("producto", [])}
    limpios = {" ".join(str(p).split()) for p in programa if pd.notna(p) and str(p).strip()}
    return {nombres.get(p.casefold(), p) for p in limpios}


def coincidencias_por_run(df: pd.DataFrame, programa) -> pd.DataFrame:
    """Cobertura de lo buscado y parecido sin subproductos ajenos al pedido."""
    base = base_produccion(df)
    elegidos = _programa_unificado(base, programa)
    candidatos = programas_por_run(base)
    candidatos["comunes"] = candidatos["productos"].map(lambda p: len(elegidos & p)).astype(int)
    tipos = _tipos_productos(base)
    subproductos = {n for n, t in tipos.items() if es_subproducto(familia_producto(n, t))}
    candidatos["buscados"] = len(elegidos)
    candidatos["cobertura"] = candidatos["comunes"] / len(elegidos) if elegidos else 0.
    principales = candidatos["productos"].map(lambda p: (p - subproductos) | (p & elegidos))
    candidatos["parecido"] = principales.map(
        lambda p: len(elegidos & p) / len(elegidos | p) if elegidos | p else 0.)
    return candidatos.sort_values(["cobertura", "parecido", "fecha"], ascending=False, kind="stable", na_position="last")


@dataclass
class Estimacion:
    productos: pd.DataFrame
    familias: pd.DataFrame
    runs_usados: pd.DataFrame
    runs_cercanos: pd.DataFrame
    totales_por_run: pd.DataFrame
    resumen: pd.DataFrame
    volumen_entrada: float
    # Otros principales ya repartidos entre los elegidos, para informar su peso.
    fuera_programa: dict | None = None
    parcial: bool = False
    sale_ademas: dict | None = None

    @property
    def runs(self) -> int:
        return len(self.runs_usados)

    @property
    def porcentaje(self) -> float:
        return float(self.productos["porcentaje"].sum())

    @property
    def volumen_producto(self) -> float:
        return float(self.productos["m3"].sum())

    @property
    def perdida_m3(self) -> float:
        return self.volumen_entrada - self.volumen_producto

    @property
    def perdida_pct(self) -> float:
        return 100 - self.porcentaje


def _resumir(m3, porcentaje, unidades):
    """Resume series por RUN; los rangos siempre se calculan antes de promediar."""
    return dict(m3=float(m3.mean()), m3_min=float(m3.min()), m3_max=float(m3.max()),
                m3_p25=float(m3.quantile(.25, interpolation="linear")),
                m3_p75=float(m3.quantile(.75, interpolation="linear")),
                porcentaje=float(porcentaje.mean()), unidades=float(unidades.mean()),
                unidades_p25=float(unidades.quantile(.25, interpolation="linear")),
                unidades_p75=float(unidades.quantile(.75, interpolation="linear")),
                unidades_min=float(unidades.min()), unidades_max=float(unidades.max()))


@dataclass(frozen=True)
class VolumenNecesario:
    volumen: float | None = None
    minimo: float | None = None
    maximo: float | None = None
    advertencia: str = ""
    producto_limitante: str | None = None


def calcular_pedido(estimacion: Estimacion, pedidos: dict[str, float],
                    medidas: dict[str, str] | None = None) -> VolumenNecesario:
    """Dimensiona por unidades o m³ terminados, usando el mismo volumen por pieza."""
    medidas = medidas or {}
    if any(m not in {"Unid.", "m³", None} for m in medidas.values()):
        raise ValueError("Las medidas deben ser Unid. o m³.")
    if any(not isfinite(c) or c < 0 for c in pedidos.values()) or not any(c > 0 for c in pedidos.values()):
        raise ValueError("Las cantidades deben ser finitas y no negativas, con al menos una cantidad positiva.")
    if not isfinite(estimacion.volumen_entrada) or estimacion.volumen_entrada <= 0:
        raise ValueError("El volumen de entrada debe ser positivo y finito.")
    volumen, minimo, maximo, limitante = None, 0., 0., None
    advertencias = []
    for producto, cantidad in pedidos.items():
        if cantidad == 0:
            continue
        objetivo = estimacion.productos.loc[estimacion.productos.producto == producto]
        if (objetivo.empty or objetivo.iloc[0].runs == 0
                or not isfinite(objetivo.iloc[0].unidades) or objetivo.iloc[0].unidades <= 0):
            advertencias.append(f"No hay datos de {producto} en los RUN usados: el volumen no lo considera.")
            continue
        datos = objetivo.iloc[0]
        if medidas.get(producto) == "m³":
            if not isfinite(datos.m3_por_pieza) or datos.m3_por_pieza <= 0:
                advertencias.append(f"No hay datos de {producto} en los RUN usados: el volumen no lo considera.")
                continue
            cantidad /= datos.m3_por_pieza
        requerido = float(cantidad * estimacion.volumen_entrada / datos.unidades)
        if volumen is None or requerido > volumen:
            volumen, limitante = requerido, producto
        inferior, superior = limites_habituales(datos, "unidades", estimacion.runs)
        minimo = max(minimo, float(cantidad * estimacion.volumen_entrada / superior))
        if inferior <= 0:
            maximo = None
            advertencias.append(f"{producto} no salió en todos los RUN usados: el volumen puede ser mayor.")
        elif maximo is not None:
            maximo = max(maximo, float(cantidad * estimacion.volumen_entrada / inferior))
    return VolumenNecesario(volumen, minimo if volumen is not None else None,
                            maximo if volumen is not None else None, "\n".join(advertencias), limitante)


def calcular_volumen_necesario(estimacion: Estimacion, producto: str, cantidad: int) -> VolumenNecesario:
    return calcular_pedido(estimacion, {producto: cantidad})


def calcular_estimacion(df: pd.DataFrame, programa, volumen: float = 100) -> Estimacion:
    """Promedio con igual peso para los RUN parecidos, incluyendo las ausencias.

    El volumen por pieza se obtiene de los RUN elegidos; el historial respalda
    solo los productos que no salieron en ninguno de ellos. No redondea ni
    limita los rendimientos. Las unidades desconocidas propagan su ausencia
    a los subtotales, para evitar presentar sumas parciales como completas.
    """
    base = base_produccion(df)
    elegidos = _programa_unificado(base, programa)
    candidatos = coincidencias_por_run(base, elegidos)
    completos = candidatos.loc[candidatos.cobertura == 1]
    parcial = completos.empty and bool(elegidos)
    usados = (candidatos.loc[candidatos.cobertura >= COINCIDENCIA_MINIMA] if parcial else completos).head(MAXIMO_RUN)
    medidas = ["porcentaje", "m3", "m3_p25", "m3_p75", "m3_min", "m3_max",
               "unidades", "unidades_p25", "unidades_p75", "unidades_min", "unidades_max"]
    columnas = ["familia", "producto", "tipo", "m3_por_pieza", "largo_mm", "runs", "en_programa", "grupo", *medidas]
    productos = pd.DataFrame(columns=columnas)
    familias = pd.DataFrame(columns=["familia", "runs", *medidas])
    resultado = Estimacion(productos, familias, usados, candidatos.head(5),
                           pd.DataFrame(), pd.DataFrame(), float(volumen), parcial=parcial and not usados.empty)
    if usados.empty:
        return resultado

    historia = base.loc[base.run_id.isin(usados.run_id)]
    nombres = sorted(elegidos | set(historia.producto))
    pct = historia.pivot_table(index="run_id", columns="producto", values="volumen_nominal_pct", aggfunc="sum", fill_value=0)
    pct = pct.reindex(index=usados.run_id, columns=nombres, fill_value=0) * 100
    tipos = _tipos_productos(base)
    adicionales = [n for n in nombres if n not in elegidos and es_subproducto(familia_producto(n, tipos[n]))]
    ajenos = [n for n in nombres if n not in elegidos and n not in adicionales]
    if ajenos:
        propios = [n for n in nombres if n in elegidos]
        propio_run = pct[propios].sum(axis=1)
        reparto = pct[propios].div(propio_run.where(propio_run > 0), axis=0)
        # Sin participación medible, reparte por igual entre los elegidos presentes.
        # Así se conserva el total sin dividir por cero ni inventar porcentajes NaN.
        presentes = pd.DataFrame({n: usados.set_index("run_id").productos.map(lambda p: n in p) for n in propios})
        respaldo = presentes.div(presentes.sum(axis=1).replace(0, float("nan")), axis=0).fillna(1 / len(propios))
        reparto = reparto.where(propio_run > 0, respaldo, axis=0)
        resultado.fuera_programa = dict(
            productos=len(ajenos), porcentaje=float(pct[ajenos].sum(axis=1).mean()),
            runs=int(historia.loc[historia.producto.isin(ajenos), "run_id"].nunique()))
        pct[propios] = pct[propios] + reparto.mul(pct[ajenos].sum(axis=1), axis=0)
        nombres = sorted(elegidos | set(adicionales))
        pct = pct[nombres]
    m3 = pct * float(volumen) / 100
    unidades = pd.DataFrame(index=pct.index)
    filas = []
    for nombre in nombres:
        grupo = historia.loc[historia.producto == nombre]
        apariciones = int(grupo.run_id.nunique())
        if grupo.empty:
            grupo = base.loc[base.producto == nombre]
        tipo = tipos.get(nombre, "")
        piezas, volumen_real = grupo["cantidad_pcs"].sum(), grupo["volumen_nominal_m3"].sum()
        por_pieza = float(volumen_real / piezas) if piezas > 0 and volumen_real > 0 else float("nan")
        largo = grupo["largo_m"].sum(min_count=1)
        largo_mm = float(largo / piezas * 1000) if piezas > 0 and largo > 0 else float("nan")
        unidades[nombre] = m3[nombre] / por_pieza
        filas.append(dict(familia=familia_producto(nombre, tipo), producto=nombre, tipo=tipo,
                          m3_por_pieza=por_pieza, largo_mm=largo_mm, runs=apariciones, en_programa=nombre in elegidos,
                          grupo="Buscado" if nombre in elegidos else "Sale además",
                          **_resumir(m3[nombre], pct[nombre], unidades[nombre])))
    resultado.productos = pd.DataFrame(filas, columns=columnas).sort_values("m3", ascending=False, kind="stable")
    filas = []
    programados = resultado.productos.loc[resultado.productos.en_programa.astype(bool)]
    for familia, grupo in programados.groupby("familia", sort=True):
        miembros = grupo.producto.tolist()
        filas.append(dict(familia=familia, runs=int(historia.loc[historia.producto.isin(miembros), "run_id"].nunique()),
                          **_resumir(m3[miembros].sum(axis=1), pct[miembros].sum(axis=1),
                                     unidades[miembros].sum(axis=1, min_count=len(miembros)))))
    resultado.familias = (pd.DataFrame(filas, columns=["familia", "runs", *medidas])
                          .sort_values("m3", ascending=False, kind="stable"))
    if adicionales:
        resultado.sale_ademas = dict(
            runs=int(historia.loc[historia.producto.isin(adicionales), "run_id"].nunique()),
            **_resumir(m3[adicionales].sum(axis=1), pct[adicionales].sum(axis=1),
                       unidades[adicionales].sum(axis=1, min_count=len(adicionales))))
    total_m3, total_pct = m3.sum(axis=1), pct.sum(axis=1)
    total_unidades = unidades.sum(axis=1, min_count=len(nombres))
    resultado.totales_por_run = pd.DataFrame({"m3": total_m3, "porcentaje": total_pct,
                                             "unidades": total_unidades, "perdida_m3": volumen - total_m3})
    resultado.resumen = pd.DataFrame([
        dict(producto="Total producto", **_resumir(total_m3, total_pct, total_unidades)),
        dict(producto="Pérdida", **_resumir(volumen - total_m3, 100 - total_pct,
                                          pd.Series(float("nan"), index=pct.index))),
    ])
    return resultado
