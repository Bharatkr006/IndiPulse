"use client";

import React, { useEffect, useState } from "react";
import { Play, ShieldCheck } from "lucide-react";
import { BarChart, Bar, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, ReferenceLine } from "recharts";
import { apiFetch } from "@/lib/api";
import { Badge, Card, CardHeader, StatCard, formatPct } from "@/components/ui";

export default function BacktestingPage() {
  const [runs, setRuns] = useState<any[]>([]);
  const [feedback, setFeedback] = useState<any>(null);
  const [holdout, setHoldout] = useState<any>(null);
  const [running, setRunning] = useState(false);

  const load = () => {
    apiFetch<{ runs: any[] }>("/backtesting").then((res) => setRuns(res.runs || []));
    apiFetch<any>("/backtesting/feedback-loop?limit=50").then(setFeedback).catch(() => {});
    apiFetch<any>("/backtesting/holdout-verification?train_ratio=0.7").then(setHoldout).catch(() => {});
  };

  useEffect(() => {
    load();
  }, []);

  const handleRun = async () => {
    setRunning(true);
    try {
      await apiFetch("/backtesting/run", { method: "POST" });
      load();
    } finally {
      setRunning(false);
    }
  };

  const latest = runs[0];
  const bd = latest?.breakdown || {};
  const byCategory = Object.entries(bd.by_score_category || {}).map(([name, m]: [string, any]) => ({
    name,
    ...m,
  }));
  const byRegime = Object.entries(bd.by_market_regime || {}).map(([name, m]: [string, any]) => ({
    name,
    ...m,
  }));
  const byBoard = Object.entries(bd.by_board_type || {}).map(([name, m]: [string, any]) => ({
    name,
    ...m,
  }));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[#E5E1D8] pb-4">
        <div>
          <h1 className="font-display text-3xl tracking-tight text-[#0B1523]">Framework Backtesting &amp; Calibration</h1>
          <p className="mt-0.5 text-xs text-slate-600">
            Chronological zero-leakage validation of the 100-pt scoring framework separate from the calibrated predictor
          </p>
        </div>
        <button
          onClick={handleRun}
          disabled={running}
          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
        >
          <Play className="h-3.5 w-3.5" /> {running ? "Running Backtest..." : "Run Chronological Backtest"}
        </button>
      </div>

      {!latest ? (
        <Card className="p-8 text-center text-xs text-slate-500">
          No backtest runs recorded yet. Sync historical IPOs and click &ldquo;Run Chronological Backtest&rdquo;.
        </Card>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4 lg:grid-cols-6">
            <StatCard label="IPOs Tested" value={latest.total_ipos_tested} hint={`${latest.start_date} → ${latest.end_date}`} />
            <StatCard label="Recommended (>=65)" value={latest.recommended_count} accent="blue" />
            <StatCard label="Win Rate" value={`${latest.win_rate_pct ?? 0}%`} accent="green" />
            <StatCard label="Avg Listing Return" value={formatPct(latest.avg_listing_return_pct)} accent="blue" />
            <StatCard label="Median Return" value={formatPct(latest.median_listing_return_pct)} accent="slate" />
            <StatCard label="Max Downside" value={formatPct(latest.max_drawdown_pct)} hint={`Loss rate: ${latest.loss_rate_pct ?? 0}%`} accent="red" />
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader title="Performance by Score Classification" subtitle="Average listing gain (%) across rubric buckets" />
              <div className="h-64 p-4">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={byCategory}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="name" tick={{ fontSize: 11, fill: "#475569" }} />
                    <YAxis tick={{ fontSize: 10, fill: "#64748b" }} unit="%" />
                    <Tooltip />
                    <ReferenceLine y={0} stroke="#94a3b8" />
                    <Bar dataKey="avg_return_pct" name="Avg Return %" fill="#1d4ed8" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="win_rate_pct" name="Win Rate %" fill="#059669" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>

            <Card>
              <CardHeader title="Performance by Market Regime & Board" subtitle="Bullish vs Sideways vs Bearish and Mainboard vs SME" />
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 p-4">
                <div className="h-56">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={byRegime}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="name" tick={{ fontSize: 10 }} />
                      <YAxis tick={{ fontSize: 10 }} unit="%" />
                      <Tooltip />
                      <Bar dataKey="avg_return_pct" name="Avg Return %" fill="#d97706" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                <div className="space-y-3 text-xs">
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <div className="font-semibold text-slate-900">Classification Metrics</div>
                    <div className="mt-2 space-y-1 tabular-nums">
                      <div className="flex justify-between"><span className="text-slate-500">Precision:</span><span className="font-semibold">{latest.precision_score ?? "—"}</span></div>
                      <div className="flex justify-between"><span className="text-slate-500">Recall:</span><span className="font-semibold">{latest.recall_score ?? "—"}</span></div>
                      <div className="flex justify-between"><span className="text-slate-500">ROC-AUC:</span><span className="font-semibold">{latest.roc_auc ?? "—"}</span></div>
                    </div>
                  </div>
                  <div className="rounded-lg border border-slate-200 p-3 space-y-1">
                    <div className="font-semibold text-slate-900">Mainboard vs SME</div>
                    {byBoard.map((b) => (
                      <div key={b.name} className="flex justify-between tabular-nums">
                        <Badge variant={b.name === "SME" ? "amber" : "navy"}>{b.name} ({b.count})</Badge>
                        <span>Avg {formatPct(b.avg_return_pct)} | Win {b.win_rate_pct}%</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </Card>
          </div>

          <Card className="p-4">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-900">
              <ShieldCheck className="h-4 w-4 text-emerald-600" />
              Anti-Leakage & Bias Prevention Controls
            </div>
            <ul className="mt-2 grid grid-cols-1 gap-1.5 text-xs text-slate-600 md:grid-cols-2">
              {(bd.anti_bias_controls || []).map((c: string) => (
                <li key={c}>• {c}</li>
              ))}
            </ul>
          </Card>

          {holdout?.available && holdout.items?.length > 0 && (
            <Card>
              <CardHeader
                title="Blind Holdout Verification: Trained on Past IPOs → Verified Against Published Listings"
                subtitle={`Trained on ${holdout.train_count} earlier IPOs (${holdout.train_period}) • Tested blind on ${holdout.holdout_count} subsequent listed IPOs (${holdout.holdout_period})`}
                action={
                  <div className="flex flex-wrap gap-1.5">
                    <Badge variant="green">Direction Acc: {holdout.directional_accuracy_pct}%</Badge>
                    <Badge variant="navy">OOT ROC-AUC: {holdout.roc_auc ?? "—"}</Badge>
                    <Badge variant="blue">Band Coverage: {holdout.band_coverage_pct}%</Badge>
                  </div>
                }
              />
              <div className="border-b border-[#EFECE4] bg-[#FAF8F4] px-5 py-2.5 text-[11px] text-slate-600 flex flex-wrap gap-5 tabular-nums">
                <span>Precision: <strong className="text-slate-900">{holdout.precision_pct}%</strong></span>
                <span>Recall: <strong className="text-slate-900">{holdout.recall_pct}%</strong></span>
                <span>Brier Score: <strong className="text-slate-900">{holdout.brier_score}</strong></span>
                <span>MAE: <strong className="text-slate-900">{holdout.mae_pct}%</strong></span>
                <span>High-Prob (&ge;70%) Actual Win Rate: <strong className="text-emerald-700">{holdout.high_conf_win_rate_pct ?? "—"}%</strong></span>
                <span>Low-Prob (&lt;50%) Actual Win Rate: <strong className="text-rose-700">{holdout.low_conf_win_rate_pct ?? "—"}%</strong></span>
              </div>
              <div className="max-h-96 overflow-y-auto p-4">
                <table className="w-full text-left text-xs tabular-nums">
                  <thead className="border-b border-slate-200 text-slate-500">
                    <tr>
                      <th className="py-2 pr-3">Published IPO</th>
                      <th className="py-2 pr-3">List Date</th>
                      <th className="py-2 pr-3 text-right">Sub (x)</th>
                      <th className="py-2 pr-3 text-right">Pred P(&gt;0)</th>
                      <th className="py-2 pr-3 text-right">Pred Range (Bear–Bull)</th>
                      <th className="py-2 pr-3 text-right">Actual Published</th>
                      <th className="py-2 text-right">Match</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {holdout.items.map((it: any) => (
                      <tr key={it.ipo_id} className="hover:bg-[#FAF8F4]">
                        <td className="py-2 pr-3 font-medium text-slate-900">{it.company_name}</td>
                        <td className="py-2 pr-3 font-mono text-[11px] text-slate-500">{it.listing_date}</td>
                        <td className="py-2 pr-3 text-right font-mono">{it.subscription_x}x</td>
                        <td className="py-2 pr-3 text-right font-mono font-semibold">{it.prob_above_issue_pct}%</td>
                        <td className="py-2 pr-3 text-right font-mono text-[11px] text-slate-600">
                          {formatPct(it.bear_return_pct)} / <strong className="text-slate-900">{formatPct(it.expected_return_pct)}</strong> / {formatPct(it.bull_return_pct)}
                        </td>
                        <td className={`py-2 pr-3 text-right font-mono font-semibold ${it.actual_close_gain_pct > 0 ? "text-emerald-700" : "text-rose-700"}`}>
                          {formatPct(it.actual_close_gain_pct)}
                        </td>
                        <td className="py-2 text-right">
                          <Badge variant={it.direction_matched ? "green" : "red"}>
                            {it.direction_matched ? "HIT" : "MISS"}
                          </Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}

          {bd.score_band_calibration?.length > 0 && (
            <Card>
              <CardHeader
                title="Score-Band Empirical Calibration Table"
                subtitle="Historical hit rates and multi-horizon returns (Listing Day, 6M, 12M, Current) — replaces uncalibrated ML probabilities"
              />
              <div className="overflow-x-auto p-4">
                <table className="w-full text-left text-xs tabular-nums">
                  <thead className="border-b border-slate-200 text-slate-500">
                    <tr>
                      <th className="py-2 pr-4">Score Band</th>
                      <th className="py-2 pr-4 text-right">IPOs</th>
                      <th className="py-2 pr-4 text-right">Positive Listing Rate</th>
                      <th className="py-2 pr-4 text-right">Avg Listing Gain</th>
                      <th className="py-2 pr-4 text-right">Avg 6M Return</th>
                      <th className="py-2 pr-4 text-right">Avg 12M Return</th>
                      <th className="py-2 text-right">Avg Current Return</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {bd.score_band_calibration.map((row: any) => (
                      <tr key={row.band}>
                        <td className="py-2 pr-4 font-semibold text-slate-900">{row.band}</td>
                        <td className="py-2 pr-4 text-right">{row.count}</td>
                        <td className="py-2 pr-4 text-right">{row.hit_rate_pct !== null ? `${row.hit_rate_pct}%` : "—"}</td>
                        <td className="py-2 pr-4 text-right">{formatPct(row.avg_listing_return_pct)}</td>
                        <td className="py-2 pr-4 text-right">{formatPct(row.avg_180d_return_pct)}</td>
                        <td className="py-2 pr-4 text-right">{formatPct(row.avg_365d_return_pct)}</td>
                        <td className="py-2 text-right">{formatPct(row.avg_current_return_pct)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}

          {feedback?.items?.length > 0 && (
            <Card>
              <CardHeader
                title="Verdict vs Actual Outcome Feedback Loop"
                subtitle={`Tracks pre-listing framework verdict vs realized performance (${feedback.aligned_count}/${feedback.evaluated_count} aligned = ${feedback.alignment_rate_pct ?? "—"}%)`}
              />
              <div className="max-h-96 overflow-y-auto p-4">
                <table className="w-full text-left text-xs tabular-nums">
                  <thead className="border-b border-slate-200 text-slate-500">
                    <tr>
                      <th className="py-2 pr-3">Company</th>
                      <th className="py-2 pr-3">Date</th>
                      <th className="py-2 pr-3 text-right">Score</th>
                      <th className="py-2 pr-3">Verdict</th>
                      <th className="py-2 pr-3 text-right">Listing %</th>
                      <th className="py-2 pr-3 text-right">6M %</th>
                      <th className="py-2 pr-3 text-right">12M %</th>
                      <th className="py-2 text-right">Aligned</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {feedback.items.slice(0, 40).map((it: any) => (
                      <tr key={it.ipo_id}>
                        <td className="py-2 pr-3 font-medium text-slate-900">{it.company_name}</td>
                        <td className="py-2 pr-3 text-slate-500">{it.listing_date || "—"}</td>
                        <td className="py-2 pr-3 text-right font-semibold">{it.score?.toFixed(1) ?? "—"}</td>
                        <td className="py-2 pr-3">
                          <Badge
                            variant={
                              it.verdict?.includes("APPLY") ||
                              it.verdict?.includes("High Priority") ||
                              it.verdict?.includes("Strong Candidate")
                                ? "green"
                                : it.verdict?.includes("Watchlist") || it.verdict === "WATCH"
                                ? "amber"
                                : "red"
                            }
                          >
                            {it.verdict}
                          </Badge>
                        </td>
                        <td className="py-2 pr-3 text-right">{formatPct(it.listing_gain_pct)}</td>
                        <td className="py-2 pr-3 text-right">{formatPct(it.return_180d_pct)}</td>
                        <td className="py-2 pr-3 text-right">{formatPct(it.return_365d_pct)}</td>
                        <td className="py-2 text-right">
                          <Badge variant={it.outcome_aligned ? "green" : "neutral"}>
                            {it.outcome_aligned ? "YES" : "NO"}
                          </Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
