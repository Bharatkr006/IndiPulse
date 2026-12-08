"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { RefreshCw } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { Badge, Card, CardHeader, StatCard, formatINR, formatPct } from "@/components/ui";

export default function HistoricalPage() {
  const [data, setData] = useState<{ items: any[]; summary: any }>({ items: [], summary: {} });
  const [board, setBoard] = useState("");
  const [regime, setRegime] = useState("");
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);

  const load = () => {
    setLoading(true);
    const q = new URLSearchParams();
    if (board) q.set("board_type", board);
    if (regime) q.set("regime", regime);
    apiFetch<{ items: any[]; summary: any }>(`/historical?${q.toString()}`)
      .then(setData)
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, [board, regime]);

  const handleSyncHistorical = async () => {
    setSyncing(true);
    try {
      await apiFetch("/pipeline/sync-historical?limit=80", { method: "POST" });
      load();
    } finally {
      setSyncing(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">Historical IPO Performance</h1>
          <p className="mt-0.5 text-xs text-slate-500">
            Verified listing-day, 5-day, 30-day, and 90-day outcomes with pre-listing market regimes
          </p>
        </div>
        <button
          onClick={handleSyncHistorical}
          disabled={syncing}
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} />
          {syncing ? "Syncing NSE + Yahoo..." : "Sync More Historical IPOs"}
        </button>
      </div>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <StatCard label="Verified Listed IPOs" value={data.summary?.total ?? 0} accent="slate" />
        <StatCard
          label="Positive Listing Rate"
          value={data.summary?.positive_listing_rate_pct !== null && data.summary?.positive_listing_rate_pct !== undefined ? `${data.summary.positive_listing_rate_pct}%` : "—"}
          accent="green"
        />
        <StatCard label="Avg Listing Return" value={formatPct(data.summary?.avg_listing_gain_pct)} accent="blue" />
        <StatCard label="Median Listing Return" value={formatPct(data.summary?.median_listing_gain_pct)} accent="amber" />
      </div>

      <Card>
        <CardHeader
          title="Historical IPO Ledger"
          action={
            <div className="flex gap-2 text-xs">
              <select
                value={board}
                onChange={(e) => setBoard(e.target.value)}
                className="rounded-lg border border-slate-200 px-2.5 py-1"
              >
                <option value="">All Boards</option>
                <option value="MAINBOARD">Mainboard</option>
                <option value="SME">SME</option>
              </select>
              <select
                value={regime}
                onChange={(e) => setRegime(e.target.value)}
                className="rounded-lg border border-slate-200 px-2.5 py-1"
              >
                <option value="">All Regimes</option>
                <option value="BULLISH">Bullish</option>
                <option value="SIDEWAYS">Sideways</option>
                <option value="BEARISH">Bearish</option>
              </select>
            </div>
          }
        />
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50/70 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-4 py-3">Company / Symbol</th>
                <th className="px-3 py-3">Board / Sector</th>
                <th className="px-3 py-3">Listing Date</th>
                <th className="px-3 py-3 text-right">Issue</th>
                <th className="px-3 py-3 text-right">Day-1 Close</th>
                <th className="px-3 py-3 text-right">Listing Gain</th>
                <th className="px-3 py-3 text-right">5D Return</th>
                <th className="px-3 py-3 text-right">30D Return</th>
                <th className="px-3 py-3">Pre-List Regime</th>
                <th className="px-4 py-3 text-right">Score</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 tabular-nums">
              {loading ? (
                <tr><td colSpan={10} className="p-8 text-center text-slate-400">Loading historical data...</td></tr>
              ) : (
                data.items.map((row) => (
                  <tr key={row.ipo_id} className="hover:bg-slate-50">
                    <td className="px-4 py-2.5">
                      <Link href={`/ipos/${row.ipo_id}`} className="font-semibold text-slate-900 hover:text-blue-700">
                        {row.company_name}
                      </Link>
                      <div className="font-mono text-[11px] text-slate-500">{row.symbol}</div>
                    </td>
                    <td className="px-3 py-2.5">
                      <Badge variant={row.board_type === "SME" ? "amber" : "navy"}>{row.board_type}</Badge>
                      <div className="mt-0.5 text-[11px] text-slate-500">{row.sector || "Unclassified"}</div>
                    </td>
                    <td className="px-3 py-2.5 text-slate-600">{row.listing_date}</td>
                    <td className="px-3 py-2.5 text-right">{formatINR(row.issue_price)}</td>
                    <td className="px-3 py-2.5 text-right">{formatINR(row.listing_close_price)}</td>
                    <td className={`px-3 py-2.5 text-right font-semibold ${(row.listing_close_gain_pct || 0) >= 0 ? "text-emerald-700" : "text-rose-600"}`}>
                      {formatPct(row.listing_close_gain_pct)}
                    </td>
                    <td className={`px-3 py-2.5 text-right ${(row.return_5d_pct || 0) >= 0 ? "text-emerald-700" : "text-rose-600"}`}>
                      {formatPct(row.return_5d_pct)}
                    </td>
                    <td className={`px-3 py-2.5 text-right ${(row.return_30d_pct || 0) >= 0 ? "text-emerald-700" : "text-rose-600"}`}>
                      {formatPct(row.return_30d_pct)}
                    </td>
                    <td className="px-3 py-2.5">
                      <Badge variant={row.market_regime_at_open === "BULLISH" ? "green" : row.market_regime_at_open === "BEARISH" ? "red" : "amber"}>
                        {row.market_regime_at_open}
                      </Badge>
                    </td>
                    <td className="px-4 py-2.5 text-right font-medium">
                      {row.score !== null && row.score !== undefined ? `${row.score}/100` : "—"}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
