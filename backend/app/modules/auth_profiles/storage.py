"""AES-256-GCM encrypted ephemeral storage for Tier 2 College ID verification uploads."""

from __future__ import annotations

import base64
import contextlib
import os
import re
import secrets
from abc import ABC, abstractmethod
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException, status

from app.core.config import settings
from app.core.ids import new_uuid7

MAX_ID_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MiB hard ceiling
_NONCE_BYTES = 12
_OBJECT_KEY_RE = re.compile(r"^[0-9a-f]{32}\.enc$")

_ALLOWED_TYPES: dict[str, tuple[bytes, str]] = {
    "image/jpeg": (b"J", "image/jpeg"),
    "image/png": (b"P", "image/png"),
    "application/pdf": (b"F", "application/pdf"),
}
_CODE_TO_MEDIA: dict[bytes, str] = {
    b"J": "image/jpeg",
    b"P": "image/png",
    b"F": "application/pdf",
}


def detect_media_type_from_magic(data: bytes) -> str | None:
    """Inspect leading magic bytes to identify real file format (JPEG, PNG, or PDF)."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    return None


def validate_uploaded_id_bytes(data: bytes, declared_content_type: str | None) -> str:
    """Enforce upload size cap, allowed MIME header, and matching magic bytes."""
    if len(data) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    if len(data) > MAX_ID_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Uploaded ID document exceeds the 5 MB maximum limit.",
        )

    normalized_mime = (declared_content_type or "").split(";", 1)[0].strip().lower()
    if normalized_mime not in _ALLOWED_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only JPEG, PNG, or PDF documents are accepted.",
        )

    detected = detect_media_type_from_magic(data)
    if detected is None or detected != normalized_mime:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="File contents do not match a valid JPEG, PNG, or PDF document.",
        )
    return detected


def _load_aes_key() -> bytes:
    """Load the 32-byte AES-256-GCM key strictly from environment config."""
    raw = settings.id_encryption_key.strip()
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Encrypted document storage is not configured.",
        )
    normalized = raw.replace("-", "+").replace("_", "/")
    padding = "=" * ((4 - len(normalized) % 4) % 4)
    key = base64.b64decode(normalized + padding, validate=True)
    if len(key) != 32:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Encrypted document storage key length is invalid.",
        )
    return key


class EphemeralDocumentStore(ABC):
    """Storage abstraction for ephemeral College ID uploads (swappable to S3/R2 in Phase 10)."""

    @abstractmethod
    def put_encrypted(self, data: bytes, media_type: str) -> str:
        """Encrypt and persist bytes, returning an opaque object key."""

    @abstractmethod
    def get_decrypted(self, object_key: str) -> tuple[bytes, str]:
        """Decrypt and return (plaintext_bytes, media_type)."""

    @abstractmethod
    def delete_if_exists(self, object_key: str) -> bool:
        """Idempotently delete encrypted file. Returns True if a file was removed."""


class EncryptedLocalDocumentStore(EphemeralDocumentStore):
    """AES-256-GCM encrypted local volume storage (non-webroot, mode 0700 dir / 0600 files)."""

    def __init__(self, base_dir: str) -> None:
        self._base_dir = Path(base_dir).resolve()
        self._base_dir.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(self._base_dir, 0o700)

    def _safe_path(self, object_key: str) -> Path:
        if not _OBJECT_KEY_RE.fullmatch(object_key):
            raise ValueError("Invalid ephemeral object key.")
        target = (self._base_dir / object_key).resolve()
        if target.parent != self._base_dir:
            raise ValueError("Path traversal blocked.")
        return target

    def put_encrypted(self, data: bytes, media_type: str) -> str:
        if media_type not in _ALLOWED_TYPES:
            raise ValueError(f"Unsupported media type: {media_type}")
        type_code, _ = _ALLOWED_TYPES[media_type]
        aesgcm = AESGCM(_load_aes_key())
        nonce = secrets.token_bytes(_NONCE_BYTES)
        ciphertext = aesgcm.encrypt(nonce, type_code + data, None)

        object_key = f"{new_uuid7().hex}.enc"
        target = self._safe_path(object_key)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, nonce + ciphertext)
        finally:
            os.close(fd)
        return object_key

    def get_decrypted(self, object_key: str) -> tuple[bytes, str]:
        target = self._safe_path(object_key)
        if not target.is_file():
            raise FileNotFoundError("Ephemeral verification document no longer exists.")
        blob = target.read_bytes()
        if len(blob) <= _NONCE_BYTES + 16:
            raise ValueError("Corrupted encrypted verification blob.")
        nonce, ciphertext = blob[:_NONCE_BYTES], blob[_NONCE_BYTES:]
        aesgcm = AESGCM(_load_aes_key())
        plaintext = aesgcm.decrypt(nonce, ciphertext, None)
        type_code = plaintext[:1]
        media_type = _CODE_TO_MEDIA.get(type_code)
        if media_type is None:
            raise ValueError("Unknown media type marker in encrypted payload.")
        return plaintext[1:], media_type

    def delete_if_exists(self, object_key: str) -> bool:
        try:
            target = self._safe_path(object_key)
        except ValueError:
            return False
        if not target.exists():
            return False
        # Best-effort unlink immediately after verification decision or TTL sweep
        target.unlink(missing_ok=True)
        return True


def get_document_store() -> EphemeralDocumentStore:
    """Return configured ephemeral document store instance."""
    return EncryptedLocalDocumentStore(settings.ephemeral_upload_dir)
