"use client";

import React, { useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import {
  AlertOctagon,
  Download,
  ExternalLink,
  FileText,
  MessageSquareText,
  Play,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import { apiFetch, formatLocalDateTime, getApiBase } from "@/lib/api";
import { Badge, Card, CardHeader, ScoreBadge, VerdictBadge, formatINR, formatPct } from "@/components/ui";

type ChatMsg = {
  role: "user" | "assistant";
  content: string;
  meta?: {
    model?: string;
    status?: string;
    data_version?: string;
    verdict?: string;
    guardrail_passed?: boolean;
  };
};

export default function IPODetailPage() {
  const params = useParams();
  const id = params?.id as string;
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [analyzing, setAnalyzing] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [chatOpen, setChatOpen] = useState(false);
  const [chatInput, setChatInput] = useState("");
  const [chatBusy, setChatBusy] = useState(false);
  const [chatMsgs, setChatMsgs] = useState<ChatMsg[]>([]);
  const chatEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chatMsgs, chatOpen]);

  const load = () => {
    setLoading(true);
    apiFetch(`/ipos/${id}`)
      .then(setData)
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    if (id) load();
  }, [id]);

  const handleAnalyze = async (downloadDocs: boolean, profile?: string) => {
    setAnalyzing(true);
    setStatusMsg(
      downloadDocs
        ? "Downloading DRHP/RHP/Ratios PDF, running PyMuPDF/OCR extraction & scoring..."
        : `Recomputing ratios, valuation, scoring (${profile || "active profile"}) & report...`
    );
    try {
      const q = new URLSearchParams({ download_docs: String(downloadDocs) });
      if (profile) q.set("horizon_profile", profile);
      await apiFetch(`/ipos/${id}/analyze?${q.toString()}`, { method: "POST" });
      setStatusMsg("Analysis completed.");
      load();
    } catch (e: any) {
      setStatusMsg(`Analysis error: ${e.message}`);
    } finally {
      setAnalyzing(false);
    }
  };

  const handleSendChat = async (overrideQuestion?: string) => {
    const q = (overrideQuestion ?? chatInput).trim();
    if (!q || chatBusy) return;
    if (!overrideQuestion) setChatInput("");
    const nextHistory = chatMsgs.map((m) => ({ role: m.role, content: m.content }));
    setChatMsgs((prev) => [...prev, { role: "user", content: q }]);
    setChatBusy(true);
    try {
      const res = await apiFetch<any>(`/ipos/${id}/chat`, {
        method: "POST",
        body: JSON.stringify({ question: q, history: nextHistory }),
      });
      setChatMsgs((prev) => [
        ...prev,
        {
          role: "assistant",
          content: res.answer,
          meta: {
            model: res.model_used,
            status: res.gemini_status,
            data_version: res.data_version,
            verdict: res.verdict,
            guardrail_passed: res.guardrail_passed,
          },
        },
      ]);
    } catch (e: any) {
      setChatMsgs((prev) => [
        ...prev,
        {
          role: "assistant",
          content: `Unable to answer right now: ${e.message}`,
        },
      ]);
    } finally {
      setChatBusy(false);
    }
  };

  if (loading) {
    return <div className="p-8 text-center text-sm text-slate-400">Loading IPO dossier...</div>;
  }
  if (!data) {
    return <Card className="p-8 text-center text-sm text-rose-600">IPO record not found.</Card>;
  }

  const {
    summary: s,
    reconciliation,
    subscription_trend,
    horizon_profile,
    weights_used,
    disclaimer,
    company,
    ipo_details,
    promoters,
    offer_documents,
    financial_statements,
    financial_ratios,
    valuation,
    governance_risks,
    score_breakdown,
    score_changelog,
    prediction,
    research_report,
    historical_performance,
    allotment_analysis,
  } = data;

  const compBadge = reconciliation?.completeness_badge || "PARTIAL";

  return (
    <div className="space-y-6">
      {/* Obsidian Issuer Teaser Header */}
      <div className="rounded-2xl border border-[#1B2A42] bg-gradient-to-br from-[#0C1421] via-[#121D2F] to-[#182740] p-6 text-white shadow-md">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={s.board_type === "SME" ? "amber" : "navy"}>{s.board_type}</Badge>
              <Badge variant={s.status === "OPEN" ? "green" : s.status === "UPCOMING" ? "blue" : "neutral"}>
                {s.status}
              </Badge>
              <Badge variant={compBadge === "HIGH" ? "green" : compBadge === "PARTIAL" ? "amber" : "red"}>
                Completeness: {compBadge} ({reconciliation?.completeness_pct ?? "—"}%)
              </Badge>
              <Badge variant="navy">{(horizon_profile || "BALANCED").replace(/_/g, " ")}</Badge>
              <VerdictBadge verdict={research_report?.verdict} />
            </div>
            <h1 className="mt-2.5 font-display text-3xl tracking-tight text-white">{s.company_name}</h1>
            <p className="mt-1 text-xs text-slate-300">
              <span className="font-mono text-emerald-300">{s.symbol_nse || "UNASSIGNED"}</span> • {s.exchange} •{" "}
              {company.sector || "Sector Pending"} • Source: {s.primary_source}
              {research_report?.updated_at && ` • Report Updated: ${formatLocalDateTime(research_report.updated_at)}`}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => setChatOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-400/40 bg-emerald-500/15 px-3.5 py-2 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/25 transition"
            >
              <MessageSquareText className="h-3.5 w-3.5" />
              Ask AI Analyst
            </button>
            <button
              onClick={() => handleAnalyze(true)}
              disabled={analyzing}
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500 px-4 py-2 text-xs font-semibold text-[#0B1523] shadow-sm hover:bg-emerald-400 disabled:opacity-50 transition"
            >
              <Play className="h-3.5 w-3.5" />
              {analyzing ? "Running Pipeline..." : "Download Prospectus & Analyze"}
            </button>
            {research_report && (
              <a
                href={`${getApiBase()}/reports/${s.id}/markdown`}
                className="inline-flex items-center gap-1.5 rounded-xl border border-white/20 bg-white/10 px-3.5 py-2 text-xs font-medium text-white hover:bg-white/15 transition"
              >
                <Download className="h-3.5 w-3.5" /> Export Report (.md)
              </a>
            )}
          </div>
        </div>
      </div>

      {statusMsg && (
        <div className="rounded-lg border border-blue-200 bg-blue-50 px-4 py-2 text-xs text-blue-800">
          {statusMsg}
        </div>
      )}

      {/* Risk Override Banner */}
      {score_breakdown?.risk_override_triggered && (
        <div className="flex items-start gap-3 rounded-xl border border-rose-300 bg-rose-50 p-4 text-xs text-rose-900">
          <AlertOctagon className="h-5 w-5 shrink-0 text-rose-600" />
          <div>
            <div className="font-bold">GOVERNANCE RISK OVERRIDE TRIGGERED — CLASSIFIED AVOID</div>
            <p className="mt-0.5">{score_breakdown.risk_override_reason}</p>
          </div>
        </div>
      )}

      {/* Data Quality Flags */}
      {s.data_quality_flags?.length > 0 && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
          <strong>Data Reliability Notes:</strong> {s.data_quality_flags.join(" | ")}
        </div>
      )}

      {/* Horizon Profile Switcher + Reconciliation Checks */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 text-xs">
        <Card className="p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="font-semibold text-slate-900">
                Active Evaluation Profile: {(horizon_profile || "BALANCED").replace(/_/g, " ")}
              </div>
              <div className="mt-0.5 text-[11px] text-slate-500">
                Weights:{" "}
                {weights_used
                  ? Object.entries(weights_used)
                    .map(([k, v]) => `${k.replace("_", "/")}: ${v}`)
                    .join(" • ")
                  : "Default 25/20/15/10/15/15"}
              </div>
            </div>
            <div className="flex items-center gap-1.5">
              {["BALANCED", "LONG_TERM", "LISTING_GAIN"].map((prof) => (
                <button
                  key={prof}
                  onClick={() => handleAnalyze(false, prof)}
                  disabled={analyzing}
                  className={`rounded-md px-2.5 py-1 text-[11px] font-medium border transition ${(horizon_profile || "BALANCED") === prof
                    ? "bg-slate-900 text-white border-slate-900"
                    : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
                    }`}
                >
                  {prof.replace(/_/g, " ")}
                </button>
              ))}
            </div>
          </div>
          {subscription_trend?.available && (
            <div className="mt-2.5 rounded-md border border-slate-100 bg-slate-50 px-3 py-2 text-[11px] text-slate-700">
              <strong>Subscription Behavior:</strong> {subscription_trend.summary} (Snapshots:{" "}
              {subscription_trend.snapshots_count})
            </div>
          )}
        </Card>

        <Card className="p-4">
          <div className="flex items-center justify-between">
            <div className="font-semibold text-slate-900 flex items-center gap-1.5">
              <ShieldCheck className="h-4 w-4 text-emerald-600" />
              Single-Source Reconciliation &amp; Completeness
            </div>
            <Badge variant={reconciliation?.passed ? "green" : "red"}>
              {reconciliation?.passed ? "CHECKS PASSED" : "FLAGGED / REVIEW"}
            </Badge>
          </div>
          {reconciliation?.verdict_suppressed && (
            <div className="mt-2 rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] text-rose-800">
              <strong>Verdict Suppressed:</strong>{" "}
              {(reconciliation.flagged_issues || []).join(" • ")}
            </div>
          )}
          <div className="mt-2 grid grid-cols-1 gap-1 sm:grid-cols-2">
            {(reconciliation?.checks || []).slice(0, 6).map((chk: any) => (
              <div
                key={chk.name}
                className={`flex items-center justify-between rounded px-2 py-1 text-[11px] ${chk.passed ? "bg-emerald-50/70 text-emerald-900" : "bg-rose-50 text-rose-800"
                  }`}
              >
                <span className="truncate font-medium" title={chk.detail}>{chk.name}</span>
                <span className="ml-2 shrink-0 font-semibold">{chk.passed ? "PASS" : "FAIL"}</span>
              </div>
            ))}
          </div>
          <p className="mt-2 text-[10px] text-slate-400">
            {disclaimer ||
              "Automated quantitative & document screening aid only. Not SEBI-registered investment advice."}
          </p>
        </Card>
      </div>

      {/* Key Deal Snapshot */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 lg:grid-cols-6 text-xs">
        <Card className="p-3.5">
          <div className="text-[11px] text-slate-500">Price Band</div>
          <div className="mt-1 text-sm font-bold tabular-nums">
            {s.price_band_low && s.price_band_high
              ? `₹${s.price_band_low} – ₹${s.price_band_high}`
              : s.issue_price
                ? formatINR(s.issue_price)
                : "TBD"}
          </div>
        </Card>
        <Card className="p-3.5">
          <div className="text-[11px] text-slate-500">Issue Size / OFS %</div>
          <div className="mt-1 text-sm font-bold tabular-nums">
            {s.total_issue_size_cr ? `₹${s.total_issue_size_cr.toLocaleString("en-IN")} Cr` : "TBD"}
            {s.ofs_pct !== null && s.ofs_pct !== undefined && (
              <span className="ml-1 text-[11px] font-normal text-slate-500">({s.ofs_pct}% OFS)</span>
            )}
          </div>
        </Card>
        <Card className="p-3.5">
          <div className="text-[11px] text-slate-500">Lot Size / Min Inv</div>
          <div className="mt-1 text-sm font-bold tabular-nums">
            {s.lot_size ? `${s.lot_size} sh` : "TBD"}
            {s.min_investment && (
              <span className="ml-1 text-[11px] font-normal text-slate-500">({formatINR(s.min_investment)})</span>
            )}
          </div>
        </Card>
        <Card className="p-3.5">
          <div className="text-[11px] text-slate-500">Official Sub (Total)</div>
          <div className="mt-1 text-sm font-bold tabular-nums">
            {s.latest_sub_total !== null && s.latest_sub_total !== undefined ? `${s.latest_sub_total}x` : "Pending"}
            <div className="text-[10px] font-normal text-slate-500">
              QIB {s.latest_sub_qib ?? "—"}x | RII {s.latest_sub_retail ?? "—"}x
            </div>
          </div>
        </Card>
        <Card className="p-3.5">
          <div className="text-[11px] text-slate-500">Framework Score</div>
          <div className="mt-1">
            <ScoreBadge
              score={score_breakdown?.final_score}
              classification={score_breakdown?.classification}
              override={score_breakdown?.risk_override_triggered}
            />
          </div>
        </Card>
        <Card className="p-3.5">
          <div className="text-[11px] text-slate-500">Valuation Verdict</div>
          <div className="mt-1 text-sm font-bold">{valuation?.verdict || "UNAVAILABLE"}</div>
          <div className="text-[10px] text-slate-500">P/E: {valuation?.pe_ratio ?? "—"}x</div>
        </Card>
      </div>

      {/* Scoring & Prediction */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader
            title="100-Point Evaluation Framework Breakdown"
            subtitle={`Configuration: ${score_breakdown?.board_config || s.board_type} • Zero GMP inputs`}
          />
          <div className="space-y-3 p-5 text-xs">
            {!score_breakdown ? (
              <p className="text-slate-500">Run analysis to compute detailed scoring breakdown.</p>
            ) : (
              Object.entries(score_breakdown.breakdown?.factors || {}).map(([k, f]: [string, any]) => {
                const pct = f.max > 0 ? (f.score / f.max) * 100 : 0;
                return (
                  <div key={k} className="space-y-1">
                    <div className="flex items-center justify-between font-medium">
                      <span className="flex items-center gap-1.5 capitalize text-slate-800">
                        {k.replace(/_/g, " ")}
                        <Badge variant={(f.data_status || f.status) === "VERIFIED" ? "green" : "amber"}>
                          {f.data_status || f.status || "INFERRED"}
                        </Badge>
                      </span>
                      <span className="tabular-nums text-slate-900">
                        {f.score} / {f.max}
                      </span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                      <div className="h-full rounded-full bg-blue-600" style={{ width: `${Math.min(100, pct)}%` }} />
                    </div>
                    <p className="text-[11px] text-slate-500">{(f.notes || []).join(" • ")}</p>
                  </div>
                );
              })
            )}

            {score_changelog?.length > 0 && (
              <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-3">
                <div className="text-[11px] font-semibold text-slate-800 mb-1.5">Sub-Score Changelog</div>
                <div className="space-y-1.5 max-h-36 overflow-y-auto">
                  {score_changelog.slice(0, 5).map((chg: any) => (
                    <div key={chg.id} className="rounded border border-slate-200 bg-white px-2.5 py-1.5 text-[11px]">
                      <div className="flex items-center justify-between font-medium text-slate-800">
                        <span>
                          {chg.previous_final_score?.toFixed(1) ?? "—"} → <strong>{chg.new_final_score.toFixed(1)}</strong> ({chg.horizon_profile})
                        </span>
                        <span className="text-[10px] text-slate-400">{formatLocalDateTime(chg.changed_at)}</span>
                      </div>
                      <div className="text-[10px] text-slate-500">
                        {chg.trigger_reason}
                        {chg.deltas && Object.keys(chg.deltas).length > 0 && (
                          <span>
                            {" • "}
                            {Object.entries(chg.deltas)
                              .filter(([dk]) => dk !== "final_score")
                              .map(([dk, dv]: [string, any]) => `${dk}: ${dv.delta > 0 ? "+" : ""}${dv.delta}`)
                              .join(", ")}
                          </span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </Card>

        <Card>
          <CardHeader
            title="Statistical Listing Performance Prediction"
            subtitle="Trained chronologically on verified NSE/Yahoo outcomes (never Gemini-invented)"
          />
          <div className="p-5 text-xs space-y-4">
            {!prediction?.is_available ? (
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-4 text-slate-700 font-medium">
                {prediction?.status_message || "Prediction unavailable — insufficient validated data."}
              </div>
            ) : (
              <>
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 tabular-nums">
                  <div className="rounded-lg border border-slate-200 p-2.5">
                    <div className="text-[11px] text-slate-500">P(&gt; Issue Price)</div>
                    <div className="mt-0.5 text-base font-bold text-emerald-700">{prediction.prob_above_issue}%</div>
                  </div>
                  <div className="rounded-lg border border-slate-200 p-2.5">
                    <div className="text-[11px] text-slate-500">P(&gt;= +5%)</div>
                    <div className="mt-0.5 text-base font-bold text-blue-700">{prediction.prob_gain_5pct}%</div>
                  </div>
                  <div className="rounded-lg border border-slate-200 p-2.5">
                    <div className="text-[11px] text-slate-500">P(&gt;= +10%)</div>
                    <div className="mt-0.5 text-base font-bold text-blue-700">{prediction.prob_gain_10pct}%</div>
                  </div>
                  <div className="rounded-lg border border-slate-200 p-2.5">
                    <div className="text-[11px] text-slate-500">P(&lt; Issue Price)</div>
                    <div className="mt-0.5 text-base font-bold text-rose-600">{prediction.prob_below_issue}%</div>
                  </div>
                </div>
                <div className="grid grid-cols-3 gap-3 text-center tabular-nums">
                  <div className="rounded-lg bg-rose-50 p-2.5">
                    <div className="text-[11px] text-rose-700">Bear Case</div>
                    <div className="font-bold text-rose-800">{formatPct(prediction.bear_return_pct)}</div>
                  </div>
                  <div className="rounded-lg bg-blue-50 p-2.5">
                    <div className="text-[11px] text-blue-700">Expected (Base)</div>
                    <div className="font-bold text-blue-800">{formatPct(prediction.base_return_pct)}</div>
                  </div>
                  <div className="rounded-lg bg-emerald-50 border border-emerald-200 p-2.5">
                    <div className="text-[11px] text-emerald-700">Bull Case</div>
                    <div className="font-mono font-bold text-emerald-800">{formatPct(prediction.bull_return_pct)}</div>
                  </div>
                </div>
                {prediction.bear_return_pct !== null && prediction.bull_return_pct !== null && (
                  <div className="rounded-xl border border-[#E5E1D8] bg-[#FAF8F4] px-3 py-2">
                    <div className="flex justify-between text-[10px] font-medium text-slate-500 mb-1">
                      <span>Downside Tail ({formatPct(prediction.bear_return_pct)})</span>
                      <span>Base ({formatPct(prediction.base_return_pct)})</span>
                      <span>Upside Tail ({formatPct(prediction.bull_return_pct)})</span>
                    </div>
                    <div className="h-2 w-full rounded-full bg-gradient-to-r from-rose-500 via-sky-500 to-emerald-500 opacity-85" />
                  </div>
                )}
                <div className="rounded-lg border border-slate-100 bg-slate-50 p-3 text-[11px] text-slate-600 space-y-0.5">
                  <div>
                    Model: <strong>{prediction.model_version}</strong> • Historical OOT ROC-AUC:{" "}
                    <strong>{prediction.confidence_score}%</strong>
                  </div>
                  <div>Training Window: {prediction.training_period} ({prediction.sample_count} sub-verified IPOs)</div>
                  {prediction.validation_metrics?.confidence_definition && (
                    <div className="text-[10px] text-slate-500">
                      {prediction.validation_metrics.confidence_definition}
                    </div>
                  )}
                </div>
              </>
            )}

            {historical_performance && (
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 p-3 text-xs">
                <div className="font-semibold text-emerald-900">Actual Realized Listing Outcome</div>
                <div className="mt-1 flex flex-wrap gap-4 tabular-nums">
                  <span>Open: {formatINR(historical_performance.listing_open_price)} ({formatPct(historical_performance.listing_open_gain_pct)})</span>
                  <span>Day-1 Close: {formatINR(historical_performance.listing_close_price)} ({formatPct(historical_performance.listing_close_gain_pct)})</span>
                  <span>30D: {formatPct(historical_performance.return_30d_pct)}</span>
                  <span>6M: {formatPct(historical_performance.return_180d_pct)}</span>
                  <span>12M: {formatPct(historical_performance.return_365d_pct)}</span>
                </div>
              </div>
            )}
          </div>
        </Card>
      </div>

      {/* Valuation & Peer Comparison + Allotment Analysis */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader
            title="Valuation & Same-Sector Peer Comparison"
            subtitle={valuation?.reasoning}
            action={
              <div className="flex items-center gap-1.5">
                {valuation?.primary_metric && (
                  <Badge variant="navy">Metric: {valuation.primary_metric}</Badge>
                )}
                {valuation?.peer_match_quality && (
                  <Badge
                    variant={
                      valuation.peer_match_quality === "HIGH"
                        ? "green"
                        : valuation.peer_match_quality === "MODERATE"
                          ? "amber"
                          : "red"
                    }
                  >
                    Peer Match: {valuation.peer_match_quality}
                  </Badge>
                )}
                {valuation?.peer_median_check && (
                  <Badge variant={valuation.peer_median_check.passed ? "green" : "red"}>
                    Median Parity: {valuation.peer_median_check.passed ? "VERIFIED" : "MISMATCH"}
                  </Badge>
                )}
              </div>
            }
          />
          <div className="p-5 text-xs space-y-4">
            <div className="grid grid-cols-4 gap-2 tabular-nums">
              <div className="rounded-lg border border-slate-200 p-2.5">
                <div className="text-[11px] text-slate-500">P/E Ratio</div>
                <div className="font-bold">{valuation?.pe_ratio ?? "—"}x</div>
              </div>
              <div className="rounded-lg border border-slate-200 p-2.5">
                <div className="text-[11px] text-slate-500">P/B Ratio</div>
                <div className="font-bold">{valuation?.pb_ratio ?? "—"}x</div>
              </div>
              <div className="rounded-lg border border-slate-200 p-2.5">
                <div className="text-[11px] text-slate-500">EV / EBITDA</div>
                <div className="font-bold">{valuation?.ev_ebitda ?? "—"}x</div>
              </div>
              <div className="rounded-lg border border-slate-200 p-2.5">
                <div className="text-[11px] text-slate-500">Peer Med P/E</div>
                <div className="font-bold">{valuation?.peer_median_pe ?? "—"}x</div>
              </div>
            </div>
            {valuation?.peers?.length > 0 && (
              <table className="w-full text-left text-xs tabular-nums">
                <thead className="border-b border-slate-200 text-slate-500">
                  <tr>
                    <th className="py-1.5">Peer</th>
                    <th className="py-1.5">Sector</th>
                    <th className="py-1.5 text-right">P/E</th>
                    <th className="py-1.5 text-right">P/B</th>
                    <th className="py-1.5 text-right">EV/EBITDA</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {valuation.peers.map((p: any) => (
                    <tr key={p.symbol}>
                      <td className="py-1.5 font-medium">
                        {p.name}
                        {p.included_in_pe_median === false && (
                          <span className="ml-1 text-[10px] text-amber-700">(outlier)</span>
                        )}
                      </td>
                      <td className="py-1.5 text-slate-500">{p.sector}</td>
                      <td className="py-1.5 text-right">{p.pe ?? "—"}</td>
                      <td className="py-1.5 text-right">{p.pb ?? "—"}</td>
                      <td className="py-1.5 text-right">{p.ev_ebitda ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </Card>

        <Card>
          <CardHeader
            title="Allotment & Expected Return Analysis"
            subtitle="Allotment is NEVER guaranteed; conditional outcomes & official registrar portals"
          />
          <div className="p-5 text-xs space-y-3">
            <div className="grid grid-cols-2 gap-3 tabular-nums">
              <div className="rounded-lg border border-slate-200 p-2.5">
                <div className="text-[11px] text-slate-500">1-Lot Capital Blocked</div>
                <div className="font-bold">{formatINR(allotment_analysis.min_investment)}</div>
              </div>
              <div className="rounded-lg border border-slate-200 p-2.5">
                <div className="text-[11px] text-slate-500">Est. Retail 1-Lot Odds</div>
                <div className="font-bold">
                  {allotment_analysis.estimated_retail_allotment_prob_pct !== null
                    ? `${allotment_analysis.estimated_retail_allotment_prob_pct}%`
                    : "Pending Sub Data"}
                </div>
              </div>
            </div>
            <p className="text-slate-600">{allotment_analysis.allotment_probability_note}</p>
            {allotment_analysis.conditional_outcomes?.expected_value_inr !== null && (
              <div className="rounded-lg border border-blue-100 bg-blue-50/50 p-3 tabular-nums">
                <div>Base Conditional Profit (if allotted): <strong>{formatINR(allotment_analysis.conditional_outcomes.potential_profit_base)}</strong></div>
                <div>Expected Value (Odds × Return): <strong>{formatINR(allotment_analysis.conditional_outcomes.expected_value_inr)}</strong></div>
              </div>
            )}
            <div className="flex flex-wrap gap-2 pt-1">
              <a
                href={allotment_analysis.registrar_status_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 font-medium text-blue-700 hover:bg-slate-50"
              >
                Registrar ({allotment_analysis.registrar_name || "Check"}) <ExternalLink className="h-3 w-3" />
              </a>
              <a
                href={allotment_analysis.nse_bid_verify_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50"
              >
                NSE Bid Verify <ExternalLink className="h-3 w-3" />
              </a>
              <a
                href={allotment_analysis.bse_allotment_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50"
              >
                BSE Check <ExternalLink className="h-3 w-3" />
              </a>
            </div>
          </div>
        </Card>
      </div>

      {/* Financials & Governance Risks */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader
            title="Reported Financial Statements & Calculated Ratios"
            subtitle="Normalized to ₹ Crores • Distinguishes reported figures from calculated ratios"
          />
          <div className="p-5 text-xs space-y-5">
            {financial_statements.length === 0 ? (
              <p className="text-slate-500">
                No extracted financial periods yet. Click &ldquo;Download Prospectus &amp; Analyze&rdquo; above.
              </p>
            ) : (
              <>
                <div className="overflow-x-auto">
                  <div className="mb-1.5 font-semibold text-slate-800">Reported Statements (with Source & Page Provenance)</div>
                  <table className="w-full text-left tabular-nums">
                    <thead className="border-b border-slate-200 text-slate-500">
                      <tr>
                        <th className="py-2">Period (Basis)</th>
                        <th className="py-2 text-right">Rev (Cr)</th>
                        <th className="py-2 text-right">PAT (Cr)</th>
                        <th className="py-2 text-right">Net Worth</th>
                        <th className="py-2 text-right">Debt</th>
                        <th className="py-2 text-right">OCF</th>
                        <th className="py-2 text-right">EPS</th>
                        <th className="py-2 pl-3">Source / Page</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {financial_statements.map((f: any, idx: number) => (
                        <tr key={idx}>
                          <td className="py-2 font-medium whitespace-nowrap">
                            {f.period_label} <Badge variant="neutral">{f.statement_basis}</Badge>
                          </td>
                          <td className="py-2 text-right">{f.revenue_ops ?? "—"}</td>
                          <td className="py-2 text-right">{f.pat ?? "—"}</td>
                          <td className="py-2 text-right">{f.net_worth ?? "—"}</td>
                          <td className="py-2 text-right">{f.total_debt ?? "—"}</td>
                          <td className="py-2 text-right">{f.operating_cash_flow ?? "—"}</td>
                          <td className="py-2 text-right">{f.eps_diluted ?? "—"}</td>
                          <td className="py-2 pl-3 text-[11px] text-slate-500">
                            {f.source_doc || "Prospectus"} ({f.page_ref || "N/A"}, {f.original_unit})
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {financial_ratios?.length > 0 && (
                  <div className="overflow-x-auto border-t border-slate-100 pt-3">
                    <div className="mb-1.5 font-semibold text-slate-800">Calculated Financial Ratios</div>
                    <table className="w-full text-left tabular-nums">
                      <thead className="border-b border-slate-200 text-slate-500">
                        <tr>
                          <th className="py-1.5">Period</th>
                          <th className="py-1.5 text-right">Rev YoY</th>
                          <th className="py-1.5 text-right">PAT Margin</th>
                          <th className="py-1.5 text-right">ROE %</th>
                          <th className="py-1.5 text-right">D/E</th>
                          <th className="py-1.5 text-right">OCF/PAT</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {financial_ratios.map((r: any, idx: number) => (
                          <tr key={idx}>
                            <td className="py-1.5 font-medium">{r.period_label}</td>
                            <td className="py-1.5 text-right">{r.revenue_growth_yoy_pct !== null ? `${r.revenue_growth_yoy_pct}%` : "—"}</td>
                            <td className="py-1.5 text-right">{r.pat_margin_pct !== null ? `${r.pat_margin_pct}%` : "—"}</td>
                            <td className="py-1.5 text-right">{r.roe_pct !== null ? `${r.roe_pct}%` : "—"}</td>
                            <td className="py-1.5 text-right">{r.debt_to_equity !== null ? `${r.debt_to_equity}x` : "—"}</td>
                            <td className="py-1.5 text-right">{r.ocf_to_pat_ratio !== null ? `${r.ocf_to_pat_ratio}x` : "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            )}
          </div>
        </Card>

        <Card>
          <CardHeader title="Offer Documents & Governance Red Flags" />
          <div className="p-5 text-xs space-y-4">
            <div>
              <div className="font-semibold text-slate-900 mb-2">Official Filings ({offer_documents.length})</div>
              {offer_documents.length === 0 ? (
                <p className="text-slate-500">No offer documents linked yet.</p>
              ) : (
                <div className="space-y-1.5">
                  {offer_documents.map((d: any) => (
                    <div key={d.id} className="flex items-center justify-between rounded-md border border-slate-100 px-3 py-1.5">
                      <div>
                        <Badge variant="blue">{d.doc_type}</Badge>
                        <span className="ml-2 font-medium text-slate-800">{d.title}</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="text-[11px] text-slate-500">{d.extraction_status}</span>
                        <a href={d.source_url} target="_blank" rel="noreferrer" className="text-blue-700 hover:underline">
                          PDF
                        </a>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div>
              <div className="font-semibold text-slate-900 mb-2">Governance & Financial Risk Flags ({governance_risks.length})</div>
              {governance_risks.length === 0 ? (
                <div className="flex items-center gap-1.5 text-emerald-700">
                  <ShieldCheck className="h-4 w-4" /> No critical governance red flags recorded.
                </div>
              ) : (
                <div className="space-y-2">
                  {governance_risks.map((r: any) => (
                    <div key={r.id} className="rounded-lg border border-rose-200 bg-rose-50/40 p-2.5">
                      <div className="flex items-center gap-1.5 font-semibold text-rose-900">
                        <ShieldAlert className="h-3.5 w-3.5 text-rose-600" />
                        [{r.severity}] {r.title}
                      </div>
                      <p className="mt-1 text-slate-700">{r.description}</p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </Card>
      </div>

      {/* 15-Section Research Report */}
      {research_report && (
        <Card>
          <CardHeader
            title="15-Section AI Research Report"
            subtitle={`Model: ${research_report.model_used} (${research_report.gemini_status})${research_report.data_version ? ` • Snapshot: ${research_report.data_version}` : ""
              }`}
          />
          <div className="space-y-4 p-5 text-xs">
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
                <div className="font-semibold text-slate-900">Long-Term Investment Quality</div>
                <p className="mt-1 text-slate-700 leading-relaxed">{research_report.long_term_view}</p>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
                <div className="font-semibold text-slate-900">Short-Term Listing-Gain Potential</div>
                <p className="mt-1 text-slate-700 leading-relaxed">{research_report.listing_gain_view}</p>
              </div>
            </div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {Object.entries(research_report.sections || {}).map(([k, v]) => (
                <div key={k} className="rounded-lg border border-slate-100 p-3.5">
                  <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                    <FileText className="h-3.5 w-3.5 text-blue-600" />
                    {k.replace(/^\d+_/, "").replace(/_/g, " ").toUpperCase()}
                  </div>
                  <p className="mt-1.5 whitespace-pre-line text-slate-700 leading-relaxed">{String(v)}</p>
                </div>
              ))}
            </div>
          </div>
        </Card>
      )}

      {/* Floating Launcher & Interactive IPO Analyst Chat Drawer */}
      {!chatOpen && (
        <button
          onClick={() => setChatOpen(true)}
          className="fixed bottom-6 right-6 z-40 inline-flex items-center gap-2 rounded-full border border-emerald-400/40 bg-[#0C1421] px-4 py-3 text-xs font-semibold text-white shadow-xl hover:bg-[#17253B] transition"
        >
          <Sparkles className="h-4 w-4 text-emerald-400" />
          Ask AI about {s.symbol_nse || "this IPO"}
        </button>
      )}

      {chatOpen && (
        <div className="fixed bottom-5 right-5 z-50 flex h-[560px] w-[440px] max-w-[94vw] flex-col overflow-hidden rounded-2xl border border-[#1E2E46] bg-white shadow-2xl">
          <div className="flex items-center justify-between bg-[#0C1421] px-4 py-3 text-white">
            <div className="min-w-0">
              <div className="flex items-center gap-1.5 text-xs font-semibold">
                <Sparkles className="h-3.5 w-3.5 text-emerald-400" />
                <span className="truncate">IndiPulse Analyst — {s.company_name}</span>
              </div>
              <div className="mt-0.5 text-[10px] text-slate-400 font-mono">
                Profile: {(horizon_profile || "BALANCED")} • Zero GMP • Grounded DATA Only
              </div>
            </div>
            <button
              onClick={() => setChatOpen(false)}
              className="rounded-lg p-1 text-slate-400 hover:bg-white/10 hover:text-white"
              aria-label="Close chat"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="flex-1 space-y-3 overflow-y-auto bg-[#F6F4EF] p-4 text-xs">
            {chatMsgs.length === 0 ? (
              <div className="space-y-3">
                <div className="rounded-xl border border-[#E5E1D8] bg-white p-3 text-slate-700 leading-relaxed">
                  Ask anything about <strong>{s.company_name}</strong> ({s.board_type}, {s.status}). All answers use only verified financials, valuation multiples, category demand, governance risks, and model metrics for this IPO—never fabricated figures or GMP.
                </div>
                <div className="space-y-1.5">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    Suggested Questions
                  </div>
                  {[
                    "How does this IPO fit long-term investing vs listing gains?",
                    "What are the main red flags, weaknesses, and data conflicts?",
                    "Explain the valuation vs peers and QIB vs Retail demand.",
                    "What are my 1-lot allotment odds and downside risk scenarios?",
                  ].map((q) => (
                    <button
                      key={q}
                      onClick={() => handleSendChat(q)}
                      className="block w-full rounded-xl border border-[#E5E1D8] bg-white px-3 py-2 text-left text-[11px] font-medium text-slate-800 hover:border-emerald-400 hover:bg-emerald-50/40 transition"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              chatMsgs.map((m, idx) => (
                <div
                  key={idx}
                  className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}
                >
                  <div
                    className={`max-w-[90%] rounded-2xl px-3.5 py-2.5 leading-relaxed whitespace-pre-line ${
                      m.role === "user"
                        ? "bg-[#0C1421] text-white"
                        : "border border-[#E5E1D8] bg-white text-slate-800 shadow-2xs"
                    }`}
                  >
                    {m.content}
                  </div>
                  {m.meta && (
                    <div className="mt-1 flex flex-wrap items-center gap-1.5 px-1 text-[10px] text-slate-500 font-mono">
                      <span>{m.meta.model}</span>
                      {m.meta.data_version && <span>• {m.meta.data_version}</span>}
                      {m.meta.guardrail_passed && (
                        <span className="text-emerald-700 font-semibold">• Rules Verified</span>
                      )}
                    </div>
                  )}
                </div>
              ))
            )}
            {chatBusy && (
              <div className="inline-flex items-center gap-2 rounded-xl border border-[#E5E1D8] bg-white px-3 py-2 text-[11px] text-slate-500">
                Thinking from verified DATA...
              </div>
            )}
            <div ref={chatEndRef} />
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleSendChat();
            }}
            className="border-t border-[#E5E1D8] bg-white p-3"
          >
            <div className="flex items-center gap-2">
              <input
                type="text"
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                placeholder={`Ask about ${s.symbol_nse || s.company_name}...`}
                className="flex-1 rounded-xl border border-[#DCD6C8] bg-[#FAF8F4] px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-[#0C1421] focus:outline-none"
              />
              <button
                type="submit"
                disabled={chatBusy || !chatInput.trim()}
                className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[#0C1421] text-white hover:bg-[#17253B] disabled:opacity-40 transition"
                aria-label="Send message"
              >
                <Send className="h-3.5 w-3.5 text-emerald-400" />
              </button>
            </div>
            <p className="mt-1.5 text-[10px] text-slate-400">
              Screening aid only • Answers verified against master rules (not investment advice).
            </p>
          </form>
        </div>
      )}
    </div>
  );
}
