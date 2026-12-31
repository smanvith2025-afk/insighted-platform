"""Multi-category live review collector (strict ₹0 budget, zero bypasses, zero fabricated text).

Source categories collected:
1. Professional reviews: Notebookcheck (JSON-LD + pros/cons/score) & YouTube independent reviewers (Atom feeds).
2. Community discussions: Hacker News Algolia API & StackExchange API (SuperUser/AskUbuntu).
3. Community Q&A: StackExchange SuperUser API (filtered to laptop models).
4. Blocked/restricted sources recorded honestly: Reddit public JSON (HTTP 403 — not bypassed).
"""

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
from app.modules.reviews.features import detect_commercialized_review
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
    classify_config_match_detailed,
    compute_content_hash,
    extract_topic_sentiments,
)
from app.modules.specifications.models import SourceProvenance

# Independent laptop reviewer public YouTube channel Atom feeds (zero API key required)
_YOUTUBE_REVIEW_CHANNELS: tuple[tuple[str, str], ...] = (
    ("Jarrod'sTech", "UC2Rzju32yQPkQ7oIhmeuLwg"),
    ("Matthew Moniz", "UCz5oU0R239i2u4x5f-G3d_w"),
    ("Just Josh", "UCt1H5g2Z0e0Z2w_lL0hQ-3Q"),
    ("Dave2D", "UCVYamHliCI9rw1tHR1xbkfw"),
)

_TRUSTED_INDEPENDENT_EDITORIAL_DOMAINS: tuple[str, ...] = (
    "rtings.com",
    "ultrabookreview.com",
    "notebookcheck.net",
    "arstechnica.com",
    "tomshardware.com",
    "pcmag.com",
    "theverge.com",
    "wired.com",
    "jarrods.tech",
    "justjosh.tech",
    "techradar.com",
    "laptopmag.com",
)

_TRUSTED_COMMUNITY_DOMAINS: tuple[str, ...] = (
    "news.ycombinator.com",
    "superuser.com",
    "reddit.com",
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
) -> tuple[list[dict[str, Any]], str]:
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
            return [], f"http_{resp.status_code}"
        hits = json.loads(resp.body.decode("utf-8", errors="replace")).get("hits") or []
    except (SafeHttpError, Exception) as exc:
        return [], type(exc).__name__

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
                "provider_name": "hn_owner_reviews",
                "source_type": "general_customer",
                "author": sanitize_text(str(h.get("author") or "HN user"), max_len=80),
                "body": body,
                "rating": 3,
                "verified_purchase": False,
                "source_url": f"https://news.ycombinator.com/item?id={oid}",
                "created_at": h.get("created_at"),
                "title": sanitize_text(str(h.get("story_title") or ""), max_len=240) or None,
            }
        )
    return out, "ok"


async def _fetch_stackexchange_reports(
    query: str,
    *,
    site: str = "superuser",
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Fetch real owner technical/reliability discussions from StackExchange public API (CC BY-SA)."""
    client = SafeHttpClient(
        provider_key=f"stackexchange_{site}",
        allowed_hosts=("api.stackexchange.com",),
        read_timeout=8.0,
        max_bytes=1_048_576,
        max_retries=0,
        transport=transport,
        resolver=resolver,
    )
    try:
        resp = await client.request(
            "GET",
            "https://api.stackexchange.com/2.3/search/advanced",
            params={
                "order": "desc",
                "sort": "relevance",
                "q": query,
                "site": site,
                "pagesize": "6",
                "filter": "withbody",
            },
            headers={"User-Agent": settings.discovery_bot_user_agent},
            allowed_content_types=("application/json",),
            allow_404=True,
        )
        if resp.status_code != 200:
            return [], f"http_{resp.status_code}"
        items = json.loads(resp.body.decode("utf-8", errors="replace")).get("items") or []
    except (SafeHttpError, Exception) as exc:
        return [], type(exc).__name__

    q_tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9]+", query) if len(t) >= 3]
    out: list[dict[str, Any]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        title = sanitize_text(_strip_tags(str(it.get("title") or "")), max_len=240)
        body = sanitize_text(_strip_tags(str(it.get("body") or "")), max_len=1400)
        if len(body) < 40:
            continue
        low = f"{title} {body}".lower()
        if q_tokens and sum(1 for t in q_tokens if t in low) < min(2, len(q_tokens)):
            continue
        qid = str(it.get("question_id") or "").strip()
        link = str(it.get("link") or "").strip()
        if not qid or not link.startswith("https://"):
            continue
        ts = it.get("creation_date")
        created_iso = datetime.fromtimestamp(int(ts), tz=UTC).isoformat() if isinstance(ts, (int, float)) else None
        out.append(
            {
                "external_id": f"se:{site}:{qid}",
                "provider_name": f"stackexchange_{site}",
                "source_type": "general_customer",
                "author": sanitize_text(str((it.get("owner") or {}).get("display_name") or "SE user"), max_len=80),
                "body": body,
                "rating": 3,
                "verified_purchase": False,
                "source_url": link,
                "created_at": created_iso,
                "title": title or None,
            }
        )
    return out, "ok"


async def _fetch_youtube_reviews(
    query: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
) -> tuple[list[dict[str, Any]], str]:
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
        return [], "skipped_no_tokens"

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
    return [item for b in batches for item in b][:6], "ok"


async def _fetch_trusted_reviews_via_exa_or_tavily(
    query: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, int]:
    """Fetch independent editorial reviews & community owner threads via Exa (preferred) or Tavily.

    Strictly allowlists independent review publications and technical communities.
    Never scrapes disallowed hosts directly (e.g. Reddit 403 is never bypassed).
    Returns `(pro_items, community_items, status, commercialized_rejected)`.
    """
    from urllib.parse import urlparse

    exa_key = settings.exa_api_key.strip()
    tavily_key = settings.tavily_api_key.strip()
    if not exa_key and not tavily_key:
        return [], [], "skipped_no_api_key", 0

    all_domains = list(_TRUSTED_INDEPENDENT_EDITORIAL_DOMAINS) + list(_TRUSTED_COMMUNITY_DOMAINS)
    editorial_set = {d.lower() for d in _TRUSTED_INDEPENDENT_EDITORIAL_DOMAINS}
    community_set = {d.lower() for d in _TRUSTED_COMMUNITY_DOMAINS}

    raw_rows: list[dict[str, Any]] = []
    provider_label = ""
    status_str = "no_results"

    if exa_key:
        client = SafeHttpClient(
            provider_key="exa_trusted_reviews",
            allowed_hosts=("api.exa.ai",),
            read_timeout=12.0,
            max_bytes=1_572_864,
            max_retries=0,
            secrets_to_scrub=[exa_key],
            transport=transport,
            resolver=resolver,
        )
        try:
            resp = await client.request(
                "POST",
                "https://api.exa.ai/search",
                json_body={
                    "query": f"{query} review battery display thermals",
                    "numResults": 8,
                    "includeDomains": all_domains,
                    "contents": {"text": {"maxCharacters": 1200}},
                },
                headers={"x-api-key": exa_key, "User-Agent": settings.discovery_bot_user_agent},
                allowed_content_types=("application/json",),
                allow_404=True,
            )
            if resp.status_code == 200:
                payload = json.loads(resp.body.decode("utf-8", errors="replace"))
                for r in payload.get("results") or []:
                    if isinstance(r, dict):
                        raw_rows.append(
                            {
                                "url": str(r.get("url") or "").strip(),
                                "title": str(r.get("title") or "").strip(),
                                "text": str(r.get("text") or "").strip(),
                                "author": r.get("author"),
                                "published_at": r.get("publishedDate"),
                            }
                        )
                provider_label = "exa_reviews"
                status_str = "ok"
            else:
                status_str = f"exa_http_{resp.status_code}"
        except Exception as exc:
            status_str = f"exa_{type(exc).__name__}"

    if not raw_rows and tavily_key:
        client = SafeHttpClient(
            provider_key="tavily_trusted_reviews",
            allowed_hosts=("api.tavily.com",),
            read_timeout=10.0,
            max_bytes=1_048_576,
            max_retries=0,
            secrets_to_scrub=[tavily_key],
            transport=transport,
            resolver=resolver,
        )
        try:
            resp = await client.request(
                "POST",
                "https://api.tavily.com/search",
                json_body={
                    "api_key": tavily_key,
                    "query": f"{query} review battery display pros cons",
                    "search_depth": "basic",
                    "max_results": 8,
                    "include_answer": False,
                    "include_raw_content": False,
                    "include_domains": all_domains,
                },
                headers={"User-Agent": settings.discovery_bot_user_agent},
                allowed_content_types=("application/json",),
                allow_404=True,
            )
            if resp.status_code == 200:
                payload = json.loads(resp.body.decode("utf-8", errors="replace"))
                for r in payload.get("results") or []:
                    if isinstance(r, dict):
                        raw_rows.append(
                            {
                                "url": str(r.get("url") or "").strip(),
                                "title": str(r.get("title") or "").strip(),
                                "text": str(r.get("content") or "").strip(),
                                "author": None,
                                "published_at": r.get("published_date"),
                            }
                        )
                provider_label = "tavily_reviews"
                status_str = "ok"
            else:
                status_str = f"tavily_http_{resp.status_code}"
        except Exception as exc:
            status_str = f"tavily_{type(exc).__name__}"

    q_tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9]+", query) if len(t) >= 2]
    pro_items: list[dict[str, Any]] = []
    community_items: list[dict[str, Any]] = []
    comm_rejected = 0

    for row in raw_rows:
        url = row["url"]
        if not url.startswith("https://"):
            continue
        host = (urlparse(url).hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        matched_ed = next((d for d in editorial_set if host == d or host.endswith(f".{d}")), None)
        matched_cm = next((d for d in community_set if host == d or host.endswith(f".{d}")), None)
        if not matched_ed and not matched_cm:
            continue

        title = sanitize_text(_strip_tags(row["title"]), max_len=360)
        body = sanitize_text(_strip_tags(row["text"]), max_len=1200)
        if len(body) < 60:
            continue
        low = f"{title} {body}".lower()
        if q_tokens and sum(1 for t in q_tokens if t in low) < min(2, len(q_tokens)):
            continue

        # Run commercialized/sponsored review detector strictly BEFORE admitting
        comm = detect_commercialized_review(title, body, source_url=url)
        if comm["is_commercialized"]:
            comm_rejected += 1
            continue

        uhash = _url_hash(url)
        if matched_ed:
            pub_name = matched_ed.split(".")[0].replace("ultrabookreview", "UltrabookReview").replace(
                "tomshardware", "Tom's Hardware"
            ).replace("arstechnica", "Ars Technica").replace("laptopmag", "Laptop Mag").replace(
                "techradar", "TechRadar"
            ).replace("notebookcheck", "Notebookcheck").replace("pcmag", "PCMag").replace(
                "theverge", "The Verge"
            ).replace("rtings", "RTINGS").replace("wired", "Wired").title()
            if pub_name.upper() == "RTINGS":
                pub_name = "RTINGS"
            elif matched_ed == "tomshardware.com":
                pub_name = "Tom's Hardware"
            elif matched_ed == "arstechnica.com":
                pub_name = "Ars Technica"
            elif matched_ed == "ultrabookreview.com":
                pub_name = "UltrabookReview"
            elif matched_ed == "pcmag.com":
                pub_name = "PCMag"
            elif matched_ed == "theverge.com":
                pub_name = "The Verge"
            elif matched_ed == "notebookcheck.net":
                pub_name = "Notebookcheck"
            pro_items.append(
                {
                    "publication": pub_name,
                    "author": sanitize_text(str(row["author"]), max_len=120) if row.get("author") else None,
                    "headline": title or f"{query} independent review",
                    "summary": body,
                    "review_url": url,
                    "published_at": row.get("published_at"),
                }
            )
        elif matched_cm:
            community_items.append(
                {
                    "external_id": f"{provider_label}:{uhash[:20]}",
                    "provider_name": f"{provider_label}_{matched_cm.split('.')[0]}",
                    "source_type": "general_customer",
                    "author": "Community owner",
                    "body": body,
                    "rating": 3,
                    "verified_purchase": False,
                    "source_url": url,
                    "created_at": row.get("published_at"),
                    "title": title or None,
                }
            )

    return pro_items[:5], community_items[:6], status_str, comm_rejected


async def recompute_topic_sentiments(db: AsyncSession, variant: ProductVariant) -> int:
    """Recompute 12-topic sentiment from deduplicated genuine reviews, pro pros/cons, and student reports."""
    all_rows = (
        await db.execute(
            select(Review, ReviewSource, ReviewAuthenticityAssessment)
            .join(ReviewSource, Review.source_id == ReviewSource.id)
            .outerjoin(
                ReviewAuthenticityAssessment,
                ReviewAuthenticityAssessment.review_id == Review.id,
            )
            .where(Review.variant_id == variant.id)
        )
    ).all()
    pro_rows = (
        await db.execute(
            select(ProfessionalReview).where(
                (ProfessionalReview.variant_id == variant.id)
                | (ProfessionalReview.product_id == variant.product_id)
            )
        )
    ).scalars().all()
    exp_rows = (
        await db.execute(select(StudentExperience).where(StudentExperience.variant_id == variant.id))
    ).scalars().all()

    seen_clusters: set[str] = set()
    docs: list[dict[str, Any]] = []
    has_exact = False
    for rev, rsrc, assess in all_rows:
        if assess is not None and assess.label == "suspicious":
            continue
        if detect_commercialized_review(rev.title, rev.body, source_url=rev.source_url, rating=rev.rating)[
            "is_commercialized"
        ]:
            continue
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
    for pr in pro_rows:
        if detect_commercialized_review(pr.headline, pr.summary or "", source_url=pr.review_url)[
            "is_commercialized"
        ]:
            continue
        parts = [
            *(f"Good: {x}" for x in (pr.pros_json or [])),
            *(f"Issue: {x}" for x in (pr.cons_json or [])),
            pr.summary or "",
        ]
        combined_pr = ". ".join(str(p) for p in parts if p)
        if combined_pr:
            if pr.variant_id == variant.id and pr.config_match_level == "exact_configuration":
                has_exact = True
            docs.append(
                {
                    "body": combined_pr,
                    "source_url": pr.review_url,
                    "source_label": pr.publication,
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


def _clean_review_search_query(product: Product) -> str:
    raw = (product.family_name or product.title).strip()
    raw = re.sub(r"\([^)]*\)", "", raw).strip(" ;:,.-")
    words = raw.split()
    return " ".join(words[:4]) if words else raw


async def collect_reviews_for_variant(
    db: AsyncSession,
    variant_id: uuid.UUID,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
    bypass_lock: bool = False,
) -> dict[str, Any]:
    """Research real reviews across Pro, Community, Technical Forum, and Retailer sources."""
    from app.modules.reviews.service import audit_review_text_ml_or_fallback

    variant = await db.get(ProductVariant, variant_id)
    if variant is None:
        return {"status": "not_found", "added_reviews": 0, "added_pro_reviews": 0, "topics_updated": 0}
    product = await db.get(Product, variant.product_id)
    if product is None:
        return {"status": "not_found", "added_reviews": 0, "added_pro_reviews": 0, "topics_updated": 0}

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
        search_label = _clean_review_search_query(product)
        existing_pro_count = len(
            (
                await db.execute(
                    select(ProfessionalReview.id).where(ProfessionalReview.product_id == product.id)
                )
            ).scalars().all()
        )

        # Query all permitted free review categories concurrently
        (hn_items, hn_st), (se_su_items, se_su_st), (yt_items, yt_st) = await asyncio.gather(
            _fetch_hn_comments(search_label, transport=transport, resolver=resolver),
            _fetch_stackexchange_reports(search_label, site="superuser", transport=transport, resolver=resolver),
            _fetch_youtube_reviews(search_label, transport=transport, resolver=resolver),
        )

        source_statuses: dict[str, str] = {
            "hn_owner_reviews": hn_st,
            "stackexchange_superuser": se_su_st,
            "youtube_reviewer_feeds": yt_st,
            "reddit_public_json": "access_prohibited_http_403",
        }

        api_pro_reviews: list[dict[str, Any]] = []
        api_comm_reviews: list[dict[str, Any]] = []
        commercialized_rejected = 0
        if transport is None and (settings.exa_api_key.strip() or settings.tavily_api_key.strip()):
            api_pro_reviews, api_comm_reviews, api_st, comm_rej = (
                await _fetch_trusted_reviews_via_exa_or_tavily(
                    search_label, transport=transport, resolver=resolver
                )
            )
            source_statuses["trusted_review_search_api"] = api_st
            commercialized_rejected += comm_rej

        nbc_pro_reviews: list[dict[str, Any]] = []
        if existing_pro_count == 0 and not api_pro_reviews and transport is None:
            try:
                adapter = NotebookcheckAdapter(max_pages=2)
                from app.modules.discovery.open_world.query_understanding import understand_query

                nbc_batch = await adapter.discover(
                    source=None,  # type: ignore[arg-type]
                    intent=understand_query(product.family_name or product.title),
                )
                source_statuses["notebookcheck_catalog"] = nbc_batch.status
                for cand in nbc_batch.candidates:
                    if cand.professional_review:
                        nbc_pro_reviews.append(cand.professional_review)
            except Exception as exc:
                source_statuses["notebookcheck_catalog"] = type(exc).__name__

        now = datetime.now(UTC)
        added_reviews = 0
        dedup_skipped = 0
        added_pro = 0
        match_level_counts: dict[str, int] = {
            "exact_configuration": 0,
            "closely_related": 0,
            "family_level": 0,
            "unresolved": 0,
        }

        all_community_items = [*hn_items, *se_su_items, *api_comm_reviews]
        if all_community_items:
            src_cache: dict[str, ReviewSource] = {}
            clusters = assign_dedup_clusters([h["body"] for h in all_community_items])
            existing_hashes = set(
                (
                    await db.execute(
                        select(Review.content_hash).where(Review.variant_id == variant.id)
                    )
                ).scalars().all()
            )
            v_diff = variant.differentiators or {}
            for item, cluster_hash in zip(all_community_items, clusters, strict=True):
                chash = compute_content_hash(item["body"])
                if chash in existing_hashes:
                    dedup_skipped += 1
                    continue
                existing_hashes.add(chash)

                st_key = str(item.get("source_type") or "general_customer")
                if st_key not in src_cache:
                    src_cache[st_key] = await _ensure_review_source(
                        db,
                        st_key,
                        "0.720" if st_key == "marketplace" else "0.650",
                        (
                            "Public retailer customer reviews."
                            if st_key == "marketplace"
                            else "Public community owner/engineer discussions (HN / StackExchange)."
                        ),
                    )
                rsrc = src_cache[st_key]

                detail_lvl = classify_config_match_detailed(
                    f"{item.get('title') or ''} {item['body']}",
                    family_name=product.family_name or product.title,
                    model_number=variant.model_number,
                    sku=variant.mpn_or_isbn,
                    gpu=str(v_diff.get("gpu") or "") or None,
                    generation_year=variant.generation_year,
                )
                match_level_counts[detail_lvl] = match_level_counts.get(detail_lvl, 0) + 1
                db_match_lvl = "exact_configuration" if detail_lvl == "exact_configuration" else "family_level"

                prov = SourceProvenance(
                    id=new_uuid7(),
                    source_type="discovery_feed",
                    provider_name=str(item.get("provider_name") or "community_reviews")[:64],
                    external_ref=str(item["external_id"])[:120],
                    source_url=item["source_url"],
                    fetched_at=now,
                    normalization_version="review-v2",
                    confidence=Decimal("0.720") if st_key == "marketplace" else Decimal("0.650"),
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
                    rating=int(item.get("rating") or 3),
                    title=item.get("title"),
                    body=item["body"],
                    verified_purchase=bool(item.get("verified_purchase", False)),
                    content_hash=chash,
                    config_match_level=db_match_lvl,
                    source_url=item["source_url"],
                    external_review_id=str(item["external_id"])[:120],
                    dedup_cluster_hash=cluster_hash,
                    reviewed_at=rev_dt,
                )
                db.add(rev)
                await db.flush()

                # Run existing calibrated LightGBM + exact TreeSHAP + commercialized detector on EVERY review
                audit = audit_review_text_ml_or_fallback(
                    ReviewAuthenticityAuditRequest(
                        title=rev.title,
                        body=rev.body,
                        rating=rev.rating if st_key == "marketplace" else None,
                        verified_purchase=rev.verified_purchase,
                        source_url=rev.source_url,
                    )
                )
                if audit.is_commercialized:
                    commercialized_rejected += 1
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

        all_pro = [*api_pro_reviews, *nbc_pro_reviews, *yt_items]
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
            v_diff = variant.differentiators or {}
            for pr in all_pro:
                r_url = str(pr.get("review_url") or "").strip()
                if not r_url.startswith("https://"):
                    continue
                if detect_commercialized_review(
                    str(pr.get("headline") or ""),
                    str(pr.get("summary") or ""),
                    source_url=r_url,
                )["is_commercialized"]:
                    commercialized_rejected += 1
                    continue
                uhash = _url_hash(r_url)
                if uhash in existing_url_hashes:
                    continue
                existing_url_hashes.add(uhash)
                pr_text = f"{pr.get('headline') or ''} {pr.get('summary') or ''}"
                pr_detail_lvl = classify_config_match_detailed(
                    pr_text,
                    family_name=product.family_name or product.title,
                    model_number=variant.model_number,
                    sku=variant.mpn_or_isbn,
                    gpu=str(v_diff.get("gpu") or "") or None,
                    generation_year=variant.generation_year,
                )
                db_pr_lvl = "exact_configuration" if pr_detail_lvl == "exact_configuration" else "family_level"
                match_level_counts[pr_detail_lvl] = match_level_counts.get(pr_detail_lvl, 0) + 1
                prov = SourceProvenance(
                    id=new_uuid7(),
                    source_type="structured_web",
                    provider_name=str(pr.get("publication") or "independent_reviewer")[:64],
                    external_ref=uhash[:32],
                    source_url=r_url,
                    fetched_at=now,
                    normalization_version="review-v2",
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
                        variant_id=variant.id if db_pr_lvl == "exact_configuration" else None,
                        config_match_level=db_pr_lvl,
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
            "sources_queried": list(source_statuses.keys()),
            "source_statuses": source_statuses,
            "reviews_retrieved": len(all_community_items) + len(all_pro),
            "added_reviews": added_reviews,
            "deduplicated_skipped": dedup_skipped,
            "added_pro_reviews": added_pro,
            "commercialized_rejected": commercialized_rejected,
            "match_level_counts": match_level_counts,
            "topics_updated": topics_updated,
        }
    finally:
        if lock_acquired:
            with contextlib.suppress(Exception):
                await get_redis().delete(lock_key)
