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
        assert "<h2>Producción por día</h2>" in html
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
        charts.cortes_en_el_tiempo(datos), charts.mezcla_diaria(datos),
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
        assert any(d.get("referencia") == "Referencia" and d.get("_referencia_valor") == "87 %" for filas in spec["datasets"].values() for d in filas)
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
    spec = charts.rendimiento_diario(serie).to_dict()
    linea = next(c for c in capas_grafico(spec) if c.get("mark", {}).get("type") == "line")
    assert linea["mark"]["color"] == "#142126" and "color" not in linea["encoding"]
    puntos = next(c for c in capas_grafico(spec) if c.get("mark", {}).get("type") == "point" and c["mark"].get("filled"))
    assert puntos["mark"] == {"type": "point", "size": 64, "color": "#142126", "filled": True, "opacity": 1}
    datos_total = next(charts.datos_grafico(charts.rendimiento_diario(serie)))
    assert datos_total.rendimiento_total.tolist() == [r.total]
    assert datos_total.block.tolist() == [r.blank] and datos_total.ctk.tolist() == [r.ctk]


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
    assert any(fila.get("referencia") == "Meta" and fila.get("_referencia_valor") == f"{ui.numero(meta)} %"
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
    assert len(app.toggle) == (4 if opcionales else 3)
    assert len(app.expander) == (4 if opcionales else 3)
    assert all(t.value is False and t.label == "Etiquetas de datos" for t in app.toggle)
    html = html_app(app)
    titulos = ["Rendimiento y mezcla por día", "Producción por día", "Comportamiento por asignación en el tiempo",
               "Destino de la recuperación", "Escuadrías del período"]
    if not opcionales:
        titulos.remove("Destino de la recuperación")
    posiciones = [html.index(f"<h2>{t}</h2>") for t in titulos]
    assert posiciones == sorted(posiciones)
    assert all(f"<h2>{t}</h2>" not in html for t in ["Rendimiento diario", "Volumen por día", "Cortes por día"])
    assert len(graficos_app(app)) == (7 if opcionales else 5)
    assert ("<th>Cortes</th>" in html) is opcionales
    assert all(e.label == "Ver detalle" for e in app.expander)
    # Solo la última fila de cada tarjeta tiene fechas.
    diarios = graficos_app(app)[:6 if opcionales else 5]
    marcas = [next(c for c in capas_grafico(g) if c.get("mark", {}).get("type") in {"line", "bar"}) for g in diarios]
    assert [c["encoding"]["x"]["axis"]["labels"] for c in marcas] == (
        [False, True, False, False, True, True] if opcionales else [False, True, False, True, True])
    assert [g["height"] for g in diarios] == ([240, 280, 170, 170, 170, 350] if opcionales else [240, 280, 170, 170, 350])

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
    spec = graficos_app(app)[0]
    reglas = [c for c in capas_grafico(spec) if c.get("mark", {}).get("type") == "rule"]
    assert len(reglas) == 1 and reglas[0]["mark"]["color"] == "#9aa7ab"
    assert not any("referencia" in f for filas in spec["datasets"].values() for f in filas)
    assert "Diferencia con la meta" not in json.dumps(spec, ensure_ascii=False)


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
    marcas = [next(c for c in capas_grafico(s) if c.get("mark", {}).get("type") in {"line", "bar"}) for s in specs[:6]]
    dominio = [extra["fecha"].isoformat(), date.today().isoformat()]
    for marca in marcas:
        x = marca["encoding"]["x"]
        assert x["type"] == "ordinal" and x["bandPosition"] == .5
        assert x["scale"] == dict(type="band", domain=dominio, paddingInner=.2, paddingOuter=.1)
        assert "utcday" in x["axis"]["labelExpr"] and "utcFormat" in x["axis"]["labelExpr"]
        assert x["axis"]["labelAngle"] == 0 and x["axis"]["labelOverlap"] == "greedy"
        assert marca["encoding"]["y"]["axis"]["minExtent"] == marca["encoding"]["y"]["axis"]["maxExtent"] == 70
    assert all(s["padding"] == specs[0]["padding"] for s in specs[:6])
    assert specs[0]["padding"]["right"] == 80
    assert all(any(c.get("name") == "margen_diario" for c in capas_grafico(s)) for s in specs[:6])
    volumenes = [f["volumen_nominal_m3"] for filas in specs[2]["datasets"].values() for f in filas if "volumen_nominal_m3" in f]
    assert sum(volumenes) == pytest.approx(datos.volumen_nominal_m3.sum())
    for spec in specs:
        assert all(c["encoding"].get("text", {}).get("field") in {"referencia", "_referencia_valor"}
                   for c in capas_grafico(spec) if c.get("mark", {}).get("type") == "text")

@pytest.mark.parametrize("titulo,afectados", [
    ("Rendimiento y mezcla por día", [0, 1]), ("Producción por día", [2, 3, 4]),
    ("Comportamiento por asignación en el tiempo", [5]), ("Destino de la recuperación", [6]),
])
def test_toggle_etiquetas_por_tarjeta(datos_periodos, monkeypatch, titulo, afectados):
    periodo = datos_periodos[0].copy()
    periodo["destino_recuperacion"] = [None, None, "Otros", "RECUP"]
    periodo["volumen_nominal_m3"] += .5
    segundo = periodo.assign(fecha=date.today() - timedelta(days=1), run_id=lambda d: d.run_id + 100)
    datos = pd.concat([periodo, segundo], ignore_index=True)
    monkeypatch.setattr(facts_repo, "load_production", lambda *a, **kw: datos.copy())
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    assert not app.exception and len(app.toggle) == 4
    originales = graficos_app(app)
    app.toggle(key=f"etiquetas-{titulo}").set_value(True).run()
    assert not app.exception
    specs = graficos_app(app)
    for indice in afectados:
        capas = list(capas_grafico(specs[indice]))
        etiquetas = [c for c in capas if c.get("mark", {}).get("type") == "text"
                     and c["encoding"]["text"].get("field") not in {"referencia", "_referencia_valor"}]
        assert len(etiquetas) == (1 if indice == 1 else 2)
        texto = etiquetas[-1]
        assert "stroke" not in texto["mark"]
        if indice == 1:
            assert texto["mark"]["fontSize"] == 11 and texto["mark"]["dy"] == 0
            assert texto["mark"]["opacity"] == {"expr": "(min(24, bandwidth('x') * 0.7)) >= 18 ? 1 : 0"}
            assert texto["encoding"]["text"]["field"] == "_porcentaje_cl_0"
            assert texto["encoding"]["y"]["field"] == "_centro"
            assert texto["transform"] == [{"filter": "datum._porcentaje >= 10"}]
            assert texto["encoding"]["color"] == {"value": {"expr": "datum._color_texto"}}
        else:
            halo = etiquetas[0]
            assert halo["mark"]["stroke"] == "#ffffff" and halo["mark"]["strokeWidth"] == 3
            assert halo["encoding"] == texto["encoding"]
            assert texto["mark"]["fontSize"] == 11
            assert texto["mark"].get("dx" if indice == 6 else "dy") == (6 if indice == 6 else -10)
    assert all(s == originales[i] for i, s in enumerate(specs) if i not in afectados)
    app.toggle(key=f"etiquetas-{titulo}").set_value(False).run()
    assert not app.exception and graficos_app(app) == originales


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


def test_inicio_unidades_y_precision_de_tooltips(datos):
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    html = html_app(app)
    assert "qué parte del volumen de cada día" in html
    assert 'kpi-label">Volumen</div>' in html and "Volumen (m³)" in html
    assert "1.245" in html
    # Las diferencias con la meta conservan un decimal; las etiquetas siguen enteras.
    tabla = next(h.proto.body for h in app.get("html") if "<th>Escuadría</th>" in h.proto.body)
    assert re.search(r"<td>\d+,\d %</td>", tabla)
    for spec in graficos_app(app):
        for capa in capas_grafico(spec):
            for tooltip in capa.get("encoding", {}).get("tooltip", []):
                if "_cl_" in tooltip.get("field", ""):
                    assert tooltip["field"].endswith(("_cl_0", "_cl_1"))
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
    grafico = charts.rendimiento_por_asignacion_diario(serie)
    tooltip = next(c["encoding"]["tooltip"] for c in capas_grafico(grafico.to_dict()) if "tooltip" in c.get("encoding", {}))
    assert [t["title"] for t in tooltip] == ["Fecha", *[charts._ETIQUETAS[a] for a in charts._COLOR_ASIGNACION.domain]]
    detalle = list(charts.datos_grafico(grafico))
    assert len(detalle) == 1 and detalle[0].productos.tolist() == serie.productos.tolist()
    assert list(serie_diaria_por_asignacion(df.iloc[:0])) == ['fecha', 'asignacion', 'valor', 'productos']


def test_curvas_por_asignacion_seleccionables_y_sin_bloque_de_productos(datos, monkeypatch):
    from scanner_app.dashboard import charts
    from scanner_app.dashboard.rendimiento import serie_diaria_por_asignacion

    grafico = charts.rendimiento_por_asignacion_diario(serie_diaria_por_asignacion(datos))
    spec = grafico.to_dict()
    seleccion = next(p for p in spec['params'] if p['name'] == 'asignacion_destacada')
    assert seleccion['select'] == {'type': 'point', 'fields': ['asignacion'], 'on': 'click[event.item && event.item.datum && event.item.datum.asignacion]', 'clear': 'dblclick', 'toggle': 'event.shiftKey'}
    assert seleccion['bind'] == 'legend' and seleccion['views'] == ['curvas_asignacion']
    assert sum(p['name'] == 'asignacion_destacada' for p in spec['params']) == 1
    assert all('params' not in c for c in spec['layer'])
    assert spec['height'] == 350
    assert not any(c.get('mark', {}).get('type') == 'bar' for c in capas_grafico(spec))
    # La selección permanece en la curva original al añadir texto y halo.
    etiquetado = charts.presentar(charts.con_etiquetas(grafico)).to_dict()
    assert next(p for p in etiquetado['params'] if p['name'] == 'asignacion_destacada') == seleccion
    curva = next(c for c in capas_grafico(etiquetado) if c.get('name') == 'curvas_asignacion')
    assert curva['mark'] == {'type': 'line', 'strokeWidth': 2}
    assert 'tooltip' not in curva['encoding']
    puntos = next(c for c in capas_grafico(etiquetado) if c.get('name') == 'puntos_asignacion')
    assert puntos['mark'] == {'type': 'point', 'filled': True, 'size': 64}
    assert [t['title'] for t in puntos['encoding']['tooltip']] == [
        'Fecha', *[charts._ETIQUETAS[a] for a in charts._COLOR_ASIGNACION.domain]]
    assert {c: puntos['encoding'][c] for c in ('x', 'y', 'color', 'opacity')} == curva['encoding']
    assert [c['mark']['type'] for c in spec['layer']] == ['rule', 'point', 'line', 'point']
    assert curva['encoding']['opacity']['condition'] == {'param': 'asignacion_destacada', 'value': 1}
    assert curva['encoding']['x']['type'] == 'ordinal'
    assert curva['encoding']['x']['axis']['labels'] is True
    assert curva['encoding']['y']['scale']['zero'] is False
    textos = [c for c in capas_grafico(etiquetado) if c.get('mark', {}).get('type') == 'text']
    assert len(textos) == 2 and all(c['encoding']['opacity'] == curva['encoding']['opacity'] for c in textos)

    monkeypatch.setattr(facts_repo, 'load_production', lambda *a, **kw: datos.copy())
    app = AppTest.from_file(str(ROOT / 'app_pages/dashboard.py'), default_timeout=20).run(timeout=20)
    assert not app.exception
    html = html_app(app)
    assert 'Clic en una curva o en la leyenda para destacarla' in html
    assert 'doble clic para ver todas.' in html
    assert 'Cada barra muestra cómo se reparte el rendimiento' not in html
    app.toggle(key='etiquetas-Comportamiento por asignación en el tiempo').set_value(True).run()
    assert not app.exception


def test_mezcla_diaria_sin_otros_orden_colores_y_detalle(datos):
    from scanner_app.dashboard import charts
    from scanner_app.dashboard.rendimiento import porcentaje_del_volumen

    base = datos.iloc[0].to_dict()
    filas = [dict(base, tipo=t, volumen_nominal_m3=v, run_id=i // 2 + 1)
             for i, (t, v) in enumerate([("CTK", 1.), ("BLANK", 2.), ("RECUP", 3.), ("TACO", 4.), (None, 2.)])]
    df = pd.DataFrame(filas)
    segundo = df.assign(fecha=date.today() - timedelta(days=2), volumen_nominal_m3=lambda d: d.volumen_nominal_m3 * 2)
    sin_volumen = df.assign(fecha=date.today() - timedelta(days=1), volumen_nominal_m3=0.)
    df = pd.concat([df, segundo, sin_volumen], ignore_index=True)
    original = df.copy(deep=True)
    grafico = charts.mezcla_diaria(df)
    spec = grafico.to_dict()
    assert spec['mark']['type'] == 'bar'
    assert spec['mark']['stroke'] == '#ffffff' and spec['mark']['strokeWidth'] == 2
    assert not any(k.startswith('cornerRadius') for k in spec['mark'])
    assert spec['encoding']['color']['scale'] == dict(
        domain=['CTK', 'Block', 'Recuperación'], range=['#eb6834', '#2a78d6', '#eda100'])
    assert spec['encoding']['color']['sort'] == ['CTK', 'Block', 'Recuperación']
    assert 'otros' not in json.dumps(spec, ensure_ascii=False).lower()
    assert [t['title'] for t in spec['encoding']['tooltip']] == [
        'Fecha', 'CTK (%)', 'Block (%)', 'Recuperación (%)', 'Volumen (m³)', 'N.º RUN']
    assert spec['encoding']['y']['scale']['domain'] == [0, 100]
    assert charts.presentar(grafico).to_dict()['title']['text'] == 'Parte del volumen (%)'
    largo = pd.DataFrame(next(iter(spec['datasets'].values())))
    assert largo.fecha.nunique() == 2
    for fecha, dia in largo.groupby('fecha'):
        assert dia._segmento.tolist() == ['CTK', 'Block', 'Recuperación']
        assert dia._porcentaje.sum() == pytest.approx(50)
        assert dia._inicio.tolist() == pytest.approx([0, *dia._fin.tolist()[:-1]])
        assert dia._fin.iloc[-1] == pytest.approx(50)
        grupo = df[pd.to_datetime(df.fecha) == pd.Timestamp(fecha)]
        for campo, tipo in [('ctk', 'CTK'), ('block', 'BLANK'), ('recuperacion', 'RECUP')]:
            assert dia[campo].iloc[0] == pytest.approx(porcentaje_del_volumen(grupo, 'tipo', tipo))
    detalle = list(charts.datos_grafico(grafico))
    assert len(detalle) == 1 and len(detalle[0]) == 2
    assert list(detalle[0]) == ['fecha', 'ctk', 'block', 'recuperacion', 'volumen_nominal_m3', 'num_runs']
    assert detalle[0].num_runs.tolist() == [3, 3]
    pd.testing.assert_frame_equal(df, original)


@pytest.mark.parametrize('agrupacion', ['Día', 'Semana', 'Mes'])
def test_barras_desde_cero_centradas_ancho_y_agregacion(datos, agrupacion):
    from scanner_app.dashboard import charts
    from scanner_app.dashboard.rendimiento import agrupar_periodo, resumen_diario

    otro = datos.assign(fecha=date.today() - timedelta(days=40), run_id=lambda d: d.run_id + 10)
    rechazo = datos.assign(fecha=date.today() - timedelta(days=2), run_id=100, es_rechazo=True)
    df = pd.concat([datos, otro, rechazo, datos.iloc[:1]], ignore_index=True)
    dominio = sorted(pd.to_datetime(agrupar_periodo(df, agrupacion)).dt.strftime("%Y-%m-%d").unique().tolist())
    for dibujar, campo in [(charts.volumen_en_el_tiempo, 'volumen_nominal_m3'),
                           (charts.metros_lineales_en_el_tiempo, 'largo_m'), (charts.cortes_en_el_tiempo, 'total_cortes')]:
        grafico = dibujar(df, agrupacion, dominio_fechas=dominio)
        spec = grafico.to_dict()
        barra = next(c for c in capas_grafico(spec) if c.get('mark', {}).get('type') == 'bar')
        assert barra['mark']['color'] == '#38679e'
        assert barra['mark']['width'] == {'expr': "min(24, bandwidth('x') * 0.7)"}
        assert barra['mark']['cornerRadiusTopLeft'] == barra['mark']['cornerRadiusTopRight'] == 4
        assert not any(k.startswith('cornerRadiusBottom') for k in barra['mark'])
        assert barra['encoding']['x']['type'] == 'ordinal' and barra['encoding']['x']['bandPosition'] == .5
        assert barra['encoding']['x']['scale']['domain'] == dominio
        assert barra['encoding']['y']['scale']['zero'] is True
        assert barra['encoding']['y']['stack'] is None
        if agrupacion == 'Día':
            esperado = resumen_diario(df)
            assert [t['title'] for t in barra['encoding']['tooltip']] == ['Fecha', 'Volumen (m³)', 'Cortes', 'Metros lineales (m)', 'N.º RUN']
        else:
            esperado = df.drop_duplicates('run_id') if campo == 'total_cortes' else df[~df.es_rechazo]
            esperado = esperado.assign(periodo=agrupar_periodo(esperado, agrupacion))
            esperado = esperado.groupby('periodo').agg(**{campo: (campo, 'sum'), 'num_runs': ('run_id', 'nunique')})
        detalle = next(d for d in charts.datos_grafico(grafico) if campo in d)
        assert detalle[campo].tolist() == pytest.approx(esperado[campo].tolist())
        assert detalle.num_runs.tolist() == esperado.num_runs.tolist()
        referencia = next(d for d in charts.datos_grafico(grafico) if 'referencia' in d)
        assert referencia.referencia.tolist() == ['Promedio']
        assert referencia.valor.iloc[0] == pytest.approx(esperado[campo].mean())

def test_tooltip_rendimiento_por_dia_diferencia_meta_y_run(datos):
    from scanner_app.dashboard import charts
    from scanner_app.dashboard.rendimiento import serie_diaria_rendimiento, promedio_por_lote

    rechazo = datos.iloc[:1].assign(run_id=50, es_rechazo=True)
    sin_run = datos.iloc[:1].assign(run_id=None)
    df = pd.concat([datos, rechazo, sin_run], ignore_index=True)
    serie = serie_diaria_rendimiento(df)
    meta = promedio_por_lote(df) + 1.3
    grafico = charts.rendimiento_diario(serie, meta, rotulo='Meta')
    spec = grafico.to_dict()
    captura = next(c for c in capas_grafico(spec) if c.get('name', '').startswith('captura_rendimiento'))
    assert [t['title'] for t in captura['encoding']['tooltip']] == [
        'Fecha', 'Rendimiento total (%)', 'Diferencia con la meta (pp)', 'Block (%)', 'CTK (%)', 'Volumen (m³)', 'N.º RUN']
    filas = [f for ds in spec['datasets'].values() for f in ds if 'rendimiento_total' in f]
    assert len(filas) == 1 and filas[0]['_diferencia_meta'] == '−1,3 pp'
    assert filas[0]['volumen_nominal_m3'] == pytest.approx(df.loc[~df.es_rechazo, 'volumen_nominal_m3'].sum())
    assert filas[0]['num_runs'] == 3
    assert filas[0]['rendimiento_total'] == pytest.approx(promedio_por_lote(df))
    reglas = [c for c in capas_grafico(spec) if c.get('mark', {}).get('type') == 'rule']
    assert reglas[0]['mark'] == {'type': 'rule', 'color': '#7d8b91', 'strokeDash': [6, 4], 'strokeWidth': 1.5, 'clip': True}
    assert reglas[1]['mark'] == {'type': 'rule', 'color': '#9aa7ab', 'strokeWidth': 1}
    assert spec['layer'][0] is reglas[0]  # Meta debajo de los datos.
    hover = next(p for p in spec['params'] if p['name'] == 'dia_rendimiento')
    assert hover['select']['nearest'] and hover['select']['fields'] == ['fecha']
    assert 'y' not in captura['encoding']  # El cursor puede estar a cualquier altura.
    assert len(list(charts.datos_grafico(grafico))) == 2  # Datos y meta.


def test_detalles_diarios_tabla_unica_espanol_y_formato(datos, monkeypatch):
    capturas = []
    monkeypatch.setattr(st, 'html', capturas.append)
    app = AppTest.from_file(str(ROOT / 'app_pages/dashboard.py'), default_timeout=20).run(timeout=20)
    assert not app.exception
    tablas = [h for h in capturas if 'aria-label="Tabla de datos"' in h]
    assert len(tablas) == 4  # Una por tarjeta; las referencias no crean otras tablas.
    assert re.findall(r'<th>(.*?)</th>', tablas[0]) == [
        'Fecha', 'Rendimiento total (%)', 'Diferencia con la meta (pp)', 'CTK (%)', 'Block (%)',
        'Recuperación (%)', 'Volumen (m³)', 'N.º RUN']
    assert re.findall(r'<th>(.*?)</th>', tablas[1]) == ['Fecha', 'Volumen (m³)', 'Cortes', 'Metros lineales (m)', 'N.º RUN']
    assert re.findall(r'<th>(.*?)</th>', tablas[2]) == ['Fecha', 'Asignación', 'Rendimiento (%)', 'Productos']
    assert 'BL_21X100_Base (1.235 m³)' in tablas[2] and 'RR_21X100_Base (10 m³)' in tablas[2]
    assert all('_cl_' not in t and '_etiqueta' not in t and '_segmento' not in t for t in tablas)
    assert date.today().strftime('%d-%m-%Y') in tablas[0]
    assert ' %</td>' in tablas[0] and '0,0 pp</td>' in tablas[0]
    assert '1.245</td>' in tablas[1]

@pytest.mark.parametrize("dias", [1, 30])
def test_etiquetas_mezcla_compactas_se_ocultan_segun_ancho(datos, dias):
    from scanner_app.dashboard import charts

    inicio = pd.Timestamp(datos.fecha.min()) - pd.Timedelta(hours=12)
    dominio = [inicio.isoformat(), (inicio + pd.Timedelta(days=dias)).isoformat()]
    grafico = charts.mezcla_diaria(datos, dominio_fechas=dominio)
    spec = charts.presentar(charts.con_etiquetas(grafico)).to_dict()
    barra = next(c for c in capas_grafico(spec) if c.get("mark", {}).get("type") == "bar")
    etiquetas = [c for c in capas_grafico(spec) if c.get("mark", {}).get("type") == "text"]
    assert len(etiquetas) == 1
    texto = etiquetas[0]
    ancho = barra["mark"]["width"]["expr"]
    assert ancho == "min(24, bandwidth('x') * 0.7)"
    assert texto["mark"]["opacity"] == {"expr": f"({ancho}) >= 18 ? 1 : 0"}
    assert texto["mark"]["fontSize"] == 11
    assert "stroke" not in texto["mark"] and "strokeWidth" not in texto["mark"]
    assert "opacity" not in texto["encoding"]
    assert texto["encoding"]["text"]["field"] == "_porcentaje_cl_0"
    assert texto["encoding"]["y"]["field"] == "_centro"
    assert texto["transform"] == [{"filter": "datum._porcentaje >= 10"}]



def test_resumen_diario_formula_volumen_rechazo_y_cortes_unicos(datos):
    from scanner_app.dashboard.rendimiento import resumen_diario, promedio_por_lote, porcentaje_del_volumen
    from scanner_app.dashboard import charts

    base = datos.iloc[0].to_dict()
    jueves, lunes = date(2026, 11, 19), date(2026, 11, 23)
    df = pd.DataFrame([
        dict(base, fecha=jueves, run_id=1, tipo='CTK', volumen_nominal_m3=2., volumen_nominal_pct=.2, largo_m=10., total_cortes=20),
        dict(base, fecha=jueves, run_id=1, tipo='BLANK', volumen_nominal_m3=3., volumen_nominal_pct=.3, largo_m=15., total_cortes=20),
        dict(base, fecha=jueves, run_id=2, tipo='RECUP', volumen_nominal_m3=1., volumen_nominal_pct=.1, largo_m=5., es_rechazo=True, total_cortes=10),
        dict(base, fecha=jueves, run_id=None, tipo='TACO', volumen_nominal_m3=4., volumen_nominal_pct=.9, largo_m=20., total_cortes=99),
        # El RUN ya figuraba el jueves: sus cortes no se vuelven a contar otro día.
        dict(base, fecha=lunes, run_id=1, tipo='BLANK', volumen_nominal_m3=5., volumen_nominal_pct=.5, largo_m=25., total_cortes=20),
        dict(base, fecha=lunes, run_id=3, tipo='CTK', volumen_nominal_m3=1., volumen_nominal_pct=.1, largo_m=5., total_cortes=None),
    ])
    original = df.copy(deep=True)
    resumen = resumen_diario(df, 86)
    assert resumen.fecha.tolist() == [jueves, lunes]
    for fila in resumen.itertuples(index=False):
        dia = df[df.fecha == fila.fecha]
        assert fila.rendimiento_total == pytest.approx(promedio_por_lote(dia))
        assert fila.diferencia_meta == pytest.approx(fila.rendimiento_total - 86)
        for campo, tipo in [('ctk', 'CTK'), ('block', 'BLANK'), ('recuperacion', 'RECUP')]:
            assert getattr(fila, campo) == pytest.approx(porcentaje_del_volumen(dia, 'tipo', tipo))
        assert fila.ctk + fila.block + fila.recuperacion + fila.otros == pytest.approx(100)
        assert fila.volumen_nominal_m3 == pytest.approx(dia.loc[~dia.es_rechazo, 'volumen_nominal_m3'].sum())
        assert fila.largo_m == pytest.approx(dia.loc[~dia.es_rechazo, 'largo_m'].sum())
        assert fila.num_runs == dia.run_id.nunique()
    assert resumen.total_cortes.tolist() == [30, 0]
    assert resumen.num_runs.tolist() == [2, 2]
    assert resumen_diario(df).diferencia_meta.isna().all()
    assert 'total_cortes' not in resumen_diario(df.drop(columns='total_cortes'))
    for campo in ['volumen_nominal_m3', 'total_cortes', 'largo_m']:
        datos_grafico = next(t for t in charts.datos_grafico(charts.produccion_diaria(resumen, campo)) if campo in t)
        assert datos_grafico[campo].tolist() == resumen[campo].tolist()
    pd.testing.assert_frame_equal(df, original)


@pytest.mark.parametrize('meta', [None, 86.])
def test_puntos_rojos_solo_bajo_meta_y_escala_band(meta):
    from scanner_app.dashboard import charts

    datos = pd.DataFrame({'fecha': pd.to_datetime(['2026-11-19', '2026-11-23', '2026-11-25']),
                          'rendimiento_total': [85., 86., 87.]})
    grafico = charts.rendimiento_diario(datos, meta)
    spec = grafico.to_dict()
    linea = next(c for c in capas_grafico(spec) if c.get('mark', {}).get('type') == 'line')
    punto = next(c for c in capas_grafico(spec) if c.get('mark', {}).get('filled'))
    assert linea['mark']['color'] == '#142126' and linea['mark']['strokeWidth'] == 2
    assert punto['mark']['size'] >= 64
    assert linea['encoding']['x']['scale']['domain'] == ['2026-11-19', '2026-11-23', '2026-11-25']
    assert punto['encoding']['x'] == linea['encoding']['x']
    assert linea['encoding']['x']['axis']['labels'] is False
    if meta is None:
        assert 'color' not in punto['encoding'] and punto['mark']['color'] == '#142126'
    else:
        assert punto['encoding']['color'] == {'condition': {'test': '(datum.rendimiento_total < 86.0)', 'value': '#d03b3b'}, 'value': '#142126'}
    assert not any(c.get('encoding', {}).get('color', {}).get('legend') for c in capas_grafico(spec))


@pytest.mark.parametrize('rotulo,valor,unidad,formateado', [
    ('Meta', 86.4, '%', '86 %'), ('Promedio', 63.2, 'm³', '63 m³'), ('Promedio', 89123., '', '89.123'),
])
def test_referencias_dos_lineas_en_margen_comun(rotulo, valor, unidad, formateado):
    from scanner_app.dashboard import charts

    base = charts._chart(pd.DataFrame({'valor': [10.]})).mark_line().encode(y='valor:Q')
    grafico = charts._con_referencia(base, valor, rotulo, unidad)
    spec = grafico.to_dict()
    regla = next(c for c in capas_grafico(spec) if c.get('mark', {}).get('type') == 'rule')
    assert regla['mark'] == {'type': 'rule', 'color': '#7d8b91', 'strokeWidth': 1.5, 'strokeDash': [6, 4], 'clip': True}
    textos = [c for c in capas_grafico(spec) if c.get('mark', {}).get('type') == 'text']
    assert [c['encoding']['text']['field'] for c in textos] == ['referencia', '_referencia_valor']
    assert [c['mark']['dy'] for c in textos] == [-7, 7]
    for c in textos:
        assert c['mark']['fontSize'] == 11 and c['mark']['color'] == '#52636b'
        assert c['mark']['align'] == 'left'
        assert c['encoding']['x'] == {'value': {'expr': 'width + 8'}}
        assert c['encoding']['y']['field'] == 'valor'
    fila = next(f for filas in spec['datasets'].values() for f in filas if 'referencia' in f)
    assert fila['referencia'] == rotulo and fila['_referencia_valor'] == formateado
    assert spec['padding']['right'] == 80


def test_tarjeta_compuesta_exige_detalle_explicito():
    from scanner_app.dashboard import charts

    figura = charts._chart(pd.DataFrame({'valor': [1.]})).mark_bar().encode(y='valor:Q')
    with pytest.raises(ValueError, match='tabla de detalle'):
        ui.grafico('Prueba', '', [figura, figura])



def test_asignaciones_no_suman_total_por_construccion(datos):
    from scanner_app.dashboard import charts
    from scanner_app.dashboard.rendimiento import resumen_diario, serie_diaria_por_asignacion

    base = datos.iloc[0].to_dict()
    df = pd.DataFrame([
        dict(base, run_id=1, asignacion=charts._COLOR_ASIGNACION.domain[0], volumen_nominal_pct=.6),
        dict(base, run_id=2, asignacion=charts._COLOR_ASIGNACION.domain[3], volumen_nominal_pct=.2),
    ])
    total = resumen_diario(df).rendimiento_total.iloc[0]
    serie = serie_diaria_por_asignacion(df)
    assert total == pytest.approx(40)
    assert serie.valor.tolist() == pytest.approx([60, 20])
    assert serie.valor.sum() == pytest.approx(80) != total



def test_tooltip_diario_asignaciones_con_productos_y_ausencias():
    from scanner_app.dashboard import charts

    asignaciones = charts._COLOR_ASIGNACION.domain
    primero, segundo = pd.Timestamp('2026-11-19'), pd.Timestamp('2026-11-23')
    serie = pd.DataFrame([
        dict(fecha=primero, asignacion=asignaciones[0], valor=66.4, productos='A (30 m³) · B (10 m³) · C (5 m³)'),
        dict(fecha=primero, asignacion=asignaciones[1], valor=11.5, productos=''),
        dict(fecha=primero, asignacion=asignaciones[2], valor=8.1, productos=None),
        dict(fecha=primero, asignacion=asignaciones[3], valor=3.8, productos='Sin productos en el período.'),
        dict(fecha=segundo, asignacion=asignaciones[0], valor=55.55, productos='D (1.234 m³)'),
        dict(fecha=segundo, asignacion=asignaciones[2], valor=0., productos='   '),
        dict(fecha=segundo, asignacion=asignaciones[3], valor=1.25, productos=float('nan')),
    ])
    original = serie.copy(deep=True)
    grafico = charts.rendimiento_por_asignacion_diario(serie)
    spec = grafico.to_dict()
    captura = next(c for c in capas_grafico(spec) if c.get('name') == 'captura_asignacion')
    puntos = next(c for c in capas_grafico(spec) if c.get('name') == 'puntos_asignacion')
    tooltip = captura['encoding']['tooltip']
    assert puntos['encoding']['tooltip'] == tooltip
    assert [t['title'] for t in tooltip] == ['Fecha', *[charts._ETIQUETAS[a] for a in asignaciones]]
    assert all(t['type'] == 'nominal' for t in tooltip)
    campos = [t['field'] for t in tooltip[1:]]
    assert set(campos).issubset(captura['transform'][0]['groupby'])
    esperado = {
        '2026-11-19': ['66,4 % — A (30 m³) · B (10 m³) · C (5 m³)', '11,5 %', '8,1 %', '3,8 %'],
        '2026-11-23': ['55,6 % — D (1.234 m³)', '—', '0,0 %', '1,3 %'],
    }
    filas = next(iter(spec['datasets'].values()))
    for fila in filas:
        assert [fila[c] for c in campos] == esperado[fila['fecha']]
    detalle = list(charts.datos_grafico(grafico))
    assert len(detalle) == 1 and list(detalle[0]) == ['fecha', 'asignacion', 'valor', 'productos']
    pd.testing.assert_frame_equal(detalle[0][['asignacion', 'valor', 'productos']].fillna(''),
                                  serie[['asignacion', 'valor', 'productos']].fillna(''))
    pd.testing.assert_frame_equal(serie, original)
