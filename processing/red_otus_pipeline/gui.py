"""Interfaz PySide6 para configurar, ejecutar y revisar el procesamiento."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import traceback
import webbrowser
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QDate, QObject, QSettings, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QCloseEvent, QIcon, QTextOption
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QCompleter, QDateEdit, QDialog, QDialogButtonBox,
    QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QScrollArea, QTabBar, QTabWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from . import __version__
from .config import PipelineConfig
from .deployment import (
    Authentication,
    DeploymentCancelled,
    ServerProfile,
    SSHDeploymentClient,
    inspect_update_package,
    probe_server_fingerprint,
    write_audit_record,
)
from .engine import run_pipeline
from .gallery import GalleryCancelled, GalleryConfig, optimize_gallery, summarize_gallery_projects
from .history import (
    HistoricalCatalog,
    activate_historical_execution,
    delete_historical_execution,
    load_historical_catalog,
    rename_historical_execution,
)
from .input_inspection import InputInspection, inspect_input
from .layout import migrate_legacy_layout
from .packaging import (
    PackageCancelled,
    UpdatePackageConfig,
    create_update_package,
    inspect_update_sources,
    publication_data_context,
)
from .source_archives import (
    ArchiveEntry,
    PreparedArchive,
    import_source_archive as copy_source_archive,
    list_source_archives,
    prepare_source_archive,
)


APP_NAME = "Generador de datos para el Dashboard Red OTUS"
TIMEZONE = "America/Bogota"
INTERVALS = (
    ("Sin filtro temporal", 0, "Conserva todos los registros válidos."),
    ("30 minutos", 30, "Aplica una separación mínima de 30 minutos."),
    ("1 hora", 60, "Aplica una separación mínima de una hora."),
    ("24 horas", 1440, "Aplica una separación mínima de 24 horas."),
)
UUID_PATTERN = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}"
)


def _format_duration(seconds: float) -> str:
    total_seconds = max(0, round(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _format_integer(value: object) -> str:
    """Estándar colombiano: punto como separador de miles (12.361)."""
    try:
        return f"{int(float(value)):,}".replace(",", ".")
    except (TypeError, ValueError):
        return str(value)


def _format_percent(value: float) -> str:
    """Estándar del proyecto: dos decimales, coma decimal y espacio antes de %."""
    return _format_decimal(float(value), 2) + " %"


def _format_decimal(value: float, digits: int = 1) -> str:
    text = f"{value:,.{digits}f}"
    return text.replace(",", "_").replace(".", ",").replace("_", ".")


def _format_file_size(value: int | float) -> str:
    size = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            digits = 0 if unit == "B" else 1
            return f"{size:.{digits}f} {unit}".replace(".", ",")
        size /= 1024
    return f"{size:.1f} GB".replace(".", ",")


def _compact_archive_name(value: str) -> str:
    """Abrevia identificadores técnicos de Wildlife Insights solo para la vista."""

    name = Path(value).name
    compact = UUID_PATTERN.sub("<uuid>", name)
    initiative = re.search(r"(initiative-\d+_data)(?:\.zip)?$", compact, re.IGNORECASE)
    if name.casefold().startswith("production_") and initiative:
        return f"Wildlife Insights · <uuid> · {initiative.group(1)}.zip"
    return compact


def _publication_details(name: str, context: dict, cutoff: object = "") -> str:
    start = context.get("start_date")
    cutoff = context.get("cutoff_date") or cutoff
    period = f"Periodo: {start} a {cutoff}" if start and cutoff else f"Corte: {cutoff or 'no informado'}"
    projects = context.get("project_count")
    size = context.get("data_size_bytes")
    source = context.get("source_archive")
    details = [f"Conjunto: {name or 'no informado'}", period]
    if isinstance(projects, int):
        details.append(f"Proyectos publicados: {_format_integer(projects)}")
    if isinstance(size, int):
        details.append(f"Archivos Parquet de datos: {_format_file_size(size)}")
    details.append(f"Origen: {_compact_archive_name(source) if source else 'no registrado'}")
    if context.get("processed_at_utc"):
        details.append(f"Procesado: {_format_server_datetime(context['processed_at_utc'])}")
    return "\n".join(details)


def _publication_identity(name: str, context: dict, cutoff: object = "") -> str:
    source = context.get("source_archive")
    cutoff = context.get("cutoff_date") or cutoff
    origin = _compact_archive_name(source) if source else (f"corte {cutoff}" if cutoff else "")
    return " · ".join(part for part in (name, origin) if part) or "Conjunto no identificado"


def _format_server_datetime(value: object) -> str:
    """Presenta una fecha del servidor en formato local legible."""

    text = str(value or "").strip()
    if not text:
        return "no disponible"
    try:
        parsed = datetime.fromisoformat(text).astimezone()
        timezone = parsed.strftime("UTC%z")
        if len(timezone) == 8:
            timezone = f"{timezone[:6]}:{timezone[6:]}"
        return f"{parsed.strftime('%d/%m/%Y %H:%M:%S')} ({timezone})"
    except ValueError:
        return text


def _show_dialog(
    parent: QWidget,
    title: str,
    text: str,
    icon: QMessageBox.Icon = QMessageBox.Icon.Information,
    buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
    default: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
) -> QMessageBox.StandardButton:
    """Muestra un diálogo compacto con texto y botones en español."""

    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(icon)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    box.setStandardButtons(buttons)
    box.setDefaultButton(default)
    labels = {
        QMessageBox.StandardButton.Ok: "Aceptar",
        QMessageBox.StandardButton.Yes: "Sí",
        QMessageBox.StandardButton.No: "No",
        QMessageBox.StandardButton.Cancel: "Cancelar",
        QMessageBox.StandardButton.Close: "Cerrar",
    }
    for standard_button, label in labels.items():
        button = box.button(standard_button)
        if button is not None:
            button.setText(label)
    message_label = box.findChild(QLabel, "qt_msgbox_label")
    if message_label is not None:
        message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        message_label.setWordWrap(True)
        message_label.setMinimumWidth(340)
        message_label.setMaximumWidth(560)
    button_box = box.findChild(QDialogButtonBox)
    if button_box is not None:
        button_box.setCenterButtons(True)
    return QMessageBox.StandardButton(box.exec())


def _show_deployment_dialog(parent: QWidget, title: str, text: str, *, confirm: bool = False) -> bool:
    """Mantiene legibles los datos comparativos y los detalles técnicos largos."""

    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    message = QPlainTextEdit(dialog, readOnly=True)
    message.setPlainText(text)
    message.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    message.setAccessibleName(title)
    layout.addWidget(message)
    buttons = QDialogButtonBox(dialog)
    accept = buttons.addButton(
        "Confirmar" if confirm else "Aceptar", QDialogButtonBox.ButtonRole.AcceptRole
    )
    if confirm:
        cancel = buttons.addButton("Cancelar", QDialogButtonBox.ButtonRole.RejectRole)
        accept.setAutoDefault(False)
        cancel.setDefault(True)
        cancel.setFocus()
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.resize(650, min(520, max(240, 90 + 17 * len(text.splitlines()))))
    return dialog.exec() == QDialog.DialogCode.Accepted


class ScrollSafeDateEdit(QDateEdit):
    """Evita que la rueda del ratón cambie una fecha accidentalmente."""

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        event.ignore()


class ScrollSafeTabBar(QTabBar):
    """Evita que la rueda del ratón cambie la pestaña activa."""

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        event.ignore()


class ScrollSafeTabWidget(QTabWidget):
    """Contenedor de pestañas protegido contra cambios por desplazamiento."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setTabBar(ScrollSafeTabBar(self))


class ProcessingCancelled(Exception):
    """Indica que el usuario solicitó detener el procesamiento."""


def _project_root() -> Path:
    current = Path(__file__).resolve()
    working_directory = Path.cwd().resolve()
    candidates = (*current.parents, working_directory, *working_directory.parents)
    for candidate in candidates:
        if (candidate / "processing").is_dir() and (candidate / "dashboard").is_dir():
            return candidate
        if (candidate / ".git").exists() and (candidate / "processing").is_dir():
            return candidate
    return current.parents[2]


def _resources_dir() -> Path:
    return Path(__file__).resolve().parent / "resources"


class ProjectSelectionDialog(QDialog):
    """Permite buscar y seleccionar los proyectos que se incluirán en el procesamiento."""

    def __init__(self, projects, selected: set[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Seleccionar proyectos")
        self.resize(760, 520)
        layout = QVBoxLayout(self)
        intro = QLabel("Seleccione los proyectos que desea procesar. Puede buscar por identificador, nombre o corporación.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        controls = QHBoxLayout()
        self.search = QLineEdit(placeholderText="Buscar proyecto…")
        select_all = QPushButton("Seleccionar todos")
        clear_all = QPushButton("Limpiar selección")
        controls.addWidget(self.search, 1)
        controls.addWidget(select_all)
        controls.addWidget(clear_all)
        layout.addLayout(controls)
        self.table = QTableWidget(len(projects), 5)
        self.table.setHorizontalHeaderLabels(["Procesar", "ID", "Proyecto", "Temporadas", "Corporación estimada"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        for table_row, (_, row) in enumerate(projects.iterrows()):
            project_id = str(row["project_id"])
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            check.setCheckState(Qt.CheckState.Checked if project_id in selected else Qt.CheckState.Unchecked)
            check.setData(Qt.ItemDataRole.UserRole, project_id)
            self.table.setItem(table_row, 0, check)
            self.table.setItem(table_row, 1, QTableWidgetItem(project_id))
            self.table.setItem(table_row, 2, QTableWidgetItem(str(row["project_name"])))
            self.table.setItem(table_row, 3, QTableWidgetItem(str(row["events"])))
            self.table.setItem(table_row, 4, QTableWidgetItem(str(row["corporation"])))
        layout.addWidget(self.table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.search.textChanged.connect(self._filter)
        select_all.clicked.connect(lambda: self._set_visible(True))
        clear_all.clicked.connect(lambda: self._set_visible(False))

    def _filter(self, value: str) -> None:
        term = value.strip().casefold()
        for row in range(self.table.rowCount()):
            text = " ".join(self.table.item(row, column).text() for column in (1, 2, 4)).casefold()
            self.table.setRowHidden(row, bool(term and term not in text))

    def _set_visible(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for row in range(self.table.rowCount()):
            if not self.table.isRowHidden(row):
                self.table.item(row, 0).setCheckState(state)

    def selected_ids(self) -> set[str]:
        """Devuelve los identificadores marcados por el usuario."""
        return {
            str(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole))
            for row in range(self.table.rowCount())
            if self.table.item(row, 0).checkState() == Qt.CheckState.Checked
        }


class GallerySummaryDialog(QDialog):
    """Presenta el balance general y el resultado de cada carpeta de galería."""

    def __init__(
        self,
        result: dict,
        projects: list[dict] | None = None,
        parent: QWidget | None = None,
        known_names: dict[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        summary = result["summary"]
        published = bool(summary.get("published"))
        self.setWindowTitle("Galería preparada" if published else "Galería no publicada")
        self.setModal(True)
        self.resize(1180, 680)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(14)
        heading = QLabel(
            "Las copias optimizadas ya están disponibles en el dashboard."
            if published
            else "La galería anterior se conservó porque se encontraron archivos con error.",
            objectName="sectionTitle",
        )
        heading.setWordWrap(True)
        layout.addWidget(heading)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(7)
        values = (
            ("Imágenes encontradas", _format_integer(summary.get("found", 0))),
            ("Optimizadas", _format_integer(summary.get("processed", 0))),
            ("Sin cambios (ya optimizadas)", _format_integer(summary.get("skipped", 0))),
            ("Con error", _format_integer(summary.get("failed", 0))),
            ("Peso de los originales", _format_file_size(summary.get("original_bytes", 0))),
            ("Peso de las copias", _format_file_size(summary.get("optimized_bytes", 0))),
            ("Reducción", _format_percent(summary.get("saved_percent", 0))),
        )
        for row, (label, value) in enumerate(values):
            grid.addWidget(QLabel(label, objectName="fieldLabel"), row, 0)
            grid.addWidget(QLabel(value), row, 1)
        layout.addLayout(grid)
        detail = QLabel(
            "La tabla distingue las fotografías disponibles por proyecto. Si un archivo presenta un error, "
            "la columna Resultado de revisión muestra su nombre y la causa para facilitar su reemplazo o eliminación. "
            "El detalle por archivo también queda disponible en los reportes de la publicación activa.",
            objectName="hint",
        )
        detail.setWordWrap(True)
        layout.addWidget(detail)
        project_rows = summarize_gallery_projects(result, projects, known_names)
        self.dashboard_project_ids = {
            str(project.get("project_id", "")) for project in (projects or [])
        }
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Mostrar", objectName="fieldLabel"))
        self.project_filter = QComboBox()
        self.project_filter.addItems(
            [
                "Todos los proyectos",
                "Proyectos con imágenes",
                "Proyectos sin imágenes",
                "Otros contenidos de la galería",
            ]
        )
        filter_row.addWidget(self.project_filter)
        filter_row.addStretch(1)
        layout.addLayout(filter_row)
        self.table = QTableWidget(len(project_rows), 8)
        self.table.setHorizontalHeaderLabels(
            ["ID del proyecto", "Proyecto", "Corporación", "Disponibles", "Optimizadas", "Sin cambios", "Con error", "Resultado de revisión"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        for row, item in enumerate(project_rows):
            values = (
                item["project_id"], item["project_name"], item["corporation"],
                item["images"], item["optimized"], item["reused"], item["errors"], item["observations"],
            )
            for column, value in enumerate(values):
                text = _format_integer(value) if column in (3, 4, 5, 6) else str(value)
                cell = QTableWidgetItem(text)
                if column in (3, 4, 5, 6):
                    cell.setData(Qt.ItemDataRole.UserRole, int(value))
                if column in (1, 7):
                    cell.setToolTip(text)
                self.table.setItem(row, column, cell)
        for column in (1, 2, 7):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 120), (3, 95), (4, 95), (5, 95), (6, 85)):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(column, width)
        self.project_filter.currentIndexChanged.connect(self._filter_projects)
        layout.addWidget(self.table, 1)
        self._filter_projects(0)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

    @Slot(int)
    def _filter_projects(self, index: int) -> None:
        """Filtra el resumen entre proyectos con y sin fotografías disponibles."""
        for row in range(self.table.rowCount()):
            project_id = self.table.item(row, 0).text()
            image_count = int(self.table.item(row, 3).data(Qt.ItemDataRole.UserRole) or 0)
            is_dashboard_project = project_id in self.dashboard_project_ids
            if index == 0:
                hidden = not is_dashboard_project
            elif index == 1:
                hidden = not is_dashboard_project or image_count == 0
            elif index == 2:
                hidden = not is_dashboard_project or image_count > 0
            else:
                hidden = is_dashboard_project
            self.table.setRowHidden(row, hidden)


class PipelineWorker(QObject):
    """Ejecuta el pipeline sin bloquear la interfaz."""

    progress = Signal(str, float, str)
    completed = Signal(dict)
    failed = Signal(str)
    cancelled = Signal()
    finished = Signal()

    def __init__(self, config: PipelineConfig) -> None:
        super().__init__()
        self.config = config
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        """Solicita la cancelación cooperativa de la ejecución."""
        self._cancel_event.set()

    def _progress(self, stage: str, value: float, message: str) -> None:
        if self._cancel_event.is_set():
            raise ProcessingCancelled()
        self.progress.emit(stage, value, message)

    @Slot()
    def run(self) -> None:
        """Ejecuta el pipeline y comunica su resultado mediante señales."""
        try:
            result = run_pipeline(self.config, self._progress)
            self.completed.emit(result)
        except ProcessingCancelled:
            self.cancelled.emit()
        except Exception:
            self.failed.emit(traceback.format_exc())
        finally:
            self.finished.emit()


class HistoryActivationWorker(QObject):
    """Activa una ejecución histórica sin bloquear la interfaz."""

    progress = Signal(float, str)
    completed = Signal(dict)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, execution_path: Path, data_path: Path, reports_path: Path) -> None:
        super().__init__()
        self.execution_path = execution_path
        self.data_path = data_path
        self.reports_path = reports_path

    @Slot()
    def run(self) -> None:
        try:
            result = activate_historical_execution(
                self.execution_path,
                self.data_path,
                self.reports_path,
                lambda value, message: self.progress.emit(value, message),
            )
            self.completed.emit(result)
        except Exception:
            self.failed.emit(traceback.format_exc())
        finally:
            self.finished.emit()


class GalleryWorker(QObject):
    """Ejecuta la optimización sin bloquear la interfaz."""

    progress = Signal(int, int, str)
    completed = Signal(dict)
    failed = Signal(str)
    cancelled = Signal()
    finished = Signal()

    def __init__(self, config: GalleryConfig) -> None:
        super().__init__()
        self.config = config
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        """Solicita la cancelación cooperativa de la galería."""
        self._cancel_event.set()

    def _progress(self, current: int, total: int, message: str) -> None:
        if self._cancel_event.is_set():
            raise GalleryCancelled()
        self.progress.emit(current, total, message)

    @Slot()
    def run(self) -> None:
        """Optimiza la galería y comunica su resultado mediante señales."""
        try:
            result = optimize_gallery(self.config, self._progress)
            self.completed.emit(result)
        except GalleryCancelled:
            self.cancelled.emit()
        except Exception:
            self.failed.emit(traceback.format_exc())
        finally:
            self.finished.emit()


class PackageWorker(QObject):
    """Crea el paquete de actualización sin bloquear la interfaz."""

    progress = Signal(int, int, str)
    completed = Signal(dict)
    failed = Signal(str)
    cancelled = Signal()
    finished = Signal()

    def __init__(self, config: UpdatePackageConfig) -> None:
        super().__init__()
        self.config = config
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        """Solicita detener la creación antes de publicar archivos finales."""
        self._cancel_event.set()

    def _progress(self, current: int, total: int, message: str) -> None:
        if self._cancel_event.is_set():
            raise PackageCancelled()
        self.progress.emit(current, total, message)

    @Slot()
    def run(self) -> None:
        """Valida y crea el paquete, comunicando el resultado mediante señales."""
        try:
            self.completed.emit(create_update_package(self.config, self._progress))
        except PackageCancelled:
            self.cancelled.emit()
        except Exception:
            self.failed.emit(traceback.format_exc())
        finally:
            self.finished.emit()


class DeploymentWorker(QObject):
    """Ejecuta comprobaciones, publicaciones y reversiones SSH en segundo plano."""

    progress = Signal(int, int, str)
    log = Signal(str)
    completed = Signal(dict)
    failed = Signal(str)
    cancelled = Signal()
    finished = Signal()

    def __init__(
        self,
        action: str,
        profile: ServerProfile,
        authentication: Authentication | None,
        package_path: Path | None,
        audit_dir: Path,
    ) -> None:
        super().__init__()
        self.action = action
        self.profile = profile
        self.authentication = authentication
        self.package_path = package_path
        self.audit_dir = audit_dir
        self._cancel_event = threading.Event()
        self._remote_activation_started = False

    def cancel(self) -> None:
        """Permite detener la tarea antes de que comience la activación remota."""
        if not self._remote_activation_started:
            self._cancel_event.set()

    def _progress(self, current: int, total: int, message: str) -> None:
        if self._cancel_event.is_set():
            raise DeploymentCancelled()
        if total == 0:
            self._remote_activation_started = True
        self.progress.emit(current, total, message)

    @Slot()
    def run(self) -> None:
        try:
            if self.action == "fingerprint":
                fingerprint = probe_server_fingerprint(self.profile.host, self.profile.port)
                self.completed.emit({"action": "fingerprint", "fingerprint": fingerprint})
                return
            if self.authentication is None:
                raise ValueError("Falta la autenticación SSH")
            with SSHDeploymentClient(
                self.profile,
                self.authentication,
                log=self.log.emit,
                cancelled=self._cancel_event.is_set,
            ) as client:
                if self.action == "check":
                    self._progress(1, 2, "Conexión SSH autenticada")
                    result = client.inspect()
                    self._progress(2, 2, "Servidor preparado para recibir actualizaciones")
                    result.update(action="check", audit_path=str(
                        write_audit_record(result, "check", self.audit_dir)
                    ))
                elif self.action == "deploy":
                    if self.package_path is None:
                        raise ValueError("Seleccione el paquete que desea publicar")
                    info = inspect_update_package(self.package_path)
                    result = client.deploy(info, self._progress)
                    result.update(action="deploy", audit_path=str(
                        write_audit_record(result, "deploy", self.audit_dir)
                    ))
                elif self.action == "rollback":
                    result = client.rollback(self._progress)
                    result.update(action="rollback", audit_path=str(
                        write_audit_record(result, "rollback", self.audit_dir)
                    ))
                else:
                    raise ValueError(f"Acción de servidor desconocida: {self.action}")
            self.completed.emit(result)
        except DeploymentCancelled:
            self.cancelled.emit()
        except Exception:
            detail = traceback.format_exc()
            try:
                write_audit_record(
                    {
                        "host": self.profile.host,
                        "operation": self.action,
                        "error": next(
                            (line.strip() for line in reversed(detail.splitlines()) if line.strip()),
                            "Error no identificado",
                        ),
                    },
                    "failure",
                    self.audit_dir,
                )
            except Exception:
                pass
            self.failed.emit(detail)
        finally:
            self.finished.emit()


class PipelineWindow(QMainWindow):
    """Ventana principal para validación, parametrización y publicación."""
    def __init__(self) -> None:
        super().__init__()
        self.root_path = _project_root()
        self.layout_migration_warnings = migrate_legacy_layout(self.root_path)
        self.source_catalog_path = self.root_path / "1_input"
        self.source_initiatives_path = self.source_catalog_path / "initiatives"
        self.history_root_path = self.root_path / "3_output"
        self.active_data_path = self.root_path / "dashboard" / "data"
        self.active_reports_path = self.root_path / "processing" / ".state" / "active_reports"
        self.gallery_source_path = self.source_catalog_path / "favorites_originals"
        self.spatial_source_path = self.source_catalog_path / "spatial"
        for directory in (
            self.source_catalog_path,
            self.source_initiatives_path,
            self.history_root_path,
            self.active_reports_path,
            self.gallery_source_path,
            self.spatial_source_path,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        self.source_archives: tuple[ArchiveEntry, ...] = ()
        self.prepared_source: PreparedArchive | None = None
        self.inspection: InputInspection | None = None
        self.selected_projects: set[str] = set()
        self.corporation_overrides: dict[str, str] = {}
        self.worker_thread: QThread | None = None
        self.worker: PipelineWorker | None = None
        self.activation_thread: QThread | None = None
        self.activation_worker: HistoryActivationWorker | None = None
        self.history_catalog = HistoricalCatalog((), ())
        self.gallery_worker_thread: QThread | None = None
        self.gallery_worker: GalleryWorker | None = None
        self.package_worker_thread: QThread | None = None
        self.package_worker: PackageWorker | None = None
        self.deployment_worker_thread: QThread | None = None
        self.deployment_worker: DeploymentWorker | None = None
        self.last_result: dict | None = None
        self.last_activation_result: dict | None = None
        self.last_gallery_result: dict | None = None
        self.last_package: dict | None = None
        self.package_validation: dict | None = None
        self.last_server_result: dict | None = None
        self.server_connection_verified = False
        self.pending_server_fingerprint: str | None = None
        self.settings = QSettings("Instituto Humboldt", "Red OTUS Processing")
        self._logged_stages: set[str] = set()
        self._execution_requires_reset = False
        self.setWindowTitle(f"{APP_NAME} · Versión {__version__}")
        self.setMinimumSize(1020, 760)
        self.resize(1180, 900)
        icon_path = _resources_dir() / "red_otus.svg"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self._build_ui()
        self._load_styles()
        self._connect_invalidation()
        self.refresh_source_archives()
        self.refresh_history_catalog()
        for warning in self.layout_migration_warnings:
            self._log(f"[MIGRACIÓN] {warning}")
        self._update_process_enabled()
        self._update_package_enabled()
        self._update_deployment_enabled()

    def _load_styles(self) -> None:
        style_path = _resources_dir() / "styles.qss"
        if style_path.exists():
            stylesheet = style_path.read_text(encoding="utf-8")
            arrow_path = (_resources_dir() / "combo_arrow.svg").as_posix()
            stylesheet = stylesheet.replace(
                "url(combo_arrow.svg)", f'url("{arrow_path}")'
            )
            self.setStyleSheet(stylesheet)

    def _build_ui(self) -> None:
        central = QWidget(objectName="centralWidget")
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        header = QFrame(objectName="header")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(34, 22, 34, 22)
        title = QLabel(APP_NAME, objectName="appTitle", alignment=Qt.AlignmentFlag.AlignCenter)
        subtitle = QLabel(
            "Prepare los datos, gestione la publicación local y despliegue actualizaciones del Dashboard Red OTUS.",
            objectName="appSubtitle", alignment=Qt.AlignmentFlag.AlignCenter,
        )
        subtitle.setWordWrap(True)
        header_layout.addWidget(title)
        header_layout.addWidget(subtitle)
        root_layout.addWidget(header)
        self.source_card = self._build_source_card()
        # Alias conservado para coordinar el bloqueo de operaciones sin mostrar
        # una segunda tarjeta de rutas técnicas al usuario.
        self.paths_card = self.source_card
        self.parameters_card = self._build_parameters_card()
        self.execution_card = self._build_execution_card()
        self.history_card = self._build_history_card()
        self.gallery_card = self._build_gallery_card()
        self.package_card = self._build_package_card()
        self.deployment_card = self._build_deployment_card()
        self.main_tabs = QTabWidget(objectName="mainTabs")
        self.main_tabs.tabBar().setObjectName("mainTabBar")
        self.main_tabs.setDocumentMode(True)
        self.main_tabs.setUsesScrollButtons(False)
        self.main_tabs.tabBar().setExpanding(True)
        self.main_tabs.addTab(
            self._scroll_page(self.source_card, self.parameters_card, self.execution_card),
            "1. Procesamiento de datos",
        )
        self.main_tabs.addTab(
            self._scroll_page(self.history_card, self.gallery_card),
            "2. Publicación y galería",
        )
        self.main_tabs.addTab(
            self._scroll_page(self.package_card, self.deployment_card),
            "3. Despliegue institucional",
        )
        self.main_tabs.setTabToolTip(0, "Preparar y procesar una descarga de Wildlife Insights")
        self.main_tabs.setTabToolTip(1, "Activar resultados históricos y actualizar la galería")
        self.main_tabs.setTabToolTip(2, "Crear el paquete y publicarlo en el servidor institucional")
        # Cada sesión comienza en el inicio natural del flujo, sin reutilizar la
        # última pestaña abierta en una ejecución anterior.
        self.main_tabs.setCurrentIndex(0)
        self.main_tabs.currentChanged.connect(self._on_main_tab_changed)
        root_layout.addWidget(self.main_tabs, 1)
        footer = QLabel(
            f"Versión {__version__} · Desarrollo: Cristian C. Acevedo · "
            "Supervisión: Angélica Diaz Pulido · Instituto Humboldt, 2026.",
            objectName="footer", alignment=Qt.AlignmentFlag.AlignCenter,
        )
        footer.setWordWrap(True)
        footer.setContentsMargins(12, 10, 12, 12)
        root_layout.addWidget(footer)
        self.setCentralWidget(central)

    @staticmethod
    def _scroll_page(*widgets: QWidget) -> QScrollArea:
        """Crea un área de trabajo desplazable e independiente para una pestaña."""

        scroll = QScrollArea(widgetResizable=True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(16)
        for widget in widgets:
            layout.addWidget(widget)
        layout.addStretch(1)
        scroll.setWidget(content)
        return scroll

    @Slot(int)
    def _on_main_tab_changed(self, index: int) -> None:
        """Actualiza la información contextual de la pestaña seleccionada."""

        if index == 1:
            self.refresh_history_catalog()
            self._update_gallery_enabled()
        elif index == 2:
            self.refresh_history_catalog()
            self._refresh_server_package_summary()
            self._update_package_enabled()
            self._update_deployment_enabled()

    def _card(self, title: str, description: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(objectName="card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 20)
        layout.setSpacing(12)
        heading = QLabel(title, objectName="sectionTitle")
        detail = QLabel(description, objectName="sectionDescription")
        detail.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(detail)
        return card, layout

    def _build_source_card(self) -> QWidget:
        card, layout = self._card(
            "Carga y validación del insumo",
            "Seleccione la descarga ZIP original de Wildlife Insights que desea procesar. "
            "La herramienta verifica su integridad y estructura, calcula su huella SHA-256 y "
            "conserva una copia validada de los CSV sin modificar el archivo original.",
        )
        row = QGridLayout()
        row.setColumnStretch(1, 1)
        label = QLabel("Archivo ZIP disponible en 1_input", objectName="fieldLabel")
        label.setWordWrap(True)
        self.source_archive_combo = QComboBox()
        self._enable_searchable_combo(
            self.source_archive_combo,
            "Escriba parte del nombre del archivo ZIP…",
        )
        self.source_refresh_button = QPushButton("Actualizar lista de archivos")
        self.source_import_button = QPushButton("Importar archivo ZIP…", objectName="successButton")
        row.addWidget(label, 0, 0)
        row.addWidget(self.source_archive_combo, 0, 1)
        row.addWidget(self.source_refresh_button, 0, 2)
        row.addWidget(self.source_import_button, 0, 3)
        layout.addLayout(row)
        self.source_status = QLabel(
            "No se ha seleccionado un conjunto de datos.", objectName="hint"
        )
        self.source_status.setWordWrap(True)
        layout.addWidget(self.source_status)
        controls = QHBoxLayout()
        self.validate_button = QPushButton("Validar y preparar insumo", objectName="successButton")
        self.validate_button.setEnabled(False)
        self.validation_status = QLabel(
            "Seleccione un archivo ZIP para revisar su contenido.", objectName="hint"
        )
        self.validation_status.setWordWrap(True)
        controls.addWidget(self.validate_button)
        controls.addWidget(self.validation_status, 1)
        layout.addLayout(controls)

        # Rutas que forman parte del contrato del proyecto. Se mantienen como
        # objetos internos para reutilizar las validaciones existentes, pero no
        # se exponen ni se permiten modificar desde la interfaz.
        self.raw_path = QLineEdit()
        self.raw_path.setReadOnly(True)
        self.output_path = QLineEdit(str(self.active_data_path))
        self.output_path.setReadOnly(True)
        self.reports_path = QLineEdit(str(self.active_reports_path))
        self.reports_path.setReadOnly(True)
        self.history_path = QLineEdit(str(self.history_root_path))
        self.history_path.setReadOnly(True)
        self.shape_path = QLineEdit(
            str(self.spatial_source_path / "CAR_MPIO.shp")
        )
        self.shape_path.setReadOnly(True)
        self.source_refresh_button.clicked.connect(self.refresh_source_archives)
        self.source_import_button.clicked.connect(self.import_source_archive)
        self.source_archive_combo.currentIndexChanged.connect(self._on_source_archive_changed)
        self.validate_button.clicked.connect(self.validate_input)
        return card

    def _build_parameters_card(self) -> QWidget:
        card, layout = self._card(
            "Parámetros del procesamiento",
            "En esta sección se define el periodo de análisis, los intervalos entre registros y los proyectos que se incluirán. También puede aplicarse una reasignación de corporación cuando exista una corrección institucional previamente confirmada.",
        )
        form = QGridLayout()
        form.setColumnStretch(1, 1)
        form.setColumnStretch(3, 1)
        self.initiative = QLineEdit("Red OTUS")
        self.dashboard_title = QLineEdit("Red OTUS")
        initiative_label = QLabel("Nombre de la iniciativa registrado en los datos", objectName="fieldLabel")
        initiative_label.setWordWrap(True)
        dashboard_title_label = QLabel("Texto visible en el encabezado del dashboard", objectName="fieldLabel")
        dashboard_title_label.setWordWrap(True)
        dashboard_title_label.setMaximumWidth(260)
        initiative_help = QLabel(
            "Se guarda como metadato de procedencia en la publicación y en la dimensión de proyectos. "
            "No modifica los filtros ni los cálculos.",
            objectName="hint",
        )
        initiative_help.setWordWrap(True)
        dashboard_title_help = QLabel(
            "Aparece después de «Reporte de Datos de Fototrampeo -» en la vista. "
            "Solo cambia el texto del encabezado.",
            objectName="hint",
        )
        dashboard_title_help.setWordWrap(True)
        form.addWidget(initiative_label, 0, 0)
        form.addWidget(self.initiative, 0, 1)
        form.addWidget(dashboard_title_label, 0, 2)
        form.addWidget(self.dashboard_title, 0, 3)
        form.addWidget(initiative_help, 1, 1)
        form.addWidget(dashboard_title_help, 1, 3)
        self.start_date = self._date_edit(QDate(2020, 1, 1))
        self.end_date = self._date_edit(QDate.currentDate())
        form.addWidget(QLabel("Fecha inicial del periodo", objectName="fieldLabel"), 2, 0)
        form.addWidget(self._date_field(self.start_date), 2, 1)
        form.addWidget(QLabel("Fecha final del periodo", objectName="fieldLabel"), 2, 2)
        form.addWidget(self._date_field(self.end_date), 2, 3)
        form.addWidget(QLabel(f"Zona horaria aplicada automáticamente: {TIMEZONE}", objectName="hint"), 3, 0, 1, 4)
        layout.addLayout(form)
        intervals_box = QGroupBox("Productos por intervalo entre registros")
        intervals_layout = QGridLayout(intervals_box)
        self.interval_checks: dict[int, QCheckBox] = {}
        for index, (label, minutes, tip) in enumerate(INTERVALS):
            check = QCheckBox(label, checked=True)
            check.setToolTip(tip)
            check.stateChanged.connect(self._update_process_enabled)
            self.interval_checks[minutes] = check
            intervals_layout.addWidget(check, index // 2, index % 2)
        self.interval_note = QLabel("Debe seleccionar al menos una opción.", objectName="hint")
        intervals_layout.addWidget(self.interval_note, 2, 0, 1, 2)
        layout.addWidget(intervals_box)
        project_row = QHBoxLayout()
        self.project_button = QPushButton("Seleccionar proyectos…", enabled=False)
        self.project_count = QLabel("Valide primero los archivos de entrada", objectName="hint")
        project_row.addWidget(QLabel("Proyectos incluidos en el procesamiento", objectName="fieldLabel"))
        project_row.addWidget(self.project_button)
        project_row.addWidget(self.project_count, 1)
        layout.addLayout(project_row)
        self.project_button.clicked.connect(self.choose_projects)
        override_box = QGroupBox("Reasignación manual de corporación")
        override_layout = QGridLayout(override_box)
        explanation = QLabel(
            "Utilice esta opción solo cuando la asignación espacial requiera una corrección conocida. La decisión quedará registrada en el reporte de calidad.",
            objectName="hint",
        )
        explanation.setWordWrap(True)
        self.override_project = QComboBox()
        self.override_corporation = QComboBox()
        self._enable_searchable_combo(self.override_project, "Escriba un ID o nombre de proyecto…")
        self._enable_searchable_combo(self.override_corporation, "Escriba el nombre o la sigla de la corporación…")
        self.override_apply = QPushButton("Aplicar reasignación")
        self.override_remove = QPushButton("Eliminar reasignación")
        for widget in (self.override_project, self.override_corporation, self.override_apply, self.override_remove):
            widget.setEnabled(False)
        override_layout.addWidget(explanation, 0, 0, 1, 4)
        override_layout.addWidget(QLabel("Proyecto", objectName="fieldLabel"), 1, 0)
        override_layout.addWidget(self.override_project, 1, 1)
        override_layout.addWidget(QLabel("Corporación", objectName="fieldLabel"), 1, 2)
        override_layout.addWidget(self.override_corporation, 1, 3)
        self.override_status = QLabel("Sin reasignaciones manuales", objectName="hint")
        override_layout.addWidget(self.override_status, 2, 0, 1, 2)
        override_layout.addWidget(self.override_apply, 2, 2)
        override_layout.addWidget(self.override_remove, 2, 3)
        layout.addWidget(override_box)
        self.override_apply.clicked.connect(self.apply_override)
        self.override_remove.clicked.connect(self.remove_override)
        return card

    @staticmethod
    def _enable_searchable_combo(combo: QComboBox, placeholder: str) -> None:
        """Permite localizar opciones extensas escribiendo cualquier fragmento."""
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        combo.setMaxVisibleItems(18)
        if combo.lineEdit() is not None:
            combo.lineEdit().setPlaceholderText(placeholder)
            combo.lineEdit().setClearButtonEnabled(True)
        completer = QCompleter(combo.model(), combo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        combo.setCompleter(completer)

    def _date_edit(self, value: QDate) -> QDateEdit:
        widget = ScrollSafeDateEdit(value, calendarPopup=True, displayFormat="yyyy-MM-dd")
        widget.setMinimumDate(QDate(1900, 1, 1))
        widget.setMaximumDate(QDate(2100, 12, 31))
        return widget

    def _date_field(self, date_edit: QDateEdit) -> QWidget:
        container = QWidget()
        row = QVBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        row.addWidget(date_edit)
        row.addWidget(QLabel("Formato: AAAA-MM-DD. También puede usar el calendario.", objectName="hint"))
        return container

    def _build_gallery_card(self) -> QWidget:
        card, layout = self._card(
            "Galería de imágenes",
            "En esta sección se preparan las fotografías de la galería. Se admiten archivos JPG, JPEG y PNG; la herramienta conserva los originales, corrige la orientación, limita las copias a 1.600 px y optimiza su peso para publicarlas en el dashboard.",
        )
        self.gallery_source = QLineEdit(str(self.gallery_source_path))
        self.gallery_source.setReadOnly(True)
        self.gallery_output = QLineEdit(
            str(self.root_path / "dashboard" / "www" / "images" / "favorites")
        )
        self.gallery_output.setReadOnly(True)
        guidance = QLabel(
            "Organice los originales dentro de 1_input/favorites_originals: use una carpeta General para las vistas consolidadas y una carpeta nombrada con el project_id para cada proyecto. "
            "La operación nunca modifica los archivos fuente y solo reemplaza la galería publicada cuando todas las imágenes superan la validación.",
            objectName="hint",
        )
        guidance.setWordWrap(True)
        layout.addWidget(guidance)
        controls = QHBoxLayout()
        self.gallery_button = QPushButton("Optimizar y publicar imágenes", objectName="successButton")
        self.gallery_stop_button = QPushButton("Detener optimización", objectName="dangerButton", enabled=False)
        self.gallery_open_button = QPushButton("Abrir carpeta de imágenes originales")
        self.gallery_summary_button = QPushButton(
            "Ver resumen de la optimización de la galería", enabled=False
        )
        controls.addWidget(self.gallery_open_button)
        controls.addWidget(self.gallery_button)
        controls.addWidget(self.gallery_stop_button)
        controls.addStretch(1)
        layout.addLayout(controls)
        self.gallery_progress = QProgressBar(value=0)
        self.gallery_status = QLabel("Agregue o actualice los originales antes de ejecutar esta operación.", objectName="hint")
        self.gallery_status.setWordWrap(True)
        layout.addWidget(self.gallery_progress)
        summary_row = QHBoxLayout()
        summary_row.addWidget(self.gallery_summary_button)
        summary_row.addStretch(1)
        layout.addLayout(summary_row)
        layout.addWidget(self.gallery_status)
        self.gallery_source.textChanged.connect(self._update_gallery_enabled)
        self.gallery_button.clicked.connect(self.start_gallery_optimization)
        self.gallery_stop_button.clicked.connect(self.stop_gallery_optimization)
        self.gallery_open_button.clicked.connect(self.open_gallery_source)
        self.gallery_summary_button.clicked.connect(self.open_gallery_summary)
        self._update_gallery_enabled()
        return card

    def _build_execution_card(self) -> QWidget:
        card, layout = self._card(
            "Ejecución y control de calidad",
            "En esta sección se validan, limpian y transforman los registros y se conserva un resultado histórico autocontenido. El procesamiento no modifica la publicación activa: después de revisar la calidad, seleccione explícitamente qué resultado desea activar en el dashboard.",
        )
        buttons = QHBoxLayout()
        self.process_button = QPushButton("Procesar y guardar resultado", objectName="primaryButton")
        self.stop_button = QPushButton("Detener procesamiento", objectName="dangerButton", enabled=False)
        self.clear_button = QPushButton("Preparar una nueva ejecución", enabled=False)
        self.open_history_button = QPushButton("Abrir carpeta de resultados", enabled=False)
        buttons.addWidget(self.process_button)
        buttons.addWidget(self.stop_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.progress = QProgressBar(value=0)
        self.status = QLabel("Valide los archivos de entrada para comenzar.", objectName="hint")
        layout.addWidget(self.progress)
        layout.addWidget(self.status)
        self.tabs = ScrollSafeTabWidget()
        self.tabs.setObjectName("resultTabs")
        self.tabs.tabBar().setObjectName("resultTabBar")
        self.console = QPlainTextEdit(objectName="console", readOnly=True, minimumHeight=210)
        self.tabs.addTab(self.console, "Estado del procesamiento")
        excluded_page = QWidget()
        excluded_layout = QVBoxLayout(excluded_page)
        excluded_layout.setContentsMargins(0, 0, 0, 0)
        self.excluded_projects_empty = QLabel(
            "Ningún proyecto fue excluido. Todos los proyectos seleccionados superaron los controles del periodo, integridad y análisis.",
            objectName="emptyState",
            alignment=Qt.AlignmentFlag.AlignCenter,
        )
        self.excluded_projects_empty.setWordWrap(True)
        self.excluded_projects_empty.setVisible(False)
        self.excluded_projects_table = QTableWidget(0, 8)
        self.excluded_projects_table.setHorizontalHeaderLabels(
            [
                "ID", "Proyecto", "Archivos images", "Registros leídos", "Eventos de muestreo",
                "Temporadas", "Causa de exclusión", "Detalle para revisión",
            ]
        )
        self.excluded_projects_table.verticalHeader().setVisible(False)
        self.excluded_projects_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.excluded_projects_table.verticalHeader().setDefaultSectionSize(54)
        self.excluded_projects_table.setAlternatingRowColors(True)
        self.excluded_projects_table.setWordWrap(True)
        for column in (1, 6, 7):
            self.excluded_projects_table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 105), (2, 110), (3, 135), (5, 105)):
            self.excluded_projects_table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.excluded_projects_table.setColumnWidth(column, width)
        self.excluded_projects_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        excluded_layout.addWidget(self.excluded_projects_empty)
        excluded_layout.addWidget(self.excluded_projects_table, 1)
        self.tabs.addTab(excluded_page, "Resumen de proyectos excluidos")
        self.project_summary_table = QTableWidget(0, 7)
        self.project_summary_table.setHorizontalHeaderLabels(
            ["ID", "Proyecto", "Corporación", "Eventos de muestreo", "Temporadas", "Especies", "Registros publicados"]
        )
        self.project_summary_table.verticalHeader().setVisible(False)
        self.project_summary_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.project_summary_table.verticalHeader().setDefaultSectionSize(36)
        self.project_summary_table.setAlternatingRowColors(True)
        self.project_summary_table.setWordWrap(False)
        self.project_summary_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.project_summary_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.project_summary_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.project_summary_table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        self.tabs.addTab(self.project_summary_table, "Resumen por proyecto")
        detail_page = QWidget()
        detail_layout = QVBoxLayout(detail_page)
        detail_layout.setContentsMargins(24, 28, 24, 28)
        detail_layout.addStretch(1)
        detail_intro = QLabel(
            "El reporte completo presenta el resumen, ejemplos, recomendaciones y el detalle de los registros "
            "en un formato diseñado para su revisión en el navegador.", objectName="sectionDescription",
        )
        detail_intro.setWordWrap(True)
        detail_intro.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.open_report_button = QPushButton("Abrir reporte completo en el navegador", enabled=False)
        detail_button_row = QHBoxLayout()
        detail_button_row.addStretch(1)
        detail_button_row.addWidget(self.open_report_button)
        detail_button_row.addStretch(1)
        detail_layout.addWidget(detail_intro)
        detail_layout.addLayout(detail_button_row)
        detail_layout.addStretch(1)
        self.tabs.addTab(detail_page, "Detalle de calidad de los datos")
        for index in range(1, self.tabs.count()):
            self.tabs.setTabEnabled(index, False)
        layout.addWidget(self.tabs)
        post_actions = QHBoxLayout()
        post_actions.addWidget(self.open_history_button)
        post_actions.addWidget(self.clear_button)
        post_actions.addStretch(1)
        layout.addLayout(post_actions)
        self.process_button.clicked.connect(self.start_processing)
        self.stop_button.clicked.connect(self.stop_processing)
        self.clear_button.clicked.connect(self.clear_execution)
        self.open_history_button.clicked.connect(self.open_historical_output)
        self.open_report_button.clicked.connect(self.open_quality_report)
        return card

    def _build_history_card(self) -> QWidget:
        card, layout = self._card(
            "Publicación de datos",
            "Seleccione un resultado previamente procesado para activarlo de forma segura en el dashboard. "
            "La activación reemplaza los datos y reportes locales, pero conserva intacta la copia maestra "
            "almacenada en 3_output.",
        )
        history_layout = QGridLayout()
        history_layout.setColumnStretch(1, 1)
        history_label = QLabel("Resultado histórico", objectName="fieldLabel")
        self.history_combo = QComboBox()
        self._enable_searchable_combo(
            self.history_combo,
            "Busque por nombre, fecha o archivo ZIP de origen…",
        )
        self.history_refresh_button = QPushButton("Actualizar catálogo")
        self.history_activate_button = QPushButton(
            "Activar datos en el dashboard", objectName="successButton"
        )
        self.history_open_button = QPushButton("Abrir carpeta del resultado")
        self.history_rename_button = QPushButton("Editar nombre")
        self.history_delete_button = QPushButton("Eliminar resultado", objectName="dangerButton")
        self.history_open_button.setToolTip(
            "Abre la carpeta del resultado seleccionado en el catálogo."
        )
        self.history_rename_button.setToolTip(
            "Cambia únicamente el nombre visible del resultado seleccionado."
        )
        self.history_activate_button.setToolTip(
            "Activa en el dashboard los datos del resultado seleccionado."
        )
        self.history_delete_button.setToolTip(
            "Elimina el resultado seleccionado si no corresponde a la publicación activa."
        )
        self.history_activation_progress = QProgressBar(value=0)
        self.history_status = QLabel(
            "El catálogo se construye a partir de la carpeta 3_output de la raíz del proyecto.",
            objectName="hint",
        )
        self.history_status.setWordWrap(True)
        history_layout.addWidget(history_label, 0, 0)
        history_layout.addWidget(self.history_combo, 0, 1)
        history_layout.addWidget(self.history_refresh_button, 0, 2)
        actions = QHBoxLayout()
        actions.addWidget(self.history_open_button, 1)
        actions.addWidget(self.history_rename_button, 1)
        actions.addWidget(self.history_activate_button, 1)
        actions.addWidget(self.history_delete_button, 1)
        history_layout.addLayout(actions, 1, 0, 1, 3)
        history_layout.addWidget(self.history_activation_progress, 2, 0, 1, 3)
        history_layout.addWidget(self.history_status, 3, 0, 1, 3)
        layout.addLayout(history_layout)
        self.history_refresh_button.clicked.connect(self.refresh_history_catalog)
        self.history_combo.currentIndexChanged.connect(self._on_history_selection_changed)
        self.history_activate_button.clicked.connect(self.start_history_activation)
        self.history_open_button.clicked.connect(self.open_selected_history)
        self.history_rename_button.clicked.connect(self.rename_selected_history)
        self.history_delete_button.clicked.connect(self.delete_selected_history)
        return card

    def _build_package_card(self) -> QWidget:
        card, layout = self._card(
            "Preparación del paquete de actualización",
            "Valide el conjunto activo del dashboard local y cree el ZIP que se transferirá al servidor. "
            "Si desea empaquetar otro conjunto, actívelo primero en Publicación y galería.",
        )
        self.package_active_summary = QLabel(objectName="hint", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.package_active_details_button = QPushButton("Detalles de los datos", enabled=False)
        self.package_active_details_button.clicked.connect(self._show_local_package_details)
        active_row = QHBoxLayout()
        active_row.addWidget(self.package_active_summary, 1)
        active_row.addWidget(self.package_active_details_button)
        layout.addLayout(active_row)
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        internal_output = self.root_path / "internal_deployment" / "packages"
        self.package_output = QLineEdit(str(internal_output))
        self.package_output.setReadOnly(True)
        destination_label = QLabel(
            "Carpeta de salida",
            objectName="fieldLabel",
        )
        destination_label.setWordWrap(True)
        destination_label.setMaximumWidth(300)
        grid.addWidget(destination_label, 0, 0)
        grid.addWidget(self.package_output, 0, 1)
        layout.addLayout(grid)

        self.package_include_spatial = QCheckBox(
            "Incluir los límites geográficos de las corporaciones"
        )
        self.package_include_spatial.setToolTip(
            "Déjelo desmarcado en las actualizaciones ordinarias. Úselo únicamente cuando los límites geográficos hayan cambiado y estén validados."
        )
        layout.addWidget(self.package_include_spatial)

        self.package_approval = QCheckBox(
            "Confirmo que los datos, las imágenes y el funcionamiento del dashboard fueron revisados en local."
        )
        self.package_approval.setObjectName("approvalCheck")
        layout.addWidget(self.package_approval)

        controls = QGridLayout()
        controls.setColumnStretch(3, 1)
        self.package_validate_button = QPushButton("Validar contenido")
        self.package_create_button = QPushButton(
            "Crear paquete de actualización", objectName="successButton", enabled=False
        )
        self.package_stop_button = QPushButton(
            "Detener empaquetado", objectName="dangerButton", enabled=False
        )
        self.package_open_button = QPushButton("Abrir carpeta del paquete", enabled=False)
        self.package_copy_button = QPushButton("Copiar resumen", enabled=False)
        controls.addWidget(self.package_validate_button, 0, 0)
        controls.addWidget(self.package_create_button, 0, 1)
        controls.addWidget(self.package_stop_button, 0, 2)
        controls.addWidget(self.package_open_button, 1, 0)
        controls.addWidget(self.package_copy_button, 1, 1)
        layout.addLayout(controls)

        self.package_progress = QProgressBar(value=0)
        self.package_status = QLabel(
            "Valide el contenido cuando la publicación local esté aprobada.", objectName="hint"
        )
        self.package_status.setWordWrap(True)
        self.package_status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.package_progress)
        layout.addWidget(self.package_status)

        self.package_validate_button.clicked.connect(self.validate_package_content)
        self.package_create_button.clicked.connect(self.start_packaging)
        self.package_stop_button.clicked.connect(self.stop_packaging)
        self.package_open_button.clicked.connect(self.open_package_folder)
        self.package_copy_button.clicked.connect(self.copy_package_summary)
        self.package_include_spatial.toggled.connect(self._invalidate_package_validation)
        self.package_approval.toggled.connect(self._update_package_enabled)
        return card

    def _build_deployment_card(self) -> QWidget:
        card, layout = self._card(
            "Publicación en el servidor institucional",
            "Compruebe la conexión, revise el ZIP seleccionado y confirme su activación en el servidor.",
        )
        endpoint = QGroupBox("Datos de conexión suministrados por TI")
        grid = QGridLayout(endpoint)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        self.server_host = QLineEdit(str(self.settings.value("server_host", "")))
        self.server_port = QLineEdit(str(self.settings.value("server_port", "22")))
        self.server_port.setMaximumWidth(120)
        self.server_user = QLineEdit(str(self.settings.value("server_user", "")))
        self.server_password = QLineEdit()
        self.server_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.server_password.setPlaceholderText("No se guarda")
        grid.addWidget(QLabel("Servidor", objectName="fieldLabel"), 0, 0)
        grid.addWidget(self.server_host, 0, 1)
        grid.addWidget(QLabel("Puerto SSH", objectName="fieldLabel"), 0, 2)
        grid.addWidget(self.server_port, 0, 3)
        grid.addWidget(QLabel("Usuario", objectName="fieldLabel"), 1, 0)
        grid.addWidget(self.server_user, 1, 1)
        grid.addWidget(QLabel("Contraseña", objectName="fieldLabel"), 1, 2)
        grid.addWidget(self.server_password, 1, 3)
        self.server_identity_status = QLabel(
            "La identidad SSH se verificará automáticamente en la primera conexión y se recordará en este equipo. "
            "La contraseña no se guarda; el procedimiento la reutiliza en memoria si el servidor solicita elevar permisos para Docker.",
            objectName="hint",
        )
        self.server_identity_status.setWordWrap(True)
        grid.addWidget(self.server_identity_status, 2, 0, 1, 4)
        layout.addWidget(endpoint)

        package_box = QGroupBox("Actualización que se publicará")
        package_grid = QGridLayout(package_box)
        package_grid.setColumnStretch(1, 1)
        self.server_package = QLineEdit()
        self.server_package.setReadOnly(True)
        self.server_package_summary = QLabel(
            "Genere el paquete vigente en esta pestaña; la herramienta lo seleccionará automáticamente junto con su archivo .sha256.",
            objectName="hint",
        )
        self.server_package_summary.setWordWrap(True)
        self.server_package_summary.setTextFormat(Qt.TextFormat.PlainText)
        package_grid.addWidget(QLabel("Paquete ZIP", objectName="fieldLabel"), 0, 0)
        package_grid.addWidget(self.server_package, 0, 1)
        self.server_package_details_button = QPushButton("Detalles del ZIP", enabled=False)
        self.server_package_details_button.clicked.connect(self._show_server_package_details)
        package_grid.addWidget(self.server_package_details_button, 0, 2)
        package_grid.addWidget(self.server_package_summary, 1, 0, 1, 3)
        layout.addWidget(package_box)

        controls = QGridLayout()
        controls.setColumnStretch(5, 1)
        self.server_check_button = QPushButton("Comprobar conexión")
        self.server_deploy_button = QPushButton(
            "Transferir y activar actualización", objectName="successButton"
        )
        self.server_stop_button = QPushButton(
            "Detener operación", objectName="dangerButton", enabled=False
        )
        self.server_rollback_button = QPushButton("Revertir a la versión anterior")
        self.server_audit_button = QPushButton("Abrir registros de operación")
        controls.addWidget(self.server_check_button, 0, 0)
        controls.addWidget(self.server_deploy_button, 0, 1)
        controls.addWidget(self.server_stop_button, 0, 2)
        controls.addWidget(self.server_rollback_button, 1, 0)
        controls.addWidget(self.server_audit_button, 1, 1)
        layout.addLayout(controls)

        self.server_progress = QProgressBar(value=0)
        self.server_status = QLabel(
            "Configure el perfil y compruebe la conexión antes de publicar.", objectName="hint"
        )
        self.server_status.setWordWrap(True)
        self.server_status.setTextFormat(Qt.TextFormat.PlainText)
        self.server_active_details_button = QPushButton("Detalles del servidor", enabled=False)
        self.server_active_details_button.clicked.connect(self._show_server_active_details)
        status_row = QHBoxLayout()
        status_row.addWidget(self.server_status, 1)
        status_row.addWidget(self.server_active_details_button)
        self.server_log = QPlainTextEdit(readOnly=True, minimumHeight=150, objectName="console")
        self.server_log.setPlaceholderText(
            "Registro de solo lectura: aquí se mostrará el procedimiento ejecutado sin contraseñas."
        )
        layout.addWidget(self.server_progress)
        layout.addLayout(status_row)
        layout.addWidget(self.server_log)

        self.server_check_button.clicked.connect(lambda: self.start_server_operation("check"))
        self.server_deploy_button.clicked.connect(lambda: self.start_server_operation("deploy"))
        self.server_stop_button.clicked.connect(self.stop_server_operation)
        self.server_rollback_button.clicked.connect(lambda: self.start_server_operation("rollback"))
        self.server_audit_button.clicked.connect(self.open_audit_folder)
        self.server_package.textChanged.connect(self._refresh_server_package_summary)
        for field in (
            self.server_host,
            self.server_port,
            self.server_user,
            self.server_password,
            self.server_package,
        ):
            field.textChanged.connect(self._update_deployment_enabled)
        for field in (
            self.server_host,
            self.server_port,
            self.server_user,
            self.server_password,
        ):
            field.textChanged.connect(self._invalidate_server_check)
        self.server_host.textChanged.connect(self._refresh_server_identity_status)
        self.server_port.textChanged.connect(self._refresh_server_identity_status)
        self._refresh_server_identity_status()
        self._refresh_server_package_summary()
        return card

    def _connect_invalidation(self) -> None:
        self.shape_path.textChanged.connect(self.invalidate_input)
        self.gallery_source.textChanged.connect(self.invalidate_input)
        for field in (
            self.output_path,
            self.reports_path,
            self.history_path,
            self.initiative,
            self.dashboard_title,
        ):
            field.textChanged.connect(self._update_process_enabled)
        self.output_path.textChanged.connect(self._invalidate_package_validation)
        self.output_path.editingFinished.connect(self.refresh_history_catalog)
        self.history_path.editingFinished.connect(self.refresh_history_catalog)
        self.start_date.dateChanged.connect(self._update_process_enabled)
        self.end_date.dateChanged.connect(self._update_process_enabled)

    def _selected_history_entry(self):
        selected = self.history_combo.currentData() if hasattr(self, "history_combo") else None
        return next(
            (item for item in self.history_catalog.executions if str(item.path) == str(selected)),
            None,
        )

    @Slot()
    def refresh_history_catalog(self) -> None:
        """Actualiza las ejecuciones disponibles y marca la publicación activa."""

        selected = self.history_combo.currentData() if hasattr(self, "history_combo") else None
        history_root = Path(self.history_path.text()).expanduser().resolve()
        active_data = Path(self.output_path.text()).expanduser().resolve()
        self.history_catalog = load_historical_catalog(history_root, active_data)
        self.history_combo.blockSignals(True)
        self.history_combo.clear()
        selected_index = -1
        active_index = -1
        for index, entry in enumerate(self.history_catalog.executions):
            date_label = entry.created_at_local[:19].replace("T", " ")
            active_label = "[ACTIVA] " if entry.active else ""
            label = (
                f"{active_label}{entry.display_name} · {date_label} · "
                f"{_compact_archive_name(entry.source_archive)}"
            )
            self.history_combo.addItem(label, str(entry.path))
            if selected and str(entry.path) == str(selected):
                selected_index = index
            if entry.active:
                active_index = index
        if selected_index < 0:
            selected_index = active_index if active_index >= 0 else (0 if self.history_catalog.executions else -1)
        self.history_combo.setCurrentIndex(selected_index)
        self.history_combo.blockSignals(False)
        self._on_history_selection_changed(selected_index)
        self._refresh_active_package_summary()

    @Slot(int)
    def _on_history_selection_changed(self, _index: int) -> None:
        entry = self._selected_history_entry()
        running = bool(
            (self.worker_thread and self.worker_thread.isRunning())
            or (self.activation_thread and self.activation_thread.isRunning())
            or (self.gallery_worker_thread and self.gallery_worker_thread.isRunning())
            or (self.package_worker_thread and self.package_worker_thread.isRunning())
            or (self.deployment_worker_thread and self.deployment_worker_thread.isRunning())
        )
        self.history_activate_button.setEnabled(entry is not None and not entry.active and not running)
        self.history_open_button.setEnabled(entry is not None and not running)
        self.history_rename_button.setEnabled(entry is not None and not running)
        self.history_delete_button.setEnabled(entry is not None and not entry.active and not running)
        if entry is None:
            warning = (
                f" Se omitieron {_format_integer(len(self.history_catalog.warnings))} carpetas con errores."
                if self.history_catalog.warnings
                else ""
            )
            self.history_status.setText(
                "No existen ejecuciones históricas disponibles. Procese un conjunto de datos para crear el primer resultado."
                + warning
            )
            return
        parameters = entry.metadata.get("parameters") or {}
        period = f"{parameters.get('start_date', '—')} a {parameters.get('cutoff_date', '—')}"
        state = "Activa actualmente en el dashboard." if entry.active else "Disponible para activar."
        warnings = (
            f" Se omitieron {_format_integer(len(self.history_catalog.warnings))} carpetas inválidas."
            if self.history_catalog.warnings
            else ""
        )
        self.history_status.setText(
            f"{state} Periodo: {period} · Proyectos publicados: "
            f"{_format_integer(entry.project_count)} · Tamaño: {_format_file_size(entry.size_bytes)} · "
            f"Origen: {_compact_archive_name(entry.source_archive)}.{warnings}"
        )

    @Slot()
    def open_selected_history(self) -> None:
        entry = self._selected_history_entry()
        if entry is not None and entry.path.is_dir():
            os.startfile(entry.path)  # type: ignore[attr-defined]

    @Slot()
    def rename_selected_history(self) -> None:
        """Edita la etiqueta visible sin cambiar la ruta física ni los datos."""

        entry = self._selected_history_entry()
        if entry is None:
            return
        name, accepted = QInputDialog.getText(
            self,
            "Editar nombre del resultado",
            "Nuevo nombre descriptivo:",
            QLineEdit.EchoMode.Normal,
            entry.display_name,
        )
        if not accepted:
            return
        try:
            rename_historical_execution(entry.path, name)
            selected_path = str(entry.path)
            self.refresh_history_catalog()
            index = self.history_combo.findData(selected_path)
            if index >= 0:
                self.history_combo.setCurrentIndex(index)
            self.history_status.setText(
                f"Nombre actualizado: {name.strip()}. La carpeta física y los datos no cambiaron."
            )
        except Exception as exc:
            _show_dialog(self, "Editar nombre del resultado", str(exc), QMessageBox.Icon.Critical)

    @Slot()
    def delete_selected_history(self) -> None:
        """Elimina de forma explícita una ejecución que no está activa."""

        entry = self._selected_history_entry()
        if entry is None or entry.active:
            return
        response = _show_dialog(
            self,
            "Eliminar resultado histórico",
            f"Se eliminarán permanentemente los datos y reportes de:\n\n{entry.display_name}\n"
            f"Tamaño aproximado: {_format_file_size(entry.size_bytes)}\n\n"
            "Esta acción no se puede deshacer. ¿Desea continuar?",
            QMessageBox.Icon.Warning,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if response != QMessageBox.StandardButton.Yes:
            return
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            deleted = delete_historical_execution(
                entry.path,
                Path(self.history_path.text()).expanduser().resolve(),
                Path(self.output_path.text()).expanduser().resolve(),
            )
            self.refresh_history_catalog()
            self.history_status.setText(
                f"Resultado eliminado: {deleted.get('display_name', entry.display_name)}. "
                "La publicación activa no fue modificada."
            )
        except Exception as exc:
            _show_dialog(self, "Eliminar resultado histórico", str(exc), QMessageBox.Icon.Critical)
        finally:
            QApplication.restoreOverrideCursor()

    @Slot()
    def start_history_activation(self) -> None:
        """Solicita confirmación y activa la ejecución seleccionada."""

        entry = self._selected_history_entry()
        another_operation = bool(
            (self.worker_thread and self.worker_thread.isRunning())
            or (self.gallery_worker_thread and self.gallery_worker_thread.isRunning())
            or (self.package_worker_thread and self.package_worker_thread.isRunning())
            or (self.deployment_worker_thread and self.deployment_worker_thread.isRunning())
        )
        if entry is None or entry.active or another_operation:
            return
        response = _show_dialog(
            self,
            "Activar resultado histórico",
            f"Se reemplazarán los datos y reportes activos por:\n\n{entry.display_name}\n"
            f"Origen: {_compact_archive_name(entry.source_archive)}\n\n"
            "La carpeta histórica no será modificada. ¿Desea continuar?",
            QMessageBox.Icon.Question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if response != QMessageBox.StandardButton.Yes:
            return
        self.history_activation_progress.setValue(0)
        self.history_status.setText("Preparando la activación segura…")
        self.activation_thread = QThread(self)
        self.activation_worker = HistoryActivationWorker(
            entry.path,
            Path(self.output_path.text()).expanduser().resolve(),
            Path(self.reports_path.text()).expanduser().resolve(),
        )
        self.activation_worker.moveToThread(self.activation_thread)
        self.activation_thread.started.connect(self.activation_worker.run)
        self.activation_worker.progress.connect(self._on_history_activation_progress)
        self.activation_worker.completed.connect(self._on_history_activated)
        self.activation_worker.failed.connect(self._on_history_activation_failed)
        self.activation_worker.finished.connect(self.activation_thread.quit)
        self.activation_worker.finished.connect(self.activation_worker.deleteLater)
        self.activation_thread.finished.connect(self.activation_thread.deleteLater)
        self.activation_thread.finished.connect(self._on_history_activation_finished)
        self.activation_thread.start()
        self.source_card.setEnabled(False)
        self.paths_card.setEnabled(False)
        self.parameters_card.setEnabled(False)
        self.history_combo.setEnabled(False)
        self.history_refresh_button.setEnabled(False)
        self.history_activate_button.setEnabled(False)
        self.history_open_button.setEnabled(False)
        self.history_rename_button.setEnabled(False)
        self.history_delete_button.setEnabled(False)
        self._update_process_enabled()
        self._update_gallery_enabled()
        self._update_package_enabled()
        self._update_deployment_enabled()

    @Slot(float, str)
    def _on_history_activation_progress(self, value: float, message: str) -> None:
        self.history_activation_progress.setValue(round(value * 100))
        self.history_status.setText(message)

    @Slot(dict)
    def _on_history_activated(self, result: dict) -> None:
        self.last_activation_result = result
        self.history_activation_progress.setValue(100)
        active_data = Path(result["active_data_path"])
        active_reports = Path(result["active_reports_path"])
        manifest = json.loads((active_data / "manifest.json").read_text(encoding="utf-8"))
        project_summary_path = active_reports / "project_summary.csv"
        excluded_summary_path = active_reports / "excluded_project_summary.csv"
        project_summary = (
            pd.read_csv(project_summary_path, sep=";").to_dict(orient="records")
            if project_summary_path.is_file()
            else []
        )
        excluded_summary = (
            pd.read_csv(excluded_summary_path, sep=";").to_dict(orient="records")
            if excluded_summary_path.is_file()
            else []
        )
        self.last_result = {
            **manifest,
            "output_path": str(active_data),
            "reports_path": str(active_reports),
            "quality_report_path": str(active_reports / "quality_report.html"),
            "quality_report_json_path": str(active_reports / "quality_report.json"),
            "quality_detail_path": str(active_reports / "quality_issues.csv"),
            "historical_path": result["execution_path"],
            "project_summary": project_summary,
            "excluded_project_summary": excluded_summary,
        }
        self._execution_requires_reset = True
        self.console.clear()
        self.excluded_projects_table.setRowCount(0)
        self.excluded_projects_empty.setVisible(False)
        self.excluded_projects_table.setVisible(True)
        self.project_summary_table.setRowCount(0)
        self.tabs.setCurrentIndex(0)
        self._render_result(self.last_result)
        self._set_result_tabs_enabled(True)
        self.status.setText(f"Publicación histórica activa: {result['display_name']}.")
        self.clear_button.setEnabled(True)
        self.history_status.setText(
            f"Ejecución activada correctamente: {result['display_name']}. "
            "Los datos y reportes activos ya corresponden a esta selección."
        )
        self.open_history_button.setEnabled(True)
        self.open_report_button.setEnabled(
            (Path(self.reports_path.text()).expanduser().resolve() / "quality_report.html").is_file()
        )
        self._invalidate_package_validation()
        self.package_status.setText(
            "Cambió la publicación activa. Revise el dashboard en local y valide nuevamente el paquete."
        )
        self._log(f"Resultado histórico activado: {result['display_name']}")
        self._log(f"Datos activos: {result['active_data_path']}")

    @Slot(str)
    def _on_history_activation_failed(self, detail: str) -> None:
        last_line = next((line.strip() for line in reversed(detail.splitlines()) if line.strip()), "Error no identificado")
        self.history_status.setText(
            "No fue posible activar la ejecución. La publicación anterior se conservó sin cambios."
        )
        _show_dialog(
            self,
            "Activación no completada",
            "La publicación anterior se conservó sin cambios. "
            f"Detalle: {last_line}",
            QMessageBox.Icon.Critical,
        )

    @Slot()
    def _on_history_activation_finished(self) -> None:
        self.activation_thread = None
        self.activation_worker = None
        self.source_card.setEnabled(not self._execution_requires_reset)
        self.paths_card.setEnabled(not self._execution_requires_reset)
        self.parameters_card.setEnabled(not self._execution_requires_reset)
        self.history_combo.setEnabled(True)
        self.history_refresh_button.setEnabled(True)
        self.refresh_history_catalog()
        self._update_process_enabled()
        self._update_gallery_enabled()
        self._update_package_enabled()
        self._update_deployment_enabled()

    @Slot()
    def refresh_source_archives(self) -> None:
        """Actualiza el catálogo de ZIP sin inspeccionar todavía su contenido."""

        selected = self.source_archive_combo.currentData() if hasattr(self, "source_archive_combo") else None
        self.source_archives = list_source_archives(self.source_catalog_path)
        self.source_archive_combo.blockSignals(True)
        self.source_archive_combo.clear()
        selected_index = -1
        for index, entry in enumerate(self.source_archives):
            self.source_archive_combo.addItem(entry.path.name, str(entry.path))
            if selected and str(entry.path) == str(selected):
                selected_index = index
        self.source_archive_combo.setCurrentIndex(selected_index)
        self.source_archive_combo.blockSignals(False)
        if selected_index >= 0:
            self._on_source_archive_changed(selected_index)
        elif self.source_archives:
            self.source_status.setText(
                f"Catálogo actualizado: {_format_integer(len(self.source_archives))} archivos ZIP disponibles. "
                "Seleccione uno para continuar."
            )
        else:
            self.source_status.setText(
                "No se encontraron archivos ZIP. Copie una descarga original en "
                "la carpeta 1_input o utilice «Importar archivo ZIP…»."
            )

    @Slot()
    def import_source_archive(self) -> None:
        """Incorpora una descarga externa al catálogo local."""

        value, _ = QFileDialog.getOpenFileName(
            self,
            "Importar descarga de Wildlife Insights",
            str(self.source_catalog_path),
            "Archivos ZIP (*.zip)",
        )
        if not value:
            return
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            imported = copy_source_archive(Path(value), self.source_catalog_path)
            self.refresh_source_archives()
            index = self.source_archive_combo.findData(str(imported))
            if index >= 0:
                self.source_archive_combo.setCurrentIndex(index)
        except Exception as exc:
            _show_dialog(self, "Importación del ZIP", str(exc), QMessageBox.Icon.Critical)
        finally:
            QApplication.restoreOverrideCursor()

    @Slot(int)
    def _on_source_archive_changed(self, index: int) -> None:
        """Invalida la preparación anterior y describe el ZIP seleccionado."""

        self.prepared_source = None
        self.raw_path.blockSignals(True)
        self.raw_path.clear()
        self.raw_path.blockSignals(False)
        if self.inspection is not None:
            self.invalidate_input()
        data = self.source_archive_combo.itemData(index) if index >= 0 else None
        entry = next((item for item in self.source_archives if str(item.path) == str(data)), None)
        if entry is None:
            self.source_status.setText("Seleccione un archivo ZIP para continuar.")
        else:
            modified = entry.modified_at.strftime("%d/%m/%Y %H:%M")
            self.source_status.setText(
                f"Seleccionado: {entry.path.name} · {_format_file_size(entry.size_bytes)} · "
                f"modificado el {modified}. Use «Validar y preparar insumo» para continuar."
            )
        if hasattr(self, "validate_button"):
            self.validate_button.setEnabled(entry is not None)
        if hasattr(self, "validation_status"):
            self.validation_status.setText("El archivo seleccionado aún no se ha preparado.")
        self._update_process_enabled()

    @Slot()
    def invalidate_input(self) -> None:
        """Invalida la revisión previa cuando cambian los insumos."""
        if self.inspection is None:
            return
        self.inspection = None
        self.selected_projects.clear()
        self.corporation_overrides.clear()
        self.project_button.setEnabled(False)
        self.project_count.setText("Seleccione y valide nuevamente el archivo ZIP")
        self.validation_status.setText("El archivo seleccionado debe validarse nuevamente.")
        self._set_override_enabled(False)
        self._update_process_enabled()

    @Slot()
    def validate_input(self) -> None:
        """Revisa las rutas y carga el catálogo disponible."""
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            source_text = self.source_archive_combo.currentData()
            if not source_text:
                raise ValueError(
                    "Seleccione en la pestaña Procesamiento de datos el archivo ZIP que desea procesar"
                )
            self.prepared_source = prepare_source_archive(
                Path(str(source_text)), self.source_initiatives_path
            )
            raw = self.prepared_source.extraction_path
            self.raw_path.blockSignals(True)
            self.raw_path.setText(str(raw))
            self.raw_path.blockSignals(False)
            shape_text = self.shape_path.text().strip()
            shape = Path(shape_text).expanduser().resolve() if shape_text else None
            gallery_text = self.gallery_source.text().strip() if hasattr(self, "gallery_source") else ""
            gallery = Path(gallery_text).expanduser().resolve() if gallery_text else None
            self.inspection = inspect_input(raw, shape, gallery)
            self.selected_projects = set(self.inspection.projects["project_id"].astype(str))
            self.corporation_overrides.clear()
            self.project_button.setEnabled(True)
            self._populate_override_controls()
            self._update_project_count()
            project_gallery_images = self.inspection.gallery_image_files - self.inspection.gallery_general_images
            self.validation_status.setText(
                f"Validación completada: {_format_integer(len(self.inspection.projects))} proyectos encontrados y "
                f"{_format_integer(self.inspection.gallery_image_files)} imágenes disponibles para la galería."
            )
            self.source_status.setText(
                f"ZIP verificado: {self.prepared_source.source_path.name} · "
                f"SHA-256 {self.prepared_source.sha256[:16]}… · "
                f"{_format_integer(self.prepared_source.csv_file_count)} archivos CSV conservados en "
                f"1_input/initiatives/{self.prepared_source.extraction_path.name}."
            )
            self._log(
                f"[FUENTE] {self.prepared_source.source_path.name} · "
                f"SHA-256 {self.prepared_source.sha256}"
            )
            self._log("[VALIDACIÓN] Archivos requeridos disponibles.")
            self._log("[VALIDACIÓN] INVENTARIO DE INSUMOS")
            self._log(f"Proyectos identificados en projects.csv: {_format_integer(len(self.inspection.projects))}")
            for name in ("projects.csv", "deployments.csv", "cameras.csv", "sequences.csv", "images_*.csv"):
                file_count = self.inspection.raw_file_counts.get(name, 0)
                record_count = self.inspection.raw_record_counts.get(name, 0)
                if file_count:
                    label = "archivo" if file_count == 1 else "archivos"
                    self._log(
                        f"{name}: {_format_integer(file_count)} {label}; "
                        f"{_format_integer(record_count)} registros."
                    )
            self._log("[VALIDACIÓN] INVENTARIO DE LA GALERÍA")
            self._log(
                f"Fotografías originales: {_format_integer(self.inspection.gallery_image_files)} en total; "
                f"{_format_integer(project_gallery_images)} asociadas a proyectos y "
                f"{_format_integer(self.inspection.gallery_general_images)} en la carpeta General."
            )
            self._log(
                f"Proyectos con fotografías: {_format_integer(self.inspection.gallery_projects_with_images)}; "
                f"proyectos sin fotografías: {_format_integer(self.inspection.gallery_projects_without_images)}."
            )
            for warning in self.inspection.warnings:
                self._log(f"[ADVERTENCIA] {warning}")
            self._update_process_enabled()
        except Exception as exc:
            self.inspection = None
            self.prepared_source = None
            self.raw_path.blockSignals(True)
            self.raw_path.clear()
            self.raw_path.blockSignals(False)
            self.validation_status.setText("La validación no fue satisfactoria")
            _show_dialog(self, "Validación de insumos", str(exc), QMessageBox.Icon.Critical)
            self._update_process_enabled()
        finally:
            QApplication.restoreOverrideCursor()

    def _populate_override_controls(self) -> None:
        self.override_project.clear()
        self.override_corporation.clear()
        if self.inspection is None:
            self._set_override_enabled(False)
            return
        for _, row in self.inspection.projects.iterrows():
            self.override_project.addItem(f"{row['project_id']} · {row['project_name']}", str(row["project_id"]))
        self.override_corporation.addItems(list(self.inspection.corporations))
        self._set_override_enabled(bool(self.inspection.corporations))

    def _set_override_enabled(self, enabled: bool) -> None:
        for widget in (self.override_project, self.override_corporation, self.override_apply, self.override_remove):
            widget.setEnabled(enabled)

    @Slot()
    def choose_projects(self) -> None:
        """Abre la selección de proyectos incluidos en la ejecución."""
        if self.inspection is None:
            return
        dialog = ProjectSelectionDialog(self.inspection.projects, self.selected_projects, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            selected = dialog.selected_ids()
            if not selected:
                _show_dialog(
                    self,
                    "Selección de proyectos",
                    "Debe seleccionar al menos un proyecto.",
                    QMessageBox.Icon.Warning,
                )
                return
            self.selected_projects = selected
            self.corporation_overrides = {project: corporation for project, corporation in self.corporation_overrides.items() if project in selected}
            self._update_project_count()
            self._update_override_status()
            self._update_process_enabled()

    def _update_project_count(self) -> None:
        if self.inspection is None:
            return
        total = len(self.inspection.projects)
        selected = len(self.selected_projects)
        suffix = "Todos los proyectos" if selected == total else "Selección personalizada"
        self.project_count.setText(f"{selected} de {total} proyectos seleccionados · {suffix}")

    @Slot()
    def apply_override(self) -> None:
        """Registra una reasignación manual de corporación."""
        project_id = self.override_project.currentData()
        corporation = self.override_corporation.currentText().strip()
        if project_id and corporation:
            self.corporation_overrides[str(project_id)] = corporation
            self._update_override_status()

    @Slot()
    def remove_override(self) -> None:
        """Retira la reasignación del proyecto seleccionado."""
        project_id = self.override_project.currentData()
        if project_id:
            self.corporation_overrides.pop(str(project_id), None)
            self._update_override_status()

    def _update_override_status(self) -> None:
        count = len(self.corporation_overrides)
        self.override_status.setText("Sin reasignaciones manuales" if count == 0 else f"{count} proyecto(s) con reasignación manual")

    def _selected_intervals(self) -> tuple[int, ...]:
        return tuple(minutes for minutes, check in self.interval_checks.items() if check.isChecked())

    def _configuration(self) -> PipelineConfig:
        if self.inspection is None:
            raise ValueError("Valide los archivos de entrada antes de iniciar el procesamiento")
        start, end = self.start_date.date(), self.end_date.date()
        all_projects = set(self.inspection.projects["project_id"].astype(str))
        selected = () if self.selected_projects == all_projects else tuple(sorted(self.selected_projects))
        shape_text = self.shape_path.text().strip()
        if self.prepared_source is None:
            raise ValueError("Valide nuevamente el archivo ZIP de entrada")
        config = PipelineConfig(
            raw_path=Path(self.raw_path.text()).expanduser().resolve(),
            output_path=Path(self.output_path.text()).expanduser().resolve(),
            reports_path=Path(self.reports_path.text()).expanduser().resolve(),
            history_path=Path(self.history_path.text()).expanduser().resolve(),
            execution_name=self.initiative.text().strip(),
            publish_active=False,
            shapefile_path=Path(shape_text).expanduser().resolve() if shape_text else None,
            initiative_name=self.initiative.text().strip(), dashboard_title=self.dashboard_title.text().strip(),
            timezone=TIMEZONE, start_date=date(start.year(), start.month(), start.day()),
            cutoff_date=date(end.year(), end.month(), end.day()), independence_minutes=self._selected_intervals(),
            selected_projects=selected, corporation_overrides=tuple(sorted(self.corporation_overrides.items())),
            source_archive_name=self.prepared_source.source_path.name,
            source_archive_sha256=self.prepared_source.sha256,
            source_archive_bytes=self.prepared_source.size_bytes,
        )
        config.validate()
        return config

    @Slot()
    def _update_process_enabled(self) -> None:
        valid_dates = self.start_date.date() <= self.end_date.date() if hasattr(self, "start_date") else False
        running = bool(
            (self.worker_thread and self.worker_thread.isRunning())
            or (self.activation_thread and self.activation_thread.isRunning())
            or (self.gallery_worker_thread and self.gallery_worker_thread.isRunning())
            or (self.package_worker_thread and self.package_worker_thread.isRunning())
            or (self.deployment_worker_thread and self.deployment_worker_thread.isRunning())
        )
        enabled = bool(
            self.inspection is not None and self.selected_projects and self._selected_intervals()
            and self.initiative.text().strip() and self.dashboard_title.text().strip()
            and self.output_path.text().strip() and self.reports_path.text().strip()
            and self.history_path.text().strip()
            and valid_dates and not running
            and not self._execution_requires_reset
        )
        if hasattr(self, "process_button"):
            self.process_button.setEnabled(enabled)
        if hasattr(self, "history_combo"):
            self._on_history_selection_changed(self.history_combo.currentIndex())
        if hasattr(self, "interval_note"):
            labels = [label for label, minutes, _ in INTERVALS if minutes in self._selected_intervals()]
            self.interval_note.setText("Se generarán: " + ", ".join(labels) if labels else "Debe seleccionar al menos una opción.")

    @Slot()
    def _update_gallery_enabled(self) -> None:
        running = bool(
            (self.worker_thread and self.worker_thread.isRunning())
            or (self.activation_thread and self.activation_thread.isRunning())
            or (self.gallery_worker_thread and self.gallery_worker_thread.isRunning())
            or (self.package_worker_thread and self.package_worker_thread.isRunning())
            or (self.deployment_worker_thread and self.deployment_worker_thread.isRunning())
        )
        source_ready = bool(getattr(self, "gallery_source", None) and self.gallery_source.text().strip())
        if hasattr(self, "gallery_button"):
            self.gallery_button.setEnabled(source_ready and not running)

    @Slot()
    def start_gallery_optimization(self) -> None:
        """Inicia la preparación independiente de la galería."""
        source = Path(self.gallery_source.text()).expanduser().resolve()
        config = GalleryConfig(
            source_root=source,
            output_root=Path(self.gallery_output.text()).expanduser().resolve(),
            reports_root=Path(self.reports_path.text()).expanduser().resolve(),
        )
        try:
            config.validate()
        except Exception as exc:
            _show_dialog(self, "Preparación de la galería", str(exc), QMessageBox.Icon.Warning)
            return
        self._invalidate_package_validation()
        self.package_status.setText(
            "La galería está cambiando. Valide nuevamente el contenido cuando finalice."
        )
        self.gallery_progress.setValue(0)
        self.last_gallery_result = None
        self.gallery_summary_button.setEnabled(False)
        self.gallery_status.setText("Revisando y optimizando las fotografías…")
        self.gallery_button.setEnabled(False)
        self.gallery_stop_button.setEnabled(True)
        self.gallery_source.setEnabled(False)
        self.gallery_worker_thread = QThread(self)
        self.gallery_worker = GalleryWorker(config)
        self.gallery_worker.moveToThread(self.gallery_worker_thread)
        self.gallery_worker_thread.started.connect(self.gallery_worker.run)
        self.gallery_worker.progress.connect(self._on_gallery_progress)
        self.gallery_worker.completed.connect(self._on_gallery_completed)
        self.gallery_worker.cancelled.connect(self._on_gallery_cancelled)
        self.gallery_worker.failed.connect(self._on_gallery_failed)
        self.gallery_worker.finished.connect(self.gallery_worker_thread.quit)
        self.gallery_worker.finished.connect(self.gallery_worker.deleteLater)
        self.gallery_worker_thread.finished.connect(self.gallery_worker_thread.deleteLater)
        self.gallery_worker_thread.finished.connect(self._on_gallery_finished)
        self.gallery_worker_thread.start()
        self._update_process_enabled()
        self._update_package_enabled()
        self._update_deployment_enabled()

    @Slot(int, int, str)
    def _on_gallery_progress(self, current: int, total: int, message: str) -> None:
        self.gallery_progress.setValue(round(current / total * 100) if total else 0)
        self.gallery_status.setText(f"{current} de {total}: {message}")

    @Slot(dict)
    def _on_gallery_completed(self, result: dict) -> None:
        self.last_gallery_result = result
        self.gallery_summary_button.setEnabled(True)
        summary = result["summary"]
        projects = self._gallery_project_catalog()
        project_rows = summarize_gallery_projects(result, projects)
        dashboard_ids = {str(project["project_id"]) for project in projects}
        data_rows = [row for row in project_rows if row["project_id"] in dashboard_ids]
        with_images = sum(1 for row in data_rows if row["images"] > 0)
        without_images = sum(1 for row in data_rows if row["images"] == 0)
        if summary.get("published"):
            self.gallery_progress.setValue(100)
            self.gallery_status.setText(
                f"Galería publicada para {_format_integer(len(data_rows))} proyectos disponibles en el dashboard: "
                f"{_format_integer(with_images)} con imágenes y {_format_integer(without_images)} sin imágenes. "
                f"{_format_integer(summary['processed'])} optimizadas y "
                f"{_format_integer(summary['skipped'])} sin cambios, porque ya estaban optimizadas."
            )
            self.package_status.setText(
                "Imágenes publicadas correctamente. Revise el dashboard en local y luego valide el paquete."
            )
        else:
            self.gallery_status.setText(
                f"No se publicó la nueva galería: {summary['failed']} archivo(s) requieren revisión. "
                "La versión anterior permanece disponible."
            )
            self.package_status.setText(
                "La galería nueva no fue publicada. Revise los archivos con error antes de validar el paquete."
            )
        GallerySummaryDialog(result, projects, self, self._known_project_names()).exec()

    def _known_project_names(self) -> dict[str, str]:
        """Reúne nombres de proyectos que existen en los insumos aunque no estén publicados."""
        names: dict[str, str] = {}
        if self.inspection is not None and "project_name" in self.inspection.projects:
            for project_id, name in zip(
                self.inspection.projects["project_id"], self.inspection.projects["project_name"]
            ):
                if pd.notna(name) and str(name).strip():
                    names[str(project_id).strip()] = str(name).strip()
        excluded = (self.last_result or {}).get("excluded_project_summary") or []
        if not excluded:
            summary_path = (
                Path(self.reports_path.text()).expanduser().resolve() / "excluded_project_summary.csv"
            )
            if summary_path.is_file():
                try:
                    excluded = pd.read_csv(summary_path, sep=";", dtype={"project_id": "string"}).to_dict(orient="records")
                except (OSError, ValueError):
                    excluded = []
        for item in excluded:
            project_id = str(item.get("project_id", "")).strip()
            name = str(item.get("proyecto", "")).strip()
            if project_id and name and name.casefold() not in {"nan", "sin nombre"}:
                names.setdefault(project_id, name)
        return names

    def _gallery_project_catalog(self) -> list[dict]:
        """Obtiene los proyectos realmente disponibles en la publicación del dashboard."""
        if self.last_result and self.last_result.get("project_summary"):
            return [
                {
                    "project_id": str(item.get("project_id", "")),
                    "project_name": str(item.get("proyecto", "Sin nombre")),
                    "corporation": str(item.get("corporacion", "Sin asignación")),
                }
                for item in self.last_result["project_summary"]
            ]
        published = Path(self.output_path.text()).expanduser().resolve() / "validated_data" / "dim_project.parquet"
        if published.is_file():
            frame = pd.read_parquet(published)
            short_name = frame.get("project_short_name", pd.Series(index=frame.index, dtype="string"))
            if "project_name" in frame:
                short_name = short_name.fillna(frame["project_name"])
            corporations = frame.get("Corporacion", pd.Series("Sin asignación", index=frame.index))
            return [
                {
                    "project_id": str(project_id),
                    "project_name": str(project_name) if pd.notna(project_name) else "Sin nombre",
                    "corporation": str(corporation) if pd.notna(corporation) else "Sin asignación",
                }
                for project_id, project_name, corporation in zip(
                    frame["project_id"], short_name, corporations
                )
            ]
        return (
            self.inspection.projects.to_dict(orient="records")
            if self.inspection is not None
            else []
        )

    @Slot()
    def open_gallery_summary(self) -> None:
        """Vuelve a abrir el resultado detallado de la última optimización."""
        if self.last_gallery_result is None:
            return
        projects = self._gallery_project_catalog()
        GallerySummaryDialog(self.last_gallery_result, projects, self, self._known_project_names()).exec()

    @Slot()
    def stop_gallery_optimization(self) -> None:
        """Solicita detener la preparación de la galería."""
        if (
            self.gallery_worker is None
            or self.gallery_worker_thread is None
            or not self.gallery_worker_thread.isRunning()
        ):
            return
        self.gallery_worker.cancel()
        self.gallery_stop_button.setEnabled(False)
        self.gallery_status.setText(
            "Deteniendo de forma segura… La galería publicada continuará sin cambios."
        )

    @Slot()
    def _on_gallery_cancelled(self) -> None:
        self.gallery_status.setText(
            "Optimización detenida. La galería publicada se conservó sin cambios."
        )

    @Slot(str)
    def _on_gallery_failed(self, detail: str) -> None:
        last_line = next((line.strip() for line in reversed(detail.splitlines()) if line.strip()), "Error no identificado")
        self.gallery_status.setText(f"No fue posible preparar la galería: {last_line}")
        _show_dialog(
            self,
            "Preparación de la galería",
            "La operación no pudo completarse. Los archivos publicados previamente se conservaron. "
            f"Detalle: {last_line}",
            QMessageBox.Icon.Critical,
        )

    @Slot()
    def _on_gallery_finished(self) -> None:
        self.gallery_worker_thread = None
        self.gallery_worker = None
        self.gallery_stop_button.setEnabled(False)
        self.gallery_source.setEnabled(True)
        self._update_gallery_enabled()
        self._update_process_enabled()
        self._update_package_enabled()
        self._update_deployment_enabled()

    @Slot()
    def open_gallery_source(self) -> None:
        """Abre la carpeta configurada para imágenes originales."""
        path = Path(self.gallery_source.text()).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        os.startfile(path)  # type: ignore[attr-defined]

    def _active_package_source(self) -> tuple[str, dict]:
        """Vincula la etiqueta del histórico al manifiesto que usa el dashboard local."""

        manifest_path = Path(self.output_path.text()).expanduser().resolve() / "manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return "", {}
        if not isinstance(manifest, dict) or manifest.get("status") != "approved" or not manifest.get("run_id"):
            return "", {}
        active_entry = next(
            (entry for entry in self.history_catalog.executions if entry.execution_id == manifest["run_id"]),
            None,
        )
        name = str(
            (active_entry.display_name if active_entry else "")
            or manifest.get("execution_name")
            or manifest.get("initiative_name")
            or manifest.get("dashboard_title")
            or "Red OTUS"
        ).strip()
        return name, manifest

    def _refresh_active_package_summary(self) -> None:
        name, manifest = self._active_package_source()
        self.package_active_summary.setText(
            f"Activo en local: {_publication_identity(name, publication_data_context(manifest))}"
            if manifest else "No se encontró una publicación local aprobada."
        )
        self.package_active_details_button.setEnabled(bool(manifest))
        if self.package_validation and (
            self.package_validation["run_id"] != manifest.get("run_id")
            or self.package_validation["publication_name"] != name
        ):
            self._invalidate_package_validation()

    @Slot()
    def _show_local_package_details(self) -> None:
        name, manifest = self._active_package_source()
        if not manifest:
            self._refresh_active_package_summary()
            return
        _show_deployment_dialog(
            self,
            "Datos activos en el dashboard local",
            f"{_publication_details(name, publication_data_context(manifest))}\n\n"
            "El tamaño de los Parquet corresponde a los archivos de datos procesados. "
            "El ZIP también incluye la galería publicada y los archivos de control. "
            "Puede incluir los límites geográficos si marca esa opción.",
        )

    def _package_config(self) -> UpdatePackageConfig:
        spatial = self.root_path / "dashboard" / "spatial"
        name, manifest = self._active_package_source()
        if not manifest:
            raise ValueError("Active un conjunto de datos aprobado en Publicación y galería")
        return UpdatePackageConfig(
            data_root=Path(self.output_path.text()).expanduser().resolve(),
            favorites_root=Path(self.gallery_output.text()).expanduser().resolve(),
            output_dir=Path(self.package_output.text()).expanduser().resolve(),
            spatial_root=spatial.resolve() if self.package_include_spatial.isChecked() else None,
            publication_name=name,
            expected_run_id=manifest["run_id"],
        )

    @Slot()
    def _invalidate_package_validation(self) -> None:
        """Exige una nueva validación cuando cambia algún componente del paquete."""
        self.package_validation = None
        if hasattr(self, "package_approval"):
            self.package_approval.setChecked(False)
        if hasattr(self, "package_status"):
            self.package_status.setText(
                "El contenido cambió o aún no se ha validado. Ejecute 'Validar contenido'."
            )
        self._update_package_enabled()

    @Slot()
    def validate_package_content(self) -> None:
        """Comprueba los manifiestos y presenta el contenido que será empaquetado."""
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            self.refresh_history_catalog()
            config = self._package_config()
            summary = {**inspect_update_sources(config), "publication_name": config.publication_name}
            self.package_validation = summary
            spatial = (
                "incluye límites geográficos"
                if summary["include_spatial"]
                else "conserva los límites vigentes"
            )
            self.package_status.setText(
                f"Contenido validado · {_format_integer(summary['favorite_count'])} fotografías · {spatial}."
            )
        except Exception as exc:
            self.package_validation = None
            self.package_status.setText("La validación del paquete no fue satisfactoria.")
            _show_dialog(self, "Validación del paquete", str(exc), QMessageBox.Icon.Critical)
        finally:
            QApplication.restoreOverrideCursor()
            self._update_package_enabled()

    @Slot()
    def _update_package_enabled(self) -> None:
        if not hasattr(self, "package_validate_button"):
            return
        running = bool(
            (self.worker_thread and self.worker_thread.isRunning())
            or (self.activation_thread and self.activation_thread.isRunning())
            or (self.gallery_worker_thread and self.gallery_worker_thread.isRunning())
            or (self.package_worker_thread and self.package_worker_thread.isRunning())
            or (self.deployment_worker_thread and self.deployment_worker_thread.isRunning())
        )
        has_destination = bool(self.package_output.text().strip())
        self.package_validate_button.setEnabled(has_destination and not running)
        self.package_create_button.setEnabled(
            bool(self.package_validation)
            and self.package_approval.isChecked()
            and has_destination
            and not running
        )
        self.package_include_spatial.setEnabled(not running)
        self.package_approval.setEnabled(not running)

    @Slot()
    def start_packaging(self) -> None:
        """Inicia la creación manual del paquete previamente aprobado."""
        if not self.package_validation or not self.package_approval.isChecked():
            _show_dialog(
                self,
                "Preparación del paquete",
                "Valide el contenido y confirme la revisión local antes de continuar.",
                QMessageBox.Icon.Warning,
            )
            return
        try:
            config = self._package_config()
            if (
                config.expected_run_id != self.package_validation["run_id"]
                or config.publication_name != self.package_validation["publication_name"]
            ):
                raise ValueError("Cambió la publicación activa. Valide nuevamente el contenido.")
        except ValueError as exc:
            self._refresh_active_package_summary()
            self._invalidate_package_validation()
            _show_deployment_dialog(self, "Preparación del paquete", str(exc))
            return
        self.last_package = None
        self.package_progress.setValue(0)
        self.package_status.setText("Preparando el paquete de actualización…")
        self.package_open_button.setEnabled(False)
        self.package_copy_button.setEnabled(False)
        self.package_stop_button.setEnabled(True)
        self.package_worker_thread = QThread(self)
        self.package_worker = PackageWorker(config)
        self.package_worker.moveToThread(self.package_worker_thread)
        self.package_worker_thread.started.connect(self.package_worker.run)
        self.package_worker.progress.connect(self._on_package_progress)
        self.package_worker.completed.connect(self._on_package_completed)
        self.package_worker.cancelled.connect(self._on_package_cancelled)
        self.package_worker.failed.connect(self._on_package_failed)
        self.package_worker.finished.connect(self.package_worker_thread.quit)
        self.package_worker.finished.connect(self.package_worker.deleteLater)
        self.package_worker_thread.finished.connect(self.package_worker_thread.deleteLater)
        self.package_worker_thread.finished.connect(self._on_package_finished)
        self.package_worker_thread.start()
        self._update_process_enabled()
        self._update_gallery_enabled()
        self._update_package_enabled()
        self._update_deployment_enabled()

    @Slot(int, int, str)
    def _on_package_progress(self, current: int, total: int, message: str) -> None:
        self.package_progress.setValue(round(current / total * 100) if total else 0)
        self.package_status.setText(message)

    @Slot(dict)
    def _on_package_completed(self, result: dict) -> None:
        self.last_package = result
        package_path = str(result["package_path"])
        if self.server_package.text() == package_path:
            self._refresh_server_package_summary()
        else:
            self.server_package.setText(package_path)
        self.package_progress.setValue(100)
        self.package_status.setText(
            f"ZIP listo para transferir · Tamaño total: {_format_file_size(result['size_bytes'])} · SHA-256 generado."
        )
        self.package_open_button.setEnabled(True)
        self.package_copy_button.setEnabled(True)
        self._update_deployment_enabled()

    @Slot()
    def stop_packaging(self) -> None:
        if (
            self.package_worker is None
            or self.package_worker_thread is None
            or not self.package_worker_thread.isRunning()
        ):
            return
        self.package_worker.cancel()
        self.package_stop_button.setEnabled(False)
        self.package_status.setText("Deteniendo de forma segura…")

    @Slot()
    def _on_package_cancelled(self) -> None:
        self.package_status.setText(
            "Empaquetado detenido. No se publicaron archivos finales incompletos."
        )

    @Slot(str)
    def _on_package_failed(self, detail: str) -> None:
        last_line = next(
            (line.strip() for line in reversed(detail.splitlines()) if line.strip()),
            "Error no identificado",
        )
        self.package_status.setText(f"No fue posible crear el paquete: {last_line}")
        _show_dialog(
            self,
            "Empaquetado no completado",
            "No se generó una actualización publicable. "
            f"Revise el contenido y vuelva a intentarlo. Detalle: {last_line}",
            QMessageBox.Icon.Critical,
        )

    @Slot()
    def _on_package_finished(self) -> None:
        self.package_worker_thread = None
        self.package_worker = None
        self.package_stop_button.setEnabled(False)
        self._update_process_enabled()
        self._update_gallery_enabled()
        self._update_package_enabled()
        self._update_deployment_enabled()
        if self.last_package:
            self.package_open_button.setEnabled(True)
            self.package_copy_button.setEnabled(True)

    @Slot()
    def open_package_folder(self) -> None:
        if self.last_package:
            os.startfile(Path(self.last_package["package_path"]).parent)  # type: ignore[attr-defined]

    @Slot()
    def copy_package_summary(self) -> None:
        if not self.last_package:
            return
        result = self.last_package
        summary = (
            f"{_publication_details(result['publication_name'], result['data_context'])}\n"
            f"Paquete creado: {_format_server_datetime(result['created_at_utc'])}\n"
            f"Fotografías de galería: {result['favorite_count']}\n"
            f"Incluye límites geográficos: {'Sí' if result['include_spatial'] else 'No'}\n"
            f"ZIP: {result['package_path']}\n"
            f"Archivo de verificación: {result['checksum_path']}\n"
            f"SHA-256: {result['sha256']}"
        )
        QApplication.clipboard().setText(summary)
        self.package_status.setText("Resumen copiado al portapapeles.")

    def _audit_dir(self) -> Path:
        return self.root_path / "internal_deployment" / "logs"

    def _server_identity_key(self) -> str:
        endpoint = f"{self.server_host.text().strip().casefold()}:{self.server_port.text().strip()}"
        digest = hashlib.sha256(endpoint.encode("utf-8")).hexdigest()[:20]
        return f"server_identities/{digest}"

    def _stored_server_fingerprint(self) -> str:
        if not self.server_host.text().strip() or not self.server_port.text().strip():
            return ""
        return str(self.settings.value(self._server_identity_key(), ""))

    def _store_server_fingerprint(self, fingerprint: str) -> None:
        self.settings.setValue(self._server_identity_key(), fingerprint)

    @Slot()
    def _refresh_server_identity_status(self) -> None:
        if not hasattr(self, "server_identity_status"):
            return
        if self._stored_server_fingerprint():
            self.server_identity_status.setText(
                "Identidad SSH registrada para este servidor. Un cambio posterior bloqueará la conexión. "
                "La contraseña no se guarda."
            )
        else:
            self.server_identity_status.setText(
                "La identidad SSH se verificará automáticamente en la primera conexión y se recordará en este equipo. "
                "La contraseña no se guarda."
            )

    def _server_profile(self, require_fingerprint: bool = True) -> ServerProfile:
        try:
            port = int(self.server_port.text().strip())
        except ValueError as exc:
            raise ValueError("El puerto SSH debe ser un número entero") from exc
        profile = ServerProfile(
            host=self.server_host.text().strip(),
            port=port,
            username=self.server_user.text().strip(),
            fingerprint=self._stored_server_fingerprint(),
        )
        profile.validate(require_fingerprint=require_fingerprint)
        return profile

    def _server_authentication(self) -> Authentication:
        authentication = Authentication(password=self.server_password.text() or None)
        authentication.validate()
        return authentication

    def _latest_managed_package(self) -> Path | None:
        """Localiza el paquete vigente en la carpeta institucional fija."""

        package_dir = self.root_path / "internal_deployment" / "packages"
        if not package_dir.is_dir():
            return None
        candidates = [
            path
            for path in package_dir.glob("red-otus-update-*.zip")
            if path.is_file() and path.with_suffix(path.suffix + ".sha256").is_file()
        ]
        return max(candidates, key=lambda path: path.stat().st_mtime, default=None)

    @Slot()
    def _refresh_server_package_summary(self) -> None:
        if not hasattr(self, "server_package_summary"):
            return
        self.server_package_info = None
        self.server_package_details_button.setEnabled(False)
        text = self.server_package.text().strip()
        if not text or not Path(text).expanduser().is_file():
            available = self._latest_managed_package()
            self.server_package.blockSignals(True)
            self.server_package.setText(str(available) if available else "")
            self.server_package.blockSignals(False)
            text = self.server_package.text().strip()
        if not text:
            self.server_package_summary.setText(
                "Genere el paquete vigente en esta pestaña; se seleccionará automáticamente para el despliegue."
            )
            return
        try:
            info = inspect_update_package(Path(text))
            _, manifest = self._active_package_source()
            different_run = bool(
                manifest and info.source_run_id and manifest["run_id"] != info.source_run_id
            )
            self.server_package_summary.setText(
                f"{_publication_identity(info.publication_name, info.data_context, info.cutoff_date)}"
                f" · ZIP completo: {_format_file_size(info.size_bytes)}"
                + ("\nEl ZIP corresponde a otro conjunto. Para enviar el activo en local, cree un ZIP nuevo."
                   if different_run else "")
            )
            self.server_package_info = info
            self.server_package_details_button.setEnabled(True)
        except Exception as exc:
            self.server_package_summary.setText(f"Paquete pendiente de validación: {exc}")

    @Slot()
    def _show_server_package_details(self) -> None:
        info = self.server_package_info
        if info is None:
            return
        components = info.compressed_component_bytes
        sizes = [
            f"Datos y su manifiesto: {_format_file_size(components.get('data', 0))}",
            f"Galería y su manifiesto: {_format_file_size(components.get('favorites', 0))}",
        ]
        if "spatial" in info.components:
            sizes.append(f"Límites geográficos: {_format_file_size(components.get('spatial', 0))}")
        listed_bytes = sum(components.get(key, 0) for key in ("data", "favorites", "spatial"))
        sizes.append(f"Otros archivos y estructura del ZIP: {_format_file_size(info.size_bytes - listed_bytes)}")
        sizes.append(f"Total del ZIP: {_format_file_size(info.size_bytes)}")
        size_details = "\n".join(sizes)
        spatial = "Incluye límites geográficos." if "spatial" in info.components else "Conserva los límites vigentes en el servidor."
        _show_deployment_dialog(
            self,
            "Detalles del ZIP seleccionado",
            f"{_publication_details(info.publication_name, info.data_context, info.cutoff_date)}\n"
            f"Empaquetado: {_format_server_datetime(info.created_at_utc)}\n"
            f"Fotografías de galería: {_format_integer(info.favorite_count)}. {spatial}\n\n"
            f"TAMAÑOS DENTRO DEL ZIP (COMPRIMIDOS)\n{size_details}\n\n"
            f"ZIP: {info.package_path.name}\n"
            f"Archivo de verificación: {info.checksum_path.name}",
        )

    @Slot()
    def _invalidate_server_check(self) -> None:
        self.server_connection_verified = False
        if hasattr(self, "server_status") and not (
            self.deployment_worker_thread and self.deployment_worker_thread.isRunning()
        ):
            self.server_status.setText("El perfil cambió. Compruebe nuevamente la conexión.")
        self._update_deployment_enabled()

    @Slot()
    def _update_deployment_enabled(self) -> None:
        if not hasattr(self, "server_check_button"):
            return
        running = bool(
            (self.worker_thread and self.worker_thread.isRunning())
            or (self.activation_thread and self.activation_thread.isRunning())
            or (self.gallery_worker_thread and self.gallery_worker_thread.isRunning())
            or (self.package_worker_thread and self.package_worker_thread.isRunning())
            or (self.deployment_worker_thread and self.deployment_worker_thread.isRunning())
        )
        endpoint_ready = bool(
            self.server_host.text().strip()
            and self.server_port.text().strip()
            and self.server_user.text().strip()
        )
        auth_ready = bool(self.server_password.text())
        package_text = self.server_package.text().strip()
        package_ready = bool(
            package_text and Path(package_text).expanduser().is_file()
        )
        self.server_check_button.setEnabled(
            endpoint_ready and auth_ready and not running
        )
        self.server_deploy_button.setEnabled(
            self.server_connection_verified and package_ready and not running
        )
        self.server_rollback_button.setEnabled(self.server_connection_verified and not running)
        self.server_active_details_button.setEnabled(
            self.server_connection_verified and bool(self.last_server_result) and not running
        )
        self.server_stop_button.setEnabled(
            bool(self.deployment_worker_thread and self.deployment_worker_thread.isRunning())
            and not getattr(self, "server_activation_started", False)
        )
        for widget in (
            self.server_host,
            self.server_port,
            self.server_user,
            self.server_password,
        ):
            widget.setEnabled(not running)

    def _save_server_profile(self, profile: ServerProfile) -> None:
        self.settings.setValue("server_host", profile.host)
        self.settings.setValue("server_port", str(profile.port))
        self.settings.setValue("server_user", profile.username)

    @Slot(str)
    def start_server_operation(self, action: str) -> None:
        if self.deployment_worker_thread and self.deployment_worker_thread.isRunning():
            return
        try:
            profile = self._server_profile(require_fingerprint=False)
            if action == "check" and not profile.fingerprint:
                action = "fingerprint"
            elif action != "fingerprint" and not profile.fingerprint:
                raise ValueError("Compruebe la conexión antes de continuar")
            authentication = None if action == "fingerprint" else self._server_authentication()
            package_path: Path | None = None
            if action == "deploy":
                if not self.server_connection_verified:
                    raise ValueError("Compruebe nuevamente la conexión antes de publicar")
                package_path = Path(self.server_package.text().strip()).expanduser().resolve()
                info = inspect_update_package(package_path)
                current = self.last_server_result or {}
                current_release = current.get("active_release") or current.get("release_id")
                metadata = current.get("release_metadata") or {}
                current_activated_at = (
                    current.get("active_release_activated_at") or current.get("release_activated_at")
                )
                comparison = (
                    "El identificador coincide con el de la versión activa. El servidor comprobará "
                    "que se trate del mismo paquete y verificará la respuesta del dashboard."
                    if current_release == info.release_id
                    else "Si se confirma la activación, la versión actual quedará disponible para reactivarla."
                )
                if info.source_run_id and info.source_run_id == metadata.get("source_run_id"):
                    comparison += "\nAmbos paquetes se basan en el mismo resultado de procesamiento de datos."
                if info.source_run_id and metadata.get("source_run_id") and info.source_run_id != metadata["source_run_id"]:
                    comparison += "\nEl ZIP contiene un resultado de procesamiento distinto del activo en el servidor."
                _, local_manifest = self._active_package_source()
                if local_manifest and info.source_run_id and info.source_run_id != local_manifest["run_id"]:
                    comparison += "\nEl ZIP también es distinto del conjunto activo en el dashboard local."
                current_details = _publication_details(
                    metadata.get("publication_name", ""), metadata.get("data_context") or {}, metadata.get("cutoff_date")
                )
                if not _show_deployment_dialog(
                    self,
                    "Confirmar actualización",
                    "DATOS ACTIVOS EN EL SERVIDOR\n"
                    f"{current_details}\n"
                    f"Activados: {_format_server_datetime(current_activated_at)}\n\n"
                    "PAQUETE SELECCIONADO\n"
                    f"{_publication_details(info.publication_name, info.data_context, info.cutoff_date)}\n"
                    f"Paquete creado: {_format_server_datetime(info.created_at_utc)}\n"
                    f"Fotografías de galería: {info.favorite_count}\n"
                    f"ZIP: {info.package_path.name}\n\n"
                    f"{comparison}",
                    confirm=True,
                ):
                    return
            elif action == "rollback":
                if not self.server_connection_verified:
                    raise ValueError("Compruebe nuevamente la conexión antes de revertir")
                confirmation = _show_deployment_dialog(
                    self,
                    "Confirmar reversión",
                    f"{self._server_active_details(self.last_server_result or {})}\n\n"
                    "El servidor restaurará su versión anterior y reiniciará el dashboard. "
                    "La operación usa los archivos que ya están instalados en el servidor.",
                    confirm=True,
                )
                if not confirmation:
                    return
            self._save_server_profile(profile)
        except Exception as exc:
            _show_deployment_dialog(self, "Publicación en servidor", str(exc))
            return

        self.server_current_action = action
        self.server_activation_started = False
        self.server_progress.setRange(0, 100)
        self.server_progress.setValue(0)
        self.server_log.clear()
        labels = {
            "fingerprint": "Consultando identidad SSH…",
            "check": "Comprobando el entorno remoto…",
            "deploy": "Preparando la publicación institucional…",
            "rollback": "Preparando la reversión…",
        }
        self.server_status.setText(labels[action])
        self.deployment_worker_thread = QThread(self)
        self.deployment_worker = DeploymentWorker(
            action,
            profile,
            authentication,
            package_path,
            self._audit_dir(),
        )
        self.deployment_worker.moveToThread(self.deployment_worker_thread)
        self.deployment_worker_thread.started.connect(self.deployment_worker.run)
        self.deployment_worker.progress.connect(self._on_server_progress)
        self.deployment_worker.log.connect(self.server_log.appendPlainText)
        self.deployment_worker.completed.connect(self._on_server_completed)
        self.deployment_worker.cancelled.connect(self._on_server_cancelled)
        self.deployment_worker.failed.connect(self._on_server_failed)
        self.deployment_worker.finished.connect(self.deployment_worker_thread.quit)
        self.deployment_worker.finished.connect(self.deployment_worker.deleteLater)
        self.deployment_worker_thread.finished.connect(self.deployment_worker_thread.deleteLater)
        self.deployment_worker_thread.finished.connect(self._on_server_finished)
        self.deployment_worker_thread.start()
        self._update_process_enabled()
        self._update_gallery_enabled()
        self._update_package_enabled()
        self._update_deployment_enabled()

    @Slot(int, int, str)
    def _on_server_progress(self, current: int, total: int, message: str) -> None:
        if total:
            self.server_progress.setRange(0, 100)
            self.server_progress.setValue(round(current / total * 100))
        else:
            self.server_activation_started = True
            self.server_stop_button.setEnabled(False)
            self.server_progress.setRange(0, 0)
        self.server_status.setText(message)

    @Slot(dict)
    def _on_server_completed(self, result: dict) -> None:
        self.last_server_result = result
        action = result.get("action")
        if action == "fingerprint":
            self.pending_server_fingerprint = str(result["fingerprint"])
            self.server_status.setText("Identidad SSH recibida. Preparando confirmación…")
            return
        if action == "check":
            status = "Conexión verificada."
        else:
            if action == "rollback":
                message = "Reversión completada"
            else:
                message = {
                    "already_active": "El ZIP ya estaba activo",
                    "reactivated": "Reactivación completada",
                }.get(result.get("outcome"), "Actualización completada")
            status = f"{message} · HTTP {result['http_status']}."
        self.server_connection_verified = True
        self.server_progress.setRange(0, 100)
        self.server_progress.setValue(100)
        metadata = result.get("release_metadata") or {}
        identity = _publication_identity(
            metadata.get("publication_name", ""), metadata.get("data_context") or {}, metadata.get("cutoff_date")
        )
        self.server_status.setText(f"{status} Activo en el servidor: {identity}.")
        self._update_deployment_enabled()

    @Slot()
    def _show_server_active_details(self) -> None:
        if self.server_connection_verified and self.last_server_result:
            result = self.last_server_result
            details = self._server_active_details(result)
            disk = result.get("disk_available_bytes")
            if isinstance(disk, int):
                details += f"\nEspacio disponible: {_format_file_size(disk)}"
            _show_deployment_dialog(self, "Datos activos en el servidor", details)

    @staticmethod
    def _server_active_details(result: dict) -> str:
        metadata = result.get("release_metadata") or {}
        name = metadata.get("publication_name") or result.get("active_release") or result.get("release_id")
        activated_at = result.get("active_release_activated_at") or result.get("release_activated_at")
        return (
            "DATOS ACTIVOS EN EL SERVIDOR\n"
            f"{_publication_details(name, metadata.get('data_context') or {}, metadata.get('cutoff_date'))}\n"
            f"Activados: {_format_server_datetime(activated_at)}"
        )
    @Slot()
    def stop_server_operation(self) -> None:
        if self.deployment_worker is not None and not self.server_activation_started:
            self.deployment_worker.cancel()
            self.server_stop_button.setEnabled(False)
            self.server_status.setText("Deteniendo de forma segura…")

    @Slot()
    def _on_server_cancelled(self) -> None:
        self.pending_server_fingerprint = None
        self.server_connection_verified = False
        self.server_progress.setRange(0, 100)
        self.server_progress.setValue(0)
        self.server_status.setText(
            "Seguimiento detenido. Si la activación remota ya había comenzado, "
            "compruebe nuevamente la conexión para confirmar la release activa."
        )

    @Slot(str)
    def _on_server_failed(self, detail: str) -> None:
        self.pending_server_fingerprint = None
        last_line = next(
            (line.strip() for line in reversed(detail.splitlines()) if line.strip()),
            "Error no identificado",
        )
        self.server_connection_verified = False
        self.server_progress.setRange(0, 100)
        self.server_progress.setValue(0)
        self.server_status.setText(f"La operación no se completó: {last_line}")
        _show_deployment_dialog(
            self,
            "Operación en servidor no completada",
            "Compruebe nuevamente la conexión para verificar qué versión quedó activa. "
            "El registro de operación conserva el detalle técnico.\n\n"
            f"Detalle: {last_line}",
        )

    @Slot()
    def _on_server_finished(self) -> None:
        self.deployment_worker_thread = None
        self.deployment_worker = None
        self._update_process_enabled()
        self._update_gallery_enabled()
        self._update_package_enabled()
        self._update_deployment_enabled()
        fingerprint = self.pending_server_fingerprint
        self.pending_server_fingerprint = None
        if fingerprint:
            confirmation = _show_dialog(
                self,
                "Confirmar servidor",
                f"Servidor: {self.server_host.text().strip()}:{self.server_port.text().strip()}\n\n"
                "La aplicación verificará y recordará la identidad de este servidor para proteger "
                "las próximas conexiones. ¿Desea continuar?",
                QMessageBox.Icon.Question,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if confirmation == QMessageBox.StandardButton.Yes:
                self._store_server_fingerprint(fingerprint)
                self._refresh_server_identity_status()
                self.server_status.setText("Identidad confirmada. Comprobando el entorno remoto…")
                QTimer.singleShot(0, lambda: self.start_server_operation("check"))
            else:
                self.server_status.setText(
                    "Identidad no confirmada. La conexión permanecerá bloqueada."
                )

    @Slot()
    def open_audit_folder(self) -> None:
        path = self._audit_dir()
        path.mkdir(parents=True, exist_ok=True)
        os.startfile(path)  # type: ignore[attr-defined]

    @Slot()
    def start_processing(self) -> None:
        """Inicia el procesamiento con la configuración validada."""
        try:
            config = self._configuration()
        except Exception as exc:
            _show_dialog(self, "Configuración", str(exc), QMessageBox.Icon.Critical)
            return
        if config.publish_active:
            self._invalidate_package_validation()
            self.package_status.setText(
                "Los datos activos están cambiando. Valide nuevamente el contenido cuando finalice."
            )
        self.last_result = None
        self._execution_requires_reset = True
        self._logged_stages.clear()
        self.console.clear()
        self.excluded_projects_table.setRowCount(0)
        self.excluded_projects_empty.setVisible(False)
        self.excluded_projects_table.setVisible(True)
        self.project_summary_table.setRowCount(0)
        self.tabs.setCurrentIndex(0)
        self._set_result_tabs_enabled(False)
        self.progress.setValue(0)
        self.open_history_button.setEnabled(False)
        self.open_report_button.setEnabled(False)
        self.clear_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.source_card.setEnabled(False)
        self.paths_card.setEnabled(False)
        self.parameters_card.setEnabled(False)
        self.gallery_card.setEnabled(False)
        self.status.setText("Iniciando procesamiento…")
        self._log("RED OTUS · PROCESAMIENTO 2026")
        self._log(f"Periodo solicitado: {config.start_date.isoformat()} a {config.cutoff_date.isoformat()}")
        self._log(f"Iniciativa y nombre del resultado: {config.execution_name}")
        self._log(f"Proyectos: {len(self.selected_projects):,}")
        self._log("Intervalos: " + ", ".join("sin filtro" if value == 0 else f"{value} min" for value in config.independence_minutes))
        if config.corporation_overrides:
            self._log(f"Reasignaciones manuales de corporación: {len(config.corporation_overrides)}")
        self.worker_thread = QThread(self)
        self.worker = PipelineWorker(config)
        self.worker.moveToThread(self.worker_thread)
        self.worker_thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._on_progress)
        self.worker.completed.connect(self._on_completed)
        self.worker.cancelled.connect(self._on_cancelled)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self.worker_thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.worker_thread.finished.connect(self.worker_thread.deleteLater)
        self.worker_thread.finished.connect(self._on_worker_finished)
        self.worker_thread.start()
        self._update_process_enabled()
        self._update_package_enabled()
        self._update_deployment_enabled()

    @Slot()
    def stop_processing(self) -> None:
        """Solicita detener el procesamiento activo."""
        if self.worker is None or self.worker_thread is None or not self.worker_thread.isRunning():
            return
        self.worker.cancel()
        self.stop_button.setEnabled(False)
        self.status.setText("Deteniendo el procesamiento de forma segura…")
        self._log("Cancelación solicitada. Se conservará la publicación anterior.")

    @Slot()
    def clear_execution(self) -> None:
        """Restablece el estado visible de la ejecución."""
        if self.worker_thread and self.worker_thread.isRunning():
            return
        self._execution_requires_reset = False
        self.last_result = None
        self._logged_stages.clear()
        self.console.clear()
        self.excluded_projects_table.setRowCount(0)
        self.excluded_projects_empty.setVisible(False)
        self.excluded_projects_table.setVisible(True)
        self.project_summary_table.setRowCount(0)
        self.tabs.setCurrentIndex(0)
        self._set_result_tabs_enabled(False)
        self.progress.setValue(0)
        self.status.setText("Revise los parámetros y ejecute un nuevo procesamiento.")
        self.open_history_button.setEnabled(False)
        self.open_report_button.setEnabled(False)
        self.stop_button.setEnabled(False)
        self.clear_button.setEnabled(False)
        self.source_card.setEnabled(True)
        self.paths_card.setEnabled(True)
        self.parameters_card.setEnabled(True)
        self.gallery_card.setEnabled(True)
        self.project_button.setEnabled(self.inspection is not None)
        self._populate_override_controls()
        self._update_process_enabled()

    @Slot(str, float, str)
    def _on_progress(self, stage: str, value: float, message: str) -> None:
        self.progress.setValue(round(value * 100))
        self.status.setText(message)
        stage_messages = {
            "bronze": "Lectura y consolidación de los archivos de entrada.",
            "silver": "Validación, limpieza y normalización de los datos.",
            "gold": "Cálculo de los productos requeridos por el dashboard.",
            "publish": "Validación y conservación segura del resultado histórico.",
            "done": "Ejecución completada correctamente.",
        }
        if stage not in self._logged_stages:
            self._logged_stages.add(stage)
            self._log(stage_messages.get(stage, message))

    @Slot(dict)
    def _on_completed(self, result: dict) -> None:
        self.last_result = result
        self.progress.setValue(100)
        outcome = result.get("project_outcome", {})
        self.status.setText(
            "Procesamiento finalizado: "
            f"{_format_integer(outcome.get('published', 0))} proyectos disponibles en el resultado y "
            f"{_format_integer(outcome.get('excluded', 0))} excluidos. Pendiente de activación."
        )
        historical_path = result.get("historical_path")
        self.open_history_button.setEnabled(bool(historical_path and Path(historical_path).is_dir()))
        self.open_report_button.setEnabled(Path(result["quality_report_path"]).is_file())
        self._render_result(result)
        self._set_result_tabs_enabled(True)
        self.refresh_history_catalog()
        if historical_path:
            historical_index = self.history_combo.findData(str(Path(historical_path)))
            if historical_index >= 0:
                self.history_combo.setCurrentIndex(historical_index)

    @Slot()
    def _on_cancelled(self) -> None:
        self.status.setText("Procesamiento detenido. La publicación anterior se conservó sin cambios.")
        self._log(
            "Procesamiento detenido de forma segura. Use 'Preparar una nueva ejecución' para continuar."
        )

    @Slot(str)
    def _on_failed(self, detail: str) -> None:
        last_line = next((line.strip() for line in reversed(detail.splitlines()) if line.strip()), "Error no identificado")
        self._log(f"La ejecución no pudo completarse: {last_line}")
        self.status.setText("El procesamiento no finalizó. La publicación anterior se conservó sin cambios.")
        if "WinError 5" in detail or "PermissionError" in detail or "Acceso denegado" in detail:
            message = (
                "Windows mantuvo temporalmente ocupada una carpeta de trabajo y no permitió conservar el nuevo "
                "resultado. La publicación activa se mantuvo sin cambios. Cierre cualquier ventana del Explorador "
                "o reporte que esté usando esas rutas y vuelva a intentarlo."
            )
        else:
            message = (
                "No fue posible completar la ejecución. La publicación anterior se conservó sin cambios. "
                "Revise el último mensaje en 'Estado del procesamiento' antes de intentarlo nuevamente."
            )
        _show_dialog(self, "Procesamiento no completado", message, QMessageBox.Icon.Critical)

    @Slot()
    def _on_worker_finished(self) -> None:
        self.worker_thread = None
        self.worker = None
        self.stop_button.setEnabled(False)
        self.clear_button.setEnabled(True)
        self.paths_card.setEnabled(False)
        self.parameters_card.setEnabled(False)
        self.gallery_card.setEnabled(True)
        self._update_gallery_enabled()
        self._update_process_enabled()
        self._update_package_enabled()
        self._update_deployment_enabled()

    def _set_result_tabs_enabled(self, enabled: bool) -> None:
        for index in range(1, self.tabs.count()):
            self.tabs.setTabEnabled(index, enabled)

    @staticmethod
    def _sampling_result_label(value: object) -> str:
        """Adapta textos de resultados históricos a la terminología vigente.

        Los reportes nuevos ya usan «temporada» para subproject_name y «evento de
        muestreo» para deployment; esta conversión solo aplica a resultados
        generados con versiones anteriores.
        """
        text = str(value)
        replacements = (
            ("La instalación no tiene un evento de muestreo asignado", "El evento de muestreo no tiene una temporada asignada"),
            ("El evento de muestreo no usa el formato requerido", "La temporada de muestreo no usa el formato requerido"),
            ("La fecha de captura no corresponde temporalmente al evento", "La fecha de captura no corresponde temporalmente a la temporada"),
            ("Fechas incompatibles con el evento", "Fechas incompatibles con la temporada"),
            ("Sin instalación de cámara asociada", "Sin evento de muestreo asociado"),
            ("Sin evento de muestreo asignado", "Sin temporada de muestreo asignada"),
            ("Evento de muestreo con formato no válido", "Temporada de muestreo con formato no válido"),
            ("Periodo de instalación no válido", "Periodo del evento de muestreo no válido"),
            ("Sin instalaciones de cámara", "Sin eventos de muestreo"),
            ("No se encontraron instalaciones asociadas", "No se encontraron eventos de muestreo asociados"),
            ("La instalación tiene un periodo de operación inválido", "El evento de muestreo tiene un periodo de operación inválido"),
            ("La instalación se encuentra completamente fuera del periodo seleccionado", "El evento de muestreo se encuentra fuera del periodo seleccionado"),
            ("El proyecto y la cámara no aparecen en el archivo de instalaciones", "El evento de muestreo del proyecto no aparece en deployments.csv"),
        )
        for old, new in replacements:
            text = text.replace(old, new)
        return text

    def _render_result(self, result: dict) -> None:
        raw, silver = result.get("raw_counts", {}), result.get("silver_counts", {})
        outcome = result.get("project_outcome", {})
        input_projects = int(outcome.get("input", raw.get("projects", 0)))
        published_projects = int(outcome.get("published", silver.get("dim_project", 0)))
        excluded_projects = int(outcome.get("excluded", max(0, input_projects - published_projects)))
        observations_read = int(raw.get("images", 0))
        observations_published = int(silver.get("fact_observation", 0))
        observations_not_published = max(0, observations_read - observations_published)
        published_percent = 100 * observations_published / observations_read if observations_read else 0.0
        excluded_percent = 100 - published_percent if observations_read else 0.0
        self._log("")
        self._log("RESULTADO DEL PROCESAMIENTO")
        self._log(f"Identificador de ejecución: {result['run_id']}")
        self._log(f"Tiempo total: {_format_duration(float(result['elapsed_seconds']))} (hh:mm:ss)")
        self._log("")
        self._log("BALANCE DE PROYECTOS")
        self._log(f"Antes: {_format_integer(input_projects)} proyectos identificados en los insumos de Wildlife Insights.")
        self._log(
            f"Después: {_format_integer(published_projects)} proyectos disponibles para consultar en el dashboard."
        )
        self._log(
            f"Excluidos: {_format_integer(excluded_projects)} proyectos sin registros que superaran "
            "los controles del periodo, integridad y análisis."
        )
        excluded_summary = result.get("excluded_project_summary", [])
        self.excluded_projects_empty.setVisible(not excluded_summary)
        self.excluded_projects_table.setVisible(bool(excluded_summary))
        if excluded_summary:
            cause_counts: dict[str, int] = {}
            for item in excluded_summary:
                cause = self._sampling_result_label(item.get("categoria_exclusion", "Sin clasificar"))
                cause_counts[cause] = cause_counts.get(cause, 0) + 1
            self._log("Causas generales de los proyectos excluidos:")
            for cause, count in sorted(cause_counts.items(), key=lambda pair: (-pair[1], pair[0])):
                self._log(f"- {cause}: {_format_integer(count)} proyecto(s).")
        self._log("")
        self._log("BALANCE DE REGISTROS")
        self._log(f"Registros leídos: {_format_integer(observations_read)}.")
        self._log(
            f"Registros publicados: {_format_integer(observations_published)} "
            f"({_format_percent(published_percent)})."
        )
        self._log(
            f"Registros excluidos: {_format_integer(observations_not_published)} "
            f"({_format_percent(excluded_percent)})."
        )
        self.excluded_projects_table.setRowCount(len(excluded_summary))
        for row, item in enumerate(excluded_summary):
            cause = self._sampling_result_label(item.get("categoria_exclusion", ""))
            example = str(item.get("ejemplo_exclusion", "")).strip()
            if example:
                cause += f"\nEjemplo encontrado: {example}"
            values = (
                item.get("project_id", ""), item.get("proyecto", ""),
                _format_integer(item.get("archivos_images", 0)),
                _format_integer(item.get("registros_leidos", 0)),
                # Los nombres anteriores se aceptan para resultados históricos.
                _format_integer(item.get("eventos_muestreo", item.get("instalaciones", 0))),
                _format_integer(item.get("temporadas_declaradas", item.get("eventos_declarados", 0))),
                cause,
                self._sampling_result_label(item.get("detalle_exclusion", "")),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(str(value))
                cell.setTextAlignment(
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                )
                if column in (6, 7):
                    cell.setToolTip(str(value))
                self.excluded_projects_table.setItem(row, column, cell)
        summary = result.get("project_summary", [])
        self.project_summary_table.setRowCount(len(summary))
        for row, item in enumerate(summary):
            values = (
                item.get("project_id", ""), item.get("proyecto", ""), item.get("corporacion", ""),
                # Los nombres anteriores se aceptan para resultados históricos.
                _format_integer(item.get("eventos_muestreo", item.get("camaras", 0))),
                _format_integer(item.get("temporadas", item.get("eventos", 0))),
                _format_integer(item.get("especies", 0)),
                _format_integer(item.get("registros", 0)),
            )
            for column, value in enumerate(values):
                self.project_summary_table.setItem(row, column, QTableWidgetItem(str(value)))
        self._log("")
        if result.get("active_published"):
            self._log("El procesamiento finalizó y la nueva publicación quedó activa.")
            self._log(f"Datos publicados para el dashboard: {result['output_path']}")
        else:
            self._log("El procesamiento finalizó sin modificar la publicación activa del dashboard.")
            self._log(
                "Revise el resultado y utilice 'Activar datos en el dashboard' cuando corresponda."
            )
            self._log(f"Datos del resultado histórico: {result['output_path']}")
        self._log(f"Informes de esta ejecución: {result['reports_path']}")
        if result.get("historical_path"):
            self._log(f"Resultado histórico conservado en: {result['historical_path']}")
        self._log(
            f"Archivos principales: {len(result.get('silver_counts', {}))} Parquet de datos validados, "
            f"{len(result.get('gold_counts', {}))} Parquet para el dashboard y manifiesto. "
            "Los reportes de calidad se conservaron fuera del paquete desplegable."
        )
        self._log(
            "Revise las pestañas 'Resumen de proyectos excluidos', 'Resumen por proyecto' y "
            "'Detalle de calidad de los datos'."
        )

    def _log(self, message: str) -> None:
        self.console.appendPlainText(message)

    @Slot()
    def open_historical_output(self) -> None:
        """Abre la carpeta autocontenida de la última ejecución."""
        if self.last_result and self.last_result.get("historical_path"):
            path = Path(self.last_result["historical_path"])
            if path.is_dir():
                os.startfile(path)  # type: ignore[attr-defined]

    @Slot()
    def open_quality_report(self) -> None:
        """Abre el reporte HTML de la última ejecución."""
        report = (
            Path(self.last_result["quality_report_path"])
            if self.last_result and self.last_result.get("quality_report_path")
            else Path(self.reports_path.text()).expanduser().resolve() / "quality_report.html"
        )
        if report.is_file():
            webbrowser.open(report.as_uri())

    def closeEvent(self, event: QCloseEvent) -> None:
        """Evita cerrar la ventana mientras exista una tarea activa."""
        if self.worker_thread and self.worker_thread.isRunning():
            _show_dialog(
                self,
                "Procesamiento en curso",
                "Espere a que finalice el procesamiento o utilice 'Detener procesamiento' antes de cerrar la aplicación.",
                QMessageBox.Icon.Information,
            )
            event.ignore()
            return
        if self.activation_thread and self.activation_thread.isRunning():
            _show_dialog(
                self,
                "Activación en curso",
                "Espere a que termine la activación del resultado histórico antes de cerrar la aplicación.",
                QMessageBox.Icon.Information,
            )
            event.ignore()
            return
        if self.gallery_worker_thread and self.gallery_worker_thread.isRunning():
            _show_dialog(
                self,
                "Preparación de imágenes en curso",
                "Espere a que termine la optimización de la galería antes de cerrar la aplicación.",
                QMessageBox.Icon.Information,
            )
            event.ignore()
            return
        if self.package_worker_thread and self.package_worker_thread.isRunning():
            _show_dialog(
                self,
                "Empaquetado en curso",
                "Espere a que termine la preparación o utilice 'Detener empaquetado' antes de cerrar la aplicación.",
                QMessageBox.Icon.Information,
            )
            event.ignore()
            return
        if self.deployment_worker_thread and self.deployment_worker_thread.isRunning():
            close_message = (
                "Espere a que el servidor confirme el resultado antes de cerrar la aplicación."
                if self.server_activation_started
                else "Espere a que termine la operación o seleccione «Detener operación» antes de cerrar."
            )
            _show_dialog(
                self,
                "Operación remota en curso",
                close_message,
                QMessageBox.Icon.Information,
            )
            event.ignore()
            return
        if hasattr(self, "server_password"):
            self.server_password.clear()
        event.accept()


def main() -> None:
    """Configura Qt y abre la interfaz gráfica de procesamiento."""
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("Instituto Humboldt")
    app.setApplicationVersion(__version__)
    window = PipelineWindow()
    window.show()
    app.exec()


if __name__ == "__main__":
    main()
