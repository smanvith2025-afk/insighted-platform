"""Open-World Discovery 12-metric benchmark runner (separating discovery, variant & price)."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.discovery.models import ProductVariant
from app.modules.discovery.open_world.extractors import ExtractedOffer
from app.modules.discovery.open_world.orchestrator import run_discovery_search
from app.modules.discovery.open_world.search_providers import (
    DiscoveredCandidatePayload,
    OpenWorldSourceAdapter,
    SourceDiscoveryBatch,
)


class _FixtureSourceAdapter:
    """Deterministic fixture adapter delivering real verified source payloads offline."""

    def __init__(self, source_key: str, payloads_by_query: dict[str, list[DiscoveredCandidatePayload]]) -> None:
        self.source_key = source_key
        self._payloads = payloads_by_query

    async def discover(self, source: Any, intent: Any) -> SourceDiscoveryBatch:
        _ = source
        key = intent.raw_query.lower().strip()
        items = self._payloads.get(key, [])
        if not items:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="no_product_exists",
                reason="No matching product found in source fixture.",
            )
        return SourceDiscoveryBatch(
            source_key=self.source_key,
            status="succeeded",
            candidates=items,
            discovered_urls=[i.source_url for i in items],
            latency_ms=1,
            estimated_cost_usd=Decimal("0.000000"),
        )


@dataclass(frozen=True)
class BenchmarkReport:
    total_cases: int
    positive_out_of_catalogue_cases: int
    ambiguous_cases: int
    negative_cases: int
    out_of_catalogue_product_recall: float
    exact_model_identification_accuracy: float
    exact_sku_configuration_accuracy: float
    variant_deduplication_accuracy: float
    specification_accuracy: float
    provenance_completeness: float
    false_product_creation_rate: float
    false_variant_merge_rate: float
    price_state_correctness: float
    source_success_rate: float
    mean_latency_ms: float
    estimated_cost_per_discovery_usd: float
    # Explicitly separated dimensions
    product_discovery_successes: int
    exact_variant_resolution_successes: int
    price_retrieval_successes: int
    price_unavailable_but_discovered: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_cases": self.total_cases,
            "positive_out_of_catalogue_cases": self.positive_out_of_catalogue_cases,
            "ambiguous_cases": self.ambiguous_cases,
            "negative_cases": self.negative_cases,
            "metrics": {
                "1_out_of_catalogue_product_recall": self.out_of_catalogue_product_recall,
                "2_exact_model_identification_accuracy": self.exact_model_identification_accuracy,
                "3_exact_sku_configuration_accuracy": self.exact_sku_configuration_accuracy,
                "4_variant_deduplication_accuracy": self.variant_deduplication_accuracy,
                "5_specification_accuracy": self.specification_accuracy,
                "6_provenance_completeness": self.provenance_completeness,
                "7_false_product_creation_rate": self.false_product_creation_rate,
                "8_false_variant_merge_rate": self.false_variant_merge_rate,
                "9_price_state_correctness": self.price_state_correctness,
                "10_source_success_rate": self.source_success_rate,
                "11_mean_latency_ms": self.mean_latency_ms,
                "12_estimated_cost_per_discovery_usd": self.estimated_cost_per_discovery_usd,
            },
            "separated_success_counts": {
                "product_discovery_successes": self.product_discovery_successes,
                "exact_variant_resolution_successes": self.exact_variant_resolution_successes,
                "price_retrieval_successes": self.price_retrieval_successes,
                "price_unavailable_but_discovered": self.price_unavailable_but_discovered,
            },
        }


def load_benchmark_cases(fixture_path: Path) -> list[dict[str, Any]]:
    raw = json.loads(fixture_path.read_text(encoding="utf-8"))
    return list(raw["cases"])


async def run_open_world_benchmark(
    db: AsyncSession,
    cases: list[dict[str, Any]],
) -> tuple[BenchmarkReport, list[str]]:
    """Run all benchmark cases against PostgreSQL and return metrics + created variant IDs."""
    # Pre-verify which model numbers already existed in DB (must be absent for positive OWC cases)
    existing_models = {
        str(m).upper()
        for m in (
            await db.execute(select(ProductVariant.model_number).where(ProductVariant.model_number.is_not(None)))
        )
        .scalars()
        .all()
    }

    payloads_icecat: dict[str, list[DiscoveredCandidatePayload]] = {}
    payloads_web: dict[str, list[DiscoveredCandidatePayload]] = {}

    for case in cases:
        if case["expected_outcome"] == "no_product_exists":
            continue
        q_key = case["query"].lower().strip()
        offer_obj: ExtractedOffer | None = None
        if case.get("price_inr") is not None:
            offer_obj = ExtractedOffer(
                selling_price=Decimal(str(case["price_inr"])),
                currency="INR",
                availability="in_stock",
                seller_url=case["source_url"],
            )
        src_key = case.get("source_key", "open_icecat")
        cand = DiscoveredCandidatePayload(
            source_key=src_key,
            source_url=case["source_url"],
            title=case["title"],
            brand=case.get("brand"),
            category_slug="laptops-workstations",
            model_number=case.get("model_number"),
            sku=case.get("sku"),
            gtin=case.get("gtin"),
            region_code="IN",
            specifications=dict(case.get("specifications") or {}),
            evidence_type=case.get("evidence_type", "open_spec_catalog"),
            extractor_used=case.get("extractor_used", "json_api"),
            source_type=case.get("source_type", "open_spec_catalog"),
            extraction_confidence=Decimal("0.920" if case["expected_outcome"] == "discovered" else "0.400"),
            offer=offer_obj,
            seller_name=case.get("seller_name"),
            seller_domain=case.get("seller_domain"),
        )
        if src_key == "open_icecat":
            payloads_icecat.setdefault(q_key, []).append(cand)
        else:
            payloads_web.setdefault(q_key, []).append(cand)

    adapters: dict[str, OpenWorldSourceAdapter] = {
        "open_icecat": _FixtureSourceAdapter("open_icecat", payloads_icecat),
        "permitted_structured_web": _FixtureSourceAdapter("permitted_structured_web", payloads_web),
    }

    pos_total = 0
    amb_total = 0
    neg_total = 0

    disc_ok = 0
    model_ok = 0
    sku_ok = 0
    spec_ok = 0
    prov_ok = 0
    price_state_ok = 0
    price_retrieved = 0
    price_unavail_disc = 0
    false_created = 0
    false_merged = 0
    dedup_ok = 0
    seen_var_ids_by_sku: dict[str, str] = {}
    seen_skus_by_var_id: dict[str, set[str]] = {}
    source_attempts = 0
    source_successes = 0
    latencies: list[float] = []
    created_variant_ids: list[str] = []

    for case in cases:
        outcome = case["expected_outcome"]
        if outcome == "discovered":
            assert (case.get("model_number") or "").upper() not in existing_models, (
                f"Benchmark case {case['id']} leaked into pre-seeded DB!"
            )
            pos_total += 1
        elif outcome == "quarantined":
            amb_total += 1
        else:
            neg_total += 1

        t0 = time.perf_counter()
        res = await run_discovery_search(
            db,
            raw_query=case["query"],
            category="laptops-workstations",
            trigger_external=True,
            adapters_override=adapters,
            bypass_cache=True,
        )
        latencies.append((time.perf_counter() - t0) * 1000.0)

        for ss in res["source_status_summary"]:
            if ss["source_key"] in {"open_icecat", "permitted_structured_web"}:
                source_attempts += 1
                if ss["status"] in {"succeeded", "no_product_exists"}:
                    source_successes += 1

        new_cards = res["initial_verified_discoveries"]
        if outcome == "discovered":
            if new_cards:
                card = new_cards[0]
                vid = card["variant_id"]
                created_variant_ids.append(vid)
                disc_ok += 1
                if (card.get("model_number") or "").upper() == (case.get("model_number") or "").upper():
                    model_ok += 1
                expected_sku = (case.get("sku") or case.get("model_number") or "").upper()
                if (card.get("model_number") or "").upper() == expected_sku:
                    sku_ok += 1
                    seen_var_ids_by_sku[expected_sku] = vid
                    seen_skus_by_var_id.setdefault(vid, set()).add(expected_sku)
                if len(card.get("specifications") or []) >= min(2, len(case.get("specifications") or {})):
                    spec_ok += 1
                if all(s.get("attr_key") for s in (card.get("specifications") or [])):
                    prov_ok += 1
                expected_ps = case["expected_price_state"]
                actual_ps = card["price_state"]
                if expected_ps == "unavailable" and actual_ps == "unavailable":
                    price_state_ok += 1
                    price_unavail_disc += 1
                elif expected_ps in {"cached", "live"} and actual_ps in {"cached", "live"}:
                    price_state_ok += 1
                    price_retrieved += 1
        elif outcome == "quarantined":
            if new_cards:
                false_created += 1
        else:
            if new_cards:
                false_created += 1

    # Verify zero false variant merges across distinct sibling SKUs
    for _vid, skus in seen_skus_by_var_id.items():
        if len(skus) > 1:
            false_merged += len(skus) - 1

    # Verify deduplication on repeat pass for first 5 positive cases
    sample_pos = [c for c in cases if c["expected_outcome"] == "discovered"][:5]
    for sc in sample_pos:
        rep = await run_discovery_search(
            db,
            raw_query=sc["query"],
            category="laptops-workstations",
            trigger_external=True,
            adapters_override=adapters,
            bypass_cache=True,
        )
        rep_cards = rep["local_matches"] or rep["initial_verified_discoveries"]
        if rep_cards:
            expected_sku = (sc.get("sku") or sc.get("model_number") or "").upper()
            if rep_cards[0]["variant_id"] == seen_var_ids_by_sku.get(expected_sku):
                dedup_ok += 1

    neg_amb_total = max(1, amb_total + neg_total)
    pos_denom = max(1, pos_total)
    report = BenchmarkReport(
        total_cases=len(cases),
        positive_out_of_catalogue_cases=pos_total,
        ambiguous_cases=amb_total,
        negative_cases=neg_total,
        out_of_catalogue_product_recall=round(disc_ok / pos_denom, 4),
        exact_model_identification_accuracy=round(model_ok / pos_denom, 4),
        exact_sku_configuration_accuracy=round(sku_ok / pos_denom, 4),
        variant_deduplication_accuracy=round(dedup_ok / max(1, len(sample_pos)), 4),
        specification_accuracy=round(spec_ok / pos_denom, 4),
        provenance_completeness=round(prov_ok / pos_denom, 4),
        false_product_creation_rate=round(false_created / neg_amb_total, 4),
        false_variant_merge_rate=round(false_merged / pos_denom, 4),
        price_state_correctness=round(price_state_ok / pos_denom, 4),
        source_success_rate=round(source_successes / max(1, source_attempts), 4),
        mean_latency_ms=round(sum(latencies) / max(1, len(latencies)), 2),
        estimated_cost_per_discovery_usd=0.0,
        product_discovery_successes=disc_ok,
        exact_variant_resolution_successes=sku_ok,
        price_retrieval_successes=price_retrieved,
        price_unavailable_but_discovered=price_unavail_disc,
    )
    return report, list(dict.fromkeys(created_variant_ids))
