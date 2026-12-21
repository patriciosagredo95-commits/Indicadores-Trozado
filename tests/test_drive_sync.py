"""Pruebas sin credenciales, red ni acceso a la base de producción."""

from contextlib import contextmanager
import hashlib
import os
import sys
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock

import openpyxl
import pytest
from sqlalchemy import create_engine, text

from scanner_app import drive_sync as sync
from scanner_app.config import RUN_META_FILAS, RUN_PRODUCTOS_HEADERS_REQUERIDOS
from scanner_app.repository import drive_repo

BUENO = "RUN_401--2026-12-07--21X100X4000-MADERA-ANTIGUA-TURNO-DÍA.xlsx"
FUENTE = sync.FuenteDriveAPI(MagicMock())
DEFECTOS = "RUN_401-Defects--2026-12-07--21X100X4000-MADERA-ANTIGUA-TURNO-DÍA-DEFECTOS-.xlsx"


def item(nombre=BUENO, id="archivo", md5="abc", modified="2026-12-07T12:00:00Z"):
    return dict(id=id, name=nombre, mimeType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                modifiedTime=modified, md5Checksum=md5, ruta_carpeta="Trozado/2026/12 Diciembre")


@pytest.mark.parametrize("nombre,mime,esperado", [
    (BUENO, "xlsx", "run"), (DEFECTOS, "xlsx", "ignorar"),
    ("RUN_355--2026-11-25_20.5x68x4000_semilateral_actualizado.xlsx", "xlsx", "run"),
    ("RUN_1.XLSX", "xlsx", "run"), ("~$RUN_1.xlsx", "xlsx", "ignorar"),
    ("otro.xlsx", "xlsx", "ignorar"), ("RUN_1.csv", "xlsx", "ignorar"),
    ("dEfEcToS", sync.FOLDER_MIME, "ignorar"), ("12 Diciembre", sync.FOLDER_MIME, "carpeta"),
])
def test_filtro(nombre, mime, esperado):
    assert sync.clasificar_archivo(dict(name=nombre, mimeType=mime)) == esperado


def test_recorrido_paginacion_unidad_compartida():
    service = MagicMock()
    api = service.files.return_value
    api.get.return_value.execute.return_value = dict(name="Trozado", mimeType=sync.FOLDER_MIME, driveId="unidad")
    api.list.return_value.execute.side_effect = [
        dict(nextPageToken="p2", files=[dict(id="mes", name="12 Diciembre", mimeType=sync.FOLDER_MIME)]),
        dict(files=[dict(id="def", name="DEFECTOS", mimeType=sync.FOLDER_MIME)]),
        dict(files=[item(), item(DEFECTOS)]),
    ]
    archivos = sync.listar_runs(service, "raiz")
    assert [a["name"] for a in archivos] == [BUENO]
    assert archivos[0]["ruta_carpeta"] == "Trozado/12 Diciembre"
    assert api.list.call_count == 3
    for llamada in api.list.call_args_list:
        params = llamada.kwargs
        assert params["supportsAllDrives"] and params["includeItemsFromAllDrives"]
        assert params["corpora"] == "drive" and params["driveId"] == "unidad"
        assert "'def'" not in params["q"]
    assert api.list.call_args_list[1].kwargs["pageToken"] == "p2"


def test_busqueda_incompleta_no_se_presenta_como_exitosa():
    service = MagicMock()
    service.files.return_value.get.return_value.execute.return_value = dict(name="Trozado", mimeType=sync.FOLDER_MIME)
    service.files.return_value.list.return_value.execute.return_value = dict(incompleteSearch=True)
    with pytest.raises(RuntimeError, match="incompleta"):
        sync.listar_runs(service, "root")


def test_version_solo_cambia_fecha_o_md5():
    anterior = dict(modified_time=datetime(2026, 12, 7, 12, tzinfo=timezone.utc), md5="abc")
    assert not sync.cambio(item(), anterior)
    assert sync.cambio(item(md5="otro"), anterior)
    assert sync.cambio(item(modified="2026-12-08T12:00:00Z"), anterior)
    assert sync.cambio(item(), None)


def test_descarga_a_memoria_y_verifica_md5(monkeypatch):
    contenido = b"contenido de prueba"
    modulo = ModuleType("googleapiclient.http")
    class Downloader:
        def __init__(self, archivo, request):
            self.archivo = archivo
        def next_chunk(self, **kwargs):
            self.archivo.write(contenido)
            return None, True
    modulo.MediaIoBaseDownload = Downloader
    monkeypatch.setitem(sys.modules, "googleapiclient.http", modulo)
    service = MagicMock()
    meta = item(md5=hashlib.md5(contenido).hexdigest())
    archivo = sync.descargar(service, meta)
    assert isinstance(archivo, BytesIO)
    assert archivo.name == BUENO and archivo.read() == contenido
    service.files.return_value.get_media.assert_called_once_with(fileId="archivo", supportsAllDrives=True)
    with pytest.raises(ValueError, match="cambió"):
        sync.descargar(service, item(md5="otro"))


def test_cliente_cuenta_servicio_solo_lectura(monkeypatch):
    credenciales = MagicMock()
    build = MagicMock()
    auth = ModuleType("google.oauth2.service_account")
    auth.Credentials = credenciales
    discovery = ModuleType("googleapiclient.discovery")
    discovery.build = build
    monkeypatch.setitem(sys.modules, "google.oauth2.service_account", auth)
    monkeypatch.setitem(sys.modules, "googleapiclient.discovery", discovery)
    datos = {"client_email": "ejemplo@example.com", "private_key": "ejemplo"}
    sync.crear_servicio(datos)
    credenciales.from_service_account_info.assert_called_once_with(datos, scopes=["https://www.googleapis.com/auth/drive.readonly"])
    assert build.call_args.args == ("drive", "v3")


def libro_run(numero=401):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"RUN_{numero}"
    valores = dict(run_numero=f"RUN_{numero}", estado="Finalizado", operador="Operador de prueba",
                   turno="Día", comienzo=datetime(2026, 12, 7, 8), fin=datetime(2026, 12, 7, 9))
    for campo, (fila, etiqueta) in RUN_META_FILAS.items():
        ws.cell(fila, 1, etiqueta)
        ws.cell(fila, 2, valores[campo])
    ws.cell(29, 1, "Cortes")
    ws.cell(29, 3, 120)
    producto = {"Estado": "Activo", "Nombre": "BL_21X100_Base", "Calidad": "A",
                "Volumen Nominal [ m³ ]": 1.5, "Cantidad [ pcs ]": 20, "Largo [ % ]": 75,
                "Largo [ m ]": 80, "Largo Máximo": 4000, "Largo Mínimo": 4000,
                "Largo Promedio [ m ]": 4, "Volumen Nominal [ % ]": 75, "Volumen [ m³ ]": 2}
    for col, header in enumerate([*RUN_PRODUCTOS_HEADERS_REQUERIDOS, "Volumen Nominal [ % ]"], start=5):
        ws.cell(2, col, header)
        ws.cell(3, col, producto[header])
    archivo = BytesIO()
    archivo.name = BUENO
    wb.save(archivo)
    archivo.seek(0)
    return archivo


@pytest.fixture
def banco(monkeypatch):
    """Transacciones reales SQLite en memoria; solo se simula el borde Postgres."""
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE runs (run_numero INTEGER PRIMARY KEY, nombre_archivo TEXT)")
        conn.exec_driver_sql("CREATE TABLE parciales (dato INTEGER)")
        conn.exec_driver_sql("""CREATE TABLE drive_sync_archivos (
            drive_file_id TEXT PRIMARY KEY, nombre TEXT, ruta_carpeta TEXT, modified_time TEXT,
            md5 TEXT, estado TEXT, run_numero INTEGER, detalle TEXT, procesado_en TEXT DEFAULT CURRENT_TIMESTAMP)""")
    # El mismo upsert SQL; SQLite usa CURRENT_TIMESTAMP en lugar de now().
    guardar_real = drive_repo.guardar
    class Adaptador:
        def __init__(self, conn): self.conn = conn
        def execute(self, sql, params):
            return self.conn.execute(text(str(sql).replace("now()", "CURRENT_TIMESTAMP")), params)
    monkeypatch.setattr(drive_repo, "guardar", lambda conn, r: guardar_real(Adaptador(conn), r))
    monkeypatch.setattr(sync, "descargar", lambda *args: libro_run())
    yield engine
    engine.dispose()


def registro(engine):
    with engine.connect() as conn:
        return dict(conn.execute(text("SELECT * FROM drive_sync_archivos")).mappings().one())


@pytest.mark.parametrize("nombre_previo,esperado", [(BUENO, "ya_cargado"), ("RUN_401_OTRA_VERSION.xlsx", "conflicto")])
def test_duplicados_no_sobrescriben(banco, monkeypatch, nombre_previo, esperado):
    with banco.begin() as conn:
        conn.execute(text("INSERT INTO runs VALUES (401, :nombre)"), dict(nombre=nombre_previo))
    ingest = MagicMock()
    monkeypatch.setattr(sync, "ingest_run", ingest)
    assert sync.procesar_archivo(banco, FUENTE, item()) == esperado
    ingest.assert_not_called()
    assert registro(banco)["estado"] == esperado


def test_carga_reutiliza_parser_validador_y_clasificador(banco, monkeypatch):
    from scanner_app.ingest.clasificador import clasificar_run
    def cargar(conn, nombre, archivo, forzar_recarga=False):
        assert not forzar_recarga
        assert archivo.metadata.run_numero_interno == 401
        clasificados = clasificar_run(archivo.productos[archivo.productos["incluido"]], nombre.escuadria_archivo)
        assert clasificados.iloc[0]["tipo"] == "BLANK"
        assert clasificados.iloc[0]["asignacion"] == "PRODUCTO PRINCIPAL"
        conn.execute(text("INSERT INTO runs VALUES (401, :nombre)"), dict(nombre=nombre.nombre_archivo))
    monkeypatch.setattr(sync, "ingest_run", cargar)
    assert sync.procesar_archivo(banco, FUENTE, item()) == "cargado"
    assert registro(banco)["run_numero"] == 401


@pytest.mark.parametrize("advertencias", [[], ["Advertencia previa de escuadría."]])
def test_carga_con_porcentaje_derivado_registra_origen_y_conserva_advertencias(banco, monkeypatch, advertencias):
    wb = openpyxl.load_workbook(libro_run())
    ws = wb.active
    for columna in range(5, ws.max_column + 1):
        if ws.cell(2, columna).value == "Volumen Nominal [ % ]":
            ws.delete_cols(columna)
            break
    for fila, etiqueta, unidad, valor in [(18, "Total", "Total", "Total"),
        (19, "Tablas", None, None), (20, "Cantidad", "piezas", 20),
        (21, "Largo", "m", 80), (22, "Área", "m2", 1),
        (23, "Volumen", "m3", 99), (24, "Área nominal", "m2", 1),
        (25, "Volumen Nominal", "m3", 2)]:
        ws.cell(fila, 1, etiqueta)
        ws.cell(fila, 2, unidad)
        ws.cell(fila, 3, valor)
    archivo = BytesIO()
    archivo.name = BUENO
    wb.save(archivo)
    wb.close()
    archivo.seek(0)
    monkeypatch.setattr(sync, "descargar", lambda *args: archivo)
    monkeypatch.setattr(sync.validator, "validar_run", lambda *args, **kwargs:
                        sync.validator.ResultadoValidacion(advertencias=advertencias))
    ingest = MagicMock()
    monkeypatch.setattr(sync, "ingest_run", ingest)
    assert sync.procesar_archivo(banco, FUENTE, item()) == "cargado"
    detalle = registro(banco)["detalle"]
    assert detalle == " ".join([*advertencias,
        "Volumen Nominal [%] calculado desde el total de Tablas (formato del scanner desde 26-11-2026)"])
    assert ingest.call_args.args[2].volumen_nominal_pct_derivado


def test_error_hace_rollback_y_permite_siguiente(banco, monkeypatch):
    def falla(conn, *args, **kwargs):
        conn.execute(text("INSERT INTO parciales VALUES (1)"))
        raise ValueError("Error de carga simulado")
    monkeypatch.setattr(sync, "ingest_run", falla)
    assert sync.procesar_archivo(banco, FUENTE, item()) == "error"
    with banco.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM parciales")).scalar() == 0
    assert "Error de carga simulado" in registro(banco)["detalle"]
    monkeypatch.setattr(sync, "ingest_run", lambda *args, **kwargs: 2)
    assert sync.procesar_archivo(banco, FUENTE, item(id="siguiente")) == "cargado"


def test_error_parseo_no_carga(banco, monkeypatch):
    monkeypatch.setattr(sync, "parse_run_file", MagicMock(side_effect=ValueError("Formato no reconocido")))
    ingest = MagicMock()
    monkeypatch.setattr(sync, "ingest_run", ingest)
    assert sync.procesar_archivo(banco, FUENTE, item()) == "error"
    ingest.assert_not_called()
    assert "Formato no reconocido" in registro(banco)["detalle"]


def test_reemplazo_explicitamente_forzado(banco, monkeypatch):
    ingest = MagicMock(return_value=9)
    monkeypatch.setattr(sync, "ingest_run", ingest)
    assert sync.procesar_archivo(banco, FUENTE, item(), forzar=True, run_esperado=401) == "cargado"
    assert ingest.call_args.kwargs["forzar_recarga"] is True
    assert sync.procesar_archivo(banco, FUENTE, item(id="otro"), forzar=True, run_esperado=999) == "error"
    assert ingest.call_count == 1


@pytest.fixture
def orquestacion(monkeypatch):
    engine = MagicMock()
    @contextmanager
    def lock(*args): yield True
    monkeypatch.setattr(sync, "bloqueo", lock)
    monkeypatch.setattr(drive_repo, "crear_esquema", MagicMock())
    monkeypatch.setattr(drive_repo, "estado", lambda conn: None)
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [])
    monkeypatch.setattr(drive_repo, "iniciar", MagicMock())
    monkeypatch.setattr(drive_repo, "finalizar", MagicMock())
    return engine


def test_sync_omite_inalterados_y_sigue_errores(orquestacion, monkeypatch):
    anterior = dict(drive_file_id="viejo", modified_time=datetime(2026, 12, 7, 12, tzinfo=timezone.utc), md5="abc")
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [anterior])
    monkeypatch.setattr(sync, "listar_runs", lambda *args: [item(id="viejo"), item(id="mal"), item(id="bien")])
    procesar = MagicMock(side_effect=["error", "cargado"])
    monkeypatch.setattr(sync, "procesar_archivo", procesar)
    resultado = sync.sincronizar(orquestacion, FUENTE)
    assert resultado.omitidos == 1
    assert resultado.estados["error"] == 1 and resultado.estados["cargado"] == 1
    assert procesar.call_count == 2


def test_descartado_no_se_reintenta_salvo_que_cambie(orquestacion, monkeypatch):
    fecha = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
    anteriores = [dict(drive_file_id="igual", modified_time=fecha, md5="abc", estado="descartado"),
                  dict(drive_file_id="editado", modified_time=fecha, md5="abc", estado="descartado")]
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: anteriores)
    monkeypatch.setattr(sync, "listar_runs", lambda *args: [item(id="igual"), item(id="editado", md5="nuevo")])
    procesar = MagicMock(return_value="cargado")
    monkeypatch.setattr(sync, "procesar_archivo", procesar)
    resultado = sync.sincronizar(orquestacion, FUENTE)
    assert resultado.omitidos == 1
    assert [c.args[2]["id"] for c in procesar.call_args_list] == ["editado"]


def test_limite_automatico_y_boton_manual(orquestacion, monkeypatch):
    monkeypatch.setattr(drive_repo, "estado", lambda conn: dict(iniciado_en=datetime.now(timezone.utc)))
    listar = MagicMock(return_value=[])
    monkeypatch.setattr(sync, "listar_runs", listar)
    assert sync.sincronizar(orquestacion, FUENTE, automatico=True).reciente
    listar.assert_not_called()
    assert not sync.sincronizar(orquestacion, FUENTE).reciente
    listar.assert_called_once()


def test_lock_ocupado_no_escribe(orquestacion, monkeypatch):
    @contextmanager
    def ocupado(*args): yield False
    monkeypatch.setattr(sync, "bloqueo", ocupado)
    assert sync.sincronizar(orquestacion, FUENTE).ocupado
    drive_repo.crear_esquema.assert_not_called()
    drive_repo.iniciar.assert_not_called()


def test_reemplazo_rechaza_version_cambiada(orquestacion, monkeypatch):
    previo = dict(drive_file_id="archivo", estado="conflicto", modified_time=datetime(2026, 12, 7, 12, tzinfo=timezone.utc), md5="abc", procesado_en=datetime.now(timezone.utc))
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [previo])
    monkeypatch.setattr(sync, "listar_runs", lambda *args: [item(md5="nuevo")])
    procesar = MagicMock()
    monkeypatch.setattr(sync, "procesar_archivo", procesar)
    with pytest.raises(ValueError, match="cambió"):
        sync.sincronizar(orquestacion, FUENTE, reemplazo=previo)
    procesar.assert_not_called()


def test_bloqueo_se_libera_ante_excepcion():
    engine = MagicMock()
    conn = engine.connect.return_value.__enter__.return_value
    conn.execute.return_value.scalar.return_value = True
    with pytest.raises(ValueError):
        with sync.bloqueo(engine) as adquirido:
            assert adquirido
            raise ValueError("fallo")
    sql = [str(c.args[0]) for c in conn.execute.call_args_list]
    assert "pg_try_advisory_lock" in sql[0]
    assert "pg_advisory_xact_lock" in sql[1]
    assert "pg_advisory_unlock" in sql[2]
    conn.rollback.assert_called_once()


def archivo_local(ruta, contenido=b"prueba", antiguedad=120):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(contenido)
    fecha = datetime.now(timezone.utc).timestamp() - antiguedad
    os.utime(ruta, (fecha, fecha))
    return ruta


def test_fuente_local_filtra_sin_leer_contenido(tmp_path, monkeypatch):
    raiz = tmp_path / "Trozado"
    valido = archivo_local(raiz / "2026" / "12 Diciembre" / BUENO)
    archivo_local(raiz / "dEfEcToS" / "mes" / "RUN_2.xlsx")
    archivo_local(raiz / DEFECTOS)
    archivo_local(raiz / "~$RUN_3.xlsx")
    archivo_local(raiz / "otro.xlsx")
    archivo_local(raiz / "RUN_4.csv")
    reciente = archivo_local(raiz / "RUN_5.xlsx", antiguedad=10)
    fuente = sync.FuenteCarpetaLocal(raiz)
    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", MagicMock(side_effect=AssertionError("No se debe descargar al listar")))
        items = fuente.listar()
    assert len(items) == 1 and fuente.omitidos == 1
    meta = items[0]
    assert meta["id"] == f"local:2026/12 Diciembre/{BUENO}"
    assert meta["ruta_carpeta"] == "Trozado/2026/12 Diciembre"
    assert meta["md5Checksum"] is None
    fecha = sync._fecha(meta["modifiedTime"])
    assert fecha.microsecond == 0 and fecha.tzinfo == timezone.utc
    assert fecha.timestamp() == int(valido.stat().st_mtime)
    with fuente.descargar(meta) as contenido:
        assert contenido.name == BUENO and contenido.read() == b"prueba"
    fecha_estable = datetime.now(timezone.utc).timestamp() - 61
    os.utime(reciente, (fecha_estable, fecha_estable))
    assert len(fuente.listar()) == 2 and fuente.omitidos == 0


def test_fuente_local_incluir_limita_subcarpetas_de_primer_nivel(tmp_path):
    raiz = tmp_path / "Trozado"
    archivo_local(raiz / "Run 2026" / "12 Diciembre" / BUENO)
    archivo_local(raiz / "run 2027" / "01 Enero" / "RUN_9--2027-01-02--20.5x68.xlsx")
    archivo_local(raiz / "Prod. scanner" / "2024" / "RUN_7--2024-12-02--21x75.xlsx")
    archivo_local(raiz / "RUN_8--2026-12-01--20.5x68.xlsx")
    # Dentro de una carpeta incluida, una subcarpeta "Prod. scanner" sí se recorre.
    archivo_local(raiz / "Run 2026" / "Prod. scanner" / "RUN_6--2026-12-01--20.5x68.xlsx")
    nombres = {i["name"] for i in sync.FuenteCarpetaLocal(raiz, incluir="Run *").listar()}
    assert nombres == {BUENO, "RUN_9--2027-01-02--20.5x68.xlsx", "RUN_6--2026-12-01--20.5x68.xlsx"}
    assert len(sync.FuenteCarpetaLocal(raiz).listar()) == 5


def test_fuente_local_ruta_inexistente_o_inaccesible(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="no existe o no es accesible"):
        sync.FuenteCarpetaLocal(tmp_path / "ausente")
    monkeypatch.setattr(sync.os, "scandir", MagicMock(side_effect=PermissionError()))
    with pytest.raises(ValueError, match="no existe o no es accesible"):
        sync.FuenteCarpetaLocal(tmp_path)


def test_version_local_tolera_precision_timestamptz():
    previo = dict(modified_time=datetime(2026, 12, 7, 12, 0, 0, 123456, tzinfo=timezone.utc), md5=None)
    assert not sync.cambio(item(md5=None), previo)
    assert not sync.cambio(item(md5=None, modified="2026-12-07T09:00:00-03:00"), previo)
    assert sync.cambio(item(md5=None, modified="2026-12-07T12:00:01Z"), previo)


def test_local_modificado_se_reprocesa_y_reciente_no_da_error(tmp_path, orquestacion, monkeypatch):
    ruta = archivo_local(tmp_path / BUENO)
    archivo_local(tmp_path / "RUN_2.xlsx", antiguedad=5)
    fuente = sync.FuenteCarpetaLocal(tmp_path)
    procesar = MagicMock(return_value="cargado")
    monkeypatch.setattr(sync, "procesar_archivo", procesar)
    primero = sync.sincronizar(orquestacion, fuente)
    assert primero.estados["cargado"] == 1 and primero.omitidos == 1
    meta = fuente.listar()[0]
    previo = dict(drive_file_id=meta["id"], modified_time=meta["modifiedTime"], md5=None, estado="cargado")
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [previo])
    assert sync.sincronizar(orquestacion, fuente).omitidos == 2
    assert procesar.call_count == 1
    nueva = ruta.stat().st_mtime - 120
    os.utime(ruta, (nueva, nueva))
    assert sync.sincronizar(orquestacion, fuente).estados["cargado"] == 1
    assert procesar.call_count == 2
    previo.update(modified_time=fuente.listar()[0]["modifiedTime"], estado="error")
    assert sync.sincronizar(orquestacion, fuente).estados["cargado"] == 1
    assert procesar.call_count == 3


def test_reemplazo_desde_fuente_local(tmp_path, orquestacion, monkeypatch):
    archivo_local(tmp_path / BUENO)
    fuente = sync.FuenteCarpetaLocal(tmp_path)
    meta = fuente.listar()[0]
    previo = dict(drive_file_id=meta["id"], modified_time=meta["modifiedTime"], md5=None,
                  estado="conflicto", procesado_en=datetime.now(timezone.utc), run_numero=401)
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [previo])
    procesar = MagicMock(return_value="cargado")
    monkeypatch.setattr(sync, "procesar_archivo", procesar)
    assert sync.sincronizar(orquestacion, fuente, reemplazo=previo).estados["cargado"] == 1
    assert procesar.call_args.args[1] is fuente
    assert procesar.call_args.kwargs == dict(forzar=True, run_esperado=401)
    fecha = (tmp_path / BUENO).stat().st_mtime - 120
    os.utime(tmp_path / BUENO, (fecha, fecha))
    with pytest.raises(ValueError, match="cambió"):
        sync.sincronizar(orquestacion, fuente, reemplazo=previo)


def test_local_reemplaza_con_mismo_pipeline(tmp_path, banco, monkeypatch):
    archivo_local(tmp_path / BUENO, libro_run().getvalue())
    fuente = sync.FuenteCarpetaLocal(tmp_path)
    ingest = MagicMock()
    monkeypatch.setattr(sync, "ingest_run", ingest)
    assert sync.procesar_archivo(banco, fuente, fuente.listar()[0], forzar=True, run_esperado=401) == "cargado"
    assert ingest.call_args.kwargs["forzar_recarga"]


@pytest.fixture
def resumen_existente(banco):
    """Campos y escalas de runs reales, en una base desechable."""
    with banco.begin() as conn:
        for campo, tipo in [("fecha", "DATE"), ("cantidad_total_pcs", "INTEGER"),
                            ("largo_total_m", "NUMERIC"), ("volumen_total_m3", "NUMERIC"),
                            ("volumen_nominal_total_m3", "NUMERIC"), ("total_cortes", "INTEGER")]:
            conn.exec_driver_sql(f"ALTER TABLE runs ADD COLUMN {campo} {tipo}")
        conn.execute(text("""INSERT INTO runs VALUES (
            401, 'nombre_anterior.xlsx', '2026-12-07', 20, 80, 2, 1.5, 120)"""))
    return banco


def test_renombrado_con_misma_fecha_y_totales_ya_cargado(resumen_existente, monkeypatch):
    ingest = MagicMock()
    monkeypatch.setattr(sync, "ingest_run", ingest)
    assert sync.procesar_archivo(resumen_existente, FUENTE, item()) == "ya_cargado"
    assert registro(resumen_existente)["detalle"] == "Cargado antes como nombre_anterior.xlsx"
    ingest.assert_not_called()
    with resumen_existente.connect() as conn:
        assert conn.execute(text("SELECT nombre_archivo FROM runs")).scalar_one() == "nombre_anterior.xlsx"


@pytest.mark.parametrize("campo,valor", [
    ("fecha", "2026-12-06"), ("cantidad_total_pcs", 21), ("largo_total_m", 80.006),
    ("volumen_total_m3", 2.00006), ("volumen_nominal_total_m3", 1.50006),
    ("total_cortes", 121), ("total_cortes", None), ("volumen_total_m3", None),
])
def test_renombrado_con_diferencias_sigue_conflicto(resumen_existente, monkeypatch, campo, valor):
    with resumen_existente.begin() as conn:
        conn.execute(text(f"UPDATE runs SET {campo} = :valor"), {"valor": valor})
    ingest = MagicMock()
    monkeypatch.setattr(sync, "ingest_run", ingest)
    assert sync.procesar_archivo(resumen_existente, FUENTE, item()) == "conflicto"
    ingest.assert_not_called()


def test_renombrado_tolera_solo_redondeo_de_runs(resumen_existente, monkeypatch):
    with resumen_existente.begin() as conn:
        conn.execute(text("""UPDATE runs SET largo_total_m = 80.005,
            volumen_total_m3 = 2.00005, volumen_nominal_total_m3 = 1.49995"""))
    monkeypatch.setattr(sync, "ingest_run", MagicMock(side_effect=AssertionError("No debe cargar")))
    assert sync.procesar_archivo(resumen_existente, FUENTE, item()) == "ya_cargado"


def test_reprocesar_conflicto_sin_cambio_una_vez(orquestacion, monkeypatch):
    previo = dict(drive_file_id="archivo", modified_time=item()["modifiedTime"], md5="abc", estado="conflicto")
    monkeypatch.setattr(drive_repo, "archivos", lambda conn: [previo])
    monkeypatch.setattr(sync, "listar_runs", lambda *args: [item()])
    procesar = MagicMock(return_value="ya_cargado")
    monkeypatch.setattr(sync, "procesar_archivo", procesar)
    assert sync.sincronizar(orquestacion, FUENTE).omitidos == 1
    procesar.assert_not_called()
    resultado = sync.sincronizar(orquestacion, FUENTE, reprocesar={"conflicto", "error"})
    assert resultado.estados["ya_cargado"] == 1 and resultado.omitidos == 0
    procesar.assert_called_once()
    assert procesar.call_args.kwargs["forzar"] is False
    previo["estado"] = "ya_cargado"
    assert sync.sincronizar(orquestacion, FUENTE, reprocesar={"conflicto", "error"}).omitidos == 1
    assert procesar.call_count == 1
