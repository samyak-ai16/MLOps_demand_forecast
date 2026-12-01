"""Shared Indian retail & national holiday calendar used across data generation, feature engineering, and forecasting."""

from datetime import date, datetime

import pandas as pd

# Fixed annual national / major retail holidays in India (month, day): label
FIXED_ANNUAL_HOLIDAYS = {
    (1, 1): "New Year's Day",
    (1, 26): "Republic Day",
    (8, 15): "Independence Day",
    (10, 2): "Gandhi Jayanti",
    (12, 25): "Christmas Day",
}

# Variable / lunar festival dates (Diwali, Dussehra, Holi, etc.) covered across 2023-2027
VARIABLE_FESTIVAL_DATES = {
    # 2023
    "2023-10-24": "Dussehra 2023",
    "2023-11-12": "Diwali 2023",
    "2023-11-13": "Diwali Padwa 2023",
    # 2024
    "2024-03-25": "Holi 2024",
    "2024-10-12": "Dussehra 2024",
    "2024-10-24": "Pre-Diwali Sale 2024",
    "2024-10-25": "Pre-Diwali Sale 2024",
    "2024-11-01": "Diwali 2024",
    # 2025
    "2025-03-14": "Holi 2025",
    "2025-10-02": "Dussehra 2025",
    "2025-10-20": "Diwali 2025",
    "2025-10-21": "Diwali Padwa 2025",
    # 2026
    "2026-03-04": "Holi 2026",
    "2026-10-20": "Dussehra 2026",
    "2026-11-08": "Diwali 2026",
    "2026-11-09": "Diwali Padwa 2026",
    # 2027
    "2027-03-22": "Holi 2027",
    "2027-10-10": "Dussehra 2027",
    "2027-10-29": "Diwali 2027",
}


def is_indian_holiday(dt: datetime | date | pd.Timestamp | str) -> int:
    """Return 1 if the given date falls on the shared Indian holiday calendar, else 0."""
    ts = pd.Timestamp(dt)
    if (ts.month, ts.day) in FIXED_ANNUAL_HOLIDAYS:
        return 1
    if ts.strftime("%Y-%m-%d") in VARIABLE_FESTIVAL_DATES:
        return 1
    return 0


def holiday_series(dates: pd.Series) -> pd.Series:
    """Vectorized holiday flag lookup for a pandas Series of dates."""
    parsed = pd.to_datetime(dates)
    date_strs = parsed.dt.strftime("%Y-%m-%d")
    is_fixed = parsed.apply(lambda d: (d.month, d.day) in FIXED_ANNUAL_HOLIDAYS)
    is_var = date_strs.isin(VARIABLE_FESTIVAL_DATES)
    return (is_fixed | is_var).astype(int)
