import { useEffect, useMemo, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Building2,
  Clock,
  DollarSign,
  Layers,
  Network,
  Package,
  ShieldCheck,
  Sparkles,
  Target,
  TrendingDown,
  TrendingUp,
  WifiOff,
  Zap,
} from "lucide-react";
import { Link } from "react-router";
import { DashboardLayout } from "@/components/DashboardLayout";
import {
  api,
  DatasetItem,
  FacilityType,
  InventoryRecommendation,
  MonitoringOverview,
  PipelineRun,
  ProductItem,
  RegisteredModel,
  SalesAnalyticsResponse,
  Warehouse,
} from "@/lib/api";

const tooltipStyle = {
  backgroundColor: "var(--card)",
  border: "1px solid var(--border)",
  borderRadius: "14px",
  boxShadow: "0 8px 30px -4px rgba(0, 0, 0, 0.12)",
  fontSize: "12px",
  padding: "8px 12px",
};

function KPICard({
  label,
  value,
  icon: Icon,
  color,
}: {
  label: string;
  value: string | number;
  icon: React.ComponentType<{ className?: string }>;
  color: string;
}) {
  return (
    <div className="rounded-2xl border border-border/80 bg-card p-4 hover:shadow-md hover:border-[#00adb5]/50 transition-all duration-150">
      <div className="flex items-start justify-between mb-3">
        <div className={`size-8 rounded-xl flex items-center justify-center ${color} shadow-xs`}>
          <Icon className="size-4" />
        </div>
      </div>
      <div className="text-2xl font-black tracking-tight text-foreground">{value}</div>
      <div className="text-xs text-muted-foreground mt-0.5 font-semibold">{label}</div>
    </div>
  );
}

export default function DashboardOverview() {
  const [insightIdx, setInsightIdx] = useState(0);
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [facilityType, setFacilityType] = useState<"all" | FacilityType>("all");
  const [selectedWh, setSelectedWh] = useState("all");

  const [analytics, setAnalytics] = useState<SalesAnalyticsResponse | null>(null);
  const [products, setProducts] = useState<ProductItem[]>([]);
  const [models, setModels] = useState<RegisteredModel[]>([]);
  const [monitoring, setMonitoring] = useState<MonitoringOverview | null>(null);
  const [pipelines, setPipelines] = useState<PipelineRun[]>([]);
  const [datasets, setDatasets] = useState<DatasetItem[]>([]);
  const [recommendations, setRecommendations] = useState<InventoryRecommendation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);

    Promise.all([
      api.getWarehouses({ company_id: "comp_abc" }),
      api.getSalesAnalytics({
        company_id: "comp_abc",
        facility_type: facilityType !== "all" ? facilityType : undefined,
        warehouse_id: selectedWh !== "all" ? selectedWh : undefined,
        days: 30,
      }),
      api.getProducts({
        facility_type: facilityType !== "all" ? facilityType : undefined,
        warehouse_id: selectedWh !== "all" ? selectedWh : undefined,
      }),
      api.getModels(),
      api.getMonitoring(),
      api.getPipelines(),
      api.getDatasets(),
      api.getInventoryRecommendations({
        warehouse_id: selectedWh !== "all" ? selectedWh : undefined,
      }),
    ])
      .then(([whs, sales, prods, mods, mon, pipes, dss, recs]) => {
        if (!active) return;
        setWarehouses(whs);
        setAnalytics(sales);
        setProducts(prods);
        setModels(mods);
        setMonitoring(mon);
        setPipelines(pipes);
        setDatasets(dss);
        setRecommendations(recs);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load command center telemetry");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [facilityType, selectedWh]);

  const visibleWarehouses = useMemo(
    () =>
      facilityType === "all"
        ? warehouses
        : warehouses.filter((w) => w.facility_type === facilityType),
    [warehouses, facilityType]
  );

  const prodModel = useMemo(
    () => models.find((m) => m.stage === "production") || models[0] || null,
    [models]
  );
  const latestPipeline = pipelines[0] || null;
  const primaryDataset = datasets[0] || null;

  const stockoutRiskPct = useMemo(() => {
    if (recommendations.length === 0) return 0;
    const atRisk = recommendations.filter(
      (r) => r.stockout_risk === "Critical" || r.stockout_risk === "High"
    ).length;
    return Math.round((atRisk / recommendations.length) * 1000) / 10;
  }, [recommendations]);

  const predictedDemandTotal = useMemo(
    () => recommendations.reduce((sum, r) => sum + (r.predicted_demand_7d || 0), 0),
    [recommendations]
  );

  const topProducts = useMemo(
    () =>
      [...products]
        .sort((a, b) => (b.predicted_demand_7d ?? 0) - (a.predicted_demand_7d ?? 0))
        .slice(0, 6),
    [products]
  );

  const liveInsights = useMemo(() => {
    const list: string[] = [];
    if (prodModel) {
      list.push(
        `Production model ${prodModel.name} (${prodModel.version}) is serving at ${prodModel.accuracy_pct}% accuracy (WAPE ${prodModel.wape}%, MAE ${prodModel.mae}).`
      );
    }
    const criticalRec = recommendations.find((r) => r.stockout_risk === "Critical");
    if (criticalRec) {
      list.push(
        `Critical stockout alert: ${criticalRec.product_name} at ${criticalRec.warehouse_name} has ${criticalRec.current_stock} units vs ROP ${criticalRec.reorder_point}.`
      );
    }
    if (monitoring) {
      list.push(
        monitoring.drift_detected
          ? `Data drift detected (KS score ${monitoring.data_drift_score}); consider triggering a retraining run.`
          : `Feature drift monitor healthy (KS score ${monitoring.data_drift_score}, avg latency ${monitoring.avg_latency_ms}ms).`
      );
    }
    if (analytics && analytics.facility_performance[0]) {
      const topFac = analytics.facility_performance[0];
      list.push(
        `Top revenue facility: ${topFac.facility_name} (${topFac.facility_type}) generating ₹${topFac.revenue.toLocaleString()}.`
      );
    }
    return list.length > 0 ? list : ["Connect backend telemetry to view live operational insights."];
  }, [prodModel, recommendations, monitoring, analytics]);

  return (
    <DashboardLayout>
      <div className="space-y-6">
        {/* Executive Header Banner */}
        <div className="rounded-3xl border border-border/80 bg-gradient-to-r from-card via-card/90 to-card/70 p-6 sm:p-7 shadow-xs">
          <div className="flex items-center justify-between flex-wrap gap-4">
            <div>
              <div className="flex items-center gap-2 text-xs font-bold text-[#00adb5] uppercase tracking-wider">
                <Building2 className="size-4" /> ABC Retail Distribution • Enterprise Overview
              </div>
              <h1 className="text-2xl font-black tracking-tight text-foreground mt-1">
                DemandFlow AI Command Center
              </h1>
              <p className="text-muted-foreground text-xs sm:text-sm mt-1">
                Live SQLite-backed MLOps demand predictions, facility capacity, and multi-echelon replenishment.
              </p>
            </div>

            <div className="flex items-center gap-2 flex-wrap">
              <select
                value={facilityType}
                onChange={(e) => {
                  setFacilityType(e.target.value as "all" | FacilityType);
                  setSelectedWh("all");
                }}
                className="text-xs px-3 py-2 rounded-xl border border-border bg-card font-semibold focus:ring-2 focus:ring-[#00adb5]"
              >
                <option value="all">All Facility Types</option>
                <option value="hub">Hubs</option>
                <option value="store">Stores</option>
                <option value="warehouse">Warehouses</option>
              </select>

              <select
                value={selectedWh}
                onChange={(e) => setSelectedWh(e.target.value)}
                className="text-xs px-3 py-2 rounded-xl border border-border bg-card font-semibold focus:ring-2 focus:ring-[#00adb5]"
              >
                <option value="all">All Facilities ({visibleWarehouses.length})</option>
                {visibleWarehouses.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name} ({w.facility_type})
                  </option>
                ))}
              </select>

              <div className="flex gap-1.5">
                {[
                  {
                    label: "Pipeline",
                    value: latestPipeline ? latestPipeline.status.toUpperCase() : "IDLE",
                    color: "bg-emerald-50 text-emerald-700 border-emerald-300 dark:bg-emerald-950/50 dark:text-emerald-300",
                  },
                  {
                    label: "Drift",
                    value: monitoring ? (monitoring.drift_detected ? "DETECTED" : "NONE") : "N/A",
                    color: "bg-[#00adb5]/10 text-[#00adb5] border-[#00adb5]/30",
                  },
                  {
                    label: "Health",
                    value: error ? "OFFLINE" : "LIVE",
                    color: "bg-indigo-50 text-indigo-700 border-indigo-300 dark:bg-indigo-950/50 dark:text-indigo-300",
                  },
                ].map((s) => (
                  <span
                    key={s.label}
                    className={`rounded-full px-3 py-1 text-xs font-bold border shadow-2xs ${s.color}`}
                  >
                    {s.label}: {s.value}
                  </span>
                ))}
              </div>
            </div>
          </div>
        </div>

        {error && (
          <div className="rounded-2xl border border-rose-300 bg-rose-50 dark:bg-rose-950/30 p-4 flex items-center gap-3 text-xs text-rose-800 dark:text-rose-200">
            <WifiOff className="size-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* 3D Visual Navigation Quick Cards */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <Link
            to="/dashboard/warehouses"
            className="group rounded-2xl border border-border/80 bg-card p-5 hover:border-[#00adb5] hover:shadow-lg transition-all flex items-center justify-between"
          >
            <div className="flex items-center gap-4">
              <div className="size-12 rounded-xl bg-[#00adb5]/10 text-[#00adb5] flex items-center justify-center group-hover:scale-105 transition-transform">
                <Layers className="size-6" />
              </div>
              <div>
                <span className="text-[10px] uppercase font-bold text-[#00adb5]">Spatial Intelligence</span>
                <h3 className="text-base font-bold text-foreground mt-0.5">Hubs, Stores & 3D Twin</h3>
                <p className="text-xs text-muted-foreground mt-0.5">
                  Manage {warehouses.length} registered hubs, stores, and warehouses in persistent storage.
                </p>
              </div>
            </div>
            <ArrowRight className="size-5 text-muted-foreground group-hover:text-[#00adb5] group-hover:translate-x-1 transition-all" />
          </Link>

          <Link
            to="/dashboard/supply-chain"
            className="group rounded-2xl border border-border/80 bg-card p-5 hover:border-indigo-500 hover:shadow-lg transition-all flex items-center justify-between"
          >
            <div className="flex items-center gap-4">
              <div className="size-12 rounded-xl bg-indigo-500/10 text-indigo-500 flex items-center justify-center group-hover:scale-105 transition-transform">
                <Network className="size-6" />
              </div>
              <div>
                <span className="text-[10px] uppercase font-bold text-indigo-500">Network Flow</span>
                <h3 className="text-base font-bold text-foreground mt-0.5">3D Supply Chain Topology</h3>
                <p className="text-xs text-muted-foreground mt-0.5">
                  Live hub-to-store routing, throughput, and bottleneck telemetry from /api/network.
                </p>
              </div>
            </div>
            <ArrowRight className="size-5 text-muted-foreground group-hover:text-indigo-500 group-hover:translate-x-1 transition-all" />
          </Link>
        </div>

        {/* Primary KPI Grid */}
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-3.5">
          <KPICard
            label="Forecast Accuracy"
            value={prodModel ? `${prodModel.accuracy_pct}%` : "N/A"}
            icon={Target}
            color="bg-[#00adb5]/10 text-[#00adb5]"
          />
          <KPICard
            label="7d Predicted Demand"
            value={predictedDemandTotal.toLocaleString()}
            icon={TrendingUp}
            color="bg-indigo-100 text-indigo-700 dark:bg-indigo-950/50 dark:text-indigo-300"
          />
          <KPICard
            label="SKUs at Stockout Risk"
            value={`${stockoutRiskPct}%`}
            icon={AlertTriangle}
            color="bg-amber-100 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300"
          />
          <KPICard
            label="Active Model"
            value={prodModel ? `${prodModel.version}` : "None"}
            icon={Zap}
            color="bg-emerald-100 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300"
          />
          <KPICard
            label="Data Quality"
            value={primaryDataset ? `${primaryDataset.quality_score}%` : "N/A"}
            icon={ShieldCheck}
            color="bg-cyan-100 text-cyan-700 dark:bg-cyan-950/50 dark:text-cyan-300"
          />
          <KPICard
            label="Tracked SKUs"
            value={products.length}
            icon={Package}
            color="bg-purple-100 text-purple-700 dark:bg-purple-950/50 dark:text-purple-300"
          />
          <KPICard
            label="Avg Daily Revenue"
            value={
              analytics
                ? `₹${(analytics.daily_avg_revenue / 1000).toFixed(1)}K`
                : "₹0"
            }
            icon={DollarSign}
            color="bg-pink-100 text-pink-700 dark:bg-pink-950/50 dark:text-pink-300"
          />
          <KPICard
            label="Model MAE"
            value={prodModel ? prodModel.mae : "N/A"}
            icon={BarChart3}
            color="bg-orange-100 text-orange-700 dark:bg-orange-950/50 dark:text-orange-300"
          />
          <KPICard
            label="Model RMSE"
            value={prodModel ? prodModel.rmse : "N/A"}
            icon={Activity}
            color="bg-teal-100 text-teal-700 dark:bg-teal-950/50 dark:text-teal-300"
          />
          <KPICard
            label="Last Pipeline Run"
            value={latestPipeline ? latestPipeline.started_at.slice(5, 16) : "N/A"}
            icon={Clock}
            color="bg-violet-100 text-violet-700 dark:bg-violet-950/50 dark:text-violet-300"
          />
        </div>

        {/* Charts Row */}
        {loading ? (
          <div className="rounded-2xl border border-border bg-card p-8 text-center text-xs text-muted-foreground">
            Loading live charts and telemetry...
          </div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card className="rounded-2xl border border-border/80 shadow-xs">
              <CardHeader className="pb-2">
                <CardTitle className="text-sm font-bold text-foreground flex items-center justify-between">
                  <span>Monthly Demand & Revenue Progression</span>
                  <span className="text-xs font-normal text-muted-foreground">Persisted SQLite</span>
                </CardTitle>
              </CardHeader>
              <CardContent>
                <ResponsiveContainer width="100%" height={240}>
                  <AreaChart data={analytics?.monthly_sales || []}>
                    <defs>
                      <linearGradient id="tealSalesGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#00adb5" stopOpacity={0.35} />
                        <stop offset="95%" stopColor="#00adb5" stopOpacity={0.0} />
                      </linearGradient>
                      <linearGradient id="purpleRevGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#818cf8" stopOpacity={0.25} />
                        <stop offset="95%" stopColor="#818cf8" stopOpacity={0.0} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.06} />
                    <XAxis dataKey="label" tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                    <YAxis tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                    <Tooltip contentStyle={tooltipStyle} />
                    <Area type="monotone" dataKey="sales" stroke="#00adb5" fill="url(#tealSalesGrad)" strokeWidth={2.5} name="Demand Units" />
                    <Area type="monotone" dataKey="revenue" stroke="#818cf8" fill="url(#purpleRevGrad)" strokeWidth={2} name="Revenue (₹)" />
                  </AreaChart>
                </ResponsiveContainer>
              </CardContent>
            </Card>

            <Card className="rounded-2xl border border-border/80 shadow-xs">
              <CardHeader className="pb-2">
                <CardTitle className="text-sm font-bold text-foreground flex items-center justify-between">
                  <span>Daily Sales Run-Rate (Last 30 Days)</span>
                  <span className="text-xs font-normal text-muted-foreground">Volume Units</span>
                </CardTitle>
              </CardHeader>
              <CardContent>
                <ResponsiveContainer width="100%" height={240}>
                  <BarChart data={analytics?.daily_sales || []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.06} />
                    <XAxis dataKey="label" tick={{ fontSize: 8 }} interval={4} stroke="currentColor" strokeOpacity={0.4} />
                    <YAxis tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                    <Tooltip contentStyle={tooltipStyle} />
                    <Bar dataKey="sales" fill="#00adb5" radius={[4, 4, 0, 0]} name="Daily Volume" />
                  </BarChart>
                </ResponsiveContainer>
              </CardContent>
            </Card>
          </div>
        )}

        {/* Category Performance, Top Products & Insights */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <Card className="rounded-2xl border border-border/80 shadow-xs">
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-bold text-foreground">Category Demand Distribution</CardTitle>
            </CardHeader>
            <CardContent>
              <ResponsiveContainer width="100%" height={220}>
                <BarChart data={analytics?.category_performance || []} layout="vertical">
                  <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.06} />
                  <XAxis type="number" tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                  <YAxis dataKey="category" type="category" tick={{ fontSize: 9 }} width={90} stroke="currentColor" strokeOpacity={0.4} />
                  <Tooltip contentStyle={tooltipStyle} />
                  <Bar dataKey="revenue" fill="#393e46" radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>

          <Card className="rounded-2xl border border-border/80 shadow-xs">
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-bold text-foreground">Top Predicted Demand Products</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {topProducts.length === 0 ? (
                <div className="text-xs text-muted-foreground py-6 text-center">No products in selected scope.</div>
              ) : (
                topProducts.map((p, i) => (
                  <div
                    key={p.id}
                    className="flex items-center justify-between text-xs border-b border-border/40 pb-2 last:border-0"
                  >
                    <div className="flex items-center gap-2">
                      <span className="size-5 rounded-full bg-[#00adb5]/20 text-[#00adb5] text-[10px] font-bold flex items-center justify-center">
                        {i + 1}
                      </span>
                      <span className="font-semibold text-foreground truncate max-w-[140px]">{p.name}</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="text-muted-foreground font-mono">
                        {p.predicted_demand_7d ?? 0} units
                      </span>
                      {p.demand_trend === "up" ? (
                        <TrendingUp className="size-3.5 text-emerald-500" />
                      ) : (
                        <TrendingDown className="size-3.5 text-rose-500" />
                      )}
                    </div>
                  </div>
                ))
              )}
            </CardContent>
          </Card>

          <Card className="rounded-2xl border border-border/80 shadow-xs">
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-bold text-foreground flex items-center gap-1.5">
                <Sparkles className="size-4 text-[#00adb5]" />
                ML Operational Insights
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2.5">
              {liveInsights.slice(insightIdx, insightIdx + 3).map((insight, i) => (
                <div
                  key={i}
                  className="text-xs p-2.5 rounded-xl bg-card border border-border font-medium text-foreground leading-relaxed"
                >
                  {insight}
                </div>
              ))}
              {liveInsights.length > 1 && (
                <button
                  onClick={() => setInsightIdx((prev) => (prev + 1) % liveInsights.length)}
                  className="w-full mt-1 py-1.5 px-3 rounded-xl border border-border hover:bg-muted text-xs font-semibold text-muted-foreground hover:text-foreground transition-all cursor-pointer text-center"
                >
                  Next Insight →
                </button>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </DashboardLayout>
  );
}
