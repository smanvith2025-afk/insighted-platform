"""Phase 4 Checkpoint 4A tests: identity, fingerprinting, quarantine, RBAC, seed, and F-01..F-06 regressions."""

from __future__ import annotations

import asyncio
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
from app.modules.discovery.seed import VERIFIED_VARIANT_MODEL_NUMBERS, seed_phase4a_catalogue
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
    assert validate_and_normalize_isbn13("978-0-262-03384-8") == "9780262033848"
    assert validate_and_normalize_isbn13("0-262-03384-4") == "9780262033848"
    assert validate_and_normalize_isbn13("0-8044-2957-x") == "9780804429573"
    assert validate_and_normalize_isbn13("978-0-262-03384-9") is None
    assert validate_and_normalize_isbn13("0-262-03384-5") is None
    assert validate_and_normalize_gtin("4006381333931") == "4006381333931"
    assert validate_and_normalize_gtin("4006381333932") is None
    assert validate_and_normalize_gtin("036000291452") == "036000291452"
    assert validate_and_normalize_gtin("036000291459") is None


def test_deterministic_fingerprint_rejects_missing_primary_id_f05() -> None:
    with pytest.raises(ValueError, match="primary_id is required"):
        compute_sku_fingerprint(category_family="sensors-modules", brand_name="Generic", primary_id=None)
    with pytest.raises(ValueError, match="primary_id is required"):
        compute_sku_fingerprint(category_family="sensors-modules", brand_name="Generic", primary_id="   ")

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
    assert fp_a == fp_b and len(fp_a) == 64
    assert fp_a != fp_16gb
    assert fp_a != fp_1tb


def test_sanitize_text_strips_html_and_controls() -> None:
    dirty = "Arduino <script>alert(1)</script>Uno\x00   R3\n<b>Kit</b>"
    cleaned = sanitize_text(dirty)
    assert "<script>" not in cleaned
    assert "<b>" not in cleaned
    assert "\x00" not in cleaned
    assert "Arduino" in cleaned and "Uno R3" in cleaned


def test_identity_matching_matrix_and_f01_f05_regressions() -> None:
    laptop_prod_id = str(new_uuid7())
    esp_prod_id = str(new_uuid7())

    esp_4mb = ExistingVariantSnapshot(
        variant_id=str(new_uuid7()),
        product_id=esp_prod_id,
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
        product_id=laptop_prod_id,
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
    laptop_16gb = ExistingVariantSnapshot(
        variant_id=str(new_uuid7()),
        product_id=laptop_prod_id,
        product_title="Lenovo ThinkPad E14 Laptop",
        category_slug="laptops-workstations",
        brand_name="Lenovo",
        sku_fingerprint=compute_sku_fingerprint(
            category_family="laptops-workstations",
            brand_name="Lenovo",
            primary_id="THINKPAD-E14",
            differentiators={"ram_gb": "16GB", "storage_gb": "512GB"},
            region_code="IN",
        ),
        mpn_or_isbn=None,
        gtin=None,
        model_number="THINKPAD-E14",
        region_code="IN",
        differentiators={"ram_gb": "16gb", "storage_gb": "512gb"},
    )
    existing = [esp_4mb, laptop_8gb, laptop_16gb]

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

    # 2. F-01: Sibling conflict MUST NOT block unique exact match against 16GB sibling!
    d_sib_ok = evaluate_candidate_match(
        build_candidate_identity(
            raw_title="Lenovo ThinkPad E14 Laptop 16GB",
            brand_name="Lenovo",
            category_slug="laptops-workstations",
            raw_model_number="THINKPAD-E14",
            differentiators={"ram_gb": "16GB", "storage_gb": "512GB"},
        ),
        existing,
    )
    assert d_sib_ok.classification == "exact_match"
    assert d_sib_ok.canonical_variant_id == laptop_16gb.variant_id
    assert laptop_8gb.variant_id in d_sib_ok.signals["ignored_sibling_conflict_ids"]

    # 3. F-01: Missing differentiators against single variant WITH differentiators MUST quarantine!
    d_missing_diff = evaluate_candidate_match(
        build_candidate_identity(
            raw_title="Lenovo ThinkPad E14",
            brand_name="Lenovo",
            category_slug="laptops-workstations",
            raw_model_number="THINKPAD-E14",
            differentiators={},
        ),
        [laptop_8gb],
    )
    assert d_missing_diff.canonical_variant_id is None
    assert d_missing_diff.mapping_status == "quarantined"
    assert d_missing_diff.signals["reason"] == "incomplete_variant_differentiators"

    # 4. F-01: One-sided hard differentiator (extra gpu key) MUST quarantine!
    d_one_sided = evaluate_candidate_match(
        build_candidate_identity(
            raw_title="Lenovo ThinkPad E14 RTX",
            brand_name="Lenovo",
            category_slug="laptops-workstations",
            raw_model_number="THINKPAD-E14",
            differentiators={"ram_gb": "8GB", "storage_gb": "512GB", "gpu": "rtx4060"},
        ),
        [laptop_8gb],
    )
    assert d_one_sided.canonical_variant_id is None
    assert d_one_sided.mapping_status == "quarantined"
    assert any(g["field"] == "gpu" for g in d_one_sided.signals["missing_or_onesided_differentiators"])

    # 5. F-01: Conflicting RAM (32GB vs 8GB/16GB siblings) -> incompatible_variant & quarantined
    d_ram_conflict = evaluate_candidate_match(
        build_candidate_identity(
            raw_title="Lenovo ThinkPad E14 Laptop 32GB",
            brand_name="Lenovo",
            category_slug="laptops-workstations",
            raw_model_number="THINKPAD-E14",
            differentiators={"ram_gb": "32GB", "storage_gb": "512GB"},
        ),
        existing,
    )
    assert d_ram_conflict.classification == "incompatible_variant"
    assert d_ram_conflict.canonical_variant_id is None

    # 6. F-05: GTIN-only match with mismatched region MUST quarantine!
    d_gtin_region = evaluate_candidate_match(
        build_candidate_identity(
            raw_title="ESP32-DevKitC US",
            brand_name="Espressif",
            category_slug="microcontrollers-dev-boards",
            raw_gtin="4006381333931",
            region_code="US",
            differentiators={"flash_mb": "4MB"},
        ),
        existing,
    )
    assert d_gtin_region.classification == "incompatible_variant"
    assert d_gtin_region.canonical_variant_id is None
    assert any(c["field"] == "region_code" for c in d_gtin_region.conflicts)

    # 7. F-05: Cross-category MPN match MUST quarantine!
    d_diff_cat = evaluate_candidate_match(
        build_candidate_identity(
            raw_title="Espressif ESP32-DevKitC",
            brand_name="Espressif",
            category_slug="sensors-modules",
            raw_mpn="ESP32-WROOM-32E-N4",
            differentiators={"flash_mb": "4MB"},
        ),
        existing,
    )
    assert d_diff_cat.classification == "incompatible_variant"
    assert d_diff_cat.canonical_variant_id is None
    assert any(c["field"] == "category_slug" for c in d_diff_cat.conflicts)

    # 8. Conflicting GTIN on same MPN -> incompatible_variant & quarantined
    d_gtin_conflict = evaluate_candidate_match(
        build_candidate_identity(
            raw_title="Espressif ESP32-DevKitC",
            brand_name="Espressif",
            category_slug="microcontrollers-dev-boards",
            raw_mpn="ESP32-WROOM-32E-N4",
            raw_gtin="036000291452",
            differentiators={"flash_mb": "4MB"},
        ),
        existing,
    )
    assert d_gtin_conflict.classification == "incompatible_variant"
    assert any(c["field"] == "gtin" for c in d_gtin_conflict.conflicts)

    # 9. Multiple exact matches on distinct products -> quarantined (ambiguous)
    dup_esp = ExistingVariantSnapshot(
        variant_id=str(new_uuid7()),
        product_id=str(new_uuid7()),
        product_title="ESP32-DevKitC Duplicate",
        category_slug="microcontrollers-dev-boards",
        brand_name="Espressif",
        sku_fingerprint=esp_4mb.sku_fingerprint + "-dup",
        mpn_or_isbn="ESP32-WROOM-32E-N4",
        gtin="4006381333931",
        model_number="ESP32-WROOM-32E",
        region_code="IN",
        differentiators={"flash_mb": "4mb"},
    )
    d_multi = evaluate_candidate_match(
        build_candidate_identity(
            raw_title="Espressif ESP32-DevKitC",
            brand_name="Espressif",
            category_slug="microcontrollers-dev-boards",
            raw_mpn="ESP32-WROOM-32E-N4",
            differentiators={"flash_mb": "4MB"},
        ),
        [esp_4mb, dup_esp],
    )
    assert d_multi.mapping_status == "quarantined"
    assert d_multi.canonical_variant_id is None
    assert d_multi.signals["reason"] == "ambiguous_multiple_hard_matches"

    # 10. Probable match (name-only) & missing identifiers -> never auto-merged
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

    d_missing = evaluate_candidate_match(build_candidate_identity(raw_title="Random IoT Sensor Kit"), existing)
    assert d_missing.classification == "insufficient_evidence"
    assert d_missing.canonical_variant_id is None


# ---------------------------------------------------------------------------
# DB constraint, demo provenance (F-04), quarantine (F-02/F-03/F-06) & RBAC tests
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


async def test_demo_catalogue_seed_provenance_and_idempotency_f04() -> None:
    async with async_session_factory() as session:
        await seed_phase4a_catalogue(session)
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
        assert count_prod_1 == 168
        assert count_var_1 == 178
        assert second["products_added"] == 0
        assert second["variants_added"] == 0
        assert second["variants_updated"] == 0
        assert second["providers_added"] == 0

        # F-04: Mitutoyo 150mm has 500-196-30; 200mm MUST be NULL!
        cal_rows = (
            await session.execute(
                select(ProductVariant.variant_label, ProductVariant.model_number)
                .join(Product, ProductVariant.product_id == Product.id)
                .where(Product.title == "Mitutoyo Digital Vernier Caliper")
            )
        ).all()
        cal_map = {label: mn for label, mn in cal_rows}
        assert cal_map["150mm"] == "500-196-30"
        assert cal_map["200mm"] is None

        # F-04: Exactly the 20 allowlisted verified model numbers are non-null (16 non-exact cleared to NULL!)
        non_null_models = (
            await session.execute(
                select(Product.title, ProductVariant.variant_label, ProductVariant.model_number)
                .join(Product, ProductVariant.product_id == Product.id)
                .where(ProductVariant.is_demo_seed.is_(True), ProductVariant.model_number.is_not(None))
            )
        ).all()
        assert len(non_null_models) == len(VERIFIED_VARIANT_MODEL_NUMBERS) == 20
        for title, vlabel, mnum in non_null_models:
            assert VERIFIED_VARIANT_MODEL_NUMBERS.get((title, vlabel)) == mnum

        cleared_non_exact_models = {
            "ESP32-S3-DEVKITC-1",
            "ESP32-C3-DEVKITM-1",
            "FX-888D",
            "FX-600",
            "WE1010",
            "LM35",
            "LM358",
            "LM7805",
            "NE555",
            "L293D",
            "BME280",
            "BMP280",
            "MPU-6050",
            "L298N",
            "DRV8825",
            "HP-300S+",
        }
        assert not ({mnum for _, _, mnum in non_null_models} & cleared_non_exact_models)

        # Zero fabricated offers, prices, history, specs, or enabled providers
        assert int((await session.execute(select(func.count(Offer.id)))).scalar_one()) == 0
        assert int((await session.execute(select(func.count(PriceHistory.id)))).scalar_one()) == 0
        assert (
            int(
                (
                    await session.execute(
                        select(func.count(ProviderConfig.id)).where(ProviderConfig.is_enabled.is_(True))
                    )
                ).scalar_one()
            )
            == 0
        )


async def test_quarantine_safeguards_concurrency_replay_and_rbac(client: AsyncClient) -> None:
    tag = uuid.uuid4().hex[:8]
    test_mpn = f"TEST-MPN-{tag.upper()}"
    seller_name = f"TestSeller-{tag}"
    created_mapping_ids: list[uuid.UUID] = []
    created_variant_ids: list[uuid.UUID] = []
    extra_filler_prod_ids: list[uuid.UUID] = []

    async with async_session_factory() as session:
        await seed_phase4a_catalogue(session)
        cat = (
            await session.execute(
                select(ProductCategory).where(ProductCategory.slug == "microcontrollers-dev-boards")
            )
        ).scalar_one()
        brand = (await session.execute(select(Brand).where(Brand.name == "Espressif"))).scalar_one()
        test_prod = Product(
            category_id=cat.id,
            brand_id=brand.id,
            slug=f"test-esp-prod-{tag}",
            title=f"Espressif Test Dev Board {tag}",
            description="Fixture for Phase 4A remediation tests.",
            is_active=True,
            is_demo_seed=False,
        )
        inactive_prod = Product(
            category_id=cat.id,
            brand_id=brand.id,
            slug=f"inactive-esp-prod-{tag}",
            title=f"Inactive Board {tag}",
            is_active=False,
            is_demo_seed=False,
        )
        session.add_all([test_prod, inactive_prod])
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
            is_demo_seed=False,
        )
        inactive_var = ProductVariant(
            product_id=inactive_prod.id,
            sku_fingerprint=compute_sku_fingerprint(
                category_family="microcontrollers-dev-boards",
                brand_name="Espressif",
                primary_id=f"INACT-{tag}",
                differentiators={"flash_mb": "4MB"},
                region_code="IN",
            ),
            variant_label="Inactive 4MB",
            differentiators={"flash_mb": "4mb"},
            mpn_or_isbn=f"INACT-{tag}",
            region_code="IN",
            is_demo_seed=False,
        )
        session.add_all([test_var, inactive_var])
        await session.flush()
        created_variant_ids.extend([test_var.id, inactive_var.id])
        test_prod_id, test_var_id, inactive_var_id = test_prod.id, test_var.id, inactive_var.id
        await session.commit()

    stu_email, stu_tok = await _mk_user(client, "p4astu", "student")
    ca_email, ca_tok = await _mk_user(client, "p4aca", "college_admin")
    pa_email, pa_tok = await _mk_user(client, "p4apa", "platform_admin")

    try:
        # RBAC: unauth -> 401; student & college_admin -> 403
        assert (await client.get("/api/v1/admin/data-quality/quarantine")).status_code == 401
        for tok in (stu_tok, ca_tok):
            hdr = {"Authorization": f"Bearer {tok}"}
            assert (await client.get("/api/v1/admin/data-quality/quarantine", headers=hdr)).status_code == 403
            assert (await client.get("/api/v1/admin/data-quality/conflicts", headers=hdr)).status_code == 403

        admin_hdr = {"Authorization": f"Bearer {pa_tok}"}

        # F-06: extra unknown field rejected with 422
        bad_extra = await client.post(
            "/api/v1/admin/data-quality/identity/resolve-candidate",
            headers=admin_hdr,
            json={
                "provider_key": "digikey_v4",
                "seller_name": seller_name,
                "external_item_id": f"extra-{tag}",
                "raw_title": "Should fail extra",
                "unexpected_admin_field": True,
            },
        )
        assert bad_extra.status_code == 422

        # Exact match + replay with changed conflicting payload (F-06)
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
            "/api/v1/admin/data-quality/identity/resolve-candidate", headers=admin_hdr, json=exact_payload
        )
        assert r1.status_code == 201
        d1 = r1.json()["data"]
        orig_hash = d1["mapping"]["raw_payload_hash"]
        created_mapping_ids.append(uuid.UUID(d1["mapping"]["id"]))

        drifted = {**exact_payload, "differentiators": {"flash_mb": "16MB"}}
        r_drift = await client.post(
            "/api/v1/admin/data-quality/identity/resolve-candidate", headers=admin_hdr, json=drifted
        )
        assert r_drift.status_code == 201
        dd = r_drift.json()["data"]
        assert dd["idempotent_replay"] is True
        assert dd["conflict_logged"] is True
        # Original raw_payload_hash MUST be preserved (never overwritten)!
        assert dd["mapping"]["raw_payload_hash"] == orig_hash
        async with async_session_factory() as session:
            replay_audits = (
                (
                    await session.execute(
                        select(AuditLog).where(
                            AuditLog.resource_id == d1["mapping"]["id"],
                            AuditLog.action == "identity.replay_payload_changed",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(replay_audits) >= 1

        # Conflicting variant -> quarantined + F-02 approve_merge blocked without override
        r_conf = await client.post(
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
                "gtin": "036000291452",
                "differentiators": {"flash_mb": "16MB"},
            },
        )
        assert r_conf.status_code == 201
        dc = r_conf.json()["data"]
        created_mapping_ids.append(uuid.UUID(dc["mapping"]["id"]))

        # F-06: extra field on resolve schema -> 422
        assert (
            await client.post(
                f"/api/v1/admin/data-quality/quarantine/{dc['mapping']['id']}/resolve",
                headers=admin_hdr,
                json={"action": "reject", "extra_field": "nope"},
            )
        ).status_code == 422

        # F-02: merge into inactive product -> 400
        assert (
            await client.post(
                f"/api/v1/admin/data-quality/quarantine/{dc['mapping']['id']}/resolve",
                headers=admin_hdr,
                json={"action": "approve_merge", "target_variant_id": str(inactive_var_id)},
            )
        ).status_code == 400

        # F-02: incompatible approve_merge without force_override -> 409
        assert (
            await client.post(
                f"/api/v1/admin/data-quality/quarantine/{dc['mapping']['id']}/resolve",
                headers=admin_hdr,
                json={"action": "approve_merge", "target_variant_id": str(test_var_id)},
            )
        ).status_code == 409

        # F-02: force_override without rationale -> 400
        assert (
            await client.post(
                f"/api/v1/admin/data-quality/quarantine/{dc['mapping']['id']}/resolve",
                headers=admin_hdr,
                json={
                    "action": "approve_merge",
                    "target_variant_id": str(test_var_id),
                    "force_override": True,
                    "review_notes": "short",
                },
            )
        ).status_code == 400

        # F-03: create_new_variant uses canonical (category.slug, brand.name) fingerprint!
        r_new = await client.post(
            f"/api/v1/admin/data-quality/quarantine/{dc['mapping']['id']}/resolve",
            headers=admin_hdr,
            json={
                "action": "create_new_variant",
                "new_product_id": str(test_prod_id),
                "new_variant_label": "16MB Flash",
                "review_notes": "Distinct 16MB variant.",
            },
        )
        assert r_new.status_code == 200
        new_var_id = uuid.UUID(r_new.json()["data"]["canonical_variant_id"])
        created_variant_ids.append(new_var_id)
        expected_16mb_fp = compute_sku_fingerprint(
            category_family="microcontrollers-dev-boards",
            brand_name="Espressif",
            primary_id=test_mpn,
            differentiators={"flash_mb": "16MB"},
            region_code="IN",
        )
        async with async_session_factory() as session:
            created_v = (
                await session.execute(select(ProductVariant).where(ProductVariant.id == new_var_id))
            ).scalar_one()
            assert created_v.sku_fingerprint == expected_16mb_fp

        # F-03: duplicate create_new_variant with identical canonical fingerprint -> HTTP 409
        r_dup_fp = await client.post(
            "/api/v1/admin/data-quality/identity/resolve-candidate",
            headers=admin_hdr,
            json={
                "provider_key": "element14_in",
                "seller_name": seller_name,
                "external_item_id": f"EXT-DUP-FP-{tag}",
                "raw_title": f"Espressif Test Dev Board {tag} 16MB",
                "brand_name": "Espressif",
                "category_slug": "microcontrollers-dev-boards",
                "mpn": test_mpn,
                "gtin": "4006381333931",
                "differentiators": {"flash_mb": "16MB"},
            },
        )
        assert r_dup_fp.status_code == 201
        dup_fp_data = r_dup_fp.json()["data"]
        dup_fp_mid = dup_fp_data["mapping"]["id"]
        created_mapping_ids.append(uuid.UUID(dup_fp_mid))
        assert dup_fp_data["mapping"]["match_status"] == "quarantined"

        r_dup_resolve = await client.post(
            f"/api/v1/admin/data-quality/quarantine/{dup_fp_mid}/resolve",
            headers=admin_hdr,
            json={
                "action": "create_new_variant",
                "new_product_id": str(test_prod_id),
                "new_variant_label": "16MB Flash Duplicate",
                "review_notes": "Attempt duplicate canonical fingerprint insert.",
            },
        )
        assert r_dup_resolve.status_code == 409
        async with async_session_factory() as session:
            fp_rows = (
                (
                    await session.execute(
                        select(ProductVariant).where(ProductVariant.sku_fingerprint == expected_16mb_fp)
                    )
                )
                .scalars()
                .all()
            )
            assert len(fp_rows) == 1
            assert fp_rows[0].id == new_var_id
            assert fp_rows[0].variant_label == "16MB Flash"
            prod_variants = (
                (await session.execute(select(ProductVariant).where(ProductVariant.product_id == test_prod_id)))
                .scalars()
                .all()
            )
            assert len(prod_variants) == 2
            test_prods = (
                (await session.execute(select(Product).where(Product.title == f"Espressif Test Dev Board {tag}")))
                .scalars()
                .all()
            )
            assert len(test_prods) == 1

        # F-03: Concurrent resolution race -> EXACTLY one 200 and one 409!
        r_conf2 = await client.post(
            "/api/v1/admin/data-quality/identity/resolve-candidate",
            headers=admin_hdr,
            json={
                "provider_key": "element14_in",
                "seller_name": seller_name,
                "external_item_id": f"EXT-DUP-{tag}",
                "raw_title": f"Espressif Test Dev Board {tag} 16MB copy",
                "brand_name": "Espressif",
                "category_slug": "microcontrollers-dev-boards",
                "mpn": f"DIFF-MPN-{tag.upper()}",
                "differentiators": {"flash_mb": "16MB"},
            },
        )
        assert r_conf2.status_code == 201
        created_mapping_ids.append(uuid.UUID(r_conf2.json()["data"]["mapping"]["id"]))

        mid_race = r_conf2.json()["data"]["mapping"]["id"]
        race_a, race_b = await asyncio.gather(
            client.post(
                f"/api/v1/admin/data-quality/quarantine/{mid_race}/resolve",
                headers=admin_hdr,
                json={"action": "reject", "review_notes": "race-a"},
            ),
            client.post(
                f"/api/v1/admin/data-quality/quarantine/{mid_race}/resolve",
                headers=admin_hdr,
                json={"action": "reject", "review_notes": "race-b"},
            ),
        )
        statuses = sorted([race_a.status_code, race_b.status_code])
        assert statuses == [200, 409]

        # F-02: Explicit force_override resolves conflict log & writes audit log
        r_ovr_cand = await client.post(
            "/api/v1/admin/data-quality/identity/resolve-candidate",
            headers=admin_hdr,
            json={
                "provider_key": "mouser_in",
                "seller_name": seller_name,
                "external_item_id": f"EXT-OVR-{tag}",
                "raw_title": f"Espressif Test Dev Board {tag} 32MB",
                "brand_name": "Espressif",
                "category_slug": "microcontrollers-dev-boards",
                "mpn": test_mpn,
                "differentiators": {"flash_mb": "32MB"},
            },
        )
        ovr_data = r_ovr_cand.json()["data"]
        ovr_mid = ovr_data["mapping"]["id"]
        created_mapping_ids.append(uuid.UUID(ovr_mid))
        r_ovr = await client.post(
            f"/api/v1/admin/data-quality/quarantine/{ovr_mid}/resolve",
            headers=admin_hdr,
            json={
                "action": "approve_merge",
                "target_variant_id": str(test_var_id),
                "force_override": True,
                "review_notes": "Verified supplier typo on flash label.",
            },
        )
        assert r_ovr.status_code == 200
        async with async_session_factory() as session:
            clog = (
                await session.execute(
                    select(OfferConflictLog).where(OfferConflictLog.id == uuid.UUID(ovr_data["conflict_log_id"]))
                )
            ).scalar_one()
            assert clog.resolved_status == "confirmed"
            ovr_audit = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.resource_id == ovr_mid, AuditLog.action == "quarantine.approve_merge"
                    )
                )
            ).scalar_one()
            assert ovr_audit.metadata_json["force_override"] is True

        # F-05: >250 variants in a single category never truncates exact hard-ID match!
        async with async_session_factory() as session:
            cat = (
                await session.execute(
                    select(ProductCategory).where(ProductCategory.slug == "microcontrollers-dev-boards")
                )
            ).scalar_one()
            brand = (await session.execute(select(Brand).where(Brand.name == "Espressif"))).scalar_one()
            fillers = []
            for idx in range(260):
                fp_obj = Product(
                    category_id=cat.id,
                    brand_id=brand.id,
                    slug=f"filler-{tag}-{idx}",
                    title=f"Filler Item {tag} {idx}",
                    is_active=True,
                    is_demo_seed=False,
                )
                session.add(fp_obj)
                fillers.append(fp_obj)
            await session.flush()
            extra_filler_prod_ids = [f.id for f in fillers]
            for idx, fp_obj in enumerate(fillers):
                session.add(
                    ProductVariant(
                        product_id=fp_obj.id,
                        sku_fingerprint=compute_sku_fingerprint(
                            category_family="microcontrollers-dev-boards",
                            brand_name="Espressif",
                            primary_id=f"FIL-{tag}-{idx}",
                        ),
                        variant_label="Standard",
                        is_demo_seed=False,
                    )
                )
            await session.commit()

        from app.modules.discovery.repository import load_existing_variant_snapshots

        async with async_session_factory() as session:
            snaps = await load_existing_variant_snapshots(
                session,
                category_slug="microcontrollers-dev-boards",
                brand_name="Espressif",
                hard_ids=[test_mpn],
                lexical_limit=250,
            )
        assert any(s.variant_id == str(test_var_id) for s in snaps)

    finally:
        async with async_session_factory() as session:
            await session.execute(
                delete(AuditLog).where(AuditLog.resource_id.in_([str(m) for m in created_mapping_ids]))
            )
            await session.execute(
                delete(OfferConflictLog).where(OfferConflictLog.variant_id.in_(created_variant_ids))
            )
            await session.execute(
                delete(SellerProductMapping).where(SellerProductMapping.id.in_(created_mapping_ids))
            )
            await session.execute(delete(Seller).where(Seller.name == seller_name))
            if extra_filler_prod_ids:
                await session.execute(delete(Product).where(Product.id.in_(extra_filler_prod_ids)))
            await session.execute(delete(ProductVariant).where(ProductVariant.id.in_(created_variant_ids)))
            await session.execute(
                delete(Product).where(Product.slug.in_([f"test-esp-prod-{tag}", f"inactive-esp-prod-{tag}"]))
            )
            await session.execute(delete(User).where(User.email.in_([stu_email, ca_email, pa_email])))
            await session.commit()
