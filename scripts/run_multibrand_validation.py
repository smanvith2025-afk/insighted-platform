"""Live multi-brand Open-World Discovery & 8-query validation (strict ₹0 API budget).

Discovers real products from permitted free public sources across:
- ASUS: Zephyrus, Strix, TUF, Vivobook
- Lenovo: Legion, LOQ, Yoga, IdeaPad
- HP: Victus, Omen, Pavilion
- Dell: G15, G16, Inspiron, XPS
- Acer: Nitro, Predator, Swift, Aspire

Phase 1 calls `run_discovery_search()` directly inside the backend container so
18 multi-brand family lookups complete politely without hitting or weakening the
public HTTP IP rate limit.
Phase 2 runs all 8 natural-language validation queries through the real ranking
engine and prints exact metrics + top-5 breakdown + brand distribution.
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

from app.core.database import async_session_factory
from app.modules.discovery.open_world.orchestrator import run_discovery_search

SEED_FAMILY_QUERIES = [
    # Lenovo
    "Lenovo Legion 5",
    "Lenovo LOQ 15",
    "Lenovo Yoga Slim 7",
    "Lenovo IdeaPad Slim 5",
    # HP
    "HP Victus 15",
    "HP Omen 16",
    "HP Pavilion Plus 14",
    # Dell
    "Dell G15",
    "Dell G16",
    "Dell Inspiron 14",
    "Dell XPS 14",
    # Acer
    "Acer Nitro V 15",
    "Acer Predator Helios Neo 16",
    "Acer Swift Go 14",
    "Acer Aspire 5",
    # ASUS (diverse non-Zephyrus lines too)
    "ASUS ROG Strix G16",
    "ASUS TUF Gaming A15",
    "ASUS Vivobook S 15",
]

VALIDATION_QUERIES = [
    "Best programming laptop under ₹90,000",
    "Best laptop for programming and light video editing under ₹1 lakh",
    "Lightweight laptop with excellent display quality",
    "Gaming laptop with good battery life",
    "Best laptop for AI/ML development",
    "Best all-round laptop for a CSE student",
    "Laptop with RTX 4060 or better and 32GB RAM",
    "Best laptop for simulations and engineering workloads",
]


async def _run() -> int:
    run_seed = "--skip-seed" not in sys.argv
    if run_seed:
        print("=== PHASE 1: LIVE MULTI-BRAND FAMILY DISCOVERY (₹0 FREE SOURCES) ===", flush=True)
        for fq in SEED_FAMILY_QUERIES:
            try:
                async with async_session_factory() as db:
                    d = await run_discovery_search(
                        db,
                        raw_query=fq,
                        category="laptops-workstations",
                        trigger_external=True,
                        bypass_cache=True,
                        per_source_timeout_seconds=18.0,
                    )
                    await db.commit()
                ext_new = len(d.get("initial_verified_discoveries") or [])
                statuses = {
                    s["source_key"]: f"{s.get('status')}({s.get('candidates_extracted', 0)})"
                    for s in (d.get("source_status_summary") or [])
                    if s.get("status") not in {"restricted", "approval_required", "disabled"}
                    and (s.get("candidates_extracted", 0) > 0 or s.get("status") == "succeeded")
                }
                print(
                    f"[SEED] {fq:30s} status={d.get('status'):9s} new={ext_new:2d} "
                    f"local={len(d.get('local_matches') or []):2d} srcs={statuses}",
                    flush=True,
                )
            except Exception as exc:
                print(f"[SEED_ERR] {fq:30s} err={type(exc).__name__}: {exc}", flush=True)
            await asyncio.sleep(0.5)

    print("\n=== PHASE 2: 8 LIVE VALIDATION QUERIES (AFTER BRAND-NEUTRAL MCDA) ===", flush=True)
    report_rows: list[dict[str, Any]] = []
    total_top5_slots = 0
    total_zephyrus_top5 = 0
    total_asus_top5 = 0

    for idx, q in enumerate(VALIDATION_QUERIES, 1):
        async with async_session_factory() as db:
            d = await run_discovery_search(
                db,
                raw_query=q,
                trigger_external=False,
                bypass_cache=True,
            )
            await db.commit()
        items = d.get("unified_results") or []
        brands_all = sorted({str(it.get("brand") or "Unknown") for it in items})
        fams_all = sorted({str(it.get("family_slug") or it.get("product_id")) for it in items})
        verified_specs = sum(int((it.get("evidence_summary") or {}).get("verified_spec_count") or 0) for it in items)
        priced = sum(1 for it in items if it.get("price_inr") is not None)
        pro_revs = sum(int((it.get("evidence_summary") or {}).get("pro_review_count") or 0) for it in items)
        owner_revs = sum(int((it.get("evidence_summary") or {}).get("owner_review_count") or 0) for it in items)

        top5 = items[:5]
        top5_brands: dict[str, int] = {}
        for it in top5:
            b = str(it.get("brand") or "Unknown")
            top5_brands[b] = top5_brands.get(b, 0) + 1
            total_top5_slots += 1
            if "zephyrus" in str(it.get("title") or "").lower():
                total_zephyrus_top5 += 1
            if b.lower() == "asus":
                total_asus_top5 += 1

        print(
            f"\nQ{idx}: {q}\n"
            f"   returned={len(items)} brands={brands_all} families={len(fams_all)} "
            f"verified_specs={verified_specs} priced={priced} pro_revs={pro_revs} owner_revs={owner_revs}\n"
            f"   top5_brands={top5_brands}",
            flush=True,
        )
        top5_out = []
        for rank, it in enumerate(top5, 1):
            ev = it.get("evidence_summary") or {}
            print(
                f"   #{rank} [{it.get('brand')}] {it.get('family_name') or it.get('title')} "
                f"({it.get('variant_label')}) fit={it.get('match_score')} "
                f"ev={it.get('evidence_confidence')} hc={it.get('hard_constraints_status')} "
                f"price={it.get('price_inr')} sibs=+{it.get('sibling_config_count', 0)} "
                f"scope={ev.get('review_scope')} "
                f"ok={it.get('satisfied_requirements')} fail={it.get('failed_requirements')}",
                flush=True,
            )
            top5_out.append(
                {
                    "rank": rank,
                    "brand": it.get("brand"),
                    "title": it.get("family_name") or it.get("title"),
                    "variant_label": it.get("variant_label"),
                    "match_score": it.get("match_score"),
                    "evidence_confidence": it.get("evidence_confidence"),
                    "hard_constraints_status": it.get("hard_constraints_status"),
                    "price_inr": it.get("price_inr"),
                    "sibling_config_count": it.get("sibling_config_count", 0),
                    "satisfied_requirements": it.get("satisfied_requirements"),
                    "failed_requirements": it.get("failed_requirements"),
                    "unverified_requirements": it.get("unverified_requirements"),
                }
            )
        report_rows.append(
            {
                "query_index": idx,
                "query": q,
                "returned": len(items),
                "brands": brands_all,
                "distinct_families": len(fams_all),
                "verified_specs": verified_specs,
                "priced": priced,
                "pro_reviews": pro_revs,
                "owner_reviews": owner_revs,
                "top5_brands": top5_brands,
                "top5": top5_out,
            }
        )

    print(
        f"\nSUMMARY: total_top5_slots={total_top5_slots} "
        f"zephyrus_slots={total_zephyrus_top5} ({100.0 * total_zephyrus_top5 / max(1, total_top5_slots):.1f}%) "
        f"asus_slots={total_asus_top5} ({100.0 * total_asus_top5 / max(1, total_top5_slots):.1f}%)",
        flush=True,
    )
    if "--json" in sys.argv:
        print("JSON_REPORT=" + json.dumps(report_rows), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run()))
