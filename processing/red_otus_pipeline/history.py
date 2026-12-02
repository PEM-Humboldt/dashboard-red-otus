"""Conserva publicaciones aprobadas como ejecuciones históricas autocontenidas."""

from __future__ import annotations

import json
import os
import shutil
import unicodedata
import uuid
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from .validation import validate_release


ActivationProgress = Callable[[float, str], None]
MONTH_LABELS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class HistoricalExecution:
    """Entrada válida del catálogo de resultados históricos."""

    path: Path
    execution_id: str
    display_name: str
    created_at_local: str
    source_archive: str
    project_count: int
    size_bytes: int
    active: bool
    metadata: dict


@dataclass(frozen=True)
class HistoricalCatalog:
    """Catálogo legible y advertencias de carpetas que no pudieron cargarse."""

    executions: tuple[HistoricalExecution, ...]
    warnings: tuple[str, ...]


def _replace_with_retries(source: Path, target: Path, attempts: int = 8) -> None:
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(min(2.0, 0.25 * (2**attempt)))


def _remove_tree(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def _active_run_id(active_data_path: Path) -> str | None:
    manifest = active_data_path / "manifest.json"
    if not manifest.is_file():
        return None
    try:
        return str(json.loads(manifest.read_text(encoding="utf-8")).get("run_id") or "") or None
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def _directory_size(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def load_historical_catalog(history_root: Path, active_data_path: Path) -> HistoricalCatalog:
    """Lee metadatos sin cargar los Parquet ni modificar el histórico."""

    root = history_root.expanduser().resolve()
    active_run_id = _active_run_id(active_data_path.expanduser().resolve())
    if not root.is_dir():
        return HistoricalCatalog((), ())
    entries: list[HistoricalExecution] = []
    warnings: list[str] = []
    for candidate in root.iterdir():
        if not candidate.is_dir() or candidate.name.startswith("."):
            continue
        metadata_path = candidate / "execution.json"
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            execution_id = str(metadata["execution_id"])
            display_name = str(metadata["display_name"]).strip()
            created_at_local = str(metadata["created_at_local"])
            source = metadata.get("source_archive") or {}
            project_count = int((metadata.get("results") or {}).get("project_outcome", {}).get("published", 0))
            if not display_name or not (candidate / "data" / "manifest.json").is_file():
                raise ValueError("metadatos o datos incompletos")
            entries.append(
                HistoricalExecution(
                    path=candidate.resolve(),
                    execution_id=execution_id,
                    display_name=display_name,
                    created_at_local=created_at_local,
                    source_archive=str(source.get("file") or "No registrado"),
                    project_count=project_count,
                    size_bytes=_directory_size(candidate),
                    active=execution_id == active_run_id,
                    metadata=metadata,
                )
            )
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            warnings.append(f"{candidate.name}: {exc}")
    entries.sort(key=lambda item: (item.created_at_local, item.display_name.casefold()), reverse=True)
    return HistoricalCatalog(tuple(entries), tuple(warnings))


def rename_historical_execution(execution_path: Path, display_name: str) -> dict:
    """Actualiza únicamente la etiqueta visible, sin renombrar la carpeta física."""

    name = display_name.strip()
    if not name or len(name) > 100 or any(ord(character) < 32 for character in name):
        raise ValueError("El nombre descriptivo debe contener entre 1 y 100 caracteres válidos")
    execution = execution_path.expanduser().resolve()
    metadata_path = execution / "execution.json"
    if not execution.is_dir() or not metadata_path.is_file():
        raise ValueError("La ejecución histórica no contiene execution.json")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["display_name"] = name
    metadata["label_updated_at"] = datetime.now(ZoneInfo(str(metadata.get("timezone") or "America/Bogota"))).isoformat()
    temporary = execution / f".execution.json.tmp-{uuid.uuid4().hex[:8]}"
    try:
        temporary.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, metadata_path)
    finally:
        temporary.unlink(missing_ok=True)
    return metadata


def delete_historical_execution(
    execution_path: Path,
    history_root: Path,
    active_data_path: Path,
) -> dict:
    """Elimina una ejecución inactiva y limita la operación al catálogo configurado."""

    root = history_root.expanduser().resolve()
    execution = execution_path.expanduser().resolve()
    if execution.parent != root or execution.name.startswith("."):
        raise ValueError("La ejecución seleccionada no pertenece directamente al histórico configurado")
    metadata_path = execution / "execution.json"
    if not execution.is_dir() or not metadata_path.is_file():
        raise ValueError("La ejecución histórica no es válida")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    execution_id = str(metadata.get("execution_id") or "")
    if execution_id and execution_id == _active_run_id(active_data_path.expanduser().resolve()):
        raise ValueError("No se puede eliminar la ejecución activa del dashboard")
    deleting = root / f".deleting-{execution.name}-{uuid.uuid4().hex[:8]}"
    os.replace(execution, deleting)
    try:
        shutil.rmtree(deleting)
    except Exception:
        if deleting.exists() and not execution.exists():
            os.replace(deleting, execution)
        raise
    return metadata


def activate_historical_execution(
    execution_path: Path,
    active_data_path: Path,
    active_reports_path: Path,
    progress: ActivationProgress | None = None,
) -> dict:
    """Valida y activa una ejecución histórica con reversión ante fallos."""

    emit = progress or (lambda _value, _message: None)
    execution = execution_path.expanduser().resolve()
    source_data = execution / "data"
    source_reports = execution / "reports"
    metadata_path = execution / "execution.json"
    if not source_data.is_dir() or not source_reports.is_dir() or not metadata_path.is_file():
        raise ValueError("La ejecución histórica no contiene data, reports y execution.json")
    active_data = active_data_path.expanduser().resolve()
    active_reports = active_reports_path.expanduser().resolve()
    for target in (active_data, active_reports):
        if target == execution or target.is_relative_to(execution) or execution.is_relative_to(target):
            raise ValueError("Las rutas activas no pueden superponerse con el histórico")
    if active_data == active_reports or active_data.is_relative_to(active_reports) or active_reports.is_relative_to(active_data):
        raise ValueError("Los datos y los reportes activos deben usar carpetas independientes")

    emit(0.08, "Validando la ejecución histórica seleccionada")
    source_validation = validate_release(source_data)
    if source_validation["status"] != "passed":
        raise ValueError(
            "La ejecución histórica no superó la validación: "
            + "; ".join(str(item) for item in source_validation["failures"])
        )
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    token = uuid.uuid4().hex[:10]
    data_staging = active_data.parent / f".{active_data.name}.activation-staging-{token}"
    reports_staging = active_reports.parent / f".{active_reports.name}.activation-staging-{token}"
    data_backup = active_data.parent / f".{active_data.name}.activation-backup-{token}"
    reports_backup = active_reports.parent / f".{active_reports.name}.activation-backup-{token}"
    active_data.parent.mkdir(parents=True, exist_ok=True)
    active_reports.parent.mkdir(parents=True, exist_ok=True)
    try:
        emit(0.25, "Copiando los datos y reportes de la ejecución")
        shutil.copytree(source_data, data_staging)
        shutil.copytree(source_reports, reports_staging)
        emit(0.60, "Verificando la copia antes de activarla")
        staged_validation = validate_release(data_staging)
        if staged_validation["status"] != "passed":
            raise ValueError(
                "La copia preparada no superó la validación: "
                + "; ".join(str(item) for item in staged_validation["failures"])
            )
        data_backed_up = False
        reports_backed_up = False
        data_activated = False
        reports_activated = False
        try:
            emit(0.80, "Activando la ejecución seleccionada")
            if active_data.exists():
                _replace_with_retries(active_data, data_backup)
                data_backed_up = True
            if active_reports.exists():
                _replace_with_retries(active_reports, reports_backup)
                reports_backed_up = True
            _replace_with_retries(data_staging, active_data)
            data_activated = True
            _replace_with_retries(reports_staging, active_reports)
            reports_activated = True
        except Exception:
            if data_activated:
                _remove_tree(active_data)
            if reports_activated:
                _remove_tree(active_reports)
            if data_backed_up and data_backup.exists():
                _replace_with_retries(data_backup, active_data)
            if reports_backed_up and reports_backup.exists():
                _replace_with_retries(reports_backup, active_reports)
            raise
        _remove_tree(data_backup)
        _remove_tree(reports_backup)
        emit(1.0, "Ejecución histórica activada correctamente")
        return {
            "status": "activated",
            "execution_id": metadata["execution_id"],
            "display_name": metadata["display_name"],
            "execution_path": str(execution),
            "active_data_path": str(active_data),
            "active_reports_path": str(active_reports),
            "validation": staged_validation,
        }
    finally:
        _remove_tree(data_staging)
        _remove_tree(reports_staging)


def execution_folder_label(value: str, max_length: int = 80) -> str:
    """Conserva un nombre humano y elimina caracteres incompatibles con rutas."""

    normalized = unicodedata.normalize("NFC", value.strip())
    forbidden = '<>:"/\\|?*'
    cleaned = "".join(
        " " if character in forbidden or ord(character) < 32 else character
        for character in normalized
    )
    cleaned = " ".join(cleaned.split()).strip(" .")
    return cleaned[:max_length].rstrip(" .") or "Ejecución"


def historical_folder_name(
    display_name: str,
    created_at_utc: str,
    timezone_name: str,
    source_sha256: str | None,
    run_id: str,
) -> tuple[str, str]:
    """Genera el nombre físico y la fecha local visible de la ejecución."""

    created = datetime.fromisoformat(created_at_utc)
    local = created.astimezone(ZoneInfo(timezone_name))
    month = MONTH_LABELS[local.month - 1]
    folder = f"{local:%Y}_{month}_{local:%d_%H%M%S}_{execution_folder_label(display_name)}"
    return folder, local.isoformat()


def archive_execution(
    data_path: Path,
    reports_path: Path,
    history_root: Path,
    display_name: str,
    manifest: dict,
    selected_projects: tuple[str, ...],
) -> tuple[Path, dict]:
    """Crea y valida una copia histórica mediante publicación atómica."""

    root = history_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    source_archive = manifest.get("source_archive") or {}
    folder_name, created_at_local = historical_folder_name(
        display_name,
        str(manifest["created_at_utc"]),
        str(manifest["timezone"]),
        source_archive.get("sha256"),
        str(manifest["run_id"]),
    )
    destination = root / folder_name
    if destination.exists():
        folder_name = f"{folder_name}__{str(manifest['run_id']).split('_')[-1]}"
        destination = root / folder_name
    staging = root / f".{folder_name}.staging-{uuid.uuid4().hex[:8]}"
    try:
        staging.mkdir(parents=False, exist_ok=False)
        shutil.copytree(data_path, staging / "data")
        shutil.copytree(reports_path, staging / "reports")
        validation = validate_release(staging / "data")
        if validation["status"] != "passed":
            raise ValueError(
                "La copia histórica no superó la validación: "
                + "; ".join(str(item) for item in validation["failures"])
            )
        metadata = {
            "schema_version": "1.0.0",
            "execution_id": manifest["run_id"],
            "display_name": display_name.strip(),
            "folder_name": folder_name,
            "created_at_utc": manifest["created_at_utc"],
            "created_at_local": created_at_local,
            "timezone": manifest["timezone"],
            "source_archive": manifest.get("source_archive"),
            "parameters": {
                "initiative_name": manifest["initiative_name"],
                "dashboard_title": manifest["dashboard_title"],
                "start_date": manifest["start_date"],
                "cutoff_date": manifest["cutoff_date"],
                "independence_minutes": manifest["independence_minutes"],
                "project_selection_mode": "custom" if selected_projects else "all",
                "selected_projects": list(selected_projects),
            },
            "results": {
                "raw_counts": manifest["raw_counts"],
                "silver_counts": manifest["silver_counts"],
                "gold_counts": manifest["gold_counts"],
                "project_outcome": manifest["project_outcome"],
                "quality_overview": manifest["quality_overview"],
            },
            "contents": {"data": "data", "reports": "reports"},
            "validation": {"status": validation["status"], "counts": validation["counts"]},
        }
        (staging / "execution.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(staging, destination)
        return destination, metadata
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
