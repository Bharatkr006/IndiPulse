"use client";

import React, { useEffect, useState } from "react";
import { CheckCircle2, AlertTriangle, Database, KeyRound, Save, ShieldCheck } from "lucide-react";
import { apiFetch, formatLocalDateTime } from "@/lib/api";
import { Badge, Card, CardHeader } from "@/components/ui";

export default function SettingsPage() {
  const [settings, setSettings] = useState<any>(null);
  const [health, setHealth] = useState<any>(null);
  const [horizonProfile, setHorizonProfile] = useState<string>("BALANCED");
  const [weights, setWeights] = useState<Record<string, number>>({
    financial: 25,
    business: 20,
    valuation: 15,
    structure: 10,
    governance: 15,
    market_subscription: 15,
  });
  const [alerts, setAlerts] = useState<any>(null);
  const [logs, setLogs] = useState<any[]>([]);
  const [geminiKeyInput, setGeminiKeyInput] = useState("");
  const [savingKey, setSavingKey] = useState(false);
  const [backingUp, setBackingUp] = useState(false);
  const [msg, setMsg] = useState<{ text: string; error?: boolean } | null>(null);

  const loadAll = () => {
    apiFetch<{ items: any[] }>("/pipeline/logs?limit=25").then((res) => setLogs(res.items || []));
    apiFetch<any>("/pipeline/health").then(setHealth);
    apiFetch<any>("/settings").then((res) => {
      setSettings(res);
      setHorizonProfile(res.horizon_profile || "BALANCED");
      setWeights(res.scoring_weights);
      setAlerts(res.alert_preferences);
    });
  };

  useEffect(() => {
    loadAll();
  }, []);

  const weightSum = Object.values(weights).reduce((a, b) => a + Number(b || 0), 0);

  const handleSaveGeminiKey = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!geminiKeyInput.trim()) return;
    setSavingKey(true);
    setMsg(null);
    try {
      const res = await apiFetch<any>("/settings/gemini-key", {
        method: "POST",
        body: JSON.stringify({ api_key: geminiKeyInput.trim() }),
      });
      setGeminiKeyInput("");
      setMsg({ text: res.message || "Gemini API key verified and saved to local backend .env." });
      loadAll();
    } catch (e: any) {
      setMsg({ text: e.message, error: true });
    } finally {
      setSavingKey(false);
    }
  };

  const handleBackupNow = async () => {
    setBackingUp(true);
    try {
      const res = await apiFetch<any>("/pipeline/backup", { method: "POST" });
      setMsg({
        text:
          res.status === "SUCCESS"
            ? `Backup created: ${res.backup_file}`
            : `Backup note: ${res.reason || res.error}`,
      });
      loadAll();
    } finally {
      setBackingUp(false);
    }
  };

  const saveHorizonProfile = async (profile: string) => {
    setMsg(null);
    try {
      const res = await apiFetch<any>("/settings/horizon", {
        method: "PUT",
        body: JSON.stringify({ horizon_profile: profile }),
      });
      setHorizonProfile(res.horizon_profile);
      if (res.scoring_weights) setWeights(res.scoring_weights);
      setMsg({ text: `Horizon profile set to ${res.horizon_profile}. Weights updated automatically.` });
    } catch (e: any) {
      setMsg({ text: e.message, error: true });
    }
  };

  const saveWeights = async () => {
    setMsg(null);
    try {
      await apiFetch("/settings/weights", { method: "PUT", body: JSON.stringify(weights) });
      setHorizonProfile("CUSTOM");
      setMsg({ text: "Custom scoring weights updated (Horizon profile: CUSTOM)." });
    } catch (e: any) {
      setMsg({ text: e.message, error: true });
    }
  };

  const saveAlerts = async () => {
    setMsg(null);
    try {
      await apiFetch("/settings/alerts", { method: "PUT", body: JSON.stringify(alerts) });
      setMsg({ text: "Alert preferences updated." });
    } catch (e: any) {
      setMsg({ text: e.message, error: true });
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold tracking-tight text-slate-900">Settings, AI Key & Automation</h1>
        <p className="mt-0.5 text-xs text-slate-500">
          Zero-config SQLite + APScheduler self-operating engine. Only Gemini API key is optional/manual.
        </p>
      </div>

      {msg && (
        <div
          className={`rounded-lg border px-4 py-2.5 text-xs font-medium ${
            msg.error
              ? "border-rose-200 bg-rose-50 text-rose-800"
              : "border-emerald-200 bg-emerald-50 text-emerald-800"
          }`}
        >
          {msg.text}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Only Manual Input: Gemini API Key */}
        <Card>
          <CardHeader
            title="Google Gemini API Key (Only Manual Setup)"
            subtitle="Stored strictly on the backend (.env) and never returned to the browser"
            action={
              <Badge variant={settings?.gemini_configured ? "green" : "amber"}>
                {settings?.gemini_configured ? `Active (${settings.gemini_model})` : "Not Configured"}
              </Badge>
            }
          />
          <form onSubmit={handleSaveGeminiKey} className="space-y-3 p-5 text-xs">
            <p className="text-slate-600 leading-relaxed">
              Without a Gemini key, the platform runs deterministically using PyMuPDF, pdfplumber, RapidOCR, Python financial ratios, valuation, scoring, and GBDT predictions. Adding your Gemini API key unlocks qualitative prospectus parsing and plain-English synthesis.
            </p>
            <div className="flex gap-2">
              <div className="relative flex-1">
                <KeyRound className="absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400" />
                <input
                  type="password"
                  placeholder="Enter your Gemini API key"
                  value={geminiKeyInput}
                  onChange={(e) => setGeminiKeyInput(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 pl-8 pr-3 py-2 text-xs focus:border-blue-500 focus:outline-none"
                />
              </div>
              <button
                type="submit"
                disabled={savingKey || !geminiKeyInput.trim()}
                className="rounded-lg bg-slate-900 px-3.5 py-2 font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                {savingKey ? "Verifying..." : "Verify & Save"}
              </button>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div className="flex items-center gap-1.5 font-medium text-slate-800">
                <ShieldCheck className="h-4 w-4 text-emerald-600" />
                GMP Policy (SEBI Nov 23, 2026 Advisory)
              </div>
              <Badge variant="green">Disabled</Badge>
            </div>
          </form>
        </Card>

        {/* SQLite Storage, Backups & APScheduler */}
        <Card>
          <CardHeader
            title="Local Database, Backups & APScheduler"
            subtitle={`Engine: ${settings?.database_engine || "SQLite"} • Zero external DB/Redis required`}
            action={
              <button
                onClick={handleBackupNow}
                disabled={backingUp}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Database className="h-3.5 w-3.5" /> {backingUp ? "Backing up..." : "Backup Now"}
              </button>
            }
          />
          <div className="space-y-3 p-5 text-xs">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-1">
              <div className="font-semibold text-slate-900">
                APScheduler: {health?.scheduler?.running ? "Running Automatically" : "Stopped"}
              </div>
              {(health?.scheduler?.jobs || []).map((j: any) => (
                <div key={j.id} className="flex justify-between text-[11px] text-slate-600">
                  <span className="font-mono">{j.id}</span>
                  <span>Next: {j.next_run_time ? formatLocalDateTime(j.next_run_time) : "—"}</span>
                </div>
              ))}
            </div>
            <div>
              <div className="font-semibold text-slate-800 mb-1.5">
                Recent Automatic SQLite Backups ({health?.backups?.length || 0})
              </div>
              {(!health?.backups || health.backups.length === 0) ? (
                <p className="text-slate-500">No backups created yet. Automatic backups run every 12h or via &ldquo;Backup Now&rdquo;.</p>
              ) : (
                <div className="max-h-28 overflow-y-auto divide-y divide-slate-100 rounded-lg border border-slate-200">
                  {health.backups.slice(0, 5).map((b: any) => (
                    <div key={b.filename} className="flex justify-between px-3 py-1.5 text-[11px] tabular-nums">
                      <span className="font-mono text-slate-700">{b.filename}</span>
                      <span className="text-slate-500">{b.size_kb} KB</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </Card>
      </div>

      {/* Data-Source Health Matrix */}
      <Card>
        <CardHeader
          title="Official Data-Source Health"
          subtitle="Real-time status of NSE, BSE, SEBI, and Yahoo Finance adapters"
        />
        <div className="grid grid-cols-1 gap-3 p-5 sm:grid-cols-2 lg:grid-cols-4 text-xs">
          {(health?.sources || []).slice(0, 4).map((s: any) => (
            <div key={s.source_name} className="rounded-lg border border-slate-200 p-3">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-slate-900">{s.source_name}</span>
                <Badge variant={s.status === "SUCCESS" ? "green" : s.status === "FAILED" ? "red" : "amber"}>
                  {s.status}
                </Badge>
              </div>
              <div className="mt-1.5 text-[11px] text-slate-500">
                Last run: {s.last_run_at ? formatLocalDateTime(s.last_run_at) : "Pending"}
              </div>
              {s.error_message && <div className="mt-1 text-[11px] text-rose-600">{s.error_message}</div>}
            </div>
          ))}
        </div>
      </Card>

      {/* Weights & Alert Rules */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader
            title="Horizon Profile & Evaluation Weights (Sum = 100)"
            subtitle={`Active Profile: ${horizonProfile.replace(/_/g, " ")}`}
          />
          <div className="space-y-3 p-5 text-xs">
            <div className="flex flex-wrap gap-1.5">
              {[
                { key: "BALANCED", label: "Balanced" },
                { key: "LONG_TERM", label: "Long-Term Investor" },
                { key: "LISTING_GAIN", label: "Listing Gains" },
                { key: "CUSTOM", label: "Custom" },
              ].map((p) => (
                <button
                  key={p.key}
                  onClick={() => saveHorizonProfile(p.key)}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium border transition ${
                    horizonProfile === p.key
                      ? "bg-slate-900 text-white border-slate-900"
                      : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
                  }`}
                >
                  {p.label}
                </button>
              ))}
            </div>
            <div className="grid grid-cols-2 gap-3">
              {Object.entries(weights).map(([k, v]) => (
                <div key={k}>
                  <label className="block capitalize text-slate-600">{k.replace("_", " & ")}</label>
                  <input
                    type="number"
                    value={v}
                    onChange={(e) => setWeights({ ...weights, [k]: Number(e.target.value) })}
                    className="mt-1 w-full rounded-lg border border-slate-200 px-2.5 py-1.5 tabular-nums"
                  />
                </div>
              ))}
            </div>
            <div className="flex items-center justify-between pt-2">
              <span className={weightSum === 100 ? "text-emerald-700 font-medium" : "text-rose-600 font-medium"}>
                Total: {weightSum} / 100
              </span>
              <button
                onClick={saveWeights}
                disabled={weightSum !== 100}
                className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 font-medium text-white disabled:opacity-40"
              >
                <Save className="h-3.5 w-3.5" /> Save Weights
              </button>
            </div>
          </div>
        </Card>

        {alerts && (
          <Card>
            <CardHeader title="Automated Alert Triggers" />
            <div className="grid grid-cols-1 gap-2.5 p-5 text-xs sm:grid-cols-2">
              {[
                ["notify_high_score", "High-Scoring IPO"],
                ["notify_subscription_open", "Enters Subscription Window"],
                ["notify_subscription_spike", "Subscription Surge"],
                ["notify_major_risk", "Major Governance Risk"],
                ["notify_new_prospectus", "New DRHP / RHP Filed"],
                ["notify_listing_result", "Listing Result Available"],
              ].map(([key, label]) => (
                <label key={key} className="flex items-center gap-2 rounded-lg border border-slate-200 p-2.5">
                  <input
                    type="checkbox"
                    checked={!!alerts[key]}
                    onChange={(e) => setAlerts({ ...alerts, [key]: e.target.checked })}
                  />
                  <span className="font-medium text-slate-800">{label}</span>
                </label>
              ))}
            </div>
            <div className="flex justify-end border-t border-slate-100 px-5 py-3">
              <button
                onClick={saveAlerts}
                className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white"
              >
                <Save className="h-3.5 w-3.5" /> Save Alerts
              </button>
            </div>
          </Card>
        )}
      </div>

      {/* Logs */}
      <Card>
        <CardHeader title="Pipeline & Data-Source Execution Logs" />
        <div className="divide-y divide-slate-100 text-xs">
          {logs.map((l) => (
            <div key={l.id} className="flex items-center justify-between px-5 py-2.5">
              <div className="flex items-center gap-2">
                {l.status === "SUCCESS" ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                ) : (
                  <AlertTriangle className="h-4 w-4 text-rose-600" />
                )}
                <span className="font-semibold text-slate-900">{l.source_name}</span>
                <span className="font-mono text-slate-500">{l.task_name}</span>
                {l.error_message && <span className="text-rose-600">{l.error_message}</span>}
              </div>
              <span className="text-slate-500 tabular-nums">
                {l.records_fetched} fetched / {l.records_upserted} saved • {l.duration_ms}ms
              </span>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
