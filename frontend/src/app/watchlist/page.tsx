"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { Trash2, ArrowUpRight } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { Badge, Card, CardHeader, ScoreBadge, VerdictBadge } from "@/components/ui";

export default function WatchlistPage() {
  const [items, setItems] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  const load = () => {
    setLoading(true);
    apiFetch<{ items: any[] }>("/watchlist")
      .then((res) => setItems(res.items || []))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, []);

  const handleRemove = async (ipoId: number) => {
    await apiFetch(`/watchlist/${ipoId}`, { method: "DELETE" });
    load();
  };

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-bold tracking-tight text-slate-900">Watchlist</h1>
        <p className="mt-0.5 text-xs text-slate-500">
          Tracked IPO candidates under active subscription and prospectus monitoring
        </p>
      </div>
      <Card>
        <CardHeader title={`Saved Candidates (${items.length})`} />
        {loading ? (
          <div className="p-8 text-center text-xs text-slate-400">Loading watchlist...</div>
        ) : items.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-500">
            Your watchlist is empty. Click the bookmark icon on any IPO row to track it here.
          </div>
        ) : (
          <div className="divide-y divide-slate-100">
            {items.map((w) => {
              const i = w.ipo;
              return (
                <div key={w.watchlist_id} className="flex flex-wrap items-center justify-between gap-4 px-5 py-3.5">
                  <div>
                    <Link href={`/ipos/${i.id}`} className="text-sm font-semibold text-slate-900 hover:text-blue-700">
                      {i.company_name}
                    </Link>
                    <div className="mt-1 flex items-center gap-2 text-xs text-slate-500">
                      <Badge variant={i.board_type === "SME" ? "amber" : "navy"}>{i.board_type}</Badge>
                      <Badge variant={i.status === "OPEN" ? "green" : "blue"}>{i.status}</Badge>
                      <span>Sub: {i.latest_sub_total !== null && i.latest_sub_total !== undefined ? `${i.latest_sub_total}x` : "—"}</span>
                    </div>
                  </div>
                  <div className="flex items-center gap-4">
                    <ScoreBadge score={i.score} classification={i.classification} override={i.risk_override_triggered} />
                    <VerdictBadge verdict={i.ai_verdict} />
                    <Link
                      href={`/ipos/${i.id}`}
                      className="inline-flex items-center gap-1 rounded-md bg-slate-900 px-2.5 py-1 text-xs font-medium text-white"
                    >
                      Open <ArrowUpRight className="h-3 w-3" />
                    </Link>
                    <button
                      onClick={() => handleRemove(i.id)}
                      className="rounded-md border border-slate-200 p-1.5 text-slate-400 hover:text-rose-600"
                      title="Remove"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}
