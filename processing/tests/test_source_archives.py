"""Pruebas del catálogo y la extracción segura de ZIP de entrada."""

from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from red_otus_pipeline.source_archives import (
    import_source_archive,
    list_source_archives,
    prepare_source_archive,
)


def _write_valid_zip(path: Path, prefix: str = "") -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{prefix}projects.csv", "project_id,project_name\n1,Proyecto\n")
        archive.writestr(
            f"{prefix}deployments.csv",
            "project_id,deployment_id,subproject_name\n1,A,2026_1\n",
        )
        archive.writestr(
            f"{prefix}images_1.csv",
            "project_id,deployment_id,image_id\n1,A,I1\n",
        )


class SourceArchiveTests(unittest.TestCase):
    def test_catalog_lists_only_zip_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            catalog = Path(temporary)
            _write_valid_zip(catalog / "b.zip")
            _write_valid_zip(catalog / "A.ZIP")
            (catalog / "projects.csv").write_text("x", encoding="utf-8")
            self.assertEqual(
                [entry.path.name for entry in list_source_archives(catalog)],
                ["A.ZIP", "b.zip"],
            )

    def test_prepares_root_or_single_nested_csv_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            work = root / ".work" / "session-test"
            for name, prefix in (("root.zip", ""), ("nested.zip", "download/")):
                source = root / name
                _write_valid_zip(source, prefix)
                prepared = prepare_source_archive(source, work)
                self.assertTrue((prepared.extraction_path / "projects.csv").is_file())
                self.assertTrue((prepared.extraction_path / "deployments.csv").is_file())
                self.assertTrue((prepared.extraction_path / "images_1.csv").is_file())
                self.assertEqual(len(prepared.sha256), 64)
                self.assertEqual(prepared.csv_file_count, 3)
                marker = json.loads((prepared.extraction_path / ".source.json").read_text(encoding="utf-8"))
                self.assertEqual(marker["sha256"], prepared.sha256)
                self.assertEqual(len(marker["files"]), 3)

    def test_persistent_preparation_is_reused_and_repairs_modified_csv(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "initiative.zip"
            _write_valid_zip(
                source,
                "wildlife-insights_uuid_initiative-2001608_data/",
            )
            initiatives = root / "initiatives"
            first = prepare_source_archive(source, initiatives)
            second = prepare_source_archive(source, initiatives)
            self.assertEqual(first.extraction_path, second.extraction_path)
            self.assertIn("_initiative-2001608_data", first.extraction_path.name)

            (first.extraction_path / "projects.csv").write_text("alterado", encoding="utf-8")
            repaired = prepare_source_archive(source, initiatives)
            self.assertNotEqual(repaired.extraction_path, first.extraction_path)
            self.assertIn("project_id", (repaired.extraction_path / "projects.csv").read_text(encoding="utf-8"))

    def test_rejects_missing_contract_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "invalid.zip"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("projects.csv", "project_id\n1\n")
            with self.assertRaisesRegex(ValueError, "projects.csv, deployments.csv"):
                prepare_source_archive(source, root / ".work" / "session-test")

    def test_rejects_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "unsafe.zip"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("../projects.csv", "project_id\n1\n")
                archive.writestr("../deployments.csv", "project_id\n1\n")
                archive.writestr("../images_1.csv", "project_id\n1\n")
            with self.assertRaisesRegex(ValueError, "ruta insegura"):
                prepare_source_archive(source, root / ".work" / "session-test")

    def test_import_is_transactional_and_detects_name_collision(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "external" / "initiative.zip"
            source.parent.mkdir()
            _write_valid_zip(source)
            catalog = root / "catalog"
            imported = import_source_archive(source, catalog)
            self.assertTrue(imported.is_file())
            self.assertEqual(imported, import_source_archive(source, catalog))
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("different.txt", "different")
            with self.assertRaisesRegex(ValueError, "contenido diferente"):
                import_source_archive(source, catalog)

if __name__ == "__main__":
    unittest.main()
