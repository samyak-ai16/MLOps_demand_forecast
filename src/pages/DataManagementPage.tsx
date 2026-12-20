import React, { useEffect, useRef, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { DashboardLayout } from "@/components/DashboardLayout";
import {
  api,
  ConnectorInfo,
  ConnectorSyncResponse,
  DatasetItem,
  DatasetPreviewResponse,
  DatasetUploadResponse,
  Warehouse,
} from "@/lib/api";
import {
  AlertTriangle,
  CheckCircle,
  ChevronLeft,
  ChevronRight,
  Database,
  FileSpreadsheet,
  RefreshCw,
  Search,
  Upload,
  WifiOff,
} from "lucide-react";
import { toast } from "sonner";

export default function DataManagementPage() {
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [datasets, setDatasets] = useState<DatasetItem[]>([]);
  const [selectedDatasetId, setSelectedDatasetId] = useState<string>("");
  const [preview, setPreview] = useState<DatasetPreviewResponse | null>(null);
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [connectors, setConnectors] = useState<ConnectorInfo[]>([]);

  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Preview pagination & search
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const perPage = 15;

  // Upload state
  const [uploadMode, setUploadMode] = useState<"append" | "replace">("append");
  const [uploadWarehouseId, setUploadWarehouseId] = useState("all");
  const [autoCreateFacilities, setAutoCreateFacilities] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [uploadResult, setUploadResult] = useState<DatasetUploadResponse | null>(null);

  // Connector sync modal / panel
  const [showConnectorPanel, setShowConnectorPanel] = useState(false);
  const [connectorType, setConnectorType] = useState<
    "csv_folder" | "sql" | "shopify" | "sap" | "netsuite" | "square"
  >("csv_folder");
  const [connectorFolder, setConnectorFolder] = useState("");
  const [connectorDsn, setConnectorDsn] = useState("");
  const [syncing, setSyncing] = useState(false);
  const [syncResult, setSyncResult] = useState<ConnectorSyncResponse | null>(null);

  const loadMetadata = async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [dsList, whList, connList] = await Promise.all([
        api.getDatasets(),
        api.getWarehouses({ company_id: "comp_abc" }),
        api.getConnectors(),
      ]);
      setDatasets(dsList);
      setWarehouses(whList);
      setConnectors(connList);
      if (dsList.length > 0 && !dsList.some((d) => d.id === selectedDatasetId)) {
        setSelectedDatasetId(dsList[0].id);
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to reach backend API";
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadMetadata();
  }, []);

  useEffect(() => {
    if (!selectedDatasetId) {
      setPreview(null);
      return;
    }
    let active = true;
    api
      .getDatasetPreview(selectedDatasetId, {
        search: search.trim() || undefined,
        limit: perPage,
        offset: (page - 1) * perPage,
      })
      .then((res) => {
        if (active) setPreview(res);
      })
      .catch((err) => {
        if (!active) return;
        console.error(err);
        setPreview(null);
      });
    return () => {
      active = false;
    };
  }, [selectedDatasetId, page, search]);

  const activeDataset = datasets.find((d) => d.id === selectedDatasetId) || datasets[0] || null;
  const totalPages = preview ? Math.max(1, Math.ceil(preview.total_rows / perPage)) : 1;

  const triggerFilePicker = (accept: string) => {
    if (!fileInputRef.current) return;
    fileInputRef.current.accept = accept;
    fileInputRef.current.value = "";
    fileInputRef.current.click();
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setUploading(true);
    setErrorMsg(null);
    try {
      const res = await api.uploadDataset({
        file,
        name: file.name.replace(/\.(csv|xlsx|xls)$/i, ""),
        company_id: "comp_abc",
        warehouse_id: uploadWarehouseId,
        mode: uploadMode,
        auto_create_facilities: autoCreateFacilities,
      });
      setUploadResult(res);
      setSelectedDatasetId(res.dataset.id);
      setPage(1);
      toast.success(
        `Ingested ${res.summary.rows_inserted} new + ${res.summary.rows_updated} updated rows`
      );
      await loadMetadata();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Upload failed";
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setUploading(false);
    }
  };

  const handleSync = async (e: React.FormEvent) => {
    e.preventDefault();
    setSyncing(true);
    setErrorMsg(null);
    try {
      const res = await api.triggerSync({
        connector_type: connectorType,
        mode: uploadMode,
        auto_create_facilities: autoCreateFacilities,
        folder_path: connectorType === "csv_folder" && connectorFolder.trim() ? connectorFolder.trim() : undefined,
        dsn: connectorType === "sql" && connectorDsn.trim() ? connectorDsn.trim() : undefined,
      });
      setSyncResult(res);
      toast.success(
        `Sync completed: ${res.facilities_upserted} facilities, ${res.sales_inserted} inserted, ${res.sales_updated} updated`
      );
      await loadMetadata();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Connector sync failed";
      toast.error(msg);
    } finally {
      setSyncing(false);
    }
  };

  const report = activeDataset?.validation_report;

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold">Data Management & Ingestion</h1>
            <p className="text-muted-foreground text-sm mt-1">
              Upload CSV/Excel demand files, sync external connectors, and inspect persisted SQLite records
            </p>
          </div>
          <button
            onClick={loadMetadata}
            className="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold rounded-xl border border-border bg-card hover:bg-muted/50 cursor-pointer self-start"
          >
            <RefreshCw className={`size-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
          </button>
        </div>

        {errorMsg && (
          <div className="rounded-2xl border border-rose-300 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/30 p-4 flex items-center gap-3 text-xs text-rose-800 dark:text-rose-200">
            <WifiOff className="size-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {/* Hidden file input */}
        <input
          ref={fileInputRef}
          type="file"
          className="hidden"
          onChange={handleFileChange}
        />

        {/* Upload & Ingestion Controls */}
        <Card className="nb-card-static">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-bold">Data Ingestion</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
              <div>
                <label className="font-semibold block mb-1">Ingest Mode</label>
                <select
                  value={uploadMode}
                  onChange={(e) => setUploadMode(e.target.value as "append" | "replace")}
                  className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                >
                  <option value="append">Append / Upsert (dedupe by date + facility + SKU)</option>
                  <option value="replace">Replace scope</option>
                </select>
              </div>
              <div>
                <label className="font-semibold block mb-1">Default Facility (when omitted in file)</label>
                <select
                  value={uploadWarehouseId}
                  onChange={(e) => setUploadWarehouseId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                >
                  <option value="all">Use file column / Nagpur Central fallback</option>
                  {warehouses.map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.name} ({w.id})
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex items-end pb-1">
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={autoCreateFacilities}
                    onChange={(e) => setAutoCreateFacilities(e.target.checked)}
                    className="rounded border-border"
                  />
                  <span>Auto-create unknown warehouse IDs (flagged for review)</span>
                </label>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <button
                type="button"
                disabled={uploading}
                onClick={() => triggerFilePicker(".csv")}
                className="nb-btn bg-card p-4 flex flex-col items-center gap-2 text-center cursor-pointer disabled:opacity-50"
              >
                <div className="p-3 border-2 border-border bg-blue-100 dark:bg-blue-950">
                  <Upload className="size-5" />
                </div>
                <span className="text-sm font-semibold">
                  {uploading ? "Uploading..." : "Upload CSV"}
                </span>
                <span className="text-[11px] text-muted-foreground">
                  Required: date, product_id, units_sold
                </span>
              </button>

              <button
                type="button"
                disabled={uploading}
                onClick={() => triggerFilePicker(".xlsx,.xls")}
                className="nb-btn bg-card p-4 flex flex-col items-center gap-2 text-center cursor-pointer disabled:opacity-50"
              >
                <div className="p-3 border-2 border-border bg-green-100 dark:bg-green-950">
                  <FileSpreadsheet className="size-5" />
                </div>
                <span className="text-sm font-semibold">
                  {uploading ? "Uploading..." : "Upload Excel (.xlsx)"}
                </span>
                <span className="text-[11px] text-muted-foreground">
                  Upserts into persistent daily_sales
                </span>
              </button>

              <button
                type="button"
                onClick={() => setShowConnectorPanel((v) => !v)}
                className="nb-btn bg-card p-4 flex flex-col items-center gap-2 text-center cursor-pointer"
              >
                <div className="p-3 border-2 border-border bg-purple-100 dark:bg-purple-950">
                  <Database className="size-5" />
                </div>
                <span className="text-sm font-semibold">Connect DB / Sync</span>
                <span className="text-[11px] text-muted-foreground">
                  CSV Folder, SQL DSN, ERP hooks
                </span>
              </button>
            </div>
          </CardContent>
        </Card>

        {/* Connector Sync Form */}
        {showConnectorPanel && (
          <Card className="nb-card-static">
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-bold flex items-center gap-2">
                <Database className="size-4 text-[#00adb5]" /> External Data Connector Sync
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <form onSubmit={handleSync} className="space-y-3 text-xs">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="font-semibold block mb-1">Connector Type</label>
                    <select
                      value={connectorType}
                      onChange={(e) =>
                        setConnectorType(e.target.value as typeof connectorType)
                      }
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    >
                      {connectors.map((c) => (
                        <option key={c.connector_type} value={c.connector_type}>
                          {c.name} {c.configured ? "(Configured)" : "(Unconfigured / Stub)"}
                        </option>
                      ))}
                    </select>
                  </div>

                  {connectorType === "csv_folder" && (
                    <div>
                      <label className="font-semibold block mb-1">
                        Folder Path (optional, overrides CSV_CONNECTOR_DIR)
                      </label>
                      <input
                        type="text"
                        value={connectorFolder}
                        onChange={(e) => setConnectorFolder(e.target.value)}
                        placeholder="Leave blank to use CSV_CONNECTOR_DIR"
                        className="w-full px-3 py-2 rounded-xl border border-border bg-background font-mono"
                      />
                    </div>
                  )}

                  {connectorType === "sql" && (
                    <div>
                      <label className="font-semibold block mb-1">
                        SQL DSN (optional, overrides CONNECTOR_SQL_DSN)
                      </label>
                      <input
                        type="text"
                        value={connectorDsn}
                        onChange={(e) => setConnectorDsn(e.target.value)}
                        placeholder="sqlite:///path/to/external.db"
                        className="w-full px-3 py-2 rounded-xl border border-border bg-background font-mono"
                      />
                    </div>
                  )}
                </div>

                <div className="flex items-center justify-between pt-1">
                  <span className="text-muted-foreground">
                    {connectors.find((c) => c.connector_type === connectorType)?.description}
                  </span>
                  <button
                    type="submit"
                    disabled={syncing}
                    className="px-4 py-2 rounded-xl bg-[#00adb5] text-white font-bold hover:bg-[#00adb5]/90 disabled:opacity-50 cursor-pointer"
                  >
                    {syncing ? "Syncing..." : "Run Sync Now"}
                  </button>
                </div>
              </form>

              {syncResult && (
                <div className="rounded-xl border border-emerald-300 bg-emerald-50 dark:bg-emerald-950/30 p-3 text-xs space-y-1">
                  <div className="font-bold">
                    Sync Summary ({syncResult.connector_type}) — {syncResult.synced_at}
                  </div>
                  <div>
                    Facilities upserted: <strong>{syncResult.facilities_upserted}</strong> • Sales received:{" "}
                    <strong>{syncResult.sales_received}</strong> • Inserted:{" "}
                    <strong>{syncResult.sales_inserted}</strong> • Updated:{" "}
                    <strong>{syncResult.sales_updated}</strong> • Rejected:{" "}
                    <strong>{syncResult.sales_rejected}</strong>
                  </div>
                  {syncResult.warnings.length > 0 && (
                    <div className="text-amber-700 dark:text-amber-300">
                      Warnings: {syncResult.warnings.join(" | ")}
                    </div>
                  )}
                </div>
              )}
            </CardContent>
          </Card>
        )}

        {/* Upload Result Summary */}
        {uploadResult && (
          <Card className="nb-card-static border-[#00adb5]/50">
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-bold flex items-center gap-2">
                <CheckCircle className="size-4 text-emerald-600" />
                Latest Upload Ingestion Summary ({uploadResult.dataset.filename})
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                <div className="rounded-xl border border-border p-3 text-center">
                  <div className="text-lg font-bold">{uploadResult.summary.rows_received}</div>
                  <div className="text-muted-foreground">Received</div>
                </div>
                <div className="rounded-xl border border-border p-3 text-center">
                  <div className="text-lg font-bold text-emerald-600">{uploadResult.summary.rows_inserted}</div>
                  <div className="text-muted-foreground">Inserted</div>
                </div>
                <div className="rounded-xl border border-border p-3 text-center">
                  <div className="text-lg font-bold text-[#00adb5]">{uploadResult.summary.rows_updated}</div>
                  <div className="text-muted-foreground">Updated (Upsert)</div>
                </div>
                <div className="rounded-xl border border-border p-3 text-center">
                  <div className="text-lg font-bold text-rose-600">{uploadResult.summary.rows_rejected}</div>
                  <div className="text-muted-foreground">Rejected</div>
                </div>
                <div className="rounded-xl border border-border p-3 text-center">
                  <div className="text-lg font-bold">{uploadResult.summary.short_history_combos.length}</div>
                  <div className="text-muted-foreground">&lt; 60d Combos</div>
                </div>
              </div>

              {uploadResult.summary.applied_defaults.length > 0 && (
                <div className="rounded-xl bg-muted/60 p-3">
                  <strong>Applied Defaults:</strong> {uploadResult.summary.applied_defaults.join(", ")}
                </div>
              )}

              {uploadResult.summary.rejection_reasons.length > 0 && (
                <div className="rounded-xl border border-rose-300 bg-rose-50 dark:bg-rose-950/30 p-3 text-rose-700 dark:text-rose-300">
                  <strong>Rejection Reasons:</strong> {uploadResult.summary.rejection_reasons.join(" | ")}
                </div>
              )}

              {uploadResult.summary.warnings.length > 0 && (
                <div className="rounded-xl border border-amber-300 bg-amber-50 dark:bg-amber-950/30 p-3 text-amber-800 dark:text-amber-300 space-y-1">
                  <div className="font-semibold flex items-center gap-1.5">
                    <AlertTriangle className="size-3.5" /> Warnings & 60-Day Forecast Coverage
                  </div>
                  {uploadResult.summary.warnings.map((w, i) => (
                    <div key={i}>• {w}</div>
                  ))}
                  {uploadResult.summary.short_history_combos.length > 0 && (
                    <div className="pt-1 text-[11px] font-mono">
                      Short history (&lt; 60 days):{" "}
                      {uploadResult.summary.short_history_combos
                        .slice(0, 8)
                        .map((c) => `${c.warehouse_id}/${c.product_id} (${c.observations}d)`)
                        .join(", ")}
                    </div>
                  )}
                </div>
              )}
            </CardContent>
          </Card>
        )}

        {/* Active Dataset Stats */}
        <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-3">
          {[
            { label: "Datasets", value: datasets.length },
            { label: "Dataset Rows", value: activeDataset?.rows_count?.toLocaleString() ?? "0" },
            { label: "Valid Rows", value: report?.valid_rows?.toLocaleString() ?? "0" },
            { label: "Invalid Rows", value: report?.invalid_rows?.toLocaleString() ?? "0" },
            { label: "Duplicates", value: report?.duplicate_rows_count?.toLocaleString() ?? "0" },
            {
              label: "Quality Score",
              value: activeDataset ? `${activeDataset.quality_score}%` : "N/A",
            },
          ].map((s) => (
            <div key={s.label} className="nb-card-static bg-card p-3 text-center">
              <div className="text-xl font-bold">{s.value}</div>
              <div className="text-[10px] text-muted-foreground">{s.label}</div>
            </div>
          ))}
        </div>

        {/* Dataset Preview */}
        <Card className="nb-card-static">
          <CardHeader className="pb-2">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div className="flex items-center gap-2 flex-wrap">
                <CardTitle className="text-sm font-bold">Persisted Dataset Preview</CardTitle>
                {datasets.length > 0 && (
                  <select
                    value={selectedDatasetId}
                    onChange={(e) => {
                      setSelectedDatasetId(e.target.value);
                      setPage(1);
                    }}
                    className="px-2.5 py-1 text-xs rounded-lg border border-border bg-background"
                  >
                    {datasets.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.name} ({d.rows_count.toLocaleString()} rows)
                      </option>
                    ))}
                  </select>
                )}
              </div>
              <div className="relative">
                <Search className="absolute left-2 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
                <input
                  type="text"
                  placeholder="Search SKU, product, facility..."
                  value={search}
                  onChange={(e) => {
                    setSearch(e.target.value);
                    setPage(1);
                  }}
                  className="nb-input pl-7 pr-2 py-1 text-xs bg-background w-56"
                />
              </div>
            </div>
          </CardHeader>
          <CardContent className="overflow-x-auto">
            {!preview || preview.rows.length === 0 ? (
              <div className="py-8 text-center text-xs text-muted-foreground">
                {loading
                  ? "Loading persisted sales records..."
                  : "No persisted sales rows match this dataset/filter."}
              </div>
            ) : (
              <>
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b-2 border-border bg-muted">
                      {preview.columns.map((c) => (
                        <th key={c} className="px-2 py-1.5 text-left font-bold whitespace-nowrap">
                          {c}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {preview.rows.map((r, i) => (
                      <tr key={i} className="border-b border-border hover:bg-muted/50">
                        {preview.columns.map((c) => {
                          const val = r[c];
                          return (
                            <td key={c} className="px-2 py-1.5 whitespace-nowrap font-mono">
                              {typeof val === "boolean" ? (val ? "✓" : "—") : String(val ?? "")}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div className="flex items-center justify-between mt-3">
                  <span className="text-[10px] text-muted-foreground">
                    Showing {(page - 1) * perPage + 1}–
                    {Math.min(page * perPage, preview.total_rows)} of{" "}
                    {preview.total_rows.toLocaleString()}
                  </span>
                  <div className="flex gap-1">
                    <button
                      disabled={page === 1}
                      onClick={() => setPage(page - 1)}
                      className="nb-btn bg-card p-1 disabled:opacity-40 cursor-pointer"
                    >
                      <ChevronLeft className="size-3" />
                    </button>
                    <span className="nb-badge bg-muted px-2 py-0.5 text-[10px]">
                      {page}/{totalPages}
                    </span>
                    <button
                      disabled={page >= totalPages}
                      onClick={() => setPage(page + 1)}
                      className="nb-btn bg-card p-1 disabled:opacity-40 cursor-pointer"
                    >
                      <ChevronRight className="size-3" />
                    </button>
                  </div>
                </div>
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </DashboardLayout>
  );
}
