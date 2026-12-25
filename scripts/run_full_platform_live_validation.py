"""Full Open-World Product Research Platform Live Validation (strict ₹0 API budget).

Executes against real PostgreSQL and permitted free public sources:
- Part A: 10-brand live discovery (MSI, Samsung, LG, Microsoft, Apple, HP, Dell, Acer, Lenovo, ASUS)
          + Vishal Peripherals permitted Indian retailer INR pricing feed.
- Part B: Automatic specification enrichment backfill across incomplete multi-brand laptop variants.
- Part C: Real multi-category review extraction (Notebookcheck pro, YouTube independent reviewers,
          HN Algolia engineer/owner reports, StackExchange SuperUser, PrimeABGB customer reviews)
          with deduplication, LightGBM+TreeSHAP auditing, 12-topic sentiment & conflict tracking.
- Part D: All 8 natural-language validation queries + 2 real multi-brand fair comparisons.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from sqlalchemy import func, select, text

from app.core.database import async_session_factory
from app.modules.discovery.comparison import build_fair_comparison
from app.modules.discovery.models import Brand, Product, ProductCategory, ProductVariant
from app.modules.discovery.open_world.orchestrator import run_discovery_search
from app.modules.reviews.collector import collect_reviews_for_variant
from app.modules.reviews.models import ProfessionalReview, Review
from app.modules.specifications.enrichment import enrich_variant_specifications
from app.modules.specifications.models import ProductSpecification

NEW_BRAND_QUERIES = [
    # MSI
    "MSI Katana 15",
    "MSI Stealth 16",
    "MSI Prestige 14",
    # Samsung
    "Samsung Galaxy Book4 Pro",
    # LG
    "LG Gram 16",
    # Microsoft
    "Microsoft Surface Laptop 7",
    # Apple
    "Apple MacBook Air 13",
    "Apple MacBook Pro 14",
    # Expand HP / Dell / Acer lines requested
    "HP Envy x360",
    "Dell Alienware m16",
    "Acer TravelMate P4",
    # Trigger Vishal Peripherals multi-brand INR pricing sync
    "gaming laptop",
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


async def _snapshot_inventory(db: Any) -> dict[str, Any]:
    rows = (
        await db.execute(
            text("""
                SELECT COALESCE(b.name, 'None') AS brand,
                       COUNT(DISTINCT p.id) AS products,
                       COUNT(DISTINCT v.id) AS variants,
                       COUNT(DISTINCT s.id) AS specs,
                       COUNT(DISTINCT o.id) FILTER (WHERE o.is_active) AS active_offers,
                       COUNT(DISTINCT pr.id) AS pro_reviews,
                       COUNT(DISTINCT rv.id) AS owner_reviews
                FROM products p
                JOIN product_categories c ON c.id = p.category_id
                LEFT JOIN brands b ON b.id = p.brand_id
                LEFT JOIN product_variants v ON v.product_id = p.id
                LEFT JOIN product_specifications s ON s.variant_id = v.id
                LEFT JOIN offers o ON o.variant_id = v.id
                LEFT JOIN professional_reviews pr ON pr.product_id = p.id
                LEFT JOIN reviews rv ON rv.variant_id = v.id
                WHERE c.slug = 'laptops-workstations'
                GROUP BY 1 ORDER BY variants DESC
            """)
        )
    ).all()
    totals = (
        await db.execute(
            text("""
                SELECT
                  (SELECT COUNT(*) FROM products) AS products,
                  (SELECT COUNT(*) FROM product_variants) AS variants,
                  (SELECT COUNT(*) FROM product_specifications) AS specs,
                  (SELECT COUNT(*) FROM offers WHERE is_active = true) AS active_offers,
                  (SELECT COUNT(*) FROM professional_reviews) AS pro_reviews,
                  (SELECT COUNT(*) FROM benchmark_measurements) AS benchmarks,
                  (SELECT COUNT(*) FROM reviews) AS reviews,
                  (SELECT COUNT(*) FROM review_authenticity_assessments) AS auth_assessments,
                  (SELECT COUNT(*) FROM review_topic_sentiments) AS topic_rows
            """)
        )
    ).one()
    return {
        "brands": [dict(r._mapping) for r in rows],
        "totals": dict(totals._mapping),
    }


async def _run() -> int:
    async with async_session_factory() as db:
        before = await _snapshot_inventory(db)
    print("=== BEFORE SNAPSHOT ===", flush=True)
    print("TOTALS:", before["totals"], flush=True)
    for b in before["brands"]:
        print(" ", b, flush=True)

    # PART A: 10-Brand Live Discovery + Vishal Peripherals INR pricing
    print("\n=== PART A: 10-BRAND LIVE DISCOVERY & VISHAL PERIPHERALS INR FEED ===", flush=True)
    for fq in NEW_BRAND_QUERIES:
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
            srcs = {
                s["source_key"]: f"{s.get('status')}({s.get('candidates_extracted', 0)})"
                for s in (d.get("source_status_summary") or [])
                if s.get("status") not in {"restricted", "approval_required", "disabled"}
                and (s.get("candidates_extracted", 0) > 0 or s.get("status") == "succeeded")
            }
            print(
                f"[DISC] {fq:30s} status={d.get('status'):9s} "
                f"new={len(d.get('initial_verified_discoveries') or []):2d} srcs={srcs}",
                flush=True,
            )
        except Exception as exc:
            print(f"[DISC_ERR] {fq:30s} {type(exc).__name__}: {exc}", flush=True)
        await asyncio.sleep(0.4)

    # PART B: Automatic Spec Enrichment Backfill across sparse multi-brand laptops
    print("\n=== PART B: AUTOMATIC SPEC ENRICHMENT BACKFILL ===", flush=True)
    spec_added_total = 0
    bm_added_total = 0
    spec_enriched_variants = 0
    async with async_session_factory() as db:
        sparse_rows = (
            await db.execute(
                select(ProductVariant.id, Product.title, func.count(ProductSpecification.id))
                .join(Product, Product.id == ProductVariant.product_id)
                .join(ProductCategory, ProductCategory.id == Product.category_id)
                .outerjoin(ProductSpecification, ProductSpecification.variant_id == ProductVariant.id)
                .where(
                    Product.is_active.is_(True),
                    Product.deleted_at.is_(None),
                    ProductCategory.slug == "laptops-workstations",
                )
                .group_by(ProductVariant.id, Product.title)
                .having(func.count(ProductSpecification.id) < 10)
                .order_by(func.count(ProductSpecification.id).asc())
                .limit(20)
            )
        ).all()
        for vid, title, before_sc in sparse_rows:
            res = await enrich_variant_specifications(db, vid, bypass_lock=True)
            added = int(res.get("added_specs") or 0)
            bms = int(res.get("benchmarks_added") or 0)
            spec_added_total += added
            bm_added_total += bms
            if added > 0:
                spec_enriched_variants += 1
            print(
                f"[SPEC] {title[:42]:42s} before={before_sc:2d} +{added:2d} "
                f"bm+{bms:2d} {res.get('before_completeness_pct')}->{res.get('after_completeness_pct')}% "
                f"({res.get('status')})",
                flush=True,
            )
        await db.commit()
    print(
        f"PART_B_SUMMARY: variants_processed={len(sparse_rows)} "
        f"variants_enriched={spec_enriched_variants} added_specs={spec_added_total} added_benchmarks={bm_added_total}",
        flush=True,
    )

    # PART C: Real Multi-Source Review Extraction across 10 Manufacturers
    print("\n=== PART C: REAL MULTI-SOURCE REVIEW EXTRACTION (10 BRANDS) ===", flush=True)
    rev_telemetry: dict[str, Any] = {
        "variants_researched": 0,
        "reviews_retrieved": 0,
        "new_reviews_added": 0,
        "new_pro_reviews_added": 0,
        "dedup_skipped": 0,
        "match_levels": {"exact_configuration": 0, "closely_related": 0, "family_level": 0, "unresolved": 0},
        "source_statuses_sample": {},
    }
    async with async_session_factory() as db:
        # Pick 1-2 representative variants per manufacturer (preferring variants with 0 reviews)
        brand_targets = (
            await db.execute(
                select(Brand.name, ProductVariant.id, Product.family_name, Product.title, func.count(Review.id))
                .join(Product, Product.brand_id == Brand.id)
                .join(ProductCategory, ProductCategory.id == Product.category_id)
                .join(ProductVariant, ProductVariant.product_id == Product.id)
                .outerjoin(Review, Review.variant_id == ProductVariant.id)
                .where(ProductCategory.slug == "laptops-workstations")
                .group_by(Brand.name, ProductVariant.id, Product.family_name, Product.title)
                .order_by(Brand.name, func.count(Review.id).asc())
            )
        ).all()
        picked: list[tuple[str, Any, str]] = []
        per_brand: dict[str, int] = {}
        seen_fams: set[str] = set()
        for bname, vid, fname, ptitle, _rc in brand_targets:
            fam_label = fname or ptitle
            if per_brand.get(bname, 0) >= 2 or fam_label in seen_fams:
                continue
            per_brand[bname] = per_brand.get(bname, 0) + 1
            seen_fams.add(fam_label)
            picked.append((bname, vid, fam_label))

        for bname, vid, fam_label in picked:
            res = await collect_reviews_for_variant(db, vid, bypass_lock=True)
            rev_telemetry["variants_researched"] += 1
            rev_telemetry["reviews_retrieved"] += int(res.get("reviews_retrieved") or 0)
            rev_telemetry["new_reviews_added"] += int(res.get("added_reviews") or 0)
            rev_telemetry["new_pro_reviews_added"] += int(res.get("added_pro_reviews") or 0)
            rev_telemetry["dedup_skipped"] += int(res.get("deduplicated_skipped") or 0)
            for mk, mv in (res.get("match_level_counts") or {}).items():
                rev_telemetry["match_levels"][mk] = rev_telemetry["match_levels"].get(mk, 0) + int(mv)
            rev_telemetry["source_statuses_sample"] = res.get("source_statuses") or {}
            print(
                f"[REV] [{bname:9s}] {fam_label[:34]:34s} ret={res.get('reviews_retrieved', 0):2d} "
                f"+rev={res.get('added_reviews', 0):2d} +pro={res.get('added_pro_reviews', 0):2d} "
                f"dup={res.get('deduplicated_skipped', 0):2d} topics={res.get('topics_updated', 0):2d} "
                f"lvls={res.get('match_level_counts')}",
                flush=True,
            )
            await asyncio.sleep(0.25)
        await db.commit()
    print("PART_C_SUMMARY:", json.dumps(rev_telemetry), flush=True)

    # AFTER SNAPSHOT
    async with async_session_factory() as db:
        after = await _snapshot_inventory(db)
    print("\n=== AFTER SNAPSHOT ===", flush=True)
    print("TOTALS:", after["totals"], flush=True)
    for b in after["brands"]:
        print(" ", b, flush=True)

    # PART D1: All 8 Validation Queries
    print("\n=== PART D1: 8 LIVE VALIDATION QUERIES ===", flush=True)
    total_slots = 0
    zeph_slots = 0
    asus_slots = 0
    for idx, q in enumerate(VALIDATION_QUERIES, 1):
        async with async_session_factory() as db:
            d = await run_discovery_search(db, raw_query=q, trigger_external=False, bypass_cache=True)
            await db.commit()
        items = d.get("unified_results") or []
        top5 = items[:5]
        brands_top5: dict[str, int] = {}
        for it in top5:
            b = str(it.get("brand") or "Unknown")
            brands_top5[b] = brands_top5.get(b, 0) + 1
            total_slots += 1
            if "zephyrus" in str(it.get("title") or "").lower():
                zeph_slots += 1
            if b.lower() == "asus":
                asus_slots += 1
        print(f"Q{idx}: {q} | returned={len(items)} brands={sorted({str(i.get('brand')) for i in items})} top5={brands_top5}", flush=True)
        for r, it in enumerate(top5, 1):
            print(
                f"   #{r} [{it.get('brand')}] {it.get('family_name') or it.get('title')} "
                f"fit={it.get('match_score')} ev={it.get('evidence_confidence')} hc={it.get('hard_constraints_status')} "
                f"price={it.get('price_inr')}",
                flush=True,
            )
    print(
        f"RANKING_SHARE: zephyrus={zeph_slots}/{total_slots} ({100.0 * zeph_slots / max(1, total_slots):.1f}%) "
        f"asus={asus_slots}/{total_slots} ({100.0 * asus_slots / max(1, total_slots):.1f}%)",
        flush=True,
    )

    # PART D2: Two Real Multi-Brand Fair Comparisons
    print("\n=== PART D2: TWO REAL MULTI-BRAND FAIR COMPARISONS ===", flush=True)
    async with async_session_factory() as db:
        hp_v = (
            await db.execute(
                select(ProductVariant.id)
                .join(Product, Product.id == ProductVariant.product_id)
                .where(Product.title.ilike("%Victus 15%"), ProductVariant.variant_label.ilike("%FA1317TX%"))
                .limit(1)
            )
        ).scalar_one_or_none()
        len_loq = (
            await db.execute(
                select(ProductVariant.id)
                .join(Product, Product.id == ProductVariant.product_id)
                .where(Product.title.ilike("%LOQ%"), ProductVariant.variant_label.ilike("%83JC00GDIN%"))
                .limit(1)
            )
        ).scalar_one_or_none()
        if hp_v and len_loq:
            cmp1 = await build_fair_comparison(
                db, variant_ids=[hp_v, len_loq], workload="programming", auto_research=False
            )
            print("CMP1 (HP Victus 15 vs Lenovo LOQ 15 under ₹90k):", json.dumps(cmp1["verdict"]), flush=True)
            for h in cmp1["headers"]:
                print(
                    f"   [{h['brand_name']}] {h['product_title']} fit={h['match_score']} "
                    f"ev={h['evidence_confidence']} specs={h['spec_completeness_pct']}% price={h['price_inr']} "
                    f"revs={h['category_counts']}",
                    flush=True,
                )

        # Comparison 2: Lenovo ThinkPad T1g / Legion vs HP Omen 16 / Acer Predator
        t1g = (
            await db.execute(
                select(ProductVariant.id)
                .join(Product, Product.id == ProductVariant.product_id)
                .where(Product.title.ilike("%ThinkPad T1g%"))
                .limit(1)
            )
        ).scalar_one_or_none()
        omen = (
            await db.execute(
                select(ProductVariant.id)
                .join(Product, Product.id == ProductVariant.product_id)
                .where(Product.title.ilike("%Omen 16%"), ProductVariant.variant_label.ilike("%RTX 4080%"))
                .limit(1)
            )
        ).scalar_one_or_none()
        if t1g and omen:
            cmp2 = await build_fair_comparison(
                db, variant_ids=[t1g, omen], workload="ai_ml", auto_research=False
            )
            print("CMP2 (Lenovo ThinkPad T1g vs HP Omen 16 AI/ML):", json.dumps(cmp2["verdict"]), flush=True)
            for h in cmp2["headers"]:
                print(
                    f"   [{h['brand_name']}] {h['product_title']} fit={h['match_score']} "
                    f"ev={h['evidence_confidence']} specs={h['spec_completeness_pct']}% price={h['price_inr']} "
                    f"revs={h['category_counts']}",
                    flush=True,
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run()))
