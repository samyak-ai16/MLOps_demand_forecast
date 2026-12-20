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
    CompanyBase,
    CompanyCreate,
    DatasetItem,
    DatasetPreviewResponse,
    DatasetUploadResponse,
    DatasetUploadSummary,
    NetworkConnection,
    NetworkNode,
    NetworkResponse,
    ProductBase,
    ProductCreate,
    ShortHistoryCombo,
    SupplyRouteBase,
    SupplyRouteCreate,
    SupplyRouteUpdate,
    WarehouseBase,
    WarehouseCreate,
    WarehouseUpdate,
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
    ) -> list[ProductBase]:
        items = list(self.warehouses and self.products.values())
        if warehouse_id and warehouse_id != "all":
            items = [p for p in items if p.warehouse_id == warehouse_id]
        if category and category != "all":
            items = [p for p in items if p.category.lower() == category.lower()]
        if search:
            s = search.lower()
            items = [
                p for p in items
                if s in p.name.lower() or s in p.sku.lower() or s in p.brand.lower()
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


data_service = DataService()
