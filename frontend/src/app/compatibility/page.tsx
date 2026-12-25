"use client";

import React, { useEffect, useState } from "react";
import { StatusBadge, type BadgeTone } from "@/components/status-badge";
import { API_BASE_URL } from "@/lib/api";

interface SoftwareProfileItem {
  slug: string;
  name: string;
  version: string;
  branch_tags: string[];
  os_supported: string[];
  arch_supported: string[];
  min_ram_gb: number;
  recommended_ram_gb: number;
  min_storage_gb: number;
  requires_cuda: boolean;
  provenance_note: string;
}

interface RuleCheck {
  rule_id: string;
  severity: string;
  status: "pass" | "warn" | "fail" | "unknown";
  measured_value: string | null;
  required_value: string;
  explanation: string;
}

interface EvalItem {
  software_slug: string;
  software_name: string;
  software_version: string;
  verdict: string;
  score: number | null;
  checks: RuleCheck[];
  missing_specs: string[];
  limitations: string[];
  provenance_note: string;
}

const VERDICT_TONE: Record<string, BadgeTone> = {
  compatible: "ok",
  compatible_with_limitations: "warn",
  incompatible: "error",
  insufficient_evidence: "neutral",
};

export default function CompatibilityPage() {
  const [profiles, setProfiles] = useState<SoftwareProfileItem[]>([]);
  const [selectedSlugs, setSelectedSlugs] = useState<string[]>(["solidworks-2024", "matlab-r2024b"]);
  const [osVal, setOsVal] = useState("Windows 11 64-bit");
  const [cpuVal, setCpuVal] = useState("Intel Core i7-13700H");
  const [ramVal, setRamVal] = useState("16 GB");
  const [storageVal, setStorageVal] = useState("512 GB");
  const [gpuVal, setGpuVal] = useState("NVIDIA RTX 4060");
  const [evalResults, setEvalResults] = useState<EvalItem[]>([]);
  const [overall, setOverall] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  // Electrical pair state
  const [srcName, setSrcName] = useState("Arduino Uno R3");
  const [srcV, setSrcV] = useState("5");
  const [tgtName, setTgtName] = useState("ESP32-WROOM-32");
  const [tgtV, setTgtV] = useState("3.3");
  const [srcMa, setSrcMa] = useState("50");
  const [tgtMa, setTgtMa] = useState("240");
  const [hwResult, setHwResult] = useState<{
    verdict: string;
    issues: string[];
    required_accessories: string[];
  } | null>(null);

  useEffect(() => {
    fetch(`${API_BASE_URL}/api/v1/compatibility/software`)
      .then((r) => r.json())
      .then((j) => setProfiles(j.data ?? []))
      .catch(() => {
        /* ignore preload error */
      });
  }, []);

  const toggleSlug = (slug: string) => {
    setSelectedSlugs((prev) =>
      prev.includes(slug) ? prev.filter((s) => s !== slug) : [...prev, slug],
    );
  };

  const handleEvaluateSoftware = async (e: React.FormEvent) => {
    e.preventDefault();
    if (selectedSlugs.length === 0) {
      setErr("Select at least one engineering software profile.");
      return;
    }
    setErr(null);
    try {
      const res = await fetch(`${API_BASE_URL}/api/v1/compatibility/evaluate-variant`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          software_slugs: selectedSlugs,
          override_specs: {
            os: osVal,
            cpu: cpuVal,
            ram_gb: ramVal,
            storage_gb: storageVal,
            gpu: gpuVal,
          },
        }),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail ?? `HTTP ${res.status}`);
      setOverall(json.data.overall_verdict);
      setEvalResults(json.data.evaluations ?? []);
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Evaluation failed.");
    }
  };

  const handleEvaluateHardware = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      const res = await fetch(`${API_BASE_URL}/api/v1/compatibility/evaluate-hardware-pair`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_name: srcName,
          source_logic_v: srcV ? Number(srcV) : null,
          target_name: tgtName,
          target_logic_v: tgtV ? Number(tgtV) : null,
          source_max_ma: srcMa ? Number(srcMa) : null,
          target_draw_ma: tgtMa ? Number(tgtMa) : null,
        }),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail ?? `HTTP ${res.status}`);
      setHwResult(json.data);
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Electrical check failed.");
    }
  };

  return (
    <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold text-[#e6ecf5]">
          Engineering Compatibility Solver
        </h1>
        <p className="text-sm text-[#98a4b8]">
          Deterministic OS, CPU architecture, RAM, storage, CUDA compute-capability, and
          electrical logic-level compatibility checks with zero guesswork.
        </p>
      </div>

      {err && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-200">
          {err}
        </div>
      )}

      <section className="space-y-4 rounded-xl border border-[#232b3b] bg-[#121721] p-6">
        <h2 className="text-base font-semibold text-[#e6ecf5]">
          Laptop / Workstation vs. Engineering Software
        </h2>
        <div className="flex flex-wrap gap-2">
          {profiles.map((p) => (
            <button
              key={p.slug}
              type="button"
              onClick={() => toggleSlug(p.slug)}
              className={`rounded-lg border px-3 py-1.5 text-xs transition-colors ${
                selectedSlugs.includes(p.slug)
                  ? "border-[#38bdf8] bg-[#171d2a] text-[#38bdf8]"
                  : "border-[#232b3b] bg-[#0b0e14] text-[#98a4b8]"
              }`}
            >
              {p.name} {p.version}
            </button>
          ))}
        </div>

        <form onSubmit={handleEvaluateSoftware} className="grid gap-3 sm:grid-cols-5">
          <input
            value={osVal}
            onChange={(e) => setOsVal(e.target.value)}
            placeholder="OS (e.g., Windows 11)"
            className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
          />
          <input
            value={cpuVal}
            onChange={(e) => setCpuVal(e.target.value)}
            placeholder="CPU"
            className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
          />
          <input
            value={ramVal}
            onChange={(e) => setRamVal(e.target.value)}
            placeholder="RAM (e.g., 16 GB)"
            className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
          />
          <input
            value={storageVal}
            onChange={(e) => setStorageVal(e.target.value)}
            placeholder="Storage (e.g., 512 GB)"
            className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
          />
          <input
            value={gpuVal}
            onChange={(e) => setGpuVal(e.target.value)}
            placeholder="GPU (e.g., RTX 4060)"
            className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
          />
          <div className="sm:col-span-5">
            <button
              type="submit"
              className="rounded-lg bg-[#38bdf8] px-4 py-2 text-xs font-semibold text-[#0b0e14]"
            >
              Evaluate Compatibility
            </button>
          </div>
        </form>

        {overall && (
          <div className="space-y-3 border-t border-[#232b3b] pt-4">
            <div className="flex items-center gap-2 text-xs text-[#98a4b8]">
              <span>Overall Verdict:</span>
              <StatusBadge label={overall.replace(/_/g, " ")} tone={VERDICT_TONE[overall] ?? "neutral"} />
            </div>
            <div className="grid gap-3 md:grid-cols-2">
              {evalResults.map((ev) => (
                <div
                  key={ev.software_slug}
                  className="space-y-2 rounded-lg border border-[#232b3b] bg-[#0b0e14] p-4 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="font-semibold text-[#e6ecf5]">
                      {ev.software_name} {ev.software_version}
                    </div>
                    <StatusBadge
                      label={ev.verdict.replace(/_/g, " ")}
                      tone={VERDICT_TONE[ev.verdict] ?? "neutral"}
                    />
                  </div>
                  <ul className="space-y-1">
                    {ev.checks.map((c) => (
                      <li key={c.rule_id} className="text-[11px] text-[#98a4b8]">
                        <strong className="uppercase text-[#e6ecf5]">{c.status}</strong>{" "}
                        {c.rule_id}: {c.explanation}
                      </li>
                    ))}
                  </ul>
                  <p className="text-[10px] text-[#98a4b8]">{ev.provenance_note}</p>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      <section className="space-y-4 rounded-xl border border-[#232b3b] bg-[#121721] p-6">
        <h2 className="text-base font-semibold text-[#e6ecf5]">
          Hardware Logic-Voltage &amp; Current Checker
        </h2>
        <form onSubmit={handleEvaluateHardware} className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <input
            value={srcName}
            onChange={(e) => setSrcName(e.target.value)}
            placeholder="Source board"
            className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
          />
          <input
            type="number"
            step="0.1"
            value={srcV}
            onChange={(e) => setSrcV(e.target.value)}
            placeholder="Source V"
            className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
          />
          <input
            value={tgtName}
            onChange={(e) => setTgtName(e.target.value)}
            placeholder="Target module"
            className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
          />
          <input
            type="number"
            step="0.1"
            value={tgtV}
            onChange={(e) => setTgtV(e.target.value)}
            placeholder="Target V"
            className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
          />
          <input
            type="number"
            value={srcMa}
            onChange={(e) => setSrcMa(e.target.value)}
            placeholder="Max mA"
            className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
          />
          <input
            type="number"
            value={tgtMa}
            onChange={(e) => setTgtMa(e.target.value)}
            placeholder="Draw mA"
            className="rounded-md border border-[#232b3b] bg-[#0b0e14] px-2.5 py-1.5 text-xs text-[#e6ecf5]"
          />
          <div className="sm:col-span-3 lg:col-span-6">
            <button
              type="submit"
              className="rounded-lg border border-[#38bdf8]/50 bg-[#171d2a] px-4 py-2 text-xs font-semibold text-[#38bdf8]"
            >
              Check Electrical Pair
            </button>
          </div>
        </form>

        {hwResult && (
          <div className="space-y-2 rounded-lg border border-[#232b3b] bg-[#0b0e14] p-4 text-xs">
            <StatusBadge
              label={hwResult.verdict.replace(/_/g, " ")}
              tone={VERDICT_TONE[hwResult.verdict] ?? "neutral"}
            />
            {hwResult.issues.length > 0 && (
              <ul className="list-disc space-y-0.5 pl-5 text-amber-300">
                {hwResult.issues.map((iss, i) => (
                  <li key={i}>{iss}</li>
                ))}
              </ul>
            )}
            {hwResult.required_accessories.length > 0 && (
              <div className="text-[#e6ecf5]">
                <strong>Required accessories:</strong> {hwResult.required_accessories.join(" · ")}
              </div>
            )}
          </div>
        )}
      </section>
    </main>
  );
}
