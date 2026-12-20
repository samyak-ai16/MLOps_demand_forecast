CREATE TABLE IF NOT EXISTS companies (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    industry TEXT NOT NULL DEFAULT 'Retail & Distribution',
    currency TEXT NOT NULL DEFAULT 'INR',
    status TEXT NOT NULL DEFAULT 'active'
);

CREATE TABLE IF NOT EXISTS facilities (
    id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    name TEXT NOT NULL,
    facility_type TEXT NOT NULL DEFAULT 'warehouse' CHECK (facility_type IN ('hub', 'store', 'warehouse')),
    parent_hub_id TEXT,
    city TEXT NOT NULL,
    state TEXT NOT NULL,
    country TEXT NOT NULL DEFAULT 'India',
    latitude REAL,
    longitude REAL,
    capacity_sqft INTEGER NOT NULL DEFAULT 50000,
    current_utilization_pct REAL NOT NULL DEFAULT 45.0,
    manager TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'operational',
    needs_review INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE CASCADE,
    FOREIGN KEY (parent_hub_id) REFERENCES facilities (id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_facilities_company_type_parent
    ON facilities (company_id, facility_type, parent_hub_id);

CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    warehouse_id TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    brand TEXT NOT NULL,
    sku TEXT NOT NULL,
    description TEXT DEFAULT '',
    unit_price REAL NOT NULL,
    cost_price REAL NOT NULL,
    supplier TEXT NOT NULL,
    current_inventory INTEGER NOT NULL DEFAULT 0,
    minimum_stock INTEGER NOT NULL DEFAULT 20,
    maximum_stock INTEGER NOT NULL DEFAULT 500,
    lead_time_days INTEGER NOT NULL DEFAULT 5,
    demand_trend TEXT DEFAULT 'stable',
    predicted_demand_7d INTEGER DEFAULT 0,
    FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE CASCADE,
    FOREIGN KEY (warehouse_id) REFERENCES facilities (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_products_company_warehouse
    ON products (company_id, warehouse_id);

CREATE TABLE IF NOT EXISTS daily_sales (
    date TEXT NOT NULL,
    company_id TEXT NOT NULL,
    warehouse_id TEXT NOT NULL,
    product_id TEXT NOT NULL,
    product_name TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'Uncategorized',
    units_sold INTEGER NOT NULL,
    unit_price REAL NOT NULL DEFAULT 0.0,
    discount REAL NOT NULL DEFAULT 0.0,
    promotion INTEGER NOT NULL DEFAULT 0,
    inventory_level INTEGER NOT NULL DEFAULT 0,
    supplier_id TEXT NOT NULL DEFAULT '',
    lead_time INTEGER NOT NULL DEFAULT 5,
    holiday INTEGER NOT NULL DEFAULT 0,
    day_of_week INTEGER NOT NULL DEFAULT 0,
    revenue REAL NOT NULL DEFAULT 0.0,
    PRIMARY KEY (date, company_id, warehouse_id, product_id)
);

CREATE INDEX IF NOT EXISTS idx_daily_sales_lookup
    ON daily_sales (company_id, warehouse_id, product_id, date);

CREATE TABLE IF NOT EXISTS supply_routes (
    route_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    lead_time_days INTEGER NOT NULL DEFAULT 2,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive', 'delayed')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (source_id) REFERENCES facilities (id) ON DELETE CASCADE,
    FOREIGN KEY (target_id) REFERENCES facilities (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_supply_routes_endpoints
    ON supply_routes (source_id, target_id);

CREATE TABLE IF NOT EXISTS datasets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    filename TEXT NOT NULL,
    company_id TEXT NOT NULL,
    warehouse_id TEXT NOT NULL,
    source_type TEXT NOT NULL,
    rows_count INTEGER NOT NULL,
    columns_count INTEGER NOT NULL,
    quality_score REAL NOT NULL,
    status TEXT NOT NULL,
    uploaded_at TEXT NOT NULL,
    last_updated TEXT NOT NULL,
    validation_report_json TEXT
);
