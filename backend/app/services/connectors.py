"""Pluggable external data connectors for hubs, stores, and daily sales ingestion."""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any

import pandas as pd
import requests

from ..db import resolve_sqlite_path
from ..models.schemas import (
    ConnectorInfo,
    ConnectorSyncRequest,
    ConnectorSyncResponse,
    WarehouseBase,
)
from .data_service import DataService, data_service

logger = logging.getLogger("demandflow.connectors")

DEFAULT_CSV_FOLDER = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "connector_drop"
)


class ConnectorError(Exception):
    """Raised when a connector configuration is incomplete or a sync fails."""


class DataConnector(ABC):
    """Abstract base class for external ERP, POS, WMS, and database connectors."""

    connector_type: str
    display_name: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if required environment variables / credentials are present."""

    @abstractmethod
    def fetch_facilities(self) -> list[WarehouseBase]:
        """Fetch hub, store, and warehouse definitions from the source system."""

    @abstractmethod
    def fetch_sales(self, since: datetime | None = None) -> pd.DataFrame:
        """Fetch daily sales records (optionally incremental since a timestamp)."""


class CsvFolderConnector(DataConnector):
    """
    Reads `facilities.csv` (optional) and `sales*.csv` from CSV_CONNECTOR_DIR
    (or `backend/app/data/connector_drop` by default).
    """

    connector_type = "csv_folder"
    display_name = "Local / Mounted CSV Folder Drop"

    def __init__(self, folder_path: str | None = None):
        self.folder_path = folder_path or os.environ.get("CSV_CONNECTOR_DIR") or DEFAULT_CSV_FOLDER

    def is_configured(self) -> bool:
        return os.path.isdir(self.folder_path)

    def fetch_facilities(self) -> list[WarehouseBase]:
        fac_path = os.path.join(self.folder_path, "facilities.csv")
        if not os.path.isfile(fac_path):
            return []
        df = pd.read_csv(fac_path)
        facilities: list[WarehouseBase] = []
        for _, row in df.iterrows():
            fid = str(row.get("id", "") or "").strip()
            if not fid:
                continue
            lat = pd.to_numeric(row.get("latitude"), errors="coerce")
            lng = pd.to_numeric(row.get("longitude"), errors="coerce")
            cap = pd.to_numeric(row.get("capacity_sqft"), errors="coerce")
            util = pd.to_numeric(row.get("current_utilization_pct"), errors="coerce")
            parent_raw = row.get("parent_hub_id")
            parent_hub_id = (
                str(parent_raw).strip()
                if pd.notna(parent_raw) and str(parent_raw).strip()
                else None
            )
            facilities.append(
                WarehouseBase(
                    id=fid,
                    company_id=str(row.get("company_id") or "comp_abc"),
                    name=str(row.get("name") or fid),
                    facility_type=str(row.get("facility_type") or "warehouse"),  # type: ignore[arg-type]
                    parent_hub_id=parent_hub_id,
                    city=str(row.get("city") or "Unknown"),
                    state=str(row.get("state") or "Unknown"),
                    country=str(row.get("country") or "India"),
                    latitude=float(lat) if pd.notna(lat) else None,
                    longitude=float(lng) if pd.notna(lng) else None,
                    capacity_sqft=int(cap) if pd.notna(cap) else 50000,
                    current_utilization_pct=float(util) if pd.notna(util) else 50.0,
                    manager=str(row.get("manager") or "Unassigned"),
                    status=str(row.get("status") or "operational"),
                    needs_review=False,
                )
            )
        return facilities

    def fetch_sales(self, since: datetime | None = None) -> pd.DataFrame:
        if not os.path.isdir(self.folder_path):
            raise ConnectorError(
                f"CSV connector folder '{self.folder_path}' does not exist. "
                "Set CSV_CONNECTOR_DIR or provide folder_path."
            )
        sales_files = sorted(
            f
            for f in os.listdir(self.folder_path)
            if f.lower().endswith(".csv") and f.lower() != "facilities.csv"
        )
        if not sales_files:
            return pd.DataFrame(columns=["date", "product_id", "units_sold"])

        frames = [pd.read_csv(os.path.join(self.folder_path, fname)) for fname in sales_files]
        df = pd.concat(frames, ignore_index=True)
        if since is not None and "date" in df.columns:
            parsed = pd.to_datetime(df["date"], errors="coerce")
            df = df[parsed >= pd.Timestamp(since.date())].reset_index(drop=True)
        return df


class SqlConnector(DataConnector):
    """
    SQL database connector configured via environment variables:
    - CONNECTOR_SQL_DSN (e.g. sqlite:///path/to/external.db or postgresql://...)
    - CONNECTOR_FACILITIES_QUERY (optional SQL query)
    - CONNECTOR_SALES_QUERY (optional SQL query)
    """

    connector_type = "sql"
    display_name = "External SQL Database (SQLite / PostgreSQL)"

    def __init__(self, dsn: str | None = None):
        self.dsn = (dsn or os.environ.get("CONNECTOR_SQL_DSN") or "").strip()
        self.facilities_query = os.environ.get(
            "CONNECTOR_FACILITIES_QUERY",
            "SELECT * FROM facilities",
        )
        self.sales_query = os.environ.get(
            "CONNECTOR_SALES_QUERY",
            "SELECT * FROM daily_sales",
        )

    def is_configured(self) -> bool:
        return bool(self.dsn)

    def _open_sqlite(self) -> sqlite3.Connection:
        if not self.dsn:
            raise ConnectorError(
                "SqlConnector is not configured. Set CONNECTOR_SQL_DSN (or pass dsn in request)."
            )
        if self.dsn.startswith(("postgresql://", "postgres://", "mysql://")):
            raise ConnectorError(
                "External PostgreSQL/MySQL DSN detected. Add SQLAlchemy/psycopg2 driver support "
                "in SqlConnector._open_connection() for production external databases."
            )
        path = resolve_sqlite_path(self.dsn)
        if not os.path.isfile(path):
            raise ConnectorError(f"SQLite source database not found at '{path}'.")
        return sqlite3.connect(path, timeout=30.0)

    def fetch_facilities(self) -> list[WarehouseBase]:
        conn = self._open_sqlite()
        try:
            df = pd.read_sql_query(self.facilities_query, conn)
        except Exception as exc:
            logger.warning("SqlConnector.fetch_facilities failed or table missing: %s", exc)
            return []
        finally:
            conn.close()

        facilities: list[WarehouseBase] = []
        for _, row in df.iterrows():
            fid = str(row.get("id", "") or "").strip()
            if not fid:
                continue
            lat = pd.to_numeric(row.get("latitude"), errors="coerce")
            lng = pd.to_numeric(row.get("longitude"), errors="coerce")
            facilities.append(
                WarehouseBase(
                    id=fid,
                    company_id=str(row.get("company_id") or "comp_abc"),
                    name=str(row.get("name") or fid),
                    facility_type=str(row.get("facility_type") or "warehouse"),  # type: ignore[arg-type]
                    parent_hub_id=str(row["parent_hub_id"]).strip() if pd.notna(row.get("parent_hub_id")) and str(row["parent_hub_id"]).strip() else None,
                    city=str(row.get("city") or "Unknown"),
                    state=str(row.get("state") or "Unknown"),
                    country=str(row.get("country") or "India"),
                    latitude=float(lat) if pd.notna(lat) else None,
                    longitude=float(lng) if pd.notna(lng) else None,
                    capacity_sqft=int(row.get("capacity_sqft") or 50000),
                    current_utilization_pct=float(row.get("current_utilization_pct") or 50.0),
                    manager=str(row.get("manager") or "Unassigned"),
                    status=str(row.get("status") or "operational"),
                    needs_review=bool(row.get("needs_review", False)),
                )
            )
        return facilities

    def fetch_sales(self, since: datetime | None = None) -> pd.DataFrame:
        conn = self._open_sqlite()
        try:
            df = pd.read_sql_query(self.sales_query, conn)
        finally:
            conn.close()

        if since is not None and "date" in df.columns:
            parsed = pd.to_datetime(df["date"], errors="coerce")
            df = df[parsed >= pd.Timestamp(since.date())].reset_index(drop=True)
        return df


class _StubErpConnector(DataConnector):
    """Base stub with TODO hooks for SaaS ERP/POS APIs."""

    env_prefix: str = ""

    def is_configured(self) -> bool:
        return bool(os.environ.get(f"{self.env_prefix}_API_KEY"))

    def fetch_facilities(self) -> list[WarehouseBase]:
        raise ConnectorError(
            f"{self.display_name} API connector is a stub. Implement fetch_facilities() using {self.env_prefix}_API_KEY."
        )

    def fetch_sales(self, since: datetime | None = None) -> pd.DataFrame:
        raise ConnectorError(
            f"{self.display_name} API connector is a stub. Implement fetch_sales() using {self.env_prefix}_API_KEY."
        )


class ShopifyConnector(DataConnector):
    """
    Shopify Admin REST API connector for store/fulfillment locations and orders.

    Environment variables:
      - SHOPIFY_SHOP_DOMAIN (e.g. my-store.myshopify.com)
      - SHOPIFY_ACCESS_TOKEN (Admin API access token)
      - SHOPIFY_API_VERSION (default: 2024-10)
      - SHOPIFY_COMPANY_ID (default: comp_abc)
      - SHOPIFY_DEFAULT_HUB_ID (optional parent_hub_id for store locations)
      - SHOPIFY_DEFAULT_WAREHOUSE_ID (fallback warehouse_id if order.location_id is null)
    """

    connector_type = "shopify"
    display_name = "Shopify Admin API (Locations & Orders)"

    def __init__(
        self,
        shop_domain: str | None = None,
        access_token: str | None = None,
        api_version: str | None = None,
    ):
        raw_domain = (shop_domain or os.environ.get("SHOPIFY_SHOP_DOMAIN") or "").strip()
        raw_domain = re.sub(r"^https?://", "", raw_domain).rstrip("/")
        self.shop_domain = raw_domain
        self.access_token = (
            access_token
            or os.environ.get("SHOPIFY_ACCESS_TOKEN")
            or os.environ.get("SHOPIFY_API_KEY")
            or ""
        ).strip()
        self.api_version = (api_version or os.environ.get("SHOPIFY_API_VERSION") or "2024-10").strip()
        self.company_id = (os.environ.get("SHOPIFY_COMPANY_ID") or "comp_abc").strip()
        raw_hub = (os.environ.get("SHOPIFY_DEFAULT_HUB_ID") or "").strip()
        self.default_hub_id = raw_hub or None
        self.default_warehouse_id = (
            os.environ.get("SHOPIFY_DEFAULT_WAREHOUSE_ID") or "wh_nagpur"
        ).strip()

    def is_configured(self) -> bool:
        return bool(self.shop_domain and self.access_token)

    def _headers(self) -> dict[str, str]:
        if not self.is_configured():
            raise ConnectorError(
                "ShopifyConnector is not configured. Set SHOPIFY_SHOP_DOMAIN and SHOPIFY_ACCESS_TOKEN."
            )
        return {
            "X-Shopify-Access-Token": self.access_token,
            "Accept": "application/json",
        }

    def _get_json(self, url: str, params: dict[str, Any] | None = None) -> tuple[dict[str, Any], str | None]:
        try:
            resp = requests.get(url, headers=self._headers(), params=params, timeout=30)
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise ConnectorError(f"Shopify API request failed: {exc}") from exc

        next_url: str | None = None
        link_header = resp.headers.get("Link") or resp.headers.get("link") or ""
        if link_header:
            for part in link_header.split(","):
                if 'rel="next"' in part:
                    match = re.search(r"<([^>]+)>", part)
                    if match:
                        next_url = match.group(1)
                    break
        return resp.json(), next_url

    def fetch_facilities(self) -> list[WarehouseBase]:
        url = f"https://{self.shop_domain}/admin/api/{self.api_version}/locations.json"
        payload, _ = self._get_json(url)
        locations = payload.get("locations") or []

        facilities: list[WarehouseBase] = []
        for loc in locations:
            loc_id = loc.get("id")
            if loc_id is None:
                continue
            name = str(loc.get("name") or f"Shopify Location {loc_id}").strip()
            is_wh = any(tok in name.lower() for tok in ("warehouse", "fulfillment", "dc", "hub"))
            facility_type = "warehouse" if is_wh else "store"
            facilities.append(
                WarehouseBase(
                    id=f"shopify_loc_{loc_id}",
                    company_id=self.company_id,
                    name=name,
                    facility_type=facility_type,
                    parent_hub_id=self.default_hub_id if facility_type == "store" else None,
                    city=str(loc.get("city") or "Unknown"),
                    state=str(loc.get("province") or loc.get("province_code") or "Unknown"),
                    country=str(loc.get("country_name") or loc.get("country_code") or "Unknown"),
                    latitude=None,
                    longitude=None,
                    capacity_sqft=20000 if facility_type == "store" else 60000,
                    current_utilization_pct=50.0,
                    manager="Shopify Location Manager",
                    status="operational" if loc.get("active", True) else "inactive",
                    needs_review=False,
                )
            )
        return facilities

    def fetch_sales(self, since: datetime | None = None) -> pd.DataFrame:
        url: str | None = f"https://{self.shop_domain}/admin/api/{self.api_version}/orders.json"
        params: dict[str, Any] | None = {
            "status": "any",
            "limit": 250,
            "fields": "id,created_at,location_id,discount_codes,line_items",
        }
        if since is not None:
            params["created_at_min"] = since.isoformat()

        aggregated: dict[tuple[str, str, str], dict[str, Any]] = {}
        while url:
            payload, next_url = self._get_json(url, params=params)
            params = None  # Subsequent cursor URLs already carry query parameters
            orders = payload.get("orders") or []
            for order in orders:
                if order.get("cancelled_at"):
                    continue
                created_raw = str(order.get("created_at") or "")
                if len(created_raw) < 10:
                    continue
                order_date = created_raw[:10]
                loc_id = order.get("location_id")
                wh_id = f"shopify_loc_{loc_id}" if loc_id is not None else self.default_warehouse_id
                has_order_promo = bool(order.get("discount_codes"))

                for item in order.get("line_items") or []:
                    qty = int(item.get("quantity") or 0)
                    if qty <= 0:
                        continue
                    pid = str(
                        item.get("sku")
                        or item.get("product_id")
                        or item.get("variant_id")
                        or ""
                    ).strip()
                    if not pid:
                        continue
                    title = str(item.get("title") or item.get("name") or pid).strip()
                    price = float(item.get("price") or 0.0)
                    total_discount = float(item.get("total_discount") or 0.0)
                    gross = max(0.0, price * qty)
                    net_rev = max(0.0, gross - total_discount)

                    key = (order_date, wh_id, pid)
                    bucket = aggregated.get(key)
                    if bucket is None:
                        aggregated[key] = {
                            "date": order_date,
                            "company_id": self.company_id,
                            "warehouse_id": wh_id,
                            "product_id": pid,
                            "product_name": title,
                            "units_sold": qty,
                            "gross": gross,
                            "discount_amt": total_discount,
                            "revenue": net_rev,
                            "unit_price": price,
                            "promotion": has_order_promo or total_discount > 0,
                        }
                    else:
                        bucket["units_sold"] += qty
                        bucket["gross"] += gross
                        bucket["discount_amt"] += total_discount
                        bucket["revenue"] += net_rev
                        bucket["promotion"] = bucket["promotion"] or has_order_promo or total_discount > 0
                        if bucket["units_sold"] > 0 and bucket["gross"] > 0:
                            bucket["unit_price"] = round(bucket["gross"] / bucket["units_sold"], 2)

            url = next_url

        if not aggregated:
            return pd.DataFrame(columns=["date", "product_id", "units_sold"])

        rows: list[dict[str, Any]] = []
        for b in aggregated.values():
            disc_ratio = min(1.0, b["discount_amt"] / b["gross"]) if b["gross"] > 0 else 0.0
            rows.append(
                {
                    "date": b["date"],
                    "company_id": b["company_id"],
                    "warehouse_id": b["warehouse_id"],
                    "product_id": b["product_id"],
                    "product_name": b["product_name"],
                    "units_sold": b["units_sold"],
                    "unit_price": round(b["unit_price"], 2),
                    "discount": round(disc_ratio, 4),
                    "promotion": bool(b["promotion"]),
                    "revenue": round(b["revenue"], 2),
                }
            )
        return pd.DataFrame(rows)


class SapConnector(_StubErpConnector):
    connector_type = "sap"
    display_name = "SAP S/4HANA OData (Plants & Material Docs)"
    env_prefix = "SAP"
    # TODO: Implement OData v4 sync for Plant/StorageLocation and SalesOrderItem entities


class NetSuiteConnector(_StubErpConnector):
    connector_type = "netsuite"
    display_name = "Oracle NetSuite SuiteTalk REST"
    env_prefix = "NETSUITE"
    # TODO: Implement SuiteQL sync for `location` and `transactionLine` tables


class SquareConnector(_StubErpConnector):
    connector_type = "square"
    display_name = "Square POS (Locations & Orders)"
    env_prefix = "SQUARE"
    # TODO: Implement Square Locations API (`/v2/locations`) and Orders Search (`/v2/orders/search`)


def list_connectors() -> list[ConnectorInfo]:
    connectors: list[tuple[DataConnector, str]] = [
        (CsvFolderConnector(), "Ingest facilities.csv and sales*.csv from CSV_CONNECTOR_DIR."),
        (SqlConnector(), "Pull facilities and daily_sales from CONNECTOR_SQL_DSN."),
        (ShopifyConnector(), "Sync Shopify Admin Locations & Orders via SHOPIFY_SHOP_DOMAIN and SHOPIFY_ACCESS_TOKEN."),
        (SapConnector(), "TODO hook for SAP S/4HANA OData Plants & Sales."),
        (NetSuiteConnector(), "TODO hook for NetSuite SuiteTalk Locations & Transactions."),
        (SquareConnector(), "TODO hook for Square POS Locations & Orders."),
    ]
    return [
        ConnectorInfo(
            connector_type=c.connector_type,
            name=c.display_name,
            configured=c.is_configured(),
            description=desc,
        )
        for c, desc in connectors
    ]


def build_connector(req: ConnectorSyncRequest) -> DataConnector:
    mapping: dict[str, Any] = {
        "csv_folder": lambda: CsvFolderConnector(folder_path=req.folder_path),
        "sql": lambda: SqlConnector(dsn=req.dsn),
        "shopify": ShopifyConnector,
        "sap": SapConnector,
        "netsuite": NetSuiteConnector,
        "square": SquareConnector,
    }
    factory = mapping.get(req.connector_type)
    if factory is None:
        raise ConnectorError(f"Unsupported connector_type '{req.connector_type}'.")
    return factory()


def run_connector_sync(
    req: ConnectorSyncRequest,
    svc: DataService | None = None,
) -> ConnectorSyncResponse:
    target_svc = svc or data_service
    connector = build_connector(req)

    since_dt: datetime | None = None
    if req.since:
        try:
            since_dt = datetime.fromisoformat(req.since)
        except ValueError as exc:
            raise ConnectorError(f"Invalid 'since' ISO date/timestamp: {req.since}") from exc

    facilities = connector.fetch_facilities()
    # Upsert hubs before stores so parent_hub_id FK validation succeeds regardless of row order
    hubs = [f for f in facilities if f.facility_type == "hub"]
    others = [f for f in facilities if f.facility_type != "hub"]
    facilities_upserted = 0
    for fac in [*hubs, *others]:
        target_svc.db.create_facility(fac, allow_upsert=True)
        facilities_upserted += 1
    if facilities_upserted:
        target_svc.refresh_cache()

    sales_df = connector.fetch_sales(since=since_dt)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if sales_df.empty:
        return ConnectorSyncResponse(
            success=True,
            connector_type=req.connector_type,
            facilities_upserted=facilities_upserted,
            sales_received=0,
            sales_inserted=0,
            sales_updated=0,
            sales_rejected=0,
            warnings=["Connector returned 0 sales rows."],
            short_history_combos=target_svc.get_short_history_combos(),
            synced_at=now_str,
        )

    ingest_res = target_svc.ingest_sales_dataframe(
        sales_df,
        name=f"Sync: {connector.display_name}",
        filename=f"{req.connector_type}_sync",
        company_id="comp_abc",
        warehouse_id="all",
        source_type=f"Connector ({req.connector_type})",
        mode=req.mode,
        auto_create_facilities=req.auto_create_facilities,
    )
    return ConnectorSyncResponse(
        success=True,
        connector_type=req.connector_type,
        facilities_upserted=facilities_upserted,
        sales_received=ingest_res.summary.rows_received,
        sales_inserted=ingest_res.summary.rows_inserted,
        sales_updated=ingest_res.summary.rows_updated,
        sales_rejected=ingest_res.summary.rows_rejected,
        warnings=ingest_res.summary.warnings,
        short_history_combos=ingest_res.summary.short_history_combos,
        synced_at=now_str,
    )
