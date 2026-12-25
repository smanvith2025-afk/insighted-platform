"""Shared trust, safety, media validation, retail-price context & audit helpers for Phase 8 (S11)."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.discovery.models import Brand, Product, ProductVariant
from app.modules.pricing.models import Offer

NON_CUSTODIAL_MARKETPLACE_NOTICE = (
    "InsightEd is strictly non-custodial. No payments, deposits, or escrow are collected or held. "
    "Student-listed prices are NEVER verified retail prices. Arrange handoffs safely on campus."
)

NON_CUSTODIAL_RENTAL_NOTICE = (
    "Non-custodial peer rental. InsightEd tracks booking requests and prevents overlapping slots, "
    "but does NOT collect deposits or rental payments."
)

NON_CUSTODIAL_GROUP_NOTICE = (
    "Coordinated student purchasing group only. InsightEd does NOT hold money, place orders, or "
    "invent bulk discounts. Estimated prices remain unconfirmed until a seller quote is verified."
)

MAX_MARKETPLACE_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MiB
_MEDIA_KEY_RE = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp)$")

_PROHIBITED_PATTERNS: tuple[tuple[str, str], ...] = (
    ("weapon", r"\b(firearm|gun|pistol|ammunition|explosive|switchblade)\b"),
    ("exam_leak", r"\b(leaked\s+exam|question\s+paper\s+leak|proxy\s+exam|exam\s+answers\s+for\s+sale)\b"),
    ("pirated_software", r"\b(cracked\s+software|pirated\s+license|keygen|warez|nulled)\b"),
    ("controlled_substance", r"\b(narcotics|cannabis|vape\s+pod|prescription\s+only\s+drug)\b"),
    ("stolen_goods", r"\b(stolen\s+laptop|icloud\s+bypass|mdm\s+bypass|imei\s+unlock)\b"),
    ("counterfeit", r"\b(first\s+copy|fake\s+clone\s+original|replica\s+certificate)\b"),
)

_MEDIA_MAP: dict[str, tuple[str, str]] = {
    "image/jpeg": ("jpg", "image/jpeg"),
    "image/png": ("png", "image/png"),
    "image/webp": ("webp", "image/webp"),
}


def check_prohibited_listing_text(text: str) -> list[str]:
    """Return list of prohibited-content flag codes detected in listing text."""
    low = text.lower()
    flags: list[str] = []
    for code, pattern in _PROHIBITED_PATTERNS:
        if re.search(pattern, low):
            flags.append(f"prohibited:{code}")
    return flags


def compute_listing_dedup_hash(
    *,
    seller_user_id: uuid.UUID,
    title: str,
    model_number: str | None,
    variant_id: uuid.UUID | None,
) -> str:
    """Deterministic SHA-256 fingerprint for duplicate listing detection per seller."""
    norm_title = re.sub(r"\s+", " ", title.strip().lower())
    norm_model = (model_number or "").strip().lower()
    raw = f"{seller_user_id}|{norm_title}|{norm_model}|{variant_id or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def check_suspicious_price_flags(
    *,
    student_price_inr: Decimal,
    retail_price_inr: Decimal | None,
    retail_price_state: str,
) -> list[str]:
    """Flag unusually low (<15%) or high (>180%) asking prices relative to known retail prices."""
    if retail_price_inr is None or retail_price_inr <= Decimal("0") or retail_price_state == "unavailable":
        return []
    flags: list[str] = []
    ratio = student_price_inr / retail_price_inr
    if ratio < Decimal("0.15"):
        flags.append("price_anomaly:below_15pct_retail")
    elif ratio > Decimal("1.80"):
        flags.append("price_anomaly:above_180pct_retail")
    return flags


def sanitize_coarse_location(value: str | None) -> str | None:
    """Ensure location text stays coarse and free of control characters."""
    if not value:
        return None
    cleaned = re.sub(r"[\x00-\x1f\x7f]", " ", value).strip()
    return cleaned[:160] if cleaned else None


def display_seller_identity(user: User | None) -> tuple[str, str]:
    """Return privacy-safe (display_name, honest_verification_status). Never exposes email."""
    if user is None:
        return "InsightEd Member", "unverified"
    name = (user.full_name or "").strip()
    if name:
        parts = name.split()
        safe_name = f"{parts[0]} {parts[-1][0]}." if len(parts) > 1 else parts[0]
    else:
        safe_name = "Student Member"
    v_status = user.verification_status or "unverified"
    if v_status in {"email_verified", "id_verified"} and user.verification_expires_at is not None:
        exp = (
            user.verification_expires_at
            if user.verification_expires_at.tzinfo
            else user.verification_expires_at.replace(tzinfo=UTC)
        )
        if exp <= datetime.now(UTC):
            v_status = "expired"
    return safe_name, v_status


def detect_image_mime_from_magic(data: bytes) -> str | None:
    """Inspect magic bytes for JPEG, PNG, or WebP."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _marketplace_media_dir() -> Path:
    path = (Path(settings.ephemeral_upload_dir) / "marketplace").resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def store_marketplace_image(data: bytes, declared_content_type: str | None) -> str:
    """Validate and persist a marketplace listing image outside webroot."""
    if len(data) == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Image file is empty.")
    if len(data) > MAX_MARKETPLACE_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Listing image exceeds the 5 MB limit.",
        )
    mime = (declared_content_type or "").split(";", 1)[0].strip().lower()
    if mime not in _MEDIA_MAP:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only JPEG, PNG, or WebP images are accepted.",
        )
    detected = detect_image_mime_from_magic(data)
    if detected != mime:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="File bytes do not match declared image type.",
        )
    ext, _ = _MEDIA_MAP[detected]
    key = f"{secrets.token_hex(16)}.{ext}"
    target = (_marketplace_media_dir() / key).resolve()
    target.write_bytes(data)
    with contextlib.suppress(OSError):
        os.chmod(target, 0o600)
    return key


def read_marketplace_image(key: str) -> tuple[bytes, str]:
    """Read a validated marketplace image by safe opaque key."""
    if not _MEDIA_KEY_RE.fullmatch(key):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found.")
    target = (_marketplace_media_dir() / key).resolve()
    if target.parent != _marketplace_media_dir() or not target.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found.")
    ext = key.rsplit(".", 1)[1]
    media_type = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}[ext]
    return target.read_bytes(), media_type


async def write_audit_log(
    db: AsyncSession,
    *,
    actor_user_id: uuid.UUID | None,
    action: str,
    resource_type: str,
    resource_id: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Append an immutable audit log entry inside the current transaction."""
    db.add(
        AuditLog(
            actor_user_id=actor_user_id,
            action=action[:120],
            resource_type=resource_type[:80],
            resource_id=resource_id[:128],
            metadata_json=metadata or {},
        )
    )


async def resolve_variant_retail_context(
    db: AsyncSession,
    variant_id: uuid.UUID | None,
) -> dict[str, Any]:
    """Fetch canonical product identity + honest retail price state for a variant."""
    empty: dict[str, Any] = {
        "product_title": None,
        "product_slug": None,
        "brand_name": None,
        "variant_label": None,
        "model_number": None,
        "retail_price_inr": None,
        "retail_price_state": "unavailable",
        "retail_seller_name": None,
    }
    if variant_id is None:
        return empty

    row = (
        await db.execute(
            select(ProductVariant, Product, Brand)
            .join(Product, ProductVariant.product_id == Product.id)
            .outerjoin(Brand, Product.brand_id == Brand.id)
            .where(ProductVariant.id == variant_id)
        )
    ).first()
    if row is None:
        return empty
    variant, product, brand = row

    offer = (
        await db.execute(
            select(Offer)
            .where(
                Offer.variant_id == variant_id,
                Offer.is_active.is_(True),
                Offer.anomaly_flagged.is_(False),
                Offer.item_condition == "new",
                Offer.currency == "INR",
            )
            .order_by(Offer.current_price.asc())
            .limit(1)
        )
    ).scalar_one_or_none()

    retail_price: Decimal | None = None
    price_state = "unavailable"
    if offer is not None:
        retail_price = (
            offer.current_price
            + (offer.shipping_charge if offer.shipping_charge is not None else Decimal("0.00"))
            + offer.other_charges
            + offer.platform_fee
        ).quantize(Decimal("0.01"))
        now = datetime.now(UTC)
        if offer.price_state == "live":
            exp = offer.expires_at
            if exp is not None:
                exp_utc = exp if exp.tzinfo else exp.replace(tzinfo=UTC)
                price_state = "verified" if exp_utc > now else "cached"
            else:
                seen_utc = (
                    offer.last_verified_at
                    if offer.last_verified_at.tzinfo
                    else offer.last_verified_at.replace(tzinfo=UTC)
                )
                price_state = "verified" if seen_utc >= now - timedelta(hours=24) else "cached"
        elif offer.price_state in {"cached", "community_verified"}:
            price_state = "cached"
        else:
            price_state = "unavailable"
            retail_price = None

    return {
        "product_title": product.title,
        "product_slug": product.slug,
        "brand_name": brand.name if brand is not None else None,
        "variant_label": variant.variant_label,
        "model_number": variant.model_number,
        "retail_price_inr": retail_price,
        "retail_price_state": price_state,
        "retail_seller_name": offer.price_state if offer is not None else None,
    }
