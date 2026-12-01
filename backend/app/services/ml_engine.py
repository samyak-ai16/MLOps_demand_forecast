"""Facade coordinating feature building, chronological evaluation, persisted model lookup, and forecasting."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from ..models.schemas import ForecastMetrics, ForecastResponse
from .data_service import data_service
from .ml_evaluation import compute_metrics
from .ml_features import aggregate_daily_series, build_training_features
from .ml_training import (
    ALL_SUPPORTED_MODELS,
    TrainedForecastArtifact,
    recursive_forecast,
    train_and_evaluate_model,
)


class MLEngine:
    def __init__(self):
        self.models_cache: dict[str, TrainedForecastArtifact] = {}

    def engineer_features(
        self,
        df: pd.DataFrame,
        target_col: str = "units_sold",
        drop_warmup: bool = True,
    ) -> pd.DataFrame:
        return build_training_features(df, target_col=target_col, drop_warmup=drop_warmup)

    def compute_metrics(self, y_true: np.ndarray, y_pred: np.ndarray) -> ForecastMetrics:
        return compute_metrics(y_true, y_pred)

    def _filter_sales(
        self,
        company_id: str,
        warehouse_id: str,
        product_id: str | None,
        category: str | None,
        level: str | None = "aggregate",
    ) -> tuple[pd.DataFrame, str, str]:
        df = data_service.sales_df.copy()

        if company_id and company_id != "all":
            df = df[df["company_id"] == company_id]
        if warehouse_id and warehouse_id != "all":
            df = df[df["warehouse_id"] == warehouse_id]

        effective_level = level or "aggregate"
        if product_id and product_id != "all":
            df = df[df["product_id"] == product_id]
            effective_level = "product"
        elif category and category != "all":
            df = df[df["category"] == category]
            effective_level = "category"

        if effective_level == "product" and (not product_id or product_id == "all"):
            raise ValueError("Granularity level='product' requires a specific product_id.")
        if effective_level == "category" and (not category or category == "all"):
            raise ValueError("Granularity level='category' requires a specific category.")

        daily_series = aggregate_daily_series(df)
        min_obs = 60
        if len(daily_series) < min_obs:
            raise ValueError(
                f"Filter matched only {len(daily_series)} daily observations "
                f"(company={company_id}, warehouse={warehouse_id}, product={product_id}, category={category}). "
                f"At least {min_obs} observations are required; adjust warehouse/product/category filter."
            )

        scope_parts = [
            company_id or "all",
            warehouse_id or "all",
            product_id or "all",
            category or "all",
            effective_level,
        ]
        scope_key = "|".join(scope_parts)
        return daily_series, scope_key, effective_level

    def generate_forecast(
        self,
        company_id: str,
        warehouse_id: str,
        product_id: str | None = None,
        category: str | None = None,
        horizon_days: int = 30,
        model_name: str = "ensemble",
        level: str | None = "aggregate",
        promotion: int | Sequence[int] | None = 0,
        persisted_artifact: TrainedForecastArtifact | None = None,
    ) -> ForecastResponse:
        if model_name not in ALL_SUPPORTED_MODELS:
            raise ValueError(
                f"Unsupported model '{model_name}'. Supported models: {', '.join(ALL_SUPPORTED_MODELS)}"
            )

        daily_series, scope_key, effective_level = self._filter_sales(
            company_id=company_id,
            warehouse_id=warehouse_id,
            product_id=product_id,
            category=category,
            level=level,
        )

        featured_df = build_training_features(daily_series, target_col="units_sold", drop_warmup=True)
        cache_key = f"{scope_key}:{model_name}"

        artifact: TrainedForecastArtifact | None = None
        if persisted_artifact is not None and persisted_artifact.scope_key == scope_key and persisted_artifact.model_key == model_name:
            artifact = persisted_artifact
        elif cache_key in self.models_cache:
            artifact = self.models_cache[cache_key]
        else:
            artifact = train_and_evaluate_model(
                featured_df=featured_df,
                model_key=model_name,
                scope_key=scope_key,
                horizon_days=min(horizon_days, 30),
                enable_tuning=False,
            )
            self.models_cache[cache_key] = artifact

        future_points = recursive_forecast(
            artifact=artifact,
            daily_series=daily_series,
            horizon_days=horizon_days,
            promotion=promotion,
        )

        hist_records: list[dict[str, Any]] = []
        for _, r in daily_series.tail(30).iterrows():
            hist_records.append(
                {
                    "date": pd.Timestamp(r["date"]).strftime("%Y-%m-%d"),
                    "actual": float(r["units_sold"]),
                    "predicted": None,
                }
            )

        prod_name = None
        if product_id and product_id in data_service.products:
            prod_name = data_service.products[product_id].name

        return ForecastResponse(
            forecast_id=f"fc_{int(datetime.now().timestamp())}",
            company_id=company_id or "comp_abc",
            warehouse_id=warehouse_id or "all",
            product_id=product_id,
            product_name=prod_name,
            model_used=artifact.display_name,
            model_version=artifact.version,
            horizon_days=horizon_days,
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            metrics=artifact.holdout_metrics,
            points=future_points,
            historical_points=hist_records,
            granularity_level=effective_level,
            observations_count=len(daily_series),
            backtest=artifact.backtest_summary,
        )


ml_engine = MLEngine()
