"""Pruebas de cálculo, calidad, rutas y publicación transaccional."""

from __future__ import annotations

import json
import tempfile
import unittest
import sys
from unittest.mock import patch
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from red_otus_pipeline.config import PipelineConfig
from red_otus_pipeline.engine import (
    _hill,
    _independent_records,
    _replace_with_retries,
    _species_rows,
    run_pipeline,
)
from red_otus_pipeline.gui import (
    PipelineWorker,
    ProcessingCancelled,
    ScrollSafeTabBar,
    _format_duration,
    _project_root,
    _resources_dir,
)
from red_otus_pipeline.history import (
    activate_historical_execution,
    delete_historical_execution,
    load_historical_catalog,
    rename_historical_execution,
)
from red_otus_pipeline import history as history_module
from red_otus_pipeline.input_inspection import inspect_input
from red_otus_pipeline.quality import QualityLog
from red_otus_pipeline.reports import excluded_project_summary, write_quality_html
from red_otus_pipeline.validation import validate_release


class CalculationTests(unittest.TestCase):
    def test_input_inventory_distinguishes_csv_records_from_gallery_photos(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            raw = root / "raw"
            gallery = root / "favorites_originals"
            raw.mkdir()
            (gallery / "1").mkdir(parents=True)
            (gallery / "General").mkdir()
            pd.DataFrame([
                {"project_id": "1", "project_name": "Uno"},
                {"project_id": "2", "project_name": "Dos"},
            ]).to_csv(raw / "projects.csv", index=False)
            pd.DataFrame([
                {"project_id": "1", "deployment_id": "A", "subproject_name": "2025_1"},
            ]).to_csv(raw / "deployments.csv", index=False)
            pd.DataFrame([
                {"project_id": "1", "deployment_id": "A", "image_id": "i1"},
                {"project_id": "1", "deployment_id": "A", "image_id": "i2"},
            ]).to_csv(raw / "images_1.csv", index=False)
            from PIL import Image
            Image.new("RGB", (10, 10), "green").save(gallery / "1" / "project.jpg")
            Image.new("RGB", (10, 10), "blue").save(gallery / "General" / "general.jpg")

            inspection = inspect_input(raw, None, gallery)
            self.assertEqual(inspection.image_files, 1)
            self.assertEqual(inspection.raw_record_counts["images_*.csv"], 2)
            self.assertEqual(inspection.gallery_image_files, 2)
            self.assertEqual(inspection.gallery_general_images, 1)
            self.assertEqual(inspection.gallery_projects_with_images, 1)
            self.assertEqual(inspection.gallery_projects_without_images, 1)

    def test_project_layout_paths_are_resolved_from_source(self) -> None:
        root = _project_root()
        self.assertTrue((root / "1_input").is_dir())
        self.assertTrue((root / "3_output").is_dir())
        self.assertTrue((root / "2_Iniciar_procesamiento.bat").is_file())
        self.assertTrue((root / "dashboard" / "data").is_dir())
        self.assertTrue((root / "1_input" / "spatial").is_dir())
        self.assertTrue((_resources_dir() / "styles.qss").is_file())
        self.assertTrue((_resources_dir() / "red_otus.svg").is_file())
        self.assertTrue((_resources_dir() / "combo_arrow.svg").is_file())

    def test_independence_compares_against_last_retained_record(self) -> None:
        frame = pd.DataFrame(
            {
                "project_id": ["1"] * 3,
                "subproject_name": ["2025_1"] * 3,
                "deployment_id": ["A"] * 3,
                "deployment_key": ["1||2025_1||A"] * 3,
                "sp_binomial": ["Puma concolor"] * 3,
                "photo_datetime": pd.to_datetime(
                    ["2025-01-01 00:00:00", "2025-01-01 00:20:00", "2025-01-01 00:40:00"]
                ),
            }
        )
        result = _independent_records(frame, 30)
        self.assertEqual(result["photo_datetime"].dt.minute.tolist(), [0, 40])

    def test_hill_numbers(self) -> None:
        species = pd.Series(["A", "A", "B", "B"])
        self.assertEqual(_hill(species, 0), 2.0)
        self.assertAlmostEqual(_hill(species, 1), 2.0)
        self.assertAlmostEqual(_hill(species, 2), 2.0)

    def test_zero_interval_keeps_all_records(self) -> None:
        frame = pd.DataFrame(
            {
                "project_id": ["1"] * 3, "subproject_name": ["2025_1"] * 3,
                "deployment_id": ["A"] * 3, "sp_binomial": ["Puma concolor"] * 3,
                "photo_datetime": pd.to_datetime(["2025-01-01 00:00:00", "2025-01-01 00:01:00", "2025-01-01 00:02:00"]),
            }
        )
        self.assertEqual(len(_independent_records(frame, 0)), 3)

    def test_species_metrics_preserve_contract_without_usable_events(self) -> None:
        observations = pd.DataFrame(
            {
                "sp_binomial": ["Puma concolor"],
                "subproject_name": [pd.NA],
                "deployment_key": ["1||A"],
                "photo_datetime": pd.to_datetime(["2025-01-01 07:00:00"]),
            }
        )
        taxonomy = pd.DataFrame(
            {
                "sp_binomial": ["Puma concolor"],
                "class": ["Mammalia"],
            }
        )
        deployments = pd.DataFrame(
            columns=[
                "deployment_key",
                "subproject_name",
                "effective_start_date",
                "effective_end_date",
            ]
        )

        result = _species_rows(
            observations,
            observations.copy(),
            deployments,
            taxonomy,
            "ALL",
        )

        self.assertEqual(len(result), 1)
        self.assertTrue(
            {
                "metric_event",
                "occupancy",
                "frequency",
                "diurnality",
                "detected_deployments",
                "eligible_deployments",
            }.issubset(result.columns)
        )
        self.assertTrue(pd.isna(result.loc[0, "occupancy"]))

    def test_duration_uses_clock_format(self) -> None:
        self.assertEqual(_format_duration(172.34), "00:02:52")
        self.assertEqual(_format_duration(3661), "01:01:01")

    def test_worker_cancellation_is_cooperative(self) -> None:
        worker = PipelineWorker(PipelineConfig(raw_path=Path("raw"), output_path=Path("output")))
        worker.cancel()
        with self.assertRaises(ProcessingCancelled):
            worker._progress("bronze", 0.1, "Lectura")

    def test_publication_retries_transient_windows_lock(self) -> None:
        with patch("red_otus_pipeline.engine.os.replace", side_effect=[PermissionError(), PermissionError(), None]) as replace:
            with patch("red_otus_pipeline.engine.time.sleep") as sleep:
                _replace_with_retries(Path("source"), Path("target"), attempts=3)
        self.assertEqual(replace.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_mouse_wheel_does_not_change_result_tabs(self) -> None:
        state = {"ignored": False}
        event = type("WheelEvent", (), {"ignore": lambda _self: state.__setitem__("ignored", True)})()
        ScrollSafeTabBar.wheelEvent(object(), event)
        self.assertTrue(state["ignored"])

    def test_quality_report_distinguishes_statuses_and_supports_filtering(self) -> None:
        quality = QualityLog()
        quality.add(
            stage="bronze", severity="error", rule="TIMESTAMP_INVALID", entity_type="row",
            entity_id="i1", field="timestamp", original_value="", action="excluded_invalid_timestamp",
            source_file="images.csv", source_row=2,
        )
        quality.add(
            stage="silver", severity="warning", rule="DEPLOYMENT_EVENT_AMBIGUOUS", entity_type="row",
            entity_id="i2", field="deployment_id", original_value="A", action="resolved_by_date",
            source_file="images.csv", source_row=3,
        )
        overview = quality.overview()
        self.assertEqual(overview["situation_types"], 2)
        self.assertEqual(overview["situations_by_status"]["Excluido por inconsistencia"], 1)
        self.assertEqual(overview["situations_by_status"]["Resuelto automáticamente"], 1)
        timestamp_rule = next(item for item in quality.rule_counts() if item["rule"] == "TIMESTAMP_INVALID")
        self.assertIn("timestamp del registro está vacío", timestamp_rule["description"])
        self.assertIn("periodo de su evento de muestreo", timestamp_rule["result"])
        with tempfile.TemporaryDirectory() as temporary:
            report = Path(temporary) / "quality.html"
            write_quality_html(
                report, quality.to_user_frame(), quality.counts(), quality.rule_counts(), "test-run", overview
            )
            content = report.read_text(encoding="utf-8")
            self.assertIn("Filtrar por estado y situación", content)
            self.assertIn("Buscar en la muestra visible", content)
            self.assertIn("detalle completo contiene", content)
            self.assertIn("images.csv, fila 2", content)
            self.assertIn("badge excluded'>Excluido por inconsistencia", content)
            self.assertIn("badge resolved", content)

    def test_excluded_project_summary_reports_general_cause_and_affected_records(self) -> None:
        projects = pd.DataFrame([
            {"project_id": "1", "project_name": "Incluido", "source_file": "projects.csv", "source_row": 2},
            {"project_id": "2", "project_name": "Excluido", "source_file": "projects.csv", "source_row": 3},
        ])
        deployments = pd.DataFrame([
            {"project_id": "2", "deployment_id": "B", "subproject_name": "evento-invalido", "source_file": "deployments.csv", "source_row": 2},
        ])
        images = pd.DataFrame([
            {"project_id": "2", "source_file": "images_2.csv", "source_row": 2},
            {"project_id": "2", "source_file": "images_2.csv", "source_row": 3},
        ])
        published = pd.DataFrame([{"project_id": "1"}])
        issues = pd.DataFrame([
            {"source_file": "images_2.csv", "source_row": 2, "rule": "EVENT_CODE_INVALID", "original_value": "OCT_2025"},
            {"source_file": "images_2.csv", "source_row": 3, "rule": "EVENT_CODE_INVALID", "original_value": "OCT_2025"},
        ])
        result = excluded_project_summary(projects, deployments, images, published, issues)
        self.assertEqual(len(result), 1)
        self.assertEqual(result.loc[0, "project_id"], "2")
        self.assertEqual(result.loc[0, "registros_leidos"], 2)
        self.assertEqual(result.loc[0, "categoria_exclusion"], "Temporada de muestreo con formato no válido")
        self.assertEqual(result.loc[0, "ejemplo_exclusion"], "OCT_2025")
        self.assertIn("2 registros", result.loc[0, "detalle_exclusion"])


class PublicationTests(unittest.TestCase):
    def test_atomic_publication_and_contracts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            raw = root / "raw"
            output = root / "output"
            raw.mkdir()
            pd.DataFrame(
                [{
                    "project_id": "1", "project_short_name": "Proyecto", "project_name": "Proyecto",
                    "project_admin": "Admin", "project_admin_email": "admin@example.org",
                    "project_admin_organization": "Entidad", "initiative_id": "I1",
                }]
            ).to_csv(raw / "projects.csv", index=False)
            pd.DataFrame(
                [{
                    "project_id": "1", "deployment_id": "A", "placename": "Sitio",
                    "longitude": -74.0, "latitude": 4.0, "start_date": "2025-01-01",
                    "end_date": "2025-01-15", "subproject_name": "2025_1",
                }, {
                    "project_id": "1", "deployment_id": "B", "placename": "Sitio sin evento",
                    "longitude": -74.1, "latitude": 4.1, "start_date": "2025-01-01",
                    "end_date": "2025-01-20", "subproject_name": "",
                }, {
                    "project_id": "1", "deployment_id": "C", "placename": "Sitio con inicio y fin el mismo día",
                    "longitude": -74.2, "latitude": 4.2, "start_date": "2025-01-10",
                    "end_date": "2025-01-10", "subproject_name": "2025_1",
                }]
            ).to_csv(raw / "deployments.csv", index=False)
            pd.DataFrame(
                [
                    {
                        "project_id": "1", "deployment_id": "A", "image_id": "i0",
                        "timestamp": "2024-12-31 07:00:00", "wi_taxon_id": "t1",
                        "class": "Mammalia", "order": "Carnivora", "family": "Felidae",
                        "genus": "Puma", "species": "concolor", "common_name": "Puma",
                    },
                    {
                        "project_id": "1", "deployment_id": "A", "image_id": "i1",
                        "timestamp": "2025-01-01 07:00:00", "wi_taxon_id": "t1",
                        "class": "Mammalia", "order": "Carnivora", "family": "Felidae",
                        "genus": "Puma", "species": "concolor", "common_name": "Puma",
                    },
                    {
                        "project_id": "1", "deployment_id": "A", "image_id": "i1b",
                        "timestamp": "2025-01-01 07:05:00", "wi_taxon_id": "t1",
                        "class": "Mammalia", "order": "Carnivora", "family": "Felidae",
                        "genus": "Puma", "species": "concolor", "common_name": "Puma",
                    },
                    {
                        "project_id": "1", "deployment_id": "A", "image_id": "i2",
                        "timestamp": "2025-01-11 19:00:00", "wi_taxon_id": "t1",
                        "class": "Mammalia", "order": "Carnivora", "family": "Felidae",
                        "genus": "Puma", "species": "concolor", "common_name": "Puma",
                    },
                    {
                        "project_id": "1", "deployment_id": "B", "image_id": "i3",
                        "timestamp": "2025-01-12 10:00:00", "wi_taxon_id": "t1",
                        "class": "Mammalia", "order": "Carnivora", "family": "Felidae",
                        "genus": "Puma", "species": "concolor", "common_name": "Puma",
                    },
                    {
                        "project_id": "1", "deployment_id": "Z", "image_id": "i4",
                        "timestamp": "2025-01-12 11:00:00", "wi_taxon_id": "t1",
                        "class": "Mammalia", "order": "Carnivora", "family": "Felidae",
                        "genus": "Puma", "species": "concolor", "common_name": "Puma",
                    },
                ]
            ).to_csv(raw / "images_1.csv", index=False)

            progress_stages: list[str] = []
            reports = root / "processing_reports"
            history = root / "processing_output"
            reports.mkdir()
            (reports / "gallery_optimization.json").write_text('{"status":"preserved"}', encoding="utf-8")
            (reports / "gallery_optimization.csv").write_text("status\npreserved\n", encoding="utf-8")
            result = run_pipeline(
                PipelineConfig(
                    raw_path=raw, output_path=output, reports_path=reports,
                    history_path=history, execution_name="Corte institucional noviembre 2026",
                    start_date=date(2025, 1, 1), cutoff_date=date(2026, 9, 4),
                    dashboard_title="Iniciativa de prueba",
                    corporation_overrides=(("1", "CORPORACIÓN DE PRUEBA"),),
                    source_archive_name="initiative-test.zip",
                    source_archive_sha256="a" * 64,
                    source_archive_bytes=12345,
                ),
                lambda stage, _value, _message: progress_stages.append(stage),
            )
            metrics = pd.read_parquet(output / "dashboard_outputs" / "species_metrics.parquet")
            indicators = pd.read_parquet(output / "dashboard_outputs" / "indicator_summary.parquet")
            projects = pd.read_parquet(output / "validated_data" / "dim_project.parquet")
            deployments = pd.read_parquet(output / "validated_data" / "dim_deployment.parquet")
            map_rows = pd.read_parquet(output / "dashboard_outputs" / "map_deployment.parquet")
            row = metrics[
                (metrics["scope_type"] == "project")
                & (metrics["scope_id"] == "1")
                & (metrics["selection_event"] == "2025_1")
                & (metrics["interval_minutes"] == 30)
            ].iloc[0]
            self.assertEqual(result["status"], "approved")
            self.assertAlmostEqual(row["occupancy"], 0.5)
            # A aporta 14 noches. Para frecuencia, los 15 días del intervalo
            # abarcan tres ocasiones, con detecciones en dos.
            self.assertEqual(int(row["total_occasions"]), 3)
            self.assertEqual(int(row["detected_occasions"]), 2)
            self.assertAlmostEqual(row["frequency"], 2 / 3)
            self.assertAlmostEqual(row["diurnality"], 0.5)
            self.assertEqual(set(metrics["interval_minutes"].astype(int)), {0, 30, 60, 1440})
            self.assertEqual(set(indicators["interval_minutes"].astype(int)), {0, 30, 60, 1440})
            indicator_rows = indicators[
                (indicators["scope_type"] == "project")
                & (indicators["scope_id"] == "1")
                & (indicators["event_id"] == "2025_1")
            ].set_index("interval_minutes")
            self.assertEqual(int(indicator_rows.loc[0, "images"]), 3)
            self.assertEqual(int(indicator_rows.loc[0, "independent_records"]), 3)
            self.assertEqual(int(indicator_rows.loc[30, "independent_records"]), 2)
            expected_effort = {"A": 14, "C": 0}
            self.assertEqual(deployments.set_index("deployment_id")["deployment_days"].to_dict(), expected_effort)
            self.assertEqual(map_rows.set_index("deployment_id")["deployment_days"].to_dict(), expected_effort)
            self.assertEqual(set(indicator_rows["camera_days"]), {14.0})
            self.assertTrue((reports / "quality_report.json").exists())
            self.assertTrue((reports / "quality_report.html").exists())
            self.assertTrue((reports / "quality_issues.csv").exists())
            self.assertTrue((reports / "excluded_project_summary.csv").exists())
            self.assertEqual(
                (reports / "gallery_optimization.json").read_text(encoding="utf-8"),
                '{"status":"preserved"}',
            )
            self.assertEqual(
                (reports / "gallery_optimization.csv").read_text(encoding="utf-8"),
                "status\npreserved\n",
            )
            self.assertFalse((output / "quality_report.json").exists())
            self.assertFalse((output / "quality_report.html").exists())
            self.assertFalse((output / "quality_issues.csv").exists())
            self.assertFalse((output / "releases").exists())
            self.assertTrue((output / ".gitkeep").is_file())
            self.assertTrue((reports / ".gitkeep").is_file())
            self.assertEqual(result["dashboard_title"], "Iniciativa de prueba")
            self.assertEqual(result["occasion_window_days"], 7)
            self.assertEqual(projects.loc[0, "Corporacion"], "CORPORACIÓN DE PRUEBA")
            self.assertEqual(result["raw_counts"]["images"], 6)
            self.assertEqual(result["silver_counts"]["fact_observation"], 3)
            self.assertEqual(result["project_outcome"], {"input": 1, "published": 1, "excluded": 0})
            self.assertEqual(
                result["source_archive"],
                {"file": "initiative-test.zip", "bytes": 12345, "sha256": "a" * 64},
            )
            historical_path = Path(result["historical_path"])
            self.assertTrue((historical_path / "data" / "manifest.json").is_file())
            self.assertTrue((historical_path / "reports" / "quality_report.html").is_file())
            execution_metadata = json.loads((historical_path / "execution.json").read_text(encoding="utf-8"))
            self.assertEqual(execution_metadata["display_name"], "Corte institucional noviembre 2026")
            self.assertEqual(execution_metadata["source_archive"]["file"], "initiative-test.zip")
            catalog = load_historical_catalog(history, output)
            self.assertEqual(len(catalog.executions), 1)
            self.assertTrue(catalog.executions[0].active)
            activated_data = root / "activated_data"
            activated_reports = root / "activated_reports"
            activation = activate_historical_execution(
                historical_path, activated_data, activated_reports
            )
            self.assertEqual(activation["status"], "activated")
            self.assertEqual(
                json.loads((activated_data / "manifest.json").read_text(encoding="utf-8"))["run_id"],
                result["run_id"],
            )
            self.assertTrue((activated_reports / "quality_report.html").is_file())
            (activated_data / "active-marker.txt").write_text("previous-data", encoding="utf-8")
            (activated_reports / "active-marker.txt").write_text("previous-reports", encoding="utf-8")
            replace_calls = {"count": 0}
            original_replace = history_module._replace_with_retries

            def fail_report_activation(source: Path, target: Path, attempts: int = 8) -> None:
                replace_calls["count"] += 1
                if replace_calls["count"] == 4:
                    raise PermissionError("simulated activation failure")
                original_replace(source, target, attempts)

            with patch(
                "red_otus_pipeline.history._replace_with_retries",
                side_effect=fail_report_activation,
            ):
                with self.assertRaises(PermissionError):
                    activate_historical_execution(
                        historical_path, activated_data, activated_reports
                    )
            self.assertEqual(
                (activated_data / "active-marker.txt").read_text(encoding="utf-8"),
                "previous-data",
            )
            self.assertEqual(
                (activated_reports / "active-marker.txt").read_text(encoding="utf-8"),
                "previous-reports",
            )
            self.assertEqual(result["excluded_project_summary"], [])
            self.assertIn("registros", result["project_summary"][0])
            self.assertNotIn("observaciones", result["project_summary"][0])
            report_data = json.loads((reports / "quality_report.json").read_text(encoding="utf-8"))
            report_rules = {item["rule"]: item for item in report_data["rules"]}
            self.assertEqual(report_rules["EVENT_NAME_MISSING"]["count"], 1)
            self.assertIn("subproject_name", report_rules["EVENT_NAME_MISSING"]["description"])
            self.assertEqual(report_rules["DEPLOYMENT_ORPHAN"]["count"], 1)
            self.assertGreaterEqual(result["quality_overview"]["situation_types"], 1)
            self.assertEqual(validate_release(output)["status"], "passed")
            self.assertIn("publish", progress_stages)

            published_manifest = (output / "manifest.json").read_text(encoding="utf-8")
            published_report = (reports / "quality_report.json").read_text(encoding="utf-8")

            history_only_result = run_pipeline(
                PipelineConfig(
                    raw_path=raw,
                    output_path=output,
                    reports_path=reports,
                    history_path=history,
                    execution_name="Consulta interna sin activar",
                    publish_active=False,
                    start_date=date(2025, 1, 1),
                    cutoff_date=date(2026, 9, 4),
                    dashboard_title="Resultado pendiente",
                    corporation_overrides=(("1", "CORPORACIÓN DE PRUEBA"),),
                )
            )
            self.assertFalse(history_only_result["active_published"])
            self.assertTrue(Path(history_only_result["historical_path"]).is_dir())
            self.assertTrue(
                Path(history_only_result["output_path"]).is_relative_to(
                    Path(history_only_result["historical_path"])
                )
            )
            self.assertEqual((output / "manifest.json").read_text(encoding="utf-8"), published_manifest)
            self.assertEqual((reports / "quality_report.json").read_text(encoding="utf-8"), published_report)
            history_catalog = load_historical_catalog(history, output)
            self.assertEqual(len(history_catalog.executions), 2)
            self.assertEqual(sum(item.active for item in history_catalog.executions), 1)
            inactive_entry = next(item for item in history_catalog.executions if not item.active)
            self.assertGreater(inactive_entry.size_bytes, 0)
            rename_historical_execution(inactive_entry.path, "Consulta interna renombrada")
            renamed_catalog = load_historical_catalog(history, output)
            renamed_entry = next(item for item in renamed_catalog.executions if not item.active)
            self.assertEqual(renamed_entry.display_name, "Consulta interna renombrada")
            with self.assertRaisesRegex(ValueError, "ejecución activa"):
                delete_historical_execution(historical_path, history, output)
            deleted_metadata = delete_historical_execution(renamed_entry.path, history, output)
            self.assertEqual(deleted_metadata["display_name"], "Consulta interna renombrada")
            self.assertFalse(renamed_entry.path.exists())
            self.assertEqual(len(load_historical_catalog(history, output).executions), 1)

            def cancel_before_publication(stage: str, _value: float, _message: str) -> None:
                if stage == "publish":
                    raise ProcessingCancelled()

            with self.assertRaises(ProcessingCancelled):
                run_pipeline(
                    PipelineConfig(
                        raw_path=raw, output_path=output, reports_path=reports,
                        start_date=date(2025, 1, 1), cutoff_date=date(2026, 9, 4),
                        dashboard_title="Ejecución cancelada",
                    ),
                    cancel_before_publication,
                )
            self.assertEqual((output / "manifest.json").read_text(encoding="utf-8"), published_manifest)


if __name__ == "__main__":
    unittest.main()
