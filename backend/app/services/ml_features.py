"""Feature engineering for demand forecasting with strict anti-leakage guarantees and train/serve parity."""

from collections.abc import Sequence
from datetime import datetime

import numpy as np
import pandas as pd

from .holidays import holiday_series, is_indian_holiday

LAG_DAYS = (1, 7, 14, 30)
ROLLING_WINDOWS = (7, 14, 30)

FEATURE_COLUMNS: list[str] = [
    "dayofweek",
    "is_weekend",
    "day",
    "month",
    "quarter",
    "sin_dow",
    "cos_dow",
    "sin_month",
    "cos_month",
    "lag_1",
    "lag_7",
    "lag_14",
    "lag_30",
    "rolling_mean_7",
    "rolling_std_7",
    "rolling_mean_14",
    "rolling_mean_30",
    "promotion",
    "holiday",
]


def aggregate_daily_series(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate filtered sales dataframe into a continuous daily time series."""
    if df.empty:
        return pd.DataFrame(columns=["date", "units_sold", "promotion", "holiday"])

    work = df.copy()
    work["date"] = pd.to_datetime(work["date"])
    if "promotion" not in work.columns:
        work["promotion"] = 0
    if "holiday" not in work.columns:
        work["holiday"] = holiday_series(work["date"])

    work["promotion"] = work["promotion"].astype(int)
    work["holiday"] = work["holiday"].astype(int)

    daily = (
        work.groupby("date", as_index=False)
        .agg(
            units_sold=("units_sold", "sum"),
            promotion=("promotion", "max"),
            holiday=("holiday", "max"),
        )
        .sort_values("date")
        .reset_index(drop=True)
    )
    # Recompute holidays from the canonical shared calendar for consistency
    daily["holiday"] = np.maximum(daily["holiday"].values, holiday_series(daily["date"]).values)
    return daily


def build_training_features(
    df: pd.DataFrame,
    target_col: str = "units_sold",
    drop_warmup: bool = True,
) -> pd.DataFrame:
    """
    Build strictly causal calendar, lag, and rolling features from historical daily data.

    Every lag and rolling statistic uses strictly past observations (`shift(1)` or `shift(lag)`),
    with zero backward-fill (`bfill`) so future targets never leak into earlier rows.
    """
    work = df.copy()
    work["date"] = pd.to_datetime(work["date"])
    work = work.sort_values("date").reset_index(drop=True)

    # 1. Calendar & cyclical features (known deterministically at target date t)
    work["dayofweek"] = work["date"].dt.dayofweek
    work["is_weekend"] = work["dayofweek"].isin([5, 6]).astype(int)
    work["day"] = work["date"].dt.day
    work["month"] = work["date"].dt.month
    work["quarter"] = work["date"].dt.quarter

    work["sin_dow"] = np.sin(2.0 * np.pi * work["dayofweek"] / 7.0)
    work["cos_dow"] = np.cos(2.0 * np.pi * work["dayofweek"] / 7.0)
    work["sin_month"] = np.sin(2.0 * np.pi * work["month"] / 12.0)
    work["cos_month"] = np.cos(2.0 * np.pi * work["month"] / 12.0)

    # 2. Strictly past lag features (all use shift >= 1)
    for lag in LAG_DAYS:
        work[f"lag_{lag}"] = work[target_col].shift(lag)

    # 3. Strictly past rolling statistics (shifted by 1 before rolling)
    shifted = work[target_col].shift(1)
    work["rolling_mean_7"] = shifted.rolling(window=7, min_periods=1).mean()
    work["rolling_std_7"] = shifted.rolling(window=7, min_periods=2).std(ddof=0).fillna(0.0)
    work["rolling_mean_14"] = shifted.rolling(window=14, min_periods=1).mean()
    work["rolling_mean_30"] = shifted.rolling(window=30, min_periods=1).mean()

    # 4. Exogenous calendar flags
    if "promotion" in work.columns:
        work["promotion"] = work["promotion"].fillna(0).astype(int)
    else:
        work["promotion"] = 0

    if "holiday" in work.columns:
        cal_holiday = holiday_series(work["date"]).values
        work["holiday"] = np.maximum(work["holiday"].fillna(0).astype(int).values, cal_holiday)
    else:
        work["holiday"] = holiday_series(work["date"]).astype(int)

    if drop_warmup:
        required_lags = [f"lag_{lag}" for lag in LAG_DAYS] + [
            "rolling_mean_7",
            "rolling_std_7",
            "rolling_mean_14",
            "rolling_mean_30",
        ]
        work = work.dropna(subset=required_lags).reset_index(drop=True)

    return work


def build_single_step_features(
    history_values: Sequence[float],
    future_date: datetime | pd.Timestamp | str,
    promotion: int = 0,
    holiday: int | None = None,
) -> dict[str, float]:
    """
    Build a single feature dictionary for recursive multi-step forecasting at `future_date`.

    `history_values` must be ordered chronologically up to t-1 (real history + earlier predicted steps).
    Computes exact lag_1, lag_7, lag_14, lag_30 and rolling_mean_7/14/30 + rolling_std_7 from `history_values`.
    """
    if not history_values:
        raise ValueError("history_values must contain at least one observation")

    hist = [float(v) for v in history_values]
    n = len(hist)
    ts = pd.Timestamp(future_date)
    dow = int(ts.dayofweek)
    is_wknd = 1 if dow in (5, 6) else 0
    month = int(ts.month)
    quarter = int(ts.quarter)

    lag_1 = hist[-1]
    lag_7 = hist[-7] if n >= 7 else lag_1
    lag_14 = hist[-14] if n >= 14 else lag_7
    lag_30 = hist[-30] if n >= 30 else lag_14

    win_7 = hist[-7:]
    win_14 = hist[-14:]
    win_30 = hist[-30:]

    rolling_mean_7 = float(np.mean(win_7))
    rolling_std_7 = float(np.std(win_7, ddof=0)) if len(win_7) >= 2 else 0.0
    rolling_mean_14 = float(np.mean(win_14))
    rolling_mean_30 = float(np.mean(win_30))

    holiday_flag = int(holiday) if holiday is not None else is_indian_holiday(ts)

    return {
        "dayofweek": dow,
        "is_weekend": is_wknd,
        "day": int(ts.day),
        "month": month,
        "quarter": quarter,
        "sin_dow": float(np.sin(2.0 * np.pi * dow / 7.0)),
        "cos_dow": float(np.cos(2.0 * np.pi * dow / 7.0)),
        "sin_month": float(np.sin(2.0 * np.pi * month / 12.0)),
        "cos_month": float(np.cos(2.0 * np.pi * month / 12.0)),
        "lag_1": float(lag_1),
        "lag_7": float(lag_7),
        "lag_14": float(lag_14),
        "lag_30": float(lag_30),
        "rolling_mean_7": rolling_mean_7,
        "rolling_std_7": rolling_std_7,
        "rolling_mean_14": rolling_mean_14,
        "rolling_mean_30": rolling_mean_30,
        "promotion": int(bool(promotion)),
        "holiday": holiday_flag,
    }
