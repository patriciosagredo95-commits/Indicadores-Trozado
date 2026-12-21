"""Formatos del scanner y pipeline aislado, sin archivos ni base de producción."""

from datetime import datetime
from io import BytesIO
from unittest.mock import MagicMock

import openpyxl
import pandas as pd
import pytest
from sqlalchemy import create_engine, text

from scanner_app.config import RUN_META_FILAS
from scanner_app.db_utils import registros_sql
from scanner_app.ingest import loader, validator
from scanner_app.ingest.clasificador import clasificar_run
from scanner_app.parsing.filename import parse_filename
from scanner_app.parsing.run_file import parse_run_file
from scanner_app.repository import facts_repo, master_repo, runs_repo


def archivo_run(*, nuevo=False, porcentaje=True, estado=True, cambios=None, total_tablas=2.1, unidad_total="m³"):
    wb = openpyxl.Workbook()
    ws = wb.active
    valores = dict(run_numero="RUN_401", estado="Activo", operador="Prueba", turno="día",
                   comienzo=datetime(2026, 12, 7, 8), fin=datetime(2026, 12, 7, 9))
    for campo, (fila, etiqueta) in RUN_META_FILAS.items():
        ws.cell(fila, 1, "Ejecutar" if nuevo and campo == "run_numero" else etiqueta)
        ws.cell(fila, 2, valores[campo])
    ws.cell(29, 1, "Cortes")
    ws.cell(29, 3, 120)
    for fila, etiqueta, unidad, valor in [
        (18, "Total", "Total", "Total"), (19, "Tablas", None, None),
        (20, "Cantidad", "piezas", 20), (21, "Largo", "m", 80),
        (22, "Área", "m2", 1),
        (23, "Volumen", unidad_total, 99),
        (24, "Área nominal", "m2", 1),
        (25, "Volumen Nominal", unidad_total, total_tablas),
        (39, "Parts", "Parts", "Parts"), (40, "Productos", None, None),
        (48, "Volumen Nominal", unidad_total, 1.8),
    ]:
        ws.cell(fila, 1, etiqueta)
        ws.cell(fila, 2, unidad)
        ws.cell(fila, 3, valor)
    producto = {
        "Estado": "Activo", "Nombre": "BL_21X100_Base", "Calidad": "A",
        "Volumen Nominal [ m³ ]": 1.5, "Cantidad [ pcs ]": 20,
        "Largo [ % ]": 75, "Largo [ m ]": 80,
        "Largo Máximo": 4000, "Largo Mínimo": 4000,
        "Largo Promedio [ m ]": 4.01, "Volumen Nominal [ % ]": 71.23,
        "Volumen [ m³ ]": 2, "Volumen [ % ]": 76,
    }
    producto.update(cambios or {})
    if nuevo:
        del producto["Calidad"]
        del producto["Largo Promedio [ m ]"]
    if not porcentaje:
        del producto["Volumen Nominal [ % ]"]
    if not estado:
        del producto["Estado"]
    for col, (header, valor) in enumerate(reversed(list(producto.items())), 5):
        if nuevo:
            header = header.replace("m³", "m3").replace("pcs", "piezas").casefold()
        ws.cell(2, col, "  " + header.replace(" [", "\n[ ") + "  ")
        ws.cell(3, col, valor)
    archivo = BytesIO()
    wb.save(archivo)
    wb.close()
    archivo.seek(0)
    return archivo


@pytest.mark.parametrize("texto,esperado", [
    ("14-12-2026 08:43", datetime(2026, 12, 14, 8, 43)),
    # Formato de Estados Unidos (PC del scanner desde el 14-12-2026).
    ("12/14/2026 8:43 AM", datetime(2026, 12, 14, 8, 43)),
    ("12/14/2026 4:32 PM", datetime(2026, 12, 14, 16, 32)),
    ("12/14/2026 12:05 AM", datetime(2026, 12, 14, 0, 5)),
    ("12/14/2026 12:30 PM", datetime(2026, 12, 14, 12, 30)),
    ("1/5/2027  9:07:15 pm", datetime(2027, 1, 5, 21, 7, 15)),
    ("12/15/2026 8:30 AM", datetime(2026, 12, 15, 8, 30)),
    # Año con 2 dígitos (desde el 15-12-2026).
    ("12/15/26 12:26 PM", datetime(2026, 12, 15, 12, 26)),
    ("12/18/26 9:55 AM", datetime(2026, 12, 18, 9, 55)),
])
def test_fecha_formato_chile_y_estados_unidos(texto, esperado):
    from scanner_app.parsing.run_file import _parse_datetime

    assert _parse_datetime(texto) == esperado


@pytest.mark.parametrize("texto", ["14/12/2026 08:43", "12/14/2026 13:05 PM", "13/14/2026 8:43 AM", "12/14/226 8:43 AM", "ayer"])
def test_fecha_ambigua_o_invalida_no_se_adivina(texto):
    from scanner_app.parsing.run_file import _parse_datetime

    with pytest.raises(ValueError):
        _parse_datetime(texto)


def test_archivo_con_fecha_de_estados_unidos_se_lee_completo():
    archivo = archivo_run()
    wb = openpyxl.load_workbook(archivo)
    ws = wb.active
    ws.cell(RUN_META_FILAS["comienzo"][0], 2, "12/14/2026 4:32 PM")
    ws.cell(RUN_META_FILAS["fin"][0], 2, "12/14/2026 7:58 PM")
    salida = BytesIO()
    wb.save(salida)
    salida.seek(0)
    resultado = parse_run_file(salida)
    assert resultado.metadata.comienzo == datetime(2026, 12, 14, 16, 32)
    assert resultado.metadata.fin == datetime(2026, 12, 14, 19, 58)
    assert len(resultado.productos) == 1


def test_formato_anterior_prioriza_columnas_originales():
    resultado = parse_run_file(archivo_run(total_tablas=0))
    assert not resultado.volumen_nominal_pct_derivado
    fila = resultado.productos.iloc[0]
    assert fila["calidad"] == "A"
    assert fila["largo_promedio_m"] == 4.01  # no reemplazar por 80/20
    assert fila["volumen_nominal_pct"] == 71.23  # no reemplazar por 1.5*76/2


def test_nuevos_headers_y_metadatos_con_porcentaje_reexportado():
    resultado = parse_run_file(archivo_run(nuevo=True))
    assert resultado.metadata.run_numero_interno == 401
    assert not resultado.volumen_nominal_pct_derivado
    fila = resultado.productos.iloc[0]
    assert fila["calidad"] is None
    assert fila["cantidad_pcs"] == 20
    assert fila["volumen_nominal_m3"] == 1.5
    assert fila["largo_minimo"] == 4000
    assert fila["largo_promedio_m"] == 4
    assert fila["volumen_nominal_pct"] == 71.23


@pytest.mark.parametrize("unidad", ["m³", "m3"])
def test_deriva_porcentaje_desde_total_tablas_sin_usar_volumen_real_ni_productos(unidad):
    resultado = parse_run_file(archivo_run(nuevo=True, porcentaje=False, total_tablas=52.39,
        unidad_total=unidad, cambios={"Volumen Nominal [ m³ ]": 20.29}))
    assert resultado.volumen_nominal_pct_derivado
    assert resultado.productos.iloc[0]["volumen_nominal_pct"] == pytest.approx(20.29 / 52.39 * 100)


@pytest.mark.parametrize("total", [None, 0, -1, "inválido", "NaN", "inf"])
def test_error_claro_sin_total_tablas_valido_aunque_exista_total_productos(total):
    with pytest.raises(ValueError, match=r"no se puede derivar.*Total -> Tablas.*columna C"):
        parse_run_file(archivo_run(nuevo=True, porcentaje=False, total_tablas=total))


def test_total_tablas_con_unidad_incorrecta_no_se_utiliza():
    with pytest.raises(ValueError, match="no se puede derivar"):
        parse_run_file(archivo_run(nuevo=True, porcentaje=False, unidad_total="%"))


@pytest.mark.parametrize("fila", [18, 19, 25])
def test_no_usa_total_fuera_de_la_seccion_o_bloque_correcto(fila):
    wb = openpyxl.load_workbook(archivo_run(nuevo=True, porcentaje=False))
    wb.active.cell(fila, 1).value = "Otra sección"
    archivo = BytesIO()
    wb.save(archivo)
    wb.close()
    archivo.seek(0)
    with pytest.raises(ValueError, match="no se puede derivar"):
        parse_run_file(archivo)


def test_lectura_total_tablas_soporta_filas_desplazadas():
    wb = openpyxl.load_workbook(archivo_run(nuevo=True, porcentaje=False))
    wb.active.insert_rows(18, 5)
    archivo = BytesIO()
    wb.save(archivo)
    wb.close()
    archivo.seek(0)
    resultado = parse_run_file(archivo)
    assert resultado.volumen_nominal_pct_derivado
    assert resultado.productos.iloc[0]["volumen_nominal_pct"] == pytest.approx(1.5 / 2.1 * 100)


def test_actualizado_sin_estado_es_error_claro():
    with pytest.raises(ValueError, match=r"Faltan: \['Estado'"):
        parse_run_file(archivo_run(nuevo=True, estado=False, porcentaje=False))


@pytest.mark.parametrize("cantidad,largo,esperado", [(0, 0, 0), (3, 10, 10 / 3), (37, 72.70, 72.70 / 37)])
def test_deriva_promedio_sin_division_por_cero(cantidad, largo, esperado):
    fila = parse_run_file(archivo_run(nuevo=True, cambios={"Cantidad [ pcs ]": cantidad, "Largo [ m ]": largo})).productos.iloc[0]
    assert fila["largo_promedio_m"] == pytest.approx(esperado)
    assert bool(fila["incluido"]) == (cantidad > 0)


def test_promedio_con_cantidad_cero_y_largo_positivo_es_error():
    with pytest.raises(ValueError, match="Cantidad es 0"):
        parse_run_file(archivo_run(nuevo=True, cambios={"Cantidad [ pcs ]": 0}))


def test_volumen_cero_no_intenta_derivar_porcentaje():
    fila = parse_run_file(archivo_run(cambios={"Volumen [ m³ ]": 0})).productos.iloc[0]
    assert fila["volumen_nominal_pct"] == 71.23
    resultado = parse_run_file(archivo_run(nuevo=True, porcentaje=False, cambios={"Volumen [ m³ ]": 0}))
    assert resultado.productos.iloc[0]["volumen_nominal_pct"] == pytest.approx(1.5 / 2.1 * 100)


def test_volumen_nominal_cero_deriva_cero():
    resultado = parse_run_file(archivo_run(nuevo=True, porcentaje=False, cambios={"Volumen Nominal [ m³ ]": 0}))
    assert resultado.productos.iloc[0]["volumen_nominal_pct"] == 0
    assert not resultado.productos.iloc[0]["incluido"]


def test_columnas_originales_vacias_tienen_prioridad():
    resultado = parse_run_file(archivo_run(cambios={"Largo Promedio [ m ]": None, "Volumen Nominal [ % ]": None}))
    assert not resultado.volumen_nominal_pct_derivado
    fila = resultado.productos.iloc[0]
    assert pd.isna(fila["largo_promedio_m"])
    assert pd.isna(fila["volumen_nominal_pct"])


def test_calidad_none_en_validador_clasificador_y_loader(monkeypatch):
    parseado = parse_run_file(archivo_run(nuevo=True))
    nombre = parse_filename("RUN_401--2026-12-07--21x100.xlsx")
    monkeypatch.setattr(runs_repo, "exists_run_numero", lambda *args: False)
    assert validator.validar_run(None, nombre, parseado).es_valido
    clasificado = clasificar_run(parseado.productos)
    assert clasificado.iloc[0]["calidad"] is None
    assert clasificado.iloc[0]["asignacion"] == "PRODUCTO PRINCIPAL"
    monkeypatch.setattr(master_repo, "existen_nombres", lambda *args: set())
    maestra, facts, run = MagicMock(), MagicMock(), MagicMock(return_value=1)
    monkeypatch.setattr(master_repo, "bulk_upsert", maestra)
    monkeypatch.setattr(facts_repo, "bulk_insert_facts", facts)
    monkeypatch.setattr(runs_repo, "insert_run", run)
    assert loader.ingest_run(None, nombre, parseado) == 1
    assert registros_sql(maestra.call_args.args[1])[0]["calidad"] is None
    registro = registros_sql(facts.call_args.args[1])[0]
    assert registro["calidad"] is None
    assert registro["largo_promedio_m"] == 4
    assert registro["volumen_nominal_pct"] == pytest.approx(.7123)
    assert run.call_args.args[1]["cantidad_total_pcs"] == 20


def test_maestra_conserva_calidad_existente_y_acepta_producto_sin_calidad():
    engine = create_engine("sqlite://")
    class Adaptador:
        def __init__(self, conn):
            self.conn = conn

        def execute(self, sql, params):
            return self.conn.execute(text(str(sql).replace("now()", "CURRENT_TIMESTAMP")), params)

    registro = dict(nombre="Producto", escuadria="21x100", espesor_mm=21, ancho_mm=100,
                    calidad="A", tipo="BLANK", asignacion="PRODUCTO PRINCIPAL",
                    destino_recuperacion=None, fecha_referencia=datetime(2026, 12, 7).date())
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("""CREATE TABLE master_products (
                nombre TEXT PRIMARY KEY, escuadria TEXT, espesor_mm NUMERIC, ancho_mm NUMERIC,
                calidad TEXT, tipo TEXT, asignacion TEXT, destino_recuperacion TEXT,
                fecha_referencia DATE, actualizado_en TEXT)""")
            adaptado = Adaptador(conn)
            master_repo.upsert(adaptado, registro)
            master_repo.bulk_upsert(adaptado, pd.DataFrame([{**registro, "calidad": None}]))
            assert master_repo.get_by_nombre(conn, "Producto")["calidad"] == "A"
            master_repo.upsert(adaptado, {**registro, "calidad": "B"})
            assert master_repo.get_by_nombre(conn, "Producto")["calidad"] == "B"
            master_repo.upsert(adaptado, {**registro, "nombre": "Nuevo", "calidad": None})
            assert master_repo.get_by_nombre(conn, "Nuevo")["calidad"] is None
    finally:
        engine.dispose()


def test_totales_usan_solo_filas_incluidas():
    parseado = parse_run_file(archivo_run())
    excluido = parseado.productos.iloc[0].copy()
    excluido["incluido"] = False
    excluido["volumen_m3"] = 100
    parseado.productos.loc[1] = excluido
    assert loader.totales_run(parseado) == dict(cantidad_total_pcs=20, largo_total_m=80,
        volumen_total_m3=2, volumen_nominal_total_m3=1.5, total_cortes=120)
