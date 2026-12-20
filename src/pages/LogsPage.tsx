import { useEffect, useState } from "react";
import { DashboardLayout } from "@/components/DashboardLayout";
import { api, SystemLogItem } from "@/lib/api";
import { Filter, RefreshCw, WifiOff } from "lucide-react";

export default function LogsPage() {
  const [filter, setFilter] = useState<string>("all");
  const [logs, setLogs] = useState<SystemLogItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadLogs = async (statusFilter: string) => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getLogs(statusFilter);
      setLogs(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load system logs");
      setLogs([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadLogs(filter);
  }, [filter]);

  const statusStyle: Record<string, string> = {
    success: "bg-green-100 text-green-800 border-green-400 dark:bg-green-950/40 dark:text-green-300",
    info: "bg-blue-100 text-blue-800 border-blue-400 dark:bg-blue-950/40 dark:text-blue-300",
    warning: "bg-yellow-100 text-yellow-800 border-yellow-400 dark:bg-yellow-950/40 dark:text-yellow-300",
    error: "bg-red-100 text-red-800 border-red-400 dark:bg-red-950/40 dark:text-red-300",
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex items-center justify-between flex-wrap gap-4">
          <div>
            <h1 className="text-2xl font-bold">System Logs</h1>
            <p className="text-muted-foreground text-sm mt-1">
              Live MLOps pipeline runs, MLflow tracker events, and alert audit trail
            </p>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <Filter className="size-4 text-muted-foreground" />
            {["all", "success", "info", "warning", "error"].map((f) => (
              <button
                key={f}
                onClick={() => setFilter(f)}
                className={`nb-btn px-3 py-1 text-xs cursor-pointer ${
                  filter === f ? "bg-primary text-primary-foreground" : "bg-card"
                }`}
              >
                {f.charAt(0).toUpperCase() + f.slice(1)}
              </button>
            ))}
            <button
              onClick={() => loadLogs(filter)}
              className="nb-btn bg-card px-3 py-1 text-xs flex items-center gap-1 cursor-pointer"
            >
              <RefreshCw className={`size-3 ${loading ? "animate-spin" : ""}`} /> Refresh
            </button>
          </div>
        </div>

        {error && (
          <div className="rounded-2xl border border-rose-300 bg-rose-50 dark:bg-rose-950/30 p-4 flex items-center gap-3 text-xs text-rose-800 dark:text-rose-200">
            <WifiOff className="size-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="nb-card-static bg-card overflow-x-auto">
          {loading ? (
            <div className="p-8 text-center text-xs text-muted-foreground">Loading audit logs from API...</div>
          ) : logs.length === 0 ? (
            <div className="p-8 text-center text-xs text-muted-foreground">
              No system log entries match the selected filter.
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b-2 border-border bg-muted">
                  {["Timestamp", "Event", "Service", "Model / Scope", "Version", "Status", "Message"].map((h) => (
                    <th key={h} className="px-3 py-2 text-left font-bold text-xs whitespace-nowrap">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {logs.map((log, i) => (
                  <tr key={`${log.timestamp}-${i}`} className="border-b border-border hover:bg-muted/50">
                    <td className="px-3 py-2 font-mono text-[10px] whitespace-nowrap">{log.timestamp}</td>
                    <td className="px-3 py-2 font-bold text-xs">{log.event}</td>
                    <td className="px-3 py-2 text-xs">{log.service}</td>
                    <td className="px-3 py-2 text-xs">{log.model}</td>
                    <td className="px-3 py-2 font-mono text-xs">{log.version}</td>
                    <td className="px-3 py-2">
                      <span className={`nb-badge text-[10px] px-1.5 py-0.5 border ${statusStyle[log.status] || statusStyle.info}`}>
                        {log.status.toUpperCase()}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-xs text-muted-foreground max-w-md truncate">{log.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </DashboardLayout>
  );
}
