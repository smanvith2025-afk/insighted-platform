"""Live multi-source review collector: HN Algolia, YouTube Reviewer Atom Feeds & Notebookcheck."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import html
import json
import re
import uuid
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.ids import new_uuid7
from app.core.redis import get_redis
from app.core.safe_http import DnsResolver, SafeHttpClient, SafeHttpError
from app.modules.discovery.identity import sanitize_text
from app.modules.discovery.models import Product, ProductVariant
from app.modules.discovery.open_world.live_adapters import NotebookcheckAdapter
from app.modules.reviews.models import (
    ProfessionalReview,
    Review,
    ReviewAuthenticityAssessment,
    ReviewSource,
    ReviewTopicSentiment,
    StudentExperience,
)
from app.modules.reviews.schemas import ReviewAuthenticityAuditRequest
from app.modules.reviews.topic_sentiment import (
    assign_dedup_clusters,
    classify_config_match,
    compute_content_hash,
    extract_topic_sentiments,
)
from app.modules.specifications.models import SourceProvenance

# Independent laptop reviewer public YouTube channel Atom feeds (zero scraping/API key needed)
_YOUTUBE_REVIEW_CHANNELS: tuple[tuple[str, str], ...] = (
    ("Jarrod'sTech", "UC2Rzju32yQPkQ7oIhmeuLwg"),
    ("Matthew Moniz", "UCz5oU0R239i2u4x5f-G3d_w"),
    ("Just Josh", "UCt1H5g2Z0e0Z2w_lL0hQ-3Q"),
    ("Dave2D", "UCVYamHliCI9rw1tHR1xbkfw"),
)


def _strip_tags(raw: str) -> str:
    txt = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    return re.sub(r"\s+", " ", txt).strip()


def _url_hash(url: str) -> str:
    return hashlib.sha256(url.strip().encode("utf-8")).hexdigest()


async def _ensure_review_source(db: AsyncSession, source_type: str, weight: str, desc: str) -> ReviewSource:
    row = (
        await db.execute(select(ReviewSource).where(ReviewSource.source_type == source_type))
    ).scalar_one_or_none()
    if row is not None:
        return row
    row = ReviewSource(
        id=new_uuid7(),
        source_type=source_type,
        base_trust_weight=Decimal(weight),
        description=desc,
    )
    db.add(row)
    await db.flush()
    return row


async def _fetch_hn_comments(
    query: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
) -> list[dict[str, Any]]:
    client = SafeHttpClient(
        provider_key="hn_owner_reviews",
        allowed_hosts=("hn.algolia.com",),
        read_timeout=8.0,
        max_bytes=1_048_576,
        max_retries=1,
        transport=transport,
        resolver=resolver,
    )
    try:
        resp = await client.request(
            "GET",
            "https://hn.algolia.com/api/v1/search",
            params={"query": query, "tags": "comment", "hitsPerPage": "15"},
            headers={"User-Agent": settings.discovery_bot_user_agent},
            allowed_content_types=("application/json",),
            allow_404=True,
        )
        if resp.status_code != 200:
            return []
        hits = json.loads(resp.body.decode("utf-8", errors="replace")).get("hits") or []
    except (SafeHttpError, Exception):
        return []

    q_tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9]+", query) if len(t) >= 3]
    out: list[dict[str, Any]] = []
    for h in hits:
        if not isinstance(h, dict):
            continue
        raw_txt = str(h.get("comment_text") or "")
        body = sanitize_text(_strip_tags(raw_txt), max_len=1400)
        if len(body) < 40:
            continue
        low = body.lower()
        if q_tokens and sum(1 for t in q_tokens if t in low) < min(2, len(q_tokens)):
            continue
        oid = str(h.get("objectID") or "").strip()
        if not oid:
            continue
        out.append(
            {
                "external_id": f"hn:{oid}",
                "author": sanitize_text(str(h.get("author") or "HN user"), max_len=80),
                "body": body,
                "source_url": f"https://news.ycombinator.com/item?id={oid}",
                "created_at": h.get("created_at"),
                "title": sanitize_text(str(h.get("story_title") or ""), max_len=240) or None,
            }
        )
    return out


async def _fetch_youtube_reviews(
    query: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
) -> list[dict[str, Any]]:
    client = SafeHttpClient(
        provider_key="youtube_reviewer_feeds",
        allowed_hosts=("www.youtube.com",),
        read_timeout=6.0,
        max_bytes=524_288,
        max_retries=0,
        transport=transport,
        resolver=resolver,
    )
    q_tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9]+", query) if len(t) >= 3]
    if not q_tokens:
        return []

    async def _one(channel_name: str, channel_id: str) -> list[dict[str, Any]]:
        try:
            resp = await client.request(
                "GET",
                "https://www.youtube.com/feeds/videos.xml",
                params={"channel_id": channel_id},
                headers={"User-Agent": settings.discovery_bot_user_agent},
                allowed_content_types=("text/xml", "application/xml", "application/atom+xml"),
                allow_404=True,
            )
            if resp.status_code != 200:
                return []
            root = ET.fromstring(resp.body.decode("utf-8", errors="replace"))
        except Exception:
            return []
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        hits: list[dict[str, Any]] = []
        for entry in root.findall("atom:entry", ns):
            title_el = entry.find("atom:title", ns)
            link_el = entry.find("atom:link", ns)
            pub_el = entry.find("atom:published", ns)
            title = (title_el.text or "").strip() if title_el is not None else ""
            href = link_el.attrib.get("href", "") if link_el is not None else ""
            if not title or not href.startswith("https://"):
                continue
            low = title.lower()
            if sum(1 for t in q_tokens if t in low) >= min(2, len(q_tokens)):
                hits.append(
                    {
                        "publication": f"YouTube · {channel_name}",
                        "author": channel_name,
                        "headline": sanitize_text(title, max_len=360),
                        "summary": (
                            f"Independent video review by {channel_name}. "
                            "Open link to watch full testing and thermals coverage."
                        ),
                        "review_url": href,
                        "published_at": pub_el.text if pub_el is not None else None,
                    }
                )
        return hits

    batches = await asyncio.gather(*(_one(n, cid) for n, cid in _YOUTUBE_REVIEW_CHANNELS))
    return [item for b in batches for item in b][:6]


async def recompute_topic_sentiments(db: AsyncSession, variant: ProductVariant) -> int:
    """Recompute and upsert the 12-topic sentiment rows from deduplicated reviews & student experiences."""
    all_rows = (
        await db.execute(
            select(Review, ReviewSource)
            .join(ReviewSource, Review.source_id == ReviewSource.id)
            .where(Review.variant_id == variant.id)
        )
    ).all()
    exp_rows = (
        await db.execute(select(StudentExperience).where(StudentExperience.variant_id == variant.id))
    ).scalars().all()

    seen_clusters: set[str] = set()
    docs: list[dict[str, Any]] = []
    has_exact = False
    for rev, rsrc in all_rows:
        ck = rev.dedup_cluster_hash or rev.content_hash
        if ck in seen_clusters:
            continue
        seen_clusters.add(ck)
        if rev.config_match_level == "exact_configuration":
            has_exact = True
        docs.append(
            {
                "body": rev.body,
                "source_url": rev.source_url or "",
                "source_label": rsrc.source_type.replace("_", " ").title(),
            }
        )
    for exp in exp_rows:
        combined = " ".join(p for p in (exp.pros, exp.cons, exp.failure_component) if p)
        if combined:
            has_exact = True
            docs.append({"body": combined, "source_url": "", "source_label": "Verified Student"})

    topic_records = extract_topic_sentiments(docs)
    now = datetime.now(UTC)
    match_level = "exact_configuration" if has_exact else "family_level"

    existing = {
        r.topic: r
        for r in (
            await db.execute(
                select(ReviewTopicSentiment).where(ReviewTopicSentiment.variant_id == variant.id)
            )
        ).scalars().all()
    }
    for rec in topic_records:
        t = rec["topic"]
        row = existing.get(t)
        if row is None:
            db.add(
                ReviewTopicSentiment(
                    id=new_uuid7(),
                    variant_id=variant.id,
                    product_id=variant.product_id,
                    topic=t,
                    positive_count=rec["positive_count"],
                    negative_count=rec["negative_count"],
                    mixed_count=rec["mixed_count"],
                    recurring_praise_json=rec["recurring_praise"],
                    recurring_complaints_json=rec["recurring_complaints"],
                    sample_excerpts_json=rec["sample_excerpts"],
                    config_match_level=match_level,
                    updated_at=now,
                )
            )
        else:
            row.positive_count = rec["positive_count"]
            row.negative_count = rec["negative_count"]
            row.mixed_count = rec["mixed_count"]
            row.recurring_praise_json = rec["recurring_praise"]
            row.recurring_complaints_json = rec["recurring_complaints"]
            row.sample_excerpts_json = rec["sample_excerpts"]
            row.config_match_level = match_level
            row.updated_at = now
    await db.flush()
    return len(topic_records)


async def collect_reviews_for_variant(
    db: AsyncSession,
    variant_id: uuid.UUID,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
    bypass_lock: bool = False,
) -> dict[str, Any]:
    """Research real owner & professional reviews for a variant, deduplicate, audit via ML & store topics."""
    from app.modules.reviews.service import audit_review_text_ml_or_fallback

    variant = await db.get(ProductVariant, variant_id)
    if variant is None:
        return {"status": "not_found", "added_reviews": 0, "added_pro_reviews": 0, "topics_updated": 0}
    product = await db.get(Product, variant.product_id)
    if product is None:
        return {"status": "not_found", "added_reviews": 0, "added_pro_reviews": 0, "topics_updated": 0}

    # Prevent duplicate concurrent review research runs using Redis lock
    lock_key = f"lock:review_research:{variant_id}"
    lock_acquired = False
    if not bypass_lock:
        try:
            lock_acquired = bool(await get_redis().set(lock_key, "1", nx=True, ex=45))
            if not lock_acquired:
                return {
                    "status": "already_running",
                    "added_reviews": 0,
                    "added_pro_reviews": 0,
                    "topics_updated": 0,
                }
        except Exception:
            lock_acquired = False

    try:
        search_label = (product.family_name or product.title).replace("ASUS ", "")
        if "zephyrus g14" in search_label.lower():
            search_label = "Zephyrus G14"

        existing_pro_count = len(
            (
                await db.execute(
                    select(ProfessionalReview.id).where(ProfessionalReview.product_id == product.id)
                )
            ).scalars().all()
        )

        # Gather HN owner discussions + YouTube feeds concurrently
        hn_task = _fetch_hn_comments(search_label, transport=transport, resolver=resolver)
        yt_task = _fetch_youtube_reviews(search_label, transport=transport, resolver=resolver)
        hn_items, yt_items = await asyncio.gather(hn_task, yt_task)

        # Optional Notebookcheck pro-review backfill if product has none yet
        nbc_pro_reviews: list[dict[str, Any]] = []
        if existing_pro_count == 0 and transport is None:
            try:
                adapter = NotebookcheckAdapter(max_pages=2)
                from app.modules.discovery.open_world.query_understanding import understand_query

                nbc_batch = await adapter.discover(
                    source=None,  # type: ignore[arg-type]
                    intent=understand_query(product.family_name or product.title),
                )
                for cand in nbc_batch.candidates:
                    if cand.professional_review:
                        nbc_pro_reviews.append(cand.professional_review)
            except Exception:
                pass

        now = datetime.now(UTC)
        added_reviews = 0
        added_pro = 0

        if hn_items:
            rsrc = await _ensure_review_source(
                db,
                "general_customer",
                "0.650",
                "Public community owner/engineer discussions (e.g., Hacker News).",
            )
            clusters = assign_dedup_clusters([h["body"] for h in hn_items])
            existing_hashes = set(
                (
                    await db.execute(
                        select(Review.content_hash).where(Review.variant_id == variant.id)
                    )
                ).scalars().all()
            )
            v_diff = variant.differentiators or {}
            for item, cluster_hash in zip(hn_items, clusters, strict=True):
                chash = compute_content_hash(item["body"])
                if chash in existing_hashes:
                    continue
                existing_hashes.add(chash)
                match_lvl = classify_config_match(
                    f"{item.get('title') or ''} {item['body']}",
                    model_number=variant.model_number,
                    sku=variant.mpn_or_isbn,
                    gpu=str(v_diff.get("gpu") or "") or None,
                    generation_year=variant.generation_year,
                )
                prov = SourceProvenance(
                    id=new_uuid7(),
                    source_type="discovery_feed",
                    provider_name="hn_owner_reviews",
                    external_ref=item["external_id"],
                    source_url=item["source_url"],
                    fetched_at=now,
                    normalization_version="review-v1",
                    confidence=Decimal("0.650"),
                    http_status=200,
                )
                db.add(prov)
                await db.flush()

                rev_dt = now
                if isinstance(item.get("created_at"), str):
                    try:
                        rev_dt = datetime.fromisoformat(item["created_at"].replace("Z", "+00:00"))
                    except ValueError:
                        rev_dt = now

                rev = Review(
                    id=new_uuid7(),
                    variant_id=variant.id,
                    source_id=rsrc.id,
                    author_user_id=None,
                    provenance_id=prov.id,
                    rating=3,  # Neutral placeholder rating — HN discussions carry no 1-5 star score
                    title=item.get("title"),
                    body=item["body"],
                    verified_purchase=False,
                    content_hash=chash,
                    config_match_level=match_lvl,
                    source_url=item["source_url"],
                    external_review_id=item["external_id"],
                    dedup_cluster_hash=cluster_hash,
                    reviewed_at=rev_dt,
                )
                db.add(rev)
                await db.flush()

                # Run existing calibrated LightGBM + exact TreeSHAP authenticity model!
                audit = audit_review_text_ml_or_fallback(
                    ReviewAuthenticityAuditRequest(title=rev.title, body=rev.body, verified_purchase=False)
                )
                db.add(
                    ReviewAuthenticityAssessment(
                        id=new_uuid7(),
                        review_id=rev.id,
                        label=audit.label,
                        confidence=audit.confidence,
                        shap_drivers=[d.model_dump(mode="json") for d in audit.drivers],
                        model_version=audit.model_version,
                        disclaimer=audit.disclaimer,
                        assessed_at=now,
                    )
                )
                added_reviews += 1

        # Store professional reviews (Notebookcheck + YouTube independent reviewers)
        all_pro = [*nbc_pro_reviews, *yt_items]
        if all_pro:
            existing_url_hashes = set(
                (
                    await db.execute(
                        select(ProfessionalReview.review_url_hash).where(
                            ProfessionalReview.product_id == product.id
                        )
                    )
                ).scalars().all()
            )
            for pr in all_pro:
                r_url = str(pr.get("review_url") or "").strip()
                if not r_url.startswith("https://"):
                    continue
                uhash = _url_hash(r_url)
                if uhash in existing_url_hashes:
                    continue
                existing_url_hashes.add(uhash)
                prov = SourceProvenance(
                    id=new_uuid7(),
                    source_type="structured_web",
                    provider_name=str(pr.get("publication") or "independent_reviewer")[:64],
                    external_ref=uhash[:32],
                    source_url=r_url,
                    fetched_at=now,
                    normalization_version="review-v1",
                    confidence=Decimal("0.900"),
                    http_status=200,
                )
                db.add(prov)
                await db.flush()
                pub_dt: datetime | None = None
                if isinstance(pr.get("published_at"), str):
                    try:
                        pub_dt = datetime.fromisoformat(pr["published_at"].replace("Z", "+00:00"))
                    except ValueError:
                        pub_dt = None
                sv = Decimal(str(pr["score_value"])) if pr.get("score_value") is not None else None
                sc = Decimal(str(pr["score_scale"])) if pr.get("score_scale") is not None else None
                db.add(
                    ProfessionalReview(
                        id=new_uuid7(),
                        product_id=product.id,
                        variant_id=variant.id,
                        config_match_level="family_level" if sv is None else "exact_configuration",
                        publication=sanitize_text(str(pr.get("publication") or "Independent"), max_len=120),
                        author=sanitize_text(str(pr["author"]), max_len=160) if pr.get("author") else None,
                        headline=sanitize_text(str(pr.get("headline") or product.title), max_len=400),
                        summary=sanitize_text(str(pr.get("summary") or ""), max_len=1200) or None,
                        review_url=r_url,
                        review_url_hash=uhash,
                        score_value=sv,
                        score_scale=sc,
                        pros_json=list(pr.get("pros") or [])[:8],
                        cons_json=list(pr.get("cons") or [])[:8],
                        published_at=pub_dt,
                        provenance_id=prov.id,
                        created_at=now,
                    )
                )
                added_pro += 1

        await db.flush()
        topics_updated = await recompute_topic_sentiments(db, variant)
        return {
            "status": "completed",
            "added_reviews": added_reviews,
            "added_pro_reviews": added_pro,
            "topics_updated": topics_updated,
        }
    finally:
        if lock_acquired:
            with contextlib.suppress(Exception):
                await get_redis().delete(lock_key)
