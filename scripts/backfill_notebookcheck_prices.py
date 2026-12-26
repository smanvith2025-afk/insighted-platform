"""Idempotent backfill of Notebookcheck international reference prices into InsightEd.

Reuses existing `source_provenance` Notebookcheck URLs already present in PostgreSQL,
fetches each unique URL once via `SafeHttpClient`, extracts authentic listed prices,
converts via cached free Frankfurter API snapshots, preserves exact vs family match levels,
never overwrites Indian retailer offers, and logs complete reconciliation metrics.
"""

from __future__ import annotations

import asyncio
import html
import json
import re
import uuid
from collections import Counter
from datetime import UTC, datetime

from sqlalchemy import select, text

from app.core.database import async_session_factory
from app.core.ids import new_uuid7
from app.core.redis import get_redis
from app.core.safe_http import SafeHttpClient
from app.modules.discovery.models import ProductVariant
from app.modules.discovery.open_world.notebookcheck_price import (
    parse_notebookcheck_price,
    upsert_notebookcheck_reference_offer,
)
from app.modules.pricing.frankfurter import convert_international_price
from app.modules.specifications.models import ProductSpecification, SourceProvenance


def _strip_html(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw))).strip()


def _extract_price_and_date(page_html: str) -> tuple[str | None, str | None, str | None]:
    pairs = re.findall(
        r'<div[^>]*class="specs"[^>]*>(.*?)</div>\s*<div[^>]*class="specs_details"[^>]*>(.*?)</div>',
        page_html,
        re.S | re.I,
    )
    smap = {_strip_html(k).lower(): _strip_html(v)[:200] for k, v in pairs}
    price_raw = smap.get("price")
    gpu_raw = smap.get("graphics adapter")
    pub_date: str | None = None
    for raw_b in re.findall(
        r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>',
        page_html,
        re.S | re.I,
    ):
        try:
            obj = json.loads(raw_b)
            if isinstance(obj, dict) and obj.get("@type") == "Product":
                rev = obj.get("review")
                if isinstance(rev, dict) and rev.get("datePublished"):
                    pub_date = str(rev["datePublished"])
                break
        except Exception:
            continue
    return price_raw, gpu_raw, pub_date


_FAM_STOP = {
    "laptop", "review", "gaming", "multimedia", "notebook", "with", "that", "from", "inch", "inches",
    "series", "gen", "generation", "the", "and", "for", "pro", "plus", "mini", "max", "ultra", "config",
    "standard", "amd", "intel", "ryzen", "core", "geforce", "rtx", "radeon", "nvidia", "apple", "asus",
    "acer", "dell", "hp", "lenovo", "msi", "gigabyte", "razer", "lg", "samsung", "microsoft", "budget",
    "best", "new", "fast", "slim", "portable", "lightweight", "compact", "workstation", "business",
    "cad", "ram", "ssd", "gb", "tb", "oled", "lcd", "ips", "fhd", "qhd", "uhd", "4k", "hz", "2021", "2022",
    "2023", "2024", "2025", "2026", "edition", "model", "variant", "version", "specs", "reviews",
}
_FAM_LINES = (
    "thinkpad", "ideapad", "yoga", "legion", "loq", "rog", "zephyrus", "strix", "zenbook",
    "vivobook", "proart", "tuf", "aspire", "nitro", "predator", "swift", "pavilion", "victus",
    "omen", "spectre", "envy", "elitebook", "probook", "zbook", "xps", "inspiron", "latitude",
    "precision", "alienware", "macbook", "gram", "galaxy", "travellite", "surface", "blade",
)


def _url_matches_product_family(product_title: str, page_url: str) -> bool:
    """Reject cross-family provenance links (e.g. Aspire 3 <-> Aspire 16, ProArt <-> Zephyrus)."""
    slug = page_url.split("notebookcheck.net/")[-1].split(".")[0]
    t_low = product_title.lower()
    s_low = slug.lower().replace("-", " ")
    t_lines = {ln for ln in _FAM_LINES if re.search(rf"\b{ln}\b", t_low)}
    u_lines = {ln for ln in _FAM_LINES if re.search(rf"\b{ln}\b", s_low)}
    if t_lines and u_lines and not (t_lines & u_lines):
        return False
    if "tab" in s_low.split() and "tab" not in t_low:
        return False
    if "mini pc" in s_low and "mini" not in t_low and "gr1x" not in t_low:
        return False
    t_num = re.findall(
        r"\b(?:aspire|loq|legion|ideapad|thinkpad|pavilion|victus|zenbook|vivobook|swift|gram|xps)\s+(\d{1,2})\b",
        t_low,
    )
    u_num = re.findall(
        r"\b(?:aspire|loq|legion|ideapad|thinkpad|pavilion|victus|zenbook|vivobook|swift|gram|xps)\s+(\d{1,2})\b",
        s_low,
    )
    if t_num and u_num and not (set(t_num) & set(u_num)):
        return False
    tt = {t for t in re.findall(r"[a-z0-9]+", t_low) if len(t) >= 2 and t not in _FAM_STOP and not re.match(r"^\d{5,}$", t)}
    ut = {t for t in re.findall(r"[a-z0-9]+", s_low) if len(t) >= 2 and t not in _FAM_STOP and not re.match(r"^\d{5,}$", t)}
    return bool(tt & ut) or not tt


def _matches_variant_exact(variant: ProductVariant, specs_map: dict[str, str], page_gpu: str | None, page_url: str) -> bool:
    """Return True only when the page clearly corresponds to the variant's exact GPU/RAM/model."""
    v_gpu = (specs_map.get("gpu") or "").lower().replace(" ", "")
    p_gpu = (page_gpu or "").lower().replace(" ", "")
    if v_gpu and p_gpu:
        vg = re.search(r"(rtx\d{4}(?:ti|super)?|rx\d{4}[smx]?|m\d(?:pro|max)?)", v_gpu)
        pg = re.search(r"(rtx\d{4}(?:ti|super)?|rx\d{4}[smx]?|m\d(?:pro|max)?)", p_gpu)
        if vg and pg and vg.group(1) != pg.group(1):
            return False
    # If the variant itself has a specific model_number or CPU+RAM+storage, treat direct provenance URL as exact
    if variant.model_number and variant.model_number.lower() in page_url.lower():
        return True
    if {"cpu", "ram_gb"}.issubset(specs_map.keys()) and not ("tab" in page_url.lower() and "tab" not in variant.variant_label.lower()):
        return True
    return False


async def run_backfill() -> dict[str, object]:
    now = datetime.now(UTC)
    stats: Counter[str] = Counter()
    currencies: Counter[str] = Counter()
    failure_samples: list[str] = []

    async with async_session_factory() as db:
        rows = (
            await db.execute(
                text("""
                    SELECT DISTINCT ON (ps.variant_id, sp.source_url)
                           ps.variant_id,
                           sp.source_url,
                           sp.id AS orig_prov_id,
                           pv.variant_label,
                           p.title AS product_title
                    FROM product_specifications ps
                    JOIN source_provenance sp ON sp.id = ps.provenance_id
                    JOIN product_variants pv ON pv.id = ps.variant_id
                    JOIN products p ON p.id = pv.product_id
                    WHERE sp.source_url ILIKE '%notebookcheck.net%'
                      AND p.is_active = true
                      AND p.deleted_at IS NULL
                    ORDER BY ps.variant_id, sp.source_url, sp.fetched_at DESC
                """)
            )
        ).mappings().all()

    # Group variants by unique Notebookcheck URL so each URL is fetched AT MOST ONCE
    by_url: dict[str, list[dict[str, object]]] = {}
    for r in rows:
        u = str(r["source_url"]).strip()
        if not u.startswith("https://www.notebookcheck.net/"):
            continue
        by_url.setdefault(u, []).append(dict(r))

    stats["unique_urls_scanned"] = len(by_url)
    stats["variant_url_pairs"] = sum(len(v) for v in by_url.values())

    client = SafeHttpClient(
        provider_key="notebookcheck_catalog",
        allowed_hosts=("www.notebookcheck.net",),
        read_timeout=12.0,
        max_bytes=3_145_728,
        max_retries=1,
    )

    sem = asyncio.Semaphore(5)

    async def _fetch(url: str) -> tuple[str, str | None, str | None]:
        async with sem:
            try:
                resp = await client.request(
                    "GET",
                    url,
                    allowed_content_types=("text/html", "application/xhtml+xml"),
                    allow_404=True,
                )
                if resp.status_code != 200:
                    return url, None, f"http_{resp.status_code}"
                return url, resp.body.decode("utf-8", errors="ignore"), None
            except Exception as exc:
                return url, None, type(exc).__name__

    urls = list(by_url.keys())
    print(f"Fetching {len(urls)} unique Notebookcheck pages ({stats['variant_url_pairs']} variant links)...", flush=True)

    # Fetch in chunks of 25 for polite concurrency & incremental progress
    for i in range(0, len(urls), 25):
        chunk = urls[i : i + 25]
        fetched = await asyncio.gather(*(_fetch(u) for u in chunk))

        async with async_session_factory() as db:
            for url, body, err in fetched:
                if err or not body:
                    stats["pages_fetch_failed"] += 1
                    continue
                price_raw, page_gpu, pub_date_str = _extract_price_and_date(body)
                parsed = parse_notebookcheck_price(price_raw)
                if parsed is None:
                    stats["pages_without_price"] += 1
                    continue
                stats["pages_with_price"] += 1
                currencies[parsed.currency] += 1

                fx_res = await convert_international_price(
                    db,
                    parsed.amount,
                    parsed.currency,
                    now=now,
                )
                if fx_res is None:
                    stats["fx_conversion_failed"] += 1
                    if len(failure_samples) < 5:
                        failure_samples.append(f"{parsed.currency} {parsed.amount} ({url[:60]})")
                    continue

                pub_dt: datetime | None = None
                if pub_date_str:
                    try:
                        pub_dt = datetime.fromisoformat(pub_date_str.strip().replace("Z", "+00:00"))
                    except ValueError:
                        pub_dt = None

                prov = SourceProvenance(
                    id=new_uuid7(),
                    source_type="open_spec_catalog",
                    provider_name="notebookcheck_catalog",
                    external_ref=f"nb_price:{parsed.currency}:{parsed.amount}",
                    source_url=url,
                    fetched_at=now,
                    normalization_version="nb_intl_ref_v1",
                    confidence=None,
                    http_status=200,
                )
                db.add(prov)
                await db.flush()

                for link in by_url[url]:
                    vid = uuid.UUID(str(link["variant_id"]))
                    variant = await db.get(ProductVariant, vid)
                    if variant is None:
                        continue
                    product_title = str(link.get("product_title") or "")
                    if product_title and not _url_matches_product_family(product_title, url):
                        stats["cross_family_mismatch_skipped"] += 1
                        continue
                    sp_rows = (
                        await db.execute(
                            select(ProductSpecification).where(ProductSpecification.variant_id == vid)
                        )
                    ).scalars().all()
                    smap = {
                        s.attr_key.lower(): (s.value_text or str(s.value_numeric or ""))
                        for s in sp_rows
                    }
                    is_exact = (not parsed.is_family_level) and _matches_variant_exact(
                        variant, smap, page_gpu, url
                    )
                    _, action = await upsert_notebookcheck_reference_offer(
                        db,
                        variant=variant,
                        source_url=url,
                        parsed=parsed,
                        fx_result=fx_res,
                        prov=prov,
                        is_family_level=not is_exact,
                        review_published_at=pub_dt,
                        now=now,
                    )
                    stats[f"offer_{action}"] += 1
                    if action == "created" or action == "updated":
                        stats["converted_records_saved"] += 1
                        if is_exact:
                            stats["matched_exact_config"] += 1
                        else:
                            stats["matched_family_level"] += 1
            await db.commit()
        print(
            f"  Progress {min(i + 25, len(urls))}/{len(urls)} | with_price={stats['pages_with_price']} "
            f"saved={stats['converted_records_saved']} dup_skipped={stats['offer_duplicate_skipped']}",
            flush=True,
        )

    # Flush Redis discovery query cache so newly added Notebookcheck prices take effect immediately
    try:
        r = get_redis()
        keys = [k async for k in r.scan_iter("cache:owd:query:*")]
        if keys:
            await r.delete(*keys)
    except Exception:
        pass

    result = {
        "stats": dict(stats),
        "currencies": dict(currencies),
        "failure_samples": failure_samples,
    }
    print("BACKFILL_COMPLETE:", json.dumps(result, indent=2), flush=True)
    return result


if __name__ == "__main__":
    asyncio.run(run_backfill())
