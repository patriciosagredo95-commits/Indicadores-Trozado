"""Unificación de variantes de escritura sin mezclar productos distintos."""

import pandas as pd


def unificar_nombres(nombres: pd.Series, volumen: pd.Series, *, preferir_mayuscula=False) -> pd.Series:
    """Une mayúsculas y espacios; conserva la variante de mayor volumen.

    preferir_mayuscula conserva la presentación histórica de los destinos.
    No aplica sinónimos ni cambia la capitalización de los productos.
    """
    limpios = nombres.map(lambda v: " ".join(str(v).split()) if pd.notna(v) and str(v).strip() else None)
    claves = limpios.map(lambda v: v.casefold() if isinstance(v, str) else None)
    elegidos = {}
    grupos = pd.DataFrame({"clave": claves, "nombre": limpios, "volumen": volumen}).dropna(subset=["clave"])
    for clave, grupo in grupos.groupby("clave"):
        variantes = grupo.groupby("nombre")["volumen"].sum().sort_values(ascending=False, kind="stable").index
        elegido = variantes[0]
        if preferir_mayuscula:
            elegido = next((v for v in variantes if v[:1].isupper()), elegido)
            elegido = elegido[:1].upper() + elegido[1:]
        elegidos[clave] = elegido
    return claves.map(elegidos)
