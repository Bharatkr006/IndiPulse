import React from "react";
import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function Card({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "rounded-2xl border border-[#E5E1D8] bg-white/95 shadow-[0_1px_3px_rgba(11,21,35,0.04),0_8px_24px_-12px_rgba(11,21,35,0.06)] transition-shadow duration-200 hover:shadow-[0_2px_6px_rgba(11,21,35,0.06),0_12px_28px_-12px_rgba(11,21,35,0.09)]",
        className
      )}
    >
      {children}
    </div>
  );
}

export function CardHeader({
  title,
  subtitle,
  action,
}: {
  title: string;
  subtitle?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-[#EFECE4] px-5 py-4">
      <div>
        <h3 className="text-[14px] font-semibold tracking-tight text-[#0B1523]">{title}</h3>
        {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}

export function Badge({
  children,
  variant = "neutral",
}: {
  children: React.ReactNode;
  variant?: "neutral" | "blue" | "green" | "red" | "amber" | "navy";
}) {
  const styles = {
    neutral: "bg-[#F3F0E8] text-slate-700 border-[#E2DDD0]",
    blue: "bg-sky-50 text-sky-800 border-sky-200",
    green: "bg-emerald-50 text-emerald-800 border-emerald-200",
    red: "bg-rose-50 text-rose-800 border-rose-200",
    amber: "bg-amber-50 text-amber-800 border-amber-200",
    navy: "bg-[#0C1421] text-slate-100 border-[#1E293B]",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-medium leading-4",
        styles[variant]
      )}
    >
      {children}
    </span>
  );
}

export function ScoreBadge({
  score,
  classification,
  override,
}: {
  score: number | null | undefined;
  classification?: string | null;
  override?: boolean;
}) {
  if (score === null || score === undefined) {
    return <Badge variant="neutral">Pending</Badge>;
  }
  let variant: "green" | "blue" | "amber" | "red" = "amber";
  if (override || score < 50) variant = "red";
  else if (score >= 85) variant = "green";
  else if (score >= 75) variant = "green";
  else if (score >= 65) variant = "amber";
  else variant = "red";

  return (
    <div className="inline-flex items-center gap-2">
      <Badge variant={variant}>
        <span className="font-mono tabular-nums font-bold">{score.toFixed(1)}</span>
        <span className="mx-0.5 opacity-45">/</span>
        <span className="font-mono text-[10px] opacity-75">100</span>
      </Badge>
      {classification && (
        <span className="text-[11px] font-medium text-slate-600">{classification}</span>
      )}
    </div>
  );
}

export function VerdictBadge({ verdict }: { verdict?: string | null }) {
  if (!verdict) return <Badge variant="neutral">—</Badge>;
  const map: Record<string, "green" | "amber" | "blue" | "red"> = {
    "High Priority (Screen Band)": "green",
    "Strong Candidate (Screen Band)": "green",
    "Watchlist (Screen Band)": "amber",
    "Watchlist (Data Incomplete)": "blue",
    "Weak (Screen Band)": "red",
    "Avoid (Screen Band)": "red",
    APPLY: "green",
    "APPLY WITH CAUTION": "amber",
    WATCH: "blue",
    AVOID: "red",
  };
  const variant = map[verdict] || "neutral";
  const dotColor =
    variant === "green"
      ? "bg-emerald-500"
      : variant === "amber"
      ? "bg-amber-500"
      : variant === "blue"
      ? "bg-sky-500"
      : variant === "red"
      ? "bg-rose-500"
      : "bg-slate-400";

  return (
    <Badge variant={variant}>
      <span className={cn("mr-1.5 h-1.5 w-1.5 rounded-full shrink-0", dotColor)} />
      {verdict}
    </Badge>
  );
}

export function StatCard({
  label,
  value,
  hint,
  accent = "slate",
}: {
  label: string;
  value: string | number;
  hint?: string;
  accent?: "slate" | "blue" | "green" | "red" | "amber";
}) {
  const topBar = {
    slate: "from-slate-800 to-slate-600",
    blue: "from-sky-700 to-blue-500",
    green: "from-emerald-700 to-emerald-500",
    red: "from-rose-700 to-rose-500",
    amber: "from-amber-600 to-amber-400",
  }[accent];

  return (
    <Card className="relative overflow-hidden p-4">
      <div className={cn("absolute left-0 top-0 h-1 w-full bg-gradient-to-r", topBar)} />
      <p className="pt-0.5 text-[10px] font-semibold uppercase tracking-[0.09em] text-slate-500">{label}</p>
      <p className="mt-1.5 font-mono text-2xl font-bold tracking-tight text-[#0B1523] tabular-nums">
        {value}
      </p>
      {hint && <p className="mt-1 text-[11px] text-slate-500 truncate">{hint}</p>}
    </Card>
  );
}

export function formatINR(val: number | null | undefined, suffix = ""): string {
  if (val === null || val === undefined) return "Unavailable";
  return `₹${val.toLocaleString("en-IN", { maximumFractionDigits: 2 })}${suffix}`;
}

export function formatPct(val: number | null | undefined): string {
  if (val === null || val === undefined) return "—";
  const sign = val > 0 ? "+" : "";
  return `${sign}${val.toFixed(2)}%`;
}
