"""Tests for persistent facilities, hub/store validation, routes/network, dataset upsert/dedupe, 60-day check, and connectors."""

from __future__ import annotations

import io
import os
import sys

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
