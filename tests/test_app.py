"""AppTest de todas las páginas, con base y Drive simulados."""

from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from scanner_app import db, drive_sync, sync_ui
from scanner_app.dashboard import ui
from scanner_app.repository import drive_repo, facts_repo, master_repo, runs_repo

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def sin_servicios_reales(monkeypatch):
    # Cualquier acceso accidental a la conexión real hace fallar la prueba.
    monkeypatch.setattr(st, "connection", MagicMock(side_effect=AssertionError("Conexión real prohibida en pruebas")))
    session = MagicMock()
    session.__enter__.return_value = session
    monkeypatch.setattr(db, "get_conn", lambda: SimpleNamespace(session=session))
    monkeypatch.setattr(ui, "get_conn", db.get_conn)
    monkeypatch.setattr(sync_ui, "get_conn", db.get_conn)
    monkeypatch.setattr(sync_ui, "configuracion_drive", lambda: None)
    monkeypatch.setattr(drive_repo, "estado", lambda conn: None)
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [])
    monkeypatch.setattr(ui, "ultima_produccion", lambda: date.today())
    monkeypatch.setattr(master_repo, "get_escuadrias_distintas", lambda conn: ["21x100"])
    st.cache_data.clear()
    yield
    st.cache_data.clear()


@pytest.fixture
def datos(monkeypatch):
    fecha = date.today()
    df = pd.DataFrame([
        dict(run_id=1, nombre="BL_21X100_Base", fecha=fecha, turno=1, es_rechazo=False,
             escuadria="21x100", tipo="BLANK", asignacion="PRODUCTO PRINCIPAL",
             destino_recuperacion=None, volumen_nominal_m3=1234.56, largo_m=500,
             cantidad_pcs=200, volumen_nominal_pct=0.75, operador="Operador A", total_cortes=120),
        dict(run_id=2, nombre="RR_21X100_Base", fecha=fecha, turno=2, es_rechazo=False,
             escuadria="21x100", tipo="RECUP", asignacion="RECUPERACIÓN",
             destino_recuperacion="RECUP", volumen_nominal_m3=10, largo_m=20,
             cantidad_pcs=10, volumen_nominal_pct=0.1, operador="Operador B", total_cortes=40),
    ])
    monkeypatch.setattr(facts_repo, "load_production", lambda *a, **kw: df.copy())
    monkeypatch.setattr(runs_repo, "list_runs", lambda *a, **kw: pd.DataFrame([
        dict(run_numero=401, nombre_archivo="RUN_401.xlsx", fecha=fecha, turno=1,
             volumen_nominal_total_m3=1234.56, creado_en=datetime.now(timezone.utc), es_rechazo=False)
    ]))
    monkeypatch.setattr(master_repo, "get_all", lambda *a: pd.DataFrame([
        dict(nombre="BL_21X100_Base", escuadria="21x100", tipo="BLANK", asignacion="PRODUCTO PRINCIPAL",
             espesor_mm=21.0, ancho_mm=100.0, fecha_referencia=fecha)
    ]))
    return df


@pytest.mark.parametrize("pagina", ["dashboard", "rendimiento_mensual", "indice_rendimiento", "tabla_maestra", "cargas"])
def test_paginas_con_datos(pagina, datos):
    app = AppTest.from_file(str(ROOT / "app_pages" / f"{pagina}.py")).run(timeout=20)
    assert not app.exception, [e.message for e in app.exception]
    if pagina in ["dashboard", "rendimiento_mensual", "indice_rendimiento"]:
        assert app.metric
        assert all(m.proto.show_border for m in app.metric)


@pytest.mark.parametrize("pagina", ["dashboard", "rendimiento_mensual", "indice_rendimiento", "tabla_maestra", "cargas"])
def test_paginas_vacias(pagina, monkeypatch):
    monkeypatch.setattr(facts_repo, "load_production", lambda *a, **kw: pd.DataFrame())
    monkeypatch.setattr(runs_repo, "list_runs", lambda *a, **kw: pd.DataFrame())
    monkeypatch.setattr(master_repo, "get_all", lambda *a: pd.DataFrame())
    app = AppTest.from_file(str(ROOT / "app_pages" / f"{pagina}.py")).run(timeout=20)
    assert not app.exception, [e.message for e in app.exception]
    assert app.info


def test_navegacion_y_frescura(datos, monkeypatch):
    monkeypatch.setattr(ui, "ultima_produccion", lambda: date(2020, 1, 1))
    app = AppTest.from_file(str(ROOT / "streamlit_app.py")).run(timeout=20)
    assert not app.exception, [e.message for e in app.exception]
    assert any("Datos al 01-01-2020" in w.value for w in app.warning)
    for pagina in ["rendimiento_mensual", "indice_rendimiento", "tabla_maestra", "cargas"]:
        app.switch_page(f"app_pages/{pagina}.py").run(timeout=20)
        assert not app.exception, [e.message for e in app.exception]


def test_cargas_sin_credenciales(datos):
    app = AppTest.from_file(str(ROOT / "app_pages/cargas.py")).run(timeout=20)
    assert any("no está configurada" in m.value for m in app.info)
    assert app.button[0].label == "Sincronizar ahora" and app.button[0].disabled


def test_conflicto_con_dialogo(datos, monkeypatch):
    monkeypatch.setattr(sync_ui, "configuracion_drive", lambda: ({}, "root"))
    fila = dict(drive_file_id="id", nombre="RUN_401_ACTUALIZADO.xlsx", ruta_carpeta="Trozado/12 Diciembre",
                estado="conflicto", run_numero=401, detalle="RUN_401 ya existe como RUN_401.xlsx.",
                procesado_en=datetime.now(timezone.utc))
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [fila])
    ejecutar = MagicMock(return_value=drive_sync.ResultadoSync())
    monkeypatch.setattr(sync_ui, "ejecutar_sync", ejecutar)
    app = AppTest.from_file(str(ROOT / "app_pages/cargas.py")).run(timeout=20)
    assert not app.exception
    next(b for b in app.button if b.label == "Reemplazar con la versión de Drive").click().run()
    assert not app.exception, [e.message for e in app.exception]
    ejecutar.assert_not_called()
    next(b for b in app.button if b.label == "Confirmar reemplazo").click().run()
    assert not app.exception
    ejecutar.assert_called_once_with(reemplazo=fila)


def test_inicio_con_drive_simulado(datos, monkeypatch):
    monkeypatch.setattr(sync_ui, "configuracion_drive", lambda: ({}, "root"))
    monkeypatch.setattr(sync_ui, "motor", MagicMock())
    service = MagicMock()
    monkeypatch.setattr(sync_ui, "crear_servicio", lambda creds: service)
    sincronizar = MagicMock(return_value=drive_sync.ResultadoSync())
    monkeypatch.setattr(sync_ui, "sincronizar", sincronizar)
    app = AppTest.from_file(str(ROOT / "streamlit_app.py")).run(timeout=20)
    assert not app.exception, [e.message for e in app.exception]
    assert sincronizar.call_args.kwargs["automatico"]
    service.close.assert_called_once()


def test_fechas_invalidas(datos):
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py")).run(timeout=20)
    app.segmented_control(key="dash_preset").set_value("Personalizado").run()
    app.date_input(key="dash_desde").set_value(date(2026, 12, 31))
    app.date_input(key="dash_hasta").set_value(date(2026, 12, 1)).run()
    assert not app.exception
    assert any("Desde" in w.value for w in app.warning)


@pytest.mark.parametrize("pagina", ["dashboard", "rendimiento_mensual", "indice_rendimiento", "tabla_maestra", "cargas"])
def test_error_de_base_muestra_mensaje_simple(pagina, datos, monkeypatch):
    falla = MagicMock(side_effect=RuntimeError("detalle privado de conexión"))
    monkeypatch.setattr(master_repo, "get_escuadrias_distintas", falla)
    monkeypatch.setattr(master_repo, "get_all", falla)
    monkeypatch.setattr(runs_repo, "list_runs", falla)
    app = AppTest.from_file(str(ROOT / "app_pages" / f"{pagina}.py")).run(timeout=20)
    assert not app.exception
    assert app.error
    assert not any("privado" in e.value for e in app.error)


def test_falla_de_drive_no_interrumpe_dashboard(datos, monkeypatch):
    monkeypatch.setattr(sync_ui, "configuracion_drive", lambda: ({}, "root"))
    monkeypatch.setattr(sync_ui, "motor", MagicMock())
    monkeypatch.setattr(sync_ui, "crear_servicio", MagicMock(side_effect=RuntimeError("sin red")))
    app = AppTest.from_file(str(ROOT / "streamlit_app.py")).run(timeout=20)
    assert not app.exception
    assert app.metric
    assert any("No se pudo sincronizar" in w.value for w in app.warning)
