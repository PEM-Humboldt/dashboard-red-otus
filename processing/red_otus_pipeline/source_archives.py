"""Catálogo y preparación segura de descargas ZIP de Wildlife Insights."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo


MAX_ARCHIVE_ENTRIES = 20_000
MAX_UNCOMPRESSED_BYTES = 30 * 1024**3
MAX_SINGLE_FILE_BYTES = 10 * 1024**3
MAX_COMPRESSION_RATIO = 1_000
LOCAL_TIMEZONE = ZoneInfo("America/Bogota")
MONTH_LABELS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class ArchiveEntry:
    """Metadatos livianos de un ZIP disponible en el catálogo local."""

    path: Path
    size_bytes: int
    modified_at: datetime


@dataclass(frozen=True)
class PreparedArchive:
    """Resultado verificable de preparar un ZIP para el pipeline."""

    source_path: Path
    extraction_path: Path
    sha256: str
    size_bytes: int
    csv_file_count: int


def _prepared_folder_suffix(original_parent: PurePosixPath, source: Path) -> str:
    """Obtiene un nombre corto y estable para el conjunto extraído."""

    parts = original_parent.name.split("_") if original_parent.name not in {"", "."} else []
    start = next(
        (index for index, part in enumerate(parts) if part.casefold().startswith("initiative-")),
        None,
    )
    value = "_".join(parts[start:]) if start is not None else source.stem
    safe = "".join(
        character if character.isalnum() or character in {"-", "_"} else "_"
        for character in value
    )
    while "__" in safe:
        safe = safe.replace("__", "_")
    return safe.strip("._-")[:100] or "initiative-data"


def _prepared_timestamp(value: datetime) -> str:
    local = value.astimezone(LOCAL_TIMEZONE)
    month = MONTH_LABELS[local.month - 1]
    return f"{local:%Y}_{month}_{local:%d_%H%M%S}"


def _file_manifest(root: Path) -> dict[str, dict[str, object]]:
    return {
        path.name: {"bytes": path.stat().st_size, "sha256": _sha256(path)}
        for path in sorted(root.glob("*.csv"), key=lambda item: item.name.casefold())
    }


def _prepared_is_intact(destination: Path, digest: str) -> tuple[bool, int]:
    marker = destination / ".source.json"
    if not marker.is_file():
        return False, 0
    try:
        metadata = json.loads(marker.read_text(encoding="utf-8"))
        files = metadata.get("files")
        if metadata.get("sha256") != digest or not isinstance(files, dict) or not files:
            return False, 0
        for name, expected in files.items():
            path = destination / str(name)
            if (
                not path.is_file()
                or path.stat().st_size != int(expected["bytes"])
                or _sha256(path) != str(expected["sha256"])
            ):
                return False, 0
        if not (destination / "projects.csv").is_file() or not (destination / "deployments.csv").is_file():
            return False, 0
        if not any(destination.glob("images_*.csv")):
            return False, 0
        return True, len(files)
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return False, 0


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def list_source_archives(catalog_path: Path) -> tuple[ArchiveEntry, ...]:
    """Lista los ZIP del catálogo sin abrirlos ni modificar su contenido."""

    if not catalog_path.is_dir():
        return ()
    entries = []
    for path in catalog_path.iterdir():
        if path.is_file() and path.suffix.casefold() == ".zip":
            metadata = path.stat()
            entries.append(
                ArchiveEntry(
                    path=path.resolve(),
                    size_bytes=metadata.st_size,
                    modified_at=datetime.fromtimestamp(metadata.st_mtime),
                )
            )
    return tuple(sorted(entries, key=lambda item: (item.path.name.casefold(), item.path.name)))


def _safe_member_path(info: zipfile.ZipInfo) -> PurePosixPath:
    raw_name = info.filename.replace("\\", "/")
    member = PurePosixPath(raw_name)
    if not raw_name or raw_name.startswith(("/", "\\")) or member.is_absolute():
        raise ValueError(f"El ZIP contiene una ruta absoluta no permitida: {info.filename}")
    if any(part in {"", ".", ".."} for part in member.parts):
        raise ValueError(f"El ZIP contiene una ruta insegura: {info.filename}")
    if member.parts and ":" in member.parts[0]:
        raise ValueError(f"El ZIP contiene una ruta de unidad no permitida: {info.filename}")
    mode = (info.external_attr >> 16) & 0xFFFF
    if mode and stat.S_ISLNK(mode):
        raise ValueError(f"El ZIP contiene un enlace simbólico no permitido: {info.filename}")
    return member


def _select_csv_directory(
    members: list[tuple[zipfile.ZipInfo, PurePosixPath]],
) -> tuple[PurePosixPath, list[tuple[zipfile.ZipInfo, PurePosixPath]]]:
    csv_members = [(info, path) for info, path in members if path.suffix.casefold() == ".csv"]
    by_parent: dict[PurePosixPath, list[tuple[zipfile.ZipInfo, PurePosixPath]]] = {}
    for item in csv_members:
        by_parent.setdefault(item[1].parent, []).append(item)

    candidates = []
    for parent, items in by_parent.items():
        names = [path.name.casefold() for _, path in items]
        if (
            names.count("projects.csv") == 1
            and names.count("deployments.csv") == 1
            and any(name.startswith("images_") and name.endswith(".csv") for name in names)
        ):
            candidates.append((parent, items))
    if not candidates:
        raise ValueError(
            "El ZIP no contiene, en una misma carpeta, projects.csv, deployments.csv "
            "y al menos un archivo images_*.csv."
        )
    if len(candidates) > 1:
        locations = ", ".join(str(parent) for parent, _ in candidates)
        raise ValueError(f"El ZIP contiene más de un conjunto de datos válido: {locations}")

    parent, items = candidates[0]
    names = [path.name.casefold() for _, path in items]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise ValueError("El ZIP contiene nombres CSV duplicados: " + ", ".join(duplicates))
    return parent, items


def _validated_members(
    archive: zipfile.ZipFile,
) -> tuple[PurePosixPath, list[tuple[zipfile.ZipInfo, PurePosixPath]]]:
    infos = archive.infolist()
    if not infos:
        raise ValueError("El archivo ZIP está vacío")
    if len(infos) > MAX_ARCHIVE_ENTRIES:
        raise ValueError(f"El ZIP supera el límite de {MAX_ARCHIVE_ENTRIES:,} elementos")

    total = 0
    members: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
    seen: set[str] = set()
    for info in infos:
        if info.is_dir():
            continue
        if info.flag_bits & 0x1:
            raise ValueError(f"El ZIP contiene un archivo cifrado no compatible: {info.filename}")
        member = _safe_member_path(info)
        normalized = member.as_posix().casefold()
        if normalized in seen:
            raise ValueError(f"El ZIP contiene una ruta duplicada: {info.filename}")
        seen.add(normalized)
        if info.file_size > MAX_SINGLE_FILE_BYTES:
            raise ValueError(f"El archivo {info.filename} supera el tamaño máximo permitido")
        total += info.file_size
        if total > MAX_UNCOMPRESSED_BYTES:
            raise ValueError("El contenido descomprimido del ZIP supera el límite de seguridad")
        if info.compress_size and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO:
            raise ValueError(f"La tasa de compresión de {info.filename} excede el límite de seguridad")
        members.append((info, member))

    damaged = archive.testzip()
    if damaged is not None:
        raise ValueError(f"El ZIP está dañado; falló la verificación de {damaged}")
    return _select_csv_directory(members)


def prepare_source_archive(source_path: Path, initiatives_root: Path) -> PreparedArchive:
    """Valida el ZIP y conserva sus CSV y su manifiesto de origen.

    La GUI usa `1_input/initiatives` como destino. Reutiliza una extracción
    cuando coincide el SHA-256 del ZIP y sus archivos preparados siguen íntegros.
    """

    source = source_path.expanduser().resolve()
    if not source.is_file() or source.suffix.casefold() != ".zip":
        raise ValueError(f"Seleccione un archivo ZIP válido: {source}")
    initiatives = initiatives_root.expanduser().resolve()
    initiatives.mkdir(parents=True, exist_ok=True)
    digest = _sha256(source)
    for candidate in initiatives.iterdir():
        if not candidate.is_dir() or candidate.name.startswith("."):
            continue
        intact, csv_count = _prepared_is_intact(candidate, digest)
        if intact:
            return PreparedArchive(source, candidate.resolve(), digest, source.stat().st_size, csv_count)

    temporary = initiatives / f".extracting-{uuid.uuid4().hex}"
    temporary.mkdir(parents=False, exist_ok=False)
    try:
        try:
            with zipfile.ZipFile(source) as archive:
                original_parent, csv_members = _validated_members(archive)
                for info, member in csv_members:
                    normalized_name = member.name.casefold()
                    target_name = (
                        normalized_name
                        if normalized_name in {"projects.csv", "deployments.csv", "cameras.csv", "sequences.csv"}
                        or normalized_name.startswith("images_")
                        else member.name
                    )
                    target = temporary / target_name
                    with archive.open(info) as input_stream, target.open("wb") as output_stream:
                        shutil.copyfileobj(input_stream, output_stream, length=1024 * 1024)
        except zipfile.BadZipFile as exc:
            raise ValueError(f"El archivo no es un ZIP válido o está dañado: {source.name}") from exc

        csv_count = len(tuple(temporary.glob("*.csv")))
        prepared_at = datetime.now(LOCAL_TIMEZONE)
        suffix = _prepared_folder_suffix(original_parent, source)
        folder_name = f"{_prepared_timestamp(prepared_at)}_{suffix}"
        destination = initiatives / folder_name
        if destination.exists():
            destination = initiatives / f"{folder_name}__{digest[:8]}"
        marker_data = {
            "source_file": source.name,
            "source_relative_path": source.name,
            "source_bytes": source.stat().st_size,
            "sha256": digest,
            "csv_file_count": csv_count,
            "original_folder": original_parent.as_posix(),
            "prepared_at": prepared_at.isoformat(),
            "prepared_folder": destination.name,
            "files": _file_manifest(temporary),
        }
        (temporary / ".source.json").write_text(
            json.dumps(marker_data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(temporary, destination)
        return PreparedArchive(source, destination, digest, source.stat().st_size, csv_count)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def import_source_archive(source_path: Path, catalog_path: Path) -> Path:
    """Copia un ZIP externo al catálogo mediante una escritura transaccional."""

    source = source_path.expanduser().resolve()
    if not source.is_file() or source.suffix.casefold() != ".zip":
        raise ValueError("Seleccione un archivo con extensión .zip")
    catalog = catalog_path.expanduser().resolve()
    catalog.mkdir(parents=True, exist_ok=True)
    target = catalog / source.name
    source_hash = _sha256(source)
    if target.exists():
        if target.is_file() and _sha256(target) == source_hash:
            return target.resolve()
        raise ValueError(
            f"Ya existe {source.name} en el catálogo con un contenido diferente. "
            "Cambie el nombre del archivo antes de importarlo."
        )
    temporary = catalog / f".{source.name}.incoming-{uuid.uuid4().hex}"
    try:
        shutil.copy2(source, temporary)
        if _sha256(temporary) != source_hash:
            raise ValueError("La copia del ZIP no superó la verificación SHA-256")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target.resolve()
