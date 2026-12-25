import io
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

import pandas as pd
from fastapi import Body, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from .db import ConflictError, NotFoundError, ValidationError
from .models.schemas import (
    AlertItem,
    AnomalyItem,
    CompanyBase,
    CompanyCreate,
    ConnectorInfo,
    ConnectorSyncRequest,
    ConnectorSyncResponse,
    DatasetItem,
    DatasetPreviewResponse,
    DatasetUploadResponse,
    ExperimentRun,
    ForecastRequest,
    ForecastResponse,
    InventoryRecommendation,
    MonitoringOverview,
    NetworkResponse,
    PipelineRun,
    PipelineRunRequest,
    ProductBase,
    ProductCreate,
    RegisteredModel,
    SalesAnalyticsResponse,
    SupplyRouteBase,
    SupplyRouteCreate,
    SupplyRouteUpdate,
    SystemLogItem,
    WarehouseBase,
    WarehouseCreate,
    WarehouseUpdate,
    WhatIfRequest,
)
from .services.connectors import ConnectorError, list_connectors, run_connector_sync
from .services.data_service import data_service
from .services.inventory_service import inventory_service
from .services.ml_engine import ml_engine
from .services.mlops_service import mlops_service

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("demandflow.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    mlops_service.start_scheduler()
    sync_interval_raw = os.environ.get("CONNECTOR_SYNC_INTERVAL_MIN", "0").strip()
    try:
        sync_interval = int(sync_interval_raw)
    except ValueError:
        sync_interval = 0

    if sync_interval > 0 and mlops_service.scheduler is not None:
        sync_type = os.environ.get("CONNECTOR_SYNC_TYPE", "csv_folder")
        mlops_service.scheduler.add_job(
            lambda: run_connector_sync(ConnectorSyncRequest(connector_type=sync_type)),  # type: ignore[arg-type]
            "interval",
            minutes=sync_interval,
            id="connector_periodic_sync",
            replace_existing=True,
        )
        logger.info("Scheduled connector sync (%s) every %d minutes.", sync_type, sync_interval)
    try:
        yield
    finally:
        mlops_service.stop_scheduler()


app = FastAPI(
    title="DemandFlow AI — Enterprise MLOps & Demand Forecasting Engine",
    description="REST API service for intelligent supply-chain demand forecasting, inventory optimization, and MLOps lifecycle management.",
    version="2.4.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def root():
    return {
        "service": "DemandFlow AI — Enterprise MLOps & Demand Forecasting Engine",
        "version": "2.4.0",
        "status": "running",
        "health": "/health",
        "docs": "/docs",
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "DemandFlow AI MLOps Service",
        "version": "2.4.0",
        "environment": os.environ.get("ENVIRONMENT", "production"),
        "timestamp": datetime.now().isoformat(),
        "total_products": len(data_service.products),
        "total_warehouses": len(data_service.warehouses),
        "total_routes": len(data_service.routes),
        "total_historical_records": len(data_service.sales_df),
    }


# ----------------- Companies -----------------
@app.get("/api/companies", response_model=list[CompanyBase])
def list_companies():
    return data_service.list_companies()


@app.post("/api/companies", response_model=CompanyBase)
def create_company(item: CompanyCreate):
    try:
        return data_service.create_company(item)
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# ----------------- Warehouses / Hubs / Stores -----------------
@app.get("/api/warehouses", response_model=list[WarehouseBase])
def list_warehouses(
    company_id: str | None = None,
    facility_type: str | None = None,
    parent_hub_id: str | None = None,
):
    return data_service.list_warehouses(
        company_id=company_id,
        facility_type=facility_type,
        parent_hub_id=parent_hub_id,
    )


@app.post("/api/warehouses", response_model=WarehouseBase)
def create_warehouse(item: WarehouseCreate):
    try:
        return data_service.create_warehouse(item)
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.put("/api/warehouses/{warehouse_id}", response_model=WarehouseBase)
def update_warehouse(warehouse_id: str, item: WarehouseUpdate):
    try:
        return data_service.update_warehouse(warehouse_id, item)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete("/api/warehouses/{warehouse_id}")
def delete_warehouse(warehouse_id: str, force: bool = Query(False)):
    try:
        details = data_service.delete_warehouse(warehouse_id, force=force)
        return {"success": True, "message": f"Facility {warehouse_id} deleted", **details}
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# ----------------- Supply Routes & Network -----------------
@app.get("/api/routes", response_model=list[SupplyRouteBase])
def list_routes():
    return data_service.list_routes()


@app.post("/api/routes", response_model=SupplyRouteBase)
def create_route(item: SupplyRouteCreate):
    try:
        return data_service.create_route(item)
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.put("/api/routes/{route_id}", response_model=SupplyRouteBase)
def update_route(route_id: str, item: SupplyRouteUpdate):
    try:
        return data_service.update_route(route_id, item)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete("/api/routes/{route_id}")
def delete_route(route_id: str):
    try:
        data_service.delete_route(route_id)
        return {"success": True, "message": f"Route {route_id} deleted"}
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/network", response_model=NetworkResponse)
def get_network(company_id: str | None = None):
    return data_service.get_network(company_id=company_id)


# ----------------- Products -----------------
@app.get("/api/products", response_model=list[ProductBase])
def list_products(
    warehouse_id: str | None = None,
    category: str | None = None,
    search: str | None = None,
    facility_type: str | None = None,
):
    return data_service.list_products(
        warehouse_id=warehouse_id,
        category=category,
        search=search,
        facility_type=facility_type,
    )


@app.post("/api/products", response_model=ProductBase)
def create_product(item: ProductCreate):
    try:
        return data_service.create_product(item)
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.put("/api/products/{product_id}", response_model=ProductBase)
def update_product(product_id: str, item: ProductCreate):
    try:
        return data_service.update_product(product_id, item)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete("/api/products/{product_id}")
def delete_product(product_id: str):
    try:
        data_service.delete_product(product_id)
        return {"success": True, "message": f"Product {product_id} deleted"}
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ----------------- Datasets & Ingestion -----------------
@app.get("/api/datasets", response_model=list[DatasetItem])
def list_datasets():
    return data_service.datasets


@app.get("/api/datasets/{dataset_id}/preview", response_model=DatasetPreviewResponse)
def preview_dataset(
    dataset_id: str,
    search: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    try:
        return data_service.get_dataset_preview(
            dataset_id=dataset_id,
            search=search,
            limit=limit,
            offset=offset,
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/datasets/upload", response_model=DatasetUploadResponse)
async def upload_dataset(
    file: UploadFile = File(...),
    company_id: str = Form("comp_abc"),
    warehouse_id: str = Form("all"),
    name: str = Form("Custom Demand Dataset"),
    mode: Literal["append", "replace"] = Query("append"),
    auto_create_facilities: bool = Query(True),
):
    filename = file.filename or "upload.csv"
    lower_name = filename.lower()
    try:
        content = await file.read()
        if lower_name.endswith(".csv"):
            df = pd.read_csv(io.BytesIO(content))
            source_type = "User CSV Upload"
        elif lower_name.endswith((".xls", ".xlsx")):
            df = pd.read_excel(io.BytesIO(content))
            source_type = "User Excel Upload"
        else:
            raise HTTPException(status_code=400, detail="Only CSV and Excel (.xlsx/.xls) files are supported")

        return data_service.ingest_sales_dataframe(
            df=df,
            name=name,
            filename=filename,
            company_id=company_id,
            warehouse_id=warehouse_id,
            source_type=source_type,
            mode=mode,
            auto_create_facilities=auto_create_facilities,
        )
    except HTTPException:
        raise
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Dataset upload failed")
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ----------------- External Connectors -----------------
@app.get("/api/connectors", response_model=list[ConnectorInfo])
def get_connectors():
    return list_connectors()


@app.post("/api/connectors/sync", response_model=ConnectorSyncResponse)
def sync_connector(req: ConnectorSyncRequest):
    try:
        return run_connector_sync(req)
    except ConnectorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# ----------------- Forecasting -----------------
@app.post("/api/forecast", response_model=ForecastResponse)
def generate_forecast(req: ForecastRequest):
    try:
        return ml_engine.generate_forecast(
            company_id=req.company_id or "comp_abc",
            warehouse_id=req.warehouse_id or "all",
            product_id=req.product_id,
            category=req.category,
            horizon_days=req.horizon_days,
            model_name=req.model_name or "production",
            level=req.level or "aggregate",
            promotion=req.promotion if req.promotion is not None else 0,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/forecast/{forecast_id}")
def get_forecast(forecast_id: str):
    return ml_engine.generate_forecast("comp_abc", "all", horizon_days=30)


# ----------------- Inventory Optimization -----------------
@app.get("/api/inventory/recommendations", response_model=list[InventoryRecommendation])
def get_inventory_recommendations(
    warehouse_id: str | None = None,
    category: str | None = None,
):
    return inventory_service.get_recommendations(warehouse_id=warehouse_id, category=category)


# ----------------- Models & MLflow Registry -----------------
@app.get("/api/models", response_model=list[RegisteredModel])
def list_models():
    return mlops_service.models


@app.post("/api/models/{model_id}/deploy", response_model=RegisteredModel)
def deploy_model(model_id: str):
    try:
        return mlops_service.deploy_model(model_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post("/api/models/{model_id}/rollback", response_model=RegisteredModel)
def rollback_model(model_id: str):
    try:
        return mlops_service.rollback_model(model_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post("/api/models/{model_id}/archive", response_model=RegisteredModel)
def archive_model(model_id: str):
    try:
        return mlops_service.archive_model(model_id)
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


# ----------------- Experiments -----------------
@app.get("/api/experiments", response_model=list[ExperimentRun])
def list_experiments():
    return mlops_service.experiments


# ----------------- Pipelines -----------------
@app.get("/api/pipelines", response_model=list[PipelineRun])
def list_pipelines():
    return mlops_service.pipeline_runs


@app.post("/api/pipelines/run", response_model=PipelineRun)
def trigger_pipeline(
    pipeline_name: str | None = None,
    body: PipelineRunRequest | None = Body(default=None),
):
    resolved_name = (
        (body.pipeline_name if body and body.pipeline_name else None)
        or pipeline_name
        or "Production-Demand-Retraining-Pipeline"
    )
    enable_tuning = body.enable_tuning if body else False
    n_trials = body.n_tuning_trials if body else 8
    return mlops_service.run_pipeline(
        pipeline_name=resolved_name,
        trigger="manual",
        enable_tuning=enable_tuning,
        n_tuning_trials=n_trials,
    )


# ----------------- Monitoring & Drift -----------------
@app.get("/api/monitoring", response_model=MonitoringOverview)
def get_monitoring():
    return mlops_service.get_monitoring_overview()


# ----------------- Alerts, Analytics, Anomalies & Logs -----------------
@app.get("/api/alerts", response_model=list[AlertItem])
def list_alerts():
    return mlops_service.alerts


@app.get("/api/analytics/sales", response_model=SalesAnalyticsResponse)
def get_sales_analytics(
    company_id: str | None = "comp_abc",
    warehouse_id: str | None = None,
    facility_type: str | None = None,
    days: int = Query(60, ge=7, le=365),
):
    return data_service.get_sales_analytics(
        company_id=company_id,
        warehouse_id=warehouse_id,
        facility_type=facility_type,
        days=days,
    )


@app.get("/api/anomalies", response_model=list[AnomalyItem])
def list_anomalies(
    company_id: str | None = "comp_abc",
    warehouse_id: str | None = None,
    facility_type: str | None = None,
):
    return data_service.detect_anomalies(
        company_id=company_id,
        warehouse_id=warehouse_id,
        facility_type=facility_type,
    )


@app.get("/api/logs", response_model=list[SystemLogItem])
def list_system_logs(status: str | None = None):
    logs: list[SystemLogItem] = []

    for run in mlops_service.pipeline_runs:
        run_status: Literal["success", "info", "warning", "error"] = (
            "success"
            if run.status.value == "completed"
            else "error"
            if run.status.value == "failed"
            else "warning"
            if run.status.value == "warning"
            else "info"
        )
        logs.append(
            SystemLogItem(
                timestamp=run.completed_at or run.started_at,
                event="Pipeline Run",
                service="MLOps Pipeline",
                model=run.pipeline_name,
                version=run.run_id,
                status=run_status,
                message=f"Triggered by {run.triggered_by}; duration {run.duration_sec}s across {len(run.stages)} stages.",
            )
        )

    for exp in mlops_service.experiments[:25]:
        logs.append(
            SystemLogItem(
                timestamp=exp.created_at,
                event="Experiment Finished" if exp.status == "FINISHED" else "Experiment Event",
                service="MLflow Tracker",
                model=exp.model_name,
                version=exp.dataset_version,
                status="success" if exp.status == "FINISHED" else "warning",
                message=f"{exp.algorithm} WAPE={exp.metrics.wape}% MAE={exp.metrics.mae} RMSE={exp.metrics.rmse}.",
            )
        )

    for alert in mlops_service.alerts:
        al_status: Literal["success", "info", "warning", "error"] = (
            "error"
            if alert.severity.value in ("critical", "high")
            else "warning"
            if alert.severity.value == "medium"
            else "info"
        )
        logs.append(
            SystemLogItem(
                timestamp=alert.timestamp,
                event=alert.title,
                service=alert.source,
                model=alert.category.value,
                version="-",
                status=al_status,
                message=alert.message,
            )
        )

    logs.sort(key=lambda l: l.timestamp, reverse=True)
    if status and status != "all":
        logs = [l for l in logs if l.status == status]
    return logs[:100]


# ----------------- What-If Simulation -----------------
@app.post("/api/whatif")
def simulate_whatif(req: WhatIfRequest):
    prod = data_service.products.get(req.product_id)
    base_demand = prod.predicted_demand_7d if (prod and prod.predicted_demand_7d) else 50

    # Price elasticity e = -1.2, discount uplift +2% per % discount, marketing +0.4, promo +20%, holiday +35%
    price_factor = max(0.2, 1.0 + (-1.2 * (req.price_change_pct / 100.0)))
    discount_factor = 1.0 + (0.02 * max(0.0, req.discount_pct))
    marketing_factor = 1.0 + (0.4 * (req.marketing_boost_pct / 100.0))
    promo_factor = 1.2 if req.promotion else 1.0
    holiday_factor = 1.35 if req.holiday_season else 1.0

    simulated_demand_7d = max(
        0,
        int(round(base_demand * price_factor * discount_factor * marketing_factor * promo_factor * holiday_factor)),
    )
    delta_units = simulated_demand_7d - base_demand
    pct_change = round(((simulated_demand_7d - base_demand) / max(1, base_demand)) * 100, 1)

    effective_unit_price = (prod.unit_price if prod else 100.0) * (1.0 + (req.price_change_pct / 100.0)) * (1.0 - max(0.0, req.discount_pct) / 100.0)
    projected_revenue = round(simulated_demand_7d * effective_unit_price, 2)
    base_revenue = round(base_demand * (prod.unit_price if prod else 100.0), 2)
    revenue_delta = round(projected_revenue - base_revenue, 2)

    return {
        "product_id": req.product_id,
        "product_name": prod.name if prod else req.product_id,
        "warehouse_id": prod.warehouse_id if prod else "all",
        "base_demand_7d": base_demand,
        "simulated_demand_7d": simulated_demand_7d,
        "demand_delta_units": delta_units,
        "demand_pct_change": pct_change,
        "projected_revenue": projected_revenue,
        "revenue_delta": revenue_delta,
        "risk_assessment": (
            "High Stockout Risk"
            if simulated_demand_7d > (prod.current_inventory if prod else 100)
            else "Within Safe Inventory Buffer"
        ),
    }


# ----------------- Reset / Seed Demo Data -----------------
@app.post("/api/seed-demo-data")
def seed_demo_data():
    data_service.reset_demo_data()
    return {
        "success": True,
        "message": (
            f"Demo data refreshed across {len(data_service.warehouses)} facilities, "
            f"{len(data_service.routes)} supply routes, {len(data_service.products)} products, "
            f"and {len(data_service.sales_df)} daily sales records."
        ),
    }
