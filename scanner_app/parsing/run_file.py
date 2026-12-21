"""Parseo del contenido de un archivo RUN_XXXX.xlsx: metadata (lado izquierdo)
y tabla de productos (lado derecho, "Productos")."""

from dataclasses import dataclass
from datetime import datetime
from math import isfinite
import re
import unicodedata

import openpyxl
import pandas as pd

from scanner_app.config import (
    RUN_META_COL_ETIQUETA,
    RUN_META_COL_VALOR,
    RUN_META_FILAS,
    RUN_PRODUCTOS_ANCHO_MAX,
    RUN_PRODUCTOS_COL_INICIO,
    RUN_PRODUCTOS_FILA_HEADER,
    RUN_PRODUCTOS_FILA_INICIO_DATOS,
    RUN_PRODUCTOS_HEADERS_REQUERIDOS,
    RUN_TOTAL_CORTES_ETIQUETA,
    RUN_TOTAL_CORTES_FILA,
    RUN_TOTAL_COL_VALOR,
    RUN_TOTAL_COL_UNIDAD,
    RUN_TOTAL_TABLAS_VOLUMEN_NOMINAL_RUTA,
)


@dataclass(frozen=True)
class MetadataRun:
    run_numero_interno: int
    estado: str | None
    operador: str | None
    turno_texto: str | None
    comienzo: datetime | None
    fin: datetime | None
    total_cortes: int


@dataclass(frozen=True)
class ArchivoRunParseado:
    hoja: str
    metadata: MetadataRun
    productos: pd.DataFrame  # todas las filas leídas (incluidas y excluidas)
    volumen_nominal_pct_derivado: bool = False


def _normalizar_header(valor) -> str:
    """Clave comparable para las variantes de encabezados del scanner."""
    if valor is None:
        return ""
    texto = unicodedata.normalize("NFKC", str(valor)).casefold()
    return re.sub(r"\bpiezas\b", "pcs", " ".join(texto.split()))


def _leer_valor_meta(ws, campo: str) -> str | None:
    fila_esperada, etiqueta_esperada = RUN_META_FILAS[campo]
    etiquetas = {etiqueta_esperada}
    if campo == "run_numero":
        etiquetas.add("Ejecutar")  # exportación desde el 26-11-2026
    etiqueta_en_fila = ws.cell(row=fila_esperada, column=RUN_META_COL_ETIQUETA).value
    if etiqueta_en_fila is not None and str(etiqueta_en_fila).strip() in etiquetas:
        return ws.cell(row=fila_esperada, column=RUN_META_COL_VALOR).value

    # Fallback: la posición fija no coincidió (layout pudo haberse corrido);
    # escanear toda la columna A buscando la etiqueta exacta.
    for fila in range(1, ws.max_row + 1):
        valor = ws.cell(row=fila, column=RUN_META_COL_ETIQUETA).value
        if valor is not None and str(valor).strip() in etiquetas:
            return ws.cell(row=fila, column=RUN_META_COL_VALOR).value

    raise ValueError(
        f"No se encontró la etiqueta '{etiqueta_esperada}' esperada para el campo "
        f"'{campo}' en el archivo (ni en la fila {fila_esperada} ni en el resto de la columna A)."
    )


def _leer_total_cortes(ws) -> int:
    """Total de Cortes del RUN completo (bloque 'Total', fila 29 columna A =
    'Cortes' / columna C = valor -- ver RUN_TOTAL_COL_VALOR). No es una columna
    de la tabla 'Productos': el archivo no trae el desglose por producto."""
    etiqueta_en_fila = ws.cell(row=RUN_TOTAL_CORTES_FILA, column=RUN_META_COL_ETIQUETA).value
    if etiqueta_en_fila is not None and str(etiqueta_en_fila).strip() == RUN_TOTAL_CORTES_ETIQUETA:
        valor = ws.cell(row=RUN_TOTAL_CORTES_FILA, column=RUN_TOTAL_COL_VALOR).value
        if valor is not None:
            return int(valor)

    # Fallback: igual que _leer_valor_meta, escanear toda la columna A.
    for fila in range(1, ws.max_row + 1):
        etiqueta = ws.cell(row=fila, column=RUN_META_COL_ETIQUETA).value
        if etiqueta is not None and str(etiqueta).strip() == RUN_TOTAL_CORTES_ETIQUETA:
            valor = ws.cell(row=fila, column=RUN_TOTAL_COL_VALOR).value
            if valor is not None:
                return int(valor)

    raise ValueError(
        f"No se encontró la etiqueta '{RUN_TOTAL_CORTES_ETIQUETA}' esperada para el Total de Cortes "
        f"(ni en la fila {RUN_TOTAL_CORTES_FILA} ni en el resto de la columna A)."
    )


# El scanner escribe la fecha según el formato regional de su PC. Desde el
# 14-12-2026 llega en formato de Estados Unidos: mes/día/año y hora AM/PM.
# Desde el 15-12-2026 el año viene con 2 dígitos («12/15/26 12:26 PM»).
_FECHA_EEUU = re.compile(
    r"(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AP])\.?\s*M\.?", re.IGNORECASE)


def _parse_datetime(valor) -> datetime | None:
    """Acepta «14-12-2026 08:43» (Chile) y «12/14/2026 8:43 AM» (Estados Unidos).
    AM/PM se interpreta aquí para no depender del idioma del equipo."""
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor
    texto = " ".join(str(valor).split())
    try:
        return datetime.strptime(texto, "%d-%m-%Y %H:%M")
    except ValueError:
        pass
    eeuu = _FECHA_EEUU.fullmatch(texto)
    if eeuu:
        mes, dia, anio, hora, minuto, segundo, meridiano = eeuu.groups()
        hora = int(hora)
        if not 1 <= hora <= 12:
            raise ValueError(f"Hora fuera de rango en la fecha '{texto}'.")
        hora = hora % 12 + (12 if meridiano.upper() == "P" else 0)
        anio = int(anio) + (2000 if len(anio) == 2 else 0)
        return datetime(anio, int(mes), int(dia), hora, int(minuto), int(segundo or 0))
    raise ValueError(f"Fecha '{texto}' con formato no reconocido. "
                     "Se esperaba «14-12-2026 08:43», «12/14/2026 8:43 AM» o «12/14/26 8:43 AM».")


def _leer_total_tablas_volumen_nominal(ws) -> float:
    """Lee A/B/C dentro de Total -> Tablas, sin llegar al bloque Productos."""
    seccion, bloque, campo = map(_normalizar_header, RUN_TOTAL_TABLAS_VOLUMEN_NOMINAL_RUTA)
    en_total = en_tablas = False
    for valores in ws.iter_rows(min_col=RUN_META_COL_ETIQUETA, max_col=RUN_TOTAL_COL_VALOR, values_only=True):
        etiqueta = _normalizar_header(valores[0])
        if not en_total:
            en_total = etiqueta == seccion
            continue
        if not en_tablas:
            if not etiqueta:
                continue
            if etiqueta != bloque:
                break
            en_tablas = True
            continue
        unidad = valores[RUN_TOTAL_COL_UNIDAD - RUN_META_COL_ETIQUETA]
        valor = valores[RUN_TOTAL_COL_VALOR - RUN_META_COL_ETIQUETA]
        if not etiqueta or (unidad is None and valor is None):
            break  # fin de Tablas: nunca buscar en Productos ni Rendimiento
        if etiqueta == campo and _normalizar_header(unidad) == "m3":
            try:
                total = float(valor)
            except (TypeError, ValueError):
                break
            if isfinite(total) and total > 0:
                return total
            break
    raise ValueError(
        "La tabla 'Productos' no tiene 'Volumen Nominal [ % ]' y no se puede derivar: "
        "falta un total Volumen Nominal válido, mayor que 0 y con unidad m³/m3 "
        "en 'Total -> Tablas' (columna C). Exporte ese total o la columna original desde el scanner."
    )


def _leer_metadata(ws) -> MetadataRun:
    run_numero_texto = _leer_valor_meta(ws, "run_numero")
    if run_numero_texto is None:
        raise ValueError("No se pudo leer el número de RUN interno del archivo.")
    digitos = "".join(ch for ch in str(run_numero_texto) if ch.isdigit())
    if not digitos:
        raise ValueError(f"El valor de RUN interno '{run_numero_texto}' no contiene dígitos.")
    run_numero_interno = int(digitos)

    return MetadataRun(
        run_numero_interno=run_numero_interno,
        estado=_leer_valor_meta(ws, "estado"),
        operador=_leer_valor_meta(ws, "operador"),
        turno_texto=_leer_valor_meta(ws, "turno"),
        comienzo=_parse_datetime(_leer_valor_meta(ws, "comienzo")),
        fin=_parse_datetime(_leer_valor_meta(ws, "fin")),
        total_cortes=_leer_total_cortes(ws),
    )


def _leer_columnas_productos(ws) -> dict[str, int]:
    """Mapea nombre de encabezado normalizado -> número de columna.

    Ni el orden ni el conjunto de columnas son estables entre archivos: el
    scanner exporta las columnas que tenga configuradas. A partir del 26-08-2026
    los archivos traen 19 columnas (se agregó "Cantidad [ % ]") en vez de las 18
    previas, y reordenadas. Por eso la fila de encabezados se lee completa (hasta
    la primera celda vacía) y solo se exige que estén las columnas que se leen.
    """
    columna_por_header: dict[str, int] = {}
    for i in range(RUN_PRODUCTOS_ANCHO_MAX):
        columna = RUN_PRODUCTOS_COL_INICIO + i
        header = _normalizar_header(ws.cell(row=RUN_PRODUCTOS_FILA_HEADER, column=columna).value)
        if header == "":
            break
        columna_por_header.setdefault(header, columna)

    faltantes = [h for h in RUN_PRODUCTOS_HEADERS_REQUERIDOS if _normalizar_header(h) not in columna_por_header]
    if faltantes:
        raise ValueError(
            "La tabla 'Productos' no tiene todas las columnas necesarias. "
            f"Faltan: {faltantes!r}. Encontradas: {list(columna_por_header)!r}. "
            "Es probable que el scanner haya exportado el archivo con otra "
            "configuración de columnas."
        )
    # Conservar los nombres canónicos para el resto del parser.
    conocidos = [*RUN_PRODUCTOS_HEADERS_REQUERIDOS, "Calidad", "Largo Promedio [ m ]", "Volumen Nominal [ % ]"]
    return {h: columna_por_header[_normalizar_header(h)] for h in conocidos
            if _normalizar_header(h) in columna_por_header}


def _leer_productos(ws) -> tuple[pd.DataFrame, bool]:
    col_index = _leer_columnas_productos(ws)
    col_nombre = col_index["Nombre"]
    col_estado = col_index["Estado"]
    col_calidad = col_index.get("Calidad")
    col_volumen_nominal_m3 = col_index["Volumen Nominal [ m³ ]"]
    col_cantidad_pcs = col_index["Cantidad [ pcs ]"]
    col_largo_pct = col_index["Largo [ % ]"]
    col_largo_m = col_index["Largo [ m ]"]
    col_largo_maximo = col_index["Largo Máximo"]
    col_largo_minimo = col_index["Largo Mínimo"]
    col_largo_promedio_m = col_index.get("Largo Promedio [ m ]")
    col_volumen_nominal_pct = col_index.get("Volumen Nominal [ % ]")
    derivado = col_volumen_nominal_pct is None
    total_tablas_nominal_m3 = _leer_total_tablas_volumen_nominal(ws) if derivado else None
    col_volumen_m3 = col_index["Volumen [ m³ ]"]  # solo para el agregado a nivel de run, no se persiste por producto

    filas = []
    fila = RUN_PRODUCTOS_FILA_INICIO_DATOS
    while True:
        nombre = ws.cell(row=fila, column=col_nombre).value
        if nombre is None or str(nombre).strip() == "":
            break
        cantidad_pcs = ws.cell(row=fila, column=col_cantidad_pcs).value or 0
        volumen_nominal_m3 = ws.cell(row=fila, column=col_volumen_nominal_m3).value
        estado = ws.cell(row=fila, column=col_estado).value
        largo_m = ws.cell(row=fila, column=col_largo_m).value
        if col_largo_promedio_m is not None:
            largo_promedio_m = ws.cell(row=fila, column=col_largo_promedio_m).value
        elif cantidad_pcs:
            largo_promedio_m = (largo_m or 0) / cantidad_pcs
        elif not largo_m:
            largo_promedio_m = 0.0
        else:
            raise ValueError(f"No se puede derivar Largo Promedio en la fila {fila}: Cantidad es 0 y Largo no es 0.")
        # Regla de inclusión: solo Cantidad y Volumen Nominal > 0 -- el campo
        # Estado NO se usa para filtrar (confirmado contra RUN_2830--EJEMPLO,
        # que incluye una fila "Inactivo" con cantidad y volumen > 0).
        incluido = cantidad_pcs > 0 and (volumen_nominal_m3 or 0) > 0
        filas.append(
            {
                "nombre": str(nombre).strip(),
                "estado": estado,
                "calidad": ws.cell(row=fila, column=col_calidad).value if col_calidad else None,
                "volumen_nominal_m3": volumen_nominal_m3,
                "cantidad_pcs": cantidad_pcs,
                "largo_pct": ws.cell(row=fila, column=col_largo_pct).value,
                "largo_m": largo_m,
                "largo_maximo": ws.cell(row=fila, column=col_largo_maximo).value,
                "largo_minimo": ws.cell(row=fila, column=col_largo_minimo).value,
                "largo_promedio_m": largo_promedio_m,
                "volumen_nominal_pct": (
                    (volumen_nominal_m3 or 0) / total_tablas_nominal_m3 * 100
                    if derivado else ws.cell(row=fila, column=col_volumen_nominal_pct).value
                ),
                "volumen_m3": ws.cell(row=fila, column=col_volumen_m3).value,
                "incluido": incluido,
            }
        )
        fila += 1

    return pd.DataFrame(filas), derivado


def parse_run_file(archivo) -> ArchivoRunParseado:
    """archivo: ruta o file-like (ej. UploadedFile de Streamlit)."""
    wb = openpyxl.load_workbook(archivo, data_only=True)
    try:
        hoja = wb.sheetnames[0]
        ws = wb[hoja]
        metadata = _leer_metadata(ws)
        productos, derivado = _leer_productos(ws)
        return ArchivoRunParseado(hoja=hoja, metadata=metadata, productos=productos,
                                 volumen_nominal_pct_derivado=derivado)
    finally:
        wb.close()
