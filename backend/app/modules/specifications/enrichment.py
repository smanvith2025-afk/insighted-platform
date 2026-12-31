"""Automatic configuration-safe specification extraction, completeness scoring & enrichment."""

from __future__ import annotations

import contextlib
import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_uuid7
from app.core.redis import get_redis
from app.core.safe_http import DnsResolver
from app.modules.discovery.identity import sanitize_text
from app.modules.discovery.models import Brand, Product, ProductVariant
from app.modules.discovery.open_world.live_adapters import (
    ExaOfficialSearchAdapter,
    TavilyOfficialSearchAdapter,
)
from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.search_providers import OpenIcecatAdapter
from app.modules.reviews.models import BenchmarkMeasurement
from app.modules.specifications.models import ProductSpecification, SourceProvenance

CRITICAL_SPEC_KEYS: tuple[str, ...] = (
    "cpu",
    "gpu",
    "ram_gb",
    "storage_gb",
    "display_inches",
    "resolution",
    "panel_type",
    "weight_kg",
    "battery_wh",
    "os",
)

EXTENDED_SPEC_KEYS: tuple[str, ...] = (
    "cpu_cores",
    "cpu_clock_ghz",
    "gpu_type",
    "vram_gb",
    "gpu_tgp_w",
    "ram_type",
    "ram_speed_mhz",
    "ram_slots",
    "upgradeable_ram",
    "max_ram_gb",
    "storage_interface",
    "storage_slots",
    "refresh_hz",
    "brightness_nits",
    "color_gamut",
    "color_accuracy_delta_e",
    "hdr",
    "response_time_ms",
    "charger_weight_g",
    "dimensions",
    "battery_runtime_wifi_h",
    "charging",
    "ports",
    "thunderbolt_usb4",
    "hdmi",
    "ethernet",
    "wireless",
    "bluetooth",
    "keyboard",
    "webcam",
    "speakers",
    "chassis_material",
    "cooling_fan_noise_db",
    "warranty",
)

# Chassis-invariant attributes safe to attach as family_level even if GPU/RAM differs
FAMILY_SAFE_ATTRS: frozenset[str] = frozenset(
    {
        "ports",
        "thunderbolt_usb4",
        "hdmi",
        "ethernet",
        "wireless",
        "bluetooth",
        "webcam",
        "keyboard",
        "speakers",
        "chassis_material",
        "dimensions",
        "warranty",
        "display_inches",
    }
)

# Config-specific attributes that must NEVER be attached from a conflicting GPU/RAM model
CONFIG_SPECIFIC_ATTRS: frozenset[str] = frozenset(
    {
        "cpu",
        "cpu_cores",
        "cpu_clock_ghz",
        "gpu",
        "gpu_type",
        "vram_gb",
        "gpu_tgp_w",
        "ram_gb",
        "ram_type",
        "ram_speed_mhz",
        "max_ram_gb",
        "storage_gb",
        "storage_interface",
        "battery_runtime_wifi_h",
        "cooling_fan_noise_db",
    }
)


def assess_spec_completeness(specs: list[dict[str, Any]] | list[ProductSpecification]) -> dict[str, Any]:
    """Compute specification completeness strictly separately from match_score."""
    present_keys: set[str] = set()
    verified_keys: set[str] = set()
    for s in specs:
        if isinstance(s, dict):
            k = str(s.get("attr_key") or "").lower()
            is_v = bool(s.get("is_verified"))
        else:
            k = str(s.attr_key or "").lower()
            is_v = bool(s.is_verified)
        if not k:
            continue
        present_keys.add(k)
        if is_v:
            verified_keys.add(k)

    crit_present = [k for k in CRITICAL_SPEC_KEYS if k in present_keys]
    crit_missing = [k for k in CRITICAL_SPEC_KEYS if k not in present_keys]
    ext_present = [k for k in EXTENDED_SPEC_KEYS if k in present_keys]
    ext_missing = [k for k in EXTENDED_SPEC_KEYS if k not in present_keys]

    # Weighted completeness: 70% critical fields + 30% extended research fields
    crit_ratio = len(crit_present) / len(CRITICAL_SPEC_KEYS)
    ext_ratio = min(1.0, len(ext_present) / 14.0)  # 14+ extended specs = full extended research
    completeness_pct = round((crit_ratio * 70.0) + (ext_ratio * 30.0), 1)

    return {
        "completeness_pct": completeness_pct,
        "critical_present": crit_present,
        "critical_missing": crit_missing,
        "extended_present": ext_present,
        "extended_missing": ext_missing[:12],
        "verified_count": len(verified_keys),
        "total_count": len(present_keys),
    }


def _spec_matches_variant_config(variant: ProductVariant, cand_specs: dict[str, str]) -> bool:
    """Return True if candidate specs are compatible with the target variant's GPU/RAM."""
    v_diff = variant.differentiators or {}
    v_gpu = str(v_diff.get("gpu") or "").lower().replace(" ", "")
    p_gpu = str(cand_specs.get("gpu") or "").lower().replace(" ", "")
    if v_gpu and p_gpu:
        vg = re.search(r"(rtx\d{4}(?:ti|super)?|rx\d{4}[smx]?)", v_gpu)
        pg = re.search(r"(rtx\d{4}(?:ti|super)?|rx\d{4}[smx]?)", p_gpu)
        if vg and pg and vg.group(1) != pg.group(1):
            return False
    v_ram = str(v_diff.get("ram_gb") or "").strip()
    p_ram = str(cand_specs.get("ram_gb") or "")
    if v_ram and p_ram:
        pr = re.search(r"(\d+)", p_ram)
        if pr and pr.group(1) != v_ram:
            return False
    return True


def _parse_numeric_unit(raw_val: str) -> tuple[Decimal | None, str | None]:
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*([a-zA-Z%°/()\-]+(?:\s+[a-zA-Z]+)?)\s*$", raw_val)
    if not m:
        return None, None
    try:
        num = Decimal(m.group(1))
    except Exception:
        return None, None
    return num, m.group(2).strip()[:32]


async def enrich_variant_specifications(
    db: AsyncSession,
    variant_id: uuid.UUID,
    *,
    bypass_lock: bool = False,
    force: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
) -> dict[str, Any]:
    """Query permitted free sources to fill missing specifications with field-level provenance."""
    variant = await db.get(ProductVariant, variant_id)
    if variant is None:
        return {"status": "not_found", "added_specs": 0, "conflicts": 0}
    product = await db.get(Product, variant.product_id)
    if product is None:
        return {"status": "not_found", "added_specs": 0, "conflicts": 0}
    brand = await db.get(Brand, product.brand_id) if product.brand_id else None

    existing_rows = list(
        (
            await db.execute(
                select(ProductSpecification).where(ProductSpecification.variant_id == variant_id)
            )
        ).scalars().all()
    )
    before = assess_spec_completeness(existing_rows)
    if not force and not before["critical_missing"] and before["verified_count"] >= 14:
        return {
            "status": "already_complete",
            "added_specs": 0,
            "conflicts": 0,
            "before_completeness_pct": before["completeness_pct"],
            "after_completeness_pct": before["completeness_pct"],
        }

    lock_key = f"lock:spec_enrich:{variant_id}"
    lock_acquired = False
    if not bypass_lock:
        try:
            lock_acquired = bool(await get_redis().set(lock_key, "1", nx=True, ex=45))
            if not lock_acquired:
                return {"status": "already_running", "added_specs": 0, "conflicts": 0}
        except Exception:
            lock_acquired = False

    try:
        candidates = []
        sources_queried: list[str] = []
        sources_succeeded: list[str] = []

        # 1. Exact MPN lookup via Open Icecat (authorized free API)
        code = variant.model_number or variant.mpn_or_isbn
        if brand and code and len(code) >= 5:
            sources_queried.append("open_icecat")
            try:
                ic = OpenIcecatAdapter(transport=transport, resolver=resolver)
                ic_intent = understand_query(f"{brand.name} {code}")
                batch = await ic.discover(source=None, intent=ic_intent)  # type: ignore[arg-type]
                if batch.status == "succeeded" and batch.candidates:
                    sources_succeeded.append("open_icecat")
                    candidates.extend(batch.candidates)
            except Exception:
                pass

        # 2. Official Brand & Trusted Indian Retailer spec lookup (Exa primary, Tavily fallback)
        query_label = product.family_name or product.title
        if variant.model_number and len(variant.model_number) >= 6:
            query_label = f"{query_label} {variant.model_number}"
        enrich_intent = understand_query(query_label)
        sources_queried.append("exa_search_api")
        exa_found = 0
        try:
            exa = ExaOfficialSearchAdapter(transport=transport, resolver=resolver, max_results=5)
            batch = await exa.discover(source=None, intent=enrich_intent)  # type: ignore[arg-type]
            if batch.status == "succeeded" and batch.candidates:
                sources_succeeded.append("exa_search_api")
                candidates.extend(batch.candidates)
                exa_found = len(batch.candidates)
        except Exception:
            pass

        if exa_found == 0:
            sources_queried.append("tavily_search_api")
            try:
                tavily = TavilyOfficialSearchAdapter(
                    transport=transport, resolver=resolver, max_results=5
                )
                batch = await tavily.discover(source=None, intent=enrich_intent)  # type: ignore[arg-type]
                if batch.status == "succeeded" and batch.candidates:
                    sources_succeeded.append("tavily_search_api")
                    candidates.extend(batch.candidates)
            except Exception:
                pass

        existing_by_key: dict[str, ProductSpecification] = {
            s.attr_key.lower(): s for s in existing_rows
        }
        now = datetime.now(UTC)
        added_specs = 0
        family_safe_added = 0
        conflicts = 0
        benchmarks_added = 0

        for cand in candidates:
            if not cand.specifications:
                continue
            exact_match = _spec_matches_variant_config(variant, cand.specifications)
            prov_source_type = (
                "manufacturer_public"
                if cand.evidence_type == "manufacturer_official"
                else ("official_api" if cand.evidence_type == "authorized_retailer" else "open_spec_catalog")
            )
            prov = SourceProvenance(
                id=new_uuid7(),
                source_type=prov_source_type,
                provider_name=cand.source_key,
                external_ref=cand.model_number or cand.sku,
                source_url=cand.source_url,
                fetched_at=now,
                normalization_version="enrich-v2",
                confidence=Decimal("0.920") if exact_match else Decimal("0.700"),
                http_status=200,
            )
            db.add(prov)
            await db.flush()

            for raw_k, raw_v in cand.specifications.items():
                k = str(raw_k).lower().strip()[:64]
                val = sanitize_text(str(raw_v), max_len=240)
                if not k or not val:
                    continue
                if not exact_match and k not in FAMILY_SAFE_ATTRS:
                    # NEVER attach conflicting GPU/RAM/CPU specs from a different configuration!
                    continue
                if k in existing_by_key:
                    ex = existing_by_key[k]
                    ex_txt = (ex.value_text or str(ex.value_numeric or "")).strip().lower()
                    if (
                        exact_match
                        and ex_txt
                        and val.lower() not in ex_txt
                        and ex_txt not in val.lower()
                        and k in CONFIG_SPECIFIC_ATTRS
                        and not ex.has_spec_conflict
                    ):
                        ex.has_spec_conflict = True
                        conflicts += 1
                    continue

                num_val, unit_val = _parse_numeric_unit(val)
                spec_row = ProductSpecification(
                    id=new_uuid7(),
                    variant_id=variant.id,
                    attr_key=k,
                    value_numeric=num_val,
                    unit=unit_val,
                    value_text=None if num_val is not None and unit_val else val,
                    is_verified=bool(exact_match),
                    has_spec_conflict=False,
                    provenance_id=prov.id,
                )
                db.add(spec_row)
                existing_by_key[k] = spec_row
                added_specs += 1
                if not exact_match:
                    family_safe_added += 1

            # Persist independently measured benchmarks ONLY for exact-config matches
            if exact_match and cand.benchmarks:
                for bm in cand.benchmarks:
                    metric = sanitize_text(str(bm.get("metric_name") or ""), max_len=160)
                    src_name = sanitize_text(str(bm.get("source_name") or cand.source_key), max_len=120)
                    cat = str(bm.get("category") or "cpu")
                    if not metric or cat not in {
                        "cpu", "gpu", "gaming", "battery", "display", "thermals", "noise", "portability"
                    }:
                        continue
                    exists_bm = (
                        await db.execute(
                            select(BenchmarkMeasurement.id).where(
                                BenchmarkMeasurement.variant_id == variant.id,
                                BenchmarkMeasurement.metric_name == metric,
                                BenchmarkMeasurement.source_name == src_name,
                            )
                        )
                    ).scalar_one_or_none()
                    if exists_bm is not None:
                        continue
                    vn: Decimal | None = None
                    if bm.get("value_numeric") is not None:
                        with contextlib.suppress(Exception):
                            vn = Decimal(str(bm["value_numeric"]))
                    db.add(
                        BenchmarkMeasurement(
                            id=new_uuid7(),
                            variant_id=variant.id,
                            professional_review_id=None,
                            category=cat,
                            metric_name=metric,
                            value_numeric=vn,
                            value_text=None,
                            unit=sanitize_text(str(bm["unit"]), max_len=32) if bm.get("unit") else None,
                            test_methodology=(
                                sanitize_text(str(bm.get("test_methodology") or ""), max_len=500) or None
                            ),
                            is_independently_measured=bool(bm.get("is_independently_measured", True)),
                            source_name=src_name,
                            source_url=str(bm.get("source_url") or cand.source_url),
                            measured_at=now,
                            provenance_id=prov.id,
                            created_at=now,
                        )
                    )
                    benchmarks_added += 1

        await db.flush()
        after = assess_spec_completeness(list(existing_by_key.values()))
        return {
            "status": "enriched" if added_specs > 0 else "no_new_specs",
            "sources_queried": sources_queried,
            "sources_succeeded": sources_succeeded,
            "added_specs": added_specs,
            "family_level_specs_added": family_safe_added,
            "benchmarks_added": benchmarks_added,
            "conflicts": conflicts,
            "before_completeness_pct": before["completeness_pct"],
            "after_completeness_pct": after["completeness_pct"],
            "critical_missing": after["critical_missing"],
        }
    finally:
        if lock_acquired:
            with contextlib.suppress(Exception):
                await get_redis().delete(lock_key)
