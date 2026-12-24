import { SystemHealthDashboard } from "@/components/system-health-card";
import { StatusBadge } from "@/components/status-badge";

export default function HomePage() {
  return (
    <main id="main-content" className="mx-auto max-w-6xl px-6 py-12">
      <header className="mb-10 border-b border-[#232b3b] pb-8">
        <div className="flex flex-wrap items-center gap-3">
          <span className="font-mono text-xs font-semibold tracking-widest text-[#38bdf8] uppercase">
            InsightEd
          </span>
          <StatusBadge label="Phase 2 · Project Foundation" tone="ok" />
          <StatusBadge label="INR · Modular Monolith" tone="neutral" />
        </div>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight text-[#e6ecf5] sm:text-4xl">
          Engineering Student Resource &amp; Shopping Intelligence
        </h1>
        <p className="mt-3 max-w-3xl text-sm leading-relaxed text-[#98a4b8]">
          Clean greenfield foundation running Next.js 15, React 19, FastAPI (Python 3.12),
          PostgreSQL 16 (46-table normalized schema with UUIDv7 keys), Redis 7, and Celery worker
          infrastructure. Live readiness probes appear below — product, price, and review features
          begin in Phases 3–8 with zero synthetic placeholder records.
        </p>
      </header>

      <SystemHealthDashboard />
    </main>
  );
}
