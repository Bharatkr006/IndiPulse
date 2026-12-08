"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  BarChart,
  Bar,
  CartesianGrid,
  LineChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  ReferenceLine,
} from "recharts";
import { ArrowUpRight, CheckCircle2, AlertTriangle, Calendar, Database } from "lucide-react";
import { apiFetch, formatLocalDateTime } from "@/lib/api";
import { Badge, Card, CardHeader, ScoreBadge, StatCard, VerdictBadge, formatPct } from "@/components/ui";

export default function OverviewPage() {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [rankBoardTab, setRankBoardTab] = useState<"MAINBOARD" | "SME">("MAINBOARD");

  useEffect(() => {
    apiFetch("/dashboard/overview")
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <div className="space-y-4">
        <div className="h-8 w-64 animate-pulse rounded-lg bg-slate-200" />
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-6">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="h-24 animate-pulse rounded-xl bg-white border border-slate-200" />
          ))}
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <Card className="p-6 space-y-2">
        <p className="text-sm font-semibold text-rose-600">Unable to load dashboard overview</p>
        <p className="text-xs text-slate-600">{error || "Backend API unreachable"}</p>
        <p className="text-[11px] text-slate-500">
          On Vercel/production, ensure <code className="font-mono">NEXT_PUBLIC_API_BASE_URL</code> points to your deployed FastAPI backend URL (ending in <code className="font-mono">/api/v1</code>).
        </p>
      </Card>
    );
  }

  const { kpis, market_indicators, upcoming_calendar, top_ranked_ipos, charts, recent_source_logs, source_health } = data;

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-[#E5E1D8] bg-gradient-to-r from-[#0C1421] via-[#131F33] to-[#192A42] px-6 py-5 text-white shadow-sm">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="inline-flex items-center gap-2 rounded-full border border-emerald-400/25 bg-emerald-400/10 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-emerald-300">
              Official Exchange &amp; SEBI Disclosures • Zero GMP
            </div>
            <h1 className="mt-2 font-display text-3xl tracking-tight text-white">
              IPO Intelligence Overview
            </h1>
            <p className="mt-1 text-xs text-slate-300">
              Automated primary market discovery, forensic DRHP/RHP extraction, and historically calibrated screening.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={kpis.market_sentiment === "BULLISH" ? "green" : kpis.market_sentiment === "BEARISH" ? "red" : "amber"}>
              Regime: {kpis.market_sentiment}
            </Badge>
            {market_indicators.slice(0, 3).map((m: any) => (
              <div
                key={m.symbol}
                className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 bg-white/10 px-2.5 py-1 text-[11px] backdrop-blur-xs"
              >
                <span className="font-semibold text-slate-200">{m.name}</span>
                <span className="font-mono tabular-nums text-white">{m.close_value.toLocaleString("en-IN")}</span>
                {m.return_1d_pct !== null && (
                  <span className={`font-mono tabular-nums ${m.return_1d_pct >= 0 ? "text-emerald-300" : "text-rose-300"}`}>
                    ({formatPct(m.return_1d_pct)})
                  </span>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-6">
        <StatCard label="Upcoming IPOs" value={kpis.total_upcoming} hint="Forthcoming & SEBI DRHP/RHP" accent="blue" />
        <StatCard label="Open Now" value={kpis.currently_open} hint="Active bidding windows" accent="green" />
        <StatCard label="Recently Listed" value={kpis.recently_listed} hint="Tracked listing outcomes" accent="slate" />
        <StatCard label="Framework Passing" value={kpis.passing_framework} hint="Score >= 65/100 (No Override)" accent="blue" />
        <StatCard label="High Priority" value={kpis.high_priority} hint="Score >= 85/100" accent="green" />
        <StatCard
          label="Avg Predicted Listing"
          value={
            kpis.prediction_model_validated && kpis.avg_predicted_listing_return_pct !== null
              ? formatPct(kpis.avg_predicted_listing_return_pct)
              : "Unvalidated"
          }
          hint={
            kpis.prediction_model_validated
              ? "From validated ML model"
              : "Requires >=25 validated historical IPOs"
          }
          accent="amber"
        />
      </div>

      {/* Top Ranked & Calendar */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader
            title={`Top-Ranked ${rankBoardTab === "SME" ? "SME" : "Mainboard"} Opportunities`}
            subtitle={
              rankBoardTab === "SME"
                ? "SME board includes liquidity, lot-size, market-maker & concentration risk adjustments (separated from Mainboard)"
                : "Mainboard rankings by 100-pt Evaluation Framework (never ranked directly against SME issues)"
            }
            action={
              <div className="flex items-center gap-3">
                <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-[11px]">
                  {(["MAINBOARD", "SME"] as const).map((b) => (
                    <button
                      key={b}
                      onClick={() => setRankBoardTab(b)}
                      className={`rounded-md px-2.5 py-1 font-medium ${
                        rankBoardTab === b ? "bg-white text-slate-900 shadow-xs" : "text-slate-600"
                      }`}
                    >
                      {b === "MAINBOARD" ? "Mainboard" : "SME"}
                    </button>
                  ))}
                </div>
                <Link href="/screener" className="text-xs font-medium text-blue-700 hover:underline">
                  Screener →
                </Link>
              </div>
            }
          />
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50/70 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-2.5">Company</th>
                  <th className="px-3 py-2.5">Board / Status</th>
                  <th className="px-3 py-2.5 text-right">Sub (Total)</th>
                  <th className="px-3 py-2.5">Score</th>
                  <th className="px-3 py-2.5">Verdict</th>
                  <th className="px-4 py-2.5 text-right">Report</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {top_ranked_ipos
                  .filter((i: any) => i.board_type === rankBoardTab)
                  .slice(0, 8)
                  .map((i: any) => (
                  <tr key={i.id} className="hover:bg-slate-50">
                    <td className="px-4 py-2.5">
                      <Link href={`/ipos/${i.id}`} className="font-semibold text-slate-900 hover:text-blue-700">
                        {i.company_name}
                      </Link>
                      <div className="text-[11px] text-slate-500">{i.sector || i.symbol_nse || "Primary Filing"}</div>
                    </td>
                    <td className="px-3 py-2.5">
                      <div className="flex gap-1">
                        <Badge variant={i.board_type === "SME" ? "amber" : "navy"}>{i.board_type}</Badge>
                        <Badge variant={i.status === "OPEN" ? "green" : "blue"}>{i.status}</Badge>
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-right tabular-nums font-medium">
                      {i.latest_sub_total !== null && i.latest_sub_total !== undefined ? `${i.latest_sub_total}x` : "—"}
                    </td>
                    <td className="px-3 py-2.5">
                      <ScoreBadge score={i.score} classification={i.classification} override={i.risk_override} />
                    </td>
                    <td className="px-3 py-2.5">
                      <VerdictBadge verdict={i.verdict} />
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      <Link href={`/ipos/${i.id}`} className="inline-flex items-center gap-0.5 text-blue-700 font-medium hover:underline">
                        View <ArrowUpRight className="h-3 w-3" />
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <Card className="flex flex-col overflow-hidden lg:h-full">
          <CardHeader title="Upcoming & Open IPO Calendar" subtitle="Official NSE/BSE bidding windows" />
          <div className="relative flex-1 min-h-[380px]">
            <div className="divide-y divide-slate-100 overflow-y-auto max-h-[460px] lg:max-h-none lg:absolute lg:inset-0">
              {upcoming_calendar.length === 0 ? (
                <p className="p-6 text-center text-xs text-slate-400">No active calendar entries yet.</p>
              ) : (
                upcoming_calendar.map((c: any) => (
                  <Link
                    key={c.id}
                    href={`/ipos/${c.id}`}
                    className="flex items-start justify-between gap-3 px-4 py-3 hover:bg-slate-50 transition"
                  >
                    <div>
                      <div className="text-xs font-semibold text-slate-900">{c.company_name}</div>
                      <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-500">
                        <Calendar className="h-3 w-3" />
                        <span>{c.open_date ? `${c.open_date} → ${c.close_date || ""}` : "DRHP / RHP Filed"}</span>
                      </div>
                    </div>
                    <div className="text-right shrink-0">
                      <Badge variant={c.status === "OPEN" ? "green" : "blue"}>{c.status}</Badge>
                      <div className="mt-1 text-[11px] font-medium text-slate-700 tabular-nums">{c.price_band}</div>
                    </div>
                  </Link>
                ))
              )}
            </div>
          </div>
        </Card>
      </div>

      {/* 5 Interactive Research Charts */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="IPO Listing Performance Over Time" subtitle="Chronological Day-1 Close Return (%) vs Issue Price" />
          <div className="h-64 p-4">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={charts.listing_performance_over_time}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E8E4DA" />
                <XAxis dataKey="symbol" tick={{ fontSize: 10, fill: "#64748b" }} />
                <YAxis tick={{ fontSize: 10, fill: "#64748b" }} unit="%" />
                <Tooltip />
                <ReferenceLine y={0} stroke="#94a3b8" strokeDasharray="3 3" />
                <Line type="monotone" dataKey="listing_gain_pct" name="Listing Gain %" stroke="#0C1421" strokeWidth={2.2} dot={{ r: 2.5 }} />
                <Line type="monotone" dataKey="return_30d_pct" name="30D Return %" stroke="#047857" strokeWidth={1.6} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card>
          <CardHeader title="IPO Performance by Sector" subtitle="Average Listing Day Return (%) across sectors" />
          <div className="h-64 p-4">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={charts.performance_by_sector}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E8E4DA" />
                <XAxis dataKey="sector" tick={{ fontSize: 10, fill: "#64748b" }} />
                <YAxis tick={{ fontSize: 10, fill: "#64748b" }} unit="%" />
                <Tooltip />
                <ReferenceLine y={0} stroke="#94a3b8" />
                <Bar dataKey="avg_gain_pct" name="Avg Listing Gain %" fill="#047857" radius={[5, 5, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card>
          <CardHeader title="Mainboard vs SME Listing Performance" subtitle="Separated board averages & win rates" />
          <div className="h-60 p-4">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={charts.mainboard_vs_sme}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="board_type" tick={{ fontSize: 11, fill: "#475569" }} />
                <YAxis tick={{ fontSize: 10, fill: "#64748b" }} />
                <Tooltip />
                <Bar dataKey="avg_gain_pct" name="Avg Gain %" fill="#1d4ed8" radius={[4, 4, 0, 0]} />
                <Bar dataKey="win_rate_pct" name="Win Rate %" fill="#059669" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card>
          <CardHeader title="Performance by Market Conditions & Model Accuracy" subtitle="Nifty 50 pre-listing regime vs validated ML metrics" />
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 p-4">
            <div className="h-52">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={charts.performance_by_market_condition}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="regime" tick={{ fontSize: 10, fill: "#475569" }} />
                  <YAxis tick={{ fontSize: 10, fill: "#64748b" }} unit="%" />
                  <Tooltip />
                  <Bar dataKey="avg_gain_pct" name="Avg Gain %" fill="#d97706" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="flex flex-col justify-center space-y-2.5 rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs">
              <div className="font-semibold text-slate-900">ML Prediction Validation</div>
              {charts.model_accuracy ? (
                <>
                  <div className="flex justify-between">
                    <span className="text-slate-500">Out-of-Time Accuracy</span>
                    <span className="font-semibold tabular-nums">{(charts.model_accuracy.accuracy * 100).toFixed(1)}%</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">ROC-AUC</span>
                    <span className="font-semibold tabular-nums">{charts.model_accuracy.roc_auc}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">Precision / Recall</span>
                    <span className="font-semibold tabular-nums">
                      {charts.model_accuracy.precision} / {charts.model_accuracy.recall}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">MAE (Listing Return)</span>
                    <span className="font-semibold tabular-nums">{charts.model_accuracy.mae_pct}%</span>
                  </div>
                  <div className="pt-1 text-[11px] text-slate-500">
                    Period: {charts.model_accuracy.training_period} ({charts.model_accuracy.total_samples} IPOs)
                  </div>
                </>
              ) : (
                <p className="text-slate-500">
                  Prediction unavailable — run Historical Sync in Settings or Backtesting to train & validate on 25+ listed IPOs.
                </p>
              )}
            </div>
          </div>
        </Card>
      </div>

      {/* Data Pipeline & Source Health */}
      <Card>
        <CardHeader
          title="Recent Analysis & Data Source Health"
          subtitle={`Last successful sync: ${
            kpis.last_successful_sync_at
              ? formatLocalDateTime(kpis.last_successful_sync_at)
              : "Pending initial sync"
          } • Provenance across SEBI, NSE, BSE, and Yahoo Finance`}
        />
        {source_health?.length > 0 && (
          <div className="grid grid-cols-2 gap-3 border-b border-slate-100 px-5 py-3 sm:grid-cols-4 text-xs">
            {source_health.map((sh: any) => (
              <div key={sh.source} className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
                <span className="font-semibold text-slate-800">{sh.source}</span>
                <Badge variant={sh.status === "SUCCESS" ? "green" : sh.status === "FAILED" ? "red" : "amber"}>
                  {sh.status}
                </Badge>
              </div>
            ))}
          </div>
        )}
        <div className="divide-y divide-slate-100">
          {recent_source_logs.slice(0, 6).map((l: any) => (
            <div key={l.id} className="flex items-center justify-between px-5 py-2.5 text-xs">
              <div className="flex items-center gap-2.5">
                {l.status === "SUCCESS" ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                ) : (
                  <AlertTriangle className="h-4 w-4 text-rose-600" />
                )}
                <div>
                  <span className="font-semibold text-slate-800">{l.source_name}</span>
                  <span className="mx-1.5 text-slate-300">•</span>
                  <span className="font-mono text-[11px] text-slate-600">{l.task_name}</span>
                  {l.error_message && <p className="text-[11px] text-rose-600">{l.error_message}</p>}
                </div>
              </div>
              <div className="flex items-center gap-4 text-slate-500 tabular-nums">
                <span>Fetched {l.records_fetched} / Saved {l.records_upserted}</span>
                <span className="inline-flex items-center gap-1">
                  <Database className="h-3 w-3" /> {l.duration_ms ?? 0}ms
                </span>
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
