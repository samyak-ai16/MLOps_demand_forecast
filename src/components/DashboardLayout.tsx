import { useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";
import { api, useBackendStatus } from "@/lib/api";

export function DashboardLayout({ children }: { children: ReactNode }) {
  const { isDemoMode, lastError } = useBackendStatus();
  const [retrying, setRetrying] = useState(false);

  useEffect(() => {
    void api.checkHealth();
  }, []);

  const handleRetry = async () => {
    setRetrying(true);
    try {
      await api.checkHealth();
    } finally {
      setRetrying(false);
    }
  };

  return (
    <div className="flex min-h-screen bg-background">
      <Sidebar />
      <div className="flex-1 flex flex-col min-w-0">
        <TopBar />
        {isDemoMode && (
          <div
            role="alert"
            className="bg-amber-500/15 border-b border-amber-500/30 text-amber-800 dark:text-amber-200 px-4 lg:px-6 py-2.5 flex items-center justify-between gap-3 text-xs"
          >
            <div className="flex items-center gap-2 font-semibold">
              <AlertTriangle className="size-4 text-amber-600 dark:text-amber-400 shrink-0" />
              <span>Demo data — backend unreachable</span>
              {lastError && (
                <span className="hidden sm:inline font-normal text-amber-700/80 dark:text-amber-300/80">
                  ({lastError})
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={handleRetry}
              disabled={retrying}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 font-semibold transition-colors shrink-0 disabled:opacity-50"
            >
              <RefreshCw className={`size-3 ${retrying ? "animate-spin" : ""}`} />
              Retry
            </button>
          </div>
        )}
        <main className="flex-1 overflow-y-auto p-4 lg:p-6">{children}</main>
      </div>
    </div>
  );
}
