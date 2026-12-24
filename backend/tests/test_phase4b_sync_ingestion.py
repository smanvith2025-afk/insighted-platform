"""Phase 4B integration tests: resilience, ingestion, provenance, admin APIs, CSV import & Celery."""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock

import httpx
import pytest
from celery.exceptions import Retry, SoftTimeLimitExceeded
from httpx import AsyncClient
from sqlalchemy import delete, func, select, text

from app.core.config import settings
from app.core.database import async_session_factory
from app.core.redis import get_redis
from app.core.safe_http import ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.discovery.identity import compute_sku_fingerprint
from app.modules.discovery.models import Brand, Product, ProductCategory, ProductVariant, SellerProductMapping
from app.modules.discovery.seed import seed_phase4a_catalogue
from app.modules.pricing.ingestion import ingest_provider_item
from app.modules.pricing.models import (
    Offer,
    OfferConflictLog,
    PriceHistory,
    ProviderConfig,
    ProviderSyncRun,
    Seller,
)
from app.modules.pricing.providers.base import RawProviderItem
from app.modules.pricing.resilience import (
    ProviderCircuitOpenError,
    ProviderQuotaExhaustedError,
    ProviderResilienceGuard,
)
from app.modules.pricing.service import execute_provider_sync_run
from app.modules.pricing.tasks import run_provider_sync, scheduled_provider_sync_dispatch
from app.modules.specifications.models import SourceProvenance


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


async def _public_resolver(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


async def test_redis_resilience_rpm_quota_95pct_and_circuit_breaker() -> None:
    tag = uuid.uuid4().hex[:8]
    pkey = f"test_res_{tag}"
    now_t = 1_766_580_000.0
    clock = [now_t]
    guard = ProviderResilienceGuard(
        redis=get_redis(),
        failure_threshold=5,
        cooldown_seconds=60,
        clock_fn=lambda: clock[0],
    )
    # 95% daily safety cap on limit=20 -> cap=19; rpm_limit=2
    await guard.consume_rate_and_quota(pkey, rpm_limit=2, daily_quota_limit=20)
    await guard.consume_rate_and_quota(pkey, rpm_limit=2, daily_quota_limit=20)
    with pytest.raises(ProviderRateLimitError):
        await guard.consume_rate_and_quota(pkey, rpm_limit=2, daily_quota_limit=20)

    # Advance 60s -> RPM resets; exhaust up to 19 (95% of 20)
    clock[0] += 65.0
    for _ in range(17):
        await guard.consume_rate_and_quota(pkey, rpm_limit=50, daily_quota_limit=20)
    with pytest.raises(ProviderQuotaExhaustedError):
        await guard.consume_rate_and_quota(pkey, rpm_limit=50, daily_quota_limit=20)

    # Circuit breaker: closed -> open (5 failures) -> half_open (cooldown) -> closed (success)
    for _ in range(4):
        assert await guard.record_transient_failure(pkey) == "closed"
    assert await guard.record_transient_failure(pkey) == "open"
    with pytest.raises(ProviderCircuitOpenError):
        await guard.consume_rate_and_quota(pkey, rpm_limit=50, daily_quota_limit=100)

    clock[0] += 65.0
    assert await guard.check_circuit(pkey) == "half_open"
    assert await guard.record_success(pkey) == "closed"
    assert await guard.trip_circuit_open(pkey, reason="auth_error") == "open"
    assert await guard.reset_circuit(pkey) == "closed"


async def test_ingestion_provenance_quarantine_replay_and_zero_fabricated_offers() -> None:
    tag = uuid.uuid4().hex[:8]
    test_mpn = f"P4B-MPN-{tag.upper()}"
    seller_name = f"P4BSeller-{tag}"
    created_mapping_ids: list[uuid.UUID] = []
    created_prov_ids: list[uuid.UUID] = []
    created_variant_ids: list[uuid.UUID] = []
    created_prod_ids: list[uuid.UUID] = []

    try:
        async with async_session_factory() as session:
            await seed_phase4a_catalogue(session)
            prov_cfg = (
                await session.execute(select(ProviderConfig).where(ProviderConfig.provider_key == "digikey_v4"))
            ).scalar_one()
            cat = (
                await session.execute(
                    select(ProductCategory).where(ProductCategory.slug == "microcontrollers-dev-boards")
                )
            ).scalar_one()
            brand = (await session.execute(select(Brand).where(Brand.name == "Espressif"))).scalar_one()
            prod = Product(
                category_id=cat.id,
                brand_id=brand.id,
                slug=f"p4b-board-{tag}",
                title=f"P4B Test ESP32 {tag}",
                is_active=True,
                is_demo_seed=False,
            )
            session.add(prod)
            await session.flush()
            created_prod_ids.append(prod.id)
            var = ProductVariant(
                product_id=prod.id,
                sku_fingerprint=compute_sku_fingerprint(
                    category_family="microcontrollers-dev-boards",
                    brand_name="Espressif",
                    primary_id=test_mpn,
                    differentiators={"flash_mb": "4MB"},
                    region_code="IN",
                ),
                variant_label="4MB",
                differentiators={"flash_mb": "4mb"},
                mpn_or_isbn=test_mpn,
                region_code="IN",
                is_demo_seed=False,
            )
            session.add(var)
            await session.flush()
            created_variant_ids.append(var.id)

            # 1. Exact match binds + records provenance
            exact_item = RawProviderItem(
                provider_key="digikey_v4",
                external_item_id=f"DK-{tag}-1",
                raw_title=f"P4B Test ESP32 {tag}",
                brand_name="Espressif",
                category_slug="microcontrollers-dev-boards",
                mpn=test_mpn,
                differentiators={"flash_mb": "4MB"},
                seller_name=seller_name,
                seller_type="distributor",
                raw_payload_hash="a" * 64,
                raw_payload_excerpt={"mpn": test_mpn},
                http_status=200,
                provider_request_id="corr-1",
            )
            r_exact = await ingest_provider_item(session, provider=prov_cfg, item=exact_item)
            assert r_exact.match_status == "exact_match"
            assert r_exact.canonical_variant_id == var.id
            assert r_exact.mapping_id is not None and r_exact.provenance_id is not None
            created_mapping_ids.append(r_exact.mapping_id)
            created_prov_ids.append(r_exact.provenance_id)

            # 2. Replay with drifted conflicting hash preserves original hash & logs conflict + audit
            drifted_item = exact_item.model_copy(
                update={"raw_payload_hash": "b" * 64, "differentiators": {"flash_mb": "16MB"}}
            )
            r_replay = await ingest_provider_item(session, provider=prov_cfg, item=drifted_item)
            assert r_replay.idempotent_replay is True and r_replay.conflict_logged is True
            assert r_replay.provenance_id is not None
            created_prov_ids.append(r_replay.provenance_id)
            persisted_map = await session.get(SellerProductMapping, r_exact.mapping_id)
            assert persisted_map is not None and persisted_map.raw_payload_hash == "a" * 64

            # 3. Ambiguous / missing-identifier item MUST quarantine (never auto-merge)
            ambig_item = RawProviderItem(
                provider_key="digikey_v4",
                external_item_id=f"DK-{tag}-AMBIG",
                raw_title=f"P4B Test ESP32 {tag}",
                brand_name="Espressif",
                category_slug="microcontrollers-dev-boards",
                seller_name=seller_name,
                seller_type="distributor",
                raw_payload_hash="c" * 64,
            )
            r_ambig = await ingest_provider_item(session, provider=prov_cfg, item=ambig_item)
            assert r_ambig.canonical_variant_id is None
            assert r_ambig.match_status in {"probable_match", "quarantined", "insufficient_evidence"}
            assert r_ambig.mapping_id is not None and r_ambig.provenance_id is not None
            created_mapping_ids.append(r_ambig.mapping_id)
            created_prov_ids.append(r_ambig.provenance_id)

            # Zero fabricated offers or price history rows created in 4B!
            assert int((await session.execute(select(func.count(Offer.id)))).scalar_one()) == 0
            assert int((await session.execute(select(func.count(PriceHistory.id)))).scalar_one()) == 0
            await session.commit()
    finally:
        async with async_session_factory() as session:
            await session.execute(
                delete(AuditLog).where(AuditLog.resource_id.in_([str(i) for i in created_mapping_ids]))
            )
            await session.execute(
                delete(OfferConflictLog).where(OfferConflictLog.variant_id.in_(created_variant_ids))
            )
            await session.execute(
                delete(SellerProductMapping).where(SellerProductMapping.id.in_(created_mapping_ids))
            )
            await session.execute(delete(SourceProvenance).where(SourceProvenance.id.in_(created_prov_ids)))
            await session.execute(delete(Seller).where(Seller.name == seller_name))
            await session.execute(delete(ProductVariant).where(ProductVariant.id.in_(created_variant_ids)))
            await session.execute(delete(Product).where(Product.id.in_(created_prod_ids)))
            await session.commit()


async def test_admin_providers_rbac_gates_partner_csv_and_sync_lifecycle(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tag = uuid.uuid4().hex[:8]
    seller_name = f"CampusTest-{tag}"
    stu_email, stu_tok = await _mk_user(client, "p4bstu", "student")
    ca_email, ca_tok = await _mk_user(client, "p4bca", "college_admin")
    pa_email, pa_tok = await _mk_user(client, "p4bpa", "platform_admin")

    async with async_session_factory() as session:
        await seed_phase4a_catalogue(session)

    created_run_ids: list[uuid.UUID] = []
    created_mapping_ids: list[uuid.UUID] = []
    created_prov_ids: list[uuid.UUID] = []

    try:
        # RBAC checks
        assert (await client.get("/api/v1/admin/providers")).status_code == 401
        for tok in (stu_tok, ca_tok):
            hdr = {"Authorization": f"Bearer {tok}"}
            assert (await client.get("/api/v1/admin/providers", headers=hdr)).status_code == 403
            assert (await client.get("/api/v1/admin/providers/sync-runs", headers=hdr)).status_code == 403

        admin_hdr = {"Authorization": f"Bearer {pa_tok}"}

        # All providers disabled by default, zero secret leakage
        r_list = await client.get("/api/v1/admin/providers", headers=admin_hdr)
        assert r_list.status_code == 200
        providers = r_list.json()["data"]
        assert len(providers) >= 11
        assert all(p["is_enabled"] is False for p in providers)
        assert "digikey_client_secret" not in str(providers).lower()

        # Enable guards: Tier-2 stub, Tier-3 paid without approval, Tier-1 missing creds -> all 400
        assert (
            await client.patch(
                "/api/v1/admin/providers/amazon_creators", headers=admin_hdr, json={"is_enabled": True}
            )
        ).status_code == 400
        assert (
            await client.patch(
                "/api/v1/admin/providers/serpapi_shopping", headers=admin_hdr, json={"is_enabled": True}
            )
        ).status_code == 400
        monkeypatch.setattr(settings, "mouser_api_key", "")
        assert (
            await client.patch("/api/v1/admin/providers/mouser_in", headers=admin_hdr, json={"is_enabled": True})
        ).status_code == 400
        assert (
            await client.get("/api/v1/admin/providers/open_library/health", headers=admin_hdr)
        ).status_code == 200

        # Partner CSV dry-run & real import + 413 oversized check
        csv_body = (
            "external_item_id,raw_title,brand_name,isbn,availability\n"
            f"CAMPUS-{tag},CLRS Algorithms Test Book,MIT Press,9780262033848,in_stock\n"
        ).encode()
        r_dry = await client.post(
            "/api/v1/admin/providers/partner-csv/import",
            headers=admin_hdr,
            data={"seller_name": seller_name, "dry_run": "true"},
            files={"file": ("campus.csv", csv_body, "text/csv")},
        )
        assert r_dry.status_code == 200 and r_dry.json()["data"]["dry_run"] is True
        assert r_dry.json()["data"]["sync_run_id"] is None

        r_imp = await client.post(
            "/api/v1/admin/providers/partner-csv/import",
            headers=admin_hdr,
            data={"seller_name": seller_name, "dry_run": "false"},
            files={"file": ("campus.csv", csv_body, "text/csv")},
        )
        assert r_imp.status_code == 200
        imp_data = r_imp.json()["data"]
        assert imp_data["rows_total"] == 1 and imp_data["sync_run_id"] is not None
        created_run_ids.append(uuid.UUID(imp_data["sync_run_id"]))

        r_big = await client.post(
            "/api/v1/admin/providers/partner-csv/import",
            headers=admin_hdr,
            data={"seller_name": seller_name, "dry_run": "true"},
            files={"file": ("big.csv", b"x" * (5 * 1024 * 1024 + 10), "text/csv")},
        )
        assert r_big.status_code == 413

        # Sync lifecycle: disabled rejected (400), enable open_library -> queue (202) -> overlap (409) -> cancel
        assert (
            await client.post(
                "/api/v1/admin/providers/open_library/sync",
                headers=admin_hdr,
                json={"query": "algorithms"},
            )
        ).status_code == 400

        r_en = await client.patch(
            "/api/v1/admin/providers/open_library", headers=admin_hdr, json={"is_enabled": True}
        )
        assert r_en.status_code == 200

        fake_task_result = MagicMock(id=f"celery-{tag}")
        monkeypatch.setattr(
            "app.modules.pricing.tasks.run_provider_sync.apply_async",
            lambda **kwargs: fake_task_result,
        )
        r_sync = await client.post(
            "/api/v1/admin/providers/open_library/sync",
            headers=admin_hdr,
            json={"query": "algorithms", "max_pages": 1, "page_size": 5},
        )
        assert r_sync.status_code == 202
        sync_id = uuid.UUID(r_sync.json()["data"]["sync_run_id"])
        created_run_ids.append(sync_id)

        r_overlap = await client.post(
            "/api/v1/admin/providers/open_library/sync",
            headers=admin_hdr,
            json={"query": "algorithms"},
        )
        assert r_overlap.status_code == 409

        r_cancel = await client.post(
            f"/api/v1/admin/providers/sync-runs/{sync_id}/cancel",
            headers=admin_hdr,
        )
        assert r_cancel.status_code == 200

        # Execute sync run cleanly with mocked HTTP (cancelled cooperatively -> partial!)
        async with async_session_factory() as session:
            ol_run = await execute_provider_sync_run(
                session,
                sync_run_id=sync_id,
                provider_key="open_library",
                query="algorithms",
                resolver=_public_resolver,
                transport=httpx.MockTransport(
                    lambda _r: httpx.Response(
                        200, json={"numFound": 0, "docs": []}, headers={"Content-Type": "application/json"}
                    )
                ),
            )
            assert ol_run.status == "partial" and "cancelled" in (ol_run.error_summary or "").lower()

        # Auth failure opens circuit immediately
        async with async_session_factory() as session:
            ol_cfg = (
                await session.execute(select(ProviderConfig).where(ProviderConfig.provider_key == "open_library"))
            ).scalar_one()
            auth_run = ProviderSyncRun(provider_config_id=ol_cfg.id, trigger_type="admin_manual", status="running")
            session.add(auth_run)
            await session.flush()
            created_run_ids.append(auth_run.id)
            await session.commit()
            with pytest.raises(ProviderAuthError):
                await execute_provider_sync_run(
                    session,
                    sync_run_id=auth_run.id,
                    provider_key="open_library",
                    query="algorithms",
                    resolver=_public_resolver,
                    transport=httpx.MockTransport(lambda _r: httpx.Response(401)),
                )
            refreshed_run = await session.get(ProviderSyncRun, auth_run.id)
            assert refreshed_run is not None and refreshed_run.status == "failed"

        # Reset open_library back to disabled & closed circuit
        await client.patch(
            "/api/v1/admin/providers/open_library",
            headers=admin_hdr,
            json={"is_enabled": False, "reset_circuit_breaker": True},
        )
    finally:
        async with async_session_factory() as session:
            maps = (
                (
                    await session.execute(
                        select(SellerProductMapping).where(
                            SellerProductMapping.external_item_id == f"CAMPUS-{tag}"
                        )
                    )
                )
                .scalars()
                .all()
            )
            for m in maps:
                created_mapping_ids.append(m.id)
                prov_id = (m.match_signals or {}).get("provenance", {}).get("source_provenance_id")
                if prov_id:
                    created_prov_ids.append(uuid.UUID(prov_id))
            await session.execute(
                delete(AuditLog).where(
                    AuditLog.resource_id.in_([str(i) for i in created_run_ids + created_mapping_ids])
                )
            )
            await session.execute(
                delete(SellerProductMapping).where(SellerProductMapping.id.in_(created_mapping_ids))
            )
            await session.execute(delete(SourceProvenance).where(SourceProvenance.id.in_(created_prov_ids)))
            await session.execute(delete(Seller).where(Seller.name == seller_name))
            await session.execute(delete(ProviderSyncRun).where(ProviderSyncRun.id.in_(created_run_ids)))
            await session.execute(
                text(
                    "UPDATE provider_configs "
                    "SET is_enabled=false, circuit_state='closed', circuit_opened_at=NULL, "
                    "last_error_at=NULL, last_error_code=NULL "
                    "WHERE provider_key='open_library'"
                )
            )
            await session.execute(delete(User).where(User.email.in_([stu_email, ca_email, pa_email])))
            await session.commit()


def test_celery_task_retry_non_retryable_timeout_and_beat_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    run_id = str(uuid.uuid4())

    # Retryable transient error schedules Celery retry
    def raise_rl(**_kwargs: object) -> dict[str, object]:
        raise ProviderRateLimitError("429", retry_after_seconds=5.0)

    monkeypatch.setattr("app.modules.pricing.tasks._run_sync_async", raise_rl)
    monkeypatch.setattr(run_provider_sync, "retry", lambda **kw: (_ for _ in ()).throw(Retry("retrying")))
    with pytest.raises(Retry):
        run_provider_sync.run(sync_run_id=run_id, provider_key="open_library", query="test")

    # Non-retryable auth error returns failed cleanly (no retry)
    def raise_auth(**_kwargs: object) -> dict[str, object]:
        raise ProviderAuthError("401")

    monkeypatch.setattr("app.modules.pricing.tasks._run_sync_async", raise_auth)
    res_auth = run_provider_sync.run(sync_run_id=run_id, provider_key="open_library", query="test")
    assert res_auth["status"] == "failed"

    # Soft timeout marks run failed cleanly without crashing worker
    timeout_marked: list[str] = []

    def raise_timeout(**_kwargs: object) -> dict[str, object]:
        raise SoftTimeLimitExceeded()

    async def fake_mark(rid: uuid.UUID) -> None:
        timeout_marked.append(str(rid))

    monkeypatch.setattr("app.modules.pricing.tasks._run_sync_async", raise_timeout)
    monkeypatch.setattr("app.modules.pricing.tasks._mark_timeout_failed", fake_mark)
    res_to = run_provider_sync.run(sync_run_id=run_id, provider_key="open_library", query="test")
    assert res_to["status"] == "failed" and timeout_marked == [run_id]

    # Retryable timeout with retries exhausted returns failed
    def raise_ptimeout(**_kwargs: object) -> dict[str, object]:
        raise ProviderTimeoutError("timeout")

    monkeypatch.setattr("app.modules.pricing.tasks._run_sync_async", raise_ptimeout)
    run_provider_sync.push_request(retries=3)
    try:
        res_exh = run_provider_sync.run(sync_run_id=run_id, provider_key="open_library", query="test")
        assert res_exh["status"] == "failed"
    finally:
        run_provider_sync.pop_request()

    # Beat dispatcher is a safe no-op while all providers are disabled
    beat_out = scheduled_provider_sync_dispatch.run()
    assert beat_out["dispatched"] == 0
