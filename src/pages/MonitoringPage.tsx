import { useState, useEffect, useCallback } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import { DashboardLayout } from "@/components/DashboardLayout";
import { api, MonitoringOverview } from "@/lib/api";
import {
  Activity,
  Zap,
  AlertTriangle,
  ShieldCheck,
  Clock,
  BarChart3,
  RefreshCw,
} from "lucide-react";
import { toast } from "sonner";

export default function MonitoringPage() {
  const [monitoring, setMonitoring] = useState<MonitoringOverview | null>(null);
  const [loading, setLoading] = useState(true);

  const loadMonitoring = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getMonitoring();
      setMonitoring(data);
    } catch (err) {
      console.error("Failed to fetch monitoring telemetry:", err);
      toast.error("Failed to fetch real-time monitoring telemetry");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    api
      .getMonitoring()
      .then((data) => {
        if (active) setMonitoring(data);
      })
      .catch((err) => {
        if (active) console.error("Failed to fetch monitoring telemetry:", err);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const driftChartData =
    monitoring?.feature_drift_details.map((d) => ({
      feature: d.feature,
      ksStat: Number(((d.ks_statistic ?? 0) * 100).toFixed(2)),
      pValue: d.p_value,
    })) || [];

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="rounded-3xl border border-border/80 bg-gradient-to-r from-card via-card/90 to-card/70 p-6 shadow-xs flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#00adb5]">
              <Activity className="size-4" /> SciPy KS Drift & Production Telemetry
            </div>
            <h1 className="text-2xl font-extrabold tracking-tight mt-1">Model Monitoring & Drift Detection</h1>
            <p className="text-muted-foreground text-xs sm:text-sm mt-1">
              Live two-sample Kolmogorov-Smirnov feature drift tests, prediction drift checks, and rolling live MAE vs baseline.
            </p>
          </div>
          <button
            onClick={() => void loadMonitoring()}
            disabled={loading}
            className="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold rounded-xl border border-border bg-card hover:bg-muted/50 transition-colors self-start sm:self-center"
          >
            <RefreshCw className={`size-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh Telemetry
          </button>
        </div>

        {monitoring ? (
          <>
            <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
              {[
                {
                  label: "Champion Model",
                  value: `${monitoring.model_version}`,
                  sub: monitoring.model_id,
                  icon: ShieldCheck,
                  color: "bg-[#00adb5]/10 text-[#00adb5]",
                },
                {
                  label: "Avg KS Drift",
                  value: monitoring.data_drift_score.toFixed(4),
                  sub: monitoring.drift_detected ? "DRIFT ALERT" : "Within Threshold",
                  icon: AlertTriangle,
                  color: monitoring.drift_detected
                    ? "bg-rose-100 text-rose-700 dark:bg-rose-950/50"
                    : "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/50",
                },
                {
                  label: "Current Live MAE",
                  value: monitoring.current_mae.toFixed(2),
                  sub: `Baseline: ${monitoring.baseline_mae.toFixed(2)}`,
                  icon: BarChart3,
                  color: "bg-indigo-100 text-indigo-700 dark:bg-indigo-950/50",
                },
                {
                  label: "Prediction Calls",
                  value: monitoring.prediction_count_24h.toString(),
                  sub: `Error rate: ${monitoring.error_rate_pct}%`,
                  icon: Activity,
                  color: "bg-cyan-100 text-cyan-700 dark:bg-cyan-950/50",
                },
                {
                  label: "Avg API Latency",
                  value: `${monitoring.avg_latency_ms.toFixed(1)}ms`,
                  sub: "End-to-end inference",
                  icon: Zap,
                  color: "bg-amber-100 text-amber-700 dark:bg-amber-950/50",
                },
                {
                  label: "Data Age",
                  value: `${monitoring.data_freshness_hours}h`,
                  sub: `Checked ${monitoring.timestamp}`,
                  icon: Clock,
                  color: "bg-purple-100 text-purple-700 dark:bg-purple-950/50",
                },
              ].map((m) => {
                const Icon = m.icon;
                return (
                  <div key={m.label} className="rounded-2xl border border-border bg-card p-3.5 shadow-2xs">
                    <div className={`size-8 rounded-xl flex items-center justify-center mb-2 ${m.color}`}>
                      <Icon className="size-4" />
                    </div>
                    <div className="text-lg font-extrabold text-foreground truncate">{m.value}</div>
                    <div className="text-[11px] font-semibold text-muted-foreground">{m.label}</div>
                    <div className="text-[10px] text-muted-foreground truncate mt-0.5">{m.sub}</div>
                  </div>
                );
              })}
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <Card className="rounded-2xl border border-border bg-card">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm font-bold">Feature KS Statistic (x100) — Reference vs Recent Window</CardTitle>
                </CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={260}>
                    <BarChart data={driftChartData} layout="vertical">
                      <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.06} />
                      <XAxis type="number" tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                      <YAxis dataKey="feature" type="category" tick={{ fontSize: 10 }} width={110} stroke="currentColor" strokeOpacity={0.4} />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "var(--card)",
                          border: "1px solid var(--border)",
                          borderRadius: "12px",
                          fontSize: 12,
                        }}
                      />
                      <Bar dataKey="ksStat" fill="#00adb5" radius={[0, 4, 4, 0]} name="KS Statistic (%)" />
                    </BarChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>

              <Card className="rounded-2xl border border-border bg-card overflow-hidden">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm font-bold flex items-center justify-between">
                    <span>Per-Feature KS Drift Tests (alpha = 0.05)</span>
                    <span
                      className={`text-[10px] px-2 py-0.5 rounded-full font-bold ${
                        monitoring.prediction_drift_detected
                          ? "bg-rose-500/20 text-rose-600"
                          : "bg-emerald-500/20 text-emerald-600"
                      }`}
                    >
                      Prediction Drift: {monitoring.prediction_drift_detected ? "DETECTED" : "STABLE"}
                    </span>
                  </CardTitle>
                </CardHeader>
                <CardContent className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="border-b border-border text-muted-foreground">
                      <tr>
                        <th className="py-2 pr-3">Feature</th>
                        <th className="py-2 pr-3">Baseline Mean</th>
                        <th className="py-2 pr-3">Recent Mean</th>
                        <th className="py-2 pr-3">p-value</th>
                        <th className="py-2 text-right">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/60">
                      {monitoring.feature_drift_details.map((f) => (
                        <tr key={f.feature}>
                          <td className="py-2 pr-3 font-mono font-semibold">{f.feature}</td>
                          <td className="py-2 pr-3 font-mono">{f.baseline_mean ?? "—"}</td>
                          <td className="py-2 pr-3 font-mono">{f.current_mean ?? "—"}</td>
                          <td className="py-2 pr-3 font-mono">{f.p_value}</td>
                          <td className="py-2 text-right">
                            <span
                              className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase ${
                                f.drift
                                  ? "bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300"
                                  : "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                              }`}
                            >
                              {f.status}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </CardContent>
              </Card>
            </div>
          </>
        ) : (
          <div className="rounded-2xl border border-border bg-card p-8 text-center text-sm text-muted-foreground">
            {loading ? "Computing drift statistics..." : "Monitoring data unavailable."}
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}
