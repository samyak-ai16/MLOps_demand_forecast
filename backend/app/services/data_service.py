"""Persistent data service backed by AppDatabase (SQLite) with cached sales_df for ML & inventory."""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime
from typing import Any, Literal

import pandas as pd

from ..db import AppDatabase, ConflictError, NotFoundError, ValidationError
from ..models.schemas import (
    AnomalyItem,
    CategoryPerformanceItem,
    CompanyBase,
    CompanyCreate,
    DatasetItem,
    DatasetPreviewResponse,
    DatasetUploadResponse,
    DatasetUploadSummary,
    FacilityPerformanceItem,
    NetworkConnection,
    NetworkNode,
    NetworkResponse,
    ProductBase,
    ProductCreate,
    SalesAnalyticsResponse,
    SalesSeriesPoint,
    ShortHistoryCombo,
    SupplyRouteBase,
    SupplyRouteCreate,
    SupplyRouteUpdate,
    TopProductSalesItem,
    WarehouseBase,
    WarehouseCreate,
    WarehouseUpdate,
    YoYComparisonItem,
)
from ..seed import seed_database
from .data_validation import validate_sales_dataframe
from .holidays import is_indian_holiday

logger = logging.getLogger("demandflow.data_service")

MIN_FORECAST_OBSERVATIONS = 60


class DataService:
    _instance = None

    def __new__(cls, database_url: str | None = None):
        if database_url is not None:
            inst = super().__new__(cls)
            inst.initialized = False
            return inst
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance.initialized = False
        return cls._instance

    def __init__(self, database_url: str | None = None):
        if getattr(self, "initialized", False):
            return
        self.db = AppDatabase(database_url=database_url)
        self.companies: dict[str, CompanyBase] = {}
        self.warehouses: dict[str, WarehouseBase] = {}
        self.products: dict[str, ProductBase] = {}
        self.routes: dict[str, SupplyRouteBase] = {}
        self.datasets: list[DatasetItem] = []
        self.sales_df: pd.DataFrame = pd.DataFrame()

        if self.db.is_empty():
            seed_database(self.db, reset=False)

        self.refresh_cache()
        self.initialized = True

    def reconfigure(self, database_url: str | None = None, seed_if_empty: bool = True) -> None:
        """Re-bind the service to a different database (primarily for tests/CLI)."""
        self.db = AppDatabase(database_url=database_url)
        if seed_if_empty and self.db.is_empty():
            seed_database(self.db, reset=False)
        self.refresh_cache()

    def refresh_cache(self) -> None:
        self.companies = {c.id: c for c in self.db.list_companies()}
        self.warehouses = {w.id: w for w in self.db.list_facilities()}
        self.products = {p.id: p for p in self.db.list_products()}
        self.routes = {r.route_id: r for r in self.db.list_routes()}
        self.datasets = self.db.list_datasets()
        self.sales_df = self.db.load_sales_dataframe()

    def reset_demo_data(self) -> None:
        seed_database(self.db, reset=True)
        self.refresh_cache()

    # ---------- Companies ----------
    def list_companies(self) -> list[CompanyBase]:
        return self.db.list_companies()

    def create_company(self, item: CompanyCreate) -> CompanyBase:
        cid = f"comp_{uuid.uuid4().hex[:6]}"
        comp = CompanyBase(
            id=cid,
            name=item.name,
            industry=item.industry or "Retail & Distribution",
            currency=item.currency or "INR",
            status="active",
        )
        created = self.db.create_company(comp)
        self.refresh_cache()
        return created

    # ---------- Facilities (Warehouses / Hubs / Stores) ----------
    def list_warehouses(
        self,
        company_id: str | None = None,
        facility_type: str | None = None,
        parent_hub_id: str | None = None,
    ) -> list[WarehouseBase]:
        return self.db.list_facilities(
            company_id=company_id,
            facility_type=facility_type,
            parent_hub_id=parent_hub_id,
        )

    def create_warehouse(self, item: WarehouseCreate) -> WarehouseBase:
        prefix = "store" if item.facility_type == "store" else "wh"
        slug = item.city.lower().strip().replace(" ", "_") or "loc"
        wid = (item.id or "").strip() or f"{prefix}_{slug}_{uuid.uuid4().hex[:4]}"
        wh = WarehouseBase(
            id=wid,
            company_id=item.company_id,
            name=item.name,
            facility_type=item.facility_type,
            parent_hub_id=item.parent_hub_id,
            city=item.city,
            state=item.state,
            country=item.country or "India",
            latitude=item.latitude,
            longitude=item.longitude,
            capacity_sqft=item.capacity_sqft,
            current_utilization_pct=item.current_utilization_pct,
            manager=item.manager,
            status=item.status,
            needs_review=False,
        )
        created = self.db.create_facility(wh)
        self.refresh_cache()
        return created

    def update_warehouse(self, warehouse_id: str, item: WarehouseUpdate) -> WarehouseBase:
        updates = item.model_dump(exclude_unset=True)
        updated = self.db.update_facility(warehouse_id, updates)
        self.refresh_cache()
        return updated

    def delete_warehouse(self, warehouse_id: str, force: bool = False) -> dict[str, int]:
        result = self.db.delete_facility(warehouse_id, force=force)
        self.refresh_cache()
        return result

    # ---------- Products ----------
    def list_products(
        self,
        warehouse_id: str | None = None,
        category: str | None = None,
        search: str | None = None,
        facility_type: str | None = None,
    ) -> list[ProductBase]:
        items = list(self.products.values())
        if facility_type and facility_type != "all":
            matching_whs = {
                w.id for w in self.warehouses.values() if w.facility_type == facility_type
            }
            items = [p for p in items if p.warehouse_id in matching_whs]
        if warehouse_id and warehouse_id != "all":
            items = [p for p in items if p.warehouse_id == warehouse_id]
        if category and category != "all":
            items = [p for p in items if p.category.lower() == category.lower()]
        if search:
            s = search.lower()
            items = [
                p for p in items
                if s in p.name.lower() or s in p.sku.lower() or s in p.brand.lower() or s in p.id.lower()
            ]
        return items

    def create_product(self, item: ProductCreate) -> ProductBase:
        pid = (item.id or "").strip() or f"prod_{uuid.uuid4().hex[:8]}"
        prod = ProductBase(
            id=pid,
            company_id=item.company_id,
            warehouse_id=item.warehouse_id,
            name=item.name,
            category=item.category,
            brand=item.brand,
            sku=item.sku,
            description=item.description,
            unit_price=item.unit_price,
            cost_price=item.cost_price,
            supplier=item.supplier,
            current_inventory=item.current_inventory,
            minimum_stock=item.minimum_stock,
            maximum_stock=item.maximum_stock,
            lead_time_days=item.lead_time_days,
            demand_trend="stable",
            predicted_demand_7d=int(item.current_inventory * 0.25),
        )
        created = self.db.create_product(prod)
        self.refresh_cache()
        return created

    def update_product(self, product_id: str, item: ProductCreate) -> ProductBase:
        existing = self.products.get(product_id)
        if not existing:
            raise NotFoundError(f"Product '{product_id}' not found.")
        updated_prod = ProductBase(
            id=product_id,
            company_id=item.company_id or existing.company_id,
            warehouse_id=item.warehouse_id or existing.warehouse_id,
            name=item.name,
            category=item.category,
            brand=item.brand,
            sku=item.sku,
            description=item.description if item.description is not None else existing.description,
            unit_price=item.unit_price,
            cost_price=item.cost_price,
            supplier=item.supplier,
            current_inventory=item.current_inventory,
            minimum_stock=item.minimum_stock,
            maximum_stock=item.maximum_stock,
            lead_time_days=item.lead_time_days,
            demand_trend=existing.demand_trend,
            predicted_demand_7d=existing.predicted_demand_7d,
        )
        saved = self.db.update_product(product_id, updated_prod)
        self.refresh_cache()
        return saved

    def delete_product(self, product_id: str) -> None:
        self.db.delete_product(product_id)
        self.refresh_cache()

    # ---------- Supply Routes & Network ----------
    def list_routes(self) -> list[SupplyRouteBase]:
        return self.db.list_routes()

    def create_route(self, item: SupplyRouteCreate) -> SupplyRouteBase:
        rid = (item.route_id or "").strip() or f"rt_{item.source_id}_{item.target_id}_{uuid.uuid4().hex[:4]}"
        route = SupplyRouteBase(
            route_id=rid,
            source_id=item.source_id,
            target_id=item.target_id,
            lead_time_days=item.lead_time_days,
            status=item.status,
        )
        created = self.db.create_route(route)
        self.refresh_cache()
        return created

    def update_route(self, route_id: str, item: SupplyRouteUpdate) -> SupplyRouteBase:
        updates = item.model_dump(exclude_unset=True)
        updated = self.db.update_route(route_id, updates)
        self.refresh_cache()
        return updated

    def delete_route(self, route_id: str) -> None:
        self.db.delete_route(route_id)
        self.refresh_cache()

    def get_network(self, company_id: str | None = None) -> NetworkResponse:
        facilities = self.list_warehouses(company_id=company_id)
        fac_ids = {f.id for f in facilities}
        routes = [r for r in self.list_routes() if r.source_id in fac_ids and r.target_id in fac_ids]

        # Aggregate inventory and lead time per facility from products
        inv_by_fac: dict[str, int] = {}
        lt_by_fac: dict[str, list[int]] = {}
        for prod in self.products.values():
            if prod.warehouse_id in fac_ids:
                inv_by_fac[prod.warehouse_id] = inv_by_fac.get(prod.warehouse_id, 0) + prod.current_inventory
                lt_by_fac.setdefault(prod.warehouse_id, []).append(prod.lead_time_days)

        # Aggregate weekly throughput from recent 7 days in sales_df
        weekly_units: dict[str, int] = {}
        if not self.sales_df.empty:
            df = self.sales_df
            max_date = pd.to_datetime(df["date"], errors="coerce").max()
            if pd.notna(max_date):
                cutoff = (max_date - pd.Timedelta(days=6)).strftime("%Y-%m-%d")
                recent = df[df["date"] >= cutoff]
                grouped = recent.groupby("warehouse_id")["units_sold"].sum()
                weekly_units = {str(k): int(v) for k, v in grouped.items()}

        delayed_targets = {r.target_id for r in routes if r.status == "delayed"}
        delayed_sources = {r.source_id for r in routes if r.status == "delayed"}
        route_lt_by_target: dict[str, list[int]] = {}
        for r in routes:
            route_lt_by_target.setdefault(r.target_id, []).append(r.lead_time_days)

        nodes: list[NetworkNode] = []
        for fac in facilities:
            lt_samples = route_lt_by_target.get(fac.id) or lt_by_fac.get(fac.id) or [2]
            avg_lt = max(1, int(round(sum(lt_samples) / len(lt_samples))))
            wk = weekly_units.get(fac.id, 0)

            if fac.status in ("critical", "offline", "inactive"):
                node_status = "critical"
            elif fac.id in delayed_targets or fac.id in delayed_sources or fac.current_utilization_pct >= 90.0:
                node_status = "congested"
            else:
                node_status = "optimal"

            nodes.append(
                NetworkNode(
                    id=fac.id,
                    name=fac.name,
                    facility_type=fac.facility_type,
                    parent_hub_id=fac.parent_hub_id,
                    city=fac.city,
                    state=fac.state,
                    latitude=fac.latitude,
                    longitude=fac.longitude,
                    capacity_sqft=fac.capacity_sqft,
                    utilization_pct=fac.current_utilization_pct,
                    throughput=f"{wk:,} units/wk",
                    status=node_status,
                    lead_time_days=avg_lt,
                    inventory_units=inv_by_fac.get(fac.id, 0),
                    needs_review=fac.needs_review,
                )
            )

        connections = [
            NetworkConnection(
                route_id=r.route_id,
                source_id=r.source_id,
                target_id=r.target_id,
                lead_time_days=r.lead_time_days,
                status=r.status,
            )
            for r in routes
        ]
        return NetworkResponse(nodes=nodes, connections=connections)

    # ---------- Dataset Ingestion & Preview ----------
    def validate_dataset(self, df: pd.DataFrame):
        return validate_sales_dataframe(df)

    def get_short_history_combos(self, min_obs: int = MIN_FORECAST_OBSERVATIONS) -> list[ShortHistoryCombo]:
        counts = self.db.get_history_counts()
        return [
            ShortHistoryCombo(
                warehouse_id=row["warehouse_id"],
                product_id=row["product_id"],
                observations=int(row["observations"]),
                required_min=min_obs,
            )
            for row in counts
            if int(row["observations"]) < min_obs
        ]

    def ingest_sales_dataframe(
        self,
        df: pd.DataFrame,
        name: str,
        filename: str,
        company_id: str = "comp_abc",
        warehouse_id: str = "all",
        source_type: str = "User CSV Upload",
        mode: Literal["append", "replace"] = "append",
        auto_create_facilities: bool = True,
    ) -> DatasetUploadResponse:
        rows_received = int(len(df))
        validation = self.validate_dataset(df)

        if validation.missing_columns:
            raise ValidationError(
                f"Missing mandatory column(s): {', '.join(validation.missing_columns)}. "
                "Required columns: date, product_id, units_sold."
            )

        work = df.copy()
        applied_defaults: list[str] = []
        default_wh = warehouse_id if warehouse_id and warehouse_id != "all" else "wh_nagpur"

        if "company_id" not in work.columns or work["company_id"].isna().all():
            work["company_id"] = company_id
            applied_defaults.append(f"company_id='{company_id}'")
        else:
            missing_comp = work["company_id"].isna() | (work["company_id"].astype(str).str.strip() == "")
            if missing_comp.any():
                work.loc[missing_comp, "company_id"] = company_id
                applied_defaults.append(f"company_id='{company_id}' (blank cells)")

        if "warehouse_id" not in work.columns or work["warehouse_id"].isna().all():
            work["warehouse_id"] = default_wh
            applied_defaults.append(f"warehouse_id='{default_wh}'")
        else:
            missing_wh = work["warehouse_id"].isna() | (work["warehouse_id"].astype(str).str.strip() == "")
            if missing_wh.any():
                work.loc[missing_wh, "warehouse_id"] = default_wh
                applied_defaults.append(f"warehouse_id='{default_wh}' (blank cells)")

        optional_defaults_spec = [
            ("category", "Uncategorized"),
            ("unit_price", 0.0),
            ("discount", 0.0),
            ("promotion", False),
            ("inventory_level", 0),
            ("lead_time", 5),
        ]
        for col, default_val in optional_defaults_spec:
            if col not in work.columns:
                work[col] = default_val
                applied_defaults.append(f"{col}={default_val!r}")

        if "product_name" not in work.columns:
            applied_defaults.append("product_name (derived from catalog or product_id)")
        if "holiday" not in work.columns:
            applied_defaults.append("holiday (derived from date calendar)")

        # Row-by-row validity filtering & rejection tracking
        parsed_dates = pd.to_datetime(work["date"], errors="coerce")
        numeric_sales = pd.to_numeric(work["units_sold"], errors="coerce")

        valid_records: list[dict[str, Any]] = []
        rejection_reasons: list[str] = []
        rows_rejected = 0

        for idx, row in work.iterrows():
            dt = parsed_dates.loc[idx]
            pid = str(row.get("product_id", "") or "").strip()
            units = numeric_sales.loc[idx]

            reasons = []
            if pd.isna(dt):
                reasons.append("invalid date")
            if not pid or pid.lower() == "nan":
                reasons.append("missing product_id")
            if pd.isna(units) or float(units) < 0:
                reasons.append("invalid or negative units_sold")

            if reasons:
                rows_rejected += 1
                if len(rejection_reasons) < 25:
                    rejection_reasons.append(f"Row {idx + 1}: {', '.join(reasons)}")
                continue

            comp_val = str(row.get("company_id", company_id) or company_id).strip()
            wh_val = str(row.get("warehouse_id", default_wh) or default_wh).strip()
            prod = self.products.get(pid)

            prod_name = str(row.get("product_name", "") or "").strip()
            if not prod_name or prod_name.lower() == "nan":
                prod_name = prod.name if prod else f"Product {pid}"

            cat_val = str(row.get("category", "") or "").strip()
            if not cat_val or cat_val.lower() in ("nan", "uncategorized") and prod:
                cat_val = prod.category if prod else "Uncategorized"
            elif not cat_val or cat_val.lower() == "nan":
                cat_val = "Uncategorized"

            raw_price = pd.to_numeric(row.get("unit_price"), errors="coerce")
            unit_price = (
                float(raw_price)
                if pd.notna(raw_price) and float(raw_price) >= 0
                else (prod.unit_price if prod else 0.0)
            )
            if pd.isna(raw_price) and prod and "unit_price" not in applied_defaults:
                applied_defaults.append("unit_price (from product catalog)")

            raw_disc = pd.to_numeric(row.get("discount"), errors="coerce")
            discount = float(raw_disc) if pd.notna(raw_disc) and 0.0 <= float(raw_disc) <= 1.0 else 0.0

            raw_promo = row.get("promotion", False)
            if isinstance(raw_promo, str):
                promo = raw_promo.strip().lower() in ("1", "true", "yes", "y")
            elif pd.isna(raw_promo):
                promo = False
            else:
                promo = bool(raw_promo)

            raw_inv = pd.to_numeric(row.get("inventory_level"), errors="coerce")
            inv_level = int(raw_inv) if pd.notna(raw_inv) and float(raw_inv) >= 0 else (prod.current_inventory if prod else 0)

            raw_lt = pd.to_numeric(row.get("lead_time"), errors="coerce")
            lead_time = int(raw_lt) if pd.notna(raw_lt) and float(raw_lt) >= 1 else (prod.lead_time_days if prod else 5)

            raw_hol = row.get("holiday", None)
            if raw_hol is None or (isinstance(raw_hol, float) and pd.isna(raw_hol)):
                holiday = bool(is_indian_holiday(dt.to_pydatetime()))
            elif isinstance(raw_hol, str):
                holiday = raw_hol.strip().lower() in ("1", "true", "yes", "y")
            else:
                holiday = bool(raw_hol)

            units_int = int(round(float(units)))
            raw_rev = pd.to_numeric(row.get("revenue"), errors="coerce")
            revenue = (
                round(float(raw_rev), 2)
                if pd.notna(raw_rev) and float(raw_rev) >= 0
                else round(units_int * unit_price * (1.0 - discount), 2)
            )
            supplier_id = str(row.get("supplier_id", "") or "").strip() or (prod.supplier if prod else "")

            valid_records.append(
                {
                    "date": dt.strftime("%Y-%m-%d"),
                    "company_id": comp_val,
                    "warehouse_id": wh_val,
                    "product_id": pid,
                    "product_name": prod_name,
                    "category": cat_val,
                    "units_sold": units_int,
                    "unit_price": unit_price,
                    "discount": discount,
                    "promotion": promo,
                    "inventory_level": inv_level,
                    "supplier_id": supplier_id,
                    "lead_time": lead_time,
                    "holiday": holiday,
                    "day_of_week": int(dt.weekday()),
                    "revenue": revenue,
                }
            )

        # Ensure companies exist and handle unknown warehouse_ids
        warnings: list[str] = []
        auto_created_facilities: list[str] = []
        unknown_warehouses: list[str] = []

        seen_whs = sorted({r["warehouse_id"] for r in valid_records})
        for wh_id in seen_whs:
            if wh_id not in self.warehouses:
                if auto_create_facilities:
                    sample_comp = next(
                        (r["company_id"] for r in valid_records if r["warehouse_id"] == wh_id),
                        company_id,
                    )
                    self.db.create_facility(
                        WarehouseBase(
                            id=wh_id,
                            company_id=sample_comp,
                            name=f"Auto-Discovered Facility ({wh_id})",
                            facility_type="warehouse",
                            parent_hub_id=None,
                            city="Pending Review",
                            state="Pending Review",
                            country="India",
                            capacity_sqft=50000,
                            current_utilization_pct=0.0,
                            manager="Unassigned",
                            status="operational",
                            needs_review=True,
                        ),
                        allow_upsert=True,
                    )
                    auto_created_facilities.append(wh_id)
                else:
                    unknown_warehouses.append(wh_id)

        if auto_created_facilities:
            warnings.append(
                f"Auto-created {len(auto_created_facilities)} unknown facility(ies) flagged for review: "
                + ", ".join(auto_created_facilities)
            )
        if unknown_warehouses:
            warnings.append(
                f"Found {len(unknown_warehouses)} unknown warehouse_id(s) not registered as facilities: "
                + ", ".join(unknown_warehouses)
            )

        for comp_val in sorted({r["company_id"] for r in valid_records}):
            self.db.ensure_company(comp_val)

        inserted, updated = self.db.upsert_sales_records(
            valid_records,
            mode=mode,
            replace_company_id=company_id,
            replace_warehouse_id=warehouse_id,
        )

        # Save dataset metadata
        ds_id = f"ds_{uuid.uuid4().hex[:8]}"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        dataset_entry = DatasetItem(
            id=ds_id,
            name=name,
            filename=filename,
            company_id=company_id,
            warehouse_id=warehouse_id,
            source_type=source_type,
            rows_count=validation.total_rows,
            columns_count=validation.total_columns,
            quality_score=validation.quality_score,
            status="ready" if rows_rejected == 0 and not warnings else "warning",
            uploaded_at=now_str,
            last_updated=now_str,
            validation_report=validation,
        )
        self.db.save_dataset(dataset_entry)
        self.refresh_cache()

        short_history = self.get_short_history_combos()
        if short_history:
            warnings.append(
                f"{len(short_history)} (warehouse_id, product_id) combination(s) have fewer than "
                f"{MIN_FORECAST_OBSERVATIONS} daily observations and cannot yet be forecasted individually."
            )

        summary = DatasetUploadSummary(
            mode=mode,
            rows_received=rows_received,
            rows_inserted=inserted,
            rows_updated=updated,
            rows_rejected=rows_rejected,
            rejection_reasons=rejection_reasons,
            applied_defaults=applied_defaults,
            auto_created_facilities=auto_created_facilities,
            unknown_warehouses=unknown_warehouses,
            warnings=warnings,
            short_history_combos=short_history,
        )
        return DatasetUploadResponse(
            success=True,
            dataset=dataset_entry,
            validation=validation,
            summary=summary,
        )

    def get_dataset_preview(
        self,
        dataset_id: str,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> DatasetPreviewResponse:
        ds = self.db.get_dataset(dataset_id)
        if not ds:
            raise NotFoundError(f"Dataset '{dataset_id}' not found.")

        total, rows = self.db.query_sales_preview(
            company_id=ds.company_id,
            warehouse_id=ds.warehouse_id,
            search=search,
            limit=limit,
            offset=offset,
        )
        columns = list(rows[0].keys()) if rows else [
            "date",
            "company_id",
            "warehouse_id",
            "product_id",
            "product_name",
            "category",
            "units_sold",
            "unit_price",
            "discount",
            "promotion",
            "inventory_level",
            "lead_time",
            "holiday",
            "revenue",
        ]
        return DatasetPreviewResponse(
            dataset_id=dataset_id,
            total_rows=total,
            limit=limit,
            offset=offset,
            columns=columns,
            rows=rows,
        )

    # ---------- Analytics & Anomalies ----------
    def _filtered_sales(
        self,
        company_id: str | None = None,
        warehouse_id: str | None = None,
        facility_type: str | None = None,
    ) -> pd.DataFrame:
        df = self.sales_df.copy()
        if df.empty:
            return df
        if company_id and company_id != "all":
            df = df[df["company_id"] == company_id]
        if facility_type and facility_type != "all":
            matching_whs = {
                w.id for w in self.warehouses.values() if w.facility_type == facility_type
            }
            df = df[df["warehouse_id"].isin(matching_whs)]
        if warehouse_id and warehouse_id != "all":
            df = df[df["warehouse_id"] == warehouse_id]
        return df

    def get_sales_analytics(
        self,
        company_id: str | None = "comp_abc",
        warehouse_id: str | None = None,
        facility_type: str | None = None,
        days: int = 60,
    ) -> SalesAnalyticsResponse:
        df = self._filtered_sales(company_id=company_id, warehouse_id=warehouse_id, facility_type=facility_type)
        if df.empty:
            return SalesAnalyticsResponse(
                total_units=0,
                total_revenue=0.0,
                daily_avg_revenue=0.0,
                monthly_sales=[],
                daily_sales=[],
                category_performance=[],
                facility_performance=[],
                top_products=[],
                yoy_comparison=[],
            )

        df["dt"] = pd.to_datetime(df["date"], errors="coerce")
        df = df.dropna(subset=["dt"])

        total_units = int(df["units_sold"].sum())
        total_revenue = round(float(df["revenue"].sum()), 2)
        n_days = max(1, int(df["dt"].dt.date.nunique()))
        daily_avg_revenue = round(total_revenue / n_days, 2)

        # Monthly progression
        df["ym"] = df["dt"].dt.strftime("%Y-%m")
        monthly_grp = df.groupby("ym", sort=True).agg({"units_sold": "sum", "revenue": "sum"}).reset_index()
        monthly_sales = [
            SalesSeriesPoint(
                label=str(r["ym"]),
                sales=int(r["units_sold"]),
                revenue=round(float(r["revenue"]), 2),
            )
            for _, r in monthly_grp.tail(18).iterrows()
        ]

        # Recent daily series
        max_dt = df["dt"].max()
        cutoff = max_dt - pd.Timedelta(days=max(1, days - 1))
        recent_df = df[df["dt"] >= cutoff]
        daily_grp = recent_df.groupby("date", sort=True).agg({"units_sold": "sum", "revenue": "sum"}).reset_index()
        daily_sales = [
            SalesSeriesPoint(
                label=str(r["date"]),
                sales=int(r["units_sold"]),
                revenue=round(float(r["revenue"]), 2),
            )
            for _, r in daily_grp.iterrows()
        ]

        # Category breakdown
        cat_grp = (
            df.groupby("category", as_index=False)
            .agg({"units_sold": "sum", "revenue": "sum"})
            .sort_values("revenue", ascending=False)
        )
        category_performance = [
            CategoryPerformanceItem(
                category=str(r["category"]),
                sales=int(r["units_sold"]),
                revenue=round(float(r["revenue"]), 2),
            )
            for _, r in cat_grp.iterrows()
        ]

        # Facility breakdown
        fac_grp = (
            df.groupby("warehouse_id", as_index=False)
            .agg({"units_sold": "sum", "revenue": "sum"})
            .sort_values("revenue", ascending=False)
        )
        facility_performance = []
        for _, r in fac_grp.iterrows():
            wid = str(r["warehouse_id"])
            wh = self.warehouses.get(wid)
            facility_performance.append(
                FacilityPerformanceItem(
                    warehouse_id=wid,
                    facility_name=wh.name if wh else wid,
                    facility_type=wh.facility_type if wh else "warehouse",
                    sales=int(r["units_sold"]),
                    revenue=round(float(r["revenue"]), 2),
                )
            )

        # Top products
        prod_grp = (
            df.groupby(["product_id", "product_name", "category"], as_index=False)
            .agg({"units_sold": "sum", "revenue": "sum"})
            .sort_values("revenue", ascending=False)
            .head(10)
        )
        top_products = []
        for _, r in prod_grp.iterrows():
            pid = str(r["product_id"])
            prod = self.products.get(pid)
            top_products.append(
                TopProductSalesItem(
                    product_id=pid,
                    name=str(r["product_name"] or (prod.name if prod else pid)),
                    category=str(r["category"]),
                    units_sold=int(r["units_sold"]),
                    revenue=round(float(r["revenue"]), 2),
                    current_inventory=prod.current_inventory if prod else 0,
                    demand_trend=(prod.demand_trend or "stable") if prod else "stable",
                )
            )

        # Year-over-Year comparison using latest year vs prior year by month
        df["year"] = df["dt"].dt.year
        df["month_num"] = df["dt"].dt.month
        latest_year = int(df["year"].max())
        prior_year = latest_year - 1
        this_yr = df[df["year"] == latest_year].groupby("month_num")["revenue"].sum().to_dict()
        last_yr = df[df["year"] == prior_year].groupby("month_num")["revenue"].sum().to_dict()
        month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        yoy_comparison = [
            YoYComparisonItem(
                month=month_names[m - 1],
                this_year=round(float(this_yr.get(m, 0.0)), 2),
                last_year=round(float(last_yr.get(m, 0.0)), 2),
            )
            for m in range(1, 13)
            if (m in this_yr or m in last_yr)
        ]

        return SalesAnalyticsResponse(
            total_units=total_units,
            total_revenue=total_revenue,
            daily_avg_revenue=daily_avg_revenue,
            monthly_sales=monthly_sales,
            daily_sales=daily_sales,
            category_performance=category_performance,
            facility_performance=facility_performance,
            top_products=top_products,
            yoy_comparison=yoy_comparison,
        )

    def detect_anomalies(
        self,
        company_id: str | None = "comp_abc",
        warehouse_id: str | None = None,
        facility_type: str | None = None,
    ) -> list[AnomalyItem]:
        df = self._filtered_sales(company_id=company_id, warehouse_id=warehouse_id, facility_type=facility_type)
        anomalies: list[AnomalyItem] = []

        if not df.empty:
            df = df.sort_values("date")
            for (wid, pid), grp in df.groupby(["warehouse_id", "product_id"]):
                if len(grp) < 14:
                    continue
                recent = grp.tail(30)
                mean_u = float(grp["units_sold"].mean())
                std_u = float(grp["units_sold"].std())
                if std_u < 1e-6:
                    continue
                wh = self.warehouses.get(str(wid))
                wh_name = wh.name if wh else str(wid)
                ftype = wh.facility_type if wh else "warehouse"
                prod_name = str(recent.iloc[-1]["product_name"] or pid)

                # Flag strongest recent spike or drop (> 2.2 sigma)
                z_scores = (recent["units_sold"] - mean_u) / std_u
                max_idx = z_scores.abs().idxmax()
                z_val = float(z_scores.loc[max_idx])
                if abs(z_val) >= 2.2:
                    row = recent.loc[max_idx]
                    actual = float(row["units_sold"])
                    pct = ((actual - mean_u) / max(1.0, mean_u)) * 100.0
                    is_spike = z_val > 0
                    sev = "critical" if abs(z_val) >= 3.2 else "high" if abs(z_val) >= 2.7 else "medium"
                    anomalies.append(
                        AnomalyItem(
                            id=f"anom_sales_{wid}_{pid}_{row['date']}",
                            product_id=str(pid),
                            product_name=prod_name,
                            warehouse_id=str(wid),
                            warehouse_name=wh_name,
                            facility_type=ftype,
                            type="spike" if is_spike else "drop",
                            severity=sev,
                            description=(
                                f"Unusual demand {'surge' if is_spike else 'drop'} at {wh_name} "
                                f"(z={z_val:+.2f} vs historical mean)."
                            ),
                            expected=round(mean_u, 1),
                            actual=round(actual, 1),
                            deviation=f"{pct:+.1f}%",
                            date=str(row["date"]),
                        )
                    )

        # Inventory anomalies from live product thresholds
        for prod in self.list_products(warehouse_id=warehouse_id, facility_type=facility_type):
            wh = self.warehouses.get(prod.warehouse_id)
            wh_name = wh.name if wh else prod.warehouse_id
            ftype = wh.facility_type if wh else "warehouse"
            if prod.current_inventory <= prod.minimum_stock:
                pct = ((prod.current_inventory - prod.minimum_stock) / max(1, prod.minimum_stock)) * 100.0
                anomalies.append(
                    AnomalyItem(
                        id=f"anom_inv_low_{prod.id}",
                        product_id=prod.id,
                        product_name=prod.name,
                        warehouse_id=prod.warehouse_id,
                        warehouse_name=wh_name,
                        facility_type=ftype,
                        type="inventory",
                        severity="critical" if prod.current_inventory <= prod.minimum_stock * 0.6 else "high",
                        description=f"On-hand stock ({prod.current_inventory}) at or below minimum threshold ({prod.minimum_stock}) at {wh_name}.",
                        expected=float(prod.minimum_stock),
                        actual=float(prod.current_inventory),
                        deviation=f"{pct:+.1f}%",
                        date=datetime.now().strftime("%Y-%m-%d"),
                    )
                )
            elif prod.current_inventory > prod.maximum_stock:
                pct = ((prod.current_inventory - prod.maximum_stock) / max(1, prod.maximum_stock)) * 100.0
                anomalies.append(
                    AnomalyItem(
                        id=f"anom_inv_high_{prod.id}",
                        product_id=prod.id,
                        product_name=prod.name,
                        warehouse_id=prod.warehouse_id,
                        warehouse_name=wh_name,
                        facility_type=ftype,
                        type="inventory",
                        severity="low",
                        description=f"Inventory exceeds maximum target ({prod.maximum_stock}) at {wh_name}.",
                        expected=float(prod.maximum_stock),
                        actual=float(prod.current_inventory),
                        deviation=f"{pct:+.1f}%",
                        date=datetime.now().strftime("%Y-%m-%d"),
                    )
                )

        severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        anomalies.sort(key=lambda a: (severity_order.get(a.severity, 9), a.date), reverse=False)
        return anomalies


data_service = DataService()
