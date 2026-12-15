"""Cálculo por programas parecidos y página, sin servicios reales."""

from datetime import date, timedelta
from html import unescape
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from scanner_app import db
from scanner_app.dashboard import ui
from scanner_app.dashboard.estimacion import (
    COINCIDENCIA_MINIMA, MAXIMO_RUN, RUN_MINIMOS_PARA_PERCENTILES,
    base_produccion, calcular_estimacion, calcular_pedido, calcular_volumen_necesario, es_subproducto,
    clave_producto, coincidencias_por_run, familia_producto, informacion_productos, limites_habituales,
    nivel_confianza, nombre_claro, nombres_claros, opciones_productos, producto_para_pedido, programas_por_run,
)
from scanner_app.repository import facts_repo

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("codigo,tipo,escuadria,esperado", [
    ("CTK_20_5X68_1990_FLEJES_EXP", "CTK", "20,5x68", "Fleje 20,5×68×1.990 · EXP · CTK"),
    ("CTK_20_5X68X889_MASONITE_NUDOSO", "CTK", "20,5x68", "Masonite 20,5×68×889 · Nudoso · CTK"),
    ("20_5X68X889_MASONITE", "CTK", "20,5x68", "Masonite 20,5×68×889 · CTK"),
    ("CTK_peinazo_48x68_730_turin", "CTK", "48x68", "Peinazo 48×68×730 · Turin · CTK"),
    ("CTK_peinazo_48X68_680_PTA-MURANO", "CTK", "48x68", "Peinazo 48×68×680 · Puerta Murano · CTK"),
    ("CTK_peinazo_48X68_630_PNZ-MURANO", "CTK", "48x68", "Peinazo 48×68×630 · PNZ Murano · CTK"),
    ("CTK_batiente_48x68_2020", "CTK", "48x68", "Batiente 48×68×2.020 · CTK"),
    ("CTK_PATA_CILINDRICA_48x68_750", "CTK", "48x68", "Pata cilíndrica 48×68×750 · CTK"),
    ("CTK_48X68_630_Pata_Cilindrica", "CTK", "48x68", "Pata 48×68×630 · Cilíndrica · CTK"),
    ("CTK_20_5x68_610_Pierna_Ferrara", "CTK", "20,5x68", "Pierna 20,5×68×610 · Ferrara · CTK"),
    # Siglas cortas en mayúsculas se conservan también en el nombre del producto.
    ("CTK_20_5x68_920_FC_Comoda", "CTK", "20,5x68", "FC 20,5×68×920 · Cómoda · CTK"),
    ("CTK_20_5X68_410_FC", "CTK", "20,5x68", "FC 20,5×68×410 · CTK"),
    ("CTK_20_5x68_420_cub_eco_2", "CTK", "20,5x68", "Cub 20,5×68×420 · Eco 2 · CTK"),
    ("CTK_Panelexp_20_5x68x630_", "CTK", "20,5x68", "Panel exp. 20,5×68×630 · CTK"),
    ("CTK_21x68x1959_Base_TROZO-DELGA2", "CTK", "20,5x68", "Base 21×68×1.959 · Trozo Delga2 · CTK"),
    ("BL_20_5x68_Mueble", "BLANK", "20,5x68", "Block mueble 20,5×68"),
    ("BL_20_5x68_Mueble-PECAS", "BLANK", "20,5x68", "Block mueble 20,5×68 · Pecas"),
    ("BL_48x68_300", "BLANK", "48x68", "Block 48×68×300"),
    ("BL_48x68_PATA_RECTANGULAR", "BLANK", "48x68", "Block pata 48×68 · Rectangular"),
    ("RR_56_Base_Americana", "RECUP", "20,5x68", "Recuperación base americana 20,5×68 · RR 56"),
    ("RR_52_Pata_Generica", "RECUP", "48x68", "Recuperación pata genérica 48×68 · RR 52"),
    ("ctk-peinazo 48x68 730 fc_PS_JR_exp", "CTK", "48x68", "Peinazo 48×68×730 · Fc PS JR Exp · CTK"),
    ("CTK_48x68_300_sofa_medula_comoda_peldano_zocalo", "BL", "48x68",
     "Block sofá 48×68×300 · Médula Cómoda Peldaño Zócalo"),
    ("CTK_peinazo", "CTK", "48x68", "Peinazo 48×68 · CTK"),
    ("CTK_48x68_300_Pata", "BLANK", "48x68", "Block pata 48×68×300"),
])
def test_nombre_claro(codigo, tipo, escuadria, esperado):
    assert nombre_claro(codigo, tipo, escuadria) == esperado


@pytest.mark.parametrize("codigo,escuadria", [
    ("Sin nombre", "48x68"), ("", "48x68"), ("   ", "48x68"),
    ("sin numeros", ""), ("CTK_48x68_730_<raro>", "48x68"),
    ("123", "48x68"), ("CTK_0x68_730_Pata", "48x68"),
    ("CTK_48x68_730", "48x68"), ("???", "48x68"),
])
def test_nombre_claro_ininterpretable_conserva_codigo(codigo, escuadria):
    assert nombre_claro(codigo, "CTK", escuadria) == codigo


def test_nombre_claro_nulos():
    assert nombre_claro(None, None, None) == ""
    assert nombre_claro(float("nan"), None, None) == "nan"


def test_nombres_claros_distinguen_colisiones_sin_mutar(produccion):
    codigos = ["CTK_48x68_730_FLEJES", "CTK_48x68_730_FLEJE", "CTK_48x68_730_PATA"]
    df = pd.DataFrame([dict(produccion.iloc[0], nombre=n, tipo="CTK") for n in codigos])
    informacion = informacion_productos(df)
    original = informacion.copy(deep=True)
    nombres = nombres_claros(informacion, "48x68")
    for codigo in codigos[:2]:
        assert nombres[codigo] == f"Fleje 48×68×730 · CTK · {codigo}"
    assert nombres[codigos[2]] == "Pata 48×68×730 · CTK"
    pd.testing.assert_frame_equal(informacion, original)
    assert nombres_claros(informacion.iloc[:0], "48x68") == {}


def test_opciones_orden_familia_largo_nominal_y_nombre(produccion):
    codigos = ["CTK_48x68_900_FLEJES_B", "CTK_48x68_FLEJES", "CTK_48x68_300_FLEJES_Z",
               "CTK_48x68_300_FLEJES_A", "BL_48x68_990_Mueble"]
    df = pd.DataFrame([dict(produccion.iloc[0], nombre=n, tipo="CTK", largo_m=100-i,
                            run_id=i+1) for i, n in enumerate(codigos)])
    informacion = informacion_productos(df)
    nombres = nombres_claros(informacion, "48x68")
    assert opciones_productos(informacion, "48x68", nombres) == [codigos[i] for i in [4, 3, 2, 0, 1]]


def test_nombres_solo_cambian_presentacion_del_pedido(produccion):
    estimacion = calcular_estimacion(produccion, ["BL_puerta", "BL_base", "CTK_peinazo"])
    original = estimacion.productos.copy(deep=True)
    pedidos = {"BL_puerta": 1000, "BL_base": 2000}
    sin_nombres = calcular_pedido(estimacion, pedidos)
    nombres = nombres_claros(informacion_productos(produccion), "48x68")
    con_nombres = calcular_pedido(estimacion, pedidos, nombres=nombres)
    assert (con_nombres.volumen, con_nombres.minimo, con_nombres.maximo, con_nombres.producto_limitante) == (
        sin_nombres.volumen, sin_nombres.minimo, sin_nombres.maximo, sin_nombres.producto_limitante)
    assert "Block puerta 48×68" in con_nombres.advertencia
    assert "BL_puerta" not in con_nombres.advertencia
    pd.testing.assert_frame_equal(estimacion.productos, original)


@pytest.mark.parametrize("nombre,variante", [
    ("BL_20_5x68_Base_", "BL_20_5x68_Base"),
    ("BL_20_5x68_Mueble_", "BL_20_5x68_Mueble"),
    ("BL_20_5x68_Base_medula__", "BL_20_5x68_Base_medula"),
    ("20_5x68_505_cub_box_", "CTK_20_5x68_505_cub_box"),
    ("CTK_peinazo_48X68_680_PTA-MURANO", "CTK_peinazo_48x68_680_PTA_MURANO"),
    *[(f"20_5X68_{largo}_FLEJES_EXP", f"CTK_20_5X68_{largo}_FLEJES_EXP")
      for largo in (1000, 1300, 1920, 1990)],
    ("20_5X68X622_MASONITE_CLEAR_", "CTK_20_5X68X622_MASONITE_CLEAR_"),
    (" _CTK__20_5x68 - FLEJE-- ", "20_5x68_FLEJE"),
    # Largo pegado a la sección con «x» o separado con «_».
    ("CTK_Panelexp_20_5x68x1000", "CTK_panelexp_20_5x68_1000"),
    ("CTK_48x68x2120_prueba", "CTK_48x68_2120_prueba"),
])
def test_clave_producto_une_variantes(nombre, variante):
    assert clave_producto(nombre) == clave_producto(variante)
    if "20_5" in nombre:
        assert "20_5" in clave_producto(nombre)


@pytest.mark.parametrize("nombre,otro", [
    ("CTK_20_5X68X889_MASONITE", "CTK_20_5X68X889_MASONITE_NUDOSO"),
    ("cub_eco_", "cub_eco_2"),
    ("20_5x68", "205x68"),
    ("20_5x68", "20x5x68"),
])
def test_clave_producto_conserva_productos_distintos(nombre, otro):
    assert clave_producto(nombre) != clave_producto(otro)


@pytest.mark.parametrize("nombre,escuadria,esperado", [
    ("CTK_peinazo_48x122_730_BARI", "48x68", False),
    ("CTK_20_5x84_690_Sofa_", "20,5x68", False),
    ("CTK_20_5x52_420_cub_eco", "20,5x68", False),
    ("CTK_21x52_814_Sofa", "20,5x68", False),
    ("CTK_21x68", "20,5x68", True),
    ("CTK_19x68_920_FC_Comoda", "20,5x68", False),
    ("CTK_20_5x84_1130_cub_manchester", "20,5x68", False),
    ("CTK_48X68_610_MUESTRA-IKEA", "48x68", False),
    ("CTK_48x68x2120_prueba", "48x68", False),
    ("BL_20_5x68_MuESTRAS", "20,5x68", False),
    ("CTK_20_5x68_1550_MUESTRA", "20,5x68", False),
    ("Sin sección", "48x68", True),
    ("CTK_20_x68_990_fleje_JR", "20,5x68", True),
    ("CTK_48X68_1000_FLEJES_EXP", "48x68", True),
    ("CTK_20.5 X 68", "20_5x68", True),
    ("CTK_20,5x68", "sin sección", True),
    ("CTK_19.5x69", "20,5x68", True),
    ("CTK_19.4x68", "20,5x68", False),
    ("CTK_20.5x69.1", "20,5x68", False),
    ("CTK_48x122_48x68", "48x68", False),
])
def test_producto_para_pedido(nombre, escuadria, esperado):
    assert producto_para_pedido(nombre, familia_producto(nombre), escuadria) is esperado


def test_producto_para_pedido_respeta_familia_sin_marca_en_nombre():
    assert not producto_para_pedido("Especial", "Muestras y pruebas", "48x68")


@pytest.mark.parametrize("nombre,tipo,esperado", [
    ("BL_48x68_puerta", "BLANK", "Block puerta"),
    ("bl_20_5x68_mueble_", "BLANK", "Block mueble"),
    ("bl_32x84_mue_acicula_mancha", "BLANK", "Block mueble"),
    ("bl_20_5x75_base_medula", "BLANK", "Block base"),
    ("bl_42x84_350_patas_respaldo", "BLANK", "Block pata"),
    ("bl_20_7x111_blanks_ee_uu", "BLANK", "Block blanks EE.UU."),
    ("bl_20_5x119_420_fc_block", "BLANK", "Block FC"),
    ("bl_48x68_300", "BLANK", "Block otros"),
    ("CTK_peinazo_48X68_630", "CTK", "Peinazo"),
    ("CTK_batiente_48x68_2020", "CTK", "Batiente"),
    ("CTK_48X68_1920_FLEJES_EXP", "CTK", "Fleje"),
    ("ctk_20_5x115_1959_base_larguero", "CTK", "Larguero"),
    ("ctk_20_5x68_420_cub_eco-fc", "CTK", "Cub"),
    ("ctk_20_5x68_970_fc_comoda", "CTK", "FC"),
    ("ctk_20_5x84_720_ps_king", "CTK", "PS"),
    ("CTK_PATA_CILINDRICA_48x68_750", "CTK", "Pata"),
    ("ctk_35x68_750_cilindrica", "CTK", "Pata"),
    ("ctk_20_5x84_2002_sof_pangrati", "CTK", "Sofá"),
    ("ctk_panelexp_17x68x630", "CTK", "Panel exp."),
    ("taco_pallet_42x84_1000", "TACO", "Pallet y taco"),
    ("RR_52_Pata_Generica", "RECUP", "Recuperación"),
    ("20_5x84x889_masonite_nudoso_", "CTK", "Masonite"),
    ("BL board", None, "Otros CTK"),
    ("BL_board", None, "Block board"),
    ("puerta", " blank ", "Block puerta"),
    ("base", "Block", "Block base"),
    ("pieza_ee_uu", "BLANK", "Block blanks EE.UU."),
    ("pnz-48 68", "CTK", "Peinazo"),
    ("pallet", "CTK", "Pallet y taco"),
    ("pieza", "PALLET", "Pallet y taco"),
    ("base_peru", "CTK", "Base"),
    ("pierna", "CTK", "Pierna"),
    ("panel", "CTK", "Panel exp."),
    ("tabla_picar", "CTK", "Tabla de picar"),
    ("muestra", "CTK", "Muestras y pruebas"),
    ("prueba", "CTK", "Muestras y pruebas"),
    ("especial", "CTK", "Otros CTK"),
    ("bl_puerta_pallet", "RECUP", "Recuperación"),
    ("bl_puerta_pallet", "BLANK", "Pallet y taco"),
    ("bl_puerta_patas_base", "BLANK", "Block puerta"),
])
def test_reglas_familia(nombre, tipo, esperado):
    assert familia_producto(nombre, tipo) == esperado


@pytest.fixture
def produccion():
    comun = dict(fecha=date(2026, 12, 10), escuadria="48x68", tipo="BLANK", es_rechazo=False, turno=1)
    filas = [
        dict(run_id=1, nombre="BL_puerta", volumen_nominal_pct=.4, volumen_nominal_m3=2., cantidad_pcs=100),
        dict(run_id=1, nombre=" bl_PUERTA ", volumen_nominal_pct=.1, volumen_nominal_m3=1., cantidad_pcs=50),
        dict(run_id=1, nombre="CTK_peinazo", tipo="CTK", volumen_nominal_pct=.3, volumen_nominal_m3=1., cantidad_pcs=100),
        dict(run_id=2, nombre="BL_puerta", volumen_nominal_pct=.3, volumen_nominal_m3=3., cantidad_pcs=150),
        dict(run_id=2, nombre="BL_base", volumen_nominal_pct=.2, volumen_nominal_m3=.1, cantidad_pcs=1),
        dict(run_id=3, nombre="BL_base", volumen_nominal_pct=.1, volumen_nominal_m3=.2, cantidad_pcs=2),
        dict(run_id=3, nombre="CTK_peinazo", tipo="CTK", volumen_nominal_pct=.4, volumen_nominal_m3=1., cantidad_pcs=100),
    ]
    df = pd.DataFrame([comun | fila for fila in filas])
    df["run_numero"] = df.run_id + 410
    df.loc[df.run_id == 2, "fecha"] = date(2026, 12, 9)
    df.loc[df.run_id == 3, "fecha"] = date(2026, 12, 8)
    return df


@pytest.mark.parametrize("variante,elegido,mostrado", [
    # Gana la variante con más volumen y se muestra sin el «_» final sobrante.
    ("BL_20_5x68_Base", "BL_20_5x68_Base_", "BL_20_5x68_Base"),
    ("20_5X68_1000_FLEJES_EXP", "CTK_20_5X68_1000_FLEJES_EXP", "CTK_20_5X68_1000_FLEJES_EXP"),
])
def test_base_unifica_variantes_y_suma_mismo_run(produccion, variante, elegido, mostrado):
    df = pd.DataFrame([
        dict(produccion.iloc[0], run_id=run, nombre=nombre, tipo="CTK",
             volumen_nominal_m3=v, volumen_nominal_pct=v/10, cantidad_pcs=v*100, largo_m=v*80)
        for run, nombre, v in [(1, variante, 1), (1, elegido, 3), (2, variante, 2), (3, elegido, 4)]
    ])
    original = df.copy(deep=True)
    base = base_produccion(df)
    assert base.producto.tolist() == [mostrado] * 4
    assert informacion_productos(df).loc[mostrado, "runs"] == 3
    resultado = calcular_estimacion(df, [variante, elegido])
    assert resultado.runs == 3 and resultado.runs_usados.buscados.tolist() == [1, 1, 1]
    producto = resultado.productos.iloc[0]
    assert producto.producto == mostrado and producto.runs == 3
    assert producto.m3_por_pieza == pytest.approx(.01)
    assert producto.largo_mm == pytest.approx(800)
    assert resultado.totales_por_run.sort_index().porcentaje.tolist() == pytest.approx([40, 20, 40])
    assert producto.unidades == pytest.approx((100/3)/.01)
    pd.testing.assert_frame_equal(df, original)


@pytest.mark.parametrize("filas,elegido", [
    ([("CTK_X", 1, 4), ("X", 2, 1), ("X", 3, 1)], "CTK_X"),
    ([("CTK_X", 1, 2), ("X", 2, 1), ("X", 3, 1)], "X"),
    ([("x_", 1, 2), ("X", 2, 2)], "X"),
    ([("CTK_X", 1, 1), ("CTK_X", 1, 1), ("X", 2, 1), ("X", 3, 1)], "X"),
])
def test_variante_presentada_desempata_por_runs_y_nombre(produccion, filas, elegido):
    df = pd.DataFrame([dict(produccion.iloc[0], nombre=n, run_id=r, volumen_nominal_m3=v)
                       for n, r, v in filas])
    assert set(base_produccion(df).producto) == {elegido}
    assert set(base_produccion(df.iloc[::-1]).producto) == {elegido}


def test_productos_ocultos_conservan_aporte_al_calculo(produccion):
    nombres = ["CTK_48x68_1000_FLEJES_EXP", "CTK_48x68_MUESTRA", "CTK_48x122_peinazo", "BL_48x122_Base"]
    df = pd.DataFrame([dict(produccion.iloc[0], nombre=n, tipo="CTK", volumen_nominal_pct=.1)
                       for n in nombres])
    resultado = calcular_estimacion(df, [nombres[0]])
    assert resultado.fuera_programa["productos"] == 2
    assert resultado.fuera_programa["porcentaje"] == pytest.approx(20)
    assert resultado.productos.set_index("producto").loc[nombres[0], "porcentaje"] == pytest.approx(30)
    assert resultado.sale_ademas["porcentaje"] == pytest.approx(10)
    assert resultado.porcentaje == pytest.approx(40)


def test_programas_unifican_suman_y_no_mutan(produccion):
    original = produccion.copy(deep=True)
    programas = programas_por_run(produccion).set_index("run_id")
    assert programas.loc[1, "productos"] == {"BL_puerta", "CTK_peinazo"}
    assert programas.loc[1, "rendimiento"] == pytest.approx(80)
    assert programas.loc[1, "run_numero"] == 411
    assert programas.loc[1, "turno"] == 1
    assert len(programas) == 3
    pd.testing.assert_frame_equal(produccion, original)


def test_cobertura_completa_parecido_fecha_y_limite(produccion):
    assert COINCIDENCIA_MINIMA == .5 and MAXIMO_RUN == 10
    candidatos = coincidencias_por_run(produccion, [" BL_PUERTA ", "CTK_peinazo"])
    assert candidatos.run_id.tolist() == [1, 2, 3]
    assert candidatos.cobertura.tolist() == pytest.approx([1, .5, .5])
    assert candidatos.parecido.tolist() == pytest.approx([1, .5, .5])
    assert candidatos.comunes.tolist() == [2, 1, 1]
    resultado = calcular_estimacion(produccion, ["BL_puerta", "CTK_peinazo"])
    assert resultado.runs_usados.run_id.tolist() == [1] and not resultado.parcial
    # Block no elegido no penaliza: RUN 2 es más parecido pese a ser más antiguo.
    resultado = calcular_estimacion(produccion, ["BL_puerta"])
    assert resultado.runs_usados.run_id.tolist() == [2, 1]
    assert resultado.runs_usados.parecido.tolist() == [1, .5]
    muchos = []
    for i in range(15):
        copia = produccion.loc[produccion.run_id == 1].copy()
        copia["run_id"] = i + 10
        copia["fecha"] = date(2026, 10, 1) + timedelta(days=i)
        muchos.append(copia)
    resultado = calcular_estimacion(pd.concat(muchos), ["BL_puerta", "CTK_peinazo"])
    assert resultado.runs == 10
    assert resultado.runs_usados.run_id.tolist() == list(range(24, 14, -1))


def test_promedio_ceros_rangos_totales_y_perdida(produccion):
    original = produccion.copy(deep=True)
    programa = ["BL_puerta", "BL_base", "CTK_peinazo"]
    estimacion = calcular_estimacion(produccion, programa)
    assert estimacion.runs == 3
    productos = estimacion.productos.set_index("producto")
    puerta = productos.loc["BL_puerta"]
    assert puerta.porcentaje == pytest.approx(80/3)
    assert puerta.m3_min == 0 and puerta.m3_max == pytest.approx(50)
    assert puerta.unidades_min == 0 and puerta.unidades_max == pytest.approx(2500)
    assert puerta.m3_por_pieza == pytest.approx(.02)
    assert puerta.unidades == pytest.approx(puerta.m3/.02)
    assert puerta.runs == 2
    assert estimacion.volumen_producto == pytest.approx(60)
    assert estimacion.productos.m3.sum() == pytest.approx(estimacion.totales_por_run.m3.mean())
    assert estimacion.familias.m3.sum() == pytest.approx(60)
    total, perdida = list(estimacion.resumen.itertuples())
    assert (total.m3_min, total.m3_max) == pytest.approx((50, 80))
    # No se suman los extremos por producto: esos extremos no ocurren juntos.
    assert total.m3_max != pytest.approx(estimacion.productos.m3_max.sum())
    assert (perdida.m3, perdida.m3_min, perdida.m3_max) == pytest.approx((40, 20, 50))
    assert estimacion.perdida_m3 == pytest.approx(40) and estimacion.perdida_pct == pytest.approx(40)
    assert estimacion.porcentaje == pytest.approx(60)
    doble = calcular_estimacion(produccion, programa, 200)
    assert doble.volumen_producto == pytest.approx(120)
    assert doble.productos.unidades.sum() == pytest.approx(estimacion.productos.unidades.sum()*2)
    assert doble.productos.m3_min.tolist() == pytest.approx((estimacion.productos.m3_min*2).tolist())
    pd.testing.assert_frame_equal(produccion, original)


def test_rango_familia_es_suma_por_run(produccion):
    df = produccion.iloc[[0, 2, 3, 4]].copy()
    df["nombre"] = ["ctk_base_a", "ctk_base_b", "ctk_base_a", "ctk_base_b"]
    df["tipo"] = "CTK"
    df["volumen_nominal_pct"] = [.1, .4, .3, .1]
    df["volumen_nominal_m3"] = 1.
    df["cantidad_pcs"] = 1
    estimacion = calcular_estimacion(df, ["ctk_base_a", "ctk_base_b"])
    familia = estimacion.familias.iloc[0]
    assert familia.runs == 2
    assert (familia.m3, familia.m3_min, familia.m3_max) == pytest.approx((45, 40, 50))
    assert (familia.unidades, familia.unidades_min, familia.unidades_max) == pytest.approx((45, 40, 50))
    assert familia.m3_min != pytest.approx(estimacion.productos.m3_min.sum())


def test_unidades_muestra_elegida_respaldo_y_ausencias(produccion):
    extra = produccion.iloc[[0]].copy()
    extra["run_id"], extra["nombre"] = 99, "CTK_solo_historial"
    extra["volumen_nominal_m3"], extra["cantidad_pcs"] = 5., 10
    df = pd.concat([produccion, extra], ignore_index=True)
    # El programa ampliado solo selecciona RUN 1 (2/4). RUN 2 y 3 cubren 1/4.
    programa = ["BL_puerta", "CTK_peinazo", "CTK_solo_historial", "CTK_desconocido"]
    resultado = calcular_estimacion(df, programa)
    assert resultado.runs_usados.run_id.tolist() == [1]
    productos = resultado.productos.set_index("producto")
    respaldo = productos.loc["CTK_solo_historial"]
    assert respaldo.m3_por_pieza == .5
    assert respaldo.m3 == respaldo.unidades == respaldo.runs == 0
    assert respaldo.en_programa
    desconocido = productos.loc["CTK_desconocido"]
    assert desconocido.m3 == 0 and desconocido.runs == 0
    assert pd.isna(desconocido.unidades)
    assert pd.isna(resultado.resumen.iloc[0].unidades)
    # Se cambia el volumen/pieza de un RUN excluido; no afecta el del RUN elegido.
    df.loc[df.run_id == 2, "volumen_nominal_m3"] = 300.
    assert calcular_estimacion(df, programa).productos.set_index("producto").loc["BL_puerta", "m3_por_pieza"] == .02
    # Lo que en los RUN parecidos se fue a productos no programados se reparte
    # entre los del programa, RUN a RUN, sin cambiar el total de cada RUN.
    from scanner_app.dashboard.estimacion import base_produccion
    solo_puerta = calcular_estimacion(produccion, ["BL_puerta"])
    assert set(solo_puerta.productos.producto) == {"BL_puerta", "BL_base"}
    assert solo_puerta.productos.set_index("producto").loc["BL_base", "grupo"] == "Sale además"
    assert solo_puerta.fuera_programa["productos"] == 1
    assert set(solo_puerta.familias.familia) == {"Block puerta"}
    assert solo_puerta.productos.m3.sum() == pytest.approx(solo_puerta.volumen_producto)
    base = base_produccion(produccion)
    esperado = base.groupby("run_id").volumen_nominal_pct.sum().reindex(solo_puerta.runs_usados.run_id) * 100
    assert solo_puerta.totales_por_run.m3.tolist() == pytest.approx(esperado.tolist())
    assert calcular_estimacion(produccion, ["BL_puerta", "BL_base", "CTK_peinazo"]).fuera_programa is None


def test_sin_parecidos_informa_cercano_y_programa_vacio(produccion):
    resultado = calcular_estimacion(produccion, ["Producto nuevo"])
    assert resultado.runs == 0 and resultado.productos.empty
    assert resultado.runs_cercanos.iloc[0].run_id == 1
    assert resultado.runs_cercanos.iloc[0].parecido == 0
    assert calcular_estimacion(produccion, []).runs == 0


def test_coincidencia_prima_sobre_fecha_y_cercanos_maximo_cinco(produccion):
    df = produccion.copy()
    df.loc[df.run_id == 1, "fecha"] = date(2020, 1, 1)
    resultado = calcular_estimacion(df, ["BL_puerta", "CTK_peinazo"])
    assert resultado.runs_usados.run_id.tolist() == [1]
    copias = []
    for i in range(8):
        copia = produccion.iloc[[0]].copy()
        copia["run_id"] = 100 + i
        copia["fecha"] = date(2026, 1, 1) + timedelta(days=i)
        copias.append(copia)
    resultado = calcular_estimacion(pd.concat(copias), ["Producto nuevo"])
    assert resultado.runs == 0
    assert resultado.runs_cercanos.run_id.tolist() == [107, 106, 105, 104, 103]


def test_excluye_rechazo_sin_run_y_unifica_nulos(produccion):
    extras = pd.DataFrame([
        dict(produccion.iloc[0], run_id=99, es_rechazo=True),
        dict(produccion.iloc[0], run_id=None),
        dict(produccion.iloc[0], run_id=4, nombre=None),
    ])
    df = pd.concat([produccion, extras], ignore_index=True)
    assert base_produccion(df).run_id.nunique() == 4
    assert set(programas_por_run(df).run_id) == {1, 2, 3, 4}
    assert programas_por_run(df).set_index("run_id").loc[4, "productos"] == {"Sin nombre"}


@pytest.mark.parametrize("modo", ["vacio", "sin_run", "rechazo", "pct_nulo", "volumen_cero", "sin_piezas"])
def test_bases_limite(produccion, modo):
    df = produccion.copy()
    if modo == "vacio":
        df = pd.DataFrame()
    elif modo == "sin_run":
        df["run_id"] = None
    elif modo == "rechazo":
        df["es_rechazo"] = True
    elif modo == "pct_nulo":
        df["volumen_nominal_pct"] = None
    elif modo == "sin_piezas":
        df["cantidad_pcs"] = None
    else:
        df["volumen_nominal_m3"] = 0
    estimacion = calcular_estimacion(df, ["BL_puerta", "BL_base", "CTK_peinazo"])
    assert estimacion.runs == (3 if modo in {"pct_nulo", "volumen_cero", "sin_piezas"} else 0)
    if modo in {"volumen_cero", "sin_piezas"}:
        assert estimacion.productos.unidades.isna().all()
        assert estimacion.familias.unidades.isna().all()
    else:
        assert estimacion.volumen_producto == 0 and estimacion.perdida_m3 == 100


def test_tipo_predominante_y_no_limita_rendimiento(produccion):
    df = produccion.iloc[:3].copy()
    df["nombre"] = "producto"
    df["tipo"] = ["CTK", "RECUP", "RECUP"]
    df["volumen_nominal_m3"] = [1., 3., 2.]
    df["volumen_nominal_pct"] = .5
    resultado = calcular_estimacion(df, ["producto"])
    assert resultado.productos.iloc[0].tipo == "RECUP"
    assert resultado.productos.iloc[0].familia == "Recuperación"
    assert resultado.volumen_producto == 150 and resultado.perdida_m3 == -50


@pytest.fixture
def pagina_simulada(monkeypatch, produccion):
    monkeypatch.setattr(st, "secrets", {})
    monkeypatch.setattr(st, "connection", MagicMock(side_effect=AssertionError("Conexión real prohibida")))
    sesion = MagicMock()
    sesion.__enter__.return_value = sesion
    monkeypatch.setattr(db, "get_conn", lambda: SimpleNamespace(session=sesion))
    monkeypatch.setattr(ui, "ultima_produccion", lambda: produccion.fecha.max())
    monkeypatch.setattr(ui, "estado_carga", lambda: None)
    otra = produccion.iloc[:1].copy()
    otra["escuadria"], otra["run_id"], otra["run_numero"] = "20,5x140", 10, 999
    todas = pd.concat([produccion, otra], ignore_index=True)
    llamadas = []
    fuente = SimpleNamespace(datos=todas, llamadas=llamadas)

    def cargar(*args, **kw):
        llamadas.append(kw)
        assert kw["incluir_rechazo"] is False
        df = fuente.datos.copy()
        if kw.get("escuadria"):
            df = df[df.escuadria == kw["escuadria"]]
        return df

    monkeypatch.setattr(facts_repo, "load_production", cargar)
    st.cache_data.clear()
    yield fuente
    st.cache_data.clear()


def abrir_pagina():
    return AppTest.from_file(str(ROOT / "app_pages/estimacion.py"), default_timeout=20).run()


@pytest.mark.parametrize("escuadria,dimension", [("48x68", "48x68"), ("20,5x68", "20_5x68")])
def test_pagina_selector_unifica_y_oculta_sin_perder_runs(pagina_simulada, escuadria, dimension):
    base, fleje = f"BL_{dimension}_Base_", f"CTK_{dimension}_1000_FLEJES_EXP"
    pares = [(base.removesuffix("_"), base), (fleje.removeprefix("CTK_"), fleje)]
    filas = [
        dict(pagina_simulada.datos.iloc[0], escuadria=escuadria, run_id=run, nombre=n, tipo="CTK",
             volumen_nominal_m3=v, volumen_nominal_pct=.1)
        for a, b in pares for run, n, v in [(1, a, 1), (1, b, 3), (2, a, 1), (3, b, 3)]
    ]
    ocultos = (["CTK_peinazo_48x122_730_BARI", "CTK_48X68_610_MUESTRA-IKEA", "CTK_48x68x2120_prueba"]
               if escuadria == "48x68" else
               ["CTK_20_5x84_690_Sofa_", "CTK_20_5x52_420_cub_eco", "CTK_21x52_814_Sofa",
                "CTK_19x68_920_FC_Comoda", "CTK_20_5x84_1130_cub_manchester",
                "BL_20_5x68_MuESTRAS", "CTK_20_5x68_1550_MUESTRA"])
    filas += [dict(filas[0], nombre=n, volumen_nominal_m3=.1, volumen_nominal_pct=.01) for n in ocultos]
    pagina_simulada.datos = pd.DataFrame(filas)
    app = abrir_pagina()
    assert not app.exception, [e.message for e in app.exception]
    mostrado = base.removesuffix("_")  # sin el «_» final sobrante
    medida = "48×68" if escuadria == "48x68" else "20,5×68"
    assert app.selectbox(key="estim-agregar").options == [
        f"Block base {medida} · CTK · 3 RUN",
        f"Fleje {medida}×1.000 · EXP · CTK · 3 RUN"]
    elegir_productos(app, [mostrado, fleje])
    app.number_input(key="estim-volumen").set_value(100.).run()
    assert not app.exception, [e.message for e in app.exception]
    esperado = (80 + len(ocultos)) / 3
    total = next(f for f in filas_tabla_productos(app) if f[0] == "Total producto")
    assert total[-3:-1] == [f"{esperado:.1f}".replace(".", ",")] * 2


def html_app(app):
    return "\n".join(e.proto.body for e in app.get("html"))


def comprobar_estimacion_simplificada(app):
    assert not app.exception, [e.message for e in app.exception]
    html = html_app(app)
    con_ingreso = app.number_input(key="estim-volumen").value is not None
    con_pedido = "<th>Pedido</th>" in html
    etiquetas = (["Volumen de ingreso"] if con_ingreso else [])
    if con_pedido:
        etiquetas += ["Ingreso necesario para el pedido"]
    etiquetas += ["Rendimiento", "Producto estimado", "Pérdida estimada"]
    assert html.count('<article class="kpi ') == len(etiquetas)
    assert re.findall(r'<div class="kpi-label">(.*?)</div>', html) == etiquetas
    assert not app.get("download_button")
    contenido = html + "\n".join(m.value for m in app.markdown)
    assert all(texto not in contenido for texto in ["Confianza", "Salió en", "Basado en",
                                                   "Volumen necesario", "Volumen para el pedido"])
    # Sin «¿Cómo se calcula?» ni «RUN usados para la estimación».
    assert not app.expander
    assert "RUN usados" not in html


def elegir_productos(app, productos):
    escuadria = app.selectbox(key="estim-escuadria").value
    for producto in list(app.session_state["estim-pedido"]):
        if producto not in productos:
            app.button(key=f"estim-quitar-{escuadria}-{producto}").click().run()
            assert not app.exception, [e.message for e in app.exception]
    for producto in productos:
        if producto not in app.session_state["estim-pedido"]:
            app.selectbox(key="estim-agregar").set_value(producto).run()
            assert not app.exception, [e.message for e in app.exception]
    return app


def cantidad(app, producto, valor, medida="unid", escuadria="48x68"):
    return app.number_input(key=f"estim-cantidad-{escuadria}-{producto}-{medida}").set_value(valor).run()


def medida_producto(app, producto, valor, escuadria="48x68"):
    control = app.button_group(key=f"estim-medida-{escuadria}-{producto}")
    if valor is None:
        # AppTest 1.63 interpreta set_value(None) como «sin cambio»; el navegador
        # envía una selección vacía al deseleccionar el segmento activo.
        estados = app._tree.get_widget_states()
        for estado in estados.widgets:
            if estado.id == control.id:
                estado.string_array_value.ClearField("data")
        return app._run(estados)
    return control.set_value(valor).run()


def solo_volumen(app, productos, volumen=100.0):
    app.number_input(key="estim-volumen").set_value(volumen).run()
    elegir_productos(app, productos)
    for producto in productos:
        cantidad(app, producto, 0)
    return app


def test_pagina_tarjetas_y_tablas(pagina_simulada):
    app = abrir_pagina()
    assert not app.exception and not app.radio
    assert "estim-modo" not in app.session_state
    assert app.selectbox(key="estim-escuadria").value == "48x68"
    volumen = app.number_input(key="estim-volumen")
    assert volumen.value is None and volumen.proto.placeholder == "Opcional"
    assert (volumen.proto.min, volumen.proto.step, volumen.proto.format) == (.1, 1., "%.1f")
    assert volumen.proto.help == "Déjelo vacío para calcular el volumen que necesita el pedido."
    assert "Ingreso" in html_app(app) and "Pedido" in html_app(app)
    assert "Vacío: se calcula el volumen que necesita el pedido." in [c.value for c in app.caption]
    selector = app.selectbox(key="estim-agregar")
    assert selector.label == "Agregar producto" and selector.value is None
    assert selector.options == ["Block base 48×68 · 2 RUN", "Block puerta 48×68 · 2 RUN",
                                "Peinazo 48×68 · CTK · 2 RUN"]
    assert selector.proto.placeholder == "Buscar producto para agregar…"
    assert not app.info and not app.get("download_button")
    elegir_productos(app, ["BL_puerta", "CTK_peinazo"])
    assert not app.exception, [e.message for e in app.exception]
    assert [(n.key, n.value) for n in app.number_input] == [
        ("estim-volumen", None), ("estim-cantidad-48x68-BL_puerta-unid", 1000),
        ("estim-cantidad-48x68-CTK_peinazo-unid", 1000)]
    assert all(n.proto.label_visibility.value == n.proto.label_visibility.COLLAPSED for n in app.number_input[1:])
    assert all(m.options == ["Unid.", "m³"] and m.value == "Unid." for m in app.button_group)
    comprobar_estimacion_simplificada(app)
    html = html_app(app)
    assert "lo define Block puerta 48×68; rango habitual 40,0–40,0 m³" in html
    assert '<strong>Block puerta 48×68</strong><span class="estim-pedido-codigo">BL_puerta</span>' in html
    assert '<strong>Peinazo 48×68 · CTK</strong><span class="estim-pedido-codigo">CTK_peinazo</span>' in html
    assert '<span title="BL_puerta">Block puerta 48×68</span>' in html
    assert filas_tabla_productos(app)[0] == ["Producto", "Largo (mm)", "Pedido", "Saldrían (unid.)", "Rango (unid.)", "Saldrían (m³)", "Rendimiento (%)"]
    assert filas_tabla_productos(app)[2][2:4] == ["1.000 unid.", "1.200"]
    consultas = len(pagina_simulada.llamadas)
    app.number_input(key="estim-volumen").set_value(200.).run()
    assert not app.exception and "160,0" in html_app(app) and "40,0" in html_app(app)
    assert len(pagina_simulada.llamadas) == consultas


def test_selector_nombres_orden_y_claves_internas(pagina_simulada):
    codigos = ["CTK_48x68_900_FLEJES_EXP", "CTK_48x68_FLEJES_EXP",
               "CTK_48x68_300_FLEJES_Z", "CTK_48x68_300_FLEJES_A", "BL_48x68_990_Mueble"]
    pagina_simulada.datos = pd.DataFrame([
        dict(pagina_simulada.datos.iloc[0], nombre=n, tipo="CTK", run_id=i+1,
             largo_m=100-i, volumen_nominal_pct=.1)
        for i, n in enumerate(codigos)
    ])
    app = abrir_pagina()
    assert not app.exception, [e.message for e in app.exception]
    assert app.selectbox(key="estim-agregar").options == [
        "Block mueble 48×68×990 · CTK · 1 RUN",
        "Fleje 48×68×300 · A · CTK · 1 RUN",
        "Fleje 48×68×300 · Z · CTK · 1 RUN",
        "Fleje 48×68×900 · EXP · CTK · 1 RUN",
        "Fleje 48×68 · EXP · CTK · 1 RUN",
    ]
    elegir_productos(app, [codigos[0]])
    assert app.session_state["estim-pedido"] == [codigos[0]]
    assert app.number_input(key=f"estim-cantidad-48x68-{codigos[0]}-unid").value == 1000
    assert "lo define Fleje 48×68×900 · EXP · CTK" in html_app(app)


def test_tooltip_y_codigo_del_pedido_escapados(pagina_simulada):
    codigo = 'CTK_48x68_730_Pata_"<x>&'
    pagina_simulada.datos = pagina_simulada.datos.iloc[:1].assign(nombre=codigo, tipo="CTK")
    app = abrir_pagina()
    elegir_productos(app, [codigo])
    assert not app.exception, [e.message for e in app.exception]
    html = html_app(app)
    escapado = 'CTK_48x68_730_Pata_&quot;&lt;x&gt;&amp;'
    assert f'<span title="{escapado}">{escapado}</span>' in html
    assert f'<strong>{escapado}</strong><span class="estim-pedido-codigo">{escapado}</span>' in html
    assert '<x>' not in html


def test_colisiones_se_mantienen_al_elegir_y_quitar(pagina_simulada):
    codigos = ["CTK_48x68_730_FLEJES", "CTK_48x68_730_FLEJE"]
    pagina_simulada.datos = pd.DataFrame([
        dict(pagina_simulada.datos.iloc[0], nombre=codigo, tipo="CTK", volumen_nominal_pct=.2)
        for codigo in codigos])
    app = abrir_pagina()
    for opcion in app.selectbox(key="estim-agregar").options:
        assert opcion.startswith("Fleje 48×68×730 · CTK · CTK_")
    elegir_productos(app, codigos)
    html = html_app(app)
    for codigo in codigos:
        assert f'<strong>Fleje 48×68×730 · CTK · {codigo}</strong>' in html
    elegir_productos(app, codigos[:1])
    assert f'<strong>Fleje 48×68×730 · CTK · {codigos[0]}</strong>' in html_app(app)


@pytest.mark.parametrize("volumen,estado,nota,detalle", [
    (100., "good", "Alcanza: sobran 60,0 m³ de ingreso", "▲ Cumple"),
    (40., "good", "Alcanza: sobran 0,0 m³ de ingreso", "▲ Cumple"),
    (20., "crit", "Faltan 20,0 m³ de ingreso", "▼ Faltan 500 unid."),
])
def test_pedido_con_ingreso_compara_tarjetas_y_estado(pagina_simulada, volumen, estado, nota, detalle):
    app = abrir_pagina()
    elegir_productos(app, ["BL_puerta", "CTK_peinazo"])
    app.number_input(key="estim-volumen").set_value(volumen).run()
    assert not app.exception, [e.message for e in app.exception]
    comprobar_estimacion_simplificada(app)
    html = html_app(app)
    assert html.count('<article class="kpi ') == 5
    assert f'<article class="kpi {estado}"><div class="kpi-label">Ingreso necesario para el pedido' in html
    assert nota in html and f'<span class="badge {estado}">{detalle}</span>' in html
    filas = filas_tabla_productos(app)
    assert filas[0][-1] == "Estado" and all(len(f) == 8 for f in filas)
    assert filas[1][0] == "Block puerta 48×68 define el volumen" and filas[1][-1] == detalle
    assert filas[-2][-1] == filas[-1][-1] == "—"


def test_solo_ingreso_y_pedido_cero(pagina_simulada):
    app = solo_volumen(abrir_pagina(), ["BL_puerta", "CTK_peinazo"])
    assert not app.exception, [e.message for e in app.exception]
    comprobar_estimacion_simplificada(app)
    assert filas_tabla_productos(app)[0] == ["Producto", "Largo (mm)", "Saldrían (unid.)", "Rango (unid.)", "Saldrían (m³)", "Rendimiento (%)"]
    assert "define el volumen" not in html_app(app)
    assert "2 productos" in [c.value for c in app.caption]
    app.number_input(key="estim-volumen").set_value(None).run()
    assert not app.exception
    assert app.info[0].value == "Ingrese el volumen de ingreso o la cantidad de al menos un producto."
    assert '<article class="kpi ' not in html_app(app)


def test_cambiar_escuadria_reinicia_programa(pagina_simulada):
    app = abrir_pagina()
    elegir_productos(app, ["BL_puerta"])
    medida_producto(app, "BL_puerta", "m³")
    app.selectbox(key="estim-escuadria").set_value("20,5x140").run()
    assert not app.exception
    assert app.session_state["estim-pedido"] == []
    assert app.selectbox(key="estim-agregar").value is None
    assert [n.key for n in app.number_input] == ["estim-volumen"]
    for clave in ["estim-cantidad-48x68-BL_puerta-unid", "estim-cantidad-48x68-BL_puerta-m3", "estim-medida-48x68-BL_puerta"]:
        assert clave not in app.session_state
    elegir_productos(app, ["BL_puerta"])
    assert app.number_input(key="estim-cantidad-20,5x140-BL_puerta-unid").value == 1000
    app.selectbox(key="estim-escuadria").set_value("48x68").run()
    assert not app.exception and app.session_state["estim-pedido"] == []
    assert "estim-cantidad-20,5x140-BL_puerta-unid" not in app.session_state


def test_programa_vacio(pagina_simulada):
    app = abrir_pagina()
    app.number_input(key="estim-volumen").set_value(100.).run()
    assert not app.exception and not app.info
    assert "Agregue los productos del pedido y las cantidades que necesita." in [c.value for c in app.caption]
    assert 'aria-label="Estimación por producto"' not in html_app(app)
    assert '<article class="kpi ' not in html_app(app)


def test_agregar_resumir_quitar_y_volver_a_agregar(pagina_simulada):
    app = abrir_pagina()
    elegir_productos(app, ["CTK_peinazo", "BL_puerta"])
    cantidad(app, "CTK_peinazo", 2000)
    assert "2 productos · 3.000 unidades" in [c.value for c in app.caption]
    medida_producto(app, "CTK_peinazo", "m³")
    assert "2 productos · 1.000 unidades · 20,0 m³" in [c.value for c in app.caption]
    assert app.selectbox(key="estim-agregar").value is None
    assert all("CTK_peinazo" not in opcion for opcion in app.selectbox(key="estim-agregar").options)
    app.button(key="estim-quitar-48x68-CTK_peinazo").click().run()
    assert not app.exception and app.session_state["estim-pedido"] == ["BL_puerta"]
    for clave in ["estim-cantidad-48x68-CTK_peinazo-unid", "estim-cantidad-48x68-CTK_peinazo-m3", "estim-medida-48x68-CTK_peinazo"]:
        assert clave not in app.session_state
    assert "1 producto · 1.000 unidades" in [c.value for c in app.caption]
    elegir_productos(app, ["BL_puerta", "CTK_peinazo"])
    assert not app.exception and app.number_input(key="estim-cantidad-48x68-CTK_peinazo-unid").value == 1000


def test_todos_agregados_y_quitar_ultimo(pagina_simulada):
    app = abrir_pagina()
    elegir_productos(app, ["CTK_peinazo", "BL_base", "BL_puerta"])
    assert not app.exception and [s.key for s in app.selectbox] == ["estim-escuadria"]
    elegir_productos(app, [])
    assert not app.exception and len(app.number_input) == 1 and not app.info
    assert 'aria-label="Estimación por producto"' not in html_app(app)
    assert 'estim-pedido-columna' not in html_app(app)
    assert app.selectbox(key="estim-agregar").value is None


def test_conversion_medidas_redondeo_singular_y_deseleccion(pagina_simulada):
    app = abrir_pagina()
    elegir_productos(app, ["BL_puerta", "CTK_peinazo"])
    cantidad(app, "BL_puerta", 0)
    cantidad(app, "CTK_peinazo", 1234)
    medida_producto(app, "CTK_peinazo", "m³")
    assert not app.exception, [e.message for e in app.exception]
    assert app.number_input(key="estim-cantidad-48x68-CTK_peinazo-m3").value == 12.3
    cantidad(app, "CTK_peinazo", 1.5, "m3")
    assert "2 productos · 1,5 m³" in [c.value for c in app.caption]
    assert filas_tabla_productos(app)[2][2] == "1,5 m³"
    medida_producto(app, "CTK_peinazo", "Unid.")
    assert not app.exception and app.number_input(key="estim-cantidad-48x68-CTK_peinazo-unid").value == 150
    cantidad(app, "CTK_peinazo", 1)
    elegir_productos(app, ["CTK_peinazo"])
    assert "1 producto · 1 unidad" in [c.value for c in app.caption]
    medida_producto(app, "CTK_peinazo", None)
    assert not app.exception and app.button_group[0].value == "Unid."
    assert app.number_input(key="estim-cantidad-48x68-CTK_peinazo-unid").value == 1
    medida_producto(app, "CTK_peinazo", "m³")
    cantidad(app, "CTK_peinazo", 1.5, "m3")
    medida_producto(app, "CTK_peinazo", None)
    assert not app.exception and app.button_group[0].value == "Unid."
    assert app.number_input(key="estim-cantidad-48x68-CTK_peinazo-unid").value == 150


def test_m3_equivalencia_pagina_y_estado(pagina_simulada):
    app = abrir_pagina()
    elegir_productos(app, ["BL_puerta", "CTK_peinazo"])
    cantidad(app, "BL_puerta", 0)
    cantidad(app, "CTK_peinazo", 150)
    tarjetas_unid = re.findall(r'<article class="kpi .*?</article>', html_app(app), re.S)
    medida_producto(app, "CTK_peinazo", "m³")
    assert not app.exception
    assert re.findall(r'<article class="kpi .*?</article>', html_app(app), re.S) == tarjetas_unid
    assert filas_tabla_productos(app)[2][2] == "1,5 m³"
    app.number_input(key="estim-volumen").set_value(1.).run()
    assert not app.exception and filas_tabla_productos(app)[2][-1] == "▼ Faltan 1,2 m³"
    assert filas_tabla_productos(app)[1][-1] == "—"
    app.number_input(key="estim-volumen").set_value(5.).run()
    assert not app.exception and filas_tabla_productos(app)[2][-1] == "▲ Cumple"


def test_conversion_sin_volumen_por_pieza_usa_iniciales(pagina_simulada):
    pagina_simulada.datos["cantidad_pcs"] = 0
    app = abrir_pagina()
    elegir_productos(app, ["BL_puerta"])
    medida_producto(app, "BL_puerta", "m³")
    assert not app.exception and app.number_input(key="estim-cantidad-48x68-BL_puerta-m3").value == 1.
    medida_producto(app, "BL_puerta", "Unid.")
    assert not app.exception and app.number_input(key="estim-cantidad-48x68-BL_puerta-unid").value == 1000
    app.number_input(key="estim-volumen").set_value(100.).run()
    assert not app.exception and "Sin datos para calcular el volumen del pedido." in html_app(app)
    assert filas_tabla_productos(app)[1][-1] == "—"


def test_detalle_del_producto_muestra_nombre_y_codigo(pagina_simulada):
    df = pagina_simulada.datos
    df["largo_m"] = [100., 125., 58., 300., 4., 5., 58., 9999.]
    app = abrir_pagina()
    elegir_productos(app, ["BL_puerta", "CTK_peinazo"])
    assert not app.exception
    html = html_app(app)
    assert '<strong>Block puerta 48×68</strong><span class="estim-pedido-codigo">BL_puerta</span>' in html
    assert '<strong>Peinazo 48×68 · CTK</strong><span class="estim-pedido-codigo">CTK_peinazo</span>' in html


def test_informacion_productos_mediana_ausencias_y_no_muta(produccion):
    df = produccion.copy()
    df["largo_m"] = [100., 125., None, 300., -1., 5., 0.]
    df.loc[df.nombre == "BL_base", "cantidad_pcs"] = 0
    original = df.copy(deep=True)
    informacion = informacion_productos(df)
    assert informacion.loc["BL_puerta", "largo_mm"] == 2000
    assert informacion.loc["BL_puerta", "runs"] == 2
    assert informacion.loc["BL_puerta", "familia"] == "Block puerta"
    assert pd.isna(informacion.loc["BL_base", "largo_mm"])
    assert pd.isna(informacion.loc["CTK_peinazo", "largo_mm"])
    pd.testing.assert_frame_equal(df, original)


def test_sin_parecidos_muestra_cercanos(pagina_simulada):
    df = pagina_simulada.datos
    df.loc[df.run_id == 1, "nombre"] = "A"
    df.loc[df.run_id == 2, "nombre"] = "B"
    df.loc[df.run_id == 3, "nombre"] = "C"
    app = abrir_pagina()
    elegir_productos(app, ["A", "B", "C"])
    assert not app.exception
    assert app.warning[0].value == "Ningún RUN de esta escuadría tuvo al menos la mitad de los productos elegidos."
    assert "RUN más cercanos" in html_app(app) and "1 de 3" in html_app(app)
    assert "33,3 %" in html_app(app)
    assert '<article class="kpi ' not in html_app(app)


@pytest.mark.parametrize("vacio", [True, False])
def test_pagina_sin_base_y_error_controlado(pagina_simulada, monkeypatch, vacio):
    def cargar(*args, **kw):
        if vacio:
            return pd.DataFrame()
        raise RuntimeError("detalle privado")

    monkeypatch.setattr(facts_repo, "load_production", cargar)
    app = abrir_pagina()
    assert not app.exception
    assert app.info if vacio else app.error
    assert "detalle privado" not in html_app(app)


def test_escape_decimales_pequenos_y_unidades_sin_datos(pagina_simulada):
    df = pagina_simulada.datos
    df.loc[df.escuadria == "48x68", "nombre"] = '<img src=x> & "Especial"'
    df.loc[df.escuadria == "48x68", "volumen_nominal_pct"] = .00001
    df.loc[df.escuadria == "48x68", "cantidad_pcs"] = 0
    app = abrir_pagina()
    solo_volumen(app, ['<img src=x> & "Especial"'])
    assert not app.exception
    html = html_app(app)
    assert '<img src=x>' not in html and '&lt;img src=x&gt; &amp; &quot;Especial&quot;' in html
    assert "&lt;0,1" in html and '<td><span class="estimacion-vacio">—</span></td>' in html


@pytest.mark.parametrize("con_pedido", [True, False])
def test_pagina_sale_ademas_y_explicacion_del_reparto(pagina_simulada, con_pedido):
    app = abrir_pagina()
    elegir_productos(app, ["BL_puerta"])
    if not con_pedido:
        solo_volumen(app, ["BL_puerta"])
    assert not app.exception
    filas = filas_tabla_productos(app)
    assert [f[0] for f in filas[2:]] == ["Sale además", "Block base 48×68", "Total producto", "Pérdida"]
    columnas = 7 if con_pedido else 6
    assert all(len(fila) == columnas for fila in filas)
    assert filas[2][1:-2] == ["—"] * (columnas - 3)
    if con_pedido:
        assert filas[3][2] == "—"
    html = html_app(app)
    assert 'padding-left:24px' in html
    assert not any("CTK_peinazo" in fila[0] for fila in filas)
    comprobar_estimacion_simplificada(app)


def test_redondeo_half_up_en_presentacion(pagina_simulada):
    df = pagina_simulada.datos
    df.loc[df.escuadria == "48x68", "nombre"] = "Producto"
    df.loc[df.escuadria == "48x68", "volumen_nominal_pct"] = .0105
    app = abrir_pagina()
    assert not app.exception
    solo_volumen(app, ["Producto"])
    # Siete filas / tres RUN: total 2,45 %, ROUND_HALF_UP da 2,5.
    assert "2,5" in html_app(app)


@pytest.fixture
def cuatro_runs(produccion):
    filas = []
    for i, (a, b) in enumerate(zip([.1, .2, .3, .8], [.4, .3, .2, .1]), start=1):
        for nombre, pct, m3, largo in [("BL_puerta_a", a, 1., 250.), ("BL_puerta_b", b, 2., 100.)]:
            filas.append(dict(produccion.iloc[0], run_id=i, run_numero=410+i,
                              fecha=date(2026, 12, 14) - timedelta(days=i), nombre=nombre,
                              volumen_nominal_pct=pct, volumen_nominal_m3=m3,
                              cantidad_pcs=100, largo_m=largo))
    return pd.DataFrame(filas)


def filas_tabla_productos(app):
    html = html_app(app).split('aria-label="Estimación por producto">')[1].split('</table>')[0]
    return [[unescape(re.sub(r"<[^>]*>", "", celda)) for celda in re.findall(r"<t[dh]>(.*?)</t[dh]>", fila)]
            for fila in re.findall(r"<tr[^>]*>(.*?)</tr>", html)]


@pytest.mark.parametrize("modo", ["sin_ingreso", "con_ingreso", "sin_cantidades"])
@pytest.mark.parametrize("runs", [3, 4])
def test_rendimiento_tarjetas_titulo_y_todas_las_filas(pagina_simulada, cuatro_runs, modo, runs):
    datos = cuatro_runs.loc[cuatro_runs.run_id <= runs].copy()
    extras = datos.drop_duplicates("run_id").assign(
        nombre="Recuperado", tipo="RECUP", volumen_nominal_pct=.05)
    pagina_simulada.datos = pd.concat([datos, extras], ignore_index=True)
    app = abrir_pagina()
    elegir_productos(app, ["BL_puerta_a", "BL_puerta_b"])
    if modo == "sin_cantidades":
        solo_volumen(app, ["BL_puerta_a", "BL_puerta_b"], volumen=137.5)
    elif modo == "con_ingreso":
        app.number_input(key="estim-volumen").set_value(137.5).run()
    comprobar_estimacion_simplificada(app)
    volumen = (1000 / (15 if runs == 3 else 12.5)) if modo == "sin_ingreso" else 137.5
    total = 55 if runs == 3 else 65
    maximo = 55 if runs == 3 else 65
    html = html_app(app)
    assert f"<h2>Lo que sale con {ui.numero(volumen, 1)} m³ de ingreso</h2>" in html
    tarjetas = dict(re.findall(
        r'<article class="kpi [^"]*"><div class="kpi-label">(.*?)</div>(.*?)</article>', html, re.S))
    assert len(tarjetas) == (5 if modo == "con_ingreso" else 4)
    assert tarjetas["Rendimiento"] == (
        f'<div class="kpi-value">{ui.numero(total, 1)}<small>%</small></div>'
        f'<p class="kpi-note">rango habitual 55,0–{ui.numero(maximo, 1)} %</p>')
    nota_producto = re.search(r'<p class="kpi-note">(.*?)</p>', tarjetas["Producto estimado"])[1]
    assert nota_producto == (
        f"rango habitual {ui.numero(55 * volumen / 100, 1)}–{ui.numero(maximo * volumen / 100, 1)} m³")
    assert "%" not in nota_producto
    assert f"{ui.numero(100 - total, 1)} % · rango habitual" in tarjetas["Pérdida estimada"]

    filas = filas_tabla_productos(app)
    cabeceras = ["Producto", "Largo (mm)"]
    if modo != "sin_cantidades":
        cabeceras.append("Pedido")
    cabeceras += ["Saldrían (unid.)", "Rango (unid.)", "Saldrían (m³)", "Rendimiento (%)"]
    if modo == "con_ingreso":
        cabeceras.append("Estado")
    assert filas[0] == cabeceras
    assert all(len(fila) == len(cabeceras) for fila in filas)
    esperados = {"Block puerta 48×68 · A": 20 if runs == 3 else 35,
                 "Block puerta 48×68 · B": 30 if runs == 3 else 25,
                 "Block puerta": 50 if runs == 3 else 60,
                 "Sale además": 5, "Recuperación recuperado 48×68": 5,
                 "Total producto": total, "Pérdida": 100 - total}
    assert len(filas) == len(esperados) + 1
    for fila in filas[1:]:
        porcentaje = esperados[fila[0].removesuffix(" define el volumen")]
        assert fila[cabeceras.index("Rendimiento (%)")] == ui.numero(porcentaje, 1)
        assert fila[cabeceras.index("Saldrían (m³)")] == ui.numero(porcentaje * volumen / 100, 1)


def test_percentiles_producto_familia_total_y_perdida(cuatro_runs):
    original = cuatro_runs.copy(deep=True)
    estimacion = calcular_estimacion(cuatro_runs, ["BL_puerta_a", "BL_puerta_b"])
    a = estimacion.productos.set_index("producto").loc["BL_puerta_a"]
    assert estimacion.runs == RUN_MINIMOS_PARA_PERCENTILES == 4
    assert (a.m3_p25, a.m3_p75) == pytest.approx((17.5, 42.5))
    assert (a.unidades_p25, a.unidades_p75) == pytest.approx((1750, 4250))
    familia = estimacion.familias.iloc[0]
    total, perdida = estimacion.resumen.iloc[0], estimacion.resumen.iloc[1]
    for resumen in [familia, total]:
        assert (resumen.m3_p25, resumen.m3_p75) == pytest.approx((50, 60))
        assert (resumen.unidades_p25, resumen.unidades_p75) == pytest.approx((3375, 5125))
    assert total.m3_p25 != pytest.approx(estimacion.productos.m3_p25.sum())
    assert (perdida.m3_p25, perdida.m3_p75) == pytest.approx((40, 50))
    assert pd.isna(perdida.unidades_p25) and pd.isna(perdida.unidades_p75)
    doble = calcular_estimacion(cuatro_runs, ["BL_puerta_a", "BL_puerta_b"], 200)
    assert doble.productos.m3_p25.tolist() == pytest.approx((estimacion.productos.m3_p25 * 2).tolist())
    assert doble.productos.unidades_p75.tolist() == pytest.approx((estimacion.productos.unidades_p75 * 2).tolist())
    pd.testing.assert_frame_equal(cuatro_runs, original)


@pytest.mark.parametrize("runs,esperado", [(1, (10, 80)), (3, (10, 80)), (4, (17.5, 42.5)), (10, (17.5, 42.5))])
def test_limites_habituales_segun_numero_de_runs(runs, esperado):
    datos = dict(m3_min=10, m3_max=80, m3_p25=17.5, m3_p75=42.5)
    assert limites_habituales(datos, "m3", runs) == esperado


def test_largo_observado_ponderado_respaldo_y_sin_datos(produccion):
    df = produccion.copy()
    df["largo_m"] = [100., 125., 63., 9999., 4., 5., 100.]
    respaldo = df.loc[df.nombre == "BL_base"].assign(nombre="Solo historial", run_id=99)
    df = pd.concat([df, respaldo], ignore_index=True)
    estimacion = calcular_estimacion(df, ["BL_puerta", "CTK_peinazo", "Solo historial", "Desconocido"])
    # Solo RUN 1 alcanza 2/4. El RUN 2 no afecta el largo observado de puerta.
    assert estimacion.runs_usados.run_id.tolist() == [1]
    productos = estimacion.productos.set_index("producto")
    assert productos.loc["BL_puerta", "largo_mm"] == pytest.approx(1500)
    assert productos.loc["CTK_peinazo", "largo_mm"] == pytest.approx(630)
    assert productos.loc["Solo historial", "largo_mm"] == pytest.approx(3000)
    assert pd.isna(productos.loc["Desconocido", "largo_mm"])
    df["largo_m"] = None
    assert calcular_estimacion(df, ["BL_puerta"]).productos.largo_mm.isna().all()
    df["largo_m"] = 10
    df["cantidad_pcs"] = 0
    assert calcular_estimacion(df, ["BL_puerta"]).productos.largo_mm.isna().all()
    assert calcular_estimacion(produccion, ["BL_puerta"]).productos.largo_mm.isna().all()


@pytest.mark.parametrize("runs,coincidencia,esperado", [
    (6, .75, "Alta"), (10, 1., "Alta"), (5, .75, "Media"), (6, .7499, "Media"),
    (3, .6, "Media"), (2, 1., "Baja"), (3, .5999, "Baja"), (10, .5, "Baja"), (0, 0., "Baja"),
])
def test_nivel_confianza_bordes(runs, coincidencia, esperado):
    assert nivel_confianza(runs, coincidencia) == esperado


@pytest.mark.parametrize("familia,esperado", [
    ("Recuperación", True), ("Pallet y taco", True), ("Block puerta", True),
    ("Block otros", True), ("Block nuevo", True), ("Peinazo", False), ("Base", False),
])
def test_es_subproducto(familia, esperado):
    assert es_subproducto(familia) is esperado


def test_parcial_ordena_cobertura_antes_de_parecido_y_fecha(produccion):
    filas = []
    for run, productos in [(1, ["A", "B", "C", "X", "Y"]), (2, ["A", "B"]),
                           (3, ["A", "B"]), (4, ["A"])]:
        for producto in productos:
            filas.append(dict(produccion.iloc[0], run_id=run, nombre=producto, tipo="CTK",
                              fecha=date(2026, 12, run)))
    df = pd.DataFrame(filas)
    resultado = calcular_estimacion(df, ["A", "B", "C", "D"])
    assert resultado.parcial
    assert resultado.runs_usados.run_id.tolist() == [1, 3, 2]
    assert resultado.runs_usados.cobertura.tolist() == [.75, .5, .5]
    assert resultado.runs_usados.parecido.tolist() == [.5, .5, .5]
    # La cobertura sigue siendo el primer criterio aun con peor parecido.
    extra = pd.DataFrame([dict(df.iloc[0], nombre="Z")])
    resultado = calcular_estimacion(pd.concat([df, extra]), ["A", "B", "C", "D"])
    assert resultado.runs_usados.run_id.tolist() == [1, 3, 2]
    assert resultado.runs_usados.iloc[0].parecido == pytest.approx(3/7)
    # Con igual cobertura, el parecido prima sobre una fecha más reciente.
    df.loc[df.run_id == 2, "fecha"] = date(2026, 12, 10)
    extra = pd.DataFrame([dict(df.loc[df.run_id == 2].iloc[0], nombre="Z")])
    resultado = calcular_estimacion(pd.concat([df, extra]), ["A", "B", "C", "D"])
    assert resultado.runs_usados.run_id.tolist() == [1, 3, 2]


def test_subproductos_no_penalizan_y_elegidos_si_cuentan(produccion):
    df = pd.DataFrame([
        dict(produccion.iloc[0], run_id=1, nombre="A", tipo="CTK"),
        dict(produccion.iloc[0], run_id=1, nombre="BL_puerta", tipo="BLANK"),
        dict(produccion.iloc[0], run_id=1, nombre="Recuperado", tipo="RECUP"),
        dict(produccion.iloc[0], run_id=1, nombre="Taco", tipo="TACO"),
        dict(produccion.iloc[0], run_id=2, nombre="A", tipo="CTK"),
    ])
    candidatos = coincidencias_por_run(df, ["A"])
    assert candidatos.parecido.tolist() == [1, 1]
    candidatos = coincidencias_por_run(df, ["A", "BL_puerta", "Recuperado", "Taco"])
    assert candidatos.cobertura.tolist() == [1, .25]
    assert candidatos.parecido.tolist() == [1, .25]


def test_mezcla_reparte_principales_por_run_y_conserva_subproductos(produccion):
    filas = []
    for run, porcentajes in [(1, [.2, .1, .3, .1]), (2, [.1, .3, .2, 0])]:
        for nombre, pct, tipo in zip(["A", "B", "Principal ajeno", "BL_puerta"], porcentajes,
                                     ["CTK", "CTK", "CTK", "BLANK"]):
            if pct:
                filas.append(dict(produccion.iloc[0], run_id=run, nombre=nombre, tipo=tipo,
                                  volumen_nominal_pct=pct, volumen_nominal_m3=1., cantidad_pcs=100))
    df = pd.DataFrame(filas)
    resultado = calcular_estimacion(df, ["A", "B"])
    productos = resultado.productos.set_index("producto")
    assert productos.loc["A", "m3"] == pytest.approx((40 + 15)/2)
    assert productos.loc["B", "m3"] == pytest.approx((20 + 45)/2)
    adicional = productos.loc["BL_puerta"]
    assert not adicional.en_programa and adicional.grupo == "Sale además"
    assert (adicional.m3, adicional.m3_min, adicional.m3_max, adicional.unidades, adicional.runs) == (5, 0, 10, 500, 1)
    assert resultado.fuera_programa["productos"] == 1
    assert resultado.fuera_programa["porcentaje"] == pytest.approx(25)
    assert resultado.sale_ademas["m3"] == 5 and resultado.sale_ademas["runs"] == 1
    assert resultado.sale_ademas["unidades_min"] == 0
    assert resultado.familias.m3.sum() == pytest.approx(60)
    assert resultado.volumen_producto == pytest.approx(65)
    assert resultado.totales_por_run.sort_index().m3.tolist() == pytest.approx([70, 60])
    assert (resultado.totales_por_run.m3 + resultado.totales_por_run.perdida_m3).tolist() == [100, 100]


def test_suma_elegidos_cero_conserva_total_sin_nan(produccion):
    df = pd.DataFrame([
        dict(produccion.iloc[0], nombre="A", tipo="CTK", volumen_nominal_pct=0.),
        dict(produccion.iloc[0], nombre="B", tipo="CTK", volumen_nominal_pct=0.),
        dict(produccion.iloc[0], nombre="Ajeno", tipo="CTK", volumen_nominal_pct=.4),
        dict(produccion.iloc[0], nombre="BL_extra", tipo="BLANK", volumen_nominal_pct=.1),
    ])
    resultado = calcular_estimacion(df, ["A", "B", "Ausente"])
    assert resultado.parcial
    productos = resultado.productos.set_index("producto")
    assert productos.loc[["A", "B", "Ausente", "BL_extra"], "m3"].tolist() == [20, 20, 0, 10]
    assert resultado.totales_por_run.porcentaje.tolist() == [50]
    assert resultado.productos.m3.notna().all()


def test_sale_ademas_resume_la_suma_por_run_y_union_de_apariciones(produccion):
    filas = []
    for run, adicionales in [(1, [("BL_puerta", .1)]), (2, [("Recuperado", .3)]),
                             (3, [("BL_puerta", .2), ("Recuperado", .2)]), (4, [])]:
        for nombre, pct in [("Buscado", .4), *adicionales]:
            filas.append(dict(produccion.iloc[0], run_id=run, nombre=nombre,
                              tipo="RECUP" if nombre == "Recuperado" else "CTK",
                              volumen_nominal_pct=pct, volumen_nominal_m3=1., cantidad_pcs=100))
    resultado = calcular_estimacion(pd.DataFrame(filas), ["Buscado"])
    resumen = resultado.sale_ademas
    assert resumen["runs"] == 3
    assert (resumen["m3"], resumen["m3_min"], resumen["m3_max"], resumen["m3_p25"], resumen["m3_p75"]) == pytest.approx((20, 0, 40, 7.5, 32.5))
    assert resumen["unidades"] == pytest.approx(2000)
    assert resultado.fuera_programa is None
    assert resultado.familias.m3.sum() == pytest.approx(40)


@pytest.mark.parametrize("volumen_base", [1, 100, 250])
@pytest.mark.parametrize("runs", [3, 4])
def test_pedido_m3_equivale_a_unidades_sin_redondear(cuatro_runs, volumen_base, runs):
    estimacion = calcular_estimacion(cuatro_runs.loc[cuatro_runs.run_id <= runs],
                                    ["BL_puerta_a", "BL_puerta_b"], volumen_base)
    por_pieza = estimacion.productos.set_index("producto").m3_por_pieza
    pedidos_m3 = {"BL_puerta_a": 13.7, "BL_puerta_b": 9.3}
    pedidos_unid = {p: c / por_pieza[p] for p, c in pedidos_m3.items()}
    en_unidades = calcular_pedido(estimacion, pedidos_unid)
    en_m3 = calcular_pedido(estimacion, pedidos_m3, {p: "m³" for p in pedidos_m3})
    assert en_m3 == en_unidades
    mixto = calcular_pedido(estimacion, {"BL_puerta_a": pedidos_unid["BL_puerta_a"], "BL_puerta_b": 9.3},
                            {"BL_puerta_b": "m³"})
    assert mixto == en_unidades


def test_pedido_m3_sin_pieza_advierte_y_medida_invalida(produccion):
    estimacion = calcular_estimacion(produccion.assign(cantidad_pcs=0), ["BL_puerta"])
    resultado = calcular_pedido(estimacion, {"BL_puerta": 1.5}, {"BL_puerta": "m³"})
    assert resultado.volumen is None and "No hay datos de BL_puerta" in resultado.advertencia
    with pytest.raises(ValueError, match="medidas"):
        calcular_pedido(estimacion, {"BL_puerta": 1.5}, {"BL_puerta": "litros"})


@pytest.mark.parametrize("volumen_base", [1, 100, 250])
def test_pedido_dos_productos_limitante_y_rangos_independientes(cuatro_runs, volumen_base):
    estimacion = calcular_estimacion(cuatro_runs, ["BL_puerta_a", "BL_puerta_b"], volumen_base)
    resultado = calcular_pedido(estimacion, {"BL_puerta_a": 10000, "BL_puerta_b": 8000})
    assert resultado.producto_limitante == "BL_puerta_b"
    assert resultado.volumen == pytest.approx(8000 / 12.5)
    assert (resultado.minimo, resultado.maximo) == pytest.approx((8000/16.25, 8000/8.75))
    assert not resultado.advertencia
    # El producto que define el mínimo puede ser distinto del limitante promedio.
    resultado = calcular_pedido(estimacion, {"BL_puerta_a": 10000, "BL_puerta_b": 3700})
    assert resultado.producto_limitante == "BL_puerta_b"
    assert resultado.minimo == pytest.approx(10000/42.5)
    assert resultado.maximo == pytest.approx(10000/17.5)
    assert calcular_pedido(estimacion, {"BL_puerta_a": 10000, "BL_puerta_b": 0, "Sin datos": 0}) == calcular_volumen_necesario(estimacion, "BL_puerta_a", 10000)


def test_pedido_sin_datos_advierte_y_calcula_con_el_resto(cuatro_runs):
    estimacion = calcular_estimacion(cuatro_runs, ["BL_puerta_a", "BL_puerta_b"])
    resultado = calcular_pedido(estimacion, {"Inexistente": 1000, "BL_puerta_a": 10000})
    assert resultado.volumen == pytest.approx(10000/35)
    assert resultado.producto_limitante == "BL_puerta_a"
    assert resultado.advertencia == "No hay datos de Inexistente en los RUN usados: el volumen no lo considera."
    estimacion.productos.loc[estimacion.productos.producto == "BL_puerta_b", "unidades"] = float("nan")
    resultado = calcular_pedido(estimacion, {"BL_puerta_b": 1000, "Inexistente": 1000})
    assert resultado.volumen is resultado.minimo is resultado.maximo is resultado.producto_limitante is None
    assert len(resultado.advertencia.splitlines()) == 2


@pytest.mark.parametrize("pedidos", [{}, {"A": 0}, {"A": -1}, {"A": float("nan")},
                                      {"A": float("inf")}, {"A": 1, "B": -1}])
def test_pedido_valida_cantidades(produccion, pedidos):
    with pytest.raises(ValueError, match="cantidades"):
        calcular_pedido(calcular_estimacion(produccion, ["BL_puerta"]), pedidos)


@pytest.mark.parametrize("volumen", [0, -1, float("nan"), float("inf")])
def test_pedido_valida_volumen_entrada(produccion, volumen):
    estimacion = calcular_estimacion(produccion, ["BL_puerta"])
    estimacion.volumen_entrada = volumen
    with pytest.raises(ValueError, match="volumen de entrada"):
        calcular_pedido(estimacion, {"BL_puerta": 1000})


@pytest.mark.parametrize("volumen_base", [1, 100, 250])
def test_inverso_promedio_rango_invertido_y_reparto(cuatro_runs, volumen_base):
    estimacion = calcular_estimacion(cuatro_runs, ["BL_puerta_a", "BL_puerta_b"], volumen_base)
    resultado = calcular_volumen_necesario(estimacion, "BL_puerta_a", 10000)
    assert resultado.volumen == pytest.approx(10000 / 35)
    assert (resultado.minimo, resultado.maximo) == pytest.approx((10000 / 42.5, 10000 / 17.5))
    assert not resultado.advertencia
    # El reparto eleva la tasa del único producto elegido a [50, 50, 50, 90].
    estimacion = calcular_estimacion(cuatro_runs, ["BL_puerta_a"], volumen_base)
    resultado = calcular_volumen_necesario(estimacion, "BL_puerta_a", 10000)
    assert resultado.volumen == pytest.approx(10000 / 35)
    assert (resultado.minimo, resultado.maximo) == pytest.approx((10000 / 42.5, 10000 / 17.5))


def test_inverso_menos_de_cuatro_runs_usa_extremos(cuatro_runs):
    estimacion = calcular_estimacion(cuatro_runs.loc[cuatro_runs.run_id < 4], ["BL_puerta_a", "BL_puerta_b"])
    resultado = calcular_volumen_necesario(estimacion, "BL_puerta_a", 10000)
    assert resultado.volumen == pytest.approx(10000 / 20)
    assert (resultado.minimo, resultado.maximo) == pytest.approx((10000 / 30, 10000 / 10))


def test_inverso_ausencias_y_unidades_desconocidas(produccion):
    estimacion = calcular_estimacion(produccion, ["BL_puerta", "CTK_peinazo", "BL_base"])
    resultado = calcular_volumen_necesario(estimacion, "BL_puerta", 10000)
    assert resultado.volumen == pytest.approx(10000 / (80/3 / .02 / 100))
    assert resultado.minimo == pytest.approx(400) and resultado.maximo is None
    assert resultado.advertencia == "BL_puerta no salió en todos los RUN usados: el volumen puede ser mayor."
    estimacion = calcular_estimacion(produccion, ["BL_puerta", "CTK_peinazo", "BL_base", "Desconocido"])
    for nombre in ["Desconocido", "Fuera del programa"]:
        resultado = calcular_volumen_necesario(estimacion, nombre, 10000)
        assert resultado.volumen is None and f"No hay datos de {nombre}" in resultado.advertencia
    sin_piezas = produccion.assign(cantidad_pcs=0)
    resultado = calcular_volumen_necesario(calcular_estimacion(sin_piezas, ["BL_puerta"]), "BL_puerta", 10000)
    assert resultado.volumen is None and "No hay datos de BL_puerta" in resultado.advertencia


@pytest.mark.parametrize("cantidad", [0, -1, float("inf"), float("nan")])
def test_inverso_cantidad_invalida(produccion, cantidad):
    with pytest.raises(ValueError, match="cantidad"):
        calcular_volumen_necesario(calcular_estimacion(produccion, ["BL_puerta"]), "BL_puerta", cantidad)


def test_tabla_simple_sin_subtotales_y_total_sin_piezas(pagina_simulada):
    app = abrir_pagina()
    solo_volumen(app, ["BL_puerta", "CTK_peinazo"])
    filas = filas_tabla_productos(app)
    assert filas[0] == ["Producto", "Largo (mm)", "Saldrían (unid.)", "Rango (unid.)", "Saldrían (m³)", "Rendimiento (%)"]
    assert filas[1] == ["Block puerta 48×68", "—", "2.500", "2.500–2.500", "50,0", "50,0"]
    assert filas[2] == ["Peinazo 48×68 · CTK", "—", "3.000", "3.000–3.000", "30,0", "30,0"]
    assert filas[-2] == ["Total producto", "—", "—", "—", "80,0", "80,0"]
    assert filas[-1] == ["Pérdida", "—", "—", "—", "20,0", "20,0"]
    assert len(filas) == 5


@pytest.mark.parametrize("con_pedido", [True, False])
@pytest.mark.parametrize("runs", [3, 4])
def test_tabla_subtotal_orden_percentiles_y_tarjetas(pagina_simulada, cuatro_runs, runs, con_pedido):
    pagina_simulada.datos = cuatro_runs.loc[cuatro_runs.run_id <= runs].copy()
    app = abrir_pagina()
    assert not app.exception, [e.message for e in app.exception]
    elegir_productos(app, ["BL_puerta_a", "BL_puerta_b"])
    if con_pedido:
        cantidad(app, "BL_puerta_a", 2000 if runs == 3 else 3500)
    else:
        solo_volumen(app, ["BL_puerta_a", "BL_puerta_b"])
    filas = filas_tabla_productos(app)
    columnas = 7 if con_pedido else 6
    assert all(len(fila) == columnas for fila in filas)
    comprobar_estimacion_simplificada(app)
    orden = ["Block puerta 48×68 · B", "Block puerta 48×68 · A"] if runs == 3 else ["Block puerta 48×68 · A", "Block puerta 48×68 · B"]
    assert [f[0].removesuffix(" define el volumen") for f in filas[1:]] == ["Block puerta", *orden, "Total producto", "Pérdida"]
    if con_pedido:
        assert "Block puerta 48×68 · A define el volumen" in [f[0] for f in filas[1:]]
    assert html_app(app).count('padding-left:24px') == 2
    por_nombre = {f[0].removesuffix(" define el volumen"): f for f in filas[1:]}
    assert por_nombre["Block puerta 48×68 · A"][1] == "2.500"
    assert por_nombre["Block puerta 48×68 · B"][1] == "1.000"
    assert por_nombre["Block puerta 48×68 · A"][-3] == ("1.000–3.000" if runs == 3 else "1.750–4.250")
    assert por_nombre["Block puerta"][-3] == ("3.000–4.000" if runs == 3 else "3.375–5.125")
    assert por_nombre["Total producto"][1:-2] == ["—"] * (columnas - 3)
    assert "rango habitual 50,0–50,0 m³" in html_app(app) if runs == 3 else "rango habitual 50,0–60,0 m³" in html_app(app)
    assert "rango habitual 50,0–50,0 m³" in html_app(app) if runs == 3 else "rango habitual 40,0–50,0 m³" in html_app(app)


def test_pagina_pedido_cantidades_ceros_y_cambio_productos(pagina_simulada):
    app = abrir_pagina()
    elegir_productos(app, ["BL_puerta", "CTK_peinazo"])
    app.number_input(key="estim-cantidad-48x68-CTK_peinazo-unid").set_value(6000).run()
    assert not app.exception and "lo define Peinazo 48×68 · CTK; rango habitual 200,0–200,0 m³" in html_app(app)
    filas = filas_tabla_productos(app)
    assert "define el volumen" in filas[2][0] and "define el volumen" not in filas[1][0]
    app.number_input(key="estim-cantidad-48x68-CTK_peinazo-unid").set_value(0).run()
    assert not app.exception and "lo define Block puerta 48×68" in html_app(app)
    assert filas_tabla_productos(app)[2][2] == "—"
    app.number_input(key="estim-cantidad-48x68-BL_puerta-unid").set_value(0).run()
    assert not app.exception and app.info[0].value == "Ingrese el volumen de ingreso o la cantidad de al menos un producto."
    assert not app.get("download_button")
    elegir_productos(app, ["BL_base"])
    assert not app.exception and [n.key for n in app.number_input] == ["estim-volumen", "estim-cantidad-48x68-BL_base-unid"]


def test_pagina_pedido_advertencias_parcial_y_sin_datos(pagina_simulada):
    app = abrir_pagina()
    elegir_productos(app, ["BL_puerta", "CTK_peinazo", "BL_base"])
    assert not app.exception and "Ingreso necesario para el pedido" in html_app(app)
    avisos = [w.value for w in app.warning]
    assert avisos[0] == "Ningún RUN tuvo todos los productos elegidos: se usaron 3 RUN que tuvieron al menos la mitad."
    assert "Block puerta 48×68 no salió en todos los RUN usados: el volumen puede ser mayor." in avisos
    assert "; puede ser mayor" in html_app(app)
    comprobar_estimacion_simplificada(app)
    df = pagina_simulada.datos
    df.loc[df.nombre == "BL_base", "cantidad_pcs"] = 0
    st.cache_data.clear()
    app = abrir_pagina()
    elegir_productos(app, ["BL_puerta", "BL_base"])
    assert not app.exception
    assert "No hay datos de Block base 48×68 en los RUN usados: el volumen no lo considera." in [w.value for w in app.warning]
    assert "Ingreso necesario para el pedido" in html_app(app)
    elegir_productos(app, ["BL_base"])
    assert not app.exception and "No hay datos de Block base 48×68" in app.warning[0].value
    assert "Ingreso necesario para el pedido" not in html_app(app) and not app.get("download_button")


def test_pedido_familia_subtotal_sin_marca_y_entradas_en_filas(pagina_simulada):
    filas = []
    for nombre in ["Base", "Base larga", "Batiente", "Fleje"]:
        filas.append(dict(pagina_simulada.datos.iloc[0], nombre=nombre, tipo="CTK",
                          volumen_nominal_pct=.2, volumen_nominal_m3=1., cantidad_pcs=100))
    pagina_simulada.datos = pd.DataFrame(filas)
    app = abrir_pagina()
    elegir_productos(app, ["Base", "Base larga", "Batiente", "Fleje"])
    assert not app.exception, [e.message for e in app.exception]
    assert len(app.number_input) == 5
    columnas = [c for c in app.columns if c.number_input and c.number_input[0].key != "estim-volumen"]
    assert len(columnas) == 4 and all(len(c.number_input) == 1 for c in columnas)
    filas = filas_tabla_productos(app)
    assert filas[1][0] == "Base" and filas[1][2] == "—"
    assert filas[2][0] == "Base 48×68 · CTK define el volumen"
    assert html_app(app).count('class="estimacion-limitante"') == 1
