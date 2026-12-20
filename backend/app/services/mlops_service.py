"""Real MLOps lifecycle coordinator: MLflow tracking, joblib persistence, 10-stage pipeline, drift monitoring, and APScheduler."""

import hashlib
import logging
import os
import time
import uuid
from datetime import datetime
from typing import Any

import joblib

try:
    import mlflow
except ImportError:
    mlflow = None  # type: ignore[assignment]

try:
    from apscheduler.schedulers.background import BackgroundScheduler
except ImportError:
    BackgroundScheduler = None  # type: ignore[assignment,misc]

from ..models.schemas import (
    AlertCategory,
    AlertItem,
    AlertSeverity,
    ExperimentRun,
    ModelStatus,
    MonitoringOverview,
    PipelineRun,
    PipelineStageLog,
    PipelineStatus,
    RegisteredModel,
)
from .data_service import data_service
from .data_validation import clean_sales_dataframe, validate_sales_dataframe
from .drift_monitor import evaluate_drift
from .inventory_service import inventory_service
from .ml_features import FEATURE_COLUMNS, aggregate_daily_series, build_training_features
from .ml_training import (
    TrainedForecastArtifact,
    train_and_evaluate_model,
)
from .mlops_store import MLOpsSQLiteStore

logger = logging.getLogger("demandflow.mlops")

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_MLRUNS_DIR = "/tmp/demandflow_mlruns" if os.environ.get("VERCEL") else os.path.join(BACKEND_DIR, "mlruns")


def _compute_df_hash(df) -> str:
    payload = f"{len(df)}:{list(df.columns)}:{df['units_sold'].sum() if 'units_sold' in df else 0}".encode()
    return hashlib.sha256(payload).hexdigest()[:10]


def evaluate_quality_gate(
    challenger_wape: float,
    baseline_wape: float,
    champion_wape: float | None,
    min_improvement_pp: float = 0.1,
) -> tuple[bool, str]:
    """
    Promote a challenger only if it beats the seasonal-naive baseline AND improves on
    the current Production champion by >= `min_improvement_pp` percentage points.
    """
    if challenger_wape >= baseline_wape:
        return (
            False,
            f"Rejected: challenger WAPE ({challenger_wape:.2f}%) did not beat seasonal-naive baseline ({baseline_wape:.2f}%).",
        )
    if champion_wape is None:
        return (
            True,
            f"Approved: initial champion WAPE ({challenger_wape:.2f}%) beat seasonal-naive baseline ({baseline_wape:.2f}%).",
        )
    improvement = champion_wape - challenger_wape
    if improvement >= min_improvement_pp:
        return (
            True,
            f"Approved: challenger WAPE ({challenger_wape:.2f}%) improved over champion ({champion_wape:.2f}%) by {improvement:.2f}pp (>= {min_improvement_pp:.2f}pp).",
        )
    return (
        False,
        f"Held champion: challenger WAPE ({challenger_wape:.2f}%) improved by {improvement:.2f}pp (< required {min_improvement_pp:.2f}pp over champion {champion_wape:.2f}%).",
    )


class MLOpsService:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance.initialized = False
        return cls._instance

    def __init__(self):
        if self.initialized:
            return

        self.mlruns_dir = os.environ.get("MLRUNS_DIR", DEFAULT_MLRUNS_DIR)
        os.makedirs(self.mlruns_dir, exist_ok=True)
        self.artifacts_dir = os.environ.get("MODEL_ARTIFACTS_DIR", os.path.join(self.mlruns_dir, "artifacts"))
        os.makedirs(self.artifacts_dir, exist_ok=True)
        os.makedirs(os.path.join(self.artifacts_dir, "scopes"), exist_ok=True)

        default_mlflow_db = os.path.join(self.mlruns_dir, "mlflow.db").replace("\\", "/")
        self.mlflow_uri = os.environ.get("MLFLOW_TRACKING_URI", f"sqlite:///{default_mlflow_db}")
        if mlflow is not None:
            mlflow.set_tracking_uri(self.mlflow_uri)
            try:
                mlflow.set_experiment("demand_forecast_mlops")
            except Exception as exc:
                logger.warning("Failed to set MLflow experiment (%s); continuing with SQLite registry.", exc)

        db_path = os.environ.get("MLOPS_DB_PATH", os.path.join(self.mlruns_dir, "demandflow_mlops.db"))
        self.store = MLOpsSQLiteStore(db_path=db_path)

        self.quality_gate_min_improvement = float(os.environ.get("QUALITY_GATE_MIN_IMPROVEMENT", "0.1"))
        self.auto_retrain_on_drift = os.environ.get("AUTO_RETRAIN_ON_DRIFT", "false").lower() == "true"
        self.scheduler: BackgroundScheduler | None = None
        self._artifact_memory_cache: dict[str, TrainedForecastArtifact] = {}

        if not self.store.list_models():
            logger.info("Model registry is empty; running initial bootstrap pipeline.")
            self.run_pipeline(
                pipeline_name="Initial-Bootstrap-Training-Pipeline",
                trigger="startup_bootstrap",
                enable_tuning=False,
            )

        self.initialized = True

    # ---------- Dynamic properties backed by SQLite ----------
    @property
    def models(self) -> list[RegisteredModel]:
        return self.store.list_models()

    @property
    def experiments(self) -> list[ExperimentRun]:
        return self.store.list_experiments()

    @property
    def pipeline_runs(self) -> list[PipelineRun]:
        return self.store.list_pipeline_runs()

    @property
    def alerts(self) -> list[AlertItem]:
        return self.store.list_alerts()

    # ---------- Artifact Persistence & Serving Lookup ----------
    def _load_artifact_from_disk(self, artifact_path: str) -> TrainedForecastArtifact | None:
        if artifact_path in self._artifact_memory_cache:
            return self._artifact_memory_cache[artifact_path]
        if artifact_path and os.path.exists(artifact_path):
            art: TrainedForecastArtifact = joblib.load(artifact_path)
            self._artifact_memory_cache[artifact_path] = art
            return art
        return None

    def get_production_record(self) -> dict[str, Any] | None:
        return self.store.get_production_model_record()

    def get_serving_artifact(
        self,
        requested_model: str | None,
        scope_key: str,
        daily_series,
        horizon_days: int = 30,
    ) -> TrainedForecastArtifact:
        """
        Serve from persisted Production joblib artifact without retraining per request.
        If `requested_model` is 'production'/'auto'/None, resolves the current Production registry model.
        Falls back to training only when no persisted artifact exists for the requested scope/model,
        and logs that fallback clearly.
        """
        model_choice = (requested_model or "production").strip().lower()
        prod_rec = self.store.get_production_model_record()

        # Resolve target algorithm when caller asks for active production model
        if model_choice in ("production", "auto", ""):
            if prod_rec and prod_rec["scope_key"] == scope_key:
                loaded = self._load_artifact_from_disk(prod_rec["artifact_path"])
                if loaded is not None:
                    return loaded
            if prod_rec:
                model_choice = prod_rec["algorithm_key"]
            else:
                logger.warning("No Production model registered; falling back to training ensemble.")
                model_choice = "ensemble"

        # 1. Check main registry for exact (algorithm_key, scope_key)
        reg_rec = self.store.find_model_by_algorithm(model_choice, scope_key)
        if reg_rec:
            loaded = self._load_artifact_from_disk(reg_rec["artifact_path"])
            if loaded is not None:
                return loaded

        # 2. Check scope-specific joblib cache on disk
        scope_digest = hashlib.sha256(f"{scope_key}:{model_choice}".encode()).hexdigest()[:16]
        scope_path = os.path.join(self.artifacts_dir, "scopes", f"{scope_digest}.joblib")
        loaded_scope = self._load_artifact_from_disk(scope_path)
        if loaded_scope is not None:
            return loaded_scope

        # 3. Fallback: train once for this unseen (scope_key, model_choice) and persist to joblib
        logger.info(
            "No persisted artifact found for scope=%s, model=%s; training and persisting fallback artifact.",
            scope_key,
            model_choice,
        )
        featured_df = build_training_features(daily_series, target_col="units_sold", drop_warmup=True)
        artifact = train_and_evaluate_model(
            featured_df=featured_df,
            model_key=model_choice,
            scope_key=scope_key,
            horizon_days=min(horizon_days, 30),
            enable_tuning=False,
            version=prod_rec["version"] if prod_rec else "v1.0.0-scope",
        )
        joblib.dump(artifact, scope_path)
        self._artifact_memory_cache[scope_path] = artifact
        return artifact

    def record_prediction(self, latency_ms: float, success: bool = True) -> None:
        self.store.record_prediction_event(
            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            latency_ms=round(latency_ms, 2),
            success=success,
        )

    # ---------- 10-Stage Real Pipeline ----------
    def run_pipeline(
        self,
        pipeline_name: str = "Production-Demand-Retraining-Pipeline",
        trigger: str = "manual",
        enable_tuning: bool = False,
        n_tuning_trials: int = 8,
    ) -> PipelineRun:
        start_wall = time.perf_counter()
        started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        run_id = f"pipe_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
        stages: list[PipelineStageLog] = []
        overall_status = PipelineStatus.COMPLETED

        default_scope = "comp_abc|all|all|all|aggregate"

        try:
            # 1. Ingest
            t0 = time.perf_counter()
            raw_df = data_service.sales_df.copy()
            ds_hash = _compute_df_hash(raw_df)
            ds_version = f"ds_{ds_hash}"
            stages.append(
                PipelineStageLog(
                    stage_name="1. Ingest",
                    status="completed",
                    duration_sec=round(time.perf_counter() - t0, 3),
                    logs=[f"Ingested {len(raw_df)} sales records across {len(data_service.warehouses)} warehouses (hash={ds_hash})."],
                    metrics={"rows": len(raw_df), "dataset_version": ds_version},
                )
            )

            # 2. Validate (Pandera + statistical checks)
            t0 = time.perf_counter()
            val_report = validate_sales_dataframe(raw_df)
            val_status = "completed" if val_report.invalid_rows == 0 else "warning"
            stages.append(
                PipelineStageLog(
                    stage_name="2. Validate",
                    status=val_status,
                    duration_sec=round(time.perf_counter() - t0, 3),
                    logs=[
                        f"Pandera validation complete: quality={val_report.quality_score}%, valid={val_report.valid_rows}/{val_report.total_rows}, duplicates={val_report.duplicate_rows_count}, outliers={val_report.outliers_detected}."
                    ]
                    + val_report.issues[:3],
                    metrics={"quality_score": val_report.quality_score, "invalid_rows": val_report.invalid_rows},
                )
            )

            # 3. Clean
            t0 = time.perf_counter()
            clean_df = clean_sales_dataframe(raw_df)
            removed_rows = len(raw_df) - len(clean_df)
            stages.append(
                PipelineStageLog(
                    stage_name="3. Clean",
                    status="completed",
                    duration_sec=round(time.perf_counter() - t0, 3),
                    logs=[f"Cleaned dataset: {len(clean_df)} valid chronological rows retained ({removed_rows} removed)."],
                    metrics={"cleaned_rows": len(clean_df), "removed_rows": removed_rows},
                )
            )

            # 4. Features
            t0 = time.perf_counter()
            daily_series = aggregate_daily_series(clean_df)
            featured_df = build_training_features(daily_series, target_col="units_sold", drop_warmup=True)
            stages.append(
                PipelineStageLog(
                    stage_name="4. Features",
                    status="completed",
                    duration_sec=round(time.perf_counter() - t0, 3),
                    logs=[
                        f"Engineered {len(FEATURE_COLUMNS)} leak-free features across {len(featured_df)} daily observations.",
                        f"Features: {', '.join(FEATURE_COLUMNS[:8])}...",
                    ],
                    metrics={"featured_rows": len(featured_df), "feature_count": len(FEATURE_COLUMNS)},
                )
            )

            # 5. Train candidates
            t0 = time.perf_counter()
            candidate_keys = ["seasonal_naive", "random_forest", "gradient_boosting", "lightgbm", "ensemble"]
            trained_artifacts: dict[str, TrainedForecastArtifact] = {}
            train_durations: dict[str, float] = {}
            for m_key in candidate_keys:
                m_t0 = time.perf_counter()
                art = train_and_evaluate_model(
                    featured_df=featured_df,
                    model_key=m_key,
                    scope_key=default_scope,
                    horizon_days=14,
                    enable_tuning=enable_tuning if m_key in ("random_forest", "gradient_boosting", "lightgbm") else False,
                    n_tuning_trials=n_tuning_trials,
                    dataset_hash=ds_hash,
                )
                trained_artifacts[m_key] = art
                train_durations[m_key] = round(time.perf_counter() - m_t0, 2)

            stages.append(
                PipelineStageLog(
                    stage_name="5. Train",
                    status="completed",
                    duration_sec=round(time.perf_counter() - t0, 3),
                    logs=[
                        f"Trained {len(candidate_keys)} candidates (tuning={'on' if enable_tuning else 'off'}): "
                        + ", ".join(f"{k} ({train_durations[k]}s)" for k in candidate_keys)
                    ],
                    metrics={"candidates_trained": len(candidate_keys)},
                )
            )

            # 6. Evaluate
            t0 = time.perf_counter()
            ml_candidates = ["random_forest", "gradient_boosting", "lightgbm", "ensemble"]
            best_key = min(ml_candidates, key=lambda k: trained_artifacts[k].holdout_metrics.wape)
            best_artifact = trained_artifacts[best_key]
            baseline_wape = trained_artifacts["seasonal_naive"].holdout_metrics.wape

            eval_logs = [
                f"{k}: WAPE={trained_artifacts[k].holdout_metrics.wape}% (CV {trained_artifacts[k].backtest_summary.wape_mean}+/-{trained_artifacts[k].backtest_summary.wape_std}%), MAE={trained_artifacts[k].holdout_metrics.mae}, R2={trained_artifacts[k].holdout_metrics.r2}, Cov90={trained_artifacts[k].backtest_summary.empirical_coverage_90}%"
                for k in candidate_keys
            ]
            stages.append(
                PipelineStageLog(
                    stage_name="6. Evaluate",
                    status="completed",
                    duration_sec=round(time.perf_counter() - t0, 3),
                    logs=eval_logs,
                    metrics={
                        "best_candidate": best_key,
                        "best_wape": best_artifact.holdout_metrics.wape,
                        "baseline_seasonal_naive_wape": baseline_wape,
                    },
                )
            )

            # 7. Quality Gate
            t0 = time.perf_counter()
            current_prod = self.store.get_production_model_record()
            champion_wape = float(current_prod["wape"]) if current_prod else None
            gate_passed, gate_reason = evaluate_quality_gate(
                challenger_wape=best_artifact.holdout_metrics.wape,
                baseline_wape=baseline_wape,
                champion_wape=champion_wape,
                min_improvement_pp=self.quality_gate_min_improvement,
            )
            stages.append(
                PipelineStageLog(
                    stage_name="7. Quality Gate",
                    status="completed" if gate_passed else "warning",
                    duration_sec=round(time.perf_counter() - t0, 3),
                    logs=[gate_reason],
                    metrics={"gate_passed": gate_passed, "challenger": best_key},
                )
            )

            # 8. Register (MLflow + joblib + SQLite)
            t0 = time.perf_counter()
            existing_count = len(self.store.list_models())
            version_tag = f"v1.{(existing_count // len(candidate_keys))}.0"
            registered_ids: dict[str, str] = {}
            reg_logs: list[str] = []

            for m_key, art in trained_artifacts.items():
                model_id = f"mod_{m_key}_{uuid.uuid4().hex[:6]}"
                art.version = version_tag
                artifact_path = os.path.join(self.artifacts_dir, f"{model_id}.joblib")
                joblib.dump(art, artifact_path)
                self._artifact_memory_cache[artifact_path] = art

                exp_run_id = self._log_to_mlflow_and_store(
                    art=art,
                    m_key=m_key,
                    version_tag=version_tag,
                    ds_version=ds_version,
                    artifact_path=artifact_path,
                    duration_sec=train_durations[m_key],
                )

                initial_stage = ModelStatus.STAGING if m_key == best_key else ModelStatus.DEVELOPMENT
                reg_model = RegisteredModel(
                    model_id=model_id,
                    name=f"DemandFlow-{m_key.replace('_', '-').title()}",
                    algorithm=art.display_name,
                    version=version_tag,
                    stage=initial_stage,
                    dataset_version=ds_version,
                    accuracy_pct=round(max(0.0, 100.0 - art.holdout_metrics.wape), 2),
                    mae=art.holdout_metrics.mae,
                    rmse=art.holdout_metrics.rmse,
                    wape=art.holdout_metrics.wape,
                    r2=art.holdout_metrics.r2,
                    trained_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    deployed_at=None,
                    description=(
                        f"CV WAPE {art.backtest_summary.wape_mean}+/-{art.backtest_summary.wape_std}%, "
                        f"Skill vs Seasonal Naive {art.backtest_summary.skill_score_vs_seasonal_naive:+.3f}, "
                        f"90% Conformal Coverage {art.backtest_summary.empirical_coverage_90}%."
                    ),
                )
                self.store.save_model(reg_model, algorithm_key=m_key, scope_key=default_scope, artifact_path=artifact_path)
                registered_ids[m_key] = model_id
                reg_logs.append(f"Registered {model_id} ({m_key} {version_tag}) | mlflow_run={exp_run_id}")

            stages.append(
                PipelineStageLog(
                    stage_name="8. Register",
                    status="completed",
                    duration_sec=round(time.perf_counter() - t0, 3),
                    logs=reg_logs[:5],
                    metrics={"version": version_tag, "registered_count": len(registered_ids)},
                )
            )

            # 9. Promote
            t0 = time.perf_counter()
            if gate_passed:
                promoted = self.store.set_production_model(
                    registered_ids[best_key],
                    deployed_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                )
                promote_msg = f"Promoted {promoted.model_id} ({promoted.name} {promoted.version}) to PRODUCTION."
            else:
                champion_name = current_prod["model_id"] if current_prod else "none"
                promote_msg = f"Retained existing champion ({champion_name}); candidate {registered_ids[best_key]} left in STAGING."

            stages.append(
                PipelineStageLog(
                    stage_name="9. Promote",
                    status="completed" if gate_passed else "warning",
                    duration_sec=round(time.perf_counter() - t0, 3),
                    logs=[promote_msg],
                    metrics={"promoted": gate_passed},
                )
            )

            # 10. Monitor & Real Alerts
            t0 = time.perf_counter()
            mon = self.get_monitoring_overview()
            self._generate_real_alerts(mon, run_id, promote_msg)
            stages.append(
                PipelineStageLog(
                    stage_name="10. Monitor",
                    status="completed",
                    duration_sec=round(time.perf_counter() - t0, 3),
                    logs=[
                        f"KS drift check complete: score={mon.data_drift_score}, drift_detected={mon.drift_detected}, live_mae={mon.current_mae} (baseline={mon.baseline_mae})."
                    ],
                    metrics={"data_drift_score": mon.data_drift_score, "drift_detected": mon.drift_detected},
                )
            )

        except Exception as exc:
            logger.exception("Pipeline %s failed: %s", run_id, exc)
            overall_status = PipelineStatus.FAILED
            stages.append(
                PipelineStageLog(
                    stage_name="Pipeline Error",
                    status="failed",
                    duration_sec=0.0,
                    logs=[str(exc)],
                )
            )

        total_dur = round(time.perf_counter() - start_wall, 2)
        completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        pipe_run = PipelineRun(
            run_id=run_id,
            pipeline_name=pipeline_name,
            started_at=started_at,
            completed_at=completed_at,
            status=overall_status,
            duration_sec=total_dur,
            stages=stages,
            triggered_by=trigger,
        )
        self.store.save_pipeline_run(pipe_run)
        return pipe_run

    def _log_to_mlflow_and_store(
        self,
        art: TrainedForecastArtifact,
        m_key: str,
        version_tag: str,
        ds_version: str,
        artifact_path: str,
        duration_sec: float,
    ) -> str:
        run_id = f"run_{m_key}_{uuid.uuid4().hex[:8]}"
        mlflow_artifact_uri = artifact_path
        clean_params = {
            "model_key": m_key,
            "scope_key": art.scope_key,
            "dataset_version": ds_version,
            "features": ",".join(art.feature_cols),
            "cv_splits": art.backtest_summary.n_splits,
            "cv_gap": art.backtest_summary.gap,
        }
        for k, v in art.hyperparameters.items():
            clean_params[f"hp_{k}"] = str(v)[:200]

        if mlflow is not None:
            try:
                with mlflow.start_run(run_name=f"{m_key}_{version_tag}") as active_run:
                    run_id = active_run.info.run_id
                    mlflow.log_params(clean_params)
                    mlflow.log_metrics(
                        {
                            "holdout_wape": art.holdout_metrics.wape,
                            "holdout_mae": art.holdout_metrics.mae,
                            "holdout_rmse": art.holdout_metrics.rmse,
                            "holdout_mape": art.holdout_metrics.mape,
                            "holdout_r2": art.holdout_metrics.r2,
                            "cv_wape_mean": art.backtest_summary.wape_mean,
                            "cv_wape_std": art.backtest_summary.wape_std,
                            "skill_score": art.backtest_summary.skill_score_vs_seasonal_naive,
                            "empirical_coverage_90": art.backtest_summary.empirical_coverage_90,
                        }
                    )
                    mlflow.log_artifact(artifact_path)
                    mlflow_artifact_uri = active_run.info.artifact_uri
            except Exception as exc:
                logger.warning("MLflow logging failed (%s); mirrored run %s to SQLite.", exc, run_id)

        exp = ExperimentRun(
            run_id=run_id,
            experiment_name="demand_forecast_mlops",
            model_name=f"DemandFlow-{m_key.replace('_', '-').title()}",
            algorithm=art.display_name,
            dataset_version=ds_version,
            hyperparameters={
                "model_key": m_key,
                "features_count": len(art.feature_cols),
                "cv_wape": f"{art.backtest_summary.wape_mean}% +/- {art.backtest_summary.wape_std}%",
                "skill_score": art.backtest_summary.skill_score_vs_seasonal_naive,
                "coverage_90_pct": art.backtest_summary.empirical_coverage_90,
                "ensemble_weights": art.ensemble_weights,
                "ensemble_beats_best": art.ensemble_beats_best_member,
                "raw_hyperparameters": {k: str(v) for k, v in art.hyperparameters.items()},
            },
            metrics=art.holdout_metrics,
            training_duration_sec=duration_sec,
            created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            artifact_uri=mlflow_artifact_uri,
            status="FINISHED",
        )
        self.store.save_experiment(exp)
        return run_id

    def _generate_real_alerts(self, mon: MonitoringOverview, run_id: str, promote_msg: str) -> None:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        alerts: list[AlertItem] = []

        # 1. Real Inventory Alerts
        recs = inventory_service.get_recommendations()
        for rec in recs:
            if rec.stockout_risk == "Critical":
                alerts.append(
                    AlertItem(
                        id=f"alt_stock_crit_{rec.product_id}",
                        title=f"Critical Stockout Risk: {rec.product_name}",
                        category=AlertCategory.EXPECTED_STOCKOUT,
                        severity=AlertSeverity.CRITICAL,
                        message=(
                            f"{rec.warehouse_name} holds {rec.current_stock} units "
                            f"(ROP={rec.reorder_point}, 7d demand={rec.predicted_demand_7d}, shortage={rec.expected_shortage})."
                        ),
                        source="Inventory Optimization Engine",
                        timestamp=now_str,
                        is_read=False,
                        action_url="/dashboard/inventory",
                    )
                )
            elif rec.stockout_risk == "High":
                alerts.append(
                    AlertItem(
                        id=f"alt_stock_high_{rec.product_id}",
                        title=f"Low Stock Warning: {rec.product_name}",
                        category=AlertCategory.INVENTORY_SHORTAGE,
                        severity=AlertSeverity.HIGH,
                        message=(
                            f"{rec.warehouse_name} stock ({rec.current_stock}) is below ROP ({rec.reorder_point} units)."
                        ),
                        source="Inventory Optimization Engine",
                        timestamp=now_str,
                        is_read=False,
                        action_url="/dashboard/inventory",
                    )
                )

        # 2. Real Drift & Live Error Alerts
        if mon.drift_detected or mon.prediction_drift_detected:
            drifted_names = [d["feature"] for d in mon.feature_drift_details if d.get("drift")]
            alerts.append(
                AlertItem(
                    id=f"alt_drift_{run_id}",
                    title="Statistical Feature / Prediction Drift Detected",
                    category=AlertCategory.DATA_DRIFT,
                    severity=AlertSeverity.MEDIUM,
                    message=(
                        f"KS test detected drift (avg KS={mon.data_drift_score}) across features: "
                        f"{', '.join(drifted_names) or 'prediction distribution'}."
                    ),
                    source="SciPy KS Drift Monitor",
                    timestamp=now_str,
                    is_read=False,
                    action_url="/dashboard/monitoring",
                )
            )

        if mon.baseline_mae > 0 and mon.current_mae > mon.baseline_mae * 1.25:
            alerts.append(
                AlertItem(
                    id=f"alt_mae_{run_id}",
                    title="Rolling Prediction Error Exceeded Threshold",
                    category=AlertCategory.ACCURACY_DROP,
                    severity=AlertSeverity.HIGH,
                    message=f"Rolling live MAE ({mon.current_mae}) exceeded 1.25x baseline ({mon.baseline_mae}).",
                    source="Live Error Monitor",
                    timestamp=now_str,
                    is_read=False,
                    action_url="/dashboard/monitoring",
                )
            )

        # 3. Pipeline Event Alert
        alerts.append(
            AlertItem(
                id=f"alt_pipe_{run_id}",
                title="MLOps Retraining Pipeline Executed",
                category=AlertCategory.SYSTEM,
                severity=AlertSeverity.LOW,
                message=promote_msg,
                source="MLOps Pipeline Coordinator",
                timestamp=now_str,
                is_read=True,
                action_url="/dashboard/pipeline",
            )
        )

        self.store.replace_alerts(alerts)

    # ---------- Monitoring & Registry Operations ----------
    def get_monitoring_overview(self) -> MonitoringOverview:
        prod_rec = self.store.get_production_model_record()
        if not prod_rec:
            models = self.store.list_models()
            if not models:
                raise RuntimeError("No registered models found in MLOps registry.")
            prod_rec = self.store.get_model_record(models[0].model_id)

        artifact = self._load_artifact_from_disk(prod_rec["artifact_path"])
        if artifact is None:
            daily = aggregate_daily_series(data_service.sales_df)
            featured = build_training_features(daily, target_col="units_sold", drop_warmup=True)
            artifact = train_and_evaluate_model(
                featured_df=featured,
                model_key=prod_rec["algorithm_key"],
                scope_key=prod_rec["scope_key"],
            )
            joblib.dump(artifact, prod_rec["artifact_path"])

        drift_report = evaluate_drift(artifact, data_service.sales_df)
        pred_stats = self.store.get_prediction_stats()

        overview = MonitoringOverview(
            timestamp=drift_report["timestamp"],
            model_id=prod_rec["model_id"],
            model_version=prod_rec["version"],
            prediction_count_24h=pred_stats["prediction_count"],
            avg_latency_ms=pred_stats["avg_latency_ms"],
            error_rate_pct=pred_stats["error_rate_pct"],
            data_freshness_hours=drift_report["data_freshness_hours"],
            data_drift_score=drift_report["data_drift_score"],
            drift_detected=drift_report["drift_detected"],
            feature_drift_details=drift_report["feature_drift_details"],
            prediction_drift_detected=drift_report["prediction_drift_detected"],
            current_mae=drift_report["current_mae"],
            baseline_mae=drift_report["baseline_mae"],
        )

        self.store.save_monitoring_snapshot(
            timestamp=overview.timestamp,
            model_id=overview.model_id,
            model_version=overview.model_version,
            payload=overview.model_dump(),
        )
        return overview

    def deploy_model(self, model_id: str) -> RegisteredModel:
        deployed = self.store.set_production_model(
            model_id=model_id,
            deployed_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        self.store.add_alert(
            AlertItem(
                id=f"alt_deploy_{uuid.uuid4().hex[:6]}",
                title=f"Model Deployed to Production: {deployed.name}",
                category=AlertCategory.SYSTEM,
                severity=AlertSeverity.LOW,
                message=f"Model {deployed.model_id} ({deployed.version}) is now serving live forecasts.",
                source="MLOps Model Registry",
                timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                is_read=False,
                action_url="/dashboard/registry",
            )
        )
        return deployed

    def rollback_model(self, model_id: str) -> RegisteredModel:
        return self.deploy_model(model_id)

    def archive_model(self, model_id: str) -> RegisteredModel:
        return self.store.archive_model(model_id)

    # ---------- APScheduler ----------
    def start_scheduler(self) -> None:
        enabled = os.environ.get("ENABLE_SCHEDULER", "false").lower() == "true"
        if not enabled or BackgroundScheduler is None:
            logger.info("Nightly retraining scheduler disabled.")
            return
        if self.scheduler is not None and self.scheduler.running:
            return
        cron_hour = int(os.environ.get("RETRAIN_CRON_HOUR", "2"))
        self.scheduler = BackgroundScheduler()
        self.scheduler.add_job(
            lambda: self.run_pipeline(
                pipeline_name="Nightly-Scheduled-Retraining-Pipeline",
                trigger="scheduled",
            ),
            trigger="cron",
            hour=cron_hour,
            minute=0,
            id="nightly_retrain",
            replace_existing=True,
        )
        self.scheduler.start()
        logger.info("Nightly retraining scheduler started (daily at %02d:00).", cron_hour)

    def stop_scheduler(self) -> None:
        if self.scheduler is not None and self.scheduler.running:
            self.scheduler.shutdown(wait=False)


mlops_service = MLOpsService()
