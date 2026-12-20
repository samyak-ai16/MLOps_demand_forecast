import React, { useEffect, useMemo, useState } from "react";
import { Card } from "@/components/ui/card";
import { DashboardLayout } from "@/components/DashboardLayout";
import { api, FacilityType, ProductItem, Warehouse } from "@/lib/api";
import {
  ChevronLeft,
  ChevronRight,
  Edit,
  Minus,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  TrendingDown,
  TrendingUp,
  WifiOff,
  X,
} from "lucide-react";
import { useSearchParams } from "react-router";
import { toast } from "sonner";

type SortKey = "id" | "name" | "category" | "current_inventory" | "predicted_demand_7d" | "unit_price";

interface ProductFormState {
  id: string;
  warehouse_id: string;
  name: string;
  category: string;
  brand: string;
  sku: string;
  unit_price: string;
  cost_price: string;
  supplier: string;
  current_inventory: string;
  minimum_stock: string;
  maximum_stock: string;
  lead_time_days: string;
}

const EMPTY_PRODUCT_FORM: ProductFormState = {
  id: "",
  warehouse_id: "",
  name: "",
  category: "FMCG",
  brand: "",
  sku: "",
  unit_price: "499",
  cost_price: "320",
  supplier: "",
  current_inventory: "120",
  minimum_stock: "25",
  maximum_stock: "500",
  lead_time_days: "5",
};

export default function ProductsPage() {
  const [searchParams] = useSearchParams();
  const [products, setProducts] = useState<ProductItem[]>([]);
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [search, setSearch] = useState(() => searchParams.get("search") || "");
  const [facilityType, setFacilityType] = useState<"all" | FacilityType>("all");
  const [warehouseId, setWarehouseId] = useState("all");
  const [catFilter, setCatFilter] = useState("all");
  const [sortKey, setSortKey] = useState<SortKey>("id");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Add/Edit modal
  const [modalOpen, setModalOpen] = useState(false);
  const [editingProd, setEditingProd] = useState<ProductItem | null>(null);
  const [form, setForm] = useState<ProductFormState>(EMPTY_PRODUCT_FORM);
  const [submitting, setSubmitting] = useState(false);

  const perPage = 10;

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      const [whList, prodList] = await Promise.all([
        api.getWarehouses({ company_id: "comp_abc" }),
        api.getProducts({
          facility_type: facilityType !== "all" ? facilityType : undefined,
          warehouse_id: warehouseId !== "all" ? warehouseId : undefined,
          category: catFilter !== "all" ? catFilter : undefined,
        }),
      ]);
      setWarehouses(whList);
      setProducts(prodList);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load products");
      setProducts([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [facilityType, warehouseId, catFilter]);

  const whMap = useMemo(() => {
    const map = new Map<string, Warehouse>();
    warehouses.forEach((w) => map.set(w.id, w));
    return map;
  }, [warehouses]);

  const visibleWarehouses = useMemo(
    () =>
      facilityType === "all"
        ? warehouses
        : warehouses.filter((w) => w.facility_type === facilityType),
    [warehouses, facilityType]
  );

  const cats = useMemo(() => [...new Set(products.map((p) => p.category))].sort(), [products]);

  const filtered = useMemo(() => {
    const list = products.filter((p) => {
      if (!search.trim()) return true;
      const q = search.toLowerCase();
      return (
        p.name.toLowerCase().includes(q) ||
        p.id.toLowerCase().includes(q) ||
        p.sku.toLowerCase().includes(q) ||
        p.brand.toLowerCase().includes(q)
      );
    });

    return [...list].sort((a, b) => {
      const va = a[sortKey] ?? "";
      const vb = b[sortKey] ?? "";
      if (typeof va === "string") {
        return sortDir === "asc" ? va.localeCompare(String(vb)) : String(vb).localeCompare(va);
      }
      return sortDir === "asc" ? Number(va) - Number(vb) : Number(vb) - Number(va);
    });
  }, [products, search, sortKey, sortDir]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / perPage));
  const pageData = filtered.slice((page - 1) * perPage, page * perPage);

  const handleSort = (key: SortKey) => {
    if (sortKey === key) setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    else {
      setSortKey(key);
      setSortDir("asc");
    }
  };

  const SortIcon = ({ col }: { col: SortKey }) => {
    if (sortKey !== col) return null;
    return sortDir === "asc" ? <span className="ml-0.5">↑</span> : <span className="ml-0.5">↓</span>;
  };

  const openCreateModal = () => {
    setEditingProd(null);
    setForm({
      ...EMPTY_PRODUCT_FORM,
      warehouse_id: visibleWarehouses[0]?.id || warehouses[0]?.id || "",
    });
    setModalOpen(true);
  };

  const openEditModal = (p: ProductItem) => {
    setEditingProd(p);
    setForm({
      id: p.id,
      warehouse_id: p.warehouse_id,
      name: p.name,
      category: p.category,
      brand: p.brand,
      sku: p.sku,
      unit_price: String(p.unit_price),
      cost_price: String(p.cost_price),
      supplier: p.supplier,
      current_inventory: String(p.current_inventory),
      minimum_stock: String(p.minimum_stock),
      maximum_stock: String(p.maximum_stock),
      lead_time_days: String(p.lead_time_days),
    });
    setModalOpen(true);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const payload: Partial<ProductItem> = {
        id: form.id.trim() || undefined,
        company_id: "comp_abc",
        warehouse_id: form.warehouse_id,
        name: form.name.trim(),
        category: form.category.trim(),
        brand: form.brand.trim(),
        sku: form.sku.trim(),
        unit_price: Number(form.unit_price),
        cost_price: Number(form.cost_price),
        supplier: form.supplier.trim(),
        current_inventory: Number(form.current_inventory),
        minimum_stock: Number(form.minimum_stock),
        maximum_stock: Number(form.maximum_stock),
        lead_time_days: Number(form.lead_time_days),
      };
      if (editingProd) {
        await api.updateProduct(editingProd.id, payload);
        toast.success(`Updated "${form.name}"`);
      } else {
        await api.createProduct(payload);
        toast.success(`Added "${form.name}"`);
      }
      setModalOpen(false);
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Failed to save product");
    } finally {
      setSubmitting(false);
    }
  };

  const handleDelete = async (p: ProductItem) => {
    try {
      await api.deleteProduct(p.id);
      toast.success(`Deleted "${p.name}"`);
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Delete failed");
    }
  };

  const getStatus = (p: ProductItem) => {
    if (p.current_inventory <= p.minimum_stock) return "critical";
    if (p.current_inventory <= p.minimum_stock * 1.4) return "warning";
    return "healthy";
  };

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex items-center justify-between flex-wrap gap-4">
          <div>
            <h1 className="text-2xl font-bold">Product Management</h1>
            <p className="text-muted-foreground text-sm mt-1">
              {filtered.length} persisted SKU(s) tracked across facilities
            </p>
          </div>
          <div className="flex gap-2">
            <button
              onClick={loadData}
              className="nb-btn bg-card px-3 py-1.5 text-sm flex items-center gap-1.5 cursor-pointer"
            >
              <RefreshCw className={`size-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
            </button>
            <button
              onClick={openCreateModal}
              disabled={warehouses.length === 0}
              className="nb-btn bg-primary text-primary-foreground px-4 py-1.5 text-sm flex items-center gap-1.5 disabled:opacity-50 cursor-pointer"
            >
              <Plus className="size-3.5" /> Add Product
            </button>
          </div>
        </div>

        {error && (
          <div className="rounded-2xl border border-rose-300 bg-rose-50 dark:bg-rose-950/30 p-4 flex items-center gap-3 text-xs text-rose-800 dark:text-rose-200">
            <WifiOff className="size-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Filters */}
        <div className="flex flex-wrap gap-2 items-center">
          <div className="relative flex-1 min-w-[200px] max-w-sm">
            <Search className="absolute left-2 top-1/2 -translate-y-1/2 size-4 text-muted-foreground" />
            <input
              type="text"
              placeholder="Search products, SKU, brand..."
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              className="nb-input w-full pl-8 pr-3 py-1.5 text-sm bg-background"
            />
          </div>
          <select
            value={facilityType}
            onChange={(e) => {
              setFacilityType(e.target.value as "all" | FacilityType);
              setWarehouseId("all");
              setPage(1);
            }}
            className="nb-select bg-background px-2 py-1.5 text-sm"
          >
            <option value="all">All Facility Types</option>
            <option value="hub">Hubs</option>
            <option value="store">Stores</option>
            <option value="warehouse">Warehouses</option>
          </select>
          <select
            value={warehouseId}
            onChange={(e) => {
              setWarehouseId(e.target.value);
              setPage(1);
            }}
            className="nb-select bg-background px-2 py-1.5 text-sm"
          >
            <option value="all">All Facilities</option>
            {visibleWarehouses.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name} ({w.facility_type})
              </option>
            ))}
          </select>
          <select
            value={catFilter}
            onChange={(e) => {
              setCatFilter(e.target.value);
              setPage(1);
            }}
            className="nb-select bg-background px-2 py-1.5 text-sm"
          >
            <option value="all">All Categories</option>
            {cats.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
        </div>

        {/* Table */}
        <Card className="nb-card-static overflow-x-auto">
          {loading ? (
            <div className="p-8 text-center text-xs text-muted-foreground">Loading persisted products...</div>
          ) : pageData.length === 0 ? (
            <div className="p-8 text-center text-xs text-muted-foreground">
              {error ? "Backend unavailable." : "No products match the current filters."}
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b-2 border-border bg-muted">
                  {[
                    { key: "id" as SortKey, label: "SKU / ID" },
                    { key: "name" as SortKey, label: "Product Name" },
                    { key: "category" as SortKey, label: "Category" },
                    { key: "current_inventory" as SortKey, label: "Stock" },
                    { key: "predicted_demand_7d" as SortKey, label: "7d Demand" },
                    { key: "unit_price" as SortKey, label: "Unit Price" },
                  ].map((col) => (
                    <th
                      key={col.key}
                      className="px-3 py-2 text-left font-bold cursor-pointer hover:bg-muted-foreground/10 select-none whitespace-nowrap"
                      onClick={() => handleSort(col.key)}
                    >
                      {col.label}
                      <SortIcon col={col.key} />
                    </th>
                  ))}
                  <th className="px-3 py-2 text-left font-bold whitespace-nowrap">Facility</th>
                  <th className="px-3 py-2 text-left font-bold whitespace-nowrap">Trend</th>
                  <th className="px-3 py-2 text-left font-bold whitespace-nowrap">Status</th>
                  <th className="px-3 py-2 text-left font-bold whitespace-nowrap">Actions</th>
                </tr>
              </thead>
              <tbody>
                {pageData.map((p) => {
                  const wh = whMap.get(p.warehouse_id);
                  const status = getStatus(p);
                  return (
                    <tr key={p.id} className="border-b border-border hover:bg-muted/50">
                      <td className="px-3 py-2 font-mono text-xs font-bold">
                        <div>{p.sku}</div>
                        <div className="text-[10px] text-muted-foreground font-normal">{p.id}</div>
                      </td>
                      <td className="px-3 py-2 font-medium">{p.name}</td>
                      <td className="px-3 py-2">
                        <span className="nb-badge bg-muted text-xs">{p.category}</span>
                      </td>
                      <td className="px-3 py-2 font-mono">{p.current_inventory}</td>
                      <td className="px-3 py-2 font-mono">{p.predicted_demand_7d ?? 0}</td>
                      <td className="px-3 py-2 font-mono">₹{p.unit_price.toLocaleString()}</td>
                      <td className="px-3 py-2 text-xs">
                        {wh ? `${wh.city} (${wh.facility_type})` : p.warehouse_id}
                      </td>
                      <td className="px-3 py-2">
                        {p.demand_trend === "up" && <TrendingUp className="size-4 text-green-600" />}
                        {p.demand_trend === "down" && <TrendingDown className="size-4 text-red-600" />}
                        {(!p.demand_trend || p.demand_trend === "stable") && (
                          <Minus className="size-4 text-muted-foreground" />
                        )}
                      </td>
                      <td className="px-3 py-2">
                        <span
                          className={`nb-badge text-[10px] px-1.5 py-0.5 ${
                            status === "healthy"
                              ? "bg-green-100 text-green-800"
                              : status === "warning"
                              ? "bg-yellow-100 text-yellow-800"
                              : "bg-red-100 text-red-800"
                          }`}
                        >
                          {status}
                        </span>
                      </td>
                      <td className="px-3 py-2">
                        <div className="flex gap-1">
                          <button
                            onClick={() => openEditModal(p)}
                            title="Edit product"
                            className="p-1 hover:bg-muted rounded cursor-pointer"
                          >
                            <Edit className="size-3.5" />
                          </button>
                          <button
                            onClick={() => handleDelete(p)}
                            title="Delete product"
                            className="p-1 hover:bg-muted rounded text-destructive cursor-pointer"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </Card>

        {/* Pagination */}
        <div className="flex items-center justify-between">
          <span className="text-xs text-muted-foreground">
            Showing {filtered.length === 0 ? 0 : (page - 1) * perPage + 1}–
            {Math.min(page * perPage, filtered.length)} of {filtered.length}
          </span>
          <div className="flex gap-1">
            <button
              disabled={page === 1}
              onClick={() => setPage(page - 1)}
              className="nb-btn bg-card p-1.5 disabled:opacity-40 cursor-pointer"
            >
              <ChevronLeft className="size-4" />
            </button>
            <span className="nb-badge bg-muted px-3 py-1 text-xs">
              {page}/{totalPages}
            </span>
            <button
              disabled={page >= totalPages}
              onClick={() => setPage(page + 1)}
              className="nb-btn bg-card p-1.5 disabled:opacity-40 cursor-pointer"
            >
              <ChevronRight className="size-4" />
            </button>
          </div>
        </div>

        {/* Add/Edit Product Modal */}
        {modalOpen && (
          <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
            <div className="w-full max-w-lg rounded-2xl border border-border bg-card p-6 shadow-2xl space-y-4 max-h-[90vh] overflow-y-auto">
              <div className="flex items-center justify-between border-b border-border pb-3">
                <h3 className="text-base font-bold">
                  {editingProd ? `Edit ${editingProd.name}` : "Add New Product"}
                </h3>
                <button onClick={() => setModalOpen(false)} className="p-1 rounded-lg hover:bg-muted cursor-pointer">
                  <X className="size-4" />
                </button>
              </div>
              <form onSubmit={handleSubmit} className="space-y-3 text-xs">
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="font-semibold block mb-1">Facility *</label>
                    <select
                      required
                      value={form.warehouse_id}
                      onChange={(e) => setForm({ ...form, warehouse_id: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    >
                      {warehouses.map((w) => (
                        <option key={w.id} value={w.id}>
                          {w.name} ({w.facility_type})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">SKU *</label>
                    <input
                      required
                      value={form.sku}
                      onChange={(e) => setForm({ ...form, sku: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background font-mono"
                    />
                  </div>
                </div>
                <div>
                  <label className="font-semibold block mb-1">Name *</label>
                  <input
                    required
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                    className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                  />
                </div>
                <div className="grid grid-cols-3 gap-3">
                  <div>
                    <label className="font-semibold block mb-1">Category *</label>
                    <input
                      required
                      value={form.category}
                      onChange={(e) => setForm({ ...form, category: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">Brand *</label>
                    <input
                      required
                      value={form.brand}
                      onChange={(e) => setForm({ ...form, brand: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">Supplier *</label>
                    <input
                      required
                      value={form.supplier}
                      onChange={(e) => setForm({ ...form, supplier: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="font-semibold block mb-1">Unit Price *</label>
                    <input
                      type="number"
                      step="0.01"
                      required
                      value={form.unit_price}
                      onChange={(e) => setForm({ ...form, unit_price: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">Cost Price *</label>
                    <input
                      type="number"
                      step="0.01"
                      required
                      value={form.cost_price}
                      onChange={(e) => setForm({ ...form, cost_price: e.target.value })}
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                </div>
                <div className="grid grid-cols-4 gap-2">
                  <div>
                    <label className="font-semibold block mb-1">Stock</label>
                    <input
                      type="number"
                      required
                      value={form.current_inventory}
                      onChange={(e) => setForm({ ...form, current_inventory: e.target.value })}
                      className="w-full px-2 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">Min</label>
                    <input
                      type="number"
                      required
                      value={form.minimum_stock}
                      onChange={(e) => setForm({ ...form, minimum_stock: e.target.value })}
                      className="w-full px-2 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">Max</label>
                    <input
                      type="number"
                      required
                      value={form.maximum_stock}
                      onChange={(e) => setForm({ ...form, maximum_stock: e.target.value })}
                      className="w-full px-2 py-2 rounded-xl border border-border bg-background"
                    />
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">Lead (d)</label>
                    <input
                      type="number"
                      required
                      value={form.lead_time_days}
                      onChange={(e) => setForm({ ...form, lead_time_days: e.target.value })}
                      className="w-full px-2 py-2 rounded-xl border border-border bg-background"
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
                    {submitting ? "Saving..." : editingProd ? "Save Changes" : "Create Product"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}
