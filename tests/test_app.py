"""AppTest de todas las páginas, con base y Drive simulados."""

from datetime import date, datetime, timedelta, timezone
import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from scanner_app import db, drive_sync, sync_ui
from scanner_app.dashboard import ui
from scanner_app.repository import drive_repo, facts_repo, master_repo, runs_repo

ROOT = Path(__file__).resolve().parents[1]


def html_app(app):
    return "\n".join(elemento.proto.body for elemento in app.get("html"))


def graficos_app(app):
    from streamlit.dataframe_util import convert_arrow_bytes_to_pandas_df

    graficos = []
    for elemento in app.get("vega_lite_chart"):
        spec = json.loads(elemento.proto.spec)
        spec["datasets"] = {
            d.name: convert_arrow_bytes_to_pandas_df(d.data.data).to_dict("records")
            for d in elemento.proto.datasets
        }
        graficos.append(spec)
    return graficos


def tarjetas_app(app):
    return re.findall(r'<article class="kpi .*?</article>', html_app(app), re.S)


@pytest.fixture(autouse=True)
def sin_servicios_reales(monkeypatch):
    # Cualquier acceso accidental a la conexión real hace fallar la prueba.
    monkeypatch.setattr(st, "secrets", {})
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


@pytest.mark.parametrize("pagina", ["dashboard", "datos"])
def test_paginas_con_datos(pagina, datos):
    app = AppTest.from_file(str(ROOT / "app_pages" / f"{pagina}.py"), default_timeout=20).run(timeout=20)
    assert not app.exception, [e.message for e in app.exception]
    if pagina == "dashboard":
        html = html_app(app)
        assert 'class="kpis"' in html
        assert 'class="kpi ' in html
        assert not app.sidebar.selectbox
        assert len(app.date_input) == 2
        assert app.selectbox(key="dash" + "_preset").value == "Últimos 30 días"
        assert all(e.label == "Ver detalle" for e in app.expander)
        assert not any(c.value.startswith("Período:") for c in app.caption)


@pytest.mark.parametrize("pagina", ["dashboard", "datos"])
def test_paginas_y_graficos_con_calidad_none(pagina, datos, monkeypatch):
    datos["calidad"] = None
    maestra = master_repo.get_all(None)
    maestra["calidad"] = None
    monkeypatch.setattr(master_repo, "get_all", lambda *args: maestra.copy())
    app = AppTest.from_file(str(ROOT / "app_pages" / f"{pagina}.py"), default_timeout=20).run(timeout=20)
    assert not app.exception, [e.message for e in app.exception]
    if pagina != "datos":
        assert 'class="kpis"' in html_app(app)


@pytest.mark.parametrize("pagina", ["dashboard", "datos"])
def test_paginas_vacias(pagina, monkeypatch):
    monkeypatch.setattr(facts_repo, "load_production", lambda *a, **kw: pd.DataFrame())
    monkeypatch.setattr(runs_repo, "list_runs", lambda *a, **kw: pd.DataFrame())
    monkeypatch.setattr(master_repo, "get_all", lambda *a: pd.DataFrame())
    app = AppTest.from_file(str(ROOT / "app_pages" / f"{pagina}.py"), default_timeout=20).run(timeout=20)
    assert not app.exception, [e.message for e in app.exception]
    assert app.info


def test_navegacion_y_frescura(datos, monkeypatch):
    monkeypatch.setattr(ui, "ultima_produccion", lambda: date(2020, 1, 1))
    app = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=20).run(timeout=20)
    assert not app.exception, [e.message for e in app.exception]
    assert "RUN hasta 01-01-2020" in html_app(app)
    assert "Indicadores de Trozado" in html_app(app)
    assert [enlace.proto.label for enlace in app.get("page_link")] == [
        "Inicio", "Estimación Pedido", "Datos y cargas"]
    assert all(not enlace.proto.icon for enlace in app.get("page_link"))
    for pagina in ["datos", "dashboard"]:
        app.switch_page(f"app_pages/{pagina}.py").run(timeout=20)
        assert not app.exception, [e.message for e in app.exception]


def test_datos_sin_credenciales(datos):
    app = AppTest.from_file(str(ROOT / "app_pages/datos.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    assert not any(b.label == "Sincronizar ahora" for b in app.button)
    assert 'class="badge warn"' in html_app(app)
    assert "Aún no se ha realizado una sincronización; verifique que el PC de planta esté encendido." in html_app(app)


@pytest.mark.parametrize("configurada", [False, True])
@pytest.mark.parametrize("horas,advertir", [(1, False), (3, True)])
def test_datos_muestra_estado_conflictos_e_historial(datos, monkeypatch, horas, advertir, configurada):
    monkeypatch.setattr(sync_ui, "configuracion_drive", lambda: object() if configurada else None)
    final = datetime.now(timezone.utc) - timedelta(hours=horas)
    monkeypatch.setattr(drive_repo, "estado", lambda conn: dict(iniciado_en=final, finalizado_en=final, detalle=None, cargados=3))
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [dict(
        drive_file_id="local:RUN_401.xlsx", nombre="RUN_401.xlsx", ruta_carpeta="Trozado",
        estado="conflicto", run_numero=401, detalle="Revisar versión", procesado_en=final)])
    app = AppTest.from_file(str(ROOT / "app_pages/datos.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    html = html_app(app)
    assert ("más de 2 horas" in html) is advertir
    assert any(b.label == "Sincronizar ahora" for b in app.button) is configurada
    assert any(b.label == "Reemplazar con la versión de Drive" for b in app.button) is configurada
    assert any("Los conflictos se resuelven desde la app en el PC de planta." in c.value for c in app.caption) is not configurada
    if not advertir:
        fecha = final.astimezone(ZoneInfo("America/Santiago")).strftime("%d-%m-%Y %H:%M")
        assert f"Carga al día · última sincronización {fecha} (hora de Chile)" in html
    assert "Revisar versión" in html
    assert "Archivos que requieren revisión" in html
    assert any(c.value == "1 conflicto" for c in app.caption)
    assert app.dataframe[-1].value.iloc[0]["run_numero"] == 401


def test_conflicto_con_dialogo(datos, monkeypatch):
    monkeypatch.setattr(sync_ui, "configuracion_drive", lambda: drive_sync.FuenteDriveAPI(MagicMock(), "root"))
    fila = dict(drive_file_id="id", nombre="RUN_401_ACTUALIZADO.xlsx", ruta_carpeta="Trozado/12 Diciembre",
                estado="conflicto", run_numero=401, detalle="RUN_401 ya existe como RUN_401.xlsx.",
                procesado_en=datetime.now(timezone.utc))
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [fila])
    ejecutar = MagicMock(return_value=drive_sync.ResultadoSync())
    monkeypatch.setattr(sync_ui, "ejecutar_sync", ejecutar)
    app = AppTest.from_file(str(ROOT / "app_pages/datos.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    next(b for b in app.button if b.label == "Reemplazar con la versión de Drive").click().run()
    assert not app.exception, [e.message for e in app.exception]
    ejecutar.assert_not_called()
    next(b for b in app.button if b.label == "Confirmar reemplazo").click().run()
    assert not app.exception
    ejecutar.assert_called_once_with(reemplazo=fila)


def test_conflicto_cancelar_y_sincronizar_ahora(datos, monkeypatch):
    monkeypatch.setattr(sync_ui, "configuracion_drive", lambda: object())
    fila = dict(drive_file_id="id", nombre="RUN_401.xlsx", ruta_carpeta="Trozado",
                estado="conflicto", run_numero=401, detalle="Revisar versión")
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [fila])
    ejecutar = MagicMock()
    monkeypatch.setattr(sync_ui, "ejecutar_sync", ejecutar)
    app = AppTest.from_file(str(ROOT / "app_pages/datos.py"), default_timeout=20).run(timeout=20)
    app.button(key="reemplazar_id").click().run()
    next(b for b in app.button if b.label == "Cancelar").click().run()
    assert not app.exception
    ejecutar.assert_not_called()
    assert not any(b.label == "Confirmar reemplazo" for b in app.button)
    next(b for b in app.button if b.label == "Sincronizar ahora").click().run()
    assert not app.exception
    ejecutar.assert_called_once_with()


@pytest.mark.parametrize("finalizada", [False, True])
def test_datos_revision_en_curso_y_detalle(datos, monkeypatch, finalizada):
    ahora = datetime.now(timezone.utc)
    monkeypatch.setattr(drive_repo, "estado", lambda conn: dict(
        iniciado_en=ahora, finalizado_en=ahora - timedelta(hours=1) if finalizada else None,
        detalle="No se pudo completar la sincronización.", cargados=0))
    app = AppTest.from_file(str(ROOT / "app_pages/datos.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    assert any(i.value == "Hay una revisión en curso o interrumpida." for i in app.info)
    assert any(w.value == "No se pudo completar la sincronización." for w in app.warning)


def test_datos_simplificados_sin_tarjetas_ni_registro_completo(datos):
    app = AppTest.from_file(str(ROOT / "app_pages/datos.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    assert [t.label for t in app.tabs] == ["Tabla maestra", "Historial de RUN"]
    html = html_app(app)
    assert 'class="kpis"' not in html and 'class="kpi ' not in html
    assert "Archivos nuevos · última revisión" not in html
    assert "Conflictos pendientes" not in html and "Archivos con error" not in html
    assert "Archivos de Drive" not in html
    assert "Archivos que requieren revisión" not in html
    assert "Sin archivos pendientes de revisión" in html
    assert not app.expander and not app.date_input and not app.checkbox
    assert [i.label for i in app.text_input] == ["Buscar producto", "Buscar RUN"]
    assert [s.label for s in app.selectbox] == ["Escuadría"]
    assert not any(b.label == "Restablecer" for b in app.button)
    assert not (ROOT / "app_pages/tabla_maestra.py").exists()
    assert not (ROOT / "app_pages/cargas.py").exists()


def test_datos_busquedas_y_columnas_del_historial(datos, monkeypatch):
    listado = MagicMock(return_value=runs_repo.list_runs(None))
    monkeypatch.setattr(runs_repo, "list_runs", listado)
    app = AppTest.from_file(str(ROOT / "app_pages/datos.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    assert listado.call_args.kwargs == {"limite": 500}
    assert list(app.dataframe[-1].value) == [
        "run_numero", "nombre_archivo", "fecha", "turno", "volumen_nominal_total_m3", "creado_en"]
    for busqueda in ("401", "run_401", ".xlsx", "sin coincidencias"):
        app.text_input(key="datos_buscar_run").set_value(busqueda).run()
        assert not app.exception
        if busqueda == "sin coincidencias":
            assert any("No hay RUN para mostrar" in i.value for i in app.info)
        else:
            assert len(app.dataframe[-1].value) == 1
    app.text_input(key="maestra_buscar").set_value("inexistente").run()
    assert any(c.value == "0 productos" for c in app.caption)
    app.text_input(key="maestra_buscar").set_value("bl_21").run()
    assert any(c.value == "1 productos" for c in app.caption)


def test_datos_guardar_conserva_campos_y_oculta_auditoria(datos, monkeypatch):
    original = master_repo.get_all(None)
    original["calidad"] = None
    original["destino_recuperacion"] = None
    original["creado_en"] = datetime.now(timezone.utc)
    original["actualizado_en"] = datetime.now(timezone.utc)
    monkeypatch.setattr(master_repo, "get_all", lambda conn: original.copy())
    upsert = MagicMock()
    monkeypatch.setattr(master_repo, "upsert", upsert)
    session = db.get_conn().session
    app = AppTest.from_file(str(ROOT / "app_pages/datos.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    editor = next(d for d in app.dataframe if d.key == "editor_tabla_maestra")
    assert "creado_en" not in editor.value and "actualizado_en" not in editor.value
    assert set(editor.value) == set(original) - {"creado_en", "actualizado_en"}
    import json
    assert json.loads(editor.proto.columns)["nombre"]["disabled"] is True
    app.session_state["editor_tabla_maestra"] = {
        "edited_rows": {0: {"tipo": "CTK", "espesor_mm": 22.0}}, "added_rows": [], "deleted_rows": []}
    limpiar = MagicMock(wraps=st.cache_data.clear)
    monkeypatch.setattr(st.cache_data, "clear", limpiar)
    next(b for b in app.button if b.label == "Guardar cambios").click().run()
    assert not app.exception
    registro = upsert.call_args.args[1]
    assert set(registro) == set(original) - {"creado_en", "actualizado_en"}
    assert registro["nombre"] == original.iloc[0]["nombre"]
    assert registro["tipo"] == "CTK" and registro["espesor_mm"] == 22.0
    assert registro["calidad"] is None and registro["destino_recuperacion"] is None
    assert registro["fecha_referencia"] == date.today()
    session.commit.assert_called_once_with()
    limpiar.assert_called_once_with()


def test_maestra_muestra_block_y_guarda_el_codigo_blank(datos, monkeypatch):
    original = master_repo.get_all(None)
    original["tipo"] = ["BLANK", "CTK"] * (len(original) // 2) + ["BLANK"] * (len(original) % 2)
    monkeypatch.setattr(master_repo, "get_all", lambda conn: original.copy())
    upsert = MagicMock()
    monkeypatch.setattr(master_repo, "upsert", upsert)
    app = AppTest.from_file(str(ROOT / "app_pages/datos.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    editor = next(d for d in app.dataframe if d.key == "editor_tabla_maestra")
    # En pantalla se lee «Block»; el código BLANK no aparece.
    assert "BLOCK" in set(editor.value["tipo"]) and "BLANK" not in set(editor.value["tipo"])
    editada = 1 if len(original) > 1 else 0
    app.session_state["editor_tabla_maestra"] = {
        "edited_rows": {editada: {"tipo": "block"}}, "added_rows": [], "deleted_rows": []}
    next(b for b in app.button if b.label == "Guardar cambios").click().run()
    assert not app.exception
    guardados = {c.args[1]["nombre"]: c.args[1]["tipo"] for c in upsert.call_args_list}
    # Al guardar vuelve el código BLANK, también si se escribe «block» a mano.
    assert set(guardados.values()) <= {"BLANK", "CTK"}
    assert guardados[original.iloc[editada]["nombre"]] == "BLANK"
    assert [guardados[n] for n in original["nombre"]][:1] == ["BLANK"]


def test_datos_error_al_guardar_es_simple(datos, monkeypatch):
    monkeypatch.setattr(master_repo, "upsert", MagicMock(side_effect=RuntimeError("private connection error")))
    session = db.get_conn().session
    app = AppTest.from_file(str(ROOT / "app_pages/datos.py"), default_timeout=20).run(timeout=20)
    next(b for b in app.button if b.label == "Guardar cambios").click().run()
    assert not app.exception
    assert any(e.value == "No se pudieron guardar los cambios. Revise la conexión y vuelva a intentarlo." for e in app.error)
    session.commit.assert_not_called()


def test_inicio_con_errores_de_carga_sin_recuadro(datos, monkeypatch):
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [dict(
        estado="error", nombre="RUN_401.xlsx", ruta_carpeta="Trozado", detalle=None)])
    app = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    assert "Foco de revisión" not in html_app(app)
    assert all(b.label != "Revisar cargas" for b in app.button)


def test_inicio_con_drive_simulado(datos, monkeypatch):
    monkeypatch.setattr(sync_ui, "configuracion_drive", lambda: drive_sync.FuenteDriveAPI(MagicMock(), "root"))
    monkeypatch.setattr(sync_ui, "motor", MagicMock())
    service = MagicMock()
    monkeypatch.setattr(sync_ui, "configuracion_drive", lambda: drive_sync.FuenteDriveAPI(service, "root"))
    sincronizar = MagicMock(return_value=drive_sync.ResultadoSync())
    monkeypatch.setattr(sync_ui, "sincronizar", sincronizar)
    app = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=20).run(timeout=20)
    assert not app.exception, [e.message for e in app.exception]
    assert sincronizar.call_args.kwargs["automatico"]
    service.close.assert_called_once()


def test_fechas_invalidas(datos):
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    app.selectbox(key="dash_preset").set_value("Personalizado").run()
    app.date_input(key="dash_desde").set_value(date(2026, 12, 31))
    app.date_input(key="dash_hasta").set_value(date(2026, 12, 1)).run()
    assert not app.exception
    assert any("Desde" in w.value for w in app.warning)


@pytest.mark.parametrize("pagina", ["dashboard", "datos"])
def test_error_de_base_muestra_mensaje_simple(pagina, datos, monkeypatch):
    falla = MagicMock(side_effect=RuntimeError("detalle privado de conexión"))
    monkeypatch.setattr(master_repo, "get_escuadrias_distintas", falla)
    monkeypatch.setattr(master_repo, "get_all", falla)
    monkeypatch.setattr(runs_repo, "list_runs", falla)
    app = AppTest.from_file(str(ROOT / "app_pages" / f"{pagina}.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    assert app.error
    assert not any("privado" in e.value for e in app.error)


def test_falla_de_drive_no_interrumpe_dashboard(datos, monkeypatch):
    monkeypatch.setattr(sync_ui, "configuracion_drive", lambda: drive_sync.FuenteDriveAPI(MagicMock(), "root"))
    monkeypatch.setattr(sync_ui, "motor", MagicMock())
    monkeypatch.setattr(sync_ui, "sincronizar", MagicMock(side_effect=RuntimeError("sin red")))
    app = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    assert 'class="kpis"' in html_app(app)
    assert any("No se pudo sincronizar" in w.value for w in app.warning)


@pytest.mark.parametrize("pagina,prefijo", [("dashboard", "dash")])
def test_ventanas_moviles_terminan_en_ultimo_run(pagina, prefijo, datos, monkeypatch):
    ultimo = date(2020, 6, 18)
    datos["fecha"] = ultimo
    monkeypatch.setattr(ui, "ultima_produccion", lambda: ultimo)
    consultas = []

    def cargar(*args, **kw):
        consultas.append(kw)
        df = datos.copy()
        if kw.get("fecha_desde"):
            df = df[df.fecha >= kw["fecha_desde"]]
        if kw.get("fecha_hasta"):
            df = df[df.fecha <= kw["fecha_hasta"]]
        return df

    monkeypatch.setattr(facts_repo, "load_production", cargar)
    app = AppTest.from_file(str(ROOT / "app_pages" / f"{pagina}.py"), default_timeout=20).run(timeout=20)
    for dias in [30, 7, 90]:
        if dias != 30:
            app.selectbox(key=f"{prefijo}_preset").select(f"Últimos {dias} días").run()
        assert not app.exception
        assert app.date_input(key=f"{prefijo}_hasta").value == ultimo
        assert app.date_input(key=f"{prefijo}_desde").value == ultimo - timedelta(days=dias - 1)
        assert any(c.get("fecha_hasta") == ultimo and c.get("fecha_desde") == ultimo - timedelta(days=dias - 1) for c in consultas)
        assert f"Los {dias} días terminan en el último registro disponible: 18-06-2020." in html_app(app)
        assert 'class="kpis"' in html_app(app)


def test_fechas_manuales_y_restablecer_filtros(datos):
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    app.selectbox(key="dash_escuadria").select("21x100")
    app.selectbox(key="dash_turno").select("Noche").run()
    app.date_input(key="dash_desde").set_value(date(2026, 12, 31)).run()
    assert app.selectbox(key="dash_preset").value == "Personalizado"
    assert any("Desde" in aviso.value for aviso in app.warning)
    app.button(key="dash_restablecer").click().run()
    assert not app.exception
    assert app.selectbox(key="dash_preset").value == "Últimos 30 días"
    assert app.selectbox(key="dash_escuadria").value == "Todas"
    assert app.selectbox(key="dash_turno").value == "Todos"
    assert app.date_input(key="dash_hasta").value == date.today()
    assert app.date_input(key="dash_desde").value == date.today() - timedelta(days=29)
    assert app.checkbox(key="dash_rechazo").value is False


@pytest.mark.parametrize("pagina,prefijo", [("dashboard", "dash")])
def test_turno_en_inicio(pagina, prefijo, datos, monkeypatch):
    cargar = MagicMock(return_value=datos)
    monkeypatch.setattr(facts_repo, "load_production", cargar)
    app = AppTest.from_file(str(ROOT / "app_pages" / f"{pagina}.py"), default_timeout=20).run(timeout=20)
    app.selectbox(key=f"{prefijo}_turno").select("Noche").run()
    assert not app.exception
    assert cargar.call_args.kwargs["turno"] == 2


@pytest.mark.parametrize("vacio", [False, True])
def test_inicio_sin_foco_de_revision(datos, monkeypatch, vacio):
    if vacio:
        monkeypatch.setattr(facts_repo, "load_production", lambda *a, **kw: datos.iloc[:0].copy())
    archivos = MagicMock(return_value=[dict(estado="error")] * 8 + [dict(estado="conflicto")])
    monkeypatch.setattr(drive_repo, "archivos", archivos)
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    html = html_app(app)
    assert not app.exception
    assert not hasattr(ui, "foco_revision")
    assert "Foco de revisión" not in html and "foco-revision" not in html
    assert "Rendimiento en el tiempo" not in html
    if not vacio:
        assert "<h2>Volumen por día</h2>" in html
    assert all(b.label != "Revisar cargas" for b in app.button)
    archivos.assert_not_called()


def test_kpi_escapa_textos_y_mantiene_formato_chileno():
    assert ui.numero(1234.56, 2) == "1.234,56"
    html = ui.kpi('<img src=x>', "1.234,56", nota='A&B', estado='" onclick="x')
    assert "<img" not in html and "&lt;img" in html
    assert "A&amp;B" in html
    assert 'class="kpi neutral"' in html


@pytest.mark.parametrize("valor,esperado", [
    (86.5, "87"), (86.4, "86"), (1234.5, "1.235"), (-86.5, "-87"),
    (-.49, "0"), (-0., "0"), (0., "0"), (None, "—"), (float("nan"), "—"),
])
def test_numero_entero_half_up_sin_cero_negativo(valor, esperado):
    assert ui.numero(valor) == esperado


def test_numero_precision_explicita_half_up():
    assert ui.numero(1.005, 2) == "1,01"
    assert ui.numero(-.004, 2) == "0,00"


@pytest.mark.parametrize("actual,anterior,esperado", [
    (86.2, 86.4, "0 pp"), (86.4, 86.2, "0 pp"), (86.5, 86, "+1 pp"),
    (85.5, 86, "-1 pp"), (88, 86, "+2 pp"), (86, None, None),
])
def test_delta_signo_de_la_diferencia_redondeada(actual, anterior, esperado):
    assert ui.delta(actual, anterior, "pp") == esperado


def test_periodos_calendario():
    from scanner_app.dashboard.filtros import rango_periodo

    assert rango_periodo("Este mes", date(2020, 1, 1), hoy=date(2026, 12, 10)) == (date(2026, 12, 1), date(2026, 12, 10))
    assert rango_periodo("Mes anterior", date(2020, 1, 1), hoy=date(2026, 1, 10)) == (date(2025, 12, 1), date(2025, 12, 31))


def capas_grafico(spec):
    yield spec
    for capa in spec.get("layer", []):
        yield from capas_grafico(capa)


def test_locale_ejes_y_leyendas_en_todos_los_graficos(datos):
    from scanner_app.dashboard import charts
    from scanner_app.dashboard.rendimiento import serie_diaria_rendimiento, serie_diaria_por_asignacion

    serie = serie_diaria_rendimiento(datos)
    graficos = [
        charts.volumen_en_el_tiempo(datos), charts.metros_lineales_en_el_tiempo(datos),
        charts.rendimiento_diario(serie, 86.7),
        charts.cortes_en_el_tiempo(datos),
        charts.pareto_destino_recuperacion(datos),
        charts.rendimiento_por_asignacion_diario(serie_diaria_por_asignacion(datos)),
    ]
    fechas = []
    for grafico in graficos:
        spec = charts.presentar(grafico).to_dict()
        fechas += [fila[campo] for filas in spec.get("datasets", {}).values() for fila in filas
                   for campo in ("fecha", "periodo") if campo in fila]
        assert spec["config"]["locale"]["number"] == dict(decimal=",", thousands=".", grouping=[3], currency=["$", ""])
        assert spec["config"]["axisX"]["grid"] is False
        assert spec["config"]["axisY"]["grid"] is True
        assert "labelExpr" not in spec["config"]["axis"]  # No doble conversión de separadores.
        # Las cifras usan numberFormat; un formato numérico en config.axis
        # también se aplica a ejes de texto (escuadría, destino) y muestra NaN.
        assert spec["config"]["numberFormat"] == ",.0f" and "format" not in spec["config"]["axis"]
        assert spec["title"]["anchor"] == "start" and spec["title"]["fontSize"] == 12
        for capa in capas_grafico(spec):
            for canal, eje in capa.get("encoding", {}).items():
                if canal in {"x", "y"} and "field" in eje:
                    assert eje["title"] is None and eje["axis"]["title"] is None
                    assert eje["axis"]["grid"] is (canal == "y")
                    if eje["type"] == "quantitative":
                        assert eje["axis"]["tickMinStep"] == 1
                        assert eje["axis"]["format"] == ",.0f"
                if canal == "color" and "field" in eje and eje.get("legend") is not None:
                    assert eje["legend"]["orient"] == "bottom"
                    assert eje["legend"]["direction"] == "horizontal"
                    assert "Producto principal" in eje["legend"]["labelExpr"]
    # Una fecha que llega a Vega como objeto {year, month, date} se descarta y
    # el gráfico queda sin línea ni eje X.
    assert fechas and all(isinstance(f, str) for f in fechas)
    tooltips = charts._chart(pd.DataFrame({"volumen": [50000.5], "valor": [86.7]})).data
    assert tooltips["volumen_cl_0"].iloc[0] == "50.001"
    assert tooltips["valor_pct_cl_0"].iloc[0] == "87 %"


def test_lineas_porcentaje_con_dominio_ajustado_y_referencia():
    from scanner_app.dashboard import charts

    serie = pd.DataFrame({"fecha": pd.to_datetime(["2026-12-01", "2026-12-02"]),
                          "serie": ["Total", "Total"], "valor": [75., 95.]})
    for dibujar in (charts.rendimiento_diario,):
        spec = charts.presentar(dibujar(serie, 86.7)).to_dict()
        linea = next(c for c in capas_grafico(spec) if c.get("mark", {}).get("type") == "line")
        escala = linea["encoding"]["y"]["scale"]
        assert escala["zero"] is False
        assert 0 < escala["domain"][0] < 75 < 95 < escala["domain"][1] < 100
        assert any(c.get("mark", {}).get("type") == "rule" for c in capas_grafico(spec))
        assert any(d.get("referencia") == "Referencia 87 %" for filas in spec["datasets"].values() for d in filas)
        regla = next(c for c in capas_grafico(spec) if c.get("mark", {}).get("type") == "rule")
        assert spec["datasets"][regla["data"]["name"]][0]["valor"] == 86.7


def test_rendimiento_diario_total_blank_ctk_como_las_tarjetas(datos):
    from scanner_app.dashboard import charts
    from scanner_app.dashboard.rendimiento import calcular_rendimiento_mensual, serie_diaria_rendimiento

    serie = serie_diaria_rendimiento(datos)
    valores = serie.set_index("serie")["valor"]
    r = calcular_rendimiento_mensual(datos)  # Un solo día: el día coincide con el período.
    assert list(valores.index) == ["Total", "Block", "CTK"]
    assert valores["Total"] == pytest.approx(r.total)
    assert valores["Block"] == pytest.approx(r.blank)
    assert valores["CTK"] == pytest.approx(r.ctk) == 0
    color = charts.rendimiento_diario(serie).to_dict()["encoding"]["color"]
    assert color["scale"]["domain"] == ["Total", "Block", "CTK"]


@pytest.fixture
def datos_periodos(datos, monkeypatch):
    """Tres escuadrías y las cuatro asignaciones; histórico diferente al período."""
    from scanner_app.dashboard import charts

    base = datos.iloc[0].to_dict()
    asignaciones = charts._COLOR_ASIGNACION.domain
    periodo = pd.DataFrame([
        dict(base, run_id=10, escuadria="21x100", volumen_nominal_pct=.60, volumen_nominal_m3=6., asignacion=asignaciones[0]),
        dict(base, run_id=10, escuadria="21x100", volumen_nominal_pct=.10, volumen_nominal_m3=1., asignacion=asignaciones[1], tipo="CTK"),
        dict(base, run_id=11, escuadria="20,5x143", volumen_nominal_pct=.40, volumen_nominal_m3=4., asignacion=asignaciones[2]),
        dict(base, run_id=12, escuadria="48x84", volumen_nominal_pct=.30, volumen_nominal_m3=3., asignacion=asignaciones[3]),
    ])
    historico = pd.DataFrame([
        dict(base, run_id=30, escuadria="21x100", volumen_nominal_pct=.9, volumen_nominal_m3=9.),
        dict(base, run_id=31, escuadria="20,5x143", volumen_nominal_pct=.3, volumen_nominal_m3=3.),
    ])
    previo = periodo.copy()
    previo["volumen_nominal_pct"] *= .5
    previo["volumen_nominal_m3"] *= .5
    consultas = []

    def cargar(*a, **kw):
        consultas.append(kw)
        if kw["fecha_desde"] is None:
            return historico.copy()
        if kw["fecha_hasta"] < date.today():
            return previo.copy()
        return periodo.copy()

    monkeypatch.setattr(facts_repo, "load_production", cargar)
    return periodo, historico, previo, consultas


def test_inicio_cuatro_tarjetas_y_meta_unica(datos_periodos):
    from scanner_app.dashboard.rendimiento import calcular_rendimiento_mensual, promedio_por_lote

    periodo, historico, previo, consultas = datos_periodos
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    assert app.checkbox(key="dash_rechazo").value is False
    assert not app.get("segmented_control")
    tarjetas = tarjetas_app(app)
    assert [re.search(r'kpi-label">([^<]+)', t)[1] for t in tarjetas] == [
        "Rendimiento total", "Volumen", "Rendimiento a Block", "Rendimiento a CTK"]
    meta = promedio_por_lote(historico)
    r = calcular_rendimiento_mensual(periodo)
    anterior = calcular_rendimiento_mensual(previo)
    assert 'class="kpi warn"' in tarjetas[0]
    assert f'kpi-value">{ui.numero(r.total)}<small>%</small>' in tarjetas[0]
    assert f"Bajo la meta · promedio histórico {ui.numero(meta)} %. {ui.delta(r.total, anterior.total, 'pp')} respecto del período anterior." in tarjetas[0]
    assert 'kpi-value">14<small>m³</small>' in tarjetas[1]
    assert "3 RUN · +7 m³ respecto del período anterior." in tarjetas[1]
    for tarjeta, campo in zip(tarjetas[2:], ("blank", "ctk")):
        assert f'kpi-value">{ui.numero(getattr(r, campo))}<small>%</small>' in tarjeta
        assert ui.delta(getattr(r, campo), getattr(anterior, campo), "pp") in tarjeta
    spec = graficos_app(app)[0]
    assert any(fila.get("referencia") == f"Meta {ui.numero(meta)} %"
               for filas in spec["datasets"].values() for fila in filas)
    assert len(consultas) == 3
    assert any(c["fecha_desde"] is None and c["fecha_hasta"] is None for c in consultas)


def test_tabla_escuadrias_orden_run_unicos_y_estados(datos_periodos):
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    tabla = next(h.proto.body for h in app.get("html") if "<th>Escuadría</th>" in h.proto.body)
    # La unidad va en una segunda línea del encabezado.
    assert re.findall(r'<th>(.*?)</th>', tabla) == [
        "Escuadría", "RUN", "Volumen<small>(m³)</small>", "Rendimiento del período<small>(%)</small>",
        "Meta<small>(%)</small>", "Diferencia<small>(pp)</small>", "Estado", "Causa"]
    cuerpo = re.search(r'<tbody>(.*?)</tbody>', tabla, re.S)[1]
    filas = [[re.sub(r'<[^>]+>', '', c) for c in re.findall(r'<td>(.*?)</td>', f)]
             for f in re.findall(r'<tr[^>]*>(.*?)</tr>', cuerpo, re.S)]
    # 21x100: histórico 90 % todo producto principal; período 60 % principal + 10 % co-producto.
    assert filas == [
        ["21x100", "1", "7,00", "70,0 %", "90,0 %", "-20,0 pp", "▼ Bajo meta", "Menos producto -20,0 pp"],
        ["20,5x143", "1", "4,00", "40,0 %", "30,0 %", "+10,0 pp", "▲ Cumple", "—"],
        ["48x84", "1", "3,00", "30,0 %", "—", "—", "– Sin historial", "—"],
    ]
    assert '<span class="causa"><span>Menos producto <strong>-20,0 pp</strong></span></span>' in tabla
    assert tabla.count('class="sin-causa"') == 2
    # Tabla principal: sin alto máximo, para que ninguna escuadría quede oculta.
    assert 'class="table-wrap table-wrap-completa tabla-escuadrias"' in next(
        h.proto.body for h in app.get("html") if "<th>Escuadría</th>" in h.proto.body)
    assert '▼ 1 de 2 escuadrías bajo la meta: 21x100 (-20,0 pp).' in tabla
    assert re.search(r'<tr class="escuadria-bajo-meta"><td>21x100</td>', tabla)
    assert tabla.count('class="escuadria-bajo-meta"') == 1


@pytest.mark.parametrize("periodo,historico,esperada", [
    # Principal y co-productos se suman en «producto»; la recuperación (-0,5 pp) pesa menos de 1 pp.
    ({0: .50, 1: .15, 3: .095}, {0: .60, 1: .20, 3: .10}, [("Menos producto", "-15,0 pp")]),
    # Volumen que pasó de producto a recuperación: una línea por parte, la mayor primero.
    ({0: .50, 3: .30}, {0: .80, 3: .10}, [("Menos producto", "-30,0 pp"), ("Más recuperación", "+20,0 pp")]),
    ({0: .78, 3: .02}, {0: .80, 3: .10}, [("Menos recuperación", "-8,0 pp"), ("Menos producto", "-2,0 pp")]),
    # La baja está en filas sin asignación.
    ({None: .50, 0: .30}, {None: .60, 0: .30}, [("Sin cambios en producto ni recuperación", "")]),
])
def test_causa_de_escuadria_bajo_meta(datos, monkeypatch, periodo, historico, esperada):
    from scanner_app.dashboard import charts

    base = datos.iloc[0].to_dict()
    asignaciones = charts._COLOR_ASIGNACION.domain

    def filas(porcentajes, run_id):
        return pd.DataFrame([dict(base, run_id=run_id, escuadria="21x100", volumen_nominal_pct=pct,
                                  volumen_nominal_m3=pct * 10, asignacion=None if i is None else asignaciones[i])
                             for i, pct in porcentajes.items()])

    def cargar(*a, **kw):
        return filas(historico, 30) if kw["fecha_desde"] is None else filas(periodo, 10)

    monkeypatch.setattr(facts_repo, "load_production", cargar)
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    tabla = next(h.proto.body for h in app.get("html") if "<th>Escuadría</th>" in h.proto.body)
    lineas = "".join(f"<span>{texto}{f' <strong>{valor}</strong>' if valor else ''}</span>" for texto, valor in esperada)
    assert f'<td><span class="causa">{lineas}</span></td>' in tabla


def test_meta_mismos_filtros_del_periodo(datos, monkeypatch):
    cargar = MagicMock(return_value=datos)
    monkeypatch.setattr(facts_repo, "load_production", cargar)
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    cargar.reset_mock()
    app.selectbox(key="dash_escuadria").select("21x100")
    app.selectbox(key="dash_turno").select("Noche")
    app.checkbox(key="dash_rechazo").check().run()
    assert not app.exception
    consultas = [c.kwargs for c in cargar.call_args_list]
    assert len(consultas) == 3
    assert all(c["escuadria"] == "21x100" and c["turno"] == 2 and c["incluir_rechazo"] is True for c in consultas)
    desde = app.date_input(key="dash_desde").value
    hasta = app.date_input(key="dash_hasta").value
    anterior = ui.periodo_anterior(desde, hasta)
    assert [(c["fecha_desde"], c["fecha_hasta"]) for c in consultas] == [(desde, hasta), anterior, (None, None)]


@pytest.mark.parametrize("opcionales", [True, False])
def test_inicio_muestra_todo_en_orden_sin_mas_detalle(datos, opcionales):
    if not opcionales:
        datos.drop(columns=["total_cortes", "destino_recuperacion"], inplace=True)
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    assert len(app.toggle) == (6 if opcionales else 4)
    assert all(t.value is False and t.label == "Etiquetas de datos" for t in app.toggle)
    html = html_app(app)
    assert "Más detalle" not in html and "Volumen nominal por día" not in html
    assert "Composición del rendimiento" not in html and 'class="composicion' not in html
    titulos = ["Rendimiento diario", "Volumen por día", "Cortes por día", "Metros lineales consumidos por día",
               "Comportamiento por asignación en el tiempo",
               "Destino de la recuperación", "Escuadrías del período"]
    if not opcionales:
        titulos = [t for t in titulos if t not in {"Cortes por día", "Destino de la recuperación"}]
    posiciones = [html.index(f"<h2>{t}</h2>") for t in titulos]
    assert posiciones == sorted(posiciones)
    assert ("<h2>Cortes por día</h2>" in html) is opcionales
    assert ("<h2>Destino de la recuperación</h2>" in html) is opcionales
    assert len(graficos_app(app)) == (6 if opcionales else 4)
    assert all(e.label == "Ver detalle" for e in app.expander)


def test_inicio_sin_historico_ni_previo(datos, monkeypatch):
    def cargar(*a, **kw):
        return datos.copy() if kw["fecha_hasta"] == date.today() else pd.DataFrame()

    monkeypatch.setattr(facts_repo, "load_production", cargar)
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    assert "Sin promedio histórico para comparar." in tarjetas_app(app)[0]
    assert "Sin período anterior para comparar." in tarjetas_app(app)[1]
    assert 'class="kpi neutral"' in tarjetas_app(app)[0]
    assert "Sin historial" in html_app(app)
    assert not any(c.get("mark", {}).get("type") == "rule" for c in capas_grafico(graficos_app(app)[0]))


@pytest.mark.parametrize("valor,esperado", [(None, "Sin datos"), (0., "0")])
def test_blank_sin_datos_cero_valido_y_ctk_sin_run(datos, valor, esperado):
    datos.loc[datos.tipo == "BLANK", "volumen_nominal_m3"] = float("nan") if valor is None else valor
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    tarjetas = tarjetas_app(app)
    assert f'kpi-value">{esperado}<small>' in tarjetas[2]
    assert 'kpi-value">Sin RUN<small></small>' in tarjetas[3]


def test_graficos_diarios_alineados_y_sin_etiquetas_de_datos(datos, monkeypatch):
    extra = datos.iloc[0].copy()
    extra["fecha"] = date.today() - timedelta(days=3)
    extra["es_rechazo"] = True
    extra["run_id"] = 10
    df = pd.concat([datos, extra.to_frame().T], ignore_index=True).astype({"es_rechazo": bool})
    monkeypatch.setattr(facts_repo, "load_production", lambda *a, **kw: df.copy())
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    specs = graficos_app(app)
    # Rendimiento, volumen, cortes, metros y asignación: mismas fechas y mismo margen.
    lineas = [next(c for c in capas_grafico(s) if c.get("mark", {}).get("type") == "line") for s in specs[:5]]
    assert lineas[0]["encoding"]["x"]["scale"]["domain"] == [
        pd.Timestamp(extra["fecha"]).isoformat(), pd.Timestamp(date.today()).isoformat()]
    for linea in lineas:
        assert linea["encoding"]["x"]["scale"] == lineas[0]["encoding"]["x"]["scale"]
        assert linea["encoding"]["y"]["axis"]["minExtent"] == 70
        assert linea["encoding"]["y"]["axis"]["maxExtent"] == 70
    assert all(s["padding"] == specs[0]["padding"] for s in specs[:5])
    # Volumen siempre excluye el RUN de rechazo, aunque esté en el DataFrame.
    volumenes = [f["volumen_nominal_m3"] for filas in specs[1]["datasets"].values() for f in filas]
    assert sum(volumenes) == pytest.approx(datos.volumen_nominal_m3.sum())
    for spec in specs:
        capas = list(capas_grafico(spec))
        assert all(c["encoding"].get("text", {}).get("field") == "referencia"
                   for c in capas if c.get("mark", {}).get("type") == "text")


@pytest.mark.parametrize("indice,titulo,puntos", [
    (0, "Rendimiento diario", 6), (1, "Volumen por día", 2), (2, "Cortes por día", 2),
    (3, "Metros lineales consumidos por día", 2),
    (4, "Comportamiento por asignación en el tiempo", 8), (5, "Destino de la recuperación", 2),
])
def test_toggle_etiqueta_cada_punto_o_barra_con_halo(datos_periodos, monkeypatch, indice, titulo, puntos):
    from scanner_app.dashboard import charts

    periodo = datos_periodos[0].copy()
    periodo["destino_recuperacion"] = [None, None, "Otros", "RECUP"]
    periodo["volumen_nominal_m3"] += .5
    segundo_dia = periodo.copy()
    segundo_dia["fecha"] = date.today() - timedelta(days=1)
    segundo_dia["run_id"] += 100
    datos = pd.concat([periodo, segundo_dia], ignore_index=True)
    monkeypatch.setattr(facts_repo, "load_production", lambda *a, **kw: datos.copy())
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    assert len(app.toggle) == 6 and all(t.value is False for t in app.toggle)
    originales = graficos_app(app)
    original = originales[indice]
    assert not any(c.get("mark", {}).get("type") == "text" and
                   c["encoding"]["text"]["field"] != "referencia" for c in capas_grafico(original))
    app.toggle(key=f"etiquetas-{titulo}").set_value(True).run()
    assert not app.exception, [e.message for e in app.exception]
    specs = graficos_app(app)
    spec = specs[indice]
    capas = list(capas_grafico(spec))
    etiquetas = [c for c in capas if c.get("mark", {}).get("type") == "text" and
                 c["encoding"]["text"]["field"] != "referencia"]
    assert len(etiquetas) == 2  # Halo y texto sobre los mismos datos.
    halo, texto = etiquetas
    assert halo["mark"]["stroke"] == "#ffffff" and halo["mark"]["strokeWidth"] == 3
    assert "stroke" not in texto["mark"]
    assert halo["encoding"] == texto["encoding"]

    def con_datos(nodo, datos=None):
        datos = nodo.get("data", datos)
        yield nodo, datos
        for capa in nodo.get("layer", []):
            yield from con_datos(capa, datos)

    for etiqueta in etiquetas:
        assert etiqueta["mark"]["color"] == "#142126" and etiqueta["mark"]["fontSize"] == 11
        assert "color" not in etiqueta["encoding"]
        assert etiqueta["mark"].get("dx" if indice == 5 else "dy") == (6 if indice == 5 else -10)
        fuente = next(d for c, d in con_datos(spec) if c is etiqueta)
        filas = spec["datasets"][fuente["name"]]
        assert len(filas) == puntos
        campo = etiqueta["encoding"]["text"]["field"]
        porcentaje = indice in {0, 4}
        valor = etiqueta["encoding"]["x" if indice == 5 else "y"]["field"]
        for fila in filas:
            assert fila[campo] == ui.numero(fila[valor]) + (" %" if porcentaje else "")
            assert re.fullmatch(r"-?\d{1,3}(?:\.\d{3})*(?: %)?", fila[campo])
        if indice == 0:
            assert {f["serie"] for f in filas} == {"Total", "Block", "CTK"}
        if indice == 4:
            assert {f["asignacion"] for f in filas} == set(charts._COLOR_ASIGNACION.domain)
    # Las otras secciones siguen apagadas y la referencia sigue visible.
    assert all(s == antes for i, (s, antes) in enumerate(zip(specs, originales)) if i != indice)
    if indice == 0:
        assert sum(c.get("encoding", {}).get("text", {}).get("field") == "referencia" for c in capas) == 1
    app.toggle(key=f"etiquetas-{titulo}").set_value(False).run()
    assert not app.exception and graficos_app(app)[indice] == original


@pytest.mark.parametrize("periodo,meta,cumple_tarjeta,diferencia,estado", [
    # La tarjeta compara enteros; la tabla de escuadrías compara con 1 decimal.
    (86.2, 86.4, True, "-0,2 pp", "Bajo meta"),
    (86.5, 86.4, True, "+0,1 pp", "Cumple"),
    (86.4, 86.6, False, "-0,2 pp", "Bajo meta"),
    (86.36, 86.44, True, "0,0 pp", "Cumple"),
])
def test_estados_comparan_valores_visibles(datos, monkeypatch, periodo, meta, cumple_tarjeta, diferencia, estado):
    actual = datos.iloc[:1].copy()
    actual["volumen_nominal_pct"] = periodo / 100
    historico = actual.copy()
    historico["volumen_nominal_pct"] = meta / 100
    monkeypatch.setattr(facts_repo, "load_production", lambda *a, **kw:
                        historico.copy() if kw["fecha_desde"] is None or kw["fecha_hasta"] < date.today() else actual.copy())
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    tarjeta = tarjetas_app(app)[0]
    assert ("Cumple la meta" if cumple_tarjeta else "Bajo la meta") in tarjeta
    assert f'kpi-value">{ui.numero(periodo)}<small>%</small>' in tarjeta
    tabla = next(h.proto.body for h in app.get("html") if "<th>Escuadría</th>" in h.proto.body)
    texto_tabla = re.sub(r'<[^>]+>', '', tabla)
    assert diferencia in texto_tabla and estado in texto_tabla
    assert ('class="escuadria-bajo-meta"' in tabla) is (estado == "Bajo meta")
    assert ('class="diferencia-positiva"' in tabla) is diferencia.startswith('+')
    assert ('class="diferencia-negativa"' in tabla) is diferencia.startswith('-')
    assert f"<td>{ui.numero(periodo, 1)} %</td>" in tabla and f"<td>{ui.numero(meta, 1)} %</td>" in tabla


def test_inicio_sin_volumen_nominal_ni_decimales_visibles(datos):
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    html = html_app(app)
    assert "volumen nominal" not in html.lower()
    assert 'kpi-label">Volumen</div>' in html and "Volumen (m³)" in html
    assert "1.245" in html
    # Sin decimales en todo Inicio, salvo la tabla «Escuadrías del período» (pedido del usuario).
    sin_tabla = "\n".join(h.proto.body for h in app.get("html") if "<th>Escuadría</th>" not in h.proto.body)
    assert not re.search(r"\d+,\d+", re.sub(r"<[^>]*>", "", sin_tabla))
    tabla = next(h.proto.body for h in app.get("html") if "<th>Escuadría</th>" in h.proto.body)
    assert re.search(r"<td>\d+,\d %</td>", tabla)
    for spec in graficos_app(app):
        for capa in capas_grafico(spec):
            for tooltip in capa.get("encoding", {}).get("tooltip", []):
                if "_cl_" in tooltip.get("field", ""):
                    assert tooltip["field"].endswith("_cl_0")
                assert "volumen nominal" not in tooltip.get("title", "").lower()


def test_historial_entero_y_maestra_con_medidas_decimales(datos, monkeypatch):
    maestra = master_repo.get_all(None)
    maestra["espesor_mm"], maestra["ancho_mm"] = 20.5, 143.5
    monkeypatch.setattr(master_repo, "get_all", lambda *a: maestra.copy())
    historial = runs_repo.list_runs(None)
    historial["volumen_nominal_total_m3"] = 1234.5
    original = historial.copy(deep=True)
    monkeypatch.setattr(runs_repo, "list_runs", lambda *a, **kw: historial)
    app = AppTest.from_file(str(ROOT / "app_pages/datos.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    vista = app.dataframe[-1]
    assert vista.value["volumen_nominal_total_m3"].tolist() == [1235]
    config = json.loads(vista.proto.columns)["volumen_nominal_total_m3"]
    assert config["label"] == "Volumen (m³)" and config["type_config"]["format"] == "localized"
    editor = next(d for d in app.dataframe if d.key == "editor_tabla_maestra")
    assert editor.value["espesor_mm"].tolist() == [20.5] and editor.value["ancho_mm"].tolist() == [143.5]
    pd.testing.assert_frame_equal(historial, original)


def test_orden_escuadrias_como_el_reporte_de_referencia():
    from scanner_app.dashboard.rendimiento import orden_escuadria

    reporte = ["20,5x143", "20,5x119", "20,5x115", "20,5x110", "20,5x100", "20,5x93", "20,5x87", "20,5x84",
               "20,5x75", "20,5x68", "20,5x52", "17x68", "48x84", "48x75", "48x71", "48x68", "42x84",
               "38,1x143", "32x84", "32x64", "sin formato"]
    assert sorted(reversed(reporte), key=orden_escuadria) == reporte


def test_tablas_nulos_porcentajes_y_configuracion_numerica(monkeypatch):
    capturas = []
    monkeypatch.setattr(st, "html", capturas.append)
    datos = pd.DataFrame({"Destino": [None, "None"], "Índice de rendimiento (%)": [90.26, None]})
    original = datos.copy(deep=True)
    ui.tabla(datos)
    assert "None" not in capturas[0] and "90 %" in capturas[0] and "—" in capturas[0]
    pd.testing.assert_frame_equal(datos, original)
    assert ui.columnas()["espesor_mm"]["type_config"]["format"] == "localized"
    assert ui.columnas(archivos=True)["nombre"]["label"] == "Archivo"


def test_datos_detalle_completo_en_espanol_y_encabezado_comun(datos, monkeypatch):
    detalle = "Error en <ruta> & archivo: " + "detalle completo " * 100 + "Fin del detalle."
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [dict(
        nombre="RUN_401.xlsx", estado="error", ruta_carpeta="Trozado", detalle=f"ValueError: {detalle}",
        run_numero=401, procesado_en=datetime.now(timezone.utc)), dict(
        nombre="RUN_402.xlsx", estado="error", ruta_carpeta="Trozado",
        detalle="BadZipFile: File is not a zip file"), dict(
        nombre="RUN_403.xlsx", estado="ya_cargado", ruta_carpeta="Trozado", detalle=None)])
    app = AppTest.from_file(str(ROOT / "app_pages/datos.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    html = html_app(app)
    assert '<header class="scope-heading"><h2>Datos y cargas</h2>' in html
    assert '<header class="sect"><h2>Archivos que requieren revisión</h2>' in html
    assert 'class="table-wrap table-wrap-texto"' in html
    assert all(f"<th>{campo}</th>" in html for campo in ("Archivo", "Carpeta", "Problema"))
    assert "Error en &lt;ruta&gt; &amp; archivo:" in html and "detalle completo " * 100 in html
    assert "Fin del detalle." in html
    assert "El archivo está dañado o no es un Excel válido (.xlsx)." in html
    assert "BadZipFile" not in html and "ValueError:" not in html and "File is not a zip file" not in html
    assert "RUN_403.xlsx" not in html
    assert not app.expander
    assert any(c.value == "2 archivos con error" for c in app.caption)
    assert any(c.value == "Corrija el archivo en Drive; se reintenta en cada sincronización." for c in app.caption)


def test_destino_unifica_nombres_repetidos_de_los_run():
    from scanner_app.dashboard import charts

    df = pd.DataFrame({
        "destino_recuperacion": ["Base", "base", "5 115 709 Base", "Base Americana", "Mueble", "mueble",
                                 "Base medula", "Pata Generica", "  pata   generica ", "otro destino", None],
        "volumen_nominal_m3": [38.10, 6.45, 11.65, 2.02, 8.65, 1.67, 5.37, 17.03, 1.0, 0.5, 3.0],
    })
    spec = charts.pareto_destino_recuperacion(df).to_dict()
    filas = next(iter(spec["datasets"].values()))
    agregado = {f["destino_recuperacion"]: f["volumen_nominal_m3"] for f in filas}
    # Mueble = Mueble + mueble; Base = Base + base + 5 115 709 Base + Base Americana.
    assert list(agregado) == ["Base", "Pata Generica", "Mueble", "Base medula", "Otro destino"]
    assert agregado["Base"] == pytest.approx(58.22)
    assert agregado["Mueble"] == pytest.approx(10.32)
    assert agregado["Pata Generica"] == pytest.approx(18.03)


def test_destino_quita_medidas_y_une_los_repetidos():
    from scanner_app.dashboard import charts

    # Nombres reales de los RUN cargados -> nombre que debe mostrarse.
    esperados = {
        "75BASE": "Base", "base": "Base", "5 115 709 Base": "Base", "X709 Base REC": "Base",
        "Base Americana": "Base", "Base medula": "Base medula",
        "Mueble": "Mueble", "mueble": "Mueble", "-Mueble": "Mueble", "Mueble 35": "Mueble",
        "8 130 pata rectangular": "Pata rectangular", "8 52 pata rectangular": "Pata rectangular",
        "8 64 rectangular": "Pata rectangular", "Pata": "Pata", "Pata Generica": "Pata Generica",
        "FC 410": "FC", "FC 420": "FC", "FC Mueble": "FC Mueble",
        "BOARD": "Board", "X410": "Sin destino", "Box": "Box", "  ": None, None: None,
    }
    nombres = pd.Series(list(esperados), dtype=object)
    unificados = charts.unificar_destinos(nombres, pd.Series(1.0, index=nombres.index))
    assert [v if isinstance(v, str) else None for v in unificados] == list(esperados.values())


@pytest.mark.parametrize("cantidad", [1, 2, 3])
def test_resumen_escuadrias_lista_conjuncion_y_escape(monkeypatch, cantidad):
    capturas = []
    monkeypatch.setattr(st, "html", capturas.append)
    nombres = ['20,5x143 <A>', '42x84', '48x68'][:cantidad]
    datos = pd.DataFrame([{"Escuadría": n, "Diferencia (pp)": "-4,3 pp", "Estado": "Bajo meta"}
                          for n in nombres] + [{"Escuadría": "Sin datos", "Diferencia (pp)": "—", "Estado": "Sin historial"}])
    original = datos.copy(deep=True)
    ui.tabla_escuadrias(datos)
    html = capturas[0]
    lista = [n.replace('<A>', '&lt;A&gt;') + ' (-4,3 pp)' for n in nombres]
    esperado = ', '.join(lista[:-1]) + ' y ' + lista[-1] if cantidad > 1 else lista[0]
    assert f'▼ {cantidad} de {cantidad} escuadrías bajo la meta: {esperado}.' in html
    assert html.count('class="escuadria-bajo-meta"') == cantidad
    assert '<A>' not in html
    pd.testing.assert_frame_equal(datos, original)


@pytest.mark.parametrize("estado,resumen,tono", [
    ("Cumple", "Todas las escuadrías con historial cumplen la meta.", "good"),
    ("Sin historial", "No hay escuadrías con historial para comparar.", "neutral"),
])
def test_resumen_escuadrias_sin_incumplimientos(monkeypatch, estado, resumen, tono):
    capturas = []
    monkeypatch.setattr(st, "html", capturas.append)
    ui.tabla_escuadrias(pd.DataFrame([{"Escuadría": "48x68", "Diferencia (pp)": "0,0 pp", "Estado": estado}]))
    assert resumen in capturas[0] and f'escuadrias-resumen {tono}' in capturas[0]
    assert 'diferencia-positiva' not in capturas[0] and 'diferencia-negativa' not in capturas[0]


def test_unificar_productos_variante_mayor_volumen_sin_sinonimos():
    from scanner_app.dashboard.nombres import unificar_nombres
    from scanner_app.dashboard import charts

    nombres = pd.Series([' CTK_peinazo_48X68_630 ', 'CTK_peinazo_48x68_630',
                         'BL_48x68_puerta', 'BL_48x68_Puerta', '  pata   generica ', 'Pata Generica',
                         'Base Americana', 'base', None, '   '])
    volumen = pd.Series([2., 5., 6., 1., 10., 1., 3., 8., 2., 0.])
    original = nombres.copy(deep=True)
    unificados = unificar_nombres(nombres, volumen)
    assert unificados.iloc[:6].tolist() == ['CTK_peinazo_48x68_630'] * 2 + ['BL_48x68_puerta'] * 2 + ['pata generica'] * 2
    assert unificados.iloc[6:8].tolist() == ['Base Americana', 'base']
    assert unificados.iloc[8:].isna().all()
    destinos = charts.unificar_destinos(nombres, volumen)
    assert destinos.iloc[4:8].tolist() == ['Pata Generica', 'Pata Generica', 'Base', 'Base']
    pd.testing.assert_series_equal(nombres, original)


def test_productos_aportes_suman_asignacion_con_run_ausentes_y_nulos(datos_periodos):
    from scanner_app.dashboard import charts
    from scanner_app.dashboard.rendimiento import productos_por_asignacion, promedio_por_lote

    df = datos_periodos[0].copy()
    # El mismo producto aparece en dos variantes, con filas repetidas en un RUN.
    extra = df.iloc[0].copy()
    extra['nombre'] = '  bl_21x100_base '
    extra['volumen_nominal_m3'] = .25
    extra['volumen_nominal_pct'] = .05
    sin_run = dict(extra, run_id=None, nombre=None, volumen_nominal_m3=2., volumen_nominal_pct=.9)
    df = pd.concat([df, extra.to_frame().T, pd.DataFrame([sin_run])], ignore_index=True)
    original = df.copy(deep=True)
    productos = productos_por_asignacion(df)
    principal = charts._COLOR_ASIGNACION.domain[0]
    assert productos.loc[(productos.asignacion == principal) & (productos.nombre == 'BL_21X100_Base'), 'valor'].iloc[0] == pytest.approx(65 / 3)
    assert productos.loc[productos.nombre == 'Sin nombre', 'valor'].iloc[0] == 0
    for asignacion in charts._COLOR_ASIGNACION.domain:
        seleccion = productos[productos.asignacion == asignacion]
        assert seleccion.valor.sum() == pytest.approx(promedio_por_lote(df, filtro_col='asignacion', filtro_val=asignacion))
        assert seleccion.volumen_nominal_m3.sum() == pytest.approx(df.loc[df.asignacion == asignacion, 'volumen_nominal_m3'].sum())
    pd.testing.assert_frame_equal(df, original)


def test_tooltip_productos_top_tres_por_dia_y_asignacion(datos):
    from scanner_app.dashboard import charts
    from scanner_app.dashboard.rendimiento import serie_diaria_por_asignacion

    base = datos.iloc[0].to_dict()
    df = pd.DataFrame([dict(base, nombre=n, volumen_nominal_m3=v) for n, v in
                       [('A', 6.), (' a ', 7.), ('B', 8.), ('C', .49), ('D', .1)]])
    df = pd.concat([df, pd.DataFrame([
        dict(base, fecha=date.today()-timedelta(days=1), nombre='Ayer', volumen_nominal_m3=50.),
        dict(base, asignacion=charts._COLOR_ASIGNACION.domain[-1], nombre='Recuperado', volumen_nominal_m3=20.),
    ])], ignore_index=True)
    serie = serie_diaria_por_asignacion(df)
    hoy = serie[serie.fecha == date.today()].set_index('asignacion')
    assert hoy.loc[base['asignacion'], 'productos'] == 'a (13 m³) · B (8 m³) · C (<1 m³)'
    assert hoy.loc[charts._COLOR_ASIGNACION.domain[-1], 'productos'] == 'Recuperado (20 m³)'
    assert serie.loc[serie.fecha != date.today(), 'productos'].tolist() == ['Ayer (50 m³)']
    tooltip = charts.rendimiento_por_asignacion_diario(serie).to_dict()['encoding']['tooltip']
    assert {'field': 'productos', 'title': 'Productos', 'type': 'nominal'} in tooltip
    assert list(serie_diaria_por_asignacion(df.iloc[:0])) == ['fecha', 'asignacion', 'valor', 'productos']


def test_curvas_por_asignacion_seleccionables_y_sin_bloque_de_productos(datos, monkeypatch):
    from scanner_app.dashboard import charts
    from scanner_app.dashboard.rendimiento import serie_diaria_por_asignacion

    grafico = charts.rendimiento_por_asignacion_diario(serie_diaria_por_asignacion(datos))
    spec = grafico.to_dict()
    assert spec['params'] == [{'name': 'asignacion_destacada', 'select': {'type': 'point', 'fields': ['asignacion']},
                               'bind': 'legend'}]
    assert spec['encoding']['opacity']['condition'] == {'param': 'asignacion_destacada', 'value': 1}
    # Con etiquetas (gráfico por capas), la selección se captura en la capa de la línea.
    etiquetado = charts.presentar(charts.con_etiquetas(grafico)).to_dict()
    assert etiquetado['params'][0]['name'] == 'asignacion_destacada'
    assert etiquetado['params'][0]['views'] == ['vista_marca']
    capas = etiquetado['layer']
    assert capas[0]['name'] == 'vista_marca'
    assert all('params' not in capa for capa in capas)
    assert all(capa['encoding']['opacity']['condition']['param'] == 'asignacion_destacada' for capa in capas)

    monkeypatch.setattr(facts_repo, 'load_production', lambda *a, **kw: datos.copy())
    app = AppTest.from_file(str(ROOT / 'app_pages/dashboard.py'), default_timeout=20).run(timeout=20)
    assert not app.exception
    assert not any('Productos asignados' in h.proto.body for h in app.get('html'))
    app.toggle(key='etiquetas-Comportamiento por asignación en el tiempo').set_value(True).run()
    assert not app.exception
