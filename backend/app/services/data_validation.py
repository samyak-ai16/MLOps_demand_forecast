"""Schema and statistical data-quality validation using Pandera."""


import pandas as pd

try:
    import pandera.pandas as pa
    from pandera.errors import SchemaError, SchemaErrors
    _HAS_PANDERA = True
except ImportError:
    pa = None  # type: ignore[assignment]
    SchemaError = Exception  # type: ignore[misc,assignment]
    SchemaErrors = Exception  # type: ignore[misc,assignment]
    _HAS_PANDERA = False

from ..models.schemas import DatasetValidationReport

CORE_REQUIRED_COLUMNS = ["date", "product_id", "units_sold"]

SALES_SCHEMA = (
    pa.DataFrameSchema(
        columns={
            "date": pa.Column(pa.DateTime, coerce=True, nullable=False),
            "product_id": pa.Column(str, coerce=True, nullable=False, checks=pa.Check.str_length(min_value=1)),
            "units_sold": pa.Column(
                float,
                coerce=True,
                nullable=False,
                checks=pa.Check.greater_than_or_equal_to(0),
            ),
            "unit_price": pa.Column(
                float, coerce=True, nullable=True, required=False, checks=pa.Check.greater_than_or_equal_to(0)
            ),
            "discount": pa.Column(
                float,
                coerce=True,
                nullable=True,
                required=False,
                checks=pa.Check.in_range(0.0, 1.0),
            ),
            "inventory_level": pa.Column(
                float, coerce=True, nullable=True, required=False, checks=pa.Check.greater_than_or_equal_to(0)
            ),
        },
        strict=False,
        coerce=True,
    )
    if _HAS_PANDERA
    else None
)


def validate_sales_dataframe(df: pd.DataFrame) -> DatasetValidationReport:
    """
    Validate an uploaded or historical demand dataframe with Pandera schema checks,
    duplicate composite-key checks, date-gap checks, and IQR outlier detection.
    Returns computed (non-hardcoded) quality score and detailed issues.
    """
    total_rows = int(len(df))
    total_cols = int(len(df.columns))
    detected_cols = [str(c) for c in df.columns]
    missing_cols = [col for col in CORE_REQUIRED_COLUMNS if col not in df.columns]

    missing_val_count = int(df.isnull().sum().sum()) if total_rows > 0 else 0
    key_cols = [c for c in ("date", "warehouse_id", "product_id") if c in df.columns]
    duplicate_rows = int(df.duplicated(subset=key_cols).sum()) if key_cols and total_rows > 0 else int(df.duplicated().sum())

    issues: list[str] = []
    invalid_row_indices: set[int] = set()

    if total_rows == 0:
        issues.append("Dataset contains zero rows.")
        return DatasetValidationReport(
            total_rows=0,
            total_columns=total_cols,
            valid_rows=0,
            invalid_rows=0,
            missing_values_count=0,
            duplicate_rows_count=0,
            outliers_detected=0,
            columns_detected=detected_cols,
            missing_columns=missing_cols,
            quality_score=0.0,
            issues=issues,
        )

    if missing_cols:
        issues.append(f"Missing mandatory columns: {', '.join(missing_cols)}")
        return DatasetValidationReport(
            total_rows=total_rows,
            total_columns=total_cols,
            valid_rows=0,
            invalid_rows=total_rows,
            missing_values_count=missing_val_count,
            duplicate_rows_count=duplicate_rows,
            outliers_detected=0,
            columns_detected=detected_cols,
            missing_columns=missing_cols,
            quality_score=0.0,
            issues=issues,
        )

    # Row-level checks before Pandera coercion
    parsed_dates = pd.to_datetime(df["date"], errors="coerce")
    bad_dates = parsed_dates.isna()
    if int(bad_dates.sum()) > 0:
        bad_idx = df.index[bad_dates].tolist()
        invalid_row_indices.update(bad_idx)
        issues.append(f"Detected {len(bad_idx)} invalid or unparseable date records.")

    numeric_sales = pd.to_numeric(df["units_sold"], errors="coerce")
    bad_sales = numeric_sales.isna() | (numeric_sales < 0)
    if int(bad_sales.sum()) > 0:
        bad_idx = df.index[bad_sales].tolist()
        invalid_row_indices.update(bad_idx)
        issues.append(f"Detected {len(bad_idx)} null or negative units_sold records.")

    if duplicate_rows > 0:
        dup_mask = df.duplicated(subset=key_cols) if key_cols else df.duplicated()
        invalid_row_indices.update(df.index[dup_mask].tolist())
        issues.append(f"Detected {duplicate_rows} duplicate key records ({', '.join(key_cols) or 'full row'}).")

    # Pandera schema verification (lazy=True collects all violations) when available
    if SALES_SCHEMA is not None:
        try:
            SALES_SCHEMA.validate(df, lazy=True)
        except (SchemaErrors, SchemaError) as exc:
            if isinstance(exc, SchemaErrors) and hasattr(exc, "failure_cases"):
                n_cases = len(exc.failure_cases)
                issues.append(f"Pandera schema detected {n_cases} constraint violation(s).")
            else:
                issues.append(f"Pandera schema validation issue: {exc}")

    # Date continuity / gap check across the global series span
    valid_dates = parsed_dates.dropna().dt.normalize().drop_duplicates().sort_values()
    if len(valid_dates) > 1:
        expected_days = int((valid_dates.iloc[-1] - valid_dates.iloc[0]).days) + 1
        gap_days = expected_days - len(valid_dates)
        if gap_days > 0:
            issues.append(f"Detected {gap_days} missing calendar day(s) in date continuity.")

    # IQR outlier detection (3 * IQR threshold for extreme demand spikes)
    outliers = 0
    clean_sales = numeric_sales.dropna()
    if len(clean_sales) > 10:
        q25, q75 = clean_sales.quantile(0.25), clean_sales.quantile(0.75)
        iqr = float(q75 - q25)
        upper_bound = float(q75 + 3.0 * iqr)
        outliers = int((clean_sales > upper_bound).sum())
        if outliers > 0:
            issues.append(f"Flagged {outliers} statistical high-demand outlier row(s) (> Q3 + 3*IQR).")

    invalid_rows = min(total_rows, len(invalid_row_indices))
    valid_rows = max(0, total_rows - invalid_rows)

    # Computed quality score factoring validity, missingness, and mild outlier density
    validity_ratio = valid_rows / total_rows
    total_cells = max(1, total_rows * max(1, total_cols))
    missing_penalty = (missing_val_count / total_cells) * 20.0
    outlier_penalty = min(5.0, (outliers / total_rows) * 15.0)
    quality_score = round(max(0.0, min(100.0, validity_ratio * 100.0 - missing_penalty - outlier_penalty)), 1)

    return DatasetValidationReport(
        total_rows=total_rows,
        total_columns=total_cols,
        valid_rows=valid_rows,
        invalid_rows=invalid_rows,
        missing_values_count=missing_val_count,
        duplicate_rows_count=duplicate_rows,
        outliers_detected=outliers,
        columns_detected=detected_cols,
        missing_columns=missing_cols,
        quality_score=quality_score,
        issues=issues,
    )


def clean_sales_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Remove invalid rows, deduplicate composite keys, coerce types, and sort chronologically."""
    work = df.copy()
    work["date"] = pd.to_datetime(work["date"], errors="coerce")
    work["units_sold"] = pd.to_numeric(work["units_sold"], errors="coerce")
    work = work.dropna(subset=["date", "product_id", "units_sold"])
    work = work[work["units_sold"] >= 0]

    key_cols = [c for c in ("date", "warehouse_id", "product_id") if c in work.columns]
    if key_cols:
        work = work.drop_duplicates(subset=key_cols, keep="last")
    else:
        work = work.drop_duplicates()

    if "promotion" in work.columns:
        work["promotion"] = work["promotion"].fillna(False).astype(bool)
    if "holiday" in work.columns:
        work["holiday"] = work["holiday"].fillna(False).astype(bool)

    work = work.sort_values("date").reset_index(drop=True)
    return work
