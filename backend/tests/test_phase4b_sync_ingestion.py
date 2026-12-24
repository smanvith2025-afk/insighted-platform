"""Phase 4B integration tests: resilience, ingestion, replay, admin APIs, CSV, Celery & B-02..B-12."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncGenerator
from unittest.mock import MagicMock

import httpx
import pytest
from celery.exceptions import Retry, SoftTimeLimitExceeded
from httpx import AsyncClient
from sqlalchemy import delete, func, select, text

from app.core.config import settings
from app.core.database import async_session_factory
from app.core.redis import close_redis, get_redis
from app.core.safe_http import (
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUpstreamError,
)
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
async def _disable_rl(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[None, None]:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    yield
    await close_redis()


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


async def test_redis_resilience_atomic_concurrency_and_probe_lock_b04() -> None:
    tag = uuid.uuid4().hex[:8]
    pkey = f"test_res_{tag}"
    clock = [1_766_580_000.0]
    guard = ProviderResilienceGuard(
        redis=get_redis(),
        failure_threshold=5,
        cooldown_seconds=60,
        clock_fn=lambda: clock[0],
    )

    # Atomic concurrent RPM enforcement: 15 concurrent calls with rpm_limit=5 -> EXACTLY 5 succeed
    async def _try_rpm() -> str:
        try:
            await guard.consume_rate_and_quota(pkey, rpm_limit=5, daily_quota_limit=100)
            return "ok"
        except ProviderRateLimitError as exc:
            assert exc.is_local_throttle is True
            return "rpm"

    rpm_outcomes = await asyncio.gather(*[_try_rpm() for _ in range(15)])
    assert rpm_outcomes.count("ok") == 5
    assert rpm_outcomes.count("rpm") == 10

    # Atomic concurrent 95% daily quota ceiling: limit=10 -> cap=9; 5 already used, 4 more allowed
    clock[0] += 65.0

    async def _try_quota() -> str:
        try:
            await guard.consume_rate_and_quota(pkey, rpm_limit=50, daily_quota_limit=10)
            return "ok"
        except ProviderQuotaExhaustedError:
            return "quota"

    q_outcomes = await asyncio.gather(*[_try_quota() for _ in range(15)])
    assert q_outcomes.count("ok") == 4
    assert q_outcomes.count("quota") == 11

    # Circuit breaker + exclusive SET NX half-open probe lock
    for _ in range(4):
        assert await guard.record_transient_failure(pkey) == "closed"
    assert await guard.record_transient_failure(pkey) == "open"
    clock[0] += 65.0  # open -> half_open

    async def _try_probe() -> str | None:
        try:
            return await guard.acquire_half_open_probe_lock(pkey)
        except ProviderCircuitOpenError:
            return "blocked"

    probes = await asyncio.gather(*[_try_probe() for _ in range(8)])
    tokens = [p for p in probes if p != "blocked" and p is not None]
    assert len(tokens) == 1
    assert probes.count("blocked") == 7

    # Wrong token cannot release the lock; owner token releases cleanly
    await guard.release_half_open_probe_lock(pkey, "wrong-token")
    with pytest.raises(ProviderCircuitOpenError):
        await guard.acquire_half_open_probe_lock(pkey)
    await guard.release_half_open_probe_lock(pkey, tokens[0])
    reacquired = await guard.acquire_half_open_probe_lock(pkey)
    assert reacquired is not None
    await guard.release_half_open_probe_lock(pkey, reacquired)
    assert await guard.record_success(pkey) == "closed"


async def test_ingestion_provenance_replay_dryrun_and_bibliographic_b08_b09() -> None:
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
            ol_cfg = (
                await session.execute(select(ProviderConfig).where(ProviderConfig.provider_key == "open_library"))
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

            # 1. Exact match binds + creates 1 SourceProvenance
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

            # 2. B-09: Unchanged replay creates ZERO additional SourceProvenance rows!
            prov_before = int((await session.execute(select(func.count(SourceProvenance.id)))).scalar_one())
            r_same = await ingest_provider_item(session, provider=prov_cfg, item=exact_item)
            prov_after = int((await session.execute(select(func.count(SourceProvenance.id)))).scalar_one())
            assert r_same.idempotent_replay is True and r_same.conflict_logged is False
            assert r_same.provenance_id == r_exact.provenance_id
            assert prov_after == prov_before

            # 3. B-09: Dry-run detects existing mapping accurately with ZERO DB writes
            r_dry_replay = await ingest_provider_item(session, provider=prov_cfg, item=exact_item, dry_run=True)
            assert r_dry_replay.idempotent_replay is True
            assert r_dry_replay.mapping_id == r_exact.mapping_id
            assert int((await session.execute(select(func.count(SourceProvenance.id)))).scalar_one()) == (
                prov_before
            )

            # 4. Changed hash drift preserves original hash & creates 1 new linked provenance + conflict
            drifted_item = exact_item.model_copy(
                update={"raw_payload_hash": "b" * 64, "differentiators": {"flash_mb": "16MB"}}
            )
            r_replay = await ingest_provider_item(session, provider=prov_cfg, item=drifted_item)
            assert r_replay.idempotent_replay is True and r_replay.conflict_logged is True
            assert r_replay.provenance_id is not None and r_replay.provenance_id != r_exact.provenance_id
            created_prov_ids.append(r_replay.provenance_id)
            persisted_map = await session.get(SellerProductMapping, r_exact.mapping_id)
            assert persisted_map is not None and persisted_map.raw_payload_hash == "a" * 64

            # 5. Ambiguous item MUST quarantine (never auto-merge)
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

            # 6. B-08: Bibliographic Open Library ingestion NEVER creates a commercial Seller row!
            ol_sellers_before = int((await session.execute(select(func.count(Seller.id)))).scalar_one())
            ol_item = RawProviderItem(
                provider_key="open_library",
                external_item_id=f"9780262033848-{tag}",
                raw_title="CLRS Test Bibliographic",
                category_slug="engineering-textbooks",
                seller_name="Open Library",
                seller_type="bibliographic_source",
                source_kind="bibliographic_metadata",
                seller_domain="openlibrary.org",
                raw_payload_hash="d" * 64,
            )
            r_ol = await ingest_provider_item(session, provider=ol_cfg, item=ol_item)
            assert r_ol.mapping_id is None and r_ol.provenance_id is not None
            created_prov_ids.append(r_ol.provenance_id)
            assert int((await session.execute(select(func.count(Seller.id)))).scalar_one()) == (ol_sellers_before)
            # Second call is idempotent replay without duplicate provenance
            r_ol2 = await ingest_provider_item(session, provider=ol_cfg, item=ol_item)
            assert r_ol2.idempotent_replay is True and r_ol2.provenance_id == r_ol.provenance_id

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


async def test_admin_providers_concurrency_publish_fail_csv_governance_and_retries(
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
        # RBAC
        assert (await client.get("/api/v1/admin/providers")).status_code == 401
        for tok in (stu_tok, ca_tok):
            hdr = {"Authorization": f"Bearer {tok}"}
            assert (await client.get("/api/v1/admin/providers", headers=hdr)).status_code == 403
            assert (await client.get("/api/v1/admin/providers/sync-runs", headers=hdr)).status_code == 403

        admin_hdr = {"Authorization": f"Bearer {pa_tok}"}

        # All disabled by default; B-07 blocks Tier-3 stub even WITH paid_approval_confirmed + env var!
        r_list = await client.get("/api/v1/admin/providers", headers=admin_hdr)
        assert r_list.status_code == 200
        assert all(p["is_enabled"] is False for p in r_list.json()["data"])
        monkeypatch.setenv("SERPAPI_API_KEY", "dummy-env-for-b07-test")
        assert (
            await client.patch(
                "/api/v1/admin/providers/serpapi_shopping",
                headers=admin_hdr,
                json={"is_enabled": True, "paid_approval_confirmed": True},
            )
        ).status_code == 400
        assert (
            await client.patch(
                "/api/v1/admin/providers/amazon_creators", headers=admin_hdr, json={"is_enabled": True}
            )
        ).status_code == 400

        # B-05: partner_csv dry-run allowed while disabled; live import BLOCKED (400) while disabled!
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
        assert (
            await client.post(
                "/api/v1/admin/providers/partner-csv/import",
                headers=admin_hdr,
                data={"seller_name": seller_name, "dry_run": "false"},
                files={"file": ("campus.csv", csv_body, "text/csv")},
            )
        ).status_code == 400

        # Enable partner_csv -> live import succeeds -> dry-run now reports rows_replayed == 1!
        assert (
            await client.patch("/api/v1/admin/providers/partner_csv", headers=admin_hdr, json={"is_enabled": True})
        ).status_code == 200
        r_imp = await client.post(
            "/api/v1/admin/providers/partner-csv/import",
            headers=admin_hdr,
            data={"seller_name": seller_name, "dry_run": "false"},
            files={"file": ("campus.csv", csv_body, "text/csv")},
        )
        assert r_imp.status_code == 200
        created_run_ids.append(uuid.UUID(r_imp.json()["data"]["sync_run_id"]))
        r_dry2 = await client.post(
            "/api/v1/admin/providers/partner-csv/import",
            headers=admin_hdr,
            data={"seller_name": seller_name, "dry_run": "true"},
            files={"file": ("campus.csv", csv_body, "text/csv")},
        )
        assert r_dry2.status_code == 200 and r_dry2.json()["data"]["rows_replayed"] == 1
        assert (
            await client.post(
                "/api/v1/admin/providers/partner-csv/import",
                headers=admin_hdr,
                data={"seller_name": seller_name, "dry_run": "true"},
                files={"file": ("big.csv", b"x" * (5 * 1024 * 1024 + 10), "text/csv")},
            )
        ).status_code == 413

        # B-14: API-level rejection of HTML-prefixed formula and unsafe default seller_name
        html_formula_csv = (
            "external_item_id,raw_title\n"
            f"BAD-{tag},\"<b></b>=CMD|'/C calc'!A0\"\n"
        ).encode()
        r_b14_dry = await client.post(
            "/api/v1/admin/providers/partner-csv/import",
            headers=admin_hdr,
            data={"seller_name": seller_name, "dry_run": "true"},
            files={"file": ("bad_html.csv", html_formula_csv, "text/csv")},
        )
        assert r_b14_dry.status_code == 200
        d_b14 = r_b14_dry.json()["data"]
        assert d_b14["rows_rejected"] >= 1
        assert d_b14["rows_exact_matched"] == 0 and d_b14["rows_quarantined"] == 0
        assert (
            await client.post(
                "/api/v1/admin/providers/partner-csv/import",
                headers=admin_hdr,
                data={"seller_name": "=CMD|default", "dry_run": "false"},
                files={"file": ("campus.csv", csv_body, "text/csv")},
            )
        ).status_code == 400

        # B-02: Concurrent POST /sync with FOR UPDATE lock -> strictly [202, 409]!
        assert (
            await client.patch(
                "/api/v1/admin/providers/open_library", headers=admin_hdr, json={"is_enabled": True}
            )
        ).status_code == 200
        monkeypatch.setattr(
            "app.modules.pricing.tasks.run_provider_sync.apply_async",
            lambda **kwargs: MagicMock(id=kwargs.get("task_id", f"celery-{tag}")),
        )
        r_sync_a, r_sync_b = await asyncio.gather(
            client.post(
                "/api/v1/admin/providers/open_library/sync",
                headers=admin_hdr,
                json={"query": "algorithms"},
            ),
            client.post(
                "/api/v1/admin/providers/open_library/sync",
                headers=admin_hdr,
                json={"query": "algorithms"},
            ),
        )
        assert sorted([r_sync_a.status_code, r_sync_b.status_code]) == [202, 409]
        winner = r_sync_a if r_sync_a.status_code == 202 else r_sync_b
        sync_id = uuid.UUID(winner.json()["data"]["sync_run_id"])
        created_run_ids.append(sync_id)

        # B-12 / B-15: Pre-flight cancel check before fetching pages halts cleanly with status="partial"
        assert (
            await client.post(f"/api/v1/admin/providers/sync-runs/{sync_id}/cancel", headers=admin_hdr)
        ).status_code == 200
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
            assert ol_run.status == "partial"

        # B-02: Task publication failure returns 503 and finalizes run as "failed" (never stranded "running")
        def _fail_publish(**_kwargs: object) -> None:
            raise RuntimeError("broker down")

        monkeypatch.setattr("app.modules.pricing.tasks.run_provider_sync.apply_async", _fail_publish)
        r_pub_fail = await client.post(
            "/api/v1/admin/providers/open_library/sync",
            headers=admin_hdr,
            json={"query": "algorithms"},
        )
        assert r_pub_fail.status_code == 503
        async with async_session_factory() as session:
            latest_run = (
                await session.execute(select(ProviderSyncRun).order_by(ProviderSyncRun.started_at.desc()).limit(1))
            ).scalar_one()
            created_run_ids.append(latest_run.id)
            assert latest_run.status == "failed"
            assert (
                "broker" in (latest_run.error_summary or "").lower()
                or "publish" in (latest_run.error_summary or "").lower()
            )

        # B-03: Retryable failure -> retry -> success ends status="succeeded" with error_summary=None
        async with async_session_factory() as session:
            ol_cfg = (
                await session.execute(select(ProviderConfig).where(ProviderConfig.provider_key == "open_library"))
            ).scalar_one()
            retry_run = ProviderSyncRun(
                provider_config_id=ol_cfg.id, trigger_type="admin_manual", status="running"
            )
            session.add(retry_run)
            await session.flush()
            created_run_ids.append(retry_run.id)
            await session.commit()

            # Attempt 1: transient 503 (is_final_attempt=False) stays "running"
            with pytest.raises(ProviderUpstreamError):
                await execute_provider_sync_run(
                    session,
                    sync_run_id=retry_run.id,
                    provider_key="open_library",
                    query="algorithms",
                    is_final_attempt=False,
                    resolver=_public_resolver,
                    transport=httpx.MockTransport(lambda _r: httpx.Response(503)),
                )
            r_mid = await session.get(ProviderSyncRun, retry_run.id)
            assert r_mid is not None and r_mid.status == "running"

            # Attempt 2: succeeds -> status="succeeded" and stale error_summary cleared!
            r_ok = await execute_provider_sync_run(
                session,
                sync_run_id=retry_run.id,
                provider_key="open_library",
                query="algorithms",
                is_final_attempt=False,
                resolver=_public_resolver,
                transport=httpx.MockTransport(
                    lambda _r: httpx.Response(
                        200, json={"numFound": 0, "docs": []}, headers={"Content-Type": "application/json"}
                    )
                ),
            )
            assert r_ok.status == "succeeded" and r_ok.error_summary is None

            # B-03: Unexpected RuntimeError finalizes run as "failed" (never stranded "running")
            unexp_run = ProviderSyncRun(
                provider_config_id=ol_cfg.id, trigger_type="admin_manual", status="running"
            )
            session.add(unexp_run)
            await session.flush()
            created_run_ids.append(unexp_run.id)
            await session.commit()

            def _boom(_r: httpx.Request) -> httpx.Response:
                raise RuntimeError("unexpected boom")

            with pytest.raises(RuntimeError):
                await execute_provider_sync_run(
                    session,
                    sync_run_id=unexp_run.id,
                    provider_key="open_library",
                    query="algorithms",
                    resolver=_public_resolver,
                    transport=httpx.MockTransport(_boom),
                )
            r_unexp = await session.get(ProviderSyncRun, unexp_run.id)
            assert r_unexp is not None and r_unexp.status == "failed"

            # B-10: Local Redis RPM throttle does NOT increment requests_made or quota_consumed
            rpm_run = ProviderSyncRun(provider_config_id=ol_cfg.id, trigger_type="admin_manual", status="running")
            session.add(rpm_run)
            await session.flush()
            created_run_ids.append(rpm_run.id)
            await session.commit()

            local_guard = MagicMock(wraps=ProviderResilienceGuard(redis=get_redis()))

            async def _local_throttle(*_a: object, **_kw: object) -> None:
                raise ProviderRateLimitError("local rpm", is_local_throttle=True)

            local_guard.consume_rate_and_quota = _local_throttle
            with pytest.raises(ProviderRateLimitError):
                await execute_provider_sync_run(
                    session,
                    sync_run_id=rpm_run.id,
                    provider_key="open_library",
                    query="algorithms",
                    is_final_attempt=True,
                    resilience=local_guard,
                    resolver=_public_resolver,
                    transport=httpx.MockTransport(
                        lambda _r: httpx.Response(
                            200, json={"numFound": 0, "docs": []}, headers={"Content-Type": "application/json"}
                        )
                    ),
                )
            r_local = await session.get(ProviderSyncRun, rpm_run.id)
            assert r_local is not None and r_local.status == "rate_limited"
            assert r_local.requests_made == 0 and r_local.quota_consumed == 0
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
                    "last_error_at=NULL, last_error_code=NULL, last_success_at=NULL "
                    "WHERE provider_key IN ('open_library','partner_csv')"
                )
            )
            await session.execute(delete(User).where(User.email.in_([stu_email, ca_email, pa_email])))
            await session.commit()


def test_celery_task_retry_non_retryable_timeout_unexpected_and_beat_noop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_id = str(uuid.uuid4())

    def raise_rl(**_kwargs: object) -> dict[str, object]:
        raise ProviderRateLimitError("429", retry_after_seconds=5.0)

    monkeypatch.setattr("app.modules.pricing.tasks._run_sync_async", raise_rl)
    monkeypatch.setattr(run_provider_sync, "retry", lambda **kw: (_ for _ in ()).throw(Retry("retrying")))
    with pytest.raises(Retry):
        run_provider_sync.run(sync_run_id=run_id, provider_key="open_library", query="test")

    def raise_auth(**_kwargs: object) -> dict[str, object]:
        raise ProviderAuthError("401")

    monkeypatch.setattr("app.modules.pricing.tasks._run_sync_async", raise_auth)
    assert run_provider_sync.run(sync_run_id=run_id, provider_key="open_library", query="test")["status"] == (
        "failed"
    )

    marked: list[tuple[str, str]] = []

    async def fake_mark(rid: uuid.UUID, summary: str) -> None:
        marked.append((str(rid), summary))

    monkeypatch.setattr("app.modules.pricing.tasks._mark_terminal_failed", fake_mark)

    def raise_timeout(**_kwargs: object) -> dict[str, object]:
        raise SoftTimeLimitExceeded()

    monkeypatch.setattr("app.modules.pricing.tasks._run_sync_async", raise_timeout)
    assert run_provider_sync.run(sync_run_id=run_id, provider_key="open_library", query="test")["status"] == (
        "failed"
    )

    def raise_unexpected(**_kwargs: object) -> dict[str, object]:
        raise RuntimeError("boom")

    monkeypatch.setattr("app.modules.pricing.tasks._run_sync_async", raise_unexpected)
    assert run_provider_sync.run(sync_run_id=run_id, provider_key="open_library", query="test")["status"] == (
        "failed"
    )
    assert len(marked) == 2

    def raise_ptimeout(**_kwargs: object) -> dict[str, object]:
        raise ProviderTimeoutError("timeout")

    monkeypatch.setattr("app.modules.pricing.tasks._run_sync_async", raise_ptimeout)
    run_provider_sync.push_request(retries=3)
    try:
        assert (
            run_provider_sync.run(sync_run_id=run_id, provider_key="open_library", query="test")["status"]
            == "failed"
        )
    finally:
        run_provider_sync.pop_request()

    beat_out = scheduled_provider_sync_dispatch.run()
    assert beat_out["dispatched"] == 0


async def test_mid_ingestion_cancellation_proves_loop_halt_b15(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prove cooperative cancel stops the multi-item ingestion loop AFTER item 1 commits."""
    tag = uuid.uuid4().hex[:8]
    item_ids = [f"DK-CANCEL-{tag}-1", f"DK-CANCEL-{tag}-2", f"DK-CANCEL-{tag}-3"]
    pa_email, pa_tok = await _mk_user(client, "p4bcanc", "platform_admin")
    admin_hdr = {"Authorization": f"Bearer {pa_tok}"}
    monkeypatch.setattr(settings, "digikey_client_id", "TEST_DK_CID_CANCEL")
    monkeypatch.setattr(settings, "digikey_client_secret", "TEST_DK_SECRET_CANCEL")

    async with async_session_factory() as session:
        await seed_phase4a_catalogue(session)

    sync_id: uuid.UUID | None = None
    search_calls = 0
    ingested_ids: list[str] = []
    redis_client = get_redis()

    def _dk_handler(req: httpx.Request) -> httpx.Response:
        nonlocal search_calls
        if req.url.path == "/v1/oauth2/token":
            return httpx.Response(
                200,
                json={"access_token": "DK_TOK_CANCEL", "expires_in": 600},
                headers={"Content-Type": "application/json"},
            )
        if req.url.path == "/products/v4/search/keyword":
            search_calls += 1
            return httpx.Response(
                200,
                json={
                    "ProductsCount": 3,
                    "Products": [
                        {
                            "Description": {"ProductDescription": f"Cancel Test Sensor {idx}"},
                            "ManufacturerProductNumber": f"MPN-CANC-{tag}-{idx}",
                            "Manufacturer": {"Name": "TestMfg"},
                            "QuantityAvailable": 10,
                            "ProductVariations": [
                                {"DigiKeyProductNumber": item_ids[idx - 1], "StandardPricing": []}
                            ],
                        }
                        for idx in (1, 2, 3)
                    ],
                },
                headers={"Content-Type": "application/json"},
            )
        return httpx.Response(404)

    try:
        async with async_session_factory() as session:
            dk_cfg = (
                await session.execute(select(ProviderConfig).where(ProviderConfig.provider_key == "digikey_v4"))
            ).scalar_one()
            dk_cfg.is_enabled = True
            run = ProviderSyncRun(
                provider_config_id=dk_cfg.id,
                trigger_type="admin_manual",
                status="running",
            )
            session.add(run)
            await session.flush()
            sync_id = run.id
            await session.commit()

        assert sync_id is not None
        real_ingest = ingest_provider_item

        async def _spy_ingest(*args: object, **kwargs: object) -> object:
            item = kwargs["item"]
            assert isinstance(item, RawProviderItem)
            res = await real_ingest(*args, **kwargs)  # type: ignore[arg-type]
            ingested_ids.append(item.external_item_id)
            if len(ingested_ids) == 1:
                r_cancel = await client.post(
                    f"/api/v1/admin/providers/sync-runs/{sync_id}/cancel",
                    headers=admin_hdr,
                )
                assert r_cancel.status_code == 200
            return res

        monkeypatch.setattr("app.modules.pricing.service.ingest_provider_item", _spy_ingest)

        async with async_session_factory() as session:
            result_run = await execute_provider_sync_run(
                session,
                sync_run_id=sync_id,
                provider_key="digikey_v4",
                query="cancel test sensor",
                max_pages=1,
                page_size=10,
                resilience=ProviderResilienceGuard(redis=redis_client),
                resolver=_public_resolver,
                transport=httpx.MockTransport(_dk_handler),
            )
            assert result_run.status == "partial"

        assert search_calls == 1
        assert ingested_ids == [item_ids[0]]

        async with async_session_factory() as session:
            reloaded = await session.get(ProviderSyncRun, sync_id)
            assert reloaded is not None
            assert reloaded.status == "partial"
            assert reloaded.error_summary == "Sync cancelled by admin."
            assert reloaded.items_fetched == 3
            assert (reloaded.items_exact_matched + reloaded.items_quarantined) == 1
            assert reloaded.requests_made == 2  # 1 token + 1 keyword search
            assert reloaded.quota_consumed == 1

            mappings = (
                (
                    await session.execute(
                        select(SellerProductMapping).where(SellerProductMapping.external_item_id.in_(item_ids))
                    )
                )
                .scalars()
                .all()
            )
            assert [m.external_item_id for m in mappings] == [item_ids[0]]

            provs = (
                (
                    await session.execute(
                        select(SourceProvenance).where(SourceProvenance.external_ref.in_(item_ids))
                    )
                )
                .scalars()
                .all()
            )
            assert [p.external_ref for p in provs] == [item_ids[0]]

            assert int((await session.execute(select(func.count(Offer.id)))).scalar_one()) == 0
            assert int((await session.execute(select(func.count(PriceHistory.id)))).scalar_one()) == 0
    finally:
        async with async_session_factory() as session:
            maps = (
                (
                    await session.execute(
                        select(SellerProductMapping).where(SellerProductMapping.external_item_id.in_(item_ids))
                    )
                )
                .scalars()
                .all()
            )
            m_ids = [m.id for m in maps]
            p_ids: list[uuid.UUID] = []
            for m in maps:
                pid = (m.match_signals or {}).get("provenance", {}).get("source_provenance_id")
                if pid:
                    p_ids.append(uuid.UUID(pid))
            audit_ids = [str(i) for i in m_ids] + ([str(sync_id)] if sync_id else [])
            if audit_ids:
                await session.execute(delete(AuditLog).where(AuditLog.resource_id.in_(audit_ids)))
            if m_ids:
                await session.execute(delete(SellerProductMapping).where(SellerProductMapping.id.in_(m_ids)))
            if p_ids:
                await session.execute(delete(SourceProvenance).where(SourceProvenance.id.in_(p_ids)))
            else:
                await session.execute(
                    delete(SourceProvenance).where(SourceProvenance.external_ref.in_(item_ids))
                )
            dk_seller = (
                await session.execute(select(Seller).where(Seller.name == "Digi-Key India"))
            ).scalar_one_or_none()
            if dk_seller is not None:
                rem = int(
                    (
                        await session.execute(
                            select(func.count(SellerProductMapping.id)).where(
                                SellerProductMapping.seller_id == dk_seller.id
                            )
                        )
                    ).scalar_one()
                )
                if rem == 0:
                    await session.execute(delete(Seller).where(Seller.id == dk_seller.id))
            if sync_id is not None:
                await session.execute(delete(ProviderSyncRun).where(ProviderSyncRun.id == sync_id))
            await session.execute(
                text(
                    "UPDATE provider_configs "
                    "SET is_enabled=false, circuit_state='closed', circuit_opened_at=NULL, "
                    "last_error_at=NULL, last_error_code=NULL, last_success_at=NULL "
                    "WHERE provider_key='digikey_v4'"
                )
            )
            await session.execute(delete(User).where(User.email == pa_email))
            await session.commit()
        if sync_id is not None:
            await redis_client.delete(f"prov:sync_cancel:{sync_id}")
        for pattern in ("prov:rpm:digikey_v4:*", "prov:quota:digikey_v4:*", "prov:cb:digikey_v4:*"):
            keys = [k async for k in redis_client.scan_iter(match=pattern)]
            if keys:
                await redis_client.delete(*keys)


def test_celery_run_provider_sync_propagates_is_final_attempt_b15(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Integrated sync test: run_provider_sync -> _run_sync_async -> execute_provider_sync_run -> Postgres."""
    from app.core.database import engine
    from app.modules.pricing.providers import registry as provider_registry

    real_builder = provider_registry.build_provider_adapter

    def _mock_builder(cfg: ProviderConfig, **kwargs: object) -> object:
        if cfg.provider_key == "open_library":
            return real_builder(
                cfg,
                resilience=kwargs.get("resilience"),  # type: ignore[arg-type]
                transport=httpx.MockTransport(lambda _r: httpx.Response(503)),
                resolver=_public_resolver,
            )
        return real_builder(cfg, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("app.modules.pricing.service.build_provider_adapter", _mock_builder)
    monkeypatch.setattr(run_provider_sync, "retry", lambda **kw: (_ for _ in ()).throw(Retry("retrying")))

    async def _setup() -> uuid.UUID:
        try:
            async with async_session_factory() as session:
                await seed_phase4a_catalogue(session)
                ol_cfg = (
                    await session.execute(
                        select(ProviderConfig).where(ProviderConfig.provider_key == "open_library")
                    )
                ).scalar_one()
                ol_cfg.is_enabled = True
                run = ProviderSyncRun(
                    provider_config_id=ol_cfg.id,
                    trigger_type="admin_manual",
                    status="running",
                )
                session.add(run)
                await session.flush()
                rid = run.id
                await session.commit()
                return rid
        finally:
            await close_redis()
            await engine.dispose()

    async def _fetch(rid: uuid.UUID) -> ProviderSyncRun | None:
        try:
            async with async_session_factory() as session:
                return await session.get(ProviderSyncRun, rid)
        finally:
            await close_redis()
            await engine.dispose()

    async def _cleanup(rid: uuid.UUID) -> None:
        try:
            async with async_session_factory() as session:
                await session.execute(delete(ProviderSyncRun).where(ProviderSyncRun.id == rid))
                await session.execute(
                    text(
                        "UPDATE provider_configs "
                        "SET is_enabled=false, circuit_state='closed', circuit_opened_at=NULL, "
                        "last_error_at=NULL, last_error_code=NULL, last_success_at=NULL "
                        "WHERE provider_key='open_library'"
                    )
                )
                await session.commit()
            r = get_redis()
            for pattern in ("prov:rpm:open_library:*", "prov:quota:open_library:*", "prov:cb:open_library:*"):
                keys = [k async for k in r.scan_iter(match=pattern)]
                if keys:
                    await r.delete(*keys)
        finally:
            await close_redis()
            await engine.dispose()

    run_id = asyncio.run(_setup())
    try:
        # Attempt 1: retries=0 < max_retries=3 -> is_final_attempt=False -> stays "running"
        run_provider_sync.push_request(retries=0)
        try:
            with pytest.raises(Retry):
                run_provider_sync.run(
                    sync_run_id=str(run_id),
                    provider_key="open_library",
                    query="algorithms",
                )
        finally:
            run_provider_sync.pop_request()

        mid = asyncio.run(_fetch(run_id))
        assert mid is not None
        assert mid.status == "running"
        assert "retry scheduled" in (mid.error_summary or "").lower()

        # Final attempt: retries=3 >= max_retries=3 -> is_final_attempt=True -> finalized "failed"
        run_provider_sync.push_request(retries=3)
        try:
            out = run_provider_sync.run(
                sync_run_id=str(run_id),
                provider_key="open_library",
                query="algorithms",
            )
        finally:
            run_provider_sync.pop_request()

        assert out["status"] == "failed"
        final = asyncio.run(_fetch(run_id))
        assert final is not None
        assert final.status == "failed"
        assert final.finished_at is not None
    finally:
        asyncio.run(_cleanup(run_id))
