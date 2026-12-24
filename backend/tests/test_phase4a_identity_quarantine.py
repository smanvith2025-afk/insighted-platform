"""Phase 4 Checkpoint 4A tests: identity, fingerprinting, deduplication, quarantine, RBAC, and demo seed."""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.database import async_session_factory
from app.core.ids import new_uuid7
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.discovery.identity import (
    ExistingVariantSnapshot,
    build_candidate_identity,
    compute_sku_fingerprint,
    evaluate_candidate_match,
    sanitize_text,
    validate_and_normalize_gtin,
    validate_and_normalize_isbn13,
)
from app.modules.discovery.models import (
    Brand,
    Product,
    ProductCategory,
    ProductVariant,
    SellerProductMapping,
)
from app.modules.discovery.seed import seed_phase4a_catalogue
from app.modules.pricing.models import Offer, OfferConflictLog, PriceHistory, ProviderConfig, Seller


@pytest.fixture(autouse=True)
async def _disable_rl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)


async def _mk_user(client: AsyncClient, prefix: str, role: str) -> tuple[str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.ac.in"
    pw = "Strong!Password2026"
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": pw, "full_name": prefix, "dpdp_consent": True},
    )
    if role != "student":
        async with async_session_factory() as session:
            await session.execute(text("UPDATE users SET role = :r WHERE email = :e"), {"r": role, "e": email})
            await session.commit()
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    return email, login.json()["data"]["access_token"]


# ---------------------------------------------------------------------------
# Pure deterministic unit tests (no DB required)
# ---------------------------------------------------------------------------
def test_isbn13_and_gtin_check_digit_validation() -> None:
    # Valid ISBN-13 (CLRS 3rd ed. MIT Press) & ISBN-10 conversion
    assert validate_and_normalize_isbn13("978-0-262-03384-8") == "9780262033848"
    assert validate_and_normalize_isbn13("0-262-03384-4") == "9780262033848"
    # Corrupted check digit must fail (never used as hard ID)
    assert validate_and_normalize_isbn13("978-0-262-03384-9") is None
    assert validate_and_normalize_isbn13("0-262-03384-5") is None
    # Valid EAN-13 / UPC-12 & invalid GTIN
    assert validate_and_normalize_gtin("4006381333931") == "4006381333931"
    assert validate_and_normalize_gtin("4006381333932") is None
    assert validate_and_normalize_gtin("036000291452") == "036000291452"
    assert validate_and_normalize_gtin("036000291459") is None


def test_deterministic_fingerprint_and_variant_separation() -> None:
    fp_a = compute_sku_fingerprint(
        category_family="laptops-workstations",
        brand_name="Lenovo",
        primary_id="THINKPAD-E14",
        differentiators={"ram_gb": "8 GB", "storage_gb": "512GB"},
        region_code="in",
    )
    fp_b = compute_sku_fingerprint(
        category_family="laptops-workstations",
        brand_name="  lenovo ",
        primary_id="thinkpad-e14",
        differentiators={"storage_gb": "512 gb", "ram_gb": "8GB"},
        region_code="IN",
    )
    fp_16gb = compute_sku_fingerprint(
        category_family="laptops-workstations",
        brand_name="Lenovo",
        primary_id="THINKPAD-E14",
        differentiators={"ram_gb": "16GB", "storage_gb": "512GB"},
        region_code="IN",
    )
    fp_1tb = compute_sku_fingerprint(
        category_family="laptops-workstations",
        brand_name="Lenovo",
        primary_id="THINKPAD-E14",
        differentiators={"ram_gb": "8GB", "storage_gb": "1TB"},
        region_code="IN",
    )
    assert fp_a == fp_b
    assert len(fp_a) == 64
    assert fp_a != fp_16gb
    assert fp_a != fp_1tb


def test_sanitize_text_strips_html_and_controls() -> None:
    dirty = "Arduino <script>alert(1)</script>Uno\x00   R3\n<b>Kit</b>"
    cleaned = sanitize_text(dirty)
    assert "<script>" not in cleaned
    assert "<b>" not in cleaned
    assert "\x00" not in cleaned
    assert "Arduino" in cleaned and "Uno R3" in cleaned


def test_identity_matching_matrix_exact_probable_ambiguous_conflict() -> None:
    esp_4mb = ExistingVariantSnapshot(
        variant_id=str(new_uuid7()),
        product_title="ESP32-DevKitC Development Board",
        category_slug="microcontrollers-dev-boards",
        brand_name="Espressif",
        sku_fingerprint=compute_sku_fingerprint(
            category_family="microcontrollers-dev-boards",
            brand_name="Espressif",
            primary_id="ESP32-WROOM-32E-N4",
            differentiators={"flash_mb": "4MB"},
            region_code="IN",
        ),
        mpn_or_isbn="ESP32-WROOM-32E-N4",
        gtin="4006381333931",
        model_number="ESP32-WROOM-32E",
        region_code="IN",
        differentiators={"flash_mb": "4mb"},
    )
    laptop_8gb = ExistingVariantSnapshot(
        variant_id=str(new_uuid7()),
        product_title="Lenovo ThinkPad E14 Laptop",
        category_slug="laptops-workstations",
        brand_name="Lenovo",
        sku_fingerprint=compute_sku_fingerprint(
            category_family="laptops-workstations",
            brand_name="Lenovo",
            primary_id="THINKPAD-E14",
            differentiators={"ram_gb": "8GB", "storage_gb": "512GB"},
            region_code="IN",
        ),
        mpn_or_isbn=None,
        gtin=None,
        model_number="THINKPAD-E14",
        region_code="IN",
        differentiators={"ram_gb": "8gb", "storage_gb": "512gb"},
    )
    existing = [esp_4mb, laptop_8gb]

    # 1. Exact MPN match with consistent specs -> exact_match
    d_exact = evaluate_candidate_match(
        build_candidate_identity(
            raw_title="Espressif ESP32-DevKitC 4MB",
            brand_name="Espressif",
            category_slug="microcontrollers-dev-boards",
            raw_mpn="esp32-wroom-32e-n4",
            differentiators={"flash_mb": "4MB"},
        ),
        existing,
    )
    assert d_exact.classification == "exact_match"
    assert d_exact.canonical_variant_id == esp_4mb.variant_id

    # 2. Conflicting GTIN on same MPN -> incompatible_variant & quarantined
    d_gtin_conflict = evaluate_candidate_match(
        build_candidate_identity(
            raw_title="Espressif ESP32-DevKitC",
            brand_name="Espressif",
            category_slug="microcontrollers-dev-boards",
            raw_mpn="ESP32-WROOM-32E-N4",
            raw_gtin="036000291452",  # valid check digit, different GTIN!
        ),
        existing,
    )
    assert d_gtin_conflict.classification == "incompatible_variant"
    assert d_gtin_conflict.canonical_variant_id is None
    assert d_gtin_conflict.mapping_status == "quarantined"
    assert any(c["field"] == "gtin" for c in d_gtin_conflict.conflicts)

    # 3. Variant conflict: 16GB laptop vs 8GB existing -> incompatible_variant
    d_ram_conflict = evaluate_candidate_match(
        build_candidate_identity(
            raw_title="Lenovo ThinkPad E14 Laptop 16GB",
            brand_name="Lenovo",
            category_slug="laptops-workstations",
            raw_model_number="THINKPAD-E14",
            differentiators={"ram_gb": "16GB", "storage_gb": "512GB"},
        ),
        existing,
    )
    assert d_ram_conflict.classification == "incompatible_variant"
    assert d_ram_conflict.canonical_variant_id is None
    assert any(c["field"] == "ram_gb" for c in d_ram_conflict.conflicts)

    # 4. Probable match (brand + similar title, NO hard ID) -> never auto-merged!
    d_probable = evaluate_candidate_match(
        build_candidate_identity(
            raw_title="ESP32-DevKitC Development Board",
            brand_name="Espressif",
            category_slug="microcontrollers-dev-boards",
        ),
        existing,
    )
    assert d_probable.classification == "probable_match"
    assert d_probable.canonical_variant_id is None
    assert d_probable.candidate_variant_id == esp_4mb.variant_id

    # 5. Missing identifiers & generic title -> insufficient_evidence
    d_missing = evaluate_candidate_match(
        build_candidate_identity(raw_title="Random IoT Sensor Kit"),
        existing,
    )
    assert d_missing.classification == "insufficient_evidence"
    assert d_missing.canonical_variant_id is None

    # 6. Invalid ISBN check digit recorded as warning, never auto-merged
    cand_bad_isbn = build_candidate_identity(
        raw_title="Introduction to Algorithms",
        brand_name="Pearson",
        raw_isbn="978-0-262-03384-9",
    )
    assert cand_bad_isbn.isbn13 is None
    assert "invalid_isbn_check_digit" in cand_bad_isbn.warnings


# ---------------------------------------------------------------------------
# DB constraint, seed idempotency, quarantine workflow & RBAC integration tests
# ---------------------------------------------------------------------------
async def test_phase4a_new_table_check_constraints() -> None:
    async with async_session_factory() as session:
        try:
            with pytest.raises(IntegrityError):
                session.add(
                    ProviderConfig(
                        provider_key=f"bad-{uuid.uuid4().hex[:6]}",
                        display_name="Bad Tier",
                        provider_tier="unauthorized_paid",
                        source_type="official_api",
                    )
                )
                await session.flush()
        finally:
            await session.rollback()


async def test_demo_catalogue_seed_is_idempotent_and_zero_fabricated_prices() -> None:
    async with async_session_factory() as session:
        first = await seed_phase4a_catalogue(session)
        count_prod_1 = int(
            (
                await session.execute(select(func.count(Product.id)).where(Product.is_demo_seed.is_(True)))
            ).scalar_one()
        )
        count_var_1 = int(
            (
                await session.execute(
                    select(func.count(ProductVariant.id)).where(ProductVariant.is_demo_seed.is_(True))
                )
            ).scalar_one()
        )
        second = await seed_phase4a_catalogue(session)
        count_prod_2 = int(
            (
                await session.execute(select(func.count(Product.id)).where(Product.is_demo_seed.is_(True)))
            ).scalar_one()
        )
        count_var_2 = int(
            (
                await session.execute(
                    select(func.count(ProductVariant.id)).where(ProductVariant.is_demo_seed.is_(True))
                )
            ).scalar_one()
        )
        assert 150 <= count_prod_1 <= 200
        assert count_prod_1 == count_prod_2
        assert count_var_1 == count_var_2
        assert second["products_added"] == 0
        assert second["variants_added"] == 0
        assert second["providers_added"] == 0
        assert first["total_demo_products_defined"] == count_prod_1

        # Zero fabricated offers or price history
        demo_offers = int((await session.execute(select(func.count(Offer.id)))).scalar_one())
        demo_hist = int((await session.execute(select(func.count(PriceHistory.id)))).scalar_one())
        assert demo_offers == 0
        assert demo_hist == 0

        # Every seeded provider config is disabled by default with zero secret columns
        enabled_provs = int(
            (
                await session.execute(
                    select(func.count(ProviderConfig.id)).where(ProviderConfig.is_enabled.is_(True))
                )
            ).scalar_one()
        )
        assert enabled_provs == 0


async def test_quarantine_workflow_idempotency_and_admin_rbac(client: AsyncClient) -> None:
    async with async_session_factory() as session:
        await seed_phase4a_catalogue(session)
        cat = (
            await session.execute(
                select(ProductCategory).where(ProductCategory.slug == "microcontrollers-dev-boards")
            )
        ).scalar_one()
        brand = (await session.execute(select(Brand).where(Brand.name == "Espressif"))).scalar_one()
        tag = uuid.uuid4().hex[:8]
        test_mpn = f"TEST-MPN-{tag.upper()}"
        test_prod = Product(
            category_id=cat.id,
            brand_id=brand.id,
            slug=f"test-esp-prod-{tag}",
            title=f"Espressif Test Dev Board {tag}",
            description="Fixture for Phase 4A identity & quarantine tests.",
            is_active=True,
            is_demo_seed=True,
        )
        session.add(test_prod)
        await session.flush()
        test_var = ProductVariant(
            product_id=test_prod.id,
            sku_fingerprint=compute_sku_fingerprint(
                category_family="microcontrollers-dev-boards",
                brand_name="Espressif",
                primary_id=test_mpn,
                differentiators={"flash_mb": "4MB"},
                region_code="IN",
            ),
            variant_label="4MB Flash",
            differentiators={"flash_mb": "4mb"},
            mpn_or_isbn=test_mpn,
            model_number=None,
            region_code="IN",
            is_demo_seed=True,
        )
        session.add(test_var)
        await session.commit()
        test_prod_id = test_prod.id
        test_var_id = test_var.id

    stu_email, stu_tok = await _mk_user(client, "p4astu", "student")
    ca_email, ca_tok = await _mk_user(client, "p4aca", "college_admin")
    pa_email, pa_tok = await _mk_user(client, "p4apa", "platform_admin")

    created_mapping_ids: list[uuid.UUID] = []
    seller_name = f"TestSeller-{tag}"

    try:
        # 1. RBAC: unauthenticated -> 401; student & college_admin -> 403
        assert (await client.get("/api/v1/admin/data-quality/quarantine")).status_code == 401
        for tok in (stu_tok, ca_tok):
            hdr = {"Authorization": f"Bearer {tok}"}
            assert (await client.get("/api/v1/admin/data-quality/quarantine", headers=hdr)).status_code == 403
            assert (await client.get("/api/v1/admin/data-quality/conflicts", headers=hdr)).status_code == 403
            r_post = await client.post(
                "/api/v1/admin/data-quality/identity/resolve-candidate",
                headers=hdr,
                json={
                    "provider_key": "digikey_v4",
                    "seller_name": seller_name,
                    "external_item_id": f"unauth-{tag}",
                    "raw_title": "Should be denied",
                },
            )
            assert r_post.status_code == 403

        admin_hdr = {"Authorization": f"Bearer {pa_tok}"}

        # 2. Exact match ingestion + idempotent replay
        exact_payload = {
            "provider_key": "digikey_v4",
            "seller_name": seller_name,
            "external_item_id": f"EXT-EXACT-{tag}",
            "raw_title": f"Espressif Test Dev Board {tag}",
            "brand_name": "Espressif",
            "category_slug": "microcontrollers-dev-boards",
            "mpn": test_mpn,
            "differentiators": {"flash_mb": "4MB"},
        }
        r1 = await client.post(
            "/api/v1/admin/data-quality/identity/resolve-candidate",
            headers=admin_hdr,
            json=exact_payload,
        )
        assert r1.status_code == 201
        d1 = r1.json()["data"]
        assert d1["classification"] == "exact_match"
        assert d1["idempotent_replay"] is False
        assert d1["mapping"]["canonical_variant_id"] == str(test_var_id)
        created_mapping_ids.append(uuid.UUID(d1["mapping"]["id"]))

        r1_replay = await client.post(
            "/api/v1/admin/data-quality/identity/resolve-candidate",
            headers=admin_hdr,
            json=exact_payload,
        )
        assert r1_replay.status_code == 201
        assert r1_replay.json()["data"]["idempotent_replay"] is True
        assert r1_replay.json()["data"]["mapping"]["id"] == d1["mapping"]["id"]

        # 3. Conflicting variant (16MB vs 4MB) -> quarantined + identity_conflict logged
        r_conflict = await client.post(
            "/api/v1/admin/data-quality/identity/resolve-candidate",
            headers=admin_hdr,
            json={
                "provider_key": "mouser_in",
                "seller_name": seller_name,
                "external_item_id": f"EXT-CONF-{tag}",
                "raw_title": f"Espressif Test Dev Board {tag} 16MB",
                "brand_name": "Espressif",
                "category_slug": "microcontrollers-dev-boards",
                "mpn": test_mpn,
                "differentiators": {"flash_mb": "16MB"},
            },
        )
        assert r_conflict.status_code == 201
        dc = r_conflict.json()["data"]
        assert dc["classification"] == "incompatible_variant"
        assert dc["mapping"]["match_status"] == "quarantined"
        assert dc["mapping"]["canonical_variant_id"] is None
        assert dc["conflict_logged"] is True
        created_mapping_ids.append(uuid.UUID(dc["mapping"]["id"]))

        # Verify conflict log visible via admin API
        r_confs = await client.get(
            "/api/v1/admin/data-quality/conflicts?conflict_type=identity_conflict",
            headers=admin_hdr,
        )
        assert r_confs.status_code == 200
        assert any(c["id"] == dc["conflict_log_id"] for c in r_confs.json()["data"])

        # 4. Probable match (name-only similarity) -> quarantined, NOT auto-merged
        r_prob = await client.post(
            "/api/v1/admin/data-quality/identity/resolve-candidate",
            headers=admin_hdr,
            json={
                "provider_key": "mouser_in",
                "seller_name": seller_name,
                "external_item_id": f"EXT-PROB-{tag}",
                "raw_title": f"Espressif Test Dev Board {tag}",
                "brand_name": "Espressif",
                "category_slug": "microcontrollers-dev-boards",
            },
        )
        assert r_prob.status_code == 201
        dp = r_prob.json()["data"]
        assert dp["classification"] == "probable_match"
        assert dp["mapping"]["match_status"] == "probable_match"
        assert dp["mapping"]["canonical_variant_id"] is None
        created_mapping_ids.append(uuid.UUID(dp["mapping"]["id"]))

        # 5. Admin resolves probable match -> approve_merge, second resolve -> 409 Conflict
        r_res = await client.post(
            f"/api/v1/admin/data-quality/quarantine/{dp['mapping']['id']}/resolve",
            headers=admin_hdr,
            json={
                "action": "approve_merge",
                "target_variant_id": str(test_var_id),
                "review_notes": "Confirmed identical board.",
            },
        )
        assert r_res.status_code == 200
        assert r_res.json()["data"]["match_status"] == "exact_match"
        assert r_res.json()["data"]["canonical_variant_id"] == str(test_var_id)
        assert r_res.json()["data"]["reviewed_by_id"] is not None

        r_res_dup = await client.post(
            f"/api/v1/admin/data-quality/quarantine/{dp['mapping']['id']}/resolve",
            headers=admin_hdr,
            json={"action": "reject"},
        )
        assert r_res_dup.status_code == 409

        # 6. Admin rejects conflicting mapping -> stays rejected
        r_rej = await client.post(
            f"/api/v1/admin/data-quality/quarantine/{dc['mapping']['id']}/resolve",
            headers=admin_hdr,
            json={"action": "reject", "review_notes": "Conflicting flash size."},
        )
        assert r_rej.status_code == 200
        assert r_rej.json()["data"]["match_status"] == "rejected"

        # 7. Public product detail exposes no internal quarantine fields
        pub_resp = await client.get(f"/api/v1/products/{test_prod_id}")
        assert pub_resp.status_code == 200
        pub_text = pub_resp.text
        assert f"EXT-CONF-{tag}" not in pub_text
        assert f"EXT-PROB-{tag}" not in pub_text
        assert pub_resp.json()["data"]["is_demo_seed"] is True
    finally:
        async with async_session_factory() as session:
            await session.execute(
                delete(AuditLog).where(AuditLog.resource_id.in_([str(m) for m in created_mapping_ids]))
            )
            await session.execute(delete(OfferConflictLog).where(OfferConflictLog.variant_id == test_var_id))
            await session.execute(
                delete(SellerProductMapping).where(SellerProductMapping.id.in_(created_mapping_ids))
            )
            await session.execute(delete(Seller).where(Seller.name == seller_name))
            await session.execute(delete(ProductVariant).where(ProductVariant.id == test_var_id))
            await session.execute(delete(Product).where(Product.id == test_prod_id))
            await session.execute(delete(User).where(User.email.in_([stu_email, ca_email, pa_email])))
            await session.commit()
