from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from red_otus_pipeline.packaging import (
    UpdatePackageConfig,
    create_update_package,
    inspect_update_sources,
)
from red_otus_pipeline.deployment import inspect_update_package


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class UpdatePackagingTests(unittest.TestCase):
    def make_sources(self, root: Path) -> tuple[Path, Path]:
        data = root / "data"
        dataset = data / "validated_data" / "example.parquet"
        dataset.parent.mkdir(parents=True, exist_ok=True)
        dataset.write_bytes(b"approved parquet content")
        manifest = {
            "status": "approved",
            "run_id": "20261109T150000Z_ab12cd34",
            "cutoff_date": "2026-11-08",
            "datasets": [
                {
                    "file": "validated_data/example.parquet",
                    "bytes": dataset.stat().st_size,
                    "sha256": sha256(dataset),
                }
            ],
        }
        (data / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

        favorites = root / "favorites"
        image = favorites / "General" / "species.jpg"
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(b"optimized image")
        gallery_manifest = {
            "version": 1,
            "files": {
                "General/species-original.jpg": {
                    "source_sha256": "example",
                    "output": "General/species.jpg",
                }
            },
        }
        (favorites / ".gallery_manifest.json").write_text(
            json.dumps(gallery_manifest), encoding="utf-8"
        )
        return data, favorites

    def test_creates_integral_package_and_checksum(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, favorites = self.make_sources(root)
            output = root / "packages"
            events: list[str] = []
            result = create_update_package(
                UpdatePackageConfig(
                    data,
                    favorites,
                    output,
                    publication_name="Red OTUS Test Angélica 1",
                ),
                lambda _current, _total, message: events.append(message),
            )

            package = Path(str(result["package_path"]))
            checksum = Path(str(result["checksum_path"]))
            self.assertTrue(package.is_file())
            self.assertTrue(checksum.is_file())
            self.assertEqual(result["sha256"], sha256(package))
            self.assertIn(result["sha256"], checksum.read_text(encoding="ascii"))
            self.assertEqual(result["dataset_count"], 1)
            self.assertEqual(result["favorite_count"], 1)
            self.assertFalse(result["include_spatial"])
            self.assertEqual(result["publication_name"], "Red OTUS Test Angélica 1")
            self.assertIn("Red-OTUS-Test-Angelica-1", package.name)
            self.assertEqual(events[-1], "Paquete creado correctamente")

            with zipfile.ZipFile(package) as archive:
                names = set(archive.namelist())
                self.assertIn("data/manifest.json", names)
                self.assertIn("data/validated_data/example.parquet", names)
                self.assertIn("favorites/General/species.jpg", names)
                self.assertIn("RELEASE.json", names)
                self.assertIn("FILES.sha256", names)
                release = json.loads(archive.read("RELEASE.json"))
                self.assertEqual(release["components"], ["data", "favorites"])
                self.assertEqual(release["publication_name"], "Red OTUS Test Angélica 1")
                package_info = inspect_update_package(package)
                self.assertEqual(
                    package_info.compressed_component_bytes,
                    {
                        component: sum(
                            entry.compress_size for entry in archive.infolist()
                            if entry.filename.startswith(f"{component}/")
                        )
                        for component in ("data", "favorites")
                    },
                )

    def test_replaces_previous_managed_package_and_checksum(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, favorites = self.make_sources(root)
            output = root / "packages"
            output.mkdir()
            old_package = output / "red-otus-update-data-anterior.zip"
            old_checksum = output / "red-otus-update-data-anterior.zip.sha256"
            unrelated = output / "conservar.txt"
            old_package.write_bytes(b"previous package")
            old_checksum.write_text("previous checksum\n", encoding="ascii")
            unrelated.write_text("not managed by the packager", encoding="utf-8")

            result = create_update_package(
                UpdatePackageConfig(
                    data,
                    favorites,
                    output,
                    publication_name="Red OTUS 2026",
                )
            )

            packages = list(output.glob("red-otus-update-*.zip"))
            checksums = list(output.glob("red-otus-update-*.zip.sha256"))
            self.assertEqual(packages, [Path(str(result["package_path"]))])
            self.assertEqual(checksums, [Path(str(result["checksum_path"]))])
            self.assertFalse(old_package.exists())
            self.assertFalse(old_checksum.exists())
            self.assertTrue(unrelated.is_file())

    def test_keeps_source_identity_when_two_publications_share_the_same_name(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, favorites = self.make_sources(root)
            manifest_path = data / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest.update(
                start_date="2020-01-01",
                source_archive={"file": "Iniciativa_ACM.zip"},
                project_outcome={"published": 16},
            )
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            output = root / "packages"
            config = UpdatePackageConfig(data, favorites, output, expected_run_id=manifest["run_id"])
            first = inspect_update_package(Path(create_update_package(config)["package_path"]))

            manifest.update(
                run_id="20261110T150000Z_ab12cd34",
                source_archive={"file": "Iniciativa_B.zip"},
                project_outcome={"published": 8},
            )
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Cambió el conjunto activo"):
                create_update_package(config)
            second_config = UpdatePackageConfig(data, favorites, output, expected_run_id=manifest["run_id"])
            second = inspect_update_package(Path(create_update_package(second_config)["package_path"]))

            self.assertEqual(first.publication_name, second.publication_name)
            self.assertNotEqual(first.source_run_id, second.source_run_id)
            self.assertEqual(first.data_context["source_archive"], "Iniciativa_ACM.zip")
            self.assertEqual(second.data_context["source_archive"], "Iniciativa_B.zip")
            self.assertEqual(first.data_context["project_count"], 16)
            self.assertEqual(second.data_context["project_count"], 8)

    def test_packages_created_in_the_same_second_have_distinct_release_ids(self) -> None:
        class FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 12, 1, 8, 10, tzinfo=tz)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, favorites = self.make_sources(root)
            spatial = root / "spatial"
            spatial.mkdir()
            (spatial / "CAR_MPIO.shp").write_bytes(b"shape")
            output = root / "packages"
            with patch("red_otus_pipeline.packaging.datetime", FixedDatetime):
                first = inspect_update_package(Path(create_update_package(
                    UpdatePackageConfig(data, favorites, output)
                )["package_path"]))
                second = inspect_update_package(Path(create_update_package(
                    UpdatePackageConfig(data, favorites, output, spatial)
                )["package_path"]))

            self.assertEqual(first.created_at_utc, second.created_at_utc)
            self.assertEqual(first.source_run_id, second.source_run_id)
            self.assertNotEqual(first.release_id, second.release_id)
            self.assertNotEqual(first.sha256, second.sha256)
            self.assertNotIn("spatial", first.components)
            self.assertIn("spatial", second.components)
            self.assertFalse(first.package_path.exists())

    def test_optionally_includes_spatial_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, favorites = self.make_sources(root)
            spatial = root / "spatial"
            spatial.mkdir()
            (spatial / "CAR_MPIO.shp").write_bytes(b"shape")
            (spatial / "CAR_MPIO.dbf").write_bytes(b"attributes")
            result = create_update_package(
                UpdatePackageConfig(data, favorites, root / "packages", spatial)
            )
            self.assertTrue(result["include_spatial"])
            self.assertEqual(result["spatial_count"], 2)
            with zipfile.ZipFile(Path(str(result["package_path"]))) as archive:
                self.assertIn("spatial/CAR_MPIO.shp", archive.namelist())
                self.assertIn("spatial/CAR_MPIO.dbf", archive.namelist())

    def test_rejects_corrupt_data_and_missing_gallery_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, favorites = self.make_sources(root)
            config = UpdatePackageConfig(data, favorites, root / "packages")
            (data / "validated_data" / "example.parquet").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Hash o tamaño inválido"):
                inspect_update_sources(config)

            data, favorites = self.make_sources(root)
            (favorites / "General" / "species.jpg").unlink()
            with self.assertRaisesRegex(ValueError, "Falta el archivo registrado"):
                inspect_update_sources(config)

    def test_rejects_output_inside_the_published_sources(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data, favorites = self.make_sources(root)
            with self.assertRaisesRegex(ValueError, "fuera de los insumos"):
                UpdatePackageConfig(data, favorites, data / "packages").validate()


if __name__ == "__main__":
    unittest.main()
