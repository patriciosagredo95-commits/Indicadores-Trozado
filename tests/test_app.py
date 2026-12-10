"""AppTest de todas las páginas, con base y Drive simulados."""

from datetime import date, datetime, timedelta, timezone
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


def html_app(app):
    return "\n".join(elemento.proto.body for elemento in app.get("html"))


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
    app = AppTest.from_file(str(ROOT / "app_pages" / f"{pagina}.py"), default_timeout=20).run(timeout=20)
    assert not app.exception, [e.message for e in app.exception]
    if pagina in ["dashboard", "rendimiento_mensual", "indice_rendimiento"]:
        html = html_app(app)
        assert 'class="kpis"' in html
        assert 'class="kpi ' in html
        assert not app.sidebar.selectbox
        assert len(app.date_input) == 2
        assert app.selectbox(key={"dashboard": "dash", "rendimiento_mensual": "rm", "indice_rendimiento": "ir"}[pagina] + "_preset").value == "Últimos 30 días"
        assert all(e.label == "Ver detalle" for e in app.expander)
        assert not any(c.value.startswith("Período:") for c in app.caption)


@pytest.mark.parametrize("pagina", ["dashboard", "rendimiento_mensual", "indice_rendimiento", "tabla_maestra"])
def test_paginas_y_graficos_con_calidad_none(pagina, datos, monkeypatch):
    datos["calidad"] = None
    maestra = master_repo.get_all(None)
    maestra["calidad"] = None
    monkeypatch.setattr(master_repo, "get_all", lambda *args: maestra.copy())
    app = AppTest.from_file(str(ROOT / "app_pages" / f"{pagina}.py"), default_timeout=20).run(timeout=20)
    assert not app.exception, [e.message for e in app.exception]
    if pagina != "tabla_maestra":
        assert 'class="kpis"' in html_app(app)


@pytest.mark.parametrize("pagina", ["dashboard", "rendimiento_mensual", "indice_rendimiento", "tabla_maestra", "cargas"])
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
    assert len(app.get("page_link")) == 5
    assert all(not enlace.proto.icon for enlace in app.get("page_link"))
    for pagina in ["rendimiento_mensual", "indice_rendimiento", "tabla_maestra", "cargas"]:
        app.switch_page(f"app_pages/{pagina}.py").run(timeout=20)
        assert not app.exception, [e.message for e in app.exception]


def test_cargas_sin_credenciales(datos):
    app = AppTest.from_file(str(ROOT / "app_pages/cargas.py"), default_timeout=20).run(timeout=20)
    assert any("cada 15 minutos" in m.value for m in app.caption)
    assert not any("cada 15 minutos" in m.value for m in app.info)
    assert not any(b.label == "Sincronizar ahora" for b in app.button)
    assert any("PC de planta esté encendido" in w.value for w in app.warning)


@pytest.mark.parametrize("horas,advertir", [(1, False), (3, True)])
def test_cargas_remota_muestra_estado_conflictos_e_historial(datos, monkeypatch, horas, advertir):
    final = datetime.now(timezone.utc) - timedelta(hours=horas)
    monkeypatch.setattr(drive_repo, "estado", lambda conn: dict(iniciado_en=final, finalizado_en=final, detalle=None, cargados=3))
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [dict(
        drive_file_id="local:RUN_401.xlsx", nombre="RUN_401.xlsx", ruta_carpeta="Trozado",
        estado="conflicto", run_numero=401, detalle="Revisar versión", procesado_en=final)])
    app = AppTest.from_file(str(ROOT / "app_pages/cargas.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    assert any("Última sincronización finalizada" in c.value for c in app.caption)
    assert any("Para reemplazar, use la app en el PC de planta" in c.value for c in app.caption)
    assert not any("Sincronizar" in b.label or "Reemplazar" in b.label for b in app.button)
    assert any("más de 2 horas" in w.value for w in app.warning) is advertir
    assert 'class="kpi-value">3<' in html_app(app)
    assert 'class="kpi-value">1<' in html_app(app)
    assert app.dataframe


def test_conflicto_con_dialogo(datos, monkeypatch):
    monkeypatch.setattr(sync_ui, "configuracion_drive", lambda: drive_sync.FuenteDriveAPI(MagicMock(), "root"))
    fila = dict(drive_file_id="id", nombre="RUN_401_ACTUALIZADO.xlsx", ruta_carpeta="Trozado/12 Diciembre",
                estado="conflicto", run_numero=401, detalle="RUN_401 ya existe como RUN_401.xlsx.",
                procesado_en=datetime.now(timezone.utc))
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [fila])
    ejecutar = MagicMock(return_value=drive_sync.ResultadoSync())
    monkeypatch.setattr(sync_ui, "ejecutar_sync", ejecutar)
    app = AppTest.from_file(str(ROOT / "app_pages/cargas.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    next(b for b in app.button if b.label == "Reemplazar con la versión de Drive").click().run()
    assert not app.exception, [e.message for e in app.exception]
    ejecutar.assert_not_called()
    next(b for b in app.button if b.label == "Confirmar reemplazo").click().run()
    assert not app.exception
    ejecutar.assert_called_once_with(reemplazo=fila)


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


@pytest.mark.parametrize("pagina", ["dashboard", "rendimiento_mensual", "indice_rendimiento", "tabla_maestra", "cargas"])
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


@pytest.mark.parametrize("pagina,prefijo", [("dashboard", "dash"), ("rendimiento_mensual", "rm"), ("indice_rendimiento", "ir")])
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
    assert app.checkbox(key="dash_rechazo").value is True


@pytest.mark.parametrize("pagina,prefijo", [("dashboard", "dash"), ("rendimiento_mensual", "rm"), ("indice_rendimiento", "ir")])
def test_turno_en_todas_las_vistas(pagina, prefijo, datos, monkeypatch):
    cargar = MagicMock(return_value=datos)
    monkeypatch.setattr(facts_repo, "load_production", cargar)
    app = AppTest.from_file(str(ROOT / "app_pages" / f"{pagina}.py"), default_timeout=20).run(timeout=20)
    app.selectbox(key=f"{prefijo}_turno").select("Noche").run()
    assert not app.exception
    assert cargar.call_args.kwargs["turno"] == 2


def test_foco_condicional_y_trazabilidad_del_periodo(datos, monkeypatch):
    datos["run_numero"] = [401, 402]
    app = AppTest.from_file(str(ROOT / "app_pages/dashboard.py"), default_timeout=20).run(timeout=20)
    app.date_input(key="dash_desde").set_value(date.today()).run()
    assert "Foco de revisión" not in html_app(app)
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [
        dict(estado="error"), dict(estado="conflicto"),
        dict(estado="cargado", run_numero=401, detalle="Volumen Nominal [%] calculado desde el total de Tablas"),
        dict(estado="cargado", run_numero=999, detalle="Volumen Nominal [%] calculado desde el total de Tablas"),
    ])
    app.run()
    html = html_app(app)
    assert not app.exception
    assert "1 archivo con error" in html and "1 conflicto pendiente" in html
    assert "1 RUN con el % de volumen nominal calculado en el período" in html
    assert "días calendario sin RUN" not in html
    assert any(b.label == "Revisar cargas" for b in app.button)


def test_kpi_escapa_textos_y_mantiene_formato_chileno():
    assert ui.numero(1234.56, 2) == "1.234,56"
    html = ui.kpi('<img src=x>', "1.234,56", nota='A&B', estado='" onclick="x')
    assert "<img" not in html and "&lt;img" in html
    assert "A&amp;B" in html
    assert 'class="kpi neutral"' in html


def test_graficos_colores_meta_rotulo_y_detalle(datos):
    from scanner_app.dashboard import charts
    import json

    serie = pd.DataFrame({"periodo": pd.to_datetime(["2026-12-01", "2026-12-02"]), "valor": [70., 90.]})
    original = serie.copy(deep=True)
    grafico = charts.rendimiento_real_vs_meta(serie, 80.)
    spec = charts.presentar(grafico).to_dict()
    contenido = json.dumps(spec)
    assert "#cc0000" not in contenido.lower() and "#dd0000" not in contenido.lower()
    assert "#19744d" in contenido and "#e06666" in contenido
    assert "Cumple" in contenido and "Bajo la meta" in contenido
    assert spec["config"]["font"] == "IBM Plex Sans"
    assert any(capa.get("mark", {}).get("type") == "rule" and capa["mark"]["strokeDash"] == [4, 5]
               for capa in capas_grafico(spec))
    tablas = list(charts.datos_grafico(grafico))
    assert list(tablas[0]["valor"]) == [70., 90.]
    assert tablas[1]["referencia"].iloc[0] == "Referencia 80,0 %"
    pd.testing.assert_frame_equal(serie, original)
    barras = charts.presentar(charts.top_escuadrias(datos)).to_dict()
    assert any(capa["mark"]["type"] == "text" for capa in barras["layer"])
    mix = charts.presentar(charts.mix_asignacion_por_escuadria(datos)).to_dict()
    assert any(capa["mark"]["type"] == "text" for capa in mix["layer"])


def test_periodos_calendario():
    from scanner_app.dashboard.filtros import rango_periodo

    assert rango_periodo("Este mes", date(2020, 1, 1), hoy=date(2026, 12, 10)) == (date(2026, 12, 1), date(2026, 12, 10))
    assert rango_periodo("Mes anterior", date(2020, 1, 1), hoy=date(2026, 1, 10)) == (date(2025, 12, 1), date(2025, 12, 31))


def capas_grafico(spec):
    yield spec
    for capa in spec.get("layer", []):
        yield from capas_grafico(capa)


def test_locale_ejes_y_leyendas_en_todos_los_graficos(datos):
    from scanner_app.dashboard import charts, kpis
    from scanner_app.dashboard.rendimiento import serie_diaria_rendimiento, serie_diaria_por_asignacion

    serie = serie_diaria_rendimiento(datos)
    graficos = [
        charts.volumen_en_el_tiempo(datos), charts.metros_lineales_en_el_tiempo(datos),
        charts.rendimiento_en_el_tiempo(serie, 86.7), charts.rendimiento_diario(serie, 86.7),
        charts.distribucion_por_dimension(datos, "asignacion"), charts.top_escuadrias(datos),
        charts.cortes_en_el_tiempo(datos), charts.mix_asignacion_por_escuadria(datos),
        charts.pareto_destino_recuperacion(datos), charts.ranking_operador(kpis.ranking_operador(datos)),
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
        assert spec["config"]["numberFormat"] == ",.2~f" and "format" not in spec["config"]["axis"]
        assert spec["title"]["anchor"] == "start" and spec["title"]["fontSize"] == 12
        for capa in capas_grafico(spec):
            for canal, eje in capa.get("encoding", {}).items():
                if canal in {"x", "y"} and "field" in eje:
                    assert eje["title"] is None and eje["axis"]["title"] is None
                    assert eje["axis"]["grid"] is (canal == "y")
                if canal == "color" and "field" in eje and eje.get("legend") is not None:
                    assert eje["legend"]["orient"] == "bottom"
                    assert eje["legend"]["direction"] == "horizontal"
                    assert "Producto principal" in eje["legend"]["labelExpr"]
    # Una fecha que llega a Vega como objeto {year, month, date} se descarta y
    # el gráfico queda sin línea ni eje X.
    assert fechas and all(isinstance(f, str) for f in fechas)
    tooltips = charts._chart(pd.DataFrame({"volumen": [50000.5], "valor": [86.7]})).data
    assert tooltips["volumen_cl_1"].iloc[0] == "50.000,5"
    assert tooltips["valor_pct_cl_1"].iloc[0] == "86,7 %"


def test_lineas_porcentaje_con_dominio_ajustado_y_referencia():
    from scanner_app.dashboard import charts

    serie = pd.DataFrame({"fecha": pd.to_datetime(["2026-12-01", "2026-12-02"]),
                          "serie": ["Total", "Total"], "valor": [75., 95.]})
    for dibujar in (charts.rendimiento_en_el_tiempo, charts.rendimiento_diario):
        spec = charts.presentar(dibujar(serie, 86.7)).to_dict()
        linea = next(c for c in capas_grafico(spec) if c.get("mark", {}).get("type") == "line")
        escala = linea["encoding"]["y"]["scale"]
        assert escala["zero"] is False
        assert 0 < escala["domain"][0] < 75 < 95 < escala["domain"][1] < 100
        assert any(c.get("mark", {}).get("type") == "rule" for c in capas_grafico(spec))
        assert any(d.get("referencia") == "Referencia 86,7 %" for filas in spec["datasets"].values() for d in filas)


@pytest.mark.parametrize("cantidad", [10, 30])
def test_barras_del_indice_bandas_etiquetas_y_referencia(cantidad):
    from scanner_app.dashboard import charts

    serie = pd.DataFrame({"periodo": pd.date_range("2026-11-01", periods=cantidad), "valor": [84.9] * cantidad})
    spec = charts.presentar(charts.rendimiento_real_vs_meta(serie, 86.3)).to_dict()
    capas = list(capas_grafico(spec))
    barra = next(c for c in capas if c.get("mark", {}).get("type") == "bar")
    assert barra["encoding"]["x"]["type"] == "ordinal"
    assert len(barra["encoding"]["x"]["sort"]) == cantidad
    assert len(barra["encoding"]["x"]["axis"]["values"]) <= 10
    assert barra["encoding"]["y"]["scale"]["zero"] is True
    textos = [c for c in capas if c.get("mark", {}).get("type") == "text"]
    assert len(textos) == (2 if cantidad <= 15 else 1)
    referencia = next(c for c in textos if c["encoding"]["text"]["field"] == "referencia")
    assert referencia["encoding"]["y"] == {"value": 0}
    assert referencia["mark"]["dy"] < 0 and referencia["mark"]["align"] == "right"


def test_mensual_sin_run_cero_valido_y_orden_tarjetas(datos):
    import re

    datos.drop(datos[datos.turno != 1].index, inplace=True)
    datos.loc[:, "volumen_nominal_pct"] = 0.0
    app = AppTest.from_file(str(ROOT / "app_pages/rendimiento_mensual.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    grupos = re.findall(r'<section class="kpis".*?</section>', html_app(app), re.S)
    assert re.findall(r'class="kpi-label">([^<]+)', grupos[0]) == ["Rendimiento total", "Rendimiento a Blank", "Rendimiento a CTK"]
    assert re.findall(r'class="kpi-label">([^<]+)', grupos[1]) == [
        "Producto principal", "Co-producto principal", "Co-producto secundario", "Recuperación"]
    assert "Turno día" not in "".join(grupos)
    asignaciones = re.findall(r'<article.*?</article>', grupos[1], re.S)
    assert 'class="kpi-value">0,0<small>%</small>' in asignaciones[0]
    for tarjeta in asignaciones[1:]:
        assert 'class="kpi-value">Sin RUN<small></small>' in tarjeta
        assert "respecto del período anterior" not in tarjeta


def test_tablas_nulos_porcentajes_y_configuracion_numerica(monkeypatch):
    capturas = []
    monkeypatch.setattr(st, "html", capturas.append)
    datos = pd.DataFrame({"Destino": [None, "None"], "Índice de rendimiento (%)": [90.26, None]})
    original = datos.copy(deep=True)
    ui.tabla(datos)
    assert "None" not in capturas[0] and "90,26 %" in capturas[0] and "—" in capturas[0]
    pd.testing.assert_frame_equal(datos, original)
    assert ui.columnas()["espesor_mm"]["type_config"]["format"] == "localized"
    assert ui.columnas(archivos=True)["nombre"]["label"] == "Archivo"


def test_cargas_detalle_completo_y_encabezado_comun(datos, monkeypatch):
    detalle = "Error en <ruta> & archivo: " + "detalle completo " * 100
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [dict(
        nombre="RUN_401.xlsx", estado="error", ruta_carpeta="Trozado", detalle=detalle,
        run_numero=401, procesado_en=datetime.now(timezone.utc))])
    app = AppTest.from_file(str(ROOT / "app_pages/cargas.py"), default_timeout=20).run(timeout=20)
    assert not app.exception
    html = html_app(app)
    assert '<header class="sect"><h2>Archivos con error</h2>' in html
    assert '<header class="sect"><h2>Historial de RUN</h2>' in html
    assert "Error en &lt;ruta&gt; &amp; archivo:" in html and "detalle completo " * 100 in html
    assert any(e.label == "Ver detalle: RUN_401.xlsx" for e in app.expander)
    assert not any(s.value == "Archivos con error" for s in app.subheader)
