import { useEffect, useMemo, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  BarChart,
  Bar,
  RadarChart,
  Radar,
  PolarGrid,
  PolarAngleAxis,
  PolarRadiusAxis,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
} from "recharts";
import { DashboardLayout } from "@/components/DashboardLayout";
import { api, RegisteredModel } from "@/lib/api";
import { RefreshCw, Rocket, WifiOff } from "lucide-react";
import { toast } from "sonner";

export default function ModelComparePage() {
  const [models, setModels] = useState<RegisteredModel[]>([]);
  const [loading, setLoading] = useState(true);
  const [deploying, setDeploying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadModels = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getModels();
      setModels(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load models");
      setModels([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadModels();
  }, []);

  const bestModel = useMemo(() => {
    if (models.length === 0) return null;
    return [...models].sort((a, b) => a.wape - b.wape)[0];
  }, [models]);

  const handleDeployBest = async () => {
    if (!bestModel) return;
    setDeploying(true);
    try {
      await api.deployModel(bestModel.model_id);
      toast.success(`Deployed best model ${bestModel.name} (${bestModel.version}, WAPE ${bestModel.wape}%)`);
      await loadModels();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Failed to deploy best model");
    } finally {
      setDeploying(false);
    }
  };

  const stageColors: Record<string, string> = {
    production: "bg-green-100 text-green-800 dark:bg-green-950/40 dark:text-green-300",
    staging: "bg-blue-100 text-blue-800 dark:bg-blue-950/40 dark:text-blue-300",
    development: "bg-yellow-100 text-yellow-800 dark:bg-yellow-950/40 dark:text-yellow-300",
    archived: "bg-gray-100 text-gray-800 dark:bg-gray-800 dark:text-gray-300",
  };

  const activeModels = models.filter((m) => m.stage !== "archived");

  const radarData = activeModels.map((m) => ({
    model: m.name.replace("DemandFlow-", ""),
    accuracy: m.accuracy_pct,
    maeInverse: Math.max(0, 100 - m.mae),
    rmseInverse: Math.max(0, 100 - m.rmse),
    r2Scaled: Math.max(0, Math.round(m.r2 * 100)),
  }));

  const barData = models.map((m) => ({
    name: m.name.replace("DemandFlow-", ""),
    MAE: m.mae,
    RMSE: m.rmse,
    WAPE: m.wape,
  }));

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex items-center justify-between flex-wrap gap-4">
          <div>
            <h1 className="text-2xl font-bold">Model Comparison</h1>
            <p className="text-muted-foreground text-sm mt-1">
              Compare registered model performance side-by-side from live MLflow registry
            </p>
          </div>
          <div className="flex gap-2">
            <button
              onClick={loadModels}
              className="nb-btn bg-card px-3 py-1.5 text-sm flex items-center gap-1.5 cursor-pointer"
            >
              <RefreshCw className={`size-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
            </button>
            <button
              disabled={!bestModel || deploying || bestModel.stage === "production"}
              onClick={handleDeployBest}
              className="nb-btn bg-green-600 text-white px-4 py-1.5 text-sm flex items-center gap-1.5 disabled:opacity-50 cursor-pointer"
            >
              <Rocket className="size-3.5" />{" "}
              {deploying
                ? "Deploying..."
                : bestModel?.stage === "production"
                ? "Best Model Already in Production"
                : "Deploy Best Model"}
            </button>
          </div>
        </div>

        {error && (
          <div className="rounded-2xl border border-rose-300 bg-rose-50 dark:bg-rose-950/30 p-4 flex items-center gap-3 text-xs text-rose-800 dark:text-rose-200">
            <WifiOff className="size-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {loading ? (
          <div className="rounded-2xl border border-border bg-card p-8 text-center text-xs text-muted-foreground">
            Loading model benchmarks...
          </div>
        ) : models.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-border bg-card p-8 text-center text-xs text-muted-foreground">
            No models available to compare.
          </div>
        ) : (
          <>
            <Card className="nb-card-static overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b-2 border-border bg-muted">
                    {["Model", "Version", "MAE", "RMSE", "WAPE", "R²", "Accuracy", "Stage"].map((h) => (
                      <th key={h} className="px-3 py-2 text-left font-bold whitespace-nowrap">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {models.map((m) => (
                    <tr
                      key={m.model_id}
                      className={`border-b border-border ${
                        bestModel?.model_id === m.model_id ? "bg-primary/5" : "hover:bg-muted/50"
                      }`}
                    >
                      <td className="px-3 py-2 font-bold">{m.name}</td>
                      <td className="px-3 py-2 font-mono text-xs">{m.version}</td>
                      <td className="px-3 py-2 font-mono">{m.mae}</td>
                      <td className="px-3 py-2 font-mono">{m.rmse}</td>
                      <td className="px-3 py-2 font-mono">{m.wape}%</td>
                      <td className="px-3 py-2 font-mono">{m.r2}</td>
                      <td className="px-3 py-2 font-mono">{m.accuracy_pct}%</td>
                      <td className="px-3 py-2">
                        <span className={`nb-badge text-[10px] px-1.5 py-0.5 uppercase ${stageColors[m.stage] || ""}`}>
                          {m.stage}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <Card className="nb-card-static">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm font-bold">Error Metrics Comparison</CardTitle>
                </CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={300}>
                    <BarChart data={barData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.06} />
                      <XAxis dataKey="name" tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                      <YAxis tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                      <Tooltip contentStyle={{ backgroundColor: "var(--card)", border: "1px solid var(--border)", borderRadius: "12px", fontSize: 12, padding: "8px 12px" }} />
                      <Legend />
                      <Bar dataKey="MAE" fill="#818CF8" radius={[4, 4, 0, 0]} />
                      <Bar dataKey="RMSE" fill="#F472B6" radius={[4, 4, 0, 0]} />
                      <Bar dataKey="WAPE" fill="#38BDF8" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>

              <Card className="nb-card-static">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm font-bold">Model Performance Radar</CardTitle>
                </CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={300}>
                    <RadarChart data={radarData}>
                      <PolarGrid stroke="currentColor" strokeOpacity={0.1} />
                      <PolarAngleAxis dataKey="model" tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.5} />
                      <PolarRadiusAxis tick={{ fontSize: 8 }} />
                      <Radar name="Accuracy" dataKey="accuracy" stroke="#818CF8" fill="#818CF8" fillOpacity={0.2} strokeWidth={2} />
                      <Radar name="R² Scaled" dataKey="r2Scaled" stroke="#34D399" fill="#34D399" fillOpacity={0.15} strokeWidth={2} />
                      <Legend />
                      <Tooltip contentStyle={{ backgroundColor: "var(--card)", border: "1px solid var(--border)", borderRadius: "12px", fontSize: 12, padding: "8px 12px" }} />
                    </RadarChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>
            </div>
          </>
        )}
      </div>
    </DashboardLayout>
  );
}
