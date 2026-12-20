import { useEffect, useMemo, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { DashboardLayout } from "@/components/DashboardLayout";
import { api, FacilityType, SalesAnalyticsResponse, Warehouse } from "@/lib/api";
import { RefreshCw, WifiOff } from "lucide-react";

const COLORS = ["#818CF8", "#F472B6", "#38BDF8", "#34D399", "#FBBF24", "#FB7185", "#A78BFA", "#F9A8D4"];

export default function SalesAnalyticsPage() {
  const [period, setPeriod] = useState<"daily" | "weekly" | "monthly">("monthly");
  const [facilityType, setFacilityType] = useState<"all" | FacilityType>("all");
  const [warehouseId, setWarehouseId] = useState("all");
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [analytics, setAnalytics] = useState<SalesAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.getWarehouses({ company_id: "comp_abc" }).then(setWarehouses).catch(console.error);
  }, []);

  const loadAnalytics = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getSalesAnalytics({
        company_id: "comp_abc",
        facility_type: facilityType !== "all" ? facilityType : undefined,
        warehouse_id: warehouseId !== "all" ? warehouseId : undefined,
        days: 60,
      });
      setAnalytics(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load sales analytics");
      setAnalytics(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAnalytics();
  }, [facilityType, warehouseId]);

  const visibleWarehouses = useMemo(
    () =>
      facilityType === "all"
        ? warehouses
        : warehouses.filter((w) => w.facility_type === facilityType),
    [warehouses, facilityType]
  );

  const chartData = useMemo(() => {
    if (!analytics) return [];
    if (period === "monthly") return analytics.monthly_sales;
    if (period === "daily") return analytics.daily_sales;

    // Weekly aggregation from daily_sales
    const weeks = new Map<string, { sales: number; revenue: number }>();
    analytics.daily_sales.forEach((d) => {
      const dt = new Date(d.label);
      if (Number.isNaN(dt.getTime())) return;
      dt.setDate(dt.getDate() - dt.getDay());
      const key = dt.toISOString().slice(0, 10);
      const curr = weeks.get(key) || { sales: 0, revenue: 0 };
      curr.sales += d.sales;
      curr.revenue += d.revenue;
      weeks.set(key, curr);
    });
    return Array.from(weeks.entries()).map(([label, v]) => ({
      label,
      sales: v.sales,
      revenue: Math.round(v.revenue * 100) / 100,
    }));
  }, [analytics, period]);

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold">Sales Analytics</h1>
            <p className="text-muted-foreground text-sm mt-1">
              Aggregated revenue, volume, facility, and YoY metrics from persisted daily_sales
            </p>
          </div>
          <div className="flex flex-wrap gap-2 items-center">
            <select
              value={facilityType}
              onChange={(e) => {
                setFacilityType(e.target.value as "all" | FacilityType);
                setWarehouseId("all");
              }}
              className="nb-select bg-background px-2.5 py-1.5 text-xs"
            >
              <option value="all">All Facility Types</option>
              <option value="hub">Hubs</option>
              <option value="store">Stores</option>
              <option value="warehouse">Warehouses</option>
            </select>
            <select
              value={warehouseId}
              onChange={(e) => setWarehouseId(e.target.value)}
              className="nb-select bg-background px-2.5 py-1.5 text-xs"
            >
              <option value="all">All Facilities</option>
              {visibleWarehouses.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name} ({w.facility_type})
                </option>
              ))}
            </select>
            <button
              onClick={loadAnalytics}
              className="nb-btn bg-card px-3 py-1.5 text-xs flex items-center gap-1 cursor-pointer"
            >
              <RefreshCw className={`size-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
            </button>
          </div>
        </div>

        {error && (
          <div className="rounded-2xl border border-rose-300 bg-rose-50 dark:bg-rose-950/30 p-4 flex items-center gap-3 text-xs text-rose-800 dark:text-rose-200">
            <WifiOff className="size-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Period filter */}
        <div className="flex gap-1">
          {(["daily", "weekly", "monthly"] as const).map((p) => (
            <button
              key={p}
              onClick={() => setPeriod(p)}
              className={`nb-btn px-4 py-1.5 text-sm cursor-pointer ${
                period === p ? "bg-primary text-primary-foreground" : "bg-card"
              }`}
            >
              {p.charAt(0).toUpperCase() + p.slice(1)}
            </button>
          ))}
        </div>

        {loading ? (
          <div className="rounded-2xl border border-border bg-card p-8 text-center text-xs text-muted-foreground">
            Computing analytics from persisted daily sales...
          </div>
        ) : !analytics || analytics.total_units === 0 ? (
          <div className="rounded-2xl border border-dashed border-border bg-card p-8 text-center text-xs text-muted-foreground">
            {error
              ? "Backend unavailable."
              : "No historical sales records match this facility selection."}
          </div>
        ) : (
          <>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <Card className="nb-card-static">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm font-bold">Sales Trend ({period})</CardTitle>
                </CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={280}>
                    <BarChart data={chartData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.06} />
                      <XAxis dataKey="label" tick={{ fontSize: 8 }} interval={period === "daily" ? 5 : 0} stroke="currentColor" strokeOpacity={0.4} />
                      <YAxis tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                      <Tooltip contentStyle={{ backgroundColor: "var(--card)", border: "1px solid var(--border)", borderRadius: "12px", fontSize: 12, padding: "8px 12px" }} />
                      <Bar dataKey="sales" fill="#818CF8" radius={[4, 4, 0, 0]} name="Units Sold" />
                    </BarChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>

              <Card className="nb-card-static">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm font-bold">Revenue Trend ({period})</CardTitle>
                </CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={280}>
                    <LineChart data={chartData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.06} />
                      <XAxis dataKey="label" tick={{ fontSize: 8 }} interval={period === "daily" ? 5 : 0} stroke="currentColor" strokeOpacity={0.4} />
                      <YAxis tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                      <Tooltip contentStyle={{ backgroundColor: "var(--card)", border: "1px solid var(--border)", borderRadius: "12px", fontSize: 12, padding: "8px 12px" }} />
                      <Line type="monotone" dataKey="revenue" stroke="#A78BFA" strokeWidth={2} dot={false} name="Revenue (₹)" />
                    </LineChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <Card className="nb-card-static">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm font-bold">Category Performance</CardTitle>
                </CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={280}>
                    <PieChart>
                      <Pie
                        data={analytics.category_performance}
                        dataKey="revenue"
                        nameKey="category"
                        cx="50%"
                        cy="50%"
                        outerRadius={100}
                        label={({ category, percent }) => `${category} ${(percent * 100).toFixed(0)}%`}
                      >
                        {analytics.category_performance.map((_, i) => (
                          <Cell key={i} fill={COLORS[i % COLORS.length]} stroke="var(--card)" strokeWidth={2} />
                        ))}
                      </Pie>
                      <Tooltip contentStyle={{ backgroundColor: "var(--card)", border: "1px solid var(--border)", borderRadius: "12px", fontSize: 12, padding: "8px 12px" }} />
                    </PieChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>

              <Card className="nb-card-static">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm font-bold">Facility-wise Revenue</CardTitle>
                </CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={280}>
                    <BarChart data={analytics.facility_performance} layout="vertical">
                      <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.06} />
                      <XAxis type="number" tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                      <YAxis dataKey="facility_name" type="category" tick={{ fontSize: 9 }} width={140} stroke="currentColor" strokeOpacity={0.4} />
                      <Tooltip contentStyle={{ backgroundColor: "var(--card)", border: "1px solid var(--border)", borderRadius: "12px", fontSize: 12, padding: "8px 12px" }} />
                      <Bar dataKey="revenue" fill="#38BDF8" radius={[0, 4, 4, 0]} name="Revenue (₹)" />
                    </BarChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <Card className="nb-card-static">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm font-bold">Top Selling Products</CardTitle>
                </CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={300}>
                    <BarChart data={analytics.top_products}>
                      <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.06} />
                      <XAxis dataKey="name" tick={{ fontSize: 8 }} angle={-30} textAnchor="end" height={60} stroke="currentColor" strokeOpacity={0.4} />
                      <YAxis tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                      <Tooltip contentStyle={{ backgroundColor: "var(--card)", border: "1px solid var(--border)", borderRadius: "12px", fontSize: 12, padding: "8px 12px" }} />
                      <Bar dataKey="revenue" fill="#34D399" radius={[4, 4, 0, 0]} name="Revenue (₹)" />
                    </BarChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>

              <Card className="nb-card-static">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm font-bold">Year-over-Year Revenue</CardTitle>
                </CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={300}>
                    <LineChart data={analytics.yoy_comparison}>
                      <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.06} />
                      <XAxis dataKey="month" tick={{ fontSize: 9 }} stroke="currentColor" strokeOpacity={0.4} />
                      <YAxis tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                      <Tooltip contentStyle={{ backgroundColor: "var(--card)", border: "1px solid var(--border)", borderRadius: "12px", fontSize: 12, padding: "8px 12px" }} />
                      <Legend />
                      <Line type="monotone" dataKey="this_year" stroke="#818CF8" strokeWidth={2} dot={false} name="Latest Year" />
                      <Line type="monotone" dataKey="last_year" stroke="#CBD5E1" strokeWidth={2} dot={false} strokeDasharray="5 5" name="Prior Year" />
                    </LineChart>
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
