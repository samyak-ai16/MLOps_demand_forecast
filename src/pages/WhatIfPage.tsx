import { useEffect, useMemo, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { DashboardLayout } from "@/components/DashboardLayout";
import { api, FacilityType, ProductItem, Warehouse, WhatIfResponse } from "@/lib/api";
import { FlaskConical, WifiOff } from "lucide-react";

export default function WhatIfPage() {
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [products, setProducts] = useState<ProductItem[]>([]);
  const [facilityType, setFacilityType] = useState<"all" | FacilityType>("all");
  const [warehouseId, setWarehouseId] = useState("all");
  const [productId, setProductId] = useState("");

  const [discount, setDiscount] = useState(0);
  const [priceChange, setPriceChange] = useState(0);
  const [marketingBoost, setMarketingBoost] = useState(0);
  const [promotion, setPromotion] = useState(false);
  const [holiday, setHoliday] = useState(false);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [simResult, setSimResult] = useState<WhatIfResponse | null>(null);
  const [sensitivityData, setSensitivityData] = useState<Array<{ scenario: string; demand: number }>>([]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    Promise.all([
      api.getWarehouses({ company_id: "comp_abc" }),
      api.getProducts({
        facility_type: facilityType !== "all" ? facilityType : undefined,
        warehouse_id: warehouseId !== "all" ? warehouseId : undefined,
      }),
    ])
      .then(([whList, prodList]) => {
        if (!active) return;
        setWarehouses(whList);
        setProducts(prodList);
        setProductId((prev) =>
          prev && prodList.some((p) => p.id === prev) ? prev : prodList[0]?.id || ""
        );
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load products for simulation");
        setProducts([]);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [facilityType, warehouseId]);

  const visibleWarehouses = useMemo(
    () =>
      facilityType === "all"
        ? warehouses
        : warehouses.filter((w) => w.facility_type === facilityType),
    [warehouses, facilityType]
  );

  useEffect(() => {
    if (!productId) {
      setSimResult(null);
      setSensitivityData([]);
      return;
    }
    let active = true;

    api
      .simulateWhatIf({
        product_id: productId,
        price_change_pct: priceChange,
        discount_pct: discount,
        marketing_boost_pct: marketingBoost,
        promotion,
        holiday_season: holiday,
        supply_delay_days: 0,
      })
      .then((res) => {
        if (active) setSimResult(res);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Simulation error");
      });

    // Compute sensitivity benchmarks via backend elasticity endpoint
    const scenarios = [
      { label: "Baseline", price_change_pct: 0, discount_pct: 0, promotion: false, holiday_season: false },
      { label: "10% Discount", price_change_pct: 0, discount_pct: 10, promotion: false, holiday_season: false },
      { label: "20% Discount", price_change_pct: 0, discount_pct: 20, promotion: false, holiday_season: false },
      { label: "Promotion", price_change_pct: 0, discount_pct: 0, promotion: true, holiday_season: false },
      { label: "Holiday + Promo", price_change_pct: 0, discount_pct: 0, promotion: true, holiday_season: true },
      { label: "Price +10%", price_change_pct: 10, discount_pct: 0, promotion: false, holiday_season: false },
    ];
    Promise.all(
      scenarios.map((s) =>
        api
          .simulateWhatIf({
            product_id: productId,
            price_change_pct: s.price_change_pct,
            discount_pct: s.discount_pct,
            marketing_boost_pct: 0,
            promotion: s.promotion,
            holiday_season: s.holiday_season,
            supply_delay_days: 0,
          })
          .then((r) => ({ scenario: s.label, demand: r.simulated_demand_7d }))
      )
    )
      .then((rows) => {
        if (active) setSensitivityData(rows);
      })
      .catch(console.error);

    return () => {
      active = false;
    };
  }, [productId, discount, priceChange, marketingBoost, promotion, holiday]);

  const chartData = simResult
    ? [
        { name: "Base 7d Demand", demand: simResult.base_demand_7d },
        { name: "Simulated 7d Demand", demand: simResult.simulated_demand_7d },
      ]
    : [];

  return (
    <DashboardLayout>
      <div className="space-y-6">
        <div>
          <h1 className="text-2xl font-bold">What-If Analysis</h1>
          <p className="text-muted-foreground text-sm mt-1">
            Simulate 7-day demand & revenue elasticity against persisted catalog SKUs via /api/whatif
          </p>
        </div>

        {error && (
          <div className="rounded-2xl border border-rose-300 bg-rose-50 dark:bg-rose-950/30 p-4 flex items-center gap-3 text-xs text-rose-800 dark:text-rose-200">
            <WifiOff className="size-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {loading ? (
          <div className="rounded-2xl border border-border bg-card p-8 text-center text-xs text-muted-foreground">
            Loading products and facilities...
          </div>
        ) : products.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-border bg-card p-8 text-center text-xs text-muted-foreground">
            No products available for the selected facility filter.
          </div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            {/* Controls */}
            <Card className="nb-card-static">
              <CardHeader className="pb-2">
                <CardTitle className="text-sm font-bold flex items-center gap-1.5">
                  <FlaskConical className="size-4" /> Scenario Parameters
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="text-xs font-bold mb-1 block">Facility Type</label>
                    <select
                      value={facilityType}
                      onChange={(e) => {
                        setFacilityType(e.target.value as "all" | FacilityType);
                        setWarehouseId("all");
                      }}
                      className="nb-select w-full bg-background px-2 py-1.5 text-xs"
                    >
                      <option value="all">All Types</option>
                      <option value="hub">Hubs</option>
                      <option value="store">Stores</option>
                      <option value="warehouse">Warehouses</option>
                    </select>
                  </div>
                  <div>
                    <label className="text-xs font-bold mb-1 block">Facility</label>
                    <select
                      value={warehouseId}
                      onChange={(e) => setWarehouseId(e.target.value)}
                      className="nb-select w-full bg-background px-2 py-1.5 text-xs"
                    >
                      <option value="all">All Facilities</option>
                      {visibleWarehouses.map((w) => (
                        <option key={w.id} value={w.id}>
                          {w.city} ({w.facility_type})
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div>
                  <label className="text-xs font-bold mb-1 block">Product</label>
                  <select
                    value={productId}
                    onChange={(e) => setProductId(e.target.value)}
                    className="nb-select w-full bg-background px-2 py-1.5 text-sm"
                  >
                    {products.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.sku})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-xs font-bold mb-1 block">Discount: {discount}%</label>
                  <input
                    type="range"
                    min={0}
                    max={50}
                    value={discount}
                    onChange={(e) => setDiscount(Number(e.target.value))}
                    className="w-full"
                  />
                </div>
                <div>
                  <label className="text-xs font-bold mb-1 block">
                    Price Change: {priceChange > 0 ? "+" : ""}
                    {priceChange}%
                  </label>
                  <input
                    type="range"
                    min={-30}
                    max={30}
                    value={priceChange}
                    onChange={(e) => setPriceChange(Number(e.target.value))}
                    className="w-full"
                  />
                </div>
                <div>
                  <label className="text-xs font-bold mb-1 block">Marketing Boost: +{marketingBoost}%</label>
                  <input
                    type="range"
                    min={0}
                    max={100}
                    value={marketingBoost}
                    onChange={(e) => setMarketingBoost(Number(e.target.value))}
                    className="w-full"
                  />
                </div>
                <div className="flex items-center gap-3">
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={promotion}
                      onChange={(e) => setPromotion(e.target.checked)}
                      className="accent-primary"
                    />
                    Promotion Active
                  </label>
                </div>
                <div className="flex items-center gap-3">
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={holiday}
                      onChange={(e) => setHoliday(e.target.checked)}
                      className="accent-primary"
                    />
                    Holiday Period
                  </label>
                </div>
              </CardContent>
            </Card>

            {/* Results */}
            <Card className="nb-card-static lg:col-span-2">
              <CardHeader className="pb-2">
                <CardTitle className="text-sm font-bold">
                  Simulation Results {simResult ? `• ${simResult.risk_assessment}` : ""}
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-4">
                {simResult && (
                  <>
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                      <div className="bg-muted p-3 border-2 border-border">
                        <div className="text-[10px] text-muted-foreground">Base 7d Demand</div>
                        <div className="text-xl font-bold">{simResult.base_demand_7d}</div>
                        <div className="text-[10px] text-muted-foreground">units</div>
                      </div>
                      <div className="bg-primary/10 p-3 border-2 border-border">
                        <div className="text-[10px] text-muted-foreground">Simulated 7d Demand</div>
                        <div className="text-xl font-bold text-primary">{simResult.simulated_demand_7d}</div>
                        <div className="text-[10px] text-muted-foreground">units</div>
                      </div>
                      <div
                        className={`p-3 border-2 border-border ${
                          simResult.demand_pct_change >= 0 ? "bg-green-100 dark:bg-green-950/30" : "bg-red-100 dark:bg-red-950/30"
                        }`}
                      >
                        <div className="text-[10px] text-muted-foreground">Expected Change</div>
                        <div
                          className={`text-xl font-bold ${
                            simResult.demand_pct_change >= 0 ? "text-green-700 dark:text-green-300" : "text-red-700 dark:text-red-300"
                          }`}
                        >
                          {simResult.demand_pct_change >= 0 ? "+" : ""}
                          {simResult.demand_pct_change}%
                        </div>
                      </div>
                      <div className="bg-muted p-3 border-2 border-border">
                        <div className="text-[10px] text-muted-foreground">Projected Revenue</div>
                        <div className="text-xl font-bold">
                          ₹{simResult.projected_revenue.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                        </div>
                      </div>
                    </div>

                    <ResponsiveContainer width="100%" height={200}>
                      <BarChart data={chartData}>
                        <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.06} />
                        <XAxis dataKey="name" tick={{ fontSize: 12 }} stroke="currentColor" strokeOpacity={0.4} />
                        <YAxis tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                        <Tooltip contentStyle={{ backgroundColor: "var(--card)", border: "1px solid var(--border)", borderRadius: "12px", fontSize: 12, padding: "8px 12px" }} />
                        <Bar dataKey="demand" fill="#818CF8" radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </>
                )}

                <h4 className="text-sm font-bold mt-4">Sensitivity Analysis</h4>
                <ResponsiveContainer width="100%" height={220}>
                  <BarChart data={sensitivityData} layout="vertical">
                    <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.06} />
                    <XAxis type="number" tick={{ fontSize: 10 }} stroke="currentColor" strokeOpacity={0.4} />
                    <YAxis dataKey="scenario" type="category" tick={{ fontSize: 9 }} width={120} stroke="currentColor" strokeOpacity={0.4} />
                    <Tooltip contentStyle={{ backgroundColor: "var(--card)", border: "1px solid var(--border)", borderRadius: "12px", fontSize: 12, padding: "8px 12px" }} />
                    <Bar dataKey="demand" fill="#A78BFA" radius={[0, 4, 4, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </CardContent>
            </Card>
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}
