"""Regression tests for main-list vs product-detail price, offer-filter, and image parity."""

from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.database import async_session_factory
from app.modules.discovery.models import Product, ProductCategory, ProductVariant
from app.modules.discovery.open_world.catalogue_enrichment import _is_valid_product_image_url
from app.modules.discovery.open_world.notebookcheck_price import select_best_offer_with_provenance
from app.modules.discovery.service import get_product_detail
from app.modules.pricing.models import Offer, Seller
from app.modules.specifications.models import ProductSpecification


def test_image_validator_rejects_banned_primeabgb_and_vishal_shopify() -> None:
    assert (
        _is_valid_product_image_url(
            "https://www.primeabgb.com/wp-content/uploads/2026/09/CXN9440CTO02RIN-1.jpg"
        )
        is False
    )
    assert (
        _is_valid_product_image_url(
            "https://cdn.shopify.com/s/files/1/0864/6144/8507/files/victus-gaming-laptop-15-roku-fro.png?v=1761550337"
        )
        is False
    )
    assert (
        _is_valid_product_image_url(
            "https://m.media-amazon.com/images/I/71abc12345._SL1500_.jpg"
        )
        is True
    )


@pytest.mark.asyncio
async def test_product_detail_variant_price_matches_discovery_canonical_winner(
    client: AsyncClient,
) -> None:
    async with async_session_factory() as db:
        row = (
            await db.execute(
                select(Product, ProductCategory.slug)
                .join(ProductCategory, ProductCategory.id == Product.category_id)
                .where(
                    Product.slug == "lenovo-ideapad-pro-5",
                    Product.is_active.is_(True),
                )
            )
        ).first()
        if row is None:
            pytest.skip("lenovo-ideapad-pro-5 not present in test DB")
        prod, cat_slug = row
        detail = await get_product_detail(db, prod.slug)
        assert len(detail.variants) >= 1

        for v_dto in detail.variants:
            offers = (
                await db.execute(
                    select(Offer, Seller.name, Seller.seller_type, Seller.domain)
                    .join(Seller, Seller.id == Offer.seller_id)
                    .where(
                        Offer.variant_id == v_dto.id,
                        Offer.is_active.is_(True),
                        Offer.anomaly_flagged.is_(False),
                    )
                )
            ).all()
            sp_rows = (
                await db.execute(
                    select(ProductSpecification).where(ProductSpecification.variant_id == v_dto.id)
                )
            ).scalars().all()
            ctx = (
                f"{prod.title} {v_dto.variant_label} "
                + " ".join((s.value_text or f"{s.value_numeric} {s.unit or ''}".strip()) for s in sp_rows)
                if cat_slug == "laptops-workstations"
                else ""
            )
            best_off, best_prov, _ = select_best_offer_with_provenance(
                offers,
                exclude_international_references=True,
                exclude_untrusted_sellers=True,
                require_multi_source=False,
                min_sources=2,
                max_spread_ratio=Decimal("1.35"),
                product_context=ctx,
            )
            expected_price = best_off.current_price if best_off is not None else None
            assert v_dto.price_inr == expected_price
            assert v_dto.price_provenance is not None
            assert v_dto.price_provenance["price_source_kind"] == best_prov["price_source_kind"]

        # Verify HTTP trusted_indian_only=true excludes Notebookcheck international references
        priced_v = next((v for v in detail.variants if v.price_inr is not None), None)
        if priced_v is not None:
            resp = await client.get(
                f"/api/v1/variants/{priced_v.id}/offers?condition=all&include_stale=false&trusted_indian_only=true"
            )
            assert resp.status_code == 200
            data = resp.json()["data"]
            assert len(data) >= 1
            for item in data:
                assert "notebookcheck" not in (item["seller"]["name"] or "").lower()
                assert (item.get("native_currency") or "INR").upper() == "INR"
            assert Decimal(str(data[0]["current_price_inr"])) == priced_v.price_inr
