import { useState, useEffect, useCallback } from "react";
import { Card, CardContent } from "@/components/ui/card";
import { DashboardLayout } from "@/components/DashboardLayout";
import { api, PipelineRun } from "@/lib/api";
import {
  Workflow,
  Play,
  CheckCircle,
  Clock,
  AlertTriangle,
  XCircle,
  Loader2,
  RefreshCw,
} from "lucide-react";
import { toast } from "sonner";

export default function PipelinePage() {
  const [runs, setRuns] = useState<PipelineRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [enableTuning, setEnableTuning] = useState(false);

  const loadRuns = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getPipelines();
      setRuns(data);
      if (data.length > 0) setSelectedRunId(data[0].run_id);
    } catch (err) {
      console.error("Failed to fetch pipeline runs:", err);
      toast.error("Failed to load pipeline runs from backend");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    api
      .getPipelines()
      .then((data) => {
        if (!active) return;
        setRuns(data);
        if (data.length > 0) setSelectedRunId(data[0].run_id);
      })
      .catch((err) => {
        if (!active) return;
        console.error("Failed to fetch pipeline runs:", err);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const handleRunPipeline = async () => {
    setRunning(true);
    try {
      const newRun = await api.runPipeline("Manual-DemandFlow-Retraining-Pipeline", enableTuning);
      toast.success(`Pipeline ${newRun.run_id} finished (${newRun.status}) in ${newRun.duration_sec}s`);
      setRuns((prev) => [newRun, ...prev]);
      setSelectedRunId(newRun.run_id);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Pipeline execution failed";
      toast.error(msg);
    } finally {
      setRunning(false);
    }
  };

  const activeRun = runs.find((r) => r.run_id === selectedRunId) || runs[0];

  const statusConfig: Record<
    string,
    { icon: React.ComponentType<{ className?: string }>; color: string; bg: string }
  > = {
    completed: { icon: CheckCircle, color: "text-emerald-600", bg: "bg-emerald-100 border-emerald-500/40 dark:bg-emerald-950/40" },
    running: { icon: Loader2, color: "text-blue-600", bg: "bg-blue-100 border-blue-500/40 dark:bg-blue-950/40" },
    warning: { icon: AlertTriangle, color: "text-amber-600", bg: "bg-amber-100 border-amber-500/40 dark:bg-amber-950/40" },
    failed: { icon: XCircle, color: "text-rose-600", bg: "bg-rose-100 border-rose-500/40 dark:bg-rose-950/40" },
    idle: { icon: Clock, color: "text-gray-500", bg: "bg-muted border-border" },
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="rounded-3xl border border-border/80 bg-gradient-to-r from-card via-card/90 to-card/70 p-6 shadow-xs flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#00adb5]">
              <Workflow className="size-4" /> Real MLOps Execution Orchestrator
            </div>
            <h1 className="text-2xl font-extrabold tracking-tight mt-1">MLOps Training & Promotion Pipeline</h1>
            <p className="text-muted-foreground text-xs sm:text-sm mt-1">
              Ingest → Pandera Validate → Clean → Features → Train → Backtest → Quality Gate → MLflow Register → Promote → KS Drift Monitor
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground cursor-pointer">
              <input
                type="checkbox"
                checked={enableTuning}
                onChange={(e) => setEnableTuning(e.target.checked)}
                className="accent-[#00adb5]"
              />
              Optuna CV Tuning
            </label>
            <button
              onClick={() => void loadRuns()}
              disabled={loading}
              className="flex items-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-xl border border-border bg-card hover:bg-muted/50 transition-colors"
            >
              <RefreshCw className={`size-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
            </button>
            <button
              onClick={() => void handleRunPipeline()}
              disabled={running}
              className="flex items-center gap-1.5 px-4 py-2 text-xs font-bold rounded-xl bg-[#00adb5] text-[#222831] hover:bg-[#00adb5]/90 transition-all disabled:opacity-50"
            >
              {running ? <Loader2 className="size-3.5 animate-spin" /> : <Play className="size-3.5" />}
              {running ? "Running Pipeline..." : "Run Pipeline"}
            </button>
          </div>
        </div>

        {/* Run Selector */}
        {runs.length > 0 && (
          <div className="flex items-center gap-2 overflow-x-auto pb-1">
            {runs.slice(0, 8).map((r) => (
              <button
                key={r.run_id}
                onClick={() => setSelectedRunId(r.run_id)}
                className={`px-3 py-1.5 rounded-xl text-xs font-semibold border whitespace-nowrap transition-colors ${
                  activeRun?.run_id === r.run_id
                    ? "bg-[#00adb5]/15 border-[#00adb5] text-[#00adb5]"
                    : "bg-card border-border text-muted-foreground hover:text-foreground"
                }`}
              >
                {r.run_id} ({r.triggered_by}, {r.duration_sec}s)
              </button>
            ))}
          </div>
        )}

        {activeRun ? (
          <>
            <div className="rounded-2xl bg-[#222831] text-white p-4 border border-[#393e46] flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <Workflow className="size-6 text-[#00adb5]" />
                <div>
                  <h2 className="font-bold text-sm sm:text-base">{activeRun.pipeline_name}</h2>
                  <p className="text-gray-300 text-xs">
                    Run ID: {activeRun.run_id} • Trigger: {activeRun.triggered_by} • Started: {activeRun.started_at}
                  </p>
                </div>
              </div>
              <div className="text-xs font-mono bg-white/10 px-3 py-1.5 rounded-xl">
                Status: {activeRun.status.toUpperCase()} • Total: {activeRun.duration_sec}s
              </div>
            </div>

            <div className="space-y-2">
              {activeRun.stages.map((stage, i) => {
                const cfg = statusConfig[stage.status] || statusConfig.completed;
                const Icon = cfg.icon;
                return (
                  <div key={`${activeRun.run_id}-${stage.stage_name}-${i}`}>
                    <Card className="rounded-2xl border border-border bg-card">
                      <CardContent className="p-4">
                        <div className="flex items-start gap-4">
                          <div className={`p-2 rounded-xl border ${cfg.bg} shrink-0`}>
                            <Icon className={`size-4 ${cfg.color}`} />
                          </div>
                          <div className="flex-1 min-w-0">
                            <div className="flex items-center justify-between flex-wrap gap-2">
                              <h3 className="font-bold text-sm text-foreground">{stage.stage_name}</h3>
                              <div className="flex items-center gap-2 text-xs">
                                <span className="font-mono text-muted-foreground">{stage.duration_sec}s</span>
                                <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${cfg.bg}`}>
                                  {stage.status.toUpperCase()}
                                </span>
                              </div>
                            </div>
                            {stage.logs.length > 0 && (
                              <div className="mt-2 space-y-1">
                                {stage.logs.map((log, j) => (
                                  <div
                                    key={j}
                                    className="text-[11px] font-mono bg-muted/60 px-2.5 py-1 rounded-lg border border-border/70 text-foreground"
                                  >
                                    {log}
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        </div>
                      </CardContent>
                    </Card>
                  </div>
                );
              })}
            </div>
          </>
        ) : (
          <div className="rounded-2xl border border-border bg-card p-8 text-center text-sm text-muted-foreground">
            {loading ? "Loading pipeline execution history..." : "No pipeline runs recorded yet. Click Run Pipeline to train and evaluate models."}
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}
