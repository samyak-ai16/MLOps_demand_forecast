// DemandFlow AI - Central API Client
// Connects to Python FastAPI backend with observable offline/error state
import { useSyncExternalStore } from "react";

export const API_BASE = (import.meta.env.VITE_API_BASE_URL as string) || "http://localhost:8000";

export interface BackendStatusSnapshot {
  isDemoMode: boolean;
  lastError: string | null;
}

let backendStatus: BackendStatusSnapshot = {
  isDemoMode: false,
  lastError: null,
};
const statusListeners = new Set<() => void>();

function updateBackendStatus(isDemoMode: boolean, lastError: string | null) {
  if (backendStatus.isDemoMode === isDemoMode && backendStatus.lastError === lastError) {
    return;
  }
  backendStatus = { isDemoMode, lastError };
  statusListeners.forEach((listener) => listener());
}

export function getBackendStatus(): BackendStatusSnapshot {
  return backendStatus;
}

export function subscribeBackendStatus(listener: () => void): () => void {
  statusListeners.add(listener);
  return () => statusListeners.delete(listener);
}

export function useBackendStatus(): BackendStatusSnapshot {
  return useSyncExternalStore(subscribeBackendStatus, getBackendStatus, getBackendStatus);
}

export function resetBackendStatusForTest() {
  backendStatus = { isDemoMode: false, lastError: null };
  statusListeners.forEach((listener) => listener());
}

export interface Company {
  id: string;
  name: string;
  industry: string;
  currency: string;
  status: string;
}

export type FacilityType = "hub" | "store" | "warehouse";
export type RouteStatus = "active" | "inactive" | "delayed";

export interface Warehouse {
  id: string;
  company_id: string;
  name: string;
  facility_type: FacilityType;
  parent_hub_id?: string | null;
  city: string;
  state: string;
  country: string;
  latitude?: number | null;
  longitude?: number | null;
  capacity_sqft: number;
  current_utilization_pct: number;
  manager: string;
  status: string;
  needs_review?: boolean;
}

export interface WarehouseFilters {
  company_id?: string;
  facility_type?: FacilityType | "all";
  parent_hub_id?: string;
}

export interface WarehouseCreateInput {
  id?: string;
  company_id?: string;
  name: string;
  facility_type: FacilityType;
  parent_hub_id?: string | null;
  city: string;
  state: string;
  country?: string;
  latitude?: number | null;
  longitude?: number | null;
  capacity_sqft: number;
  current_utilization_pct?: number;
  manager: string;
  status?: string;
}

export type WarehouseUpdateInput = Partial<Omit<WarehouseCreateInput, "id" | "company_id">> & {
  needs_review?: boolean;
};

export interface SupplyRoute {
  route_id: string;
  source_id: string;
  target_id: string;
  lead_time_days: number;
  status: RouteStatus;
}

export interface SupplyRouteCreateInput {
  route_id?: string;
  source_id: string;
  target_id: string;
  lead_time_days: number;
  status?: RouteStatus;
}

export interface NetworkNode {
  id: string;
  name: string;
  facility_type: string;
  parent_hub_id?: string | null;
  city?: string | null;
  state?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  capacity_sqft: number;
  utilization_pct: number;
  throughput: string;
  status: string;
  lead_time_days: number;
  inventory_units: number;
  needs_review: boolean;
}

export interface NetworkConnection {
  route_id: string;
  source_id: string;
  target_id: string;
  lead_time_days: number;
  status: RouteStatus;
}

export interface NetworkResponse {
  nodes: NetworkNode[];
  connections: NetworkConnection[];
}

export interface ProductItem {
  id: string;
  company_id: string;
  warehouse_id: string;
  name: string;
  category: string;
  brand: string;
  sku: string;
  description?: string;
  unit_price: number;
  cost_price: number;
  supplier: string;
  current_inventory: number;
  minimum_stock: number;
  maximum_stock: number;
  lead_time_days: number;
  demand_trend?: "up" | "down" | "stable";
  predicted_demand_7d?: number;
}

export interface DatasetValidationReport {
  total_rows: number;
  total_columns: number;
  valid_rows: number;
  invalid_rows: number;
  missing_values_count: number;
  duplicate_rows_count: number;
  outliers_detected: number;
  columns_detected: string[];
  missing_columns: string[];
  quality_score: number;
  issues: string[];
}

export interface DatasetItem {
  id: string;
  name: string;
  filename: string;
  company_id: string;
  warehouse_id: string;
  source_type: string;
  rows_count: number;
  columns_count: number;
  quality_score: number;
  status: string;
  uploaded_at: string;
  last_updated: string;
  validation_report?: DatasetValidationReport | null;
}

export interface ShortHistoryCombo {
  warehouse_id: string;
  product_id: string;
  observations: number;
  required_min: number;
}

export interface DatasetUploadSummary {
  mode: "append" | "replace";
  rows_received: number;
  rows_inserted: number;
  rows_updated: number;
  rows_rejected: number;
  rejection_reasons: string[];
  applied_defaults: string[];
  auto_created_facilities: string[];
  unknown_warehouses: string[];
  warnings: string[];
  short_history_combos: ShortHistoryCombo[];
}

export interface DatasetUploadResponse {
  success: boolean;
  dataset: DatasetItem;
  validation: DatasetValidationReport;
  summary: DatasetUploadSummary;
}

export interface DatasetPreviewResponse {
  dataset_id: string;
  total_rows: number;
  limit: number;
  offset: number;
  columns: string[];
  rows: Array<Record<string, unknown>>;
}

export interface ConnectorInfo {
  connector_type: string;
  name: string;
  configured: boolean;
  description: string;
}

export interface ConnectorSyncRequest {
  connector_type: "csv_folder" | "sql" | "shopify" | "sap" | "netsuite" | "square";
  since?: string;
  mode?: "append" | "replace";
  auto_create_facilities?: boolean;
  dsn?: string;
  folder_path?: string;
}

export interface ConnectorSyncResponse {
  success: boolean;
  connector_type: string;
  facilities_upserted: number;
  sales_received: number;
  sales_inserted: number;
  sales_updated: number;
  sales_rejected: number;
  warnings: string[];
  short_history_combos: ShortHistoryCombo[];
  synced_at: string;
}

export interface InventoryRecommendation {
  product_id: string;
  product_name: string;
  warehouse_id: string;
  warehouse_name: string;
  current_stock: number;
  predicted_demand_7d: number;
  predicted_demand_30d: number;
  safety_stock: number;
  reorder_point: number;
  reorder_quantity: number;
  days_of_inventory_remaining: number;
  expected_shortage: number;
  stockout_risk: "Low" | "Medium" | "High" | "Critical" | "Overstock";
  suggested_action: string;
  lead_time_days: number;
  calculation_breakdown: string;
}

export interface ForecastPoint {
  date: string;
  actual: number | null;
  predicted: number;
  lower_bound: number;
  upper_bound: number;
}

export interface ForecastMetrics {
  mae: number;
  rmse: number;
  wape: number;
  mape: number;
  r2: number;
  bias?: number;
}

export interface BacktestSummary {
  n_splits: number;
  gap: number;
  wape_mean: number;
  wape_std: number;
  mae_mean: number;
  mae_std: number;
  rmse_mean: number;
  rmse_std: number;
  bias_mean: number;
  bias_std: number;
  skill_score_vs_seasonal_naive: number;
  empirical_coverage_90: number;
  conformal_q90: number;
  baselines: Record<string, ForecastMetrics>;
  ensemble_weights?: Record<string, number> | null;
  ensemble_beats_best_member?: boolean | null;
  best_single_model?: string | null;
}

export interface ForecastResponse {
  forecast_id: string;
  company_id: string;
  warehouse_id: string;
  product_id?: string | null;
  product_name?: string | null;
  model_used: string;
  model_version: string;
  horizon_days: number;
  generated_at: string;
  metrics: ForecastMetrics;
  points: ForecastPoint[];
  historical_points: Array<{ date: string; actual: number; predicted: null }>;
  granularity_level?: string;
  observations_count?: number;
  backtest?: BacktestSummary | null;
}

export interface RegisteredModel {
  model_id: string;
  name: string;
  algorithm: string;
  version: string;
  stage: "production" | "staging" | "development" | "archived";
  dataset_version: string;
  accuracy_pct: number;
  mae: number;
  rmse: number;
  wape: number;
  r2: number;
  trained_at: string;
  deployed_at?: string | null;
  description: string;
}

export interface PipelineStageLog {
  stage_name: string;
  status: string;
  duration_sec: number;
  logs: string[];
  metrics?: Record<string, unknown> | null;
}

export interface PipelineRun {
  run_id: string;
  pipeline_name: string;
  started_at: string;
  completed_at?: string;
  status: "idle" | "running" | "completed" | "failed" | "warning";
  duration_sec: number;
  stages: PipelineStageLog[];
  triggered_by: string;
}

export interface FeatureDriftDetail {
  feature: string;
  ks_statistic?: number;
  p_value: number;
  status: string;
  drift: boolean;
  baseline_mean?: number;
  current_mean?: number;
}

export interface MonitoringOverview {
  timestamp: string;
  model_id: string;
  model_version: string;
  prediction_count_24h: number;
  avg_latency_ms: number;
  error_rate_pct: number;
  data_freshness_hours: number;
  data_drift_score: number;
  drift_detected: boolean;
  feature_drift_details: FeatureDriftDetail[];
  prediction_drift_detected: boolean;
  current_mae: number;
  baseline_mae: number;
}

export interface ExperimentRun {
  run_id: string;
  experiment_name: string;
  model_name: string;
  algorithm: string;
  dataset_version: string;
  hyperparameters: Record<string, unknown>;
  metrics: {
    mae: number;
    rmse: number;
    wape: number;
    mape: number;
    r2: number;
  };
  training_duration_sec: number;
  created_at: string;
  artifact_uri: string;
  status: string;
}

export interface AlertItem {
  id: string;
  title: string;
  category: string;
  severity: "low" | "medium" | "high" | "critical";
  message: string;
  source: string;
  timestamp: string;
  is_read: boolean;
  action_url?: string;
}

export interface SalesSeriesPoint {
  label: string;
  sales: number;
  revenue: number;
}

export interface CategoryPerformanceItem {
  category: string;
  sales: number;
  revenue: number;
}

export interface FacilityPerformanceItem {
  warehouse_id: string;
  facility_name: string;
  facility_type: string;
  sales: number;
  revenue: number;
}

export interface TopProductSalesItem {
  product_id: string;
  name: string;
  category: string;
  units_sold: number;
  revenue: number;
  current_inventory: number;
  demand_trend: string;
}

export interface YoYComparisonItem {
  month: string;
  this_year: number;
  last_year: number;
}

export interface SalesAnalyticsResponse {
  total_units: number;
  total_revenue: number;
  daily_avg_revenue: number;
  monthly_sales: SalesSeriesPoint[];
  daily_sales: SalesSeriesPoint[];
  category_performance: CategoryPerformanceItem[];
  facility_performance: FacilityPerformanceItem[];
  top_products: TopProductSalesItem[];
  yoy_comparison: YoYComparisonItem[];
}

export interface AnomalyItem {
  id: string;
  product_id: string;
  product_name: string;
  warehouse_id: string;
  warehouse_name: string;
  facility_type: string;
  type: "spike" | "drop" | "inventory" | "data_quality";
  severity: "low" | "medium" | "high" | "critical";
  description: string;
  expected: number;
  actual: number;
  deviation: string;
  date: string;
}

export interface SystemLogItem {
  timestamp: string;
  event: string;
  service: string;
  model: string;
  version: string;
  status: "success" | "info" | "warning" | "error";
  message: string;
}

export interface WhatIfResponse {
  product_id: string;
  product_name: string;
  warehouse_id: string;
  base_demand_7d: number;
  simulated_demand_7d: number;
  demand_delta_units: number;
  demand_pct_change: number;
  projected_revenue: number;
  revenue_delta: number;
  risk_assessment: string;
}

async function parseErrorMessage(res: Response): Promise<string> {
  const raw = await res.text().catch(() => "");
  if (!raw) return `HTTP ${res.status} ${res.statusText}`;
  try {
    const parsed = JSON.parse(raw) as { detail?: unknown; message?: unknown };
    if (typeof parsed.detail === "string") return parsed.detail;
    if (typeof parsed.message === "string") return parsed.message;
  } catch {
    // Plain text response
  }
  return raw;
}

async function apiFetch<T>(endpoint: string, options?: RequestInit, fallbackData?: T): Promise<T> {
  const isMutation = Boolean(options?.method && options.method.toUpperCase() !== "GET");
  const isFormData = typeof FormData !== "undefined" && options?.body instanceof FormData;
  const headers: Record<string, string> = isFormData
    ? { ...(options?.headers as Record<string, string> | undefined) }
    : {
        "Content-Type": "application/json",
        ...(options?.headers as Record<string, string> | undefined),
      };

  try {
    const res = await fetch(`${API_BASE}${endpoint}`, {
      ...options,
      headers,
    });
    if (!res.ok) {
      const detail = await parseErrorMessage(res);
      const err = new Error(detail);
      if (res.status >= 500) {
        updateBackendStatus(true, detail);
      }
      throw err;
    }
    const data = (await res.json()) as T;
    updateBackendStatus(false, null);
    return data;
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    console.error(`[DemandFlow API] Request failed for ${endpoint}:`, err);
    if (err instanceof TypeError || /failed to fetch|network/i.test(message)) {
      updateBackendStatus(true, message);
    }
    if (!isMutation && fallbackData !== undefined) {
      return fallbackData;
    }
    throw err;
  }
}

export const api = {
  // Health
  checkHealth: () => apiFetch<{ status: string }>("/health", undefined, { status: "offline_fallback" }),

  // Companies
  getCompanies: () => apiFetch<Company[]>("/api/companies"),

  // Warehouses / Hubs / Stores
  getWarehouses: (filters?: string | WarehouseFilters) => {
    const query = new URLSearchParams();
    if (typeof filters === "string") {
      if (filters) query.append("company_id", filters);
    } else if (filters) {
      if (filters.company_id) query.append("company_id", filters.company_id);
      if (filters.facility_type && filters.facility_type !== "all") {
        query.append("facility_type", filters.facility_type);
      }
      if (filters.parent_hub_id) query.append("parent_hub_id", filters.parent_hub_id);
    }
    const qs = query.toString();
    return apiFetch<Warehouse[]>(qs ? `/api/warehouses?${qs}` : "/api/warehouses");
  },

  createWarehouse: (data: WarehouseCreateInput) =>
    apiFetch<Warehouse>("/api/warehouses", {
      method: "POST",
      body: JSON.stringify(data),
    }),

  updateWarehouse: (id: string, data: WarehouseUpdateInput) =>
    apiFetch<Warehouse>(`/api/warehouses/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }),

  deleteWarehouse: (id: string, force = false) =>
    apiFetch<{ success: boolean; message: string }>(
      `/api/warehouses/${encodeURIComponent(id)}${force ? "?force=true" : ""}`,
      { method: "DELETE" }
    ),

  // Supply Routes & Network
  getRoutes: () => apiFetch<SupplyRoute[]>("/api/routes"),

  createRoute: (data: SupplyRouteCreateInput) =>
    apiFetch<SupplyRoute>("/api/routes", {
      method: "POST",
      body: JSON.stringify(data),
    }),

  deleteRoute: (routeId: string) =>
    apiFetch<{ success: boolean }>(`/api/routes/${encodeURIComponent(routeId)}`, {
      method: "DELETE",
    }),

  getNetwork: (companyId?: string) => {
    const qs = companyId ? `?company_id=${encodeURIComponent(companyId)}` : "";
    return apiFetch<NetworkResponse>(`/api/network${qs}`);
  },

  // Products
  getProducts: (params?: {
    warehouse_id?: string;
    category?: string;
    search?: string;
    facility_type?: string;
  }) => {
    const query = new URLSearchParams();
    if (params?.warehouse_id) query.append("warehouse_id", params.warehouse_id);
    if (params?.category) query.append("category", params.category);
    if (params?.search) query.append("search", params.search);
    if (params?.facility_type && params.facility_type !== "all") {
      query.append("facility_type", params.facility_type);
    }
    return apiFetch<ProductItem[]>(`/api/products?${query.toString()}`);
  },

  createProduct: (data: Partial<ProductItem>) =>
    apiFetch<ProductItem>("/api/products", {
      method: "POST",
      body: JSON.stringify(data),
    }),

  updateProduct: (id: string, data: Partial<ProductItem>) =>
    apiFetch<ProductItem>(`/api/products/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }),

  deleteProduct: (id: string) =>
    apiFetch<{ success: boolean }>(`/api/products/${encodeURIComponent(id)}`, { method: "DELETE" }),

  // Datasets & Ingestion
  getDatasets: () => apiFetch<DatasetItem[]>("/api/datasets"),

  getDatasetPreview: (
    datasetId: string,
    params?: { search?: string; limit?: number; offset?: number }
  ) => {
    const query = new URLSearchParams();
    if (params?.search) query.append("search", params.search);
    if (params?.limit !== undefined) query.append("limit", String(params.limit));
    if (params?.offset !== undefined) query.append("offset", String(params.offset));
    const qs = query.toString();
    return apiFetch<DatasetPreviewResponse>(
      `/api/datasets/${encodeURIComponent(datasetId)}/preview${qs ? `?${qs}` : ""}`
    );
  },

  uploadDataset: (params: {
    file: File;
    name?: string;
    company_id?: string;
    warehouse_id?: string;
    mode?: "append" | "replace";
    auto_create_facilities?: boolean;
  }) => {
    const form = new FormData();
    form.append("file", params.file);
    form.append("name", params.name || params.file.name);
    form.append("company_id", params.company_id || "comp_abc");
    form.append("warehouse_id", params.warehouse_id || "all");
    const query = new URLSearchParams({
      mode: params.mode || "append",
      auto_create_facilities: String(params.auto_create_facilities ?? true),
    });
    return apiFetch<DatasetUploadResponse>(`/api/datasets/upload?${query.toString()}`, {
      method: "POST",
      body: form,
    });
  },

  // Connectors
  getConnectors: () => apiFetch<ConnectorInfo[]>("/api/connectors"),

  triggerSync: (req: ConnectorSyncRequest) =>
    apiFetch<ConnectorSyncResponse>("/api/connectors/sync", {
      method: "POST",
      body: JSON.stringify(req),
    }),

  // Inventory Recommendations
  getInventoryRecommendations: (params?: { warehouse_id?: string; category?: string }) => {
    const query = new URLSearchParams();
    if (params?.warehouse_id) query.append("warehouse_id", params.warehouse_id);
    if (params?.category) query.append("category", params.category);
    return apiFetch<InventoryRecommendation[]>(`/api/inventory/recommendations?${query.toString()}`);
  },

  // Forecast
  generateForecast: (req: {
    company_id?: string;
    warehouse_id?: string;
    product_id?: string;
    category?: string;
    horizon_days?: number;
    model_name?: string;
    level?: string;
    promotion?: number | number[];
  }) =>
    apiFetch<ForecastResponse>("/api/forecast", {
      method: "POST",
      body: JSON.stringify(req),
    }),

  // Models & Registry
  getModels: () => apiFetch<RegisteredModel[]>("/api/models"),
  deployModel: (modelId: string) =>
    apiFetch<RegisteredModel>(`/api/models/${modelId}/deploy`, { method: "POST" }),
  rollbackModel: (modelId: string) =>
    apiFetch<RegisteredModel>(`/api/models/${modelId}/rollback`, { method: "POST" }),
  archiveModel: (modelId: string) =>
    apiFetch<RegisteredModel>(`/api/models/${modelId}/archive`, { method: "POST" }),

  // Experiments
  getExperiments: () => apiFetch<ExperimentRun[]>("/api/experiments"),

  // Pipelines
  getPipelines: () => apiFetch<PipelineRun[]>("/api/pipelines"),
  runPipeline: (pipelineName?: string, enableTuning = false) =>
    apiFetch<PipelineRun>("/api/pipelines/run", {
      method: "POST",
      body: JSON.stringify({ pipeline_name: pipelineName, enable_tuning: enableTuning }),
    }),

  // Monitoring
  getMonitoring: () => apiFetch<MonitoringOverview>("/api/monitoring"),

  // Alerts, Analytics, Anomalies, Logs
  getAlerts: () => apiFetch<AlertItem[]>("/api/alerts"),

  getSalesAnalytics: (params?: {
    company_id?: string;
    warehouse_id?: string;
    facility_type?: string;
    days?: number;
  }) => {
    const query = new URLSearchParams();
    if (params?.company_id) query.append("company_id", params.company_id);
    if (params?.warehouse_id && params.warehouse_id !== "all") {
      query.append("warehouse_id", params.warehouse_id);
    }
    if (params?.facility_type && params.facility_type !== "all") {
      query.append("facility_type", params.facility_type);
    }
    if (params?.days !== undefined) query.append("days", String(params.days));
    const qs = query.toString();
    return apiFetch<SalesAnalyticsResponse>(`/api/analytics/sales${qs ? `?${qs}` : ""}`);
  },

  getAnomalies: (params?: {
    company_id?: string;
    warehouse_id?: string;
    facility_type?: string;
  }) => {
    const query = new URLSearchParams();
    if (params?.company_id) query.append("company_id", params.company_id);
    if (params?.warehouse_id && params.warehouse_id !== "all") {
      query.append("warehouse_id", params.warehouse_id);
    }
    if (params?.facility_type && params.facility_type !== "all") {
      query.append("facility_type", params.facility_type);
    }
    const qs = query.toString();
    return apiFetch<AnomalyItem[]>(`/api/anomalies${qs ? `?${qs}` : ""}`);
  },

  getLogs: (status?: string) => {
    const qs = status && status !== "all" ? `?status=${encodeURIComponent(status)}` : "";
    return apiFetch<SystemLogItem[]>(`/api/logs${qs}`);
  },

  // What-If
  simulateWhatIf: (req: {
    product_id: string;
    price_change_pct: number;
    discount_pct?: number;
    marketing_boost_pct: number;
    promotion?: boolean;
    holiday_season: boolean;
    supply_delay_days: number;
  }) =>
    apiFetch<WhatIfResponse>("/api/whatif", {
      method: "POST",
      body: JSON.stringify(req),
    }),
};
