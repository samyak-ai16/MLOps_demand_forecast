"""Tests for persistent facilities, hub/store validation, routes/network, dataset upsert/dedupe, 60-day check, and connectors."""

from __future__ import annotations

import io
import os
import sys
from unittest.mock import MagicMock

import pandas as pd
import pytest
from fastapi.testclient import TestClient

# Ensure `backend` is on sys.path
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.main import app  # noqa: E402
from app.services.data_service import DataService, data_service  # noqa: E402


@pytest.fixture()
def isolated_client(tmp_path, monkeypatch):
    """Point `data_service` at a fresh temporary SQLite database per test."""
    db_file = tmp_path / "test_app.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    data_service.reconfigure(database_url=db_url, seed_if_empty=True)
    with TestClient(app) as client:
        yield client, db_url


def test_facility_crud_and_persistence(isolated_client):
    client, db_url = isolated_client

    # Create a hub
    res_hub = client.post(
        "/api/warehouses",
        json={
            "id": "hub_delhi_ncr",
            "company_id": "comp_abc",
            "name": "Delhi NCR Hub",
            "facility_type": "hub",
            "city": "Gurugram",
            "state": "Haryana",
            "latitude": 28.4595,
            "longitude": 77.0266,
            "capacity_sqft": 140000,
            "manager": "Aarav Mehta",
        },
    )
    assert res_hub.status_code == 200, res_hub.text
    assert res_hub.json()["facility_type"] == "hub"

    # Duplicate ID returns 409
    dup = client.post(
        "/api/warehouses",
        json={
            "id": "hub_delhi_ncr",
            "company_id": "comp_abc",
            "name": "Duplicate Hub",
            "facility_type": "hub",
            "city": "Gurugram",
            "state": "Haryana",
            "capacity_sqft": 100000,
            "manager": "Test",
        },
    )
    assert dup.status_code == 409

    # Create a child store under that hub
    res_store = client.post(
        "/api/warehouses",
        json={
            "id": "store_saket",
            "company_id": "comp_abc",
            "name": "Saket Flagship Store",
            "facility_type": "store",
            "parent_hub_id": "hub_delhi_ncr",
            "city": "New Delhi",
            "state": "Delhi",
            "capacity_sqft": 12000,
            "manager": "Riya Kapoor",
        },
    )
    assert res_store.status_code == 200, res_store.text
    assert res_store.json()["parent_hub_id"] == "hub_delhi_ncr"

    # Filter by facility_type and parent_hub_id
    stores = client.get("/api/warehouses?facility_type=store&parent_hub_id=hub_delhi_ncr")
    assert stores.status_code == 200
    assert [s["id"] for s in stores.json()] == ["store_saket"]

    # Update store
    upd = client.put("/api/warehouses/store_saket", json={"capacity_sqft": 15000})
    assert upd.status_code == 200
    assert upd.json()["capacity_sqft"] == 15000

    # Verify persistence across a fresh DataService instance (simulating backend restart)
    restarted = DataService(database_url=db_url)
    assert "hub_delhi_ncr" in restarted.warehouses
    assert "store_saket" in restarted.warehouses
    assert restarted.warehouses["store_saket"].capacity_sqft == 15000

    # Deleting hub with child store is blocked unless force=true
    blocked_del = client.delete("/api/warehouses/hub_delhi_ncr")
    assert blocked_del.status_code == 409

    # Delete store then hub cleanly
    assert client.delete("/api/warehouses/store_saket").status_code == 200
    assert client.delete("/api/warehouses/hub_delhi_ncr").status_code == 200


def test_hub_store_parent_validation_rules(isolated_client):
    client, _ = isolated_client

    # Hubs cannot have a parent_hub_id
    res = client.post(
        "/api/warehouses",
        json={
            "id": "hub_bad",
            "company_id": "comp_abc",
            "name": "Bad Hub",
            "facility_type": "hub",
            "parent_hub_id": "wh_nagpur",
            "city": "Thane",
            "state": "Maharashtra",
            "capacity_sqft": 50000,
            "manager": "Test",
        },
    )
    assert res.status_code == 422

    # parent_hub_id must exist
    res_missing = client.post(
        "/api/warehouses",
        json={
            "id": "store_bad_parent",
            "company_id": "comp_abc",
            "name": "Bad Parent Store",
            "facility_type": "store",
            "parent_hub_id": "does_not_exist",
            "city": "Thane",
            "state": "Maharashtra",
            "capacity_sqft": 10000,
            "manager": "Test",
        },
    )
    assert res_missing.status_code == 422

    # parent_hub_id must be a hub, not a store or warehouse
    res_non_hub = client.post(
        "/api/warehouses",
        json={
            "id": "store_under_wh",
            "company_id": "comp_abc",
            "name": "Store Under Warehouse",
            "facility_type": "store",
            "parent_hub_id": "wh_mumbai",  # seeded as facility_type='warehouse'
            "city": "Mumbai",
            "state": "Maharashtra",
            "capacity_sqft": 10000,
            "manager": "Test",
        },
    )
    assert res_non_hub.status_code == 422


def test_routes_cycle_rejection_and_network_output(isolated_client):
    client, _ = isolated_client

    # Self-route rejected
    self_rt = client.post(
        "/api/routes",
        json={"source_id": "wh_nagpur", "target_id": "wh_nagpur", "lead_time_days": 1},
    )
    assert self_rt.status_code == 422

    # Seeded network already has wh_nagpur -> wh_pune -> store_pune_koregaon
    # Adding store_pune_koregaon -> wh_nagpur would create a cycle
    cycle_rt = client.post(
        "/api/routes",
        json={
            "route_id": "rt_cycle",
            "source_id": "store_pune_koregaon",
            "target_id": "wh_nagpur",
            "lead_time_days": 2,
        },
    )
    assert cycle_rt.status_code == 422

    # Valid route succeeds and appears in /api/network
    ok_rt = client.post(
        "/api/routes",
        json={
            "route_id": "rt_pune_nashik",
            "source_id": "wh_pune",
            "target_id": "wh_nashik",
            "lead_time_days": 2,
            "status": "active",
        },
    )
    assert ok_rt.status_code == 200

    net = client.get("/api/network?company_id=comp_abc")
    assert net.status_code == 200
    payload = net.json()
    node_ids = {n["id"] for n in payload["nodes"]}
    conn_ids = {c["route_id"] for c in payload["connections"]}
    assert "wh_nagpur" in node_ids
    assert "store_pune_koregaon" in node_ids
    assert "rt_pune_nashik" in conn_ids
    # Ensure no invented supplier/channel nodes
    assert all(n["facility_type"] in {"hub", "store", "warehouse"} for n in payload["nodes"])


def test_upload_upsert_dedupe_and_60_day_history_check(isolated_client):
    client, _ = isolated_client

    csv_body = (
        "date,warehouse_id,product_id,units_sold\n"
        "2026-12-01,wh_unknown_test,prod_test_sku,25\n"
        "2026-12-02,wh_unknown_test,prod_test_sku,30\n"
        "2026-12-02,wh_unknown_test,prod_test_sku,35\n"  # duplicate key in batch (keeps last)
        "bad-date,wh_unknown_test,prod_test_sku,10\n"     # rejected row
    ).encode("utf-8")

    # First upload (auto_create_facilities=true)
    up1 = client.post(
        "/api/datasets/upload?mode=append&auto_create_facilities=true",
        files={"file": ("sample.csv", io.BytesIO(csv_body), "text/csv")},
        data={"company_id": "comp_abc", "warehouse_id": "all", "name": "Test Upload"},
    )
    assert up1.status_code == 200, up1.text
    s1 = up1.json()["summary"]
    assert s1["rows_received"] == 4
    assert s1["rows_inserted"] == 2
    assert s1["rows_updated"] == 0
    assert s1["rows_rejected"] == 1
    assert "wh_unknown_test" in s1["auto_created_facilities"]
    assert any(
        c["warehouse_id"] == "wh_unknown_test"
        and c["product_id"] == "prod_test_sku"
        and c["observations"] == 2
        for c in s1["short_history_combos"]
    )

    # Confirm auto-created facility is flagged needs_review=True
    wh_list = client.get("/api/warehouses").json()
    auto_wh = next(w for w in wh_list if w["id"] == "wh_unknown_test")
    assert auto_wh["needs_review"] is True

    # Re-upload the same valid dates -> upsert should report 0 inserted, 2 updated
    csv_reupload = (
        "date,warehouse_id,product_id,units_sold\n"
        "2026-12-01,wh_unknown_test,prod_test_sku,28\n"
        "2026-12-02,wh_unknown_test,prod_test_sku,40\n"
    ).encode("utf-8")
    up2 = client.post(
        "/api/datasets/upload?mode=append&auto_create_facilities=false",
        files={"file": ("sample2.csv", io.BytesIO(csv_reupload), "text/csv")},
        data={"company_id": "comp_abc", "warehouse_id": "all", "name": "Test Reupload"},
    )
    assert up2.status_code == 200, up2.text
    s2 = up2.json()["summary"]
    assert s2["rows_inserted"] == 0
    assert s2["rows_updated"] == 2

    # Unknown warehouse with auto_create_facilities=false produces warning without creating facility
    csv_unknown = (
        "date,warehouse_id,product_id,units_sold\n"
        "2026-12-03,wh_not_registered,prod_test_sku,12\n"
    ).encode("utf-8")
    up3 = client.post(
        "/api/datasets/upload?mode=append&auto_create_facilities=false",
        files={"file": ("unknown.csv", io.BytesIO(csv_unknown), "text/csv")},
        data={"company_id": "comp_abc", "warehouse_id": "all", "name": "Unknown WH"},
    )
    assert up3.status_code == 200, up3.text
    s3 = up3.json()["summary"]
    assert "wh_not_registered" in s3["unknown_warehouses"]
    assert "wh_not_registered" not in data_service.warehouses

    # Dataset preview returns real persisted rows
    ds_id = up2.json()["dataset"]["id"]
    prev = client.get(f"/api/datasets/{ds_id}/preview?search=prod_test_sku")
    assert prev.status_code == 200
    assert prev.json()["total_rows"] >= 2


def test_csv_folder_connector_sync(isolated_client, tmp_path):
    client, _ = isolated_client
    drop_dir = tmp_path / "drop"
    drop_dir.mkdir()

    pd.DataFrame(
        [
            {
                "id": "hub_south",
                "company_id": "comp_abc",
                "name": "Bengaluru South Hub",
                "facility_type": "hub",
                "parent_hub_id": "",
                "city": "Bengaluru",
                "state": "Karnataka",
                "capacity_sqft": 130000,
                "manager": "Kiran Rao",
            },
            {
                "id": "store_indiranagar",
                "company_id": "comp_abc",
                "name": "Indiranagar Store",
                "facility_type": "store",
                "parent_hub_id": "hub_south",
                "city": "Bengaluru",
                "state": "Karnataka",
                "capacity_sqft": 14000,
                "manager": "Divya Nair",
            },
        ]
    ).to_csv(drop_dir / "facilities.csv", index=False)

    pd.DataFrame(
        [
            {"date": "2026-12-01", "warehouse_id": "store_indiranagar", "product_id": "prod_organic_tea", "units_sold": 45},
            {"date": "2026-12-02", "warehouse_id": "store_indiranagar", "product_id": "prod_organic_tea", "units_sold": 52},
        ]
    ).to_csv(drop_dir / "sales_dec.csv", index=False)

    res = client.post(
        "/api/connectors/sync",
        json={"connector_type": "csv_folder", "folder_path": str(drop_dir)},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["facilities_upserted"] == 2
    assert body["sales_inserted"] == 2
    assert "store_indiranagar" in data_service.warehouses


def test_upload_replace_mode_and_force_delete_blocking(isolated_client):
    client, _ = isolated_client

    # Create a hub and child store
    assert client.post(
        "/api/warehouses",
        json={
            "id": "hub_west_test",
            "company_id": "comp_abc",
            "name": "West Hub Test",
            "facility_type": "hub",
            "city": "Surat",
            "state": "Gujarat",
            "capacity_sqft": 90000,
            "manager": "Nitin Shah",
        },
    ).status_code == 200

    assert client.post(
        "/api/warehouses",
        json={
            "id": "store_surat_1",
            "company_id": "comp_abc",
            "name": "Surat Store 1",
            "facility_type": "store",
            "parent_hub_id": "hub_west_test",
            "city": "Surat",
            "state": "Gujarat",
            "capacity_sqft": 10000,
            "manager": "Kajal Patel",
        },
    ).status_code == 200

    # Upload 2 rows for store_surat_1
    csv1 = (
        "date,product_id,units_sold\n"
        "2026-12-01,prod_replace_sku,10\n"
        "2026-12-02,prod_replace_sku,15\n"
    ).encode("utf-8")
    up1 = client.post(
        "/api/datasets/upload?mode=append&auto_create_facilities=false",
        files={"file": ("r1.csv", io.BytesIO(csv1), "text/csv")},
        data={"company_id": "comp_abc", "warehouse_id": "store_surat_1", "name": "Replace Seed"},
    )
    assert up1.status_code == 200
    assert up1.json()["summary"]["rows_inserted"] == 2
    assert any("60 daily observations" in w for w in up1.json()["summary"]["warnings"])

    # Re-upload in mode=replace for store_surat_1 with only 1 row -> replaces previous 2 rows for that store
    csv2 = (
        "date,product_id,units_sold\n"
        "2026-12-05,prod_replace_sku,99\n"
    ).encode("utf-8")
    up2 = client.post(
        "/api/datasets/upload?mode=replace&auto_create_facilities=false",
        files={"file": ("r2.csv", io.BytesIO(csv2), "text/csv")},
        data={"company_id": "comp_abc", "warehouse_id": "store_surat_1", "name": "Replace Overwrite"},
    )
    assert up2.status_code == 200
    assert up2.json()["summary"]["mode"] == "replace"
    assert up2.json()["summary"]["rows_inserted"] == 1

    store_sales = data_service.sales_df[data_service.sales_df["warehouse_id"] == "store_surat_1"]
    assert len(store_sales) == 1
    assert int(store_sales.iloc[0]["units_sold"]) == 99

    # Deleting store with sales is blocked without force=true
    del_blocked = client.delete("/api/warehouses/store_surat_1")
    assert del_blocked.status_code == 409

    # Deleting hub with child store is blocked without force=true
    del_hub_blocked = client.delete("/api/warehouses/hub_west_test")
    assert del_hub_blocked.status_code == 409

    # Force deleting hub unlinks child store, then force deleting store removes its sales too
    del_hub_force = client.delete("/api/warehouses/hub_west_test?force=true")
    assert del_hub_force.status_code == 200
    assert del_hub_force.json()["unlinked_children"] == 1

    del_store_force = client.delete("/api/warehouses/store_surat_1?force=true")
    assert del_store_force.status_code == 200
    assert del_store_force.json()["deleted_sales"] == 1
    assert "store_surat_1" not in data_service.warehouses


def test_network_output_shape_and_analytics_endpoints(isolated_client):
    client, _ = isolated_client

    net_res = client.get("/api/network?company_id=comp_abc")
    assert net_res.status_code == 200
    net = net_res.json()
    assert set(net.keys()) == {"nodes", "connections"}
    assert len(net["nodes"]) >= 7
    assert len(net["connections"]) >= 6

    sample_node = net["nodes"][0]
    for field in (
        "id",
        "name",
        "facility_type",
        "parent_hub_id",
        "city",
        "state",
        "latitude",
        "longitude",
        "capacity_sqft",
        "utilization_pct",
        "throughput",
        "status",
        "lead_time_days",
        "inventory_units",
        "needs_review",
    ):
        assert field in sample_node

    sample_conn = net["connections"][0]
    assert set(sample_conn.keys()) == {"route_id", "source_id", "target_id", "lead_time_days", "status"}

    # Products filter by facility_type
    hub_prods = client.get("/api/products?facility_type=hub")
    assert hub_prods.status_code == 200
    assert len(hub_prods.json()) > 0

    # Analytics, anomalies, and logs endpoints
    analytics = client.get("/api/analytics/sales?company_id=comp_abc&facility_type=hub")
    assert analytics.status_code == 200
    assert analytics.json()["total_units"] > 0
    assert len(analytics.json()["monthly_sales"]) > 0

    anomalies = client.get("/api/anomalies?company_id=comp_abc")
    assert anomalies.status_code == 200
    assert isinstance(anomalies.json(), list)

    logs = client.get("/api/logs")
    assert logs.status_code == 200
    assert isinstance(logs.json(), list)


def test_shopify_connector_mocked_http_and_sync(isolated_client, monkeypatch):
    client, _ = isolated_client

    monkeypatch.setenv("SHOPIFY_SHOP_DOMAIN", "demo-retail.myshopify.com")
    monkeypatch.setenv("SHOPIFY_ACCESS_TOKEN", "shpat_test_token")
    monkeypatch.setenv("SHOPIFY_DEFAULT_HUB_ID", "wh_nagpur")

    def fake_get(url, headers=None, params=None, timeout=30):
        assert headers["X-Shopify-Access-Token"] == "shpat_test_token"
        resp = MagicMock()
        resp.raise_for_status.return_value = None

        if url.endswith("/locations.json"):
            resp.headers = {}
            resp.json.return_value = {
                "locations": [
                    {
                        "id": 9001,
                        "name": "Bandra Flagship Store",
                        "city": "Mumbai",
                        "province": "Maharashtra",
                        "country_name": "India",
                        "active": True,
                    },
                    {
                        "id": 9002,
                        "name": "Bhiwandi Fulfillment Warehouse",
                        "city": "Bhiwandi",
                        "province": "Maharashtra",
                        "country_name": "India",
                        "active": True,
                    },
                ]
            }
            return resp

        if "page_info=cursor2" in url:
            resp.headers = {}
            resp.json.return_value = {
                "orders": [
                    {
                        "id": 503,
                        "created_at": "2026-12-10T14:20:00+05:30",
                        "location_id": 9002,
                        "discount_codes": [],
                        "line_items": [
                            {"sku": "SKU-EL-1001", "title": "UltraBook Pro", "quantity": 2, "price": "64999.00", "total_discount": "0.00"}
                        ],
                    }
                ]
            }
            return resp

        # First orders page with Link rel="next"
        resp.headers = {
            "Link": '<https://demo-retail.myshopify.com/admin/api/2024-10/orders.json?page_info=cursor2>; rel="next"'
        }
        resp.json.return_value = {
            "orders": [
                {
                    "id": 501,
                    "created_at": "2026-12-10T10:00:00+05:30",
                    "location_id": 9001,
                    "discount_codes": [{"code": "FEST10"}],
                    "line_items": [
                        {"sku": "SKU-FM-2001", "title": "Assam Gold Tea", "quantity": 3, "price": "450.00", "total_discount": "135.00"}
                    ],
                },
                {
                    "id": 502,
                    "created_at": "2026-12-10T11:30:00+05:30",
                    "cancelled_at": "2026-12-10T12:00:00+05:30",
                    "location_id": 9001,
                    "line_items": [
                        {"sku": "SKU-FM-2001", "title": "Assam Gold Tea", "quantity": 99, "price": "450.00", "total_discount": "0.00"}
                    ],
                },
            ]
        }
        return resp

    monkeypatch.setattr("app.services.connectors.requests.get", fake_get)

    res = client.post(
        "/api/connectors/sync",
        json={"connector_type": "shopify", "since": "2026-12-01"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["facilities_upserted"] == 2
    assert body["sales_received"] == 2
    assert body["sales_inserted"] == 2

    # Check store vs warehouse classification and parent_hub_id mapping
    store_fac = data_service.warehouses["shopify_loc_9001"]
    wh_fac = data_service.warehouses["shopify_loc_9002"]
    assert store_fac.facility_type == "store"
    assert store_fac.parent_hub_id == "wh_nagpur"
    assert wh_fac.facility_type == "warehouse"
    assert wh_fac.parent_hub_id is None

    # Cancelled order (99 units) must be excluded
    synced_sales = data_service.sales_df[data_service.sales_df["warehouse_id"] == "shopify_loc_9001"]
    assert len(synced_sales) == 1
    assert int(synced_sales.iloc[0]["units_sold"]) == 3
    assert bool(synced_sales.iloc[0]["promotion"]) is True
