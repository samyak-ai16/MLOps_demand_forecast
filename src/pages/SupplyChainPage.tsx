import React, { useEffect, useState } from "react";
import { DashboardLayout } from "@/components/DashboardLayout";
import { SupplyChain3DScene } from "@/components/3d/SupplyChain3DScene";
import { api, NetworkResponse } from "@/lib/api";
import {
  AlertTriangle,
  MapPin,
  Network,
  RefreshCw,
  ShieldCheck,
  Truck,
} from "lucide-react";

export default function SupplyChainPage() {
  const [network, setNetwork] = useState<NetworkResponse>({ nodes: [], connections: [] });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadNetwork = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getNetwork("comp_abc");
      setNetwork(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load supply chain network");
      setNetwork({ nodes: [], connections: [] });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadNetwork();
  }, []);

  const hubs = network.nodes.filter((n) => n.facility_type === "hub");
  const stores = network.nodes.filter((n) => n.facility_type === "store");
  const delayedRoutes = network.connections.filter((c) => c.status === "delayed");
  const congestedNodes = network.nodes.filter(
    (n) => n.status === "congested" || n.status === "critical"
  );
  const nodeName = (id: string) => network.nodes.find((n) => n.id === id)?.name || id;

  return (
    <DashboardLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="rounded-3xl border border-border/80 bg-gradient-to-r from-card via-card/90 to-card/70 p-6 sm:p-7 shadow-xs">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#00adb5]">
                <Network className="size-4" /> Global Logistics Topology
              </div>
              <h1 className="text-2xl font-extrabold tracking-tight text-foreground mt-1">
                Multi-Echelon Supply Chain & Hub-to-Store Network
              </h1>
              <p className="text-xs sm:text-sm text-muted-foreground mt-1">
                Live topology loaded from registered hubs, warehouses, retail stores, and persisted supply routes.
              </p>
            </div>
            <button
              onClick={loadNetwork}
              className="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold rounded-xl border border-border bg-card hover:bg-muted/50 cursor-pointer self-start"
            >
              <RefreshCw className={`size-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh Network
            </button>
          </div>
        </div>

        {/* 3D Scene */}
        <SupplyChain3DScene
          nodes={network.nodes}
          connections={network.connections}
          loading={loading}
          error={error}
          onRetry={loadNetwork}
        />

        {/* Operational KPIs driven by live API data */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="rounded-2xl border border-border bg-card p-4 space-y-2">
            <div className="flex items-center justify-between text-xs font-bold text-muted-foreground">
              <span>Active Supply Routes</span>
              <Truck className="size-4 text-[#00adb5]" />
            </div>
            <div className="text-lg font-bold text-foreground">
              {network.connections.filter((c) => c.status === "active").length} / {network.connections.length} Routes Active
            </div>
            <p className="text-xs text-muted-foreground">
              {network.connections[0]
                ? `Sample lane: ${nodeName(network.connections[0].source_id)} → ${nodeName(network.connections[0].target_id)} (${network.connections[0].lead_time_days}d)`
                : "No supply routes configured yet."}
            </p>
            <div className="pt-2 text-[11px] text-emerald-600 dark:text-emerald-400 font-semibold flex items-center gap-1">
              <ShieldCheck className="size-3.5" /> Live Route Telemetry
            </div>
          </div>

          <div
            className={`rounded-2xl border p-4 space-y-2 ${
              delayedRoutes.length > 0 || congestedNodes.length > 0
                ? "border-rose-200 dark:border-rose-950/60 bg-rose-50/40 dark:bg-rose-950/20"
                : "border-border bg-card"
            }`}
          >
            <div className="flex items-center justify-between text-xs font-bold text-rose-700 dark:text-rose-400">
              <span>Bottleneck & Delay Monitor</span>
              <AlertTriangle className="size-4 text-rose-600 dark:text-rose-400" />
            </div>
            <div className="text-lg font-bold text-foreground">
              {delayedRoutes.length} Delayed Lane(s) • {congestedNodes.length} Congested Node(s)
            </div>
            <p className="text-xs text-muted-foreground">
              {delayedRoutes[0]
                ? `Delayed: ${nodeName(delayedRoutes[0].source_id)} → ${nodeName(delayedRoutes[0].target_id)}`
                : "All monitored supply lanes are operating within SLA."}
            </p>
          </div>

          <div className="rounded-2xl border border-border bg-card p-4 space-y-2">
            <div className="flex items-center justify-between text-xs font-bold text-muted-foreground">
              <span>Hub & Store Footprint</span>
              <MapPin className="size-4 text-indigo-500" />
            </div>
            <div className="text-lg font-bold text-foreground">
              {hubs.length} Hub(s) • {stores.length} Store(s)
            </div>
            <p className="text-xs text-muted-foreground">
              {hubs[0]
                ? `Primary hub: ${hubs[0].name} (${hubs[0].utilization_pct}% utilization)`
                : "Register a hub in Warehouse Management to establish hierarchy."}
            </p>
          </div>
        </div>
      </div>
    </DashboardLayout>
  );
}
