"""Model evaluation, chronological rolling-origin backtesting, baselines, and split-conformal intervals."""

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import TimeSeriesSplit

from ..models.schemas import ForecastMetrics


def compute_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> ForecastMetrics:
    """
    Compute unclamped, division-by-zero-safe forecast accuracy metrics.

    Allows negative R^2 when predictions underperform the mean baseline.
    """
    y_true_arr = np.asarray(y_true, dtype=float)
    y_pred_arr = np.asarray(y_pred, dtype=float)

    if len(y_true_arr) == 0:
        return ForecastMetrics(mae=0.0, rmse=0.0, wape=0.0, mape=0.0, r2=0.0, bias=0.0)

    mae = float(mean_absolute_error(y_true_arr, y_pred_arr))
    rmse = float(np.sqrt(mean_squared_error(y_true_arr, y_pred_arr)))
    bias = float(np.mean(y_pred_arr - y_true_arr))

    abs_err = float(np.sum(np.abs(y_true_arr - y_pred_arr)))
    abs_actual = float(np.sum(np.abs(y_true_arr)))
    if abs_actual > 0.0:
        wape = (abs_err / abs_actual) * 100.0
    else:
        wape = 0.0 if abs_err == 0.0 else 100.0

    non_zero_mask = np.abs(y_true_arr) > 0.0
    if np.any(non_zero_mask):
        mape = float(
            np.mean(np.abs((y_true_arr[non_zero_mask] - y_pred_arr[non_zero_mask]) / y_true_arr[non_zero_mask]))
            * 100.0
        )
    else:
        mape = 0.0

    if len(y_true_arr) < 2 or float(np.var(y_true_arr)) == 0.0:
        r2 = 1.0 if np.allclose(y_true_arr, y_pred_arr) else 0.0
    else:
        r2 = float(r2_score(y_true_arr, y_pred_arr))
        if np.isnan(r2) or np.isinf(r2):
            r2 = 0.0

    return ForecastMetrics(
        mae=round(mae, 2),
        rmse=round(rmse, 2),
        wape=round(wape, 2),
        mape=round(mape, 2),
        r2=round(r2, 3),
        bias=round(bias, 2),
    )


def compute_skill_score(model_wape: float, baseline_wape: float) -> float:
    """Skill score relative to seasonal-naive baseline: 1 - (model_wape / baseline_wape)."""
    if baseline_wape <= 1e-9:
        return 0.0
    return round(1.0 - (model_wape / baseline_wape), 4)


def split_conformal_quantile(abs_residuals: np.ndarray, alpha: float = 0.10) -> float:
    """
    Compute finite-sample split-conformal quantile q at level (1 - alpha)
    so that P(|Y - Y_hat| <= q) >= 1 - alpha under exchangeability.
    """
    res = np.asarray(abs_residuals, dtype=float)
    res = res[~np.isnan(res)]
    n = len(res)
    if n == 0:
        return 5.0
    level = min(1.0, max(0.0, ((n + 1) * (1.0 - alpha)) / n))
    q = float(np.quantile(res, level, method="higher" if hasattr(np, "quantile") else "linear"))
    return max(0.5, q)


def empirical_interval_coverage(y_true: np.ndarray, lower: np.ndarray, upper: np.ndarray) -> float:
    """Return percentage (0-100) of true values falling within [lower, upper]."""
    yt = np.asarray(y_true, dtype=float)
    lo = np.asarray(lower, dtype=float)
    hi = np.asarray(upper, dtype=float)
    if len(yt) == 0:
        return 0.0
    inside = (yt >= lo) & (yt <= hi)
    return round(float(np.mean(inside) * 100.0), 1)


def predict_baseline_frame(df: pd.DataFrame, baseline_name: str) -> np.ndarray:
    """Evaluate fast heuristic baselines on featured DataFrame rows without data leakage."""
    if baseline_name == "naive":
        return np.maximum(0.0, df["lag_1"].values.astype(float))
    if baseline_name == "seasonal_naive":
        return np.maximum(0.0, df["lag_7"].values.astype(float))
    if baseline_name == "moving_average_7":
        return np.maximum(0.0, df["rolling_mean_7"].values.astype(float))
    raise ValueError(f"Unknown baseline: {baseline_name}")


def build_timeseries_splitter(n_samples: int, n_splits: int = 4, horizon_days: int = 14) -> TimeSeriesSplit:
    """
    Construct TimeSeriesSplit with >= 4 folds and gap equal to forecast horizon when sample size permits.
    """
    # Ensure each split has enough training and test points
    min_test = max(14, min(horizon_days, n_samples // (n_splits + 2)))
    max_feasible_gap = max(0, (n_samples - (n_splits + 1) * min_test) // n_splits)
    gap = min(horizon_days, max_feasible_gap) if horizon_days > 0 else 0
    return TimeSeriesSplit(n_splits=n_splits, gap=gap, test_size=min_test)


def rolling_origin_backtest(
    featured_df: pd.DataFrame,
    feature_cols: list[str],
    fit_predict_fn: Callable[[pd.DataFrame, pd.Series, pd.DataFrame], np.ndarray],
    n_splits: int = 4,
    horizon_days: int = 14,
) -> dict[str, Any]:
    """
    Run rolling-origin cross-validation across >= 4 folds, returning per-fold metrics,
    mean +/- std summaries, aggregated out-of-fold residuals, and empirical 90% coverage.
    """
    n = len(featured_df)
    if n < 60:
        raise ValueError(f"At least 60 featured observations required for backtest, got {n}")

    tscv = build_timeseries_splitter(n, n_splits=n_splits, horizon_days=horizon_days)
    X_all = featured_df[feature_cols]
    y_all = featured_df["units_sold"]

    fold_metrics: list[ForecastMetrics] = []
    fold_residual_pools: list[np.ndarray] = []
    fold_coverages: list[float] = []
    all_oof_true: list[np.ndarray] = []
    all_oof_pred: list[np.ndarray] = []

    for _fold_idx, (train_idx, test_idx) in enumerate(tscv.split(X_all)):
        X_tr, y_tr = X_all.iloc[train_idx], y_all.iloc[train_idx]
        X_te, y_te = X_all.iloc[test_idx], y_all.iloc[test_idx]

        preds = np.maximum(0.0, np.asarray(fit_predict_fn(X_tr, y_tr, X_te), dtype=float))
        fm = compute_metrics(y_te.values, preds)
        fold_metrics.append(fm)

        abs_res = np.abs(y_te.values - preds)
        # Split-conformal coverage evaluated against prior pooled residuals when available
        if fold_residual_pools:
            prior_res = np.concatenate(fold_residual_pools)
            q90 = split_conformal_quantile(prior_res, alpha=0.10)
            cov = empirical_interval_coverage(
                y_te.values,
                np.maximum(0.0, preds - q90),
                preds + q90,
            )
            fold_coverages.append(cov)

        fold_residual_pools.append(abs_res)
        all_oof_true.append(y_te.values)
        all_oof_pred.append(preds)

    pooled_abs_residuals = np.concatenate(fold_residual_pools) if fold_residual_pools else np.array([5.0])
    final_q90 = split_conformal_quantile(pooled_abs_residuals, alpha=0.10)

    def _mean_std(vals: list[float]) -> tuple[float, float]:
        arr = np.asarray(vals, dtype=float)
        return round(float(np.mean(arr)), 2), round(float(np.std(arr, ddof=0)), 2)

    wape_mean, wape_std = _mean_std([m.wape for m in fold_metrics])
    mae_mean, mae_std = _mean_std([m.mae for m in fold_metrics])
    rmse_mean, rmse_std = _mean_std([m.rmse for m in fold_metrics])
    bias_mean, bias_std = _mean_std([m.bias or 0.0 for m in fold_metrics])

    # Holdout metrics = last fold (most recent chronological window)
    holdout_metrics = fold_metrics[-1]
    mean_cov = round(float(np.mean(fold_coverages)), 1) if fold_coverages else 90.0

    return {
        "n_splits": len(fold_metrics),
        "gap": int(tscv.gap),
        "fold_metrics": [m.model_dump() for m in fold_metrics],
        "holdout_metrics": holdout_metrics,
        "wape_mean": wape_mean,
        "wape_std": wape_std,
        "mae_mean": mae_mean,
        "mae_std": mae_std,
        "rmse_mean": rmse_mean,
        "rmse_std": rmse_std,
        "bias_mean": bias_mean,
        "bias_std": bias_std,
        "conformal_q90": round(final_q90, 2),
        "empirical_coverage_90": mean_cov,
        "oof_abs_residuals": pooled_abs_residuals,
        "last_oof_true": all_oof_true[-1] if all_oof_true else np.array([]),
        "last_oof_pred": all_oof_pred[-1] if all_oof_pred else np.array([]),
    }
