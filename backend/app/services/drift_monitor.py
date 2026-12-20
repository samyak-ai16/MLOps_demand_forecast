"""Statistical drift detection (KS test) and rolling live-error monitoring."""

from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp

from .ml_evaluation import compute_metrics
from .ml_features import aggregate_daily_series, build_training_features
from .ml_training import TrainedForecastArtifact

MONITORED_FEATURES = [
    "lag_1",
    "lag_7",
    "rolling_mean_7",
    "rolling_std_7",
    "promotion",
    "dayofweek",
]


def evaluate_drift(
    artifact: TrainedForecastArtifact,
    current_sales_df: pd.DataFrame,
    recent_window_days: int = 45,
    p_value_threshold: float = 0.05,
    error_ratio_threshold: float = 1.25,
) -> dict[str, Any]:
    """
    Compute two-sample Kolmogorov-Smirnov feature drift tests between the training reference
    distribution and the recent window, plus prediction drift and rolling live MAE comparison.
    """
    daily = aggregate_daily_series(current_sales_df)
    featured = build_training_features(daily, target_col="units_sold", drop_warmup=True)

    ref_df = artifact.reference_feature_frame
    if ref_df.empty or featured.empty:
        return {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "data_drift_score": 0.0,
            "drift_detected": False,
            "prediction_drift_detected": False,
            "feature_drift_details": [],
            "current_mae": artifact.holdout_metrics.mae,
            "baseline_mae": artifact.holdout_metrics.mae,
            "error_spike_detected": False,
            "data_freshness_hours": 0.0,
        }

    recent_df = featured.tail(min(recent_window_days, len(featured)))
    # Use earlier slice as reference if reference_feature_frame equals featured
    if len(ref_df) > recent_window_days + 30:
        ref_slice = ref_df.iloc[:-recent_window_days]
    else:
        ref_slice = ref_df

    feature_details: list[dict[str, Any]] = []
    ks_stats: list[float] = []
    drifted_count = 0

    for feat in MONITORED_FEATURES:
        if feat not in ref_slice.columns or feat not in recent_df.columns:
            continue
        ref_vals = ref_slice[feat].dropna().values.astype(float)
        cur_vals = recent_df[feat].dropna().values.astype(float)
        if len(ref_vals) < 5 or len(cur_vals) < 5:
            continue

        stat, p_val = ks_2samp(ref_vals, cur_vals)
        stat_f = round(float(stat), 4)
        p_val_f = round(float(p_val), 4)
        is_drifted = bool(p_val_f < p_value_threshold)
        if is_drifted:
            drifted_count += 1
        ks_stats.append(stat_f)
        feature_details.append(
            {
                "feature": feat,
                "ks_statistic": stat_f,
                "p_value": p_val_f,
                "status": "drifted" if is_drifted else "stable",
                "drift": is_drifted,
                "baseline_mean": round(float(np.mean(ref_vals)), 3),
                "current_mean": round(float(np.mean(cur_vals)), 3),
            }
        )

    avg_ks = round(float(np.mean(ks_stats)), 4) if ks_stats else 0.0
    data_drift_detected = bool(drifted_count >= 2)

    # Prediction drift & rolling live error check using the champion artifact
    pred_drift_detected = False
    current_mae = float(artifact.holdout_metrics.mae)
    baseline_mae = float(artifact.holdout_metrics.mae)

    if artifact.fitted_models and len(recent_df) >= 10 and len(ref_slice) >= 10:
        X_ref = ref_slice[artifact.feature_cols]
        X_cur = recent_df[artifact.feature_cols]

        ref_preds = np.zeros(len(X_ref), dtype=float)
        cur_preds = np.zeros(len(X_cur), dtype=float)
        for m_key, weight in artifact.ensemble_weights.items():
            if weight > 0.0 and m_key in artifact.fitted_models:
                est = artifact.fitted_models[m_key]
                ref_preds += weight * est.predict(X_ref)
                cur_preds += weight * est.predict(X_cur)

        ref_preds = np.maximum(0.0, ref_preds)
        cur_preds = np.maximum(0.0, cur_preds)

        _, pred_p = ks_2samp(ref_preds, cur_preds)
        pred_drift_detected = bool(float(pred_p) < p_value_threshold)

        live_metrics = compute_metrics(recent_df["units_sold"].values, cur_preds)
        current_mae = float(live_metrics.mae)

    error_spike_detected = bool(baseline_mae > 0 and current_mae > baseline_mae * error_ratio_threshold)

    # Compute data freshness in hours relative to latest date in dataset
    latest_dt = pd.to_datetime(daily["date"].iloc[-1])
    freshness_hrs = round(max(0.0, (datetime.now() - latest_dt.to_pydatetime()).total_seconds() / 3600.0), 1)

    return {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "data_drift_score": avg_ks,
        "drift_detected": data_drift_detected,
        "prediction_drift_detected": pred_drift_detected,
        "feature_drift_details": feature_details,
        "current_mae": round(current_mae, 2),
        "baseline_mae": round(baseline_mae, 2),
        "error_spike_detected": error_spike_detected,
        "data_freshness_hours": freshness_hrs,
    }
