"""Model training, NNLS ensemble weighting, optional Optuna tuning, and recursive forecasting."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

try:
    import lightgbm as lgb
except ImportError:
    lgb = None  # type: ignore[assignment]

import numpy as np

try:
    import optuna
    optuna.logging.set_verbosity(optuna.logging.WARNING)
except ImportError:
    optuna = None  # type: ignore[assignment]

import pandas as pd
from scipy.optimize import nnls
from sklearn.ensemble import GradientBoostingRegressor, HistGradientBoostingRegressor, RandomForestRegressor

from ..models.schemas import BacktestSummary, ForecastMetrics, ForecastPoint
from .ml_evaluation import (
    build_timeseries_splitter,
    compute_metrics,
    compute_skill_score,
    empirical_interval_coverage,
    predict_baseline_frame,
    rolling_origin_backtest,
    split_conformal_quantile,
)
from .ml_features import FEATURE_COLUMNS, build_single_step_features

BASELINE_MODELS = ("naive", "seasonal_naive", "moving_average_7")
ML_MODELS = ("random_forest", "gradient_boosting", "lightgbm")
ALL_SUPPORTED_MODELS = BASELINE_MODELS + ML_MODELS + ("ensemble",)

MODEL_DISPLAY_NAMES: dict[str, str] = {
    "naive": "Naive Baseline (Last Value)",
    "seasonal_naive": "Seasonal Naive Baseline (7-Day Cycle)",
    "moving_average_7": "Moving Average Baseline (7-Day)",
    "random_forest": "Random Forest Regressor (scikit-learn)",
    "gradient_boosting": "Gradient Boosting Regressor (scikit-learn)",
    "lightgbm": "LightGBM Regressor",
    "ensemble": "Fitted NNLS Ensemble (GBM + RF + LightGBM)",
}


@dataclass
class TrainedForecastArtifact:
    model_key: str
    display_name: str
    scope_key: str
    feature_cols: list[str]
    fitted_models: dict[str, Any]
    ensemble_weights: dict[str, float]
    ensemble_beats_best_member: bool | None
    best_single_model: str | None
    holdout_metrics: ForecastMetrics
    backtest_summary: BacktestSummary
    conformal_q90: float
    hyperparameters: dict[str, Any]
    reference_feature_frame: pd.DataFrame
    observations_count: int
    dataset_hash: str = ""
    version: str = "v1.0.0"
    oof_residuals: np.ndarray = field(default_factory=lambda: np.array([]))


def _make_estimator(model_key: str, params: dict[str, Any] | None = None) -> Any:
    p = params or {}
    if model_key == "random_forest":
        return RandomForestRegressor(
            n_estimators=int(p.get("n_estimators", 120)),
            max_depth=int(p.get("max_depth", 10)),
            min_samples_leaf=int(p.get("min_samples_leaf", 2)),
            random_state=42,
            n_jobs=1,
        )
    if model_key == "gradient_boosting":
        return GradientBoostingRegressor(
            n_estimators=int(p.get("n_estimators", 140)),
            learning_rate=float(p.get("learning_rate", 0.06)),
            max_depth=int(p.get("max_depth", 4)),
            subsample=float(p.get("subsample", 0.85)),
            random_state=42,
        )
    if model_key == "lightgbm":
        if lgb is not None:
            return lgb.LGBMRegressor(
                n_estimators=int(p.get("n_estimators", 150)),
                learning_rate=float(p.get("learning_rate", 0.06)),
                num_leaves=int(p.get("num_leaves", 31)),
                max_depth=int(p.get("max_depth", 6)),
                min_child_samples=int(p.get("min_child_samples", 10)),
                subsample=float(p.get("subsample", 0.85)),
                random_state=42,
                n_jobs=1,
                verbose=-1,
            )
        return HistGradientBoostingRegressor(
            max_iter=int(p.get("n_estimators", 150)),
            learning_rate=float(p.get("learning_rate", 0.06)),
            max_leaf_nodes=int(p.get("num_leaves", 31)),
            max_depth=int(p.get("max_depth", 6)),
            min_samples_leaf=int(p.get("min_child_samples", 10)),
            random_state=42,
        )
    raise ValueError(f"Unknown ML estimator key: {model_key}")


def tune_hyperparameters(
    featured_df: pd.DataFrame,
    model_key: str,
    n_trials: int = 12,
    horizon_days: int = 14,
) -> dict[str, Any]:
    """Optional Optuna hyperparameter search using chronological TimeSeriesSplit WAPE objective."""
    if model_key not in ML_MODELS or optuna is None:
        return {}

    tscv = build_timeseries_splitter(len(featured_df), n_splits=4, horizon_days=horizon_days)
    X_all = featured_df[FEATURE_COLUMNS]
    y_all = featured_df["units_sold"]

    def objective(trial: optuna.Trial) -> float:
        if model_key == "random_forest":
            params = {
                "n_estimators": trial.suggest_int("n_estimators", 60, 200, step=20),
                "max_depth": trial.suggest_int("max_depth", 5, 14),
                "min_samples_leaf": trial.suggest_int("min_samples_leaf", 1, 6),
            }
        elif model_key == "gradient_boosting":
            params = {
                "n_estimators": trial.suggest_int("n_estimators", 60, 200, step=20),
                "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.15, log=True),
                "max_depth": trial.suggest_int("max_depth", 2, 6),
                "subsample": trial.suggest_float("subsample", 0.7, 1.0),
            }
        else:  # lightgbm
            params = {
                "n_estimators": trial.suggest_int("n_estimators", 80, 220, step=20),
                "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.15, log=True),
                "num_leaves": trial.suggest_int("num_leaves", 15, 45),
                "max_depth": trial.suggest_int("max_depth", 3, 8),
                "min_child_samples": trial.suggest_int("min_child_samples", 5, 25),
            }

        fold_wapes: list[float] = []
        for tr_idx, te_idx in tscv.split(X_all):
            est = _make_estimator(model_key, params)
            est.fit(X_all.iloc[tr_idx], y_all.iloc[tr_idx])
            preds = np.maximum(0.0, est.predict(X_all.iloc[te_idx]))
            fold_wapes.append(compute_metrics(y_all.iloc[te_idx].values, preds).wape)
        return float(np.mean(fold_wapes))

    study = optuna.create_study(
        direction="minimize",
        sampler=optuna.samplers.TPESampler(seed=42),
    )
    study.optimize(objective, n_trials=n_trials)
    return dict(study.best_params)


def _evaluate_all_baselines(
    featured_df: pd.DataFrame,
    n_splits: int = 4,
    horizon_days: int = 14,
) -> dict[str, ForecastMetrics]:
    """Compute final-holdout metrics for naive, seasonal_naive, and moving_average_7 baselines."""
    tscv = build_timeseries_splitter(len(featured_df), n_splits=n_splits, horizon_days=horizon_days)
    splits = list(tscv.split(featured_df[FEATURE_COLUMNS]))
    _, last_test_idx = splits[-1]
    holdout_df = featured_df.iloc[last_test_idx]
    y_true = holdout_df["units_sold"].values

    results: dict[str, ForecastMetrics] = {}
    for b_key in BASELINE_MODELS:
        preds = predict_baseline_frame(holdout_df, b_key)
        results[b_key] = compute_metrics(y_true, preds)
    return results


def train_and_evaluate_model(
    featured_df: pd.DataFrame,
    model_key: str,
    scope_key: str = "global",
    horizon_days: int = 14,
    enable_tuning: bool = False,
    n_tuning_trials: int = 10,
    custom_params: dict[str, Any] | None = None,
    dataset_hash: str = "",
    version: str = "v1.0.0",
) -> TrainedForecastArtifact:
    """
    Train and evaluate a demand forecasting model using chronological TimeSeriesSplit (>= 4 folds),
    fitted NNLS ensemble weighting, baseline skill-score comparison, and split-conformal intervals.
    """
    if model_key not in ALL_SUPPORTED_MODELS:
        raise ValueError(
            f"Unsupported model '{model_key}'. Choose one of: {', '.join(ALL_SUPPORTED_MODELS)}"
        )

    if len(featured_df) < 60:
        raise ValueError(
            f"Insufficient featured history ({len(featured_df)} rows) for chronological backtesting; need >= 60."
        )

    baselines = _evaluate_all_baselines(featured_df, n_splits=4, horizon_days=horizon_days)
    seasonal_wape = baselines["seasonal_naive"].wape

    X_all = featured_df[FEATURE_COLUMNS]
    y_all = featured_df["units_sold"]

    # 1. Pure Heuristic Baselines
    if model_key in BASELINE_MODELS:
        bt = rolling_origin_backtest(
            featured_df,
            FEATURE_COLUMNS,
            fit_predict_fn=lambda X_tr, y_tr, X_te: predict_baseline_frame(X_te, model_key),
            n_splits=4,
            horizon_days=horizon_days,
        )
        holdout = bt["holdout_metrics"]
        summary = BacktestSummary(
            n_splits=bt["n_splits"],
            gap=bt["gap"],
            wape_mean=bt["wape_mean"],
            wape_std=bt["wape_std"],
            mae_mean=bt["mae_mean"],
            mae_std=bt["mae_std"],
            rmse_mean=bt["rmse_mean"],
            rmse_std=bt["rmse_std"],
            bias_mean=bt["bias_mean"],
            bias_std=bt["bias_std"],
            skill_score_vs_seasonal_naive=compute_skill_score(holdout.wape, seasonal_wape),
            empirical_coverage_90=bt["empirical_coverage_90"],
            conformal_q90=bt["conformal_q90"],
            baselines=baselines,
        )
        return TrainedForecastArtifact(
            model_key=model_key,
            display_name=MODEL_DISPLAY_NAMES[model_key],
            scope_key=scope_key,
            feature_cols=list(FEATURE_COLUMNS),
            fitted_models={},
            ensemble_weights={},
            ensemble_beats_best_member=None,
            best_single_model=None,
            holdout_metrics=holdout,
            backtest_summary=summary,
            conformal_q90=bt["conformal_q90"],
            hyperparameters={"baseline": model_key},
            reference_feature_frame=featured_df[FEATURE_COLUMNS].copy(),
            observations_count=len(featured_df),
            dataset_hash=dataset_hash,
            version=version,
            oof_residuals=bt["oof_abs_residuals"],
        )

    # 2. Single ML Models
    if model_key in ML_MODELS:
        tuned_params = dict(custom_params or {})
        if enable_tuning and not custom_params:
            tuned_params = tune_hyperparameters(
                featured_df, model_key=model_key, n_trials=n_tuning_trials, horizon_days=horizon_days
            )

        def _fit_pred(X_tr: pd.DataFrame, y_tr: pd.Series, X_te: pd.DataFrame) -> np.ndarray:
            est = _make_estimator(model_key, tuned_params)
            est.fit(X_tr, y_tr)
            return est.predict(X_te)

        bt = rolling_origin_backtest(
            featured_df,
            FEATURE_COLUMNS,
            fit_predict_fn=_fit_pred,
            n_splits=4,
            horizon_days=horizon_days,
        )
        final_est = _make_estimator(model_key, tuned_params)
        final_est.fit(X_all, y_all)

        holdout = bt["holdout_metrics"]
        summary = BacktestSummary(
            n_splits=bt["n_splits"],
            gap=bt["gap"],
            wape_mean=bt["wape_mean"],
            wape_std=bt["wape_std"],
            mae_mean=bt["mae_mean"],
            mae_std=bt["mae_std"],
            rmse_mean=bt["rmse_mean"],
            rmse_std=bt["rmse_std"],
            bias_mean=bt["bias_mean"],
            bias_std=bt["bias_std"],
            skill_score_vs_seasonal_naive=compute_skill_score(holdout.wape, seasonal_wape),
            empirical_coverage_90=bt["empirical_coverage_90"],
            conformal_q90=bt["conformal_q90"],
            baselines=baselines,
        )
        return TrainedForecastArtifact(
            model_key=model_key,
            display_name=MODEL_DISPLAY_NAMES[model_key],
            scope_key=scope_key,
            feature_cols=list(FEATURE_COLUMNS),
            fitted_models={model_key: final_est},
            ensemble_weights={model_key: 1.0},
            ensemble_beats_best_member=None,
            best_single_model=model_key,
            holdout_metrics=holdout,
            backtest_summary=summary,
            conformal_q90=bt["conformal_q90"],
            hyperparameters=tuned_params or final_est.get_params(),
            reference_feature_frame=featured_df[FEATURE_COLUMNS].copy(),
            observations_count=len(featured_df),
            dataset_hash=dataset_hash,
            version=version,
            oof_residuals=bt["oof_abs_residuals"],
        )

    # 3. Fitted NNLS Ensemble across [gradient_boosting, random_forest, lightgbm]
    tscv = build_timeseries_splitter(len(featured_df), n_splits=4, horizon_days=horizon_days)
    splits = list(tscv.split(X_all))

    member_oof_preds: dict[str, list[np.ndarray]] = {m: [] for m in ML_MODELS}
    oof_targets: list[np.ndarray] = []

    for tr_idx, te_idx in splits:
        X_tr, y_tr = X_all.iloc[tr_idx], y_all.iloc[tr_idx]
        X_te, y_te = X_all.iloc[te_idx], y_all.iloc[te_idx]
        oof_targets.append(y_te.values)
        for m_key in ML_MODELS:
            est = _make_estimator(m_key, custom_params)
            est.fit(X_tr, y_tr)
            member_oof_preds[m_key].append(np.maximum(0.0, est.predict(X_te)))

    # Fit NNLS weights on earlier validation folds (folds 0..n-2), evaluate ensemble honestly on folds & holdout
    if len(splits) >= 2:
        val_matrix = np.column_stack(
            [np.concatenate(member_oof_preds[m][:-1]) for m in ML_MODELS]
        )
        val_target = np.concatenate(oof_targets[:-1])
    else:
        val_matrix = np.column_stack([np.concatenate(member_oof_preds[m]) for m in ML_MODELS])
        val_target = np.concatenate(oof_targets)

    raw_w, _ = nnls(val_matrix, val_target)
    if float(np.sum(raw_w)) > 1e-9:
        norm_w = raw_w / float(np.sum(raw_w))
    else:
        norm_w = np.ones(len(ML_MODELS), dtype=float) / len(ML_MODELS)

    fitted_weights = {m: round(float(w), 4) for m, w in zip(ML_MODELS, norm_w, strict=True)}

    # Check if NNLS blend beats best single member on validation folds
    member_val_wapes = {
        m: compute_metrics(val_target, np.column_stack([np.concatenate(member_oof_preds[m][:-1])])[..., 0]).wape
        for m in ML_MODELS
    } if len(splits) >= 2 else {
        m: compute_metrics(val_target, np.concatenate(member_oof_preds[m])).wape
        for m in ML_MODELS
    }
    best_single_key = min(member_val_wapes, key=lambda k: member_val_wapes[k])
    nnls_val_preds = val_matrix @ norm_w
    nnls_val_wape = compute_metrics(val_target, nnls_val_preds).wape
    ensemble_beats_best = bool(nnls_val_wape < member_val_wapes[best_single_key])

    active_weights = (
        fitted_weights
        if ensemble_beats_best
        else {m: (1.0 if m == best_single_key else 0.0) for m in ML_MODELS}
    )

    # Evaluate selected active weights across all CV folds cleanly (without look-ahead leakage)
    fold_metrics: list[ForecastMetrics] = []
    residual_pools: list[np.ndarray] = []
    fold_covs: list[float] = []

    for fold_idx in range(len(splits)):
        y_te = oof_targets[fold_idx]
        preds = np.zeros_like(y_te, dtype=float)
        for m_key in ML_MODELS:
            preds += active_weights[m_key] * member_oof_preds[m_key][fold_idx]
        preds = np.maximum(0.0, preds)
        fm = compute_metrics(y_te, preds)
        fold_metrics.append(fm)
        if residual_pools:
            prior = np.concatenate(residual_pools)
            q90_prior = split_conformal_quantile(prior, alpha=0.10)
            fold_covs.append(
                empirical_interval_coverage(y_te, np.maximum(0.0, preds - q90_prior), preds + q90_prior)
            )
        residual_pools.append(np.abs(y_te - preds))

    pooled_res = np.concatenate(residual_pools) if residual_pools else np.array([5.0])
    final_q90 = split_conformal_quantile(pooled_res, alpha=0.10)
    holdout = fold_metrics[-1]

    # Fit final production models on 100% of historical series
    final_models: dict[str, Any] = {}
    for m_key in ML_MODELS:
        if active_weights[m_key] > 0.0 or ensemble_beats_best:
            est = _make_estimator(m_key, custom_params)
            est.fit(X_all, y_all)
            final_models[m_key] = est

    def _ms(vals: list[float]) -> tuple[float, float]:
        arr = np.asarray(vals, dtype=float)
        return round(float(np.mean(arr)), 2), round(float(np.std(arr, ddof=0)), 2)

    wape_mean, wape_std = _ms([m.wape for m in fold_metrics])
    mae_mean, mae_std = _ms([m.mae for m in fold_metrics])
    rmse_mean, rmse_std = _ms([m.rmse for m in fold_metrics])
    bias_mean, bias_std = _ms([m.bias or 0.0 for m in fold_metrics])

    summary = BacktestSummary(
        n_splits=len(fold_metrics),
        gap=int(tscv.gap),
        wape_mean=wape_mean,
        wape_std=wape_std,
        mae_mean=mae_mean,
        mae_std=mae_std,
        rmse_mean=rmse_mean,
        rmse_std=rmse_std,
        bias_mean=bias_mean,
        bias_std=bias_std,
        skill_score_vs_seasonal_naive=compute_skill_score(holdout.wape, seasonal_wape),
        empirical_coverage_90=round(float(np.mean(fold_covs)), 1) if fold_covs else 90.0,
        conformal_q90=round(final_q90, 2),
        baselines=baselines,
        ensemble_weights=active_weights,
        ensemble_beats_best_member=ensemble_beats_best,
        best_single_model=best_single_key,
    )

    display = (
        MODEL_DISPLAY_NAMES["ensemble"]
        if ensemble_beats_best
        else f"{MODEL_DISPLAY_NAMES[best_single_key]} (selected over NNLS Ensemble)"
    )

    return TrainedForecastArtifact(
        model_key="ensemble" if ensemble_beats_best else best_single_key,
        display_name=display,
        scope_key=scope_key,
        feature_cols=list(FEATURE_COLUMNS),
        fitted_models=final_models,
        ensemble_weights=active_weights,
        ensemble_beats_best_member=ensemble_beats_best,
        best_single_model=best_single_key,
        holdout_metrics=holdout,
        backtest_summary=summary,
        conformal_q90=round(final_q90, 2),
        hyperparameters={"nnls_raw_weights": fitted_weights, "active_weights": active_weights},
        reference_feature_frame=featured_df[FEATURE_COLUMNS].copy(),
        observations_count=len(featured_df),
        dataset_hash=dataset_hash,
        version=version,
        oof_residuals=pooled_res,
    )


def recursive_forecast(
    artifact: TrainedForecastArtifact,
    daily_series: pd.DataFrame,
    horizon_days: int,
    promotion: int | Sequence[int] | None = 0,
) -> list[ForecastPoint]:
    """
    Generate iterative multi-step predictions with calibrated split-conformal 90% intervals
    and full train/serve parity across lags, rolling stats, holiday calendar, and optional promotions.
    """
    last_date = pd.to_datetime(daily_series["date"].iloc[-1])
    history_vals: list[float] = [float(v) for v in daily_series["units_sold"].tolist()]
    future_points: list[ForecastPoint] = []
    q90 = float(artifact.conformal_q90)

    for step in range(1, horizon_days + 1):
        future_date = last_date + timedelta(days=step)
        if isinstance(promotion, (list, tuple)):
            promo_val = int(bool(promotion[step - 1])) if (step - 1) < len(promotion) else 0
        else:
            promo_val = int(bool(promotion or 0))

        feat_dict = build_single_step_features(
            history_values=history_vals,
            future_date=future_date,
            promotion=promo_val,
        )

        if artifact.model_key == "naive":
            pred_val = feat_dict["lag_1"]
        elif artifact.model_key == "seasonal_naive":
            pred_val = feat_dict["lag_7"]
        elif artifact.model_key == "moving_average_7":
            pred_val = feat_dict["rolling_mean_7"]
        else:
            row_df = pd.DataFrame([feat_dict])[artifact.feature_cols]
            pred_val = 0.0
            for m_key, weight in artifact.ensemble_weights.items():
                if weight > 0.0 and m_key in artifact.fitted_models:
                    pred_val += weight * float(artifact.fitted_models[m_key].predict(row_df)[0])

        pred_val = max(0.0, round(float(pred_val), 1))
        lower_bound = max(0.0, round(pred_val - q90, 1))
        upper_bound = round(pred_val + q90, 1)

        history_vals.append(pred_val)
        future_points.append(
            ForecastPoint(
                date=future_date.strftime("%Y-%m-%d"),
                actual=None,
                predicted=pred_val,
                lower_bound=lower_bound,
                upper_bound=upper_bound,
            )
        )

    return future_points
