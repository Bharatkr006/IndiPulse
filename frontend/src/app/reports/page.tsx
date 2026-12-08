"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { Download, FileText, ArrowUpRight } from "lucide-react";
import { apiFetch, formatLocalDateTime, getApiBase } from "@/lib/api";
import { Badge, Card, CardHeader, ScoreBadge, VerdictBadge } from "@/components/ui";

export default function ReportsPage() {
  const [reports, setReports] = useState<any[]>([]);
  const [selected, setSelected] = useState<any | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    apiFetch<{ items: any[] }>("/reports")
      .then((res) => {
        const list = res.items || [];
        setReports(list);
        if (list.length > 0) setSelected(list[0]);
      })
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="space-y-5">
      <div className="border-b border-[#E5E1D8] pb-4">
        <h1 className="font-display text-3xl tracking-tight text-[#0B1523]">15-Section AI Research Reports</h1>
        <p className="mt-0.5 text-xs text-slate-600">
          Plain-English institutional IPO screening dossiers strictly grounded in verified exchange &amp; prospectus data
        </p>
      </div>

      {loading ? (
        <Card className="p-8 text-center text-xs text-slate-400">Loading research reports...</Card>
      ) : reports.length === 0 ? (
        <Card className="p-8 text-center text-xs text-slate-500">
          No reports generated yet. Click &ldquo;Sync Live Feeds&rdquo; in the header or open any IPO to run analysis.
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <Card className="lg:col-span-1 max-h-[75vh] overflow-y-auto">
            <CardHeader title={`Generated Reports (${reports.length})`} />
            <div className="divide-y divide-slate-100">
              {reports.map((r) => (
                <button
                  key={r.id}
                  onClick={() => setSelected(r)}
                  className={`w-full text-left px-4 py-3 transition hover:bg-slate-50 ${
                    selected?.id === r.id ? "bg-blue-50/60" : ""
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-900 truncate">{r.company_name}</span>
                    <VerdictBadge verdict={r.verdict} />
                  </div>
                  <div className="mt-1 flex items-center gap-2 text-[11px] text-slate-500">
                    <Badge variant={r.board_type === "SME" ? "amber" : "navy"}>{r.board_type}</Badge>
                    <span>Score: {r.score ?? "—"}/100</span>
                  </div>
                </button>
              ))}
            </div>
          </Card>

          <Card className="lg:col-span-2">
            {selected && (
              <>
                <CardHeader
                  title={selected.company_name}
                  subtitle={`Engine: ${selected.model_used} • Status: ${selected.gemini_status} • Updated: ${formatLocalDateTime(selected.updated_at)}`}
                  action={
                    <div className="flex items-center gap-2">
                      <a
                        href={`${getApiBase()}/reports/${selected.ipo_id}/markdown`}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        <Download className="h-3.5 w-3.5" /> Export MD
                      </a>
                      <Link
                        href={`/ipos/${selected.ipo_id}`}
                        className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-white"
                      >
                        Full Dossier <ArrowUpRight className="h-3.5 w-3.5" />
                      </Link>
                    </div>
                  }
                />
                <div className="space-y-4 p-5 text-xs">
                  <div className="flex flex-wrap items-center gap-3">
                    <ScoreBadge score={selected.score} classification={selected.classification} />
                    <VerdictBadge verdict={selected.verdict} />
                  </div>

                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <div className="font-semibold text-slate-900">Long-Term Investment Quality</div>
                      <p className="mt-1 text-slate-600 leading-relaxed">{selected.long_term_view}</p>
                    </div>
                    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                      <div className="font-semibold text-slate-900">Short-Term Listing-Gain Outlook</div>
                      <p className="mt-1 text-slate-600 leading-relaxed">{selected.listing_gain_view}</p>
                    </div>
                  </div>

                  <div className="space-y-3 pt-2">
                    {Object.entries(selected.sections || {}).map(([key, body]) => (
                      <div key={key} className="rounded-lg border border-slate-100 p-3.5">
                        <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                          <FileText className="h-3.5 w-3.5 text-blue-600" />
                          {key.replace(/^\d+_/, "").replace(/_/g, " ").toUpperCase()}
                        </div>
                        <p className="mt-1.5 whitespace-pre-line text-slate-700 leading-relaxed">{String(body)}</p>
                      </div>
                    ))}
                  </div>
                </div>
              </>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
