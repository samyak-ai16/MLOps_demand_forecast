import React, { useEffect, useMemo, useState } from "react";
import { DashboardLayout } from "@/components/DashboardLayout";
import { Warehouse3DScene } from "@/components/3d/Warehouse3DScene";
import {
  api,
  FacilityType,
  Warehouse,
  WarehouseCreateInput,
  WarehouseUpdateInput,
} from "@/lib/api";
import {
  AlertTriangle,
  Building2,
  Edit3,
  Layers,
  MapPin,
  Plus,
  RefreshCw,
  Search,
  Store,
  Trash2,
  Warehouse as WarehouseIcon,
  WifiOff,
  X,
} from "lucide-react";
import { toast } from "sonner";

type FilterTab = "all" | FacilityType;

interface FacilityFormState {
  id: string;
  name: string;
  facility_type: FacilityType;
  parent_hub_id: string;
  city: string;
  state: string;
  country: string;
  latitude: string;
  longitude: string;
  capacity_sqft: string;
  current_utilization_pct: string;
  manager: string;
  status: string;
}

const EMPTY_FORM: FacilityFormState = {
  id: "",
  name: "",
  facility_type: "store",
  parent_hub_id: "",
  city: "",
  state: "",
  country: "India",
  latitude: "",
  longitude: "",
  capacity_sqft: "25000",
  current_utilization_pct: "45",
  manager: "",
  status: "operational",
};

export default function WarehouseManagementPage() {
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [selectedWarehouse, setSelectedWarehouse] = useState<Warehouse | null>(null);
  const [activeTab, setActiveTab] = useState<FilterTab>("all");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editingFacility, setEditingFacility] = useState<Warehouse | null>(null);
  const [form, setForm] = useState<FacilityFormState>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Delete confirmation state
  const [deleteTarget, setDeleteTarget] = useState<Warehouse | null>(null);
  const [deleteConflictMsg, setDeleteConflictMsg] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);

  const loadWarehouses = async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const data = await api.getWarehouses({ company_id: "comp_abc" });
      setWarehouses(data);
      setSelectedWarehouse((prev) => {
        if (prev) {
          const refreshed = data.find((w) => w.id === prev.id);
          if (refreshed) return refreshed;
        }
        return data[0] ?? null;
      });
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Could not reach backend API";
      setErrorMsg(msg);
      setWarehouses([]);
      setSelectedWarehouse(null);
      toast.error(`Failed to load facilities: ${msg}`);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadWarehouses();
  }, []);

  const hubs = useMemo(
    () => warehouses.filter((w) => w.facility_type === "hub"),
    [warehouses]
  );

  const hubNameById = useMemo(() => {
    const map = new Map<string, string>();
    warehouses.forEach((w) => map.set(w.id, w.name));
    return map;
  }, [warehouses]);

  const counts = useMemo(
    () => ({
      all: warehouses.length,
      hub: warehouses.filter((w) => w.facility_type === "hub").length,
      store: warehouses.filter((w) => w.facility_type === "store").length,
      warehouse: warehouses.filter((w) => w.facility_type === "warehouse").length,
    }),
    [warehouses]
  );

  const filtered = useMemo(() => {
    return warehouses.filter((w) => {
      if (activeTab !== "all" && w.facility_type !== activeTab) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        const matches =
          w.name.toLowerCase().includes(q) ||
          w.city.toLowerCase().includes(q) ||
          w.id.toLowerCase().includes(q) ||
          (w.parent_hub_id || "").toLowerCase().includes(q);
        if (!matches) return false;
      }
      return true;
    });
  }, [warehouses, activeTab, search]);

  const openCreateModal = () => {
    setEditingFacility(null);
    setForm({
      ...EMPTY_FORM,
      parent_hub_id: hubs[0]?.id || "",
    });
    setFormError(null);
    setModalOpen(true);
  };

  const openEditModal = (wh: Warehouse, e: React.MouseEvent) => {
    e.stopPropagation();
    setEditingFacility(wh);
    setForm({
      id: wh.id,
      name: wh.name,
      facility_type: wh.facility_type || "warehouse",
      parent_hub_id: wh.parent_hub_id || "",
      city: wh.city,
      state: wh.state,
      country: wh.country || "India",
      latitude: wh.latitude != null ? String(wh.latitude) : "",
      longitude: wh.longitude != null ? String(wh.longitude) : "",
      capacity_sqft: String(wh.capacity_sqft),
      current_utilization_pct: String(wh.current_utilization_pct),
      manager: wh.manager,
      status: wh.status || "operational",
    });
    setFormError(null);
    setModalOpen(true);
  };

  const handleFormSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);

    if (!form.name.trim() || !form.city.trim() || !form.state.trim() || !form.manager.trim()) {
      setFormError("Name, city, state, and manager are required.");
      return;
    }

    const capacity = Number(form.capacity_sqft);
    const utilization = Number(form.current_utilization_pct);
    if (!Number.isFinite(capacity) || capacity <= 0) {
      setFormError("Capacity must be a positive number.");
      return;
    }
    if (!Number.isFinite(utilization) || utilization < 0 || utilization > 100) {
      setFormError("Utilization must be between 0 and 100.");
      return;
    }

    const lat = form.latitude.trim() ? Number(form.latitude) : null;
    const lng = form.longitude.trim() ? Number(form.longitude) : null;
    if ((lat !== null && !Number.isFinite(lat)) || (lng !== null && !Number.isFinite(lng))) {
      setFormError("Latitude and longitude must be valid numbers.");
      return;
    }

    if (form.facility_type === "hub" && form.parent_hub_id.trim()) {
      setFormError("A hub cannot have a parent hub.");
      return;
    }

    setSubmitting(true);
    try {
      if (editingFacility) {
        const payload: WarehouseUpdateInput = {
          name: form.name.trim(),
          facility_type: form.facility_type,
          parent_hub_id:
            form.facility_type === "hub" ? null : form.parent_hub_id.trim() || null,
          city: form.city.trim(),
          state: form.state.trim(),
          country: form.country.trim() || "India",
          latitude: lat,
          longitude: lng,
          capacity_sqft: Math.round(capacity),
          current_utilization_pct: utilization,
          manager: form.manager.trim(),
          status: form.status,
          needs_review: false,
        };
        const updated = await api.updateWarehouse(editingFacility.id, payload);
        toast.success(`Updated facility "${updated.name}"`);
        setSelectedWarehouse(updated);
      } else {
        const payload: WarehouseCreateInput = {
          id: form.id.trim() || undefined,
          company_id: "comp_abc",
          name: form.name.trim(),
          facility_type: form.facility_type,
          parent_hub_id:
            form.facility_type === "hub" ? null : form.parent_hub_id.trim() || null,
          city: form.city.trim(),
          state: form.state.trim(),
          country: form.country.trim() || "India",
          latitude: lat,
          longitude: lng,
          capacity_sqft: Math.round(capacity),
          current_utilization_pct: utilization,
          manager: form.manager.trim(),
          status: form.status,
        };
        const created = await api.createWarehouse(payload);
        toast.success(`Registered ${created.facility_type} "${created.name}"`);
        setSelectedWarehouse(created);
      }
      setModalOpen(false);
      await loadWarehouses();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to save facility";
      setFormError(msg);
      toast.error(msg);
    } finally {
      setSubmitting(false);
    }
  };

  const confirmDelete = (wh: Warehouse, e: React.MouseEvent) => {
    e.stopPropagation();
    setDeleteTarget(wh);
    setDeleteConflictMsg(null);
  };

  const handleDelete = async (force: boolean) => {
    if (!deleteTarget) return;
    setDeleting(true);
    setDeleteConflictMsg(null);
    try {
      await api.deleteWarehouse(deleteTarget.id, force);
      toast.success(`Deleted facility "${deleteTarget.name}"`);
      if (selectedWarehouse?.id === deleteTarget.id) {
        setSelectedWarehouse(null);
      }
      setDeleteTarget(null);
      await loadWarehouses();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Delete failed";
      setDeleteConflictMsg(msg);
    } finally {
      setDeleting(false);
    }
  };

  const renderTypeBadge = (type: FacilityType) => {
    if (type === "hub") {
      return (
        <span className="inline-flex items-center gap-1 text-[10px] font-bold uppercase px-2 py-0.5 rounded-full bg-[#00adb5]/15 text-[#00adb5] border border-[#00adb5]/30">
          <Building2 className="size-3" /> Hub
        </span>
      );
    }
    if (type === "store") {
      return (
        <span className="inline-flex items-center gap-1 text-[10px] font-bold uppercase px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30">
          <Store className="size-3" /> Store
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-bold uppercase px-2 py-0.5 rounded-full bg-indigo-500/15 text-indigo-600 dark:text-indigo-400 border border-indigo-500/30">
        <WarehouseIcon className="size-3" /> Warehouse
      </span>
    );
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        {/* Header */}
        <div className="rounded-3xl border border-border/80 bg-gradient-to-r from-card via-card/90 to-card/70 p-6 sm:p-7 shadow-xs">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#00adb5]">
                <Building2 className="size-4" /> Multi-Facility Management
              </div>
              <h1 className="text-2xl font-extrabold tracking-tight text-foreground mt-1">
                Hubs, Stores & 3D Spatial Digital Twin
              </h1>
              <p className="text-xs sm:text-sm text-muted-foreground mt-1">
                Register distribution hubs and retail stores, assign parent hubs, and monitor facility capacity from persistent storage.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={openCreateModal}
                className="flex items-center gap-1.5 px-4 py-2 text-xs font-bold rounded-xl bg-[#00adb5] text-white hover:bg-[#00adb5]/90 transition-colors cursor-pointer"
              >
                <Plus className="size-3.5" /> Register Facility
              </button>
              <button
                onClick={loadWarehouses}
                className="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold rounded-xl border border-border bg-card hover:bg-muted/50 transition-colors cursor-pointer"
              >
                <RefreshCw className={`size-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
              </button>
            </div>
          </div>
        </div>

        {/* Offline / Error Banner */}
        {errorMsg && (
          <div className="rounded-2xl border border-rose-300 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/30 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex items-start gap-3">
              <WifiOff className="size-5 text-rose-600 dark:text-rose-400 shrink-0 mt-0.5" />
              <div>
                <h4 className="text-sm font-bold text-rose-900 dark:text-rose-200">
                  Live Backend Unavailable
                </h4>
                <p className="text-xs text-rose-700 dark:text-rose-300 mt-0.5">
                  {errorMsg}. Start the FastAPI backend to view and manage live facilities.
                </p>
              </div>
            </div>
            <button
              onClick={loadWarehouses}
              className="px-3 py-1.5 text-xs font-semibold rounded-xl border border-rose-300 dark:border-rose-800 bg-white dark:bg-rose-950 text-rose-800 dark:text-rose-200 hover:bg-rose-100 cursor-pointer shrink-0"
            >
              Retry Connection
            </button>
          </div>
        )}

        {/* 3D Interactive Warehouse Digital Twin */}
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-bold flex items-center gap-2">
              <Layers className="size-4 text-[#00adb5]" />
              3D Interactive Facility Twin:{" "}
              <span className="text-[#00adb5]">{selectedWarehouse?.name || "No facility selected"}</span>
            </h3>
            <span className="text-xs text-muted-foreground">Click and drag to rotate • Click bays to inspect</span>
          </div>
          <Warehouse3DScene warehouseName={selectedWarehouse?.name} />
        </div>

        {/* Facility Filter Tabs & Grid */}
        <div className="space-y-4">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              {(
                [
                  { key: "all", label: `All (${counts.all})` },
                  { key: "hub", label: `Hubs (${counts.hub})` },
                  { key: "store", label: `Stores (${counts.store})` },
                  { key: "warehouse", label: `Warehouses (${counts.warehouse})` },
                ] as { key: FilterTab; label: string }[]
              ).map((tab) => (
                <button
                  key={tab.key}
                  onClick={() => setActiveTab(tab.key)}
                  className={`px-3 py-1.5 text-xs font-semibold rounded-xl border transition-colors cursor-pointer ${
                    activeTab === tab.key
                      ? "bg-[#00adb5] text-white border-[#00adb5]"
                      : "bg-card text-muted-foreground border-border hover:text-foreground"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <div className="relative w-full md:w-64">
              <Search className="absolute left-3 top-2.5 size-4 text-muted-foreground" />
              <input
                type="text"
                placeholder="Search ID, name, or city..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="w-full pl-9 pr-3 py-1.5 text-xs rounded-xl border border-border bg-card focus:outline-none focus:ring-2 focus:ring-[#00adb5]"
              />
            </div>
          </div>

          {loading ? (
            <div className="rounded-2xl border border-border bg-card p-8 text-center text-xs text-muted-foreground">
              Loading facilities from API...
            </div>
          ) : filtered.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-border bg-card p-8 text-center space-y-2">
              <p className="text-sm font-semibold text-foreground">No facilities found</p>
              <p className="text-xs text-muted-foreground">
                {errorMsg
                  ? "Reconnect to the backend API and click Refresh."
                  : "Adjust your filter or register a new hub, store, or warehouse."}
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
              {filtered.map((wh) => {
                const isSelected = selectedWarehouse?.id === wh.id;
                const parentName = wh.parent_hub_id
                  ? hubNameById.get(wh.parent_hub_id) || wh.parent_hub_id
                  : null;
                return (
                  <div
                    key={wh.id}
                    onClick={() => setSelectedWarehouse(wh)}
                    className={`rounded-2xl border p-4 cursor-pointer transition-all ${
                      isSelected
                        ? "border-[#00adb5] bg-[#00adb5]/5 shadow-md ring-1 ring-[#00adb5]"
                        : "border-border/70 bg-card hover:border-[#00adb5]/50 hover:shadow-sm"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2 mb-2">
                      {renderTypeBadge(wh.facility_type)}
                      <div className="flex items-center gap-1">
                        <button
                          onClick={(e) => openEditModal(wh, e)}
                          title="Edit facility"
                          className="p-1 rounded-lg hover:bg-muted text-muted-foreground hover:text-foreground cursor-pointer"
                        >
                          <Edit3 className="size-3.5" />
                        </button>
                        <button
                          onClick={(e) => confirmDelete(wh, e)}
                          title="Delete facility"
                          className="p-1 rounded-lg hover:bg-rose-500/10 text-muted-foreground hover:text-rose-600 cursor-pointer"
                        >
                          <Trash2 className="size-3.5" />
                        </button>
                      </div>
                    </div>

                    <div className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
                      <MapPin className="size-3" /> {wh.city}, {wh.state}
                    </div>
                    <h4 className="text-sm font-bold text-foreground mt-1 mb-0.5">{wh.name}</h4>
                    <div className="text-[10px] font-mono text-muted-foreground mb-2">{wh.id}</div>

                    {wh.needs_review && (
                      <div className="mb-2 inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-600 dark:text-amber-400 border border-amber-500/30">
                        <AlertTriangle className="size-3" /> Needs Review
                      </div>
                    )}

                    {parentName && (
                      <div className="mb-2 text-[11px] text-muted-foreground bg-muted/60 rounded-lg px-2 py-1">
                        Parent Hub: <span className="font-semibold text-foreground">{parentName}</span>
                      </div>
                    )}

                    <div className="space-y-2 text-xs">
                      <div className="flex justify-between text-muted-foreground">
                        <span>Capacity:</span>
                        <span className="font-semibold text-foreground">{wh.capacity_sqft.toLocaleString()} sq ft</span>
                      </div>

                      <div>
                        <div className="flex justify-between text-muted-foreground mb-1">
                          <span>Utilization:</span>
                          <span className="font-bold text-foreground">{wh.current_utilization_pct}%</span>
                        </div>
                        <div className="w-full bg-muted rounded-full h-1.5 overflow-hidden">
                          <div
                            className={`h-full rounded-full ${
                              wh.current_utilization_pct > 85 ? "bg-amber-500" : "bg-[#00adb5]"
                            }`}
                            style={{ width: `${wh.current_utilization_pct}%` }}
                          />
                        </div>
                      </div>

                      <div className="flex justify-between text-muted-foreground pt-1">
                        <span>Manager:</span>
                        <span className="font-medium text-foreground">{wh.manager}</span>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Register / Edit Facility Modal */}
        {modalOpen && (
          <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
            <div className="w-full max-w-lg rounded-2xl border border-border bg-card p-6 shadow-2xl space-y-4 max-h-[90vh] overflow-y-auto">
              <div className="flex items-center justify-between border-b border-border pb-3">
                <h3 className="text-base font-bold">
                  {editingFacility ? `Edit Facility: ${editingFacility.name}` : "Register New Facility"}
                </h3>
                <button
                  onClick={() => setModalOpen(false)}
                  className="p-1 rounded-lg hover:bg-muted cursor-pointer"
                >
                  <X className="size-4" />
                </button>
              </div>

              {formError && (
                <div className="rounded-xl border border-rose-300 bg-rose-50 dark:bg-rose-950/30 p-3 text-xs text-rose-700 dark:text-rose-300">
                  {formError}
                </div>
              )}

              <form onSubmit={handleFormSubmit} className="space-y-3 text-xs">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="font-semibold block mb-1">Facility Type</label>
                    <select
                      value={form.facility_type}
                      onChange={(e) => {
                        const nextType = e.target.value as FacilityType;
                        setForm((prev) => ({
                          ...prev,
                          facility_type: nextType,
                          parent_hub_id: nextType === "hub" ? "" : prev.parent_hub_id,
                        }));
                      }}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    >
                      <option value="hub">Hub</option>
                      <option value="store">Store</option>
                      <option value="warehouse">Warehouse</option>
                    </select>
                  </div>

                  <div>
                    <label className="font-semibold block mb-1">
                      Facility ID {editingFacility ? "(locked)" : "(optional)"}
                    </label>
                    <input
                      type="text"
                      value={form.id}
                      disabled={Boolean(editingFacility)}
                      onChange={(e) => setForm({ ...form, id: e.target.value })}
                      placeholder="e.g. store_thane_west"
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background disabled:opacity-60 font-mono"
                    />
                  </div>
                </div>

                <div>
                  <label className="font-semibold block mb-1">Facility Name *</label>
                  <input
                    type="text"
                    required
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                    placeholder="e.g. Thane West Retail Store"
                    className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                  />
                </div>

                {form.facility_type !== "hub" && (
                  <div>
                    <label className="font-semibold block mb-1">
                      Parent Hub {form.facility_type === "store" ? "(Recommended)" : "(Optional)"}
                    </label>
                    <select
                      value={form.parent_hub_id}
                      onChange={(e) => setForm({ ...form, parent_hub_id: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    >
                      <option value="">None (Standalone)</option>
                      {hubs
                        .filter((h) => h.id !== editingFacility?.id)
                        .map((h) => (
                          <option key={h.id} value={h.id}>
                            {h.name} ({h.id})
                          </option>
                        ))}
                    </select>
                  </div>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div>
                    <label className="font-semibold block mb-1">City *</label>
                    <input
                      type="text"
                      required
                      value={form.city}
                      onChange={(e) => setForm({ ...form, city: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">State *</label>
                    <input
                      type="text"
                      required
                      value={form.state}
                      onChange={(e) => setForm({ ...form, state: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">Country</label>
                    <input
                      type="text"
                      value={form.country}
                      onChange={(e) => setForm({ ...form, country: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="font-semibold block mb-1">Latitude (optional)</label>
                    <input
                      type="number"
                      step="any"
                      value={form.latitude}
                      onChange={(e) => setForm({ ...form, latitude: e.target.value })}
                      placeholder="19.2183"
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">Longitude (optional)</label>
                    <input
                      type="number"
                      step="any"
                      value={form.longitude}
                      onChange={(e) => setForm({ ...form, longitude: e.target.value })}
                      placeholder="72.9781"
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div>
                    <label className="font-semibold block mb-1">Capacity (sq ft) *</label>
                    <input
                      type="number"
                      required
                      value={form.capacity_sqft}
                      onChange={(e) => setForm({ ...form, capacity_sqft: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">Utilization (%)</label>
                    <input
                      type="number"
                      step="0.1"
                      value={form.current_utilization_pct}
                      onChange={(e) => setForm({ ...form, current_utilization_pct: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">Manager *</label>
                    <input
                      type="text"
                      required
                      value={form.manager}
                      onChange={(e) => setForm({ ...form, manager: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                </div>

                <div className="flex justify-end gap-2 pt-3 border-t border-border">
                  <button
                    type="button"
                    onClick={() => setModalOpen(false)}
                    className="px-4 py-2 rounded-xl border border-border hover:bg-muted cursor-pointer"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={submitting}
                    className="px-4 py-2 rounded-xl bg-[#00adb5] text-white font-bold hover:bg-[#00adb5]/90 disabled:opacity-50 cursor-pointer"
                  >
                    {submitting ? "Saving..." : editingFacility ? "Save Changes" : "Register Facility"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* Delete Confirmation Modal */}
        {deleteTarget && (
          <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
            <div className="w-full max-w-md rounded-2xl border border-border bg-card p-6 shadow-2xl space-y-4">
              <h3 className="text-base font-bold text-foreground">Delete Facility</h3>
              <p className="text-xs text-muted-foreground">
                Are you sure you want to delete <span className="font-bold text-foreground">{deleteTarget.name}</span> ({deleteTarget.id})?
              </p>

              {deleteConflictMsg && (
                <div className="rounded-xl border border-amber-400 bg-amber-50 dark:bg-amber-950/30 p-3 text-xs text-amber-800 dark:text-amber-300 space-y-1">
                  <p className="font-semibold">Dependencies detected:</p>
                  <p>{deleteConflictMsg}</p>
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  onClick={() => setDeleteTarget(null)}
                  className="px-3.5 py-2 text-xs rounded-xl border border-border hover:bg-muted cursor-pointer"
                >
                  Cancel
                </button>
                {deleteConflictMsg ? (
                  <button
                    onClick={() => handleDelete(true)}
                    disabled={deleting}
                    className="px-3.5 py-2 text-xs font-bold rounded-xl bg-rose-600 text-white hover:bg-rose-700 disabled:opacity-50 cursor-pointer"
                  >
                    {deleting ? "Force Deleting..." : "Force Delete All Linked Data"}
                  </button>
                ) : (
                  <button
                    onClick={() => handleDelete(false)}
                    disabled={deleting}
                    className="px-3.5 py-2 text-xs font-bold rounded-xl bg-rose-600 text-white hover:bg-rose-700 disabled:opacity-50 cursor-pointer"
                  >
                    {deleting ? "Deleting..." : "Confirm Delete"}
                  </button>
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}
