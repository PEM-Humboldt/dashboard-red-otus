"""Pruebas de la navegación principal de la interfaz gráfica."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication, QHeaderView

from red_otus_pipeline.gui import PipelineWindow, _compact_archive_name


class GuiLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_main_tabs_group_the_operational_areas(self) -> None:
        window = PipelineWindow()
        initial_index = window.main_tabs.currentIndex()
        try:
            self.assertEqual(window.main_tabs.count(), 3)
            self.assertEqual(window.main_tabs.currentIndex(), 0)
            self.assertEqual(
                [window.main_tabs.tabText(index) for index in range(3)],
                [
                    "1. Procesamiento de datos",
                    "2. Publicación y galería",
                    "3. Despliegue institucional",
                ],
            )
            self.assertTrue(window.main_tabs.widget(0).isAncestorOf(window.source_card))
            self.assertTrue(window.main_tabs.widget(0).isAncestorOf(window.execution_card))
            self.assertTrue(window.main_tabs.widget(1).isAncestorOf(window.history_card))
            self.assertTrue(window.main_tabs.widget(1).isAncestorOf(window.gallery_card))
            self.assertTrue(window.main_tabs.widget(2).isAncestorOf(window.package_card))
            self.assertTrue(window.main_tabs.widget(2).isAncestorOf(window.deployment_card))
            self.assertFalse(hasattr(window, "workflow_status"))
            self.assertFalse(hasattr(window, "advanced_parameters_button"))
            self.assertFalse(hasattr(window, "open_output_button"))
            self.assertFalse(hasattr(window, "go_to_publication_button"))
            self.assertFalse(hasattr(window, "history_register_button"))
            self.assertTrue(window.parameters_card.isAncestorOf(window.override_project))
            self.assertFalse(window.override_project.isHidden())
            self.assertTrue(window.package_output.isReadOnly())
            self.assertTrue(window.server_package.isReadOnly())
            self.assertFalse(hasattr(window, "package_browse"))
            self.assertFalse(hasattr(window, "server_package_browse"))
            self.assertFalse(hasattr(window, "gallery_browse"))
            self.assertTrue(hasattr(window, "excluded_projects_empty"))
            header = window.project_summary_table.horizontalHeader()
            self.assertEqual(header.sectionResizeMode(6), QHeaderView.ResizeMode.ResizeToContents)
            self.assertEqual(window.project_summary_table.horizontalHeaderItem(6).text(), "Registros publicados")
            self.assertEqual(window.open_history_button.text(), "Abrir carpeta de resultados")
            self.assertEqual(window.clear_button.text(), "Preparar una nueva ejecución")
            self.assertEqual(
                window.history_open_button.text(),
                "Abrir carpeta del resultado",
            )
            self.assertEqual(window.history_rename_button.text(), "Editar nombre")
            self.assertEqual(
                window.history_activate_button.text(),
                "Activar datos en el dashboard",
            )
            self.assertEqual(window.history_delete_button.text(), "Eliminar resultado")
            self.assertEqual(
                window.gallery_summary_button.text(),
                "Ver resumen de la optimización de la galería",
            )

            window._render_result(
                {
                    "run_id": "test-run",
                    "elapsed_seconds": 1,
                    "raw_counts": {"projects": 2, "images": 20},
                    "silver_counts": {"dim_project": 2, "fact_observation": 20},
                    "gold_counts": {},
                    "project_outcome": {"input": 2, "published": 2, "excluded": 0},
                    "excluded_project_summary": [],
                    "project_summary": [],
                    "active_published": False,
                    "output_path": "historical/data",
                    "reports_path": "historical/reports",
                }
            )
            self.assertFalse(window.excluded_projects_empty.isHidden())
            self.assertTrue(window.excluded_projects_table.isHidden())
        finally:
            window.main_tabs.setCurrentIndex(initial_index)
            window.close()

    def test_wildlife_insights_archive_name_is_compact_only_in_the_view(self) -> None:
        original = (
            "production_1_38e1836d-9e5e-464a-96fd-f3d725c07a80_"
            "wildlife-insights_38e1836d-9e5e-464a-96fd-f3d725c07a80_"
            "initiative-2001608_data.zip"
        )
        self.assertEqual(
            _compact_archive_name(original),
            "Wildlife Insights · <uuid> · initiative-2001608_data.zip",
        )

    def test_root_launcher_supports_current_and_legacy_virtualenvs(self) -> None:
        launcher = Path(__file__).resolve().parents[2] / "2_Iniciar_procesamiento.bat"
        content = launcher.read_text(encoding="utf-8")

        self.assertIn(r".venv\Scripts\python.exe", content)
        self.assertIn(r"processing\.venv\Scripts\python.exe", content)
        self.assertIn("from red_otus_pipeline.gui import main", content)
        self.assertIn("red_otus_gui_startup.log", content)


if __name__ == "__main__":
    unittest.main()
