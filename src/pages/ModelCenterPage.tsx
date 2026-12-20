import { useEffect, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { DashboardLayout } from "@/components/DashboardLayout";
import { api, RegisteredModel } from "@/lib/api";
import { Archive, ArrowUp, Brain, Play, RefreshCw, RotateCcw, Upload, WifiOff } from "lucide-react";
import { toast } from "sonner";

export default function ModelCenterPage() {
  const [models, setModels] = useState<RegisteredModel[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [training, setTraining] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadModels = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getModels();
      setModels(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load registered models");
      setModels([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadModels();
  }, []);

  const handleTrainNew = async () => {
    setTraining(true);
    try {
      const run = await api.runPipeline("ModelCenter-Retraining-Pipeline", false);
      toast.success(`Training pipeline ${run.run_id} finished (${run.status})`);
      await loadModels();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Training pipeline failed");
    } finally {
      setTraining(false);
    }
  };

  const handleDeploy = async (modelId: string) => {
    setBusyId(modelId);
    try {
      await api.deployModel(modelId);
      toast.success(`Promoted ${modelId} to Production`);
      await loadModels();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Deployment failed");
    } finally {
      setBusyId(null);
    }
  };

  const handleRollback = async (modelId: string) => {
    setBusyId(modelId);
    try {
      await api.rollbackModel(modelId);
      toast.success(`Rolled back Production serving to ${modelId}`);
      await loadModels();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Rollback failed");
    } finally {
      setBusyId(null);
    }
  };

  const handleArchive = async (modelId: string) => {
    setBusyId(modelId);
    try {
      await api.archiveModel(modelId);
      toast.success(`Archived ${modelId}`);
      await loadModels();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Archive failed");
    } finally {
      setBusyId(null);
    }
  };

  const stageColors: Record<string, string> = {
    production: "bg-green-100 text-green-800 dark:bg-green-950/40 dark:text-green-300",
    staging: "bg-blue-100 text-blue-800 dark:bg-blue-950/40 dark:text-blue-300",
    development: "bg-yellow-100 text-yellow-800 dark:bg-yellow-950/40 dark:text-yellow-300",
    archived: "bg-gray-100 text-gray-800 dark:bg-gray-800 dark:text-gray-300",
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex items-center justify-between flex-wrap gap-4">
          <div>
            <h1 className="text-2xl font-bold">ML Model Center</h1>
            <p className="text-muted-foreground text-sm mt-1">
              Manage, train, promote, rollback, and deploy persisted MLflow forecasting models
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
              disabled={training}
              onClick={handleTrainNew}
              className="nb-btn bg-primary text-primary-foreground px-4 py-1.5 text-sm flex items-center gap-1.5 disabled:opacity-50 cursor-pointer"
            >
              <Play className="size-3.5" /> {training ? "Training..." : "Train New Model"}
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
            Loading registered models from MLflow / SQLite...
          </div>
        ) : models.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-border bg-card p-8 text-center text-xs text-muted-foreground">
            {error ? "Backend unavailable." : "No models registered yet. Click Train New Model to run the pipeline."}
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {models.map((model) => {
              const isBusy = busyId === model.model_id;
              return (
                <Card key={model.model_id} className="nb-card-static">
                  <CardHeader className="pb-2">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <div className="p-2 border-2 border-border bg-primary/10 shrink-0">
                          <Brain className="size-4 text-primary" />
                        </div>
                        <div className="min-w-0">
                          <CardTitle className="text-sm font-bold truncate">{model.name}</CardTitle>
                          <span className="text-[10px] text-muted-foreground font-mono">
                            {model.version} • {model.model_id}
                          </span>
                        </div>
                      </div>
                      <span className={`nb-badge text-[10px] px-1.5 py-0.5 uppercase shrink-0 ${stageColors[model.stage] || ""}`}>
                        {model.stage}
                      </span>
                    </div>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <div className="grid grid-cols-2 gap-2">
                      {[
                        { label: "Accuracy", value: `${model.accuracy_pct}%` },
                        { label: "WAPE", value: `${model.wape}%` },
                        { label: "MAE", value: String(model.mae) },
                        { label: "RMSE", value: String(model.rmse) },
                        { label: "R²", value: String(model.r2) },
                        { label: "Algorithm", value: model.algorithm },
                      ].map((m) => (
                        <div key={m.label} className="bg-muted p-2 border border-border">
                          <div className="text-[10px] text-muted-foreground">{m.label}</div>
                          <div className="text-xs font-bold font-mono truncate">{m.value}</div>
                        </div>
                      ))}
                    </div>

                    <div className="text-[10px] text-muted-foreground">
                      Dataset: {model.dataset_version} · Trained: {model.trained_at}
                    </div>

                    <div className="flex flex-wrap gap-1">
                      <button
                        disabled={isBusy || model.stage === "production"}
                        onClick={() => handleDeploy(model.model_id)}
                        className="nb-btn bg-card px-2 py-1 text-[10px] flex items-center gap-1 disabled:opacity-40 cursor-pointer"
                      >
                        <ArrowUp className="size-3" /> Promote
                      </button>
                      <button
                        disabled={isBusy || model.stage === "production"}
                        onClick={() => handleRollback(model.model_id)}
                        className="nb-btn bg-card px-2 py-1 text-[10px] flex items-center gap-1 disabled:opacity-40 cursor-pointer"
                      >
                        <RotateCcw className="size-3" /> Rollback
                      </button>
                      <button
                        disabled={isBusy || model.stage === "production"}
                        onClick={() => handleDeploy(model.model_id)}
                        className="nb-btn bg-card px-2 py-1 text-[10px] flex items-center gap-1 disabled:opacity-40 cursor-pointer"
                      >
                        <Upload className="size-3" /> Deploy
                      </button>
                      <button
                        disabled={isBusy || model.stage === "production" || model.stage === "archived"}
                        onClick={() => handleArchive(model.model_id)}
                        className="nb-btn bg-card px-2 py-1 text-[10px] flex items-center gap-1 disabled:opacity-40 cursor-pointer"
                      >
                        <Archive className="size-3" /> Archive
                      </button>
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
