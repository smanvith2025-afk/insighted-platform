"""Registry of all 13 bounded logical modules in the InsightEd modular monolith."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter

from app.modules._base import ModuleDescriptor
from app.modules.academic.router import DESCRIPTOR as S2_DESC
from app.modules.academic.router import admin_academic_router as s2_admin_academic_router
from app.modules.academic.router import checklist_router as s2_checklist_router
from app.modules.academic.router import router as s2_router
from app.modules.ai_assistant.router import DESCRIPTOR as S9_DESC
from app.modules.ai_assistant.router import router as s9_router
from app.modules.analytics_explainability.router import DESCRIPTOR as S13_DESC
from app.modules.analytics_explainability.router import router as s13_router
from app.modules.auth_profiles.router import DESCRIPTOR as S1_DESC
from app.modules.auth_profiles.router import (
    admin_verification_router as s1_admin_verification_router,
)
from app.modules.auth_profiles.router import profile_router as s1_profile_router
from app.modules.auth_profiles.router import router as s1_router
from app.modules.auth_profiles.router import verification_router as s1_verification_router
from app.modules.budget.router import DESCRIPTOR as S10_DESC
from app.modules.budget.router import router as s10_router
from app.modules.budget.router import watchlist_router as s10_watchlist_router
from app.modules.compatibility.router import DESCRIPTOR as S7_DESC
from app.modules.compatibility.router import router as s7_router
from app.modules.discovery.open_world.router import router as s3_open_world_router
from app.modules.discovery.router import DESCRIPTOR as S3_DESC
from app.modules.discovery.router import admin_data_quality_router as s3_admin_data_quality_router
from app.modules.discovery.router import products_router as s3_products_router
from app.modules.discovery.router import router as s3_router
from app.modules.discovery.router import variants_router as s3_variants_router
from app.modules.marketplace.router import DESCRIPTOR as S11_DESC
from app.modules.marketplace.router import groups_router as s11_groups_router
from app.modules.marketplace.router import labs_router as s11_labs_router
from app.modules.marketplace.router import rentals_router as s11_rentals_router
from app.modules.marketplace.router import router as s11_router
from app.modules.notifications.router import DESCRIPTOR as S12_DESC
from app.modules.notifications.router import price_alerts_router as s12_price_alerts_router
from app.modules.notifications.router import router as s12_router
from app.modules.pricing.router import DESCRIPTOR as S4_DESC
from app.modules.pricing.router import admin_pricing_router as s4_admin_pricing_router
from app.modules.pricing.router import admin_providers_router as s4_admin_providers_router
from app.modules.pricing.router import offers_router as s4_offers_router
from app.modules.pricing.router import router as s4_router
from app.modules.pricing.router import variant_offers_router as s4_variant_offers_router
from app.modules.recommendations.router import DESCRIPTOR as S8_DESC
from app.modules.recommendations.router import router as s8_router
from app.modules.reviews.router import DESCRIPTOR as S5_DESC
from app.modules.reviews.router import router as s5_router
from app.modules.specifications.router import DESCRIPTOR as S6_DESC
from app.modules.specifications.router import router as s6_router

REGISTERED_MODULES: tuple[ModuleDescriptor, ...] = (
    S1_DESC,
    S2_DESC,
    S3_DESC,
    S4_DESC,
    S5_DESC,
    S6_DESC,
    S7_DESC,
    S8_DESC,
    S9_DESC,
    S10_DESC,
    S11_DESC,
    S12_DESC,
    S13_DESC,
)

api_v1_router = APIRouter()


@api_v1_router.get("/modules", summary="List all 13 registered logical modules")
async def list_modules() -> dict[str, Any]:
    """Return metadata for the 13 bounded logical modules."""
    return {
        "data": [
            {
                "code": mod.code,
                "name": mod.name,
                "package": mod.package,
                "target_phase": mod.target_phase,
                "status": mod.status,
                "summary": mod.summary,
            }
            for mod in REGISTERED_MODULES
        ],
        "meta": {
            "total_modules": len(REGISTERED_MODULES),
            "currency": "INR",
            "generated_at": datetime.now(UTC).isoformat(),
        },
    }


for _router in (
    s1_router,
    s1_profile_router,
    s1_verification_router,
    s1_admin_verification_router,
    s2_router,
    s2_checklist_router,
    s2_admin_academic_router,
    s3_router,
    s3_open_world_router,
    s3_products_router,
    s3_variants_router,
    s3_admin_data_quality_router,
    s4_router,
    s4_variant_offers_router,
    s4_offers_router,
    s4_admin_providers_router,
    s4_admin_pricing_router,
    s5_router,
    s6_router,
    s7_router,
    s8_router,
    s9_router,
    s10_router,
    s10_watchlist_router,
    s11_router,
    s11_rentals_router,
    s11_labs_router,
    s11_groups_router,
    s12_router,
    s12_price_alerts_router,
    s13_router,
):
    api_v1_router.include_router(_router)
