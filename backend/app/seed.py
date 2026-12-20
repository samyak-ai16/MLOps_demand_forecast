"""Idempotent database seeder and CLI reset tool (`python -m app.seed --reset`)."""

from __future__ import annotations

import argparse
import logging
import os
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from .db import AppDatabase
from .models.schemas import (
    CompanyBase,
    DatasetItem,
    ProductBase,
    SupplyRouteBase,
    WarehouseBase,
)
from .services.data_validation import validate_sales_dataframe
from .services.holidays import is_indian_holiday

logger = logging.getLogger("demandflow.seed")

APP_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def seed_database(db: AppDatabase, reset: bool = False) -> bool:
    """
    Seed demo company, hubs, regional warehouses, stores, supply routes, products,
    and 730 days of historical sales. Returns True if seeding ran, False if skipped.
    """
    if reset:
        logger.info("Resetting database before seeding demo data.")
        db.reset_all_data()
    elif not db.is_empty():
        logger.info("Database already populated; skipping demo seed.")
        return False

    company = CompanyBase(
        id="comp_abc",
        name="ABC Retail Distribution",
        industry="Omnichannel Retail & FMCG Supply Chain",
        currency="INR",
        status="active",
    )
    db.create_company(company, allow_upsert=True)

    facilities = [
        WarehouseBase(
            id="wh_nagpur",
            company_id=company.id,
            name="Nagpur Central Logistics Hub",
            facility_type="hub",
            parent_hub_id=None,
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=21.1458,
            longitude=79.0882,
            capacity_sqft=150000,
            current_utilization_pct=78.4,
            manager="Rajesh Deshmukh",
            status="operational",
        ),
        WarehouseBase(
            id="wh_pune",
            company_id=company.id,
            name="Pune High-Tech Distribution Hub",
            facility_type="hub",
            parent_hub_id=None,
            city="Pune",
            state="Maharashtra",
            country="India",
            latitude=18.5204,
            longitude=73.8567,
            capacity_sqft=120000,
            current_utilization_pct=84.2,
            manager="Pooja Kulkarni",
            status="operational",
        ),
        WarehouseBase(
            id="wh_mumbai",
            company_id=company.id,
            name="Mumbai Harbor Fulfillment Port",
            facility_type="warehouse",
            parent_hub_id=None,
            city="Mumbai",
            state="Maharashtra",
            country="India",
            latitude=19.0760,
            longitude=72.8777,
            capacity_sqft=200000,
            current_utilization_pct=91.0,
            manager="Amitabh Verma",
            status="operational",
        ),
        WarehouseBase(
            id="wh_nashik",
            company_id=company.id,
            name="Nashik Agro & Retail Facility",
            facility_type="warehouse",
            parent_hub_id=None,
            city="Nashik",
            state="Maharashtra",
            country="India",
            latitude=19.9975,
            longitude=73.7898,
            capacity_sqft=85000,
            current_utilization_pct=64.5,
            manager="Sunil Shinde",
            status="operational",
        ),
        WarehouseBase(
            id="store_nagpur_sitabuldi",
            company_id=company.id,
            name="Nagpur Sitabuldi Flagship Store",
            facility_type="store",
            parent_hub_id="wh_nagpur",
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=21.1433,
            longitude=79.0806,
            capacity_sqft=18000,
            current_utilization_pct=71.5,
            manager="Neha Joshi",
            status="operational",
        ),
        WarehouseBase(
            id="store_pune_koregaon",
            company_id=company.id,
            name="Pune Koregaon Park Store",
            facility_type="store",
            parent_hub_id="wh_pune",
            city="Pune",
            state="Maharashtra",
            country="India",
            latitude=18.5362,
            longitude=73.8939,
            capacity_sqft=22000,
            current_utilization_pct=76.0,
            manager="Vikram Patwardhan",
            status="operational",
        ),
        WarehouseBase(
            id="store_pune_hinjewadi",
            company_id=company.id,
            name="Pune Hinjewadi Express Store",
            facility_type="store",
            parent_hub_id="wh_pune",
            city="Pune",
            state="Maharashtra",
            country="India",
            latitude=18.5913,
            longitude=73.7389,
            capacity_sqft=15000,
            current_utilization_pct=68.2,
            manager="Sneha Gokhale",
            status="operational",
        ),
    ]
    for fac in facilities:
        db.create_facility(fac, allow_upsert=True)

    routes = [
        SupplyRouteBase(
            route_id="rt_nagpur_pune",
            source_id="wh_nagpur",
            target_id="wh_pune",
            lead_time_days=2,
            status="active",
        ),
        SupplyRouteBase(
            route_id="rt_nagpur_mumbai",
            source_id="wh_nagpur",
            target_id="wh_mumbai",
            lead_time_days=3,
            status="delayed",
        ),
        SupplyRouteBase(
            route_id="rt_nagpur_nashik",
            source_id="wh_nagpur",
            target_id="wh_nashik",
            lead_time_days=2,
            status="active",
        ),
        SupplyRouteBase(
            route_id="rt_nagpur_sitabuldi",
            source_id="wh_nagpur",
            target_id="store_nagpur_sitabuldi",
            lead_time_days=1,
            status="active",
        ),
        SupplyRouteBase(
            route_id="rt_pune_koregaon",
            source_id="wh_pune",
            target_id="store_pune_koregaon",
            lead_time_days=1,
            status="active",
        ),
        SupplyRouteBase(
            route_id="rt_pune_hinjewadi",
            source_id="wh_pune",
            target_id="store_pune_hinjewadi",
            lead_time_days=1,
            status="active",
        ),
    ]
    for rt in routes:
        db.create_route(rt, allow_upsert=True)

    product_templates = [
        ("prod_laptop_pro", "UltraBook Pro 15-inch Laptop", "Electronics", "NexTech", "SKU-EL-1001", 64999.0, 52000.0, "Foxconn India", 145, 30, 300, 7),
        ("prod_headphones_nc", "Acoustic ANC Wireless Headphones", "Electronics", "SoundWave", "SKU-EL-1002", 4999.0, 3100.0, "Shenzhen Audio Ltd", 380, 50, 800, 5),
        ("prod_smartwatch", "FitPulse Health Smartwatch V3", "Electronics", "PulseGear", "SKU-EL-1003", 2999.0, 1800.0, "NexTech Corp", 420, 60, 1000, 4),
        ("prod_usb_dock", "10-in-1 USB-C Thunderbolt Hub", "Electronics", "PowerLink", "SKU-EL-1004", 3499.0, 2100.0, "Shenzhen Tech", 210, 40, 500, 5),
        ("prod_organic_tea", "Assam Gold CTC Tea 1kg", "FMCG", "EstateLeaf", "SKU-FM-2001", 450.0, 310.0, "Assam Tea Planters", 850, 150, 2000, 3),
        ("prod_olive_oil", "Extra Virgin Olive Oil 1L", "FMCG", "Mediterranea", "SKU-FM-2002", 899.0, 620.0, "Global Imports", 310, 80, 700, 6),
        ("prod_almonds", "California Jumbo Almonds 500g", "FMCG", "NutriHarvest", "SKU-FM-2003", 550.0, 380.0, "AgroCorp Direct", 620, 100, 1500, 4),
        ("prod_running_shoes", "AirStride Velocity Running Shoes", "Apparel", "StrideFit", "SKU-AP-3001", 3299.0, 1950.0, "Metro Footwear Ltd", 190, 45, 450, 8),
        ("prod_cotton_tee", "Supima Cotton Crewneck Tee Pack", "Apparel", "UrbanBasics", "SKU-AP-3002", 1199.0, 650.0, "Tirupur Textiles", 740, 120, 1800, 4),
        ("prod_denim_jacket", "Classic Vintage Denim Jacket", "Apparel", "UrbanBasics", "SKU-AP-3003", 2799.0, 1600.0, "Tirupur Textiles", 130, 25, 300, 7),
        ("prod_air_fryer", "Digital Rapid-Air Fryer 4.5L", "Home & Kitchen", "CookMaster", "SKU-HK-4001", 5499.0, 3600.0, "Bajaj Appliances Ltd", 95, 35, 250, 9),
        ("prod_water_purifier", "RO+UV Mineral Water Purifier", "Home & Kitchen", "PureAqua", "SKU-HK-4002", 12499.0, 8900.0, "AquaTech Industries", 65, 20, 150, 10),
        ("prod_cast_iron", "Pre-seasoned Cast Iron Skillet 28cm", "Home & Kitchen", "CookMaster", "SKU-HK-4003", 1499.0, 920.0, "Coimbatore Castings", 280, 50, 600, 5),
        ("prod_storage_tote", "Heavy-Duty Stackable Crates 60L", "Industrial", "DuraPack", "SKU-IN-5001", 850.0, 480.0, "Supreme Plastics Ltd", 490, 100, 1200, 4),
        ("prod_thermal_labels", "Barcode Shipping Labels 4x6 1000ct", "Industrial", "PrintPro", "SKU-IN-5002", 699.0, 410.0, "Papercraft India", 820, 150, 2500, 3),
    ]

    rng = np.random.default_rng(42)
    wh_keys = [f.id for f in facilities]
    products: list[ProductBase] = []
    for p_idx, p in enumerate(product_templates):
        pid, pname, pcat, pbrand, psku, pprice, pcost, psupp, pstock, pmin, pmax, plead = p
        assigned_wh = wh_keys[p_idx % len(wh_keys)]
        prod = ProductBase(
            id=pid,
            company_id=company.id,
            warehouse_id=assigned_wh,
            name=pname,
            category=pcat,
            brand=pbrand,
            sku=psku,
            description=f"High-quality commercial grade {pname} supplied through {assigned_wh}.",
            unit_price=pprice,
            cost_price=pcost,
            supplier=psupp,
            current_inventory=pstock,
            minimum_stock=pmin,
            maximum_stock=pmax,
            lead_time_days=plead,
            demand_trend="up" if p_idx % 2 == 0 else "stable",
            predicted_demand_7d=int(pstock * 0.35 + int(rng.integers(10, 40))),
        )
        db.create_product(prod, allow_upsert=True)
        products.append(prod)

    # Generate 730 days of realistic daily sales across facilities
    end_date = datetime(2026, 11, 24)
    start_date = end_date - timedelta(days=730)
    date_range = pd.date_range(start=start_date, end=end_date, freq="D")

    records: list[dict] = []
    for prod in products:
        base_demand = float(rng.uniform(15, 60))
        wh_id = prod.warehouse_id
        for d in date_range:
            dow = d.weekday()
            dow_factor = 1.35 if dow in (4, 5, 6) else 0.95
            month = d.month
            month_factor = 1.0
            if month in (10, 11):
                month_factor = 1.45
            elif month in (12, 1):
                month_factor = 1.25
            elif month in (6, 7):
                month_factor = 1.15

            is_promo = bool(rng.random() < 0.08)
            promo_boost = 1.6 if is_promo else 1.0
            is_holiday = bool(is_indian_holiday(d))
            holiday_boost = 1.4 if is_holiday else 1.0

            noise = float(rng.normal(0, base_demand * 0.15))
            demand = (base_demand * dow_factor * month_factor * promo_boost * holiday_boost) + noise
            units_sold = max(0, int(round(demand)))
            inv_level = max(prod.minimum_stock, prod.current_inventory + int(rng.integers(-15, 20)))

            records.append(
                {
                    "date": d.strftime("%Y-%m-%d"),
                    "company_id": company.id,
                    "warehouse_id": wh_id,
                    "product_id": prod.id,
                    "product_name": prod.name,
                    "category": prod.category,
                    "units_sold": units_sold,
                    "unit_price": prod.unit_price,
                    "discount": 0.15 if is_promo else 0.0,
                    "promotion": is_promo,
                    "inventory_level": inv_level,
                    "supplier_id": prod.supplier,
                    "lead_time": prod.lead_time_days,
                    "holiday": is_holiday,
                    "day_of_week": dow,
                    "revenue": round(units_sold * prod.unit_price * (0.85 if is_promo else 1.0), 2),
                }
            )

    db.upsert_sales_records(records, mode="replace")

    sales_df = pd.DataFrame(records)
    try:
        os.makedirs(APP_DATA_DIR, exist_ok=True)
        sales_df.to_csv(os.path.join(APP_DATA_DIR, "abc_historical_daily_sales.csv"), index=False)
    except OSError as exc:
        logger.warning("Skipping CSV snapshot write (%s); SQLite seed succeeded.", exc)

    validation_report = validate_sales_dataframe(sales_df)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.save_dataset(
        DatasetItem(
            id="ds_abc_2024_2026",
            name="ABC Retail Synthetic Demand 2024-2026",
            filename="abc_historical_daily_sales.csv",
            company_id=company.id,
            warehouse_id="all",
            source_type="Seeded SQLite dataset",
            rows_count=validation_report.total_rows,
            columns_count=validation_report.total_columns,
            quality_score=validation_report.quality_score,
            status="ready" if validation_report.invalid_rows == 0 else "warning",
            uploaded_at="2026-01-15 09:30:00",
            last_updated=now_str,
            validation_report=validation_report,
        )
    )
    logger.info("Seeded %d facilities, %d routes, %d products, %d sales rows.", len(facilities), len(routes), len(products), len(records))
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Seed or reset DemandFlow AI SQLite database.")
    parser.add_argument("--reset", action="store_true", help="Wipe existing tables and re-seed demo data.")
    args = parser.parse_args()

    db = AppDatabase()
    did_seed = seed_database(db, reset=args.reset)
    if did_seed:
        print("Database seeded successfully." if not args.reset else "Database reset and re-seeded successfully.")
    else:
        print("Database already contains data. Run with --reset to wipe and re-seed.")


if __name__ == "__main__":
    main()
