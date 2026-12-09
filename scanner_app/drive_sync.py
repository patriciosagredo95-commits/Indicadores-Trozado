"""Drive de solo lectura y el mismo pipeline de carga que la antigua página manual.

El lock ocupa una conexión dedicada con una transacción abierta: Neon/PgBouncer
mantiene el backend durante toda la sincronización, aunque cada archivo se
confirme o revierta en otra conexión. Nunca liberar el lock entre archivos.
"""

import hashlib
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from io import BytesIO

from sqlalchemy import text

from scanner_app.ingest import validator
from scanner_app.ingest.loader import ingest_run
from scanner_app.parsing.filename import parse_filename
from scanner_app.parsing.run_file import parse_run_file
from scanner_app.repository import drive_repo

DEFAULT_FOLDER_ID = "11bpT2cnen50C1BMORTKMiiUoecSO-bWn"
FOLDER_MIME = "application/vnd.google-apps.folder"
LOCK_ID = 714203681
SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]


def crear_servicio(credenciales):
    from google.oauth2.service_account import Credentials
    from googleapiclient.discovery import build

    creds = Credentials.from_service_account_info(dict(credenciales), scopes=SCOPES)
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def clasificar_archivo(item):
    """Devuelve carpeta, run o ignorar. No interpreta el formato del RUN."""
    nombre = item.get("name", "")
    if item.get("trashed"):
        return "ignorar"
    if item.get("mimeType") == FOLDER_MIME:
        return "ignorar" if nombre.casefold() == "defectos" else "carpeta"
    if nombre.startswith("RUN_") and nombre.lower().endswith(".xlsx") and "-defects" not in nombre.casefold():
        return "run"
    return "ignorar"


def listar_runs(service, folder_id):
    raiz = service.files().get(fileId=folder_id, fields="id,name,mimeType,driveId", supportsAllDrives=True).execute()
    if raiz.get("mimeType") != FOLDER_MIME:
        raise ValueError("La carpeta de Trozado configurada no es una carpeta de Drive.")
    pendientes = [(folder_id, raiz["name"])]
    vistos = set()
    encontrados = []
    while pendientes:
        parent, ruta = pendientes.pop()
        if parent in vistos or ruta.split("/")[-1].casefold() == "defectos":
            continue
        vistos.add(parent)
        token = None
        while True:
            params = dict(
                q=f"'{parent.replace(chr(39), chr(92) + chr(39))}' in parents and trashed = false",
                fields="nextPageToken,incompleteSearch,files(id,name,mimeType,modifiedTime,md5Checksum)",
                pageSize=1000, pageToken=token, supportsAllDrives=True, includeItemsFromAllDrives=True,
            )
            if raiz.get("driveId"):
                params.update(corpora="drive", driveId=raiz["driveId"])
            pagina = service.files().list(**params).execute()
            if pagina.get("incompleteSearch"):
                raise RuntimeError("Drive devolvió una búsqueda incompleta. Intente sincronizar nuevamente.")
            for item in pagina.get("files", []):
                tipo = clasificar_archivo(item)
                if tipo == "carpeta":
                    pendientes.append((item["id"], f"{ruta}/{item['name']}"))
                elif tipo == "run":
                    encontrados.append({**item, "ruta_carpeta": ruta})
            token = pagina.get("nextPageToken")
            if not token:
                break
    return sorted(encontrados, key=lambda f: (f["ruta_carpeta"], f["name"], f["id"]))


def descargar(service, item):
    from googleapiclient.http import MediaIoBaseDownload

    archivo = BytesIO()
    archivo.name = item["name"]
    # get_media no admite includeItemsFromAllDrives (solo files.list).
    request = service.files().get_media(fileId=item["id"], supportsAllDrives=True)
    downloader = MediaIoBaseDownload(archivo, request)
    listo = False
    while not listo:
        _, listo = downloader.next_chunk(num_retries=3)
    if item.get("md5Checksum") and hashlib.md5(archivo.getvalue()).hexdigest() != item["md5Checksum"]:
        raise ValueError("El archivo cambió durante la descarga. Se revisará en la próxima sincronización.")
    archivo.seek(0)
    return archivo


def _fecha(valor):
    if isinstance(valor, datetime):
        return valor.astimezone(timezone.utc)
    return datetime.fromisoformat(valor.replace("Z", "+00:00")).astimezone(timezone.utc)


def cambio(item, anterior):
    return anterior is None or (
        _fecha(item["modifiedTime"]) != _fecha(anterior["modified_time"])
        or item.get("md5Checksum") != anterior["md5"]
    )


@contextmanager
def bloqueo(engine):
    with engine.connect() as conn:
        adquirido = bool(conn.execute(text("SELECT pg_try_advisory_lock(:id)"), {"id": LOCK_ID}).scalar())
        try:
            if adquirido:
                # Transferir al ámbito de la transacción antes de devolver el
                # lock de sesión. Una caída también lo libera con PgBouncer.
                conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": LOCK_ID})
                conn.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": LOCK_ID})
            yield adquirido
        finally:
            conn.rollback()


@dataclass
class ResultadoSync:
    estados: dict = field(default_factory=lambda: dict(cargado=0, ya_cargado=0, conflicto=0, error=0))
    omitidos: int = 0
    ocupado: bool = False
    reciente: bool = False


def procesar_archivo(engine, service, item, forzar=False, run_esperado=None):
    registro = dict(
        drive_file_id=item["id"], nombre=item["name"], ruta_carpeta=item["ruta_carpeta"],
        modified_time=_fecha(item["modifiedTime"]), md5=item.get("md5Checksum"),
        estado="error", run_numero=None, detalle=None,
    )
    try:
        nombre = parse_filename(item["name"])
        with descargar(service, item) as archivo:
            parseado = parse_run_file(archivo)
        numero = parseado.metadata.run_numero_interno
        registro["run_numero"] = numero
        if forzar and numero != run_esperado:
            raise ValueError("El número de RUN cambió. Vuelva a revisar el conflicto antes de reemplazar.")
        # Una transacción incluye los productos, el RUN y su estado de Drive.
        with engine.begin() as conn:
            existente = conn.execute(text("SELECT nombre_archivo FROM runs WHERE run_numero = :n"), {"n": numero}).scalar()
            if existente is not None and not forzar:
                registro["estado"] = "ya_cargado" if existente == item["name"] else "conflicto"
                registro["detalle"] = None if existente == item["name"] else f"RUN_{numero} ya existe como {existente}."
            else:
                validacion = validator.validar_run(conn, nombre, parseado, permitir_duplicado=forzar)
                if validacion.errores:
                    raise ValueError(" ".join(validacion.errores))
                ingest_run(conn, nombre, parseado, forzar_recarga=forzar)
                registro.update(estado="cargado", detalle=" ".join(validacion.advertencias) or None)
            drive_repo.guardar(conn, registro)
    except Exception as exc:
        # engine.begin ya revirtió cualquier escritura parcial del archivo.
        registro.update(estado="error", detalle=f"{type(exc).__name__}: {exc}"[:2500])
        with engine.begin() as conn:
            drive_repo.guardar(conn, registro)
    return registro["estado"]


def sincronizar(engine, service, folder_id=DEFAULT_FOLDER_ID, *, automatico=False, progreso=None, reemplazo=None):
    """reemplazo es la fila de conflicto que la persona confirmó en pantalla."""
    resultado = ResultadoSync()
    with bloqueo(engine) as adquirido:
        if not adquirido:
            resultado.ocupado = True
            return resultado
        with engine.begin() as conn:
            drive_repo.crear_esquema(conn)
            ultimo = drive_repo.estado(conn)
            if automatico and ultimo and ultimo["iniciado_en"] > datetime.now(timezone.utc) - timedelta(minutes=10):
                resultado.reciente = True
                return resultado
            anteriores = {r["drive_file_id"]: r for r in drive_repo.archivos(conn)}
            if reemplazo is None:
                drive_repo.iniciar(conn)
        try:
            candidatos = listar_runs(service, folder_id)
            if reemplazo is not None:
                vigente = anteriores.get(reemplazo["drive_file_id"])
                candidatos = [f for f in candidatos if f["id"] == reemplazo["drive_file_id"]]
                if not vigente or vigente["estado"] != "conflicto" or not candidatos:
                    raise ValueError("El conflicto ya no está disponible. Actualice la página Cargas.")
                if cambio(candidatos[0], reemplazo) or vigente["procesado_en"] != reemplazo["procesado_en"]:
                    raise ValueError("El archivo cambió desde la confirmación. Sincronice y revise el conflicto nuevamente.")
            # Los errores se reintentan siempre: pueden ser pasajeros (red, cuota de
            # Drive, archivo a medio subir) y sin esto quedarían fuera para siempre.
            nuevos = [
                f for f in candidatos
                if reemplazo is not None
                or cambio(f, anteriores.get(f["id"]))
                or anteriores[f["id"]].get("estado") == "error"
            ]
            resultado.omitidos = len(candidatos) - len(nuevos)
            for i, item in enumerate(nuevos):
                if progreso:
                    progreso(i, len(nuevos), item["name"])
                estado = procesar_archivo(
                    engine, service, item, forzar=reemplazo is not None,
                    run_esperado=reemplazo["run_numero"] if reemplazo else None,
                )
                resultado.estados[estado] += 1
            if progreso:
                progreso(len(nuevos), len(nuevos), "Sincronización terminada")
        except Exception:
            if reemplazo is None:
                with engine.begin() as conn:
                    drive_repo.finalizar(conn, resultado.estados["cargado"], "No se pudo completar la revisión de Drive. Revise la conexión y los permisos de la cuenta de servicio.")
            raise
        if reemplazo is None:
            with engine.begin() as conn:
                drive_repo.finalizar(conn, resultado.estados["cargado"])
    return resultado
