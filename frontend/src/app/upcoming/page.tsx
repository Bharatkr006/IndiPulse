"use client";

import React, { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { IPOTableView, type IPOSummary } from "@/components/IPOTableView";

export default function UpcomingIPOsPage() {
  const [items, setItems] = useState<IPOSummary[]>([]);
  const [board, setBoard] = useState("ALL");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    const q = new URLSearchParams({ status: "UPCOMING" });
    if (board !== "ALL") q.set("board_type", board);
    apiFetch<{ items: IPOSummary[] }>(`/ipos?${q.toString()}`)
      .then((res) => setItems(res.items || []))
      .finally(() => setLoading(false));
  }, [board]);

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-bold tracking-tight text-slate-900">Upcoming IPOs</h1>
        <p className="mt-0.5 text-xs text-slate-500">
          Forthcoming NSE, BSE & SEBI DRHP/RHP filings awaiting bidding open dates
        </p>
      </div>
      <IPOTableView
        title={`Upcoming Pipeline (${items.length})`}
        subtitle="Automatically deduplicated across NSE, BSE, and SEBI public issue filings"
        items={items}
        loading={loading}
        boardFilter={board}
        onBoardFilterChange={setBoard}
      />
    </div>
  );
}
