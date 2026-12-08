"use client";

import React, { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { IPOTableView, type IPOSummary } from "@/components/IPOTableView";

export default function OpenIPOsPage() {
  const [items, setItems] = useState<IPOSummary[]>([]);
  const [board, setBoard] = useState("ALL");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    const q = new URLSearchParams({ status: "OPEN" });
    if (board !== "ALL") q.set("board_type", board);
    apiFetch<{ items: IPOSummary[] }>(`/ipos?${q.toString()}`)
      .then((res) => setItems(res.items || []))
      .finally(() => setLoading(false));
  }, [board]);

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-bold tracking-tight text-slate-900">Open IPOs</h1>
        <p className="mt-0.5 text-xs text-slate-500">
          Currently open primary issues with official exchange QIB / NII / Retail subscription figures
        </p>
      </div>
      <IPOTableView
        title={`Active Bidding Windows (${items.length})`}
        subtitle="Subscription data sourced strictly from official NSE/BSE bid feeds (no unofficial GMP)"
        items={items}
        loading={loading}
        boardFilter={board}
        onBoardFilterChange={setBoard}
      />
    </div>
  );
}
