"""Pruebas de nombres y metadatos del histórico local."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from red_otus_pipeline.history import execution_folder_label, historical_folder_name


class HistoryNamingTests(unittest.TestCase):
    def test_folder_combines_local_time_label_and_source_fingerprint(self) -> None:
        folder, local_time = historical_folder_name(
            "Corte noviembre 2026",
            "2026-11-20T19:30:00+00:00",
            "America/Bogota",
            "d383faa6" + "0" * 56,
            "20261120T193000Z_78650c61",
        )
        self.assertEqual(folder, "2026_Nov_20_143000_Corte noviembre 2026")
        self.assertTrue(local_time.startswith("2026-11-20T14:30:00"))

    def test_human_folder_label_removes_only_unsafe_characters(self) -> None:
        self.assertEqual(
            execution_folder_label('  Red OTUS 2026: corte / nacional  '),
            "Red OTUS 2026 corte nacional",
        )


if __name__ == "__main__":
    unittest.main()
