"use client";

import React, { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { IPOTableView, type IPOSummary } from "@/components/IPOTableView";

export default function RecentlyListedPage() {
  const [items, setItems] = useState<IPOSummary[]>([]);
  const [board, setBoard] = useState("ALL");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    const q = new URLSearchParams({ status: "LISTED", limit: "120" });
    if (board !== "ALL") q.set("board_type", board);
    apiFetch<{ items: IPOSummary[] }>(`/ipos?${q.toString()}`)
      .then((res) => setItems(res.items || []))
      .finally(() => setLoading(false));
  }, [board]);

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-bold tracking-tight text-slate-900">Recently Listed IPOs</h1>
        <p className="mt-0.5 text-xs text-slate-500">
          Post-listing Day-1 and 30-day performance verified from NSE & Yahoo Finance market data
        </p>
      </div>
      <IPOTableView
        title={`Listed Issues (${items.length})`}
        subtitle="Includes both Mainboard and SME listings with validated listing-day close returns"
        items={items}
        loading={loading}
        boardFilter={board}
        onBoardFilterChange={setBoard}
        showListingGain
      />
    </div>
  );
}
