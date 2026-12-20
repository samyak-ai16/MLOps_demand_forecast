import { useEffect, useState } from "react";
import { Card, CardContent } from "@/components/ui/card";
import { DashboardLayout } from "@/components/DashboardLayout";
import { api, AnomalyItem, FacilityType, Warehouse } from "@/lib/api";
import {
  AlertTriangle,
  Database,
  FileWarning,
  RefreshCw,
  TrendingDown,
  TrendingUp,
  WifiOff,
} from "lucide-react";

export default function AnomalyPage() {
  const [anomalies, setAnomalies] = useState<AnomalyItem[]>([]);
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [facilityType, setFacilityType] = useState<"all" | FacilityType>("all");
  const [warehouseId, setWarehouseId] = useState<string>("all");
  const [severityFilter, setSeverityFilter] = useState<string>("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.getWarehouses({ company_id: "comp_abc" }).then(setWarehouses).catch(console.error);
  }, []);

  const loadAnomalies = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getAnomalies({
        company_id: "comp_abc",
        facility_type: facilityType !== "all" ? facilityType : undefined,
        warehouse_id: warehouseId !== "all" ? warehouseId : undefined,
      });
      setAnomalies(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load anomalies");
      setAnomalies([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAnomalies();
  }, [facilityType, warehouseId]);

  const visibleWarehouses =
    facilityType === "all"
      ? warehouses
      : warehouses.filter((w) => w.facility_type === facilityType);

  const filtered = anomalies.filter((a) =>
    severityFilter === "all" ? true : a.severity === severityFilter
  );

  const typeIcons: Record<string, React.ComponentType<{ className?: string }>> = {
    spike: TrendingUp,
    drop: TrendingDown,
    inventory: Database,
    data_quality: FileWarning,
  };

  const severityConfig: Record<string, { color: string; bg: string }> = {
    low: { color: "text-yellow-700 dark:text-yellow-300", bg: "bg-yellow-100 border-yellow-400 dark:bg-yellow-950/30" },
    medium: { color: "text-orange-700 dark:text-orange-300", bg: "bg-orange-100 border-orange-400 dark:bg-orange-950/30" },
    high: { color: "text-red-700 dark:text-red-300", bg: "bg-red-100 border-red-400 dark:bg-red-950/30" },
    critical: { color: "text-red-900 dark:text-red-200", bg: "bg-red-200 border-red-600 dark:bg-red-950/50" },
  };

  const counts = {
    critical: anomalies.filter((a) => a.severity === "critical").length,
    high: anomalies.filter((a) => a.severity === "high").length,
    medium: anomalies.filter((a) => a.severity === "medium").length,
    low: anomalies.filter((a) => a.severity === "low").length,
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold">Anomaly Detection</h1>
            <p className="text-muted-foreground text-sm mt-1">
              Statistical demand spikes/drops and threshold breaches across persisted hubs & stores
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={facilityType}
              onChange={(e) => {
                setFacilityType(e.target.value as "all" | FacilityType);
                setWarehouseId("all");
              }}
              className="nb-select bg-background px-2.5 py-1.5 text-xs"
            >
              <option value="all">All Facility Types</option>
              <option value="hub">Hubs</option>
              <option value="store">Stores</option>
              <option value="warehouse">Warehouses</option>
            </select>
            <select
              value={warehouseId}
              onChange={(e) => setWarehouseId(e.target.value)}
              className="nb-select bg-background px-2.5 py-1.5 text-xs"
            >
              <option value="all">All Facilities</option>
              {visibleWarehouses.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name} ({w.facility_type})
                </option>
              ))}
            </select>
            <button
              onClick={loadAnomalies}
              className="nb-btn bg-card px-3 py-1.5 text-xs flex items-center gap-1 cursor-pointer"
            >
              <RefreshCw className={`size-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
            </button>
          </div>
        </div>

        {error && (
          <div className="rounded-2xl border border-rose-300 bg-rose-50 dark:bg-rose-950/30 p-4 flex items-center gap-3 text-xs text-rose-800 dark:text-rose-200">
            <WifiOff className="size-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Summary */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          {[
            { key: "critical", label: "Critical", value: counts.critical, bg: "bg-red-200 border-red-600 dark:bg-red-950/50" },
            { key: "high", label: "High", value: counts.high, bg: "bg-red-100 border-red-400 dark:bg-red-950/30" },
            { key: "medium", label: "Medium", value: counts.medium, bg: "bg-orange-100 border-orange-400 dark:bg-orange-950/30" },
            { key: "low", label: "Low", value: counts.low, bg: "bg-yellow-100 border-yellow-400 dark:bg-yellow-950/30" },
          ].map((s) => (
            <button
              key={s.key}
              onClick={() => setSeverityFilter((prev) => (prev === s.key ? "all" : s.key))}
              className={`nb-card-static p-4 border-2 text-left cursor-pointer ${s.bg} ${
                severityFilter === s.key ? "ring-2 ring-primary" : ""
              }`}
            >
              <div className="text-2xl font-bold">{s.value}</div>
              <div className="text-xs font-semibold">{s.label}</div>
            </button>
          ))}
        </div>

        {/* Anomaly Cards */}
        {loading ? (
          <div className="rounded-2xl border border-border bg-card p-8 text-center text-xs text-muted-foreground">
            Scanning sales & inventory anomalies...
          </div>
        ) : filtered.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-border bg-card p-8 text-center text-xs text-muted-foreground">
            {error
              ? "Reconnect to backend API to view anomaly telemetry."
              : "No anomalies detected for the selected facility filter."}
          </div>
        ) : (
          <div className="space-y-3">
            {filtered.map((a) => {
              const Icon = typeIcons[a.type] || AlertTriangle;
              const sev = severityConfig[a.severity] || severityConfig.medium;
              return (
                <Card key={a.id} className={`nb-card-static border-l-4 ${sev.bg}`}>
                  <CardContent className="p-4">
                    <div className="flex items-start gap-3">
                      <div className="p-2 border-2 border-border bg-card shrink-0">
                        <Icon className={`size-4 ${sev.color}`} />
                      </div>
                      <div className="flex-1">
                        <div className="flex items-center justify-between flex-wrap gap-2">
                          <div>
                            <span className="font-bold text-sm">{a.product_name}</span>
                            <span className="nb-badge bg-muted text-[10px] ml-2">
                              {a.type.replace("_", " ").toUpperCase()}
                            </span>
                            <span className="nb-badge bg-muted text-[10px] ml-1.5">
                              {a.warehouse_name} ({a.facility_type})
                            </span>
                          </div>
                          <span className={`nb-badge text-[10px] px-1.5 py-0.5 ${sev.bg}`}>
                            {a.severity.toUpperCase()}
                          </span>
                        </div>
                        <p className="text-sm text-muted-foreground mt-1">{a.description}</p>
                        <div className="flex flex-wrap gap-4 mt-2 text-xs font-mono">
                          <span>Expected: <strong>{a.expected}</strong></span>
                          <span>Actual: <strong>{a.actual}</strong></span>
                          <span>
                            Deviation:{" "}
                            <strong className={a.deviation.startsWith("+") ? "text-red-600" : "text-blue-600"}>
                              {a.deviation}
                            </strong>
                          </span>
                          <span>Date: <strong>{a.date}</strong></span>
                        </div>
                      </div>
                    </div>
                  </CardContent>
                </Card>
              );
            })}
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}
