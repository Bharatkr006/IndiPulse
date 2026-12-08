"use client";

import React, { useState } from "react";
import Link from "next/link";
import { ArrowUpRight, Bookmark, BookmarkCheck, ShieldAlert } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { Badge, Card, CardHeader, ScoreBadge, VerdictBadge, formatINR, formatPct } from "./ui";

export interface IPOSummary {
  id: number;
  slug: string;
  company_name: string;
  symbol_nse?: string | null;
  exchange: string;
  board_type: string;
  issue_type?: string | null;
  status: string;
  sector?: string | null;
  open_date?: string | null;
  close_date?: string | null;
  listing_date?: string | null;
  price_band_low?: number | null;
  price_band_high?: number | null;
  issue_price?: number | null;
  lot_size?: number | null;
  min_investment?: number | null;
  total_issue_size_cr?: number | null;
  ofs_pct?: number | null;
  latest_sub_qib?: number | null;
  latest_sub_nii?: number | null;
  latest_sub_retail?: number | null;
  latest_sub_total?: number | null;
  score?: number | null;
  classification?: string | null;
  risk_override_triggered?: boolean;
  pe_ratio?: number | null;
  valuation_verdict?: string;
  roe_pct?: number | null;
  pat_margin_pct?: number | null;
  debt_to_equity?: number | null;
  ai_verdict?: string | null;
  predicted_return_pct?: number | null;
  listing_close_gain_pct?: number | null;
  return_30d_pct?: number | null;
  primary_source: string;
}

export function IPOTableView({
  title,
  subtitle,
  items,
  loading,
  boardFilter,
  onBoardFilterChange,
  showListingGain = false,
  compareIds,
  onToggleCompare,
}: {
  title: string;
  subtitle?: string;
  items: IPOSummary[];
  loading?: boolean;
  boardFilter?: string;
  onBoardFilterChange?: (val: string) => void;
  showListingGain?: boolean;
  compareIds?: number[];
  onToggleCompare?: (id: number) => void;
}) {
  const [savedIds, setSavedIds] = useState<Record<number, boolean>>({});
  const [toast, setToast] = useState<string | null>(null);

  const handleWatchlist = async (ipoId: number) => {
    try {
      await apiFetch("/watchlist", {
        method: "POST",
        body: JSON.stringify({ ipo_id: ipoId }),
      });
      setSavedIds((prev) => ({ ...prev, [ipoId]: true }));
    } catch (e: any) {
      setToast(e.message);
    }
  };

  return (
    <Card>
      <CardHeader
        title={title}
        subtitle={subtitle}
        action={
          onBoardFilterChange && (
            <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
              {["ALL", "MAINBOARD", "SME"].map((b) => (
                <button
                  key={b}
                  onClick={() => onBoardFilterChange(b)}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    (boardFilter || "ALL") === b
                      ? "bg-white text-slate-900 shadow-xs"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  {b === "ALL" ? "All Boards" : b}
                </button>
              ))}
            </div>
          )
        }
      />

      {toast && (
        <div className="border-b border-amber-200 bg-amber-50 px-5 py-2 text-xs text-amber-800">
          {toast}
        </div>
      )}

      {loading ? (
        <div className="p-8 text-center text-sm text-slate-400">Loading IPO intelligence...</div>
      ) : items.length === 0 ? (
        <div className="p-10 text-center text-sm text-slate-500">
          No IPOs found for this filter. Click &ldquo;Sync Live Feeds&rdquo; to fetch official NSE/BSE/SEBI issues.
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50/70 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                {onToggleCompare && <th className="px-3 py-3">Cmp</th>}
                <th className="px-4 py-3">Company</th>
                <th className="px-3 py-3">Board / Status</th>
                <th className="px-3 py-3">Window</th>
                <th className="px-3 py-3 text-right">Price Band</th>
                <th className="px-3 py-3 text-right">Size (Cr)</th>
                <th className="px-3 py-3 text-right">Sub (Total)</th>
                {showListingGain ? (
                  <th className="px-3 py-3 text-right">Listing Gain</th>
                ) : (
                  <th className="px-3 py-3">Valuation</th>
                )}
                <th className="px-3 py-3">Score</th>
                <th className="px-3 py-3">Verdict</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {items.map((item) => {
                const isCompared = compareIds?.includes(item.id);
                return (
                  <tr key={item.id} className="hover:bg-slate-50/80 transition-colors">
                    {onToggleCompare && (
                      <td className="px-3 py-3">
                        <input
                          type="checkbox"
                          checked={!!isCompared}
                          onChange={() => onToggleCompare(item.id)}
                          className="h-3.5 w-3.5 rounded border-slate-300"
                        />
                      </td>
                    )}
                    <td className="px-4 py-3">
                      <Link
                        href={`/ipos/${item.id}`}
                        className="font-semibold text-slate-900 hover:text-blue-700"
                      >
                        {item.company_name}
                      </Link>
                      <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-500">
                        <span className="font-mono">{item.symbol_nse || item.exchange}</span>
                        {item.sector && <span>• {item.sector}</span>}
                      </div>
                    </td>
                    <td className="px-3 py-3">
                      <div className="flex flex-wrap items-center gap-1">
                        <Badge variant={item.board_type === "SME" ? "amber" : "navy"}>
                          {item.board_type}
                        </Badge>
                        <Badge
                          variant={
                            item.status === "OPEN"
                              ? "green"
                              : item.status === "UPCOMING"
                              ? "blue"
                              : "neutral"
                          }
                        >
                          {item.status}
                        </Badge>
                      </div>
                    </td>
                    <td className="px-3 py-3 text-slate-600 tabular-nums whitespace-nowrap">
                      {item.open_date ? `${item.open_date} → ${item.close_date || "TBD"}` : "Filed DRHP/RHP"}
                    </td>
                    <td className="px-3 py-3 text-right font-medium text-slate-800 tabular-nums whitespace-nowrap">
                      {item.price_band_low && item.price_band_high
                        ? `₹${item.price_band_low}–${item.price_band_high}`
                        : item.issue_price
                        ? formatINR(item.issue_price)
                        : "TBD"}
                    </td>
                    <td className="px-3 py-3 text-right text-slate-700 tabular-nums">
                      {item.total_issue_size_cr ? `₹${item.total_issue_size_cr.toLocaleString("en-IN")}` : "—"}
                    </td>
                    <td className="px-3 py-3 text-right font-medium tabular-nums">
                      {item.latest_sub_total !== null && item.latest_sub_total !== undefined ? (
                        <span className={item.latest_sub_total >= 20 ? "text-emerald-700" : "text-slate-700"}>
                          {item.latest_sub_total.toFixed(2)}x
                        </span>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </td>
                    {showListingGain ? (
                      <td className="px-3 py-3 text-right font-semibold tabular-nums">
                        <span
                          className={
                            (item.listing_close_gain_pct || 0) >= 0
                              ? "text-emerald-700"
                              : "text-rose-600"
                          }
                        >
                          {formatPct(item.listing_close_gain_pct)}
                        </span>
                      </td>
                    ) : (
                      <td className="px-3 py-3">
                        <Badge
                          variant={
                            item.valuation_verdict === "Attractive"
                              ? "green"
                              : item.valuation_verdict === "Fairly Valued"
                              ? "blue"
                              : item.valuation_verdict === "UNAVAILABLE"
                              ? "neutral"
                              : "red"
                          }
                        >
                          {item.valuation_verdict || "UNAVAILABLE"}
                        </Badge>
                      </td>
                    )}
                    <td className="px-3 py-3">
                      <div className="flex items-center gap-1">
                        <ScoreBadge
                          score={item.score}
                          classification={item.classification}
                          override={item.risk_override_triggered}
                        />
                        {item.risk_override_triggered && (
                          <span title="Governance Risk Override">
                            <ShieldAlert className="h-3.5 w-3.5 text-rose-600" />
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-3">
                      <VerdictBadge verdict={item.ai_verdict} />
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          onClick={() => handleWatchlist(item.id)}
                          title="Add to Watchlist"
                          className="rounded-md border border-slate-200 p-1 text-slate-500 hover:bg-slate-100 hover:text-blue-700"
                        >
                          {savedIds[item.id] ? (
                            <BookmarkCheck className="h-3.5 w-3.5 text-emerald-600" />
                          ) : (
                            <Bookmark className="h-3.5 w-3.5" />
                          )}
                        </button>
                        <Link
                          href={`/ipos/${item.id}`}
                          className="inline-flex items-center gap-1 rounded-md bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-slate-800"
                        >
                          Analyze <ArrowUpRight className="h-3 w-3" />
                        </Link>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
