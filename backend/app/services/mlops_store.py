"""SQLite persistence layer for registered models, MLflow experiment mirrors, pipeline runs, alerts, and monitoring snapshots."""

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from ..models.schemas import (
    AlertItem,
    ExperimentRun,
    ForecastMetrics,
    ModelStatus,
    PipelineRun,
    PipelineStageLog,
    PipelineStatus,
    RegisteredModel,
)


class MLOpsSQLiteStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS registered_models (
                    model_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    algorithm TEXT NOT NULL,
                    algorithm_key TEXT NOT NULL,
                    scope_key TEXT NOT NULL,
                    version TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    accuracy_pct REAL NOT NULL,
                    mae REAL NOT NULL,
                    rmse REAL NOT NULL,
                    wape REAL NOT NULL,
                    r2 REAL NOT NULL,
                    trained_at TEXT NOT NULL,
                    deployed_at TEXT,
                    description TEXT NOT NULL,
                    artifact_path TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS experiment_runs (
                    run_id TEXT PRIMARY KEY,
                    experiment_name TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    algorithm TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    hyperparameters_json TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    training_duration_sec REAL NOT NULL,
                    created_at TEXT NOT NULL,
                    artifact_uri TEXT NOT NULL,
                    status TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS pipeline_runs (
                    run_id TEXT PRIMARY KEY,
                    pipeline_name TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    status TEXT NOT NULL,
                    duration_sec REAL NOT NULL,
                    stages_json TEXT NOT NULL,
                    triggered_by TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS alerts (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    message TEXT NOT NULL,
                    source TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    is_read INTEGER NOT NULL DEFAULT 0,
                    action_url TEXT
                );

                CREATE TABLE IF NOT EXISTS monitoring_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    model_version TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS prediction_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    latency_ms REAL NOT NULL,
                    success INTEGER NOT NULL DEFAULT 1
                );
                """
            )

    # ---------- Models ----------
    def save_model(self, model: RegisteredModel, algorithm_key: str, scope_key: str, artifact_path: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO registered_models (
                    model_id, name, algorithm, algorithm_key, scope_key, version, stage,
                    dataset_version, accuracy_pct, mae, rmse, wape, r2,
                    trained_at, deployed_at, description, artifact_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    model.model_id,
                    model.name,
                    model.algorithm,
                    algorithm_key,
                    scope_key,
                    model.version,
                    model.stage.value,
                    model.dataset_version,
                    model.accuracy_pct,
                    model.mae,
                    model.rmse,
                    model.wape,
                    model.r2,
                    model.trained_at,
                    model.deployed_at,
                    model.description,
                    artifact_path,
                ),
            )

    def list_models(self) -> list[RegisteredModel]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM registered_models ORDER BY trained_at DESC, model_id DESC"
            ).fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_model_record(self, model_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM registered_models WHERE model_id = ?", (model_id,)
            ).fetchone()
        return dict(row) if row else None

    def get_production_model_record(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM registered_models WHERE stage = ? ORDER BY deployed_at DESC LIMIT 1",
                (ModelStatus.PRODUCTION.value,),
            ).fetchone()
        return dict(row) if row else None

    def find_model_by_algorithm(self, algorithm_key: str, scope_key: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM registered_models
                WHERE algorithm_key = ? AND scope_key = ?
                ORDER BY trained_at DESC LIMIT 1
                """,
                (algorithm_key, scope_key),
            ).fetchone()
        return dict(row) if row else None

    def set_production_model(self, model_id: str, deployed_at: str) -> RegisteredModel:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM registered_models WHERE model_id = ?", (model_id,)
            ).fetchone()
            if not row:
                raise ValueError(f"Model ID {model_id} not found")
            conn.execute(
                "UPDATE registered_models SET stage = ? WHERE stage = ? AND model_id != ?",
                (ModelStatus.ARCHIVED.value, ModelStatus.PRODUCTION.value, model_id),
            )
            conn.execute(
                "UPDATE registered_models SET stage = ?, deployed_at = ? WHERE model_id = ?",
                (ModelStatus.PRODUCTION.value, deployed_at, model_id),
            )
            updated = conn.execute(
                "SELECT * FROM registered_models WHERE model_id = ?", (model_id,)
            ).fetchone()
        return self._row_to_model(updated)

    def archive_model(self, model_id: str) -> RegisteredModel:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM registered_models WHERE model_id = ?", (model_id,)
            ).fetchone()
            if not row:
                raise ValueError(f"Model ID {model_id} not found")
            if row["stage"] == ModelStatus.PRODUCTION.value:
                raise RuntimeError("Cannot archive the active Production model; deploy another version first.")
            conn.execute(
                "UPDATE registered_models SET stage = ? WHERE model_id = ?",
                (ModelStatus.ARCHIVED.value, model_id),
            )
            updated = conn.execute(
                "SELECT * FROM registered_models WHERE model_id = ?", (model_id,)
            ).fetchone()
        return self._row_to_model(updated)

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> RegisteredModel:
        return RegisteredModel(
            model_id=row["model_id"],
            name=row["name"],
            algorithm=row["algorithm"],
            version=row["version"],
            stage=ModelStatus(row["stage"]),
            dataset_version=row["dataset_version"],
            accuracy_pct=float(row["accuracy_pct"]),
            mae=float(row["mae"]),
            rmse=float(row["rmse"]),
            wape=float(row["wape"]),
            r2=float(row["r2"]),
            trained_at=row["trained_at"],
            deployed_at=row["deployed_at"],
            description=row["description"],
        )

    # ---------- Experiments ----------
    def save_experiment(self, exp: ExperimentRun) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO experiment_runs (
                    run_id, experiment_name, model_name, algorithm, dataset_version,
                    hyperparameters_json, metrics_json, training_duration_sec,
                    created_at, artifact_uri, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    exp.run_id,
                    exp.experiment_name,
                    exp.model_name,
                    exp.algorithm,
                    exp.dataset_version,
                    json.dumps(exp.hyperparameters),
                    exp.metrics.model_dump_json(),
                    exp.training_duration_sec,
                    exp.created_at,
                    exp.artifact_uri,
                    exp.status,
                ),
            )

    def list_experiments(self) -> list[ExperimentRun]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM experiment_runs ORDER BY created_at DESC, run_id DESC LIMIT 100"
            ).fetchall()
        results: list[ExperimentRun] = []
        for r in rows:
            results.append(
                ExperimentRun(
                    run_id=r["run_id"],
                    experiment_name=r["experiment_name"],
                    model_name=r["model_name"],
                    algorithm=r["algorithm"],
                    dataset_version=r["dataset_version"],
                    hyperparameters=json.loads(r["hyperparameters_json"]),
                    metrics=ForecastMetrics(**json.loads(r["metrics_json"])),
                    training_duration_sec=float(r["training_duration_sec"]),
                    created_at=r["created_at"],
                    artifact_uri=r["artifact_uri"],
                    status=r["status"],
                )
            )
        return results

    # ---------- Pipeline Runs ----------
    def save_pipeline_run(self, run: PipelineRun) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO pipeline_runs (
                    run_id, pipeline_name, started_at, completed_at,
                    status, duration_sec, stages_json, triggered_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.run_id,
                    run.pipeline_name,
                    run.started_at,
                    run.completed_at,
                    run.status.value,
                    run.duration_sec,
                    json.dumps([s.model_dump() for s in run.stages]),
                    run.triggered_by,
                ),
            )

    def list_pipeline_runs(self) -> list[PipelineRun]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM pipeline_runs ORDER BY started_at DESC, run_id DESC LIMIT 50"
            ).fetchall()
        runs: list[PipelineRun] = []
        for r in rows:
            stages = [PipelineStageLog(**s) for s in json.loads(r["stages_json"])]
            runs.append(
                PipelineRun(
                    run_id=r["run_id"],
                    pipeline_name=r["pipeline_name"],
                    started_at=r["started_at"],
                    completed_at=r["completed_at"],
                    status=PipelineStatus(r["status"]),
                    duration_sec=float(r["duration_sec"]),
                    stages=stages,
                    triggered_by=r["triggered_by"],
                )
            )
        return runs

    # ---------- Alerts ----------
    def replace_alerts(self, alerts: list[AlertItem]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM alerts")
            for a in alerts:
                conn.execute(
                    """
                    INSERT INTO alerts (
                        id, title, category, severity, message, source, timestamp, is_read, action_url
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        a.id,
                        a.title,
                        a.category.value,
                        a.severity.value,
                        a.message,
                        a.source,
                        a.timestamp,
                        1 if a.is_read else 0,
                        a.action_url,
                    ),
                )

    def add_alert(self, alert: AlertItem) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO alerts (
                    id, title, category, severity, message, source, timestamp, is_read, action_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alert.id,
                    alert.title,
                    alert.category.value,
                    alert.severity.value,
                    alert.message,
                    alert.source,
                    alert.timestamp,
                    1 if alert.is_read else 0,
                    alert.action_url,
                ),
            )

    def list_alerts(self) -> list[AlertItem]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM alerts ORDER BY timestamp DESC LIMIT 100").fetchall()
        return [
            AlertItem(
                id=r["id"],
                title=r["title"],
                category=r["category"],
                severity=r["severity"],
                message=r["message"],
                source=r["source"],
                timestamp=r["timestamp"],
                is_read=bool(r["is_read"]),
                action_url=r["action_url"],
            )
            for r in rows
        ]

    # ---------- Monitoring & Prediction Metrics ----------
    def save_monitoring_snapshot(self, timestamp: str, model_id: str, model_version: str, payload: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO monitoring_snapshots (timestamp, model_id, model_version, payload_json)
                VALUES (?, ?, ?, ?)
                """,
                (timestamp, model_id, model_version, json.dumps(payload)),
            )

    def record_prediction_event(self, timestamp: str, latency_ms: float, success: bool = True) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO prediction_events (timestamp, latency_ms, success) VALUES (?, ?, ?)",
                (timestamp, latency_ms, 1 if success else 0),
            )

    def get_prediction_stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) as total,
                       COALESCE(AVG(latency_ms), 0.0) as avg_latency,
                       COALESCE(SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END), 0) as errors
                FROM prediction_events
                """
            ).fetchone()
        total = int(row["total"]) if row else 0
        errors = int(row["errors"]) if row else 0
        avg_lat = round(float(row["avg_latency"]), 2) if row else 0.0
        err_rate = round((errors / total) * 100.0, 2) if total > 0 else 0.0
        return {
            "prediction_count": total,
            "avg_latency_ms": avg_lat,
            "error_rate_pct": err_rate,
        }
