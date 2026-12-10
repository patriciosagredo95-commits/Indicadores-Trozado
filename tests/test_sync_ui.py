"""Selección de fuente sin secretos reales ni construcción de clientes de red."""

from unittest.mock import MagicMock

import pytest

from scanner_app import drive_sync, sync_ui


@pytest.mark.parametrize("detalle,esperado", [
    (None, "Sin detalle registrado."),
    ("", "Sin detalle registrado."),
    ("  ", "Sin detalle registrado."),
    ("BadZipFile: File is not a zip file", "El archivo está dañado o no es un Excel válido (.xlsx)."),
    ("zipfile.BadZipFile: Bad magic number", "El archivo está dañado o no es un Excel válido (.xlsx)."),
    ("openpyxl.utils.exceptions.InvalidFileException: unsupported format", "El archivo está dañado o no es un Excel válido (.xlsx)."),
    ("PermissionError: Permission denied", "No se pudo abrir el archivo: está en uso o sin permisos."),
    ("FileNotFoundError: No such file or directory", "El archivo ya no está en la carpeta."),
    ("ValueError: Faltan columnas: Estado, Nombre.", "Faltan columnas: Estado, Nombre."),
    ("ValueError: La tabla 'Productos' no tiene todas las columnas necesarias. Faltan: ['Volumen Nominal [ m³ ]', "
     "'Estado']. Encontradas: ['color', 'nombre']. Es probable que el scanner haya exportado el archivo con otra "
     "configuración de columnas.", "Faltan columnas en la tabla 'Productos': Volumen Nominal [ m³ ], Estado."),
    ("ValueError: ", "Sin detalle registrado."),
    ("UnknownLibraryError: An unexpected error occurred", "No se pudo leer el archivo."),
    ("OSError: Invalid argument", "No se pudo leer el archivo."),
    ("KeyError: 'sheet'", "No se pudo leer el archivo."),
    ("IndexError: list index out of range", "No se pudo leer el archivo."),
    ("TypeError: unsupported operand", "No se pudo leer el archivo."),
    ("UnicodeDecodeError: invalid start byte", "No se pudo leer el archivo."),
    ("AttributeError: object has no attribute", "No se pudo leer el archivo."),
    ("RUN_401 ya existe como RUN_401.xlsx.", "RUN_401 ya existe como RUN_401.xlsx."),
    ("RUN_401 ya existe como copia: RUN_401.xlsx.", "RUN_401 ya existe como copia: RUN_401.xlsx."),
    ("No se pudo completar la sincronización.", "No se pudo completar la sincronización."),
])
def test_describir_problema(detalle, esperado):
    assert sync_ui.describir_problema(detalle) == esperado


def test_aviso_de_reemplazo_apunta_a_datos_y_cargas(monkeypatch):
    monkeypatch.setattr(sync_ui, "configuracion_drive", lambda: MagicMock())
    monkeypatch.setattr(sync_ui, "motor", MagicMock())
    monkeypatch.setattr(sync_ui.st, "progress", MagicMock())
    warning = MagicMock()
    monkeypatch.setattr(sync_ui.st, "warning", warning)
    monkeypatch.setattr(sync_ui, "sincronizar", MagicMock(side_effect=ValueError(
        "El conflicto ya no está disponible. Actualice la página Cargas.")))
    sync_ui.ejecutar_sync()
    warning.assert_called_once_with("El conflicto ya no está disponible. Actualice la página Datos y cargas.")


@pytest.mark.parametrize("api", [False, True])
def test_configuracion_prefiere_carpeta_local(tmp_path, monkeypatch, api):
    secretos = {"drive": {"carpeta_local": str(tmp_path)}}
    if api:
        secretos["gcp_service_account"] = dict(private_key="prueba", client_email="prueba")
    monkeypatch.setattr(sync_ui.st, "secrets", secretos)
    construir = MagicMock(side_effect=AssertionError("No debe crear un cliente de red"))
    monkeypatch.setattr(drive_sync, "crear_servicio", construir)
    assert isinstance(sync_ui.configuracion_drive(), drive_sync.FuenteCarpetaLocal)
    construir.assert_not_called()


@pytest.mark.parametrize("api", [False, True])
def test_configuracion_carpeta_inaccesible_y_alternativa(tmp_path, monkeypatch, api):
    secretos = {"drive": {"carpeta_local": str(tmp_path / "ausente"), "folder_id": "raiz"}}
    if api:
        secretos["gcp_service_account"] = dict(private_key="prueba", client_email="prueba")
    monkeypatch.setattr(sync_ui.st, "secrets", secretos)
    fuente = sync_ui.configuracion_drive()
    if api:
        assert isinstance(fuente, drive_sync.FuenteDriveAPI)
        assert fuente.folder_id == "raiz" and fuente.service is None
    else:
        assert fuente is None


def test_cloud_sin_fuente(monkeypatch):
    monkeypatch.setattr(sync_ui.st, "secrets", {})
    assert sync_ui.configuracion_drive() is None
