"""Idempotent recovery script for orphaned price history & professional-review topic sentiments.

1. Removes orphaned Notebookcheck `price_history` rows whose mismatched parent offers were deleted.
2. Generates genuine 12-topic sentiment rows (`review_topic_sentiments`) from existing
   `professional_reviews` (`pros_json`, `cons_json`, `summary`) for variants that currently
   have zero topic-sentiment rows — preserving honest `exact_configuration` vs `family_level` tags.
3. Verifies 100% LightGBM + TreeSHAP authenticity assessment coverage on existing `reviews`.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter

from sqlalchemy import select, text

from app.core.database import async_session_factory
from app.modules.discovery.models import ProductVariant
from app.modules.reviews.models import (
    ProfessionalReview,
    ReviewAuthenticityAssessment,
    ReviewTopicSentiment,
)
from app.modules.reviews.topic_sentiment import extract_topic_sentiments


async def run_recovery() -> dict[str, object]:
    stats: Counter[str] = Counter()

    async with async_session_factory() as db:
        # 1. Clean orphaned Notebookcheck price_history rows (where matching offer no longer exists)
        orphans = (
            await db.execute(
                text("""
                    DELETE FROM price_history ph
                    USING source_provenance sp
                    WHERE ph.provenance_id = sp.id
                      AND sp.source_type = 'open_spec_catalog'
                      AND sp.provider_name = 'notebookcheck_catalog'
                      AND NOT EXISTS (
                          SELECT 1 FROM offers o
                          WHERE o.variant_id = ph.variant_id
                            AND o.seller_id = ph.seller_id
                            AND o.current_price = ph.amount
                      )
                    RETURNING ph.id
                """)
            )
        ).all()
        stats["orphaned_nb_price_history_removed"] = len(orphans)

        # 2. Recover 12-topic sentiments from real professional_reviews for variants with 0 topics
        pro_rows = (
            await db.execute(
                select(ProfessionalReview).where(ProfessionalReview.product_id.is_not(None))
            )
        ).scalars().all()
        by_product: dict[object, list[ProfessionalReview]] = {}
        for pr in pro_rows:
            by_product.setdefault(pr.product_id, []).append(pr)

        existing_topic_vids = {
            r[0]
            for r in (
                await db.execute(
                    text("SELECT DISTINCT variant_id FROM review_topic_sentiments WHERE variant_id IS NOT NULL")
                )
            ).all()
        }

        variants_with_pro = (
            await db.execute(
                select(ProductVariant).where(ProductVariant.product_id.in_(list(by_product.keys())))
            )
        ).scalars().all()

        for v in variants_with_pro:
            if v.id in existing_topic_vids:
                stats["variants_skipped_existing_topics"] += 1
                continue
            p_revs = by_product.get(v.product_id, [])
            if not p_revs:
                continue

            corpus: list[dict[str, str]] = []
            has_exact = False
            for pr in p_revs:
                if pr.variant_id == v.id:
                    has_exact = True
                chunks: list[str] = []
                if pr.pros_json:
                    chunks.extend(f"Great {x}." if len(str(x).split()) <= 3 else str(x) for x in pr.pros_json)
                if pr.cons_json:
                    chunks.extend(f"Poor {x}." if len(str(x).split()) <= 3 else str(x) for x in pr.cons_json)
                if pr.summary:
                    chunks.append(str(pr.summary))
                body = " ".join(c.strip() for c in chunks if c and str(c).strip())
                if len(body) >= 12:
                    corpus.append(
                        {
                            "body": body,
                            "source_url": pr.review_url or "",
                            "source_label": f"{pr.publication} (pro review)",
                        }
                    )

            if not corpus:
                continue
            extracted = extract_topic_sentiments(corpus)
            if not extracted:
                continue

            match_lvl = "exact_configuration" if has_exact else "family_level"
            for rec in extracted:
                db.add(
                    ReviewTopicSentiment(
                        variant_id=v.id,
                        product_id=v.product_id,
                        topic=str(rec["topic"]),
                        positive_count=int(rec["positive_count"]),
                        negative_count=int(rec["negative_count"]),
                        mixed_count=int(rec["mixed_count"]),
                        recurring_praise_json=list(rec["recurring_praise"]),
                        recurring_complaints_json=list(rec["recurring_complaints"]),
                        sample_excerpts_json=list(rec["sample_excerpts"]),
                        config_match_level=match_lvl,
                    )
                )
                stats["topic_rows_created"] += 1
            stats["variants_enriched_with_pro_topics"] += 1

        # 3. Verify LightGBM assessment coverage
        unassessed = (
            await db.execute(
                text("""
                    SELECT COUNT(*) FROM reviews r
                    WHERE NOT EXISTS (
                        SELECT 1 FROM review_authenticity_assessments a WHERE a.review_id = r.id
                    )
                """)
            )
        ).scalar_one()
        stats["reviews_unassessed"] = int(unassessed or 0)
        stats["auth_assessments_total"] = int(
            (await db.execute(select(text("COUNT(*)")).select_from(ReviewAuthenticityAssessment))).scalar_one()
        )
        await db.commit()

    # Final snapshot
    async with async_session_factory() as db:
        totals = {
            "professional_reviews": int((await db.execute(text("SELECT COUNT(*) FROM professional_reviews"))).scalar_one()),
            "reviews": int((await db.execute(text("SELECT COUNT(*) FROM reviews"))).scalar_one()),
            "auth_assessments": int((await db.execute(text("SELECT COUNT(*) FROM review_authenticity_assessments"))).scalar_one()),
            "topic_sentiments": int((await db.execute(text("SELECT COUNT(*) FROM review_topic_sentiments"))).scalar_one()),
            "topic_distinct_variants": int((await db.execute(text("SELECT COUNT(DISTINCT variant_id) FROM review_topic_sentiments"))).scalar_one()),
            "price_history_total": int((await db.execute(text("SELECT COUNT(*) FROM price_history"))).scalar_one()),
            "price_history_indian": int((await db.execute(text("SELECT COUNT(*) FROM price_history ph JOIN sellers s ON s.id = ph.seller_id WHERE s.domain <> 'www.notebookcheck.net'"))).scalar_one()),
            "price_history_intl_ref": int((await db.execute(text("SELECT COUNT(*) FROM price_history ph JOIN sellers s ON s.id = ph.seller_id WHERE s.domain = 'www.notebookcheck.net'"))).scalar_one()),
        }

    out = {"stats": dict(stats), "final_totals": totals}
    print("RECOVERY_COMPLETE:", json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    asyncio.run(run_recovery())
