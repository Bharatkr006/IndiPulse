"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  BarChart3,
  Bell,
  Bookmark,
  CalendarClock,
  CheckCircle2,
  AlertTriangle,
  FileText,
  FlaskConical,
  History,
  LayoutDashboard,
  RefreshCw,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  TrendingUp,
} from "lucide-react";
import { apiFetch, formatLocalDateTime } from "@/lib/api";
import { cn } from "./ui";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/upcoming", label: "Upcoming IPOs", icon: CalendarClock },
  { href: "/open", label: "Open IPOs", icon: Activity },
  { href: "/listed", label: "Recently Listed", icon: TrendingUp },
  { href: "/screener", label: "IPO Screener", icon: SlidersHorizontal },
  { href: "/reports", label: "AI Research Reports", icon: FileText },
  { href: "/historical", label: "Historical Performance", icon: History },
  { href: "/backtesting", label: "Backtesting", icon: FlaskConical },
  { href: "/watchlist", label: "Watchlist", icon: Bookmark },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [unread, setUnread] = useState(0);
  const [notifs, setNotifs] = useState<any[]>([]);
  const [showNotifs, setShowNotifs] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [syncBanner, setSyncBanner] = useState<string | null>(null);
  const [health, setHealth] = useState<any>(null);

  const loadStatus = () => {
    apiFetch<{ unread_count: number; items: any[] }>("/notifications?limit=15")
      .then((res) => {
        setUnread(res.unread_count || 0);
        setNotifs(res.items || []);
      })
      .catch(() => {});

    apiFetch<any>("/pipeline/health")
      .then(setHealth)
      .catch(() => {});
  };

  useEffect(() => {
    loadStatus();
    const interval = setInterval(loadStatus, 30000);
    // Resume live status bar if a background sync is already in progress
    apiFetch<any>("/pipeline/sync-status")
      .then((st) => {
        if (st?.running) {
          setSyncing(true);
          setSyncBanner(`${st.phase} (${st.progress_pct}%)`);
        }
      })
      .catch(() => {});
    return () => clearInterval(interval);
  }, [pathname]);

  useEffect(() => {
    if (!syncing) return;
    const timer = setInterval(async () => {
      try {
        const st = await apiFetch<any>("/pipeline/sync-status");
        if (st.running) {
          const itemTxt = st.current_item ? ` — ${st.current_item}` : "";
          setSyncBanner(`${st.phase}${itemTxt} (${st.progress_pct}%)`);
        } else {
          setSyncing(false);
          const d = st.last_result?.discovery || {};
          if (st.phase === "FAILED") {
            setSyncBanner(`Sync failed: ${st.last_result?.error || "Unknown error"}`);
          } else {
            setSyncBanner(
              `Synced: ${d.nse_upserted || 0} NSE, ${d.bse_upserted || 0} BSE, ${d.sebi_docs || 0} SEBI filings • ${st.last_result?.analyzed_count || 0} analyzed`
            );
          }
          loadStatus();
          router.refresh();
          setTimeout(() => setSyncBanner(null), 6000);
        }
      } catch {
        setSyncing(false);
      }
    }, 1500);
    return () => clearInterval(timer);
  }, [syncing, router]);

  const handleSyncNow = async () => {
    setSyncing(true);
    setSyncBanner("Starting live NSE, BSE & SEBI discovery...");
    try {
      await apiFetch<any>("/pipeline/sync-now?download_docs=true", {
        method: "POST",
      });
    } catch (e: any) {
      setSyncing(false);
      setSyncBanner(`Sync failed: ${e.message}`);
    }
  };

  const failedSources = (health?.sources || []).filter((s: any) => s.status === "FAILED");
  const lastSyncStr = health?.last_successful_sync_at
    ? formatLocalDateTime(health.last_successful_sync_at)
    : "Bootstrapping...";

  return (
    <div className="flex min-h-screen text-[#0B1523]">
      {/* Sovereign Obsidian Left Institutional Rail */}
      <aside className="sticky top-0 flex h-screen w-64 shrink-0 flex-col border-r border-[#172235] bg-[#0C1421] text-slate-200">
        <div className="flex items-center gap-3 border-b border-white/10 px-5 py-4">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-emerald-400 to-teal-600 text-[#0B1523] shadow-md shadow-emerald-950/50">
            <BarChart3 className="h-4 w-4 stroke-[2.4]" />
          </div>
          <div>
            <div className="flex items-center gap-1.5 text-sm font-bold tracking-tight text-white">
              IndiPulse <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 font-mono text-[9px] font-semibold uppercase tracking-wider text-emerald-300">IPO</span>
            </div>
            <div className="text-[11px] font-medium text-slate-400">Primary Market Terminal</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
          <div className="px-3 pb-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
            Research Desk
          </div>
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active =
              item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "flex items-center gap-2.5 rounded-xl px-3 py-2 text-[13px] font-medium transition-all duration-150",
                  active
                    ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/25 shadow-xs"
                    : "text-slate-400 hover:bg-white/5 hover:text-slate-100 border border-transparent"
                )}
              >
                <Icon className={cn("h-4 w-4 shrink-0", active ? "text-emerald-400" : "text-slate-500")} />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-white/10 p-3 space-y-2.5">
          {health && !health.gemini_configured && (
            <Link
              href="/settings"
              className="block rounded-xl border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200 hover:bg-amber-500/15"
            >
              <div className="font-semibold text-amber-300">Gemini API Key Optional Setup</div>
              <p className="mt-0.5 text-amber-200/80">
                Deterministic mode active. Add Gemini key in Settings for AI prospectus synthesis →
              </p>
            </Link>
          )}
          <div className="rounded-xl border border-white/10 bg-white/[0.04] px-3 py-2.5 text-[11px] text-slate-300">
            <div className="flex items-center gap-1.5 font-semibold text-emerald-300">
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
              SEBI Advisory Compliant
            </div>
            <p className="mt-1 leading-snug text-slate-400">
              Zero unofficial GMP inputs. Official NSE, BSE, SEBI & audited disclosures only.
            </p>
          </div>
          <p className="px-1 text-[10px] leading-tight text-slate-500">
            Quantitative screening aid only. Not SEBI-registered investment advice.
          </p>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between border-b border-[#E5E1D8] bg-[#F6F4EF]/85 px-6 backdrop-blur-md">
          <div className="flex items-center gap-3 min-w-0">
            <div className="inline-flex items-center gap-2 rounded-full border border-[#E2DDD0] bg-white px-3 py-1 text-xs text-slate-600 shadow-2xs">
              {failedSources.length > 0 ? (
                <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
              ) : (
                <span className="relative flex h-2 w-2">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
                  <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500" />
                </span>
              )}
              <span>
                Last Sync: <strong className="font-mono text-[11px] text-[#0B1523]">{lastSyncStr}</strong>
              </span>
              {failedSources.length > 0 && (
                <Link href="/settings" className="text-amber-700 font-medium hover:underline">
                  ({failedSources.length} warning)
                </Link>
              )}
            </div>
            {syncBanner && (
              <span className="truncate rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-medium text-emerald-800">
                {syncBanner}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            <button
              onClick={handleSyncNow}
              disabled={syncing}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#0C1421] px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-[#17253B] disabled:opacity-50 transition"
            >
              <RefreshCw className={cn("h-3.5 w-3.5 text-emerald-400", syncing && "animate-spin")} />
              {syncing ? "Syncing..." : "Sync Now"}
            </button>

            <div className="relative">
              <button
                onClick={() => setShowNotifs(!showNotifs)}
                className="relative inline-flex items-center justify-center rounded-lg border border-slate-200 bg-white p-1.5 text-slate-600 hover:bg-slate-50"
                aria-label="Notifications"
              >
                <Bell className="h-4 w-4" />
                {unread > 0 && (
                  <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-blue-600 px-1 text-[10px] font-bold text-white">
                    {unread}
                  </span>
                )}
              </button>
              {showNotifs && (
                <div className="absolute right-0 mt-2 w-80 rounded-xl border border-slate-200 bg-white p-3 shadow-lg z-50">
                  <div className="mb-2 flex items-center justify-between border-b border-slate-100 pb-2">
                    <span className="text-xs font-semibold text-slate-900">Automated Alerts</span>
                    <button
                      onClick={() => setShowNotifs(false)}
                      className="text-xs text-slate-400 hover:text-slate-600"
                    >
                      Close
                    </button>
                  </div>
                  <div className="max-h-72 space-y-2 overflow-y-auto">
                    {notifs.length === 0 ? (
                      <p className="py-4 text-center text-xs text-slate-400">No notifications yet.</p>
                    ) : (
                      notifs.map((n) => (
                        <div
                          key={n.id}
                          className={cn(
                            "rounded-lg border p-2 text-xs",
                            n.is_read ? "border-slate-100 bg-white" : "border-blue-100 bg-blue-50/40"
                          )}
                        >
                          <div className="font-semibold text-slate-800">{n.title}</div>
                          <div className="mt-0.5 text-slate-600 line-clamp-2">{n.message}</div>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        </header>

        <main className="flex-1 px-6 py-6 max-w-[1440px] w-full mx-auto">{children}</main>
      </div>
    </div>
  );
}
