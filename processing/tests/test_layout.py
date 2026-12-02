"""Pruebas de migración de las carpetas operativas visibles."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from red_otus_pipeline.layout import migrate_legacy_layout


class LayoutMigrationTests(unittest.TestCase):
    def test_moves_legacy_inputs_outputs_gallery_and_active_reports(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            raw = root / "processing" / "input" / "raw"
            gallery = root / "processing" / "input" / "favorites_originals" / "General"
            spatial = root / "processing" / "input" / "spatial"
            history = root / "processing" / "output" / "ejecucion"
            reports = root / "processing_reports"
            for path in (raw, gallery, spatial, history, reports):
                path.mkdir(parents=True)
            (raw / "fuente.zip").write_bytes(b"zip")
            (gallery / "foto.jpg").write_bytes(b"jpg")
            (spatial / "CAR_MPIO.shp").write_bytes(b"shape")
            (spatial / "CAR_MPIO.dbf").write_bytes(b"attributes")
            (history / "execution.json").write_text("{}", encoding="utf-8")
            (reports / "quality_report.json").write_text("{}", encoding="utf-8")

            warnings = migrate_legacy_layout(root)

            self.assertEqual(warnings, ())
            self.assertTrue((root / "1_input" / "fuente.zip").is_file())
            self.assertTrue((root / "1_input" / "favorites_originals" / "General" / "foto.jpg").is_file())
            self.assertTrue((root / "1_input" / "spatial" / "CAR_MPIO.shp").is_file())
            self.assertTrue((root / "1_input" / "spatial" / "CAR_MPIO.dbf").is_file())
            self.assertFalse((root / "processing" / "input").exists())
            self.assertTrue((root / "3_output" / "ejecucion" / "execution.json").is_file())
            self.assertTrue(
                (root / "processing" / ".state" / "active_reports" / "quality_report.json").is_file()
            )

    def test_moves_previous_root_input_and_output_names(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            legacy_input = root / "input"
            legacy_output = root / "output" / "ejecucion"
            legacy_input.mkdir()
            legacy_output.mkdir(parents=True)
            (legacy_input / "fuente.zip").write_bytes(b"zip")
            (legacy_output / "execution.json").write_text("{}", encoding="utf-8")

            warnings = migrate_legacy_layout(root)

            self.assertEqual(warnings, ())
            self.assertTrue((root / "1_input" / "fuente.zip").is_file())
            self.assertTrue((root / "3_output" / "ejecucion" / "execution.json").is_file())


if __name__ == "__main__":
    unittest.main()
