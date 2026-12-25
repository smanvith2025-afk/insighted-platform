"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { StatusBadge } from "@/components/status-badge";
import { API_BASE_URL } from "@/lib/api";
import { formatINR } from "@/lib/format";

interface ChatCitation {
  variant_id: string | null;
  product_slug: string | null;
  title: string;
  model_number: string | null;
  price_inr: string | null;
  price_state: string;
  compatibility_verdict: string | null;
  source_note: string;
}

interface ChatResult {
  provider_used: string;
  answer: string;
  grounding_mode: string;
  fallback_reason?: string | null;
  citations: ChatCitation[];
  missing_information: string[];
  numeric_verification: { verified: boolean; unverified_numbers: string[] };
  injection_warning: boolean;
  disclaimer: string;
}

interface BomItem {
  slot_role: string;
  variant_id?: string | null;
  product_slug?: string | null;
  title: string;
  model_number: string | null;
  quantity: number;
  unit_price_inr: string | null;
  price_state: string;
  auto_added_accessory: boolean;
  note: string;
}

interface BomResult {
  goal: string;
  budget_inr: string;
  items: BomItem[];
  known_subtotal_inr: string;
  remaining_budget_inr: string;
  unpriced_items_count: number;
  csv_export: string;
  disclaimer: string;
}

export default function AssistantPage() {
  const router = useRouter();
  const [tab, setTab] = useState<"chat" | "bom">("chat");
  const [message, setMessage] = useState("");
  const [budgetCap, setBudgetCap] = useState("");
  const [chatResult, setChatResult] = useState<ChatResult | null>(null);
  const [streamPreview, setStreamPreview] = useState("");
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const [bomGoal, setBomGoal] = useState("Arduino ESP32 IoT sensor kit");
  const [bomBudget, setBomBudget] = useState("15000");
  const [bomResult, setBomResult] = useState<BomResult | null>(null);

  const handleChat = async (e: React.FormEvent) => {
    e.preventDefault();
    if (message.trim().length < 2) return;
    setLoading(true);
    setErr(null);
    setStreamPreview("");
    const bodyPayload = JSON.stringify({
      message: message.trim(),
      max_budget_inr: budgetCap.trim() ? budgetCap.trim() : null,
      include_unpriced: true,
    });
    try {
      const res = await fetch(`${API_BASE_URL}/api/v1/assistant/chat/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: bodyPayload,
      });
      if (!res.ok || !res.body) {
        const fb = await fetch(`${API_BASE_URL}/api/v1/assistant/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: bodyPayload,
        });
        const json = await fb.json();
        if (!fb.ok) throw new Error(json.detail ?? `HTTP ${fb.status}`);
        setChatResult(json.data);
        return;
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let receivedResult = false;
      const lines: string[] = [];

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split("\n\n");
        buffer = events.pop() ?? "";
        for (const evt of events) {
          const eventLine = evt.split("\n").find((l) => l.startsWith("event:"));
          const dataLine = evt.split("\n").find((l) => l.startsWith("data:"));
          if (!eventLine || !dataLine) continue;
          const evType = eventLine.slice(6).trim();
          const dataRaw = dataLine.slice(5).trim();
          if (evType === "token") {
            const parsed = JSON.parse(dataRaw) as { text?: string };
            if (typeof parsed.text === "string") {
              lines.push(parsed.text);
              setStreamPreview(lines.join("\n"));
            }
          } else if (evType === "result") {
            const parsed = JSON.parse(dataRaw) as ChatResult;
            setChatResult(parsed);
            receivedResult = true;
          }
        }
      }
      if (!receivedResult) {
        const fb = await fetch(`${API_BASE_URL}/api/v1/assistant/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: bodyPayload,
        });
        const json = await fb.json();
        if (!fb.ok) throw new Error(json.detail ?? `HTTP ${fb.status}`);
        setChatResult(json.data);
      }
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Assistant request failed.");
    } finally {
      setLoading(false);
    }
  };

  const handleBom = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setErr(null);
    try {
      const res = await fetch(`${API_BASE_URL}/api/v1/assistant/bom`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          goal: bomGoal.trim(),
          budget_inr: bomBudget.trim(),
          max_items: 6,
        }),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail ?? `HTTP ${res.status}`);
      setBomResult(json.data);
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "BOM generation failed.");
    } finally {
      setLoading(false);
    }
  };

  const downloadCsv = () => {
    if (!bomResult) return;
    const blob = new Blob([bomResult.csv_export], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "insighted-bom.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold text-[#e6ecf5]">Grounded AI Companion</h1>
        <p className="text-sm text-[#98a4b8]">
          Evidence-grounded recommendations, workload compatibility checks, numeric verification,
          and exportable Prompt-to-BOM generation. Zero invented products or prices.
        </p>
      </div>

      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => setTab("chat")}
          className={`rounded-lg px-4 py-2 text-xs font-semibold ${
            tab === "chat"
              ? "bg-[#38bdf8] text-[#0b0e14]"
              : "border border-[#232b3b] bg-[#121721] text-[#98a4b8]"
          }`}
        >
          Grounded Chat
        </button>
        <button
          type="button"
          onClick={() => setTab("bom")}
          className={`rounded-lg px-4 py-2 text-xs font-semibold ${
            tab === "bom"
              ? "bg-[#38bdf8] text-[#0b0e14]"
              : "border border-[#232b3b] bg-[#121721] text-[#98a4b8]"
          }`}
        >
          Prompt-to-BOM
        </button>
      </div>

      {err && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
          {err}
        </div>
      )}

      {tab === "chat" ? (
        <section className="space-y-4 rounded-xl border border-[#232b3b] bg-[#121721] p-6">
          <form onSubmit={handleChat} className="flex flex-col gap-3 sm:flex-row">
            <input
              type="text"
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              placeholder="e.g., I need a laptop for SolidWorks and MATLAB under ₹90,000"
              className="flex-1 rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-sm text-[#e6ecf5]"
            />
            <input
              type="number"
              min="1"
              value={budgetCap}
              onChange={(e) => setBudgetCap(e.target.value)}
              placeholder="Max ₹ (opt)"
              className="w-36 rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5]"
            />
            <button
              type="submit"
              disabled={loading}
              className="rounded-lg bg-[#38bdf8] px-4 py-2 text-xs font-semibold text-[#0b0e14] disabled:opacity-50"
            >
              {loading ? "Thinking…" : "Ask"}
            </button>
          </form>

          {loading && streamPreview && !chatResult && (
            <pre className="whitespace-pre-wrap rounded-lg border border-[#232b3b] bg-[#0b0e14] p-4 font-sans text-xs leading-relaxed text-[#98a4b8]">
              {streamPreview}
            </pre>
          )}

          {chatResult && (
            <div className="space-y-4 border-t border-[#232b3b] pt-4 text-xs">
              <div className="flex flex-wrap gap-2">
                <StatusBadge label={`Mode: ${chatResult.grounding_mode}`} tone="ok" />
                <StatusBadge label={`Provider: ${chatResult.provider_used}`} tone="neutral" />
                {chatResult.fallback_reason && (
                  <StatusBadge label={`Fallback: ${chatResult.fallback_reason}`} tone="warn" />
                )}
                <StatusBadge
                  label={
                    chatResult.numeric_verification.verified
                      ? "Numbers verified"
                      : "Unverified numbers flagged"
                  }
                  tone={chatResult.numeric_verification.verified ? "ok" : "error"}
                />
                {chatResult.injection_warning && (
                  <StatusBadge label="Prompt injection sanitized" tone="warn" />
                )}
              </div>

              <pre className="whitespace-pre-wrap rounded-lg border border-[#232b3b] bg-[#0b0e14] p-4 font-sans text-xs leading-relaxed text-[#e6ecf5]">
                {chatResult.answer}
              </pre>

              {chatResult.citations.length > 0 && (
                <div className="grid gap-2 sm:grid-cols-2">
                  {chatResult.citations.map((c, idx) => (
                    <div
                      key={idx}
                      className="rounded-lg border border-[#232b3b] bg-[#0b0e14] p-3"
                    >
                      <div className="font-semibold text-[#e6ecf5]">{c.title}</div>
                      <div className="mt-1 font-mono text-[11px] text-[#98a4b8]">
                        {c.price_inr ? formatINR(Number(c.price_inr)) : "Price unavailable"} ·{" "}
                        {c.price_state} · {c.source_note}
                      </div>
                      {c.product_slug && (
                        <Link
                          href={`/products/${encodeURIComponent(c.product_slug)}`}
                          className="mt-1 inline-block text-[#38bdf8] hover:underline"
                        >
                          Open product →
                        </Link>
                      )}
                    </div>
                  ))}
                </div>
              )}

              <p className="text-[10px] text-[#98a4b8]">{chatResult.disclaimer}</p>
            </div>
          )}
        </section>
      ) : (
        <section className="space-y-4 rounded-xl border border-[#232b3b] bg-[#121721] p-6">
          <form onSubmit={handleBom} className="flex flex-col gap-3 sm:flex-row">
            <input
              type="text"
              value={bomGoal}
              onChange={(e) => setBomGoal(e.target.value)}
              placeholder="Project goal (e.g., Arduino ESP32 IoT sensor kit)"
              className="flex-1 rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-sm text-[#e6ecf5]"
            />
            <input
              type="number"
              min="1"
              value={bomBudget}
              onChange={(e) => setBomBudget(e.target.value)}
              placeholder="Budget INR"
              className="w-36 rounded-lg border border-[#232b3b] bg-[#0b0e14] px-3 py-2 text-xs text-[#e6ecf5]"
            />
            <button
              type="submit"
              disabled={loading}
              className="rounded-lg bg-[#38bdf8] px-4 py-2 text-xs font-semibold text-[#0b0e14] disabled:opacity-50"
            >
              {loading ? "Building…" : "Generate BOM"}
            </button>
          </form>

          {bomResult && (
            <div className="space-y-3 border-t border-[#232b3b] pt-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="font-mono text-[#e6ecf5]">
                  Known Subtotal: {formatINR(Number(bomResult.known_subtotal_inr))} · Remaining:{" "}
                  {formatINR(Number(bomResult.remaining_budget_inr))} · Unpriced items:{" "}
                  {bomResult.unpriced_items_count}
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      window.sessionStorage.setItem(
                        "insighted_bom_draft",
                        JSON.stringify({ goal: bomResult.goal, items: bomResult.items }),
                      );
                      router.push("/groups/create?fromBom=1");
                    }}
                    className="rounded-md bg-[#38bdf8] px-3 py-1.5 text-xs font-semibold text-[#0b0e14]"
                  >
                    Create Group Purchase
                  </button>
                  <button
                    type="button"
                    onClick={downloadCsv}
                    className="rounded-md border border-[#38bdf8]/50 bg-[#171d2a] px-3 py-1.5 text-xs text-[#38bdf8]"
                  >
                    Export CSV
                  </button>
                </div>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-[#232b3b] text-[10px] uppercase tracking-wider text-[#98a4b8]">
                    <tr>
                      <th className="py-2 pr-4">Role</th>
                      <th className="py-2 pr-4">Component</th>
                      <th className="py-2 pr-4">Price</th>
                      <th className="py-2">Notes</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#232b3b]/60">
                    {bomResult.items.map((it, i) => (
                      <tr key={i}>
                        <td className="py-2 pr-4 font-mono text-[#98a4b8]">
                          {it.slot_role}
                          {it.auto_added_accessory ? " (safety)" : ""}
                        </td>
                        <td className="py-2 pr-4 font-medium text-[#e6ecf5]">{it.title}</td>
                        <td className="py-2 pr-4 font-mono text-[#e6ecf5]">
                          {it.unit_price_inr ? formatINR(Number(it.unit_price_inr)) : "Unavailable"}
                        </td>
                        <td className="py-2 text-[#98a4b8]">{it.note}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="text-[10px] text-[#98a4b8]">{bomResult.disclaimer}</p>
            </div>
          )}
        </section>
      )}
    </main>
  );
}
