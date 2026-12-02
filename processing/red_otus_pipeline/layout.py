"""Contrato de carpetas visibles y migración de la estructura operativa anterior."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _move_tree_contents(source: Path, target: Path, messages: list[str]) -> None:
    """Mueve contenidos sin sobrescribir archivos o carpetas diferentes."""

    if not source.is_dir():
        return
    target.mkdir(parents=True, exist_ok=True)
    for item in source.iterdir():
        if item.name == ".gitkeep":
            continue
        destination = target / item.name
        if not destination.exists():
            os.replace(item, destination)
            continue
        if item.is_file() and destination.is_file():
            if item.stat().st_size == destination.stat().st_size and _sha256(item) == _sha256(destination):
                item.unlink()
            else:
                messages.append(
                    f"No se migró {item}: ya existe un archivo diferente en {destination}."
                )
            continue
        if item.is_dir() and destination.is_dir():
            _move_tree_contents(item, destination, messages)
            try:
                item.rmdir()
            except OSError:
                pass
            continue
        messages.append(
            f"No se migró {item}: la ruta de destino tiene un tipo diferente."
        )


def migrate_legacy_layout(root_path: Path) -> tuple[str, ...]:
    """Traslada datos locales ignorados por Git al contrato operativo de la raíz."""

    root = root_path.expanduser().resolve()
    messages: list[str] = []
    mappings = (
        (root / "input", root / "1_input"),
        (root / "processing" / "input" / "raw", root / "1_input"),
        (
            root / "processing" / "input" / "favorites_originals",
            root / "1_input" / "favorites_originals",
        ),
        (
            root / "processing" / "input" / "spatial",
            root / "1_input" / "spatial",
        ),
        (root / "output", root / "3_output"),
        (root / "processing" / "output", root / "3_output"),
        (root / "processing_reports", root / "processing" / ".state" / "active_reports"),
    )
    for source, target in mappings:
        _move_tree_contents(source, target, messages)

    # Los marcadores vacíos pertenecían al contrato anterior. Se retiran solo
    # después de migrar los contenidos conocidos, para que `processing/` no
    # conserve directorios de insumos y las instalaciones actualizadas adopten
    # la misma estructura que una descarga nueva del proyecto.
    legacy_input = root / "processing" / "input"
    for directory in (
        legacy_input / "raw",
        legacy_input / "favorites_originals",
        legacy_input / "spatial",
    ):
        marker = directory / ".gitkeep"
        if marker.is_file():
            marker.unlink()
        try:
            directory.rmdir()
        except OSError:
            pass
    try:
        legacy_input.rmdir()
    except OSError:
        pass
    return tuple(messages)
