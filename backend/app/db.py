"""Database connection, versioned SQL migrations, and persistent repositories."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

import pandas as pd

from .models.schemas import (
    CompanyBase,
    DatasetItem,
    DatasetValidationReport,
    ProductBase,
    SupplyRouteBase,
    WarehouseBase,
)

logger = logging.getLogger("demandflow.db")

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = (
    "/tmp/demandflow_data/app.db"
    if os.environ.get("VERCEL")
    else os.path.join(APP_DIR, "data", "app.db")
)
MIGRATIONS_DIR = os.path.join(APP_DIR, "migrations")


class ConflictError(Exception):
    """Raised when attempting to insert a duplicate primary identifier."""


class ValidationError(Exception):
    """Raised when a domain constraint (parent hub, route cycle, etc.) is violated."""


class NotFoundError(Exception):
    """Raised when a requested record does not exist."""


def resolve_sqlite_path(database_url: str | None = None) -> str:
    """
    Resolve a SQLite file path from DATABASE_URL (or default to app/data/app.db).
    Kept behind a clean resolver so a PostgreSQL driver can be plugged in later.
    """
    raw = (database_url or os.environ.get("DATABASE_URL") or "").strip()
    if not raw:
        return DEFAULT_DB_PATH
    if raw.startswith(("postgresql://", "postgres://")):
        raise NotImplementedError(
            "PostgreSQL DATABASE_URL detected. Install psycopg/SQLAlchemy and swap the AppDatabase backend; "
            "SQLite is currently configured as the default storage driver."
        )
    if raw.startswith("sqlite:///"):
        path = raw[len("sqlite:///") :]
        # Handle relative sqlite:///data/app.db or absolute sqlite:///C:/...
        if path.startswith("/") and len(path) > 2 and path[2] == ":":
            path = path[1:]
        return os.path.abspath(path) if not os.path.isabs(path) else path
    if raw == ":memory:":
        return raw
    return os.path.abspath(raw) if not os.path.isabs(raw) else raw


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class AppDatabase:
    """SQLite-backed persistence repository with versioned SQL migrations."""

    def __init__(self, database_url: str | None = None):
        self.db_path = resolve_sqlite_path(database_url)
        if self.db_path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        self._apply_migrations()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _apply_migrations(self) -> None:
        if not os.path.isdir(MIGRATIONS_DIR):
            raise FileNotFoundError(f"Migrations directory missing: {MIGRATIONS_DIR}")

        migration_files = sorted(f for f in os.listdir(MIGRATIONS_DIR) if f.endswith(".sql"))
        with self.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL
                );
                """
            )
            applied = {
                row["version"]
                for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
            }
            for filename in migration_files:
                version = filename.split("_", 1)[0]
                if version in applied:
                    continue
                filepath = os.path.join(MIGRATIONS_DIR, filename)
                with open(filepath, encoding="utf-8") as fh:
                    sql_script = fh.read()
                conn.executescript(sql_script)
                conn.execute("PRAGMA foreign_keys = ON;")
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                    (version, filename, _now_iso()),
                )
                logger.info("Applied database migration %s", filename)

    def get_applied_migrations(self) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute("SELECT name FROM schema_migrations ORDER BY version").fetchall()
            return [row["name"] for row in rows]

    def is_empty(self) -> bool:
        with self.connect() as conn:
            comp_count = conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
            fac_count = conn.execute("SELECT COUNT(*) FROM facilities").fetchone()[0]
            return comp_count == 0 and fac_count == 0

    def reset_all_data(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                DELETE FROM supply_routes;
                DELETE FROM daily_sales;
                DELETE FROM products;
                DELETE FROM datasets;
                UPDATE facilities SET parent_hub_id = NULL;
                DELETE FROM facilities;
                DELETE FROM companies;
                """
            )

    # ---------- Companies ----------
    def list_companies(self) -> list[CompanyBase]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM companies ORDER BY id").fetchall()
            return [CompanyBase(**dict(r)) for r in rows]

    def get_company(self, company_id: str) -> CompanyBase | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
            return CompanyBase(**dict(row)) if row else None

    def create_company(self, company: CompanyBase, allow_upsert: bool = False) -> CompanyBase:
        with self.connect() as conn:
            exists = conn.execute("SELECT 1 FROM companies WHERE id = ?", (company.id,)).fetchone()
            if exists and not allow_upsert:
                raise ConflictError(f"Company '{company.id}' already exists.")
            conn.execute(
                """
                INSERT OR REPLACE INTO companies (id, name, industry, currency, status)
                VALUES (?, ?, ?, ?, ?)
                """,
                (company.id, company.name, company.industry, company.currency, company.status),
            )
            return company

    def ensure_company(self, company_id: str) -> CompanyBase:
        existing = self.get_company(company_id)
        if existing:
            return existing
        return self.create_company(
            CompanyBase(id=company_id, name=f"Enterprise {company_id}", status="active"),
            allow_upsert=True,
        )

    # ---------- Facilities (Hubs, Stores, Warehouses) ----------
    @staticmethod
    def _row_to_facility(row: sqlite3.Row) -> WarehouseBase:
        data = dict(row)
        data["needs_review"] = bool(data.get("needs_review", 0))
        data.pop("created_at", None)
        data.pop("updated_at", None)
        return WarehouseBase(**data)

    def _validate_facility_parent(
        self,
        conn: sqlite3.Connection,
        facility_id: str,
        facility_type: str,
        parent_hub_id: str | None,
    ) -> None:
        if facility_type == "hub" and parent_hub_id is not None:
            raise ValidationError("Facilities of type 'hub' cannot have a parent_hub_id.")
        if parent_hub_id is not None:
            if parent_hub_id == facility_id:
                raise ValidationError("A facility cannot reference itself as parent_hub_id.")
            parent = conn.execute(
                "SELECT id, facility_type FROM facilities WHERE id = ?", (parent_hub_id,)
            ).fetchone()
            if not parent:
                raise ValidationError(f"parent_hub_id '{parent_hub_id}' does not exist.")
            if parent["facility_type"] != "hub":
                raise ValidationError(
                    f"parent_hub_id '{parent_hub_id}' must reference a facility of type 'hub' "
                    f"(found '{parent['facility_type']}')."
                )

    def list_facilities(
        self,
        company_id: str | None = None,
        facility_type: str | None = None,
        parent_hub_id: str | None = None,
    ) -> list[WarehouseBase]:
        clauses = []
        params: list[Any] = []
        if company_id and company_id != "all":
            clauses.append("company_id = ?")
            params.append(company_id)
        if facility_type and facility_type != "all":
            clauses.append("facility_type = ?")
            params.append(facility_type)
        if parent_hub_id and parent_hub_id != "all":
            clauses.append("parent_hub_id = ?")
            params.append(parent_hub_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM facilities {where_sql} ORDER BY created_at, id",
                params,
            ).fetchall()
            return [self._row_to_facility(r) for r in rows]

    def get_facility(self, facility_id: str) -> WarehouseBase | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM facilities WHERE id = ?", (facility_id,)).fetchone()
            return self._row_to_facility(row) if row else None

    def create_facility(self, facility: WarehouseBase, allow_upsert: bool = False) -> WarehouseBase:
        self.ensure_company(facility.company_id)
        now = _now_iso()
        with self.connect() as conn:
            exists = conn.execute("SELECT 1 FROM facilities WHERE id = ?", (facility.id,)).fetchone()
            if exists and not allow_upsert:
                raise ConflictError(f"Facility '{facility.id}' already exists.")
            self._validate_facility_parent(
                conn, facility.id, facility.facility_type, facility.parent_hub_id
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO facilities (
                    id, company_id, name, facility_type, parent_hub_id,
                    city, state, country, latitude, longitude,
                    capacity_sqft, current_utilization_pct, manager, status,
                    needs_review, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    facility.id,
                    facility.company_id,
                    facility.name,
                    facility.facility_type,
                    facility.parent_hub_id,
                    facility.city,
                    facility.state,
                    facility.country,
                    facility.latitude,
                    facility.longitude,
                    facility.capacity_sqft,
                    facility.current_utilization_pct,
                    facility.manager,
                    facility.status,
                    1 if facility.needs_review else 0,
                    now,
                    now,
                ),
            )
            return facility

    def update_facility(self, facility_id: str, updates: dict[str, Any]) -> WarehouseBase:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM facilities WHERE id = ?", (facility_id,)).fetchone()
            if not row:
                raise NotFoundError(f"Facility '{facility_id}' not found.")

            merged = dict(row)
            merged["needs_review"] = bool(merged.get("needs_review", 0))
            for key, value in updates.items():
                merged[key] = value

            # If demoting a hub, ensure no child stores still point to it
            if row["facility_type"] == "hub" and merged["facility_type"] != "hub":
                children = conn.execute(
                    "SELECT COUNT(*) FROM facilities WHERE parent_hub_id = ?", (facility_id,)
                ).fetchone()[0]
                if children > 0:
                    raise ValidationError(
                        f"Cannot change facility_type of '{facility_id}' from 'hub' while {children} child facility(ies) reference it."
                    )

            self._validate_facility_parent(
                conn, facility_id, merged["facility_type"], merged.get("parent_hub_id")
            )

            now = _now_iso()
            conn.execute(
                """
                UPDATE facilities SET
                    name = ?, facility_type = ?, parent_hub_id = ?,
                    city = ?, state = ?, country = ?, latitude = ?, longitude = ?,
                    capacity_sqft = ?, current_utilization_pct = ?, manager = ?, status = ?,
                    needs_review = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    merged["name"],
                    merged["facility_type"],
                    merged.get("parent_hub_id"),
                    merged["city"],
                    merged["state"],
                    merged["country"],
                    merged.get("latitude"),
                    merged.get("longitude"),
                    merged["capacity_sqft"],
                    merged["current_utilization_pct"],
                    merged["manager"],
                    merged["status"],
                    1 if merged.get("needs_review") else 0,
                    now,
                    facility_id,
                ),
            )
            updated_row = conn.execute("SELECT * FROM facilities WHERE id = ?", (facility_id,)).fetchone()
            return self._row_to_facility(updated_row)

    def delete_facility(self, facility_id: str, force: bool = False) -> dict[str, int]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM facilities WHERE id = ?", (facility_id,)).fetchone()
            if not row:
                raise NotFoundError(f"Facility '{facility_id}' not found.")

            child_count = conn.execute(
                "SELECT COUNT(*) FROM facilities WHERE parent_hub_id = ?", (facility_id,)
            ).fetchone()[0]
            route_count = conn.execute(
                "SELECT COUNT(*) FROM supply_routes WHERE source_id = ? OR target_id = ?",
                (facility_id, facility_id),
            ).fetchone()[0]
            sales_count = conn.execute(
                "SELECT COUNT(*) FROM daily_sales WHERE warehouse_id = ?", (facility_id,)
            ).fetchone()[0]
            product_count = conn.execute(
                "SELECT COUNT(*) FROM products WHERE warehouse_id = ?", (facility_id,)
            ).fetchone()[0]

            if not force and (child_count > 0 or route_count > 0 or sales_count > 0 or product_count > 0):
                reasons = []
                if child_count > 0:
                    reasons.append(f"{child_count} child store/facility(ies)")
                if route_count > 0:
                    reasons.append(f"{route_count} supply route(s)")
                if sales_count > 0:
                    reasons.append(f"{sales_count} historical sales record(s)")
                if product_count > 0:
                    reasons.append(f"{product_count} product(s)")
                raise ConflictError(
                    f"Cannot delete facility '{facility_id}' because it has {', '.join(reasons)}. "
                    "Pass force=true to override."
                )

            if force:
                conn.execute("UPDATE facilities SET parent_hub_id = NULL WHERE parent_hub_id = ?", (facility_id,))
                conn.execute(
                    "DELETE FROM supply_routes WHERE source_id = ? OR target_id = ?",
                    (facility_id, facility_id),
                )
                conn.execute("DELETE FROM daily_sales WHERE warehouse_id = ?", (facility_id,))
                conn.execute("DELETE FROM products WHERE warehouse_id = ?", (facility_id,))

            conn.execute("DELETE FROM facilities WHERE id = ?", (facility_id,))
            return {
                "unlinked_children": child_count if force else 0,
                "deleted_routes": route_count if force else 0,
                "deleted_sales": sales_count if force else 0,
                "deleted_products": product_count if force else 0,
            }

    # ---------- Products ----------
    def list_products(self) -> list[ProductBase]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM products ORDER BY id").fetchall()
            return [ProductBase(**dict(r)) for r in rows]

    def get_product(self, product_id: str) -> ProductBase | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            return ProductBase(**dict(row)) if row else None

    def create_product(self, product: ProductBase, allow_upsert: bool = False) -> ProductBase:
        self.ensure_company(product.company_id)
        with self.connect() as conn:
            exists = conn.execute("SELECT 1 FROM products WHERE id = ?", (product.id,)).fetchone()
            if exists and not allow_upsert:
                raise ConflictError(f"Product '{product.id}' already exists.")
            wh = conn.execute("SELECT 1 FROM facilities WHERE id = ?", (product.warehouse_id,)).fetchone()
            if not wh:
                raise ValidationError(f"warehouse_id '{product.warehouse_id}' does not exist.")
            conn.execute(
                """
                INSERT OR REPLACE INTO products (
                    id, company_id, warehouse_id, name, category, brand, sku,
                    description, unit_price, cost_price, supplier,
                    current_inventory, minimum_stock, maximum_stock, lead_time_days,
                    demand_trend, predicted_demand_7d
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    product.id,
                    product.company_id,
                    product.warehouse_id,
                    product.name,
                    product.category,
                    product.brand,
                    product.sku,
                    product.description or "",
                    product.unit_price,
                    product.cost_price,
                    product.supplier,
                    product.current_inventory,
                    product.minimum_stock,
                    product.maximum_stock,
                    product.lead_time_days,
                    product.demand_trend,
                    product.predicted_demand_7d,
                ),
            )
            return product

    def update_product(self, product_id: str, product: ProductBase) -> ProductBase:
        with self.connect() as conn:
            exists = conn.execute("SELECT 1 FROM products WHERE id = ?", (product_id,)).fetchone()
            if not exists:
                raise NotFoundError(f"Product '{product_id}' not found.")
            wh = conn.execute("SELECT 1 FROM facilities WHERE id = ?", (product.warehouse_id,)).fetchone()
            if not wh:
                raise ValidationError(f"warehouse_id '{product.warehouse_id}' does not exist.")
            conn.execute(
                """
                UPDATE products SET
                    warehouse_id = ?, name = ?, category = ?, brand = ?, sku = ?,
                    description = ?, unit_price = ?, cost_price = ?, supplier = ?,
                    current_inventory = ?, minimum_stock = ?, maximum_stock = ?, lead_time_days = ?,
                    demand_trend = ?, predicted_demand_7d = ?
                WHERE id = ?
                """,
                (
                    product.warehouse_id,
                    product.name,
                    product.category,
                    product.brand,
                    product.sku,
                    product.description or "",
                    product.unit_price,
                    product.cost_price,
                    product.supplier,
                    product.current_inventory,
                    product.minimum_stock,
                    product.maximum_stock,
                    product.lead_time_days,
                    product.demand_trend,
                    product.predicted_demand_7d,
                    product_id,
                ),
            )
            return product

    def delete_product(self, product_id: str) -> None:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
            if cur.rowcount == 0:
                raise NotFoundError(f"Product '{product_id}' not found.")

    # ---------- Supply Routes ----------
    def _row_to_route(self, row: sqlite3.Row) -> SupplyRouteBase:
        data = dict(row)
        data.pop("created_at", None)
        data.pop("updated_at", None)
        return SupplyRouteBase(**data)

    def _validate_route(
        self,
        conn: sqlite3.Connection,
        source_id: str,
        target_id: str,
        exclude_route_id: str | None = None,
    ) -> None:
        if source_id == target_id:
            raise ValidationError("Self-routes are not allowed (source_id cannot equal target_id).")

        for endpoint in (source_id, target_id):
            if not conn.execute("SELECT 1 FROM facilities WHERE id = ?", (endpoint,)).fetchone():
                raise ValidationError(f"Facility '{endpoint}' does not exist.")

        # Cycle detection: check if source_id is reachable from target_id via existing routes
        rows = conn.execute(
            "SELECT route_id, source_id, target_id FROM supply_routes"
        ).fetchall()
        adj: dict[str, list[str]] = {}
        for r in rows:
            if exclude_route_id and r["route_id"] == exclude_route_id:
                continue
            adj.setdefault(r["source_id"], []).append(r["target_id"])

        visited: set[str] = set()
        queue: deque[str] = deque([target_id])
        while queue:
            curr = queue.popleft()
            if curr == source_id:
                raise ValidationError(
                    f"Adding route {source_id} -> {target_id} would create a cycle in the supply network."
                )
            if curr in visited:
                continue
            visited.add(curr)
            queue.extend(adj.get(curr, []))

    def list_routes(self) -> list[SupplyRouteBase]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM supply_routes ORDER BY created_at, route_id").fetchall()
            return [self._row_to_route(r) for r in rows]

    def create_route(self, route: SupplyRouteBase, allow_upsert: bool = False) -> SupplyRouteBase:
        now = _now_iso()
        with self.connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM supply_routes WHERE route_id = ?", (route.route_id,)
            ).fetchone()
            if exists and not allow_upsert:
                raise ConflictError(f"Supply route '{route.route_id}' already exists.")
            self._validate_route(
                conn,
                route.source_id,
                route.target_id,
                exclude_route_id=route.route_id if allow_upsert else None,
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO supply_routes (
                    route_id, source_id, target_id, lead_time_days, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    route.route_id,
                    route.source_id,
                    route.target_id,
                    route.lead_time_days,
                    route.status,
                    now,
                    now,
                ),
            )
            return route

    def update_route(self, route_id: str, updates: dict[str, Any]) -> SupplyRouteBase:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM supply_routes WHERE route_id = ?", (route_id,)
            ).fetchone()
            if not row:
                raise NotFoundError(f"Supply route '{route_id}' not found.")
            merged = dict(row)
            merged.update(updates)
            self._validate_route(conn, merged["source_id"], merged["target_id"], exclude_route_id=route_id)
            now = _now_iso()
            conn.execute(
                """
                UPDATE supply_routes
                SET source_id = ?, target_id = ?, lead_time_days = ?, status = ?, updated_at = ?
                WHERE route_id = ?
                """,
                (
                    merged["source_id"],
                    merged["target_id"],
                    merged["lead_time_days"],
                    merged["status"],
                    now,
                    route_id,
                ),
            )
            updated = conn.execute(
                "SELECT * FROM supply_routes WHERE route_id = ?", (route_id,)
            ).fetchone()
            return self._row_to_route(updated)

    def delete_route(self, route_id: str) -> None:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM supply_routes WHERE route_id = ?", (route_id,))
            if cur.rowcount == 0:
                raise NotFoundError(f"Supply route '{route_id}' not found.")

    # ---------- Daily Sales ----------
    def load_sales_dataframe(self) -> pd.DataFrame:
        with self.connect() as conn:
            df = pd.read_sql_query(
                "SELECT * FROM daily_sales ORDER BY date, company_id, warehouse_id, product_id",
                conn,
            )
        if df.empty:
            return pd.DataFrame(
                columns=[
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
                    "supplier_id",
                    "lead_time",
                    "holiday",
                    "day_of_week",
                    "revenue",
                ]
            )
        df["promotion"] = df["promotion"].astype(bool)
        df["holiday"] = df["holiday"].astype(bool)
        return df

    def upsert_sales_records(
        self,
        records: list[dict[str, Any]],
        mode: str = "append",
        replace_company_id: str | None = None,
        replace_warehouse_id: str | None = None,
    ) -> tuple[int, int]:
        """
        Upsert daily sales records keyed on (date, company_id, warehouse_id, product_id).
        Returns (inserted_count, updated_count).
        """
        if not records and mode != "replace":
            return 0, 0

        with self.connect() as conn:
            if mode == "replace":
                if replace_warehouse_id and replace_warehouse_id != "all":
                    if replace_company_id and replace_company_id != "all":
                        conn.execute(
                            "DELETE FROM daily_sales WHERE company_id = ? AND warehouse_id = ?",
                            (replace_company_id, replace_warehouse_id),
                        )
                    else:
                        conn.execute(
                            "DELETE FROM daily_sales WHERE warehouse_id = ?",
                            (replace_warehouse_id,),
                        )
                elif replace_company_id and replace_company_id != "all":
                    conn.execute(
                        "DELETE FROM daily_sales WHERE company_id = ?",
                        (replace_company_id,),
                    )
                else:
                    conn.execute("DELETE FROM daily_sales")

            if not records:
                return 0, 0

            # Deduplicate inside the incoming batch (keep last) and track keys for inserted vs updated counts
            deduped: dict[tuple[str, str, str, str], dict[str, Any]] = {}
            for rec in records:
                key = (
                    str(rec["date"]),
                    str(rec["company_id"]),
                    str(rec["warehouse_id"]),
                    str(rec["product_id"]),
                )
                deduped[key] = rec

            existing_keys: set[tuple[str, str, str, str]] = set()
            if mode != "replace":
                existing_rows = conn.execute(
                    "SELECT date, company_id, warehouse_id, product_id FROM daily_sales"
                ).fetchall()
                existing_keys = {
                    (r["date"], r["company_id"], r["warehouse_id"], r["product_id"])
                    for r in existing_rows
                }

            inserted = 0
            updated = 0
            params = []
            for key, rec in deduped.items():
                if key in existing_keys:
                    updated += 1
                else:
                    inserted += 1
                params.append(
                    (
                        str(rec["date"]),
                        str(rec["company_id"]),
                        str(rec["warehouse_id"]),
                        str(rec["product_id"]),
                        str(rec.get("product_name", "")),
                        str(rec.get("category", "Uncategorized")),
                        int(rec["units_sold"]),
                        float(rec.get("unit_price", 0.0)),
                        float(rec.get("discount", 0.0)),
                        1 if bool(rec.get("promotion", False)) else 0,
                        int(rec.get("inventory_level", 0)),
                        str(rec.get("supplier_id", "")),
                        int(rec.get("lead_time", 5)),
                        1 if bool(rec.get("holiday", False)) else 0,
                        int(rec.get("day_of_week", 0)),
                        float(rec.get("revenue", 0.0)),
                    )
                )

            conn.executemany(
                """
                INSERT INTO daily_sales (
                    date, company_id, warehouse_id, product_id, product_name, category,
                    units_sold, unit_price, discount, promotion, inventory_level,
                    supplier_id, lead_time, holiday, day_of_week, revenue
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(date, company_id, warehouse_id, product_id) DO UPDATE SET
                    product_name = excluded.product_name,
                    category = excluded.category,
                    units_sold = excluded.units_sold,
                    unit_price = excluded.unit_price,
                    discount = excluded.discount,
                    promotion = excluded.promotion,
                    inventory_level = excluded.inventory_level,
                    supplier_id = excluded.supplier_id,
                    lead_time = excluded.lead_time,
                    holiday = excluded.holiday,
                    day_of_week = excluded.day_of_week,
                    revenue = excluded.revenue
                """,
                params,
            )
            return inserted, updated

    def get_history_counts(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT warehouse_id, product_id, COUNT(DISTINCT date) AS observations
                FROM daily_sales
                GROUP BY warehouse_id, product_id
                ORDER BY warehouse_id, product_id
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def query_sales_preview(
        self,
        company_id: str | None = None,
        warehouse_id: str | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[int, list[dict[str, Any]]]:
        clauses = []
        params: list[Any] = []
        if company_id and company_id != "all":
            clauses.append("company_id = ?")
            params.append(company_id)
        if warehouse_id and warehouse_id != "all":
            clauses.append("warehouse_id = ?")
            params.append(warehouse_id)
        if search:
            clauses.append("(LOWER(product_id) LIKE ? OR LOWER(product_name) LIKE ? OR LOWER(warehouse_id) LIKE ?)")
            term = f"%{search.lower()}%"
            params.extend([term, term, term])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self.connect() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM daily_sales {where_sql}",
                params,
            ).fetchone()[0]
            rows = conn.execute(
                f"""
                SELECT date, company_id, warehouse_id, product_id, product_name, category,
                       units_sold, unit_price, discount, promotion, inventory_level,
                       lead_time, holiday, revenue
                FROM daily_sales {where_sql}
                ORDER BY date DESC, warehouse_id, product_id
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["promotion"] = bool(d["promotion"])
                d["holiday"] = bool(d["holiday"])
                result.append(d)
            return int(total), result

    # ---------- Datasets ----------
    def save_dataset(self, dataset: DatasetItem) -> DatasetItem:
        report_json = dataset.validation_report.model_dump_json() if dataset.validation_report else None
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO datasets (
                    id, name, filename, company_id, warehouse_id, source_type,
                    rows_count, columns_count, quality_score, status,
                    uploaded_at, last_updated, validation_report_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dataset.id,
                    dataset.name,
                    dataset.filename,
                    dataset.company_id,
                    dataset.warehouse_id,
                    dataset.source_type,
                    dataset.rows_count,
                    dataset.columns_count,
                    dataset.quality_score,
                    dataset.status,
                    dataset.uploaded_at,
                    dataset.last_updated,
                    report_json,
                ),
            )
            return dataset

    def list_datasets(self) -> list[DatasetItem]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM datasets ORDER BY uploaded_at DESC").fetchall()
            items: list[DatasetItem] = []
            for r in rows:
                d = dict(r)
                report_raw = d.pop("validation_report_json", None)
                report = DatasetValidationReport(**json.loads(report_raw)) if report_raw else None
                items.append(DatasetItem(**d, validation_report=report))
            return items

    def get_dataset(self, dataset_id: str) -> DatasetItem | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            report_raw = d.pop("validation_report_json", None)
            report = DatasetValidationReport(**json.loads(report_raw)) if report_raw else None
            return DatasetItem(**d, validation_report=report)
