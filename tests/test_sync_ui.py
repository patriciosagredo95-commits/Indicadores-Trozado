"""Selección de fuente sin secretos reales ni construcción de clientes de red."""

from unittest.mock import MagicMock

import pytest

from scanner_app import drive_sync, sync_ui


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
