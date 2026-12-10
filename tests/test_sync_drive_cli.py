"""CLI aislado: nunca lee secretos reales ni conecta a servicios externos."""

from datetime import datetime, timezone
import logging
from unittest.mock import MagicMock

import pytest

from scanner_app.drive_sync import ResultadoSync
from scripts import sync_drive as cli


@pytest.fixture(autouse=True)
def aislado(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "configurar_registro", MagicMock())
    monkeypatch.setattr(cli, "create_engine", MagicMock(side_effect=AssertionError("Base real prohibida")))
    for nombre in ("TROZADO_DATABASE_URL", "TROZADO_CARPETA_LOCAL", "GOOGLE_APPLICATION_CREDENTIALS"):
        monkeypatch.delenv(nombre, raising=False)


def test_orden_url_e_ignora_database_url(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "base-de-otro-proyecto")
    assert cli.resolver_database_url() is None
    secretos = tmp_path / ".streamlit" / "secrets.toml"
    secretos.parent.mkdir()
    secretos.write_text('[connections.postgresql]\nurl = "base-toml"\n', encoding="utf-8")
    otro = tmp_path / "otro-directorio"
    otro.mkdir()
    monkeypatch.chdir(otro)
    assert cli.resolver_database_url() == "base-toml"
    monkeypatch.setenv("TROZADO_DATABASE_URL", "base-entorno")
    assert cli.resolver_database_url() == "base-entorno"
    assert cli.resolver_database_url("base-argumento") == "base-argumento"


def motor_lectura(monkeypatch, *, runs=True, archivos=None):
    """Rechaza cualquier SQL que no sea SELECT, incluso DDL."""
    conn = MagicMock()
    sentencias = []

    def ejecutar(sql):
        sql = str(sql)
        assert sql.startswith("SELECT "), sql
        sentencias.append(sql)
        resultado = MagicMock()
        if "to_regclass('runs')" in sql:
            resultado.scalar.return_value = "runs" if runs else None
        elif "to_regclass('drive_sync_archivos')" in sql:
            resultado.scalar.return_value = "drive_sync_archivos" if archivos is not None else None
        else:
            assert sql == "SELECT * FROM drive_sync_archivos"
            resultado.mappings.return_value = archivos
        return resultado

    conn.execute.side_effect = ejecutar
    conn.exec_driver_sql.side_effect = AssertionError("DDL prohibido")
    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value = conn
    engine.begin.side_effect = AssertionError("Escritura prohibida")
    monkeypatch.setattr(cli, "create_engine", MagicMock(return_value=engine))
    return engine, sentencias


def test_aborta_sin_runs_antes_de_escribir(monkeypatch, caplog):
    engine, sql = motor_lectura(monkeypatch, runs=False)
    sync = MagicMock(side_effect=AssertionError("No debe sincronizar"))
    monkeypatch.setattr(cli, "sincronizar", sync)
    with caplog.at_level(logging.INFO, logger=cli.LOG.name):
        assert cli.main(["--database-url", "base-prueba", "--carpeta-local", "ausente"]) == 2
    assert sql == ["SELECT to_regclass('runs')"]
    sync.assert_not_called()
    engine.begin.assert_not_called()
    assert "no contiene la tabla runs" in caplog.text


@pytest.mark.parametrize("crear", [False, True])
def test_dry_run_sin_tablas_solo_select_y_sin_descargar(tmp_path, monkeypatch, caplog, crear):
    engine, sql = motor_lectura(monkeypatch, runs=False)
    fuente = MagicMock(omitidos=1)
    fuente.listar.return_value = [dict(id="local:RUN_1.xlsx", name="RUN_1.xlsx")]
    fuente.descargar.side_effect = AssertionError("Descarga prohibida")
    monkeypatch.setattr(cli, "FuenteCarpetaLocal", lambda ruta, incluir=None: fuente)
    sync = MagicMock(side_effect=AssertionError("Escritura prohibida"))
    monkeypatch.setattr(cli, "sincronizar", sync)
    with caplog.at_level(logging.INFO, logger=cli.LOG.name):
        args = ["--database-url", "base-prueba", "--carpeta-local", str(tmp_path), "--dry-run"]
        assert cli.main(args + (["--crear-esquema"] if crear else [])) == 0
    assert sql == ["SELECT to_regclass('drive_sync_archivos')"]
    assert "Nuevos: 1" in caplog.text and "RUN_1.xlsx" in caplog.text
    assert "Omitidos: 1" in caplog.text
    fuente.descargar.assert_not_called()
    sync.assert_not_called()
    engine.begin.assert_not_called()


def test_dry_run_clasifica_versiones_y_reintentos(monkeypatch):
    fecha = datetime(2026, 12, 7, tzinfo=timezone.utc)
    anteriores = [dict(drive_file_id=n, modified_time=fecha, md5=None, estado=e)
                  for n, e in [("igual", "cargado"), ("cambio", "cargado"), ("error", "error")]]
    engine, _ = motor_lectura(monkeypatch, archivos=anteriores)
    fuente = MagicMock(omitidos=0)
    fuente.listar.return_value = [dict(id=n, name=n, md5Checksum=None, modifiedTime=f)
                                 for n, f in [("nuevo", fecha), ("igual", fecha),
                                              ("cambio", "2026-12-08T00:00:00Z"), ("error", fecha)]]
    grupos = cli.simular(engine, fuente)
    assert grupos == dict(nuevos=["nuevo"], modificados=["cambio"], reintentos=["error"], omitidos=["igual"])
    fuente.descargar.assert_not_called()


@pytest.mark.parametrize("resultado,codigo", [(ResultadoSync(ocupado=True), 0), (ResultadoSync(), 0),
                                              (ResultadoSync(estados=dict(cargado=0, ya_cargado=0, conflicto=0, error=1)), 1)])
def test_carga_local_entorno_resumen_y_salidas(tmp_path, monkeypatch, caplog, resultado, codigo):
    motor_lectura(monkeypatch)
    monkeypatch.setenv("TROZADO_CARPETA_LOCAL", str(tmp_path))
    monkeypatch.setenv("TROZADO_DATABASE_URL", "base-trozado")
    sync = MagicMock(return_value=resultado)
    monkeypatch.setattr(cli, "sincronizar", sync)
    with caplog.at_level(logging.INFO, logger=cli.LOG.name):
        assert cli.main([]) == codigo
    assert isinstance(sync.call_args.args[1], cli.FuenteCarpetaLocal)
    assert "Resumen:" in caplog.text and "duración:" in caplog.text
    assert "base-trozado" not in caplog.text


def test_falla_no_registra_credenciales(monkeypatch, caplog):
    monkeypatch.setattr(cli, "create_engine", MagicMock(side_effect=RuntimeError("URL y contraseña privadas")))
    assert cli.main(["--database-url", "URL-privada", "--carpeta-local", "prueba"]) == 1
    assert "privada" not in caplog.text


def test_registro_funciona_con_pythonw(tmp_path, monkeypatch):
    # Recuperar la función real, reemplazada por el fixture de aislamiento.
    import importlib.util
    spec = importlib.util.spec_from_file_location("cli_registro", cli.__file__)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(modulo.sys, "stdout", None)
    logger = logging.getLogger("prueba_sync_pythonw")
    monkeypatch.setattr(modulo, "LOG", logger)
    try:
        modulo.configurar_registro()
        logger.info("Sincronización terminada")
        assert len(logger.handlers) == 1
        handler = logger.handlers[0]
        assert handler.maxBytes == 1024 * 1024 and handler.backupCount == 3
        assert "Sincronización terminada" in (tmp_path / "IndicadoresTrozado" / "sync_drive.log").read_text(encoding="utf-8")
    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)


@pytest.mark.parametrize("dry_run", [False, True])
def test_reprocesar_se_propaga_a_ejecucion_y_simulacion(tmp_path, monkeypatch, dry_run):
    motor_lectura(monkeypatch)
    simular = MagicMock(return_value=dict(nuevos=[], modificados=[], reintentos=[], omitidos=[]))
    sincronizar = MagicMock(return_value=ResultadoSync())
    monkeypatch.setattr(cli, "simular", simular)
    monkeypatch.setattr(cli, "sincronizar", sincronizar)
    args = ["--database-url", "prueba", "--carpeta-local", str(tmp_path), "--reprocesar", " Conflicto, error,conflicto "]
    assert cli.main(args + (["--dry-run"] if dry_run else [])) == 0
    elegido, otro = (simular, sincronizar) if dry_run else (sincronizar, simular)
    assert elegido.call_args.kwargs["reprocesar"] == {"conflicto", "error"}
    otro.assert_not_called()


def test_simular_reprocesar_conflictos_solo_cuenta(monkeypatch):
    fecha = datetime(2026, 12, 7, tzinfo=timezone.utc)
    anteriores = [dict(drive_file_id=n, modified_time=fecha, md5=None, estado=e)
                  for n, e in [("conflicto", "conflicto"), ("error", "error"), ("cargado", "cargado")]]
    engine, _ = motor_lectura(monkeypatch, archivos=anteriores)
    fuente = MagicMock(omitidos=0)
    fuente.listar.return_value = [dict(id=r["drive_file_id"], name=r["drive_file_id"],
                                     modifiedTime=fecha, md5Checksum=None) for r in anteriores]
    assert cli.simular(engine, fuente)["omitidos"] == ["conflicto", "cargado"]
    grupos = cli.simular(engine, fuente, reprocesar={"conflicto", "error"})
    assert grupos == dict(nuevos=[], modificados=[], reintentos=["conflicto", "error"], omitidos=["cargado"])
    fuente.descargar.assert_not_called()
    engine.begin.assert_not_called()


@pytest.mark.parametrize("estados", ["", "error,", "desconocido", "error,desconocido"])
def test_reprocesar_rechaza_estados_invalidos(estados):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--reprocesar", estados])
    assert exc.value.code == 2
    cli.create_engine.assert_not_called()
