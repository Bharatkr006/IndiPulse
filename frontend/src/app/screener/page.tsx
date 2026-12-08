"use client";

import React, { useEffect, useState } from "react";
import { Download, Columns3, RotateCcw } from "lucide-react";
import { apiFetch, getApiBase } from "@/lib/api";
import { IPOTableView, type IPOSummary } from "@/components/IPOTableView";
import { Badge, Card, CardHeader, ScoreBadge, VerdictBadge, formatINR } from "@/components/ui";

export default function ScreenerPage() {
  const [boardType, setBoardType] = useState("");
  const [status, setStatus] = useState("");
  const [sector, setSector] = useState("");
  const [minSizeCr, setMinSizeCr] = useState("");
  const [maxSizeCr, setMaxSizeCr] = useState("");
  const [minPrice, setMinPrice] = useState("");
  const [maxPrice, setMaxPrice] = useState("");
  const [maxOfsPct, setMaxOfsPct] = useState("");
  const [minRevGrowth, setMinRevGrowth] = useState("");
  const [riskLevel, setRiskLevel] = useState("");
  const [minScore, setMinScore] = useState("");
  const [minRoe, setMinRoe] = useState("");
  const [minPat, setMinPat] = useState("");
  const [maxDe, setMaxDe] = useState("");
  const [maxPe, setMaxPe] = useState("");
  const [minSub, setMinSub] = useState("");
  const [verdict, setVerdict] = useState("");
  const [sortBy, setSortBy] = useState("score");

  const [items, setItems] = useState<IPOSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [compareIds, setCompareIds] = useState<number[]>([]);
  const [compareData, setCompareData] = useState<IPOSummary[] | null>(null);

  const buildQuery = () => {
    const q = new URLSearchParams();
    if (boardType) q.set("board_type", boardType);
    if (status) q.set("status", status);
    if (sector) q.set("sector", sector);
    if (minSizeCr) q.set("min_size_cr", minSizeCr);
    if (maxSizeCr) q.set("max_size_cr", maxSizeCr);
    if (minPrice) q.set("min_price", minPrice);
    if (maxPrice) q.set("max_price", maxPrice);
    if (maxOfsPct) q.set("max_ofs_pct", maxOfsPct);
    if (minRevGrowth) q.set("min_rev_growth", minRevGrowth);
    if (riskLevel) q.set("risk_level", riskLevel);
    if (minScore) q.set("min_score", minScore);
    if (minRoe) q.set("min_roe", minRoe);
    if (minPat) q.set("min_pat_margin", minPat);
    if (maxDe) q.set("max_de", maxDe);
    if (maxPe) q.set("max_pe", maxPe);
    if (minSub) q.set("min_sub_x", minSub);
    if (verdict) q.set("verdict", verdict);
    q.set("sort_by", sortBy);
    return q.toString();
  };

  const runScreen = () => {
    setLoading(true);
    apiFetch<{ items: IPOSummary[] }>(`/screener?${buildQuery()}`)
      .then((res) => setItems(res.items || []))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    runScreen();
  }, [boardType, status, verdict, sortBy]);

  const toggleCompare = (id: number) => {
    setCompareIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : prev.length < 4 ? [...prev, id] : prev
    );
  };

  const handleCompare = async () => {
    if (compareIds.length < 2) return;
    const res = await apiFetch<{ items: IPOSummary[] }>(`/ipos/compare?ids=${compareIds.join(",")}`);
    setCompareData(res.items || []);
  };

  const resetFilters = () => {
    setBoardType("");
    setStatus("");
    setSector("");
    setMinSizeCr("");
    setMaxSizeCr("");
    setMinPrice("");
    setMaxPrice("");
    setMaxOfsPct("");
    setMinRevGrowth("");
    setRiskLevel("");
    setMinScore("");
    setMinRoe("");
    setMinPat("");
    setMaxDe("");
    setMaxPe("");
    setMinSub("");
    setVerdict("");
    setSortBy("score");
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">IPO Screener</h1>
          <p className="mt-0.5 text-xs text-slate-500">
            Filter Indian IPOs by framework score, fundamentals, valuation, subscription, and board classification
          </p>
        </div>
        <div className="flex items-center gap-2">
          {compareIds.length >= 2 && (
            <button
              onClick={handleCompare}
              className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700"
            >
              <Columns3 className="h-3.5 w-3.5" /> Compare ({compareIds.length})
            </button>
          )}
          <a
            href={`${getApiBase()}/screener?${buildQuery()}&export=csv`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <Download className="h-3.5 w-3.5" /> Export CSV
          </a>
        </div>
      </div>

      {/* Filter Bar */}
      <Card className="p-4">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4 lg:grid-cols-6 text-xs">
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Board</label>
            <select
              value={boardType}
              onChange={(e) => setBoardType(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">All Boards</option>
              <option value="MAINBOARD">Mainboard</option>
              <option value="SME">SME</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Status</label>
            <select
              value={status}
              onChange={(e) => setStatus(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">All Statuses</option>
              <option value="OPEN">Open</option>
              <option value="UPCOMING">Upcoming</option>
              <option value="CLOSED">Closed</option>
              <option value="LISTED">Listed</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">AI Verdict</label>
            <select
              value={verdict}
              onChange={(e) => setVerdict(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="">Any Verdict</option>
              <option value="APPLY">APPLY</option>
              <option value="APPLY WITH CAUTION">APPLY WITH CAUTION</option>
              <option value="WATCH">WATCH</option>
              <option value="AVOID">AVOID</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Sort By</label>
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5"
            >
              <option value="score">Overall Score</option>
              <option value="valuation">Valuation Score</option>
              <option value="financial_strength">Financial Strength</option>
              <option value="subscription">Subscription Demand</option>
              <option value="issue_size">Issue Size (Cr)</option>
              <option value="listing_gain">Listing Gain %</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Min Score</label>
            <input
              type="number"
              placeholder="e.g. 65"
              value={minScore}
              onChange={(e) => setMinScore(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Min Subscription (x)</label>
            <input
              type="number"
              placeholder="e.g. 5"
              value={minSub}
              onChange={(e) => setMinSub(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Min ROE %</label>
            <input
              type="number"
              placeholder="e.g. 15"
              value={minRoe}
              onChange={(e) => setMinRoe(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Min PAT Margin %</label>
            <input
              type="number"
              placeholder="e.g. 10"
              value={minPat}
              onChange={(e) => setMinPat(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Max Debt/Equity</label>
            <input
              type="number"
              step="0.1"
              placeholder="e.g. 0.4"
              value={maxDe}
              onChange={(e) => setMaxDe(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Max P/E</label>
            <input
              type="number"
              placeholder="e.g. 40"
              value={maxPe}
              onChange={(e) => setMaxPe(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Sector</label>
            <input
              type="text"
              placeholder="e.g. Pharmaceuticals"
              value={sector}
              onChange={(e) => setSector(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-200 px-2.5 py-1.5"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Min / Max Size (Cr)</label>
            <div className="mt-1 flex gap-1">
              <input type="number" placeholder="Min" value={minSizeCr} onChange={(e) => setMinSizeCr(e.target.value)} className="w-1/2 rounded-lg border border-slate-200 px-2 py-1.5" />
              <input type="number" placeholder="Max" value={maxSizeCr} onChange={(e) => setMaxSizeCr(e.target.value)} className="w-1/2 rounded-lg border border-slate-200 px-2 py-1.5" />
            </div>
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Price Band (₹)</label>
            <div className="mt-1 flex gap-1">
              <input type="number" placeholder="Min" value={minPrice} onChange={(e) => setMinPrice(e.target.value)} className="w-1/2 rounded-lg border border-slate-200 px-2 py-1.5" />
              <input type="number" placeholder="Max" value={maxPrice} onChange={(e) => setMaxPrice(e.target.value)} className="w-1/2 rounded-lg border border-slate-200 px-2 py-1.5" />
            </div>
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Max OFS %</label>
            <input type="number" placeholder="e.g. 50" value={maxOfsPct} onChange={(e) => setMaxOfsPct(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-2.5 py-1.5" />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Min Rev Growth %</label>
            <input type="number" placeholder="e.g. 15" value={minRevGrowth} onChange={(e) => setMinRevGrowth(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-2.5 py-1.5" />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-500">Risk Level</label>
            <select value={riskLevel} onChange={(e) => setRiskLevel(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5">
              <option value="">Any Risk</option>
              <option value="LOW">Low Risk Only</option>
              <option value="HIGH">Flagged Risks</option>
              <option value="OVERRIDE">Override Triggered</option>
            </select>
          </div>
          <div className="flex items-end gap-2">
            <button
              onClick={runScreen}
              className="flex-1 rounded-lg bg-slate-900 px-3 py-1.5 font-medium text-white hover:bg-slate-800"
            >
              Apply
            </button>
            <button
              onClick={resetFilters}
              className="rounded-lg border border-slate-200 p-1.5 text-slate-500 hover:bg-slate-100"
              title="Reset filters"
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </Card>

      {compareData && (
        <Card>
          <CardHeader
            title="Side-by-Side IPO Comparison"
            action={
              <button onClick={() => setCompareData(null)} className="text-xs text-slate-500 hover:text-slate-800">
                Close Comparison
              </button>
            }
          />
          <div className="overflow-x-auto p-4">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-2 pr-4">Metric</th>
                  {compareData.map((c) => (
                    <th key={c.id} className="px-3 py-2 font-semibold text-slate-900">
                      {c.company_name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 tabular-nums">
                <tr>
                  <td className="py-2 pr-4 font-medium text-slate-500">Board / Status</td>
                  {compareData.map((c) => (
                    <td key={c.id} className="px-3 py-2">
                      <Badge variant={c.board_type === "SME" ? "amber" : "navy"}>{c.board_type}</Badge> {c.status}
                    </td>
                  ))}
                </tr>
                <tr>
                  <td className="py-2 pr-4 font-medium text-slate-500">Score</td>
                  {compareData.map((c) => (
                    <td key={c.id} className="px-3 py-2">
                      <ScoreBadge score={c.score} classification={c.classification} />
                    </td>
                  ))}
                </tr>
                <tr>
                  <td className="py-2 pr-4 font-medium text-slate-500">Verdict</td>
                  {compareData.map((c) => (
                    <td key={c.id} className="px-3 py-2"><VerdictBadge verdict={c.ai_verdict} /></td>
                  ))}
                </tr>
                <tr>
                  <td className="py-2 pr-4 font-medium text-slate-500">Issue Size (Cr)</td>
                  {compareData.map((c) => (
                    <td key={c.id} className="px-3 py-2">{c.total_issue_size_cr ? formatINR(c.total_issue_size_cr, " Cr") : "—"}</td>
                  ))}
                </tr>
                <tr>
                  <td className="py-2 pr-4 font-medium text-slate-500">Official Sub (Total / QIB / Retail)</td>
                  {compareData.map((c) => (
                    <td key={c.id} className="px-3 py-2">
                      {c.latest_sub_total ?? "—"}x ({c.latest_sub_qib ?? "—"}x / {c.latest_sub_retail ?? "—"}x)
                    </td>
                  ))}
                </tr>
                <tr>
                  <td className="py-2 pr-4 font-medium text-slate-500">P/E / ROE / D-E</td>
                  {compareData.map((c) => (
                    <td key={c.id} className="px-3 py-2">
                      {c.pe_ratio ?? "—"}x | {c.roe_pct ?? "—"}% | {c.debt_to_equity ?? "—"}x
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <IPOTableView
        title={`Screened Results (${items.length})`}
        subtitle="Select checkboxes on up to 4 IPOs to compare side by side"
        items={items}
        loading={loading}
        compareIds={compareIds}
        onToggleCompare={toggleCompare}
      />
    </div>
  );
}
