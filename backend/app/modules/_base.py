"""Shared foundation helpers for bounded module status contracts."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import APIRouter
from pydantic import BaseModel


@dataclass(frozen=True, slots=True)
class ModuleDescriptor:
    """Metadata describing a registered bounded logical module."""

    code: str
    name: str
    package: str
    target_phase: int
    status: str
    summary: str


class ModuleStatusResponse(BaseModel):
    """Standard Phase 2 scaffold status payload."""

    code: str
    name: str
    package: str
    target_phase: int
    status: str
    summary: str


def build_module_router(descriptor: ModuleDescriptor, prefix: str) -> APIRouter:
    """Construct a module router exposing its Phase 2 foundation status endpoint."""
    router = APIRouter(prefix=prefix, tags=[f"{descriptor.code}: {descriptor.package}"])

    @router.get("/status", response_model=ModuleStatusResponse, summary=f"{descriptor.code} status")
    async def module_status() -> ModuleStatusResponse:
        return ModuleStatusResponse(
            code=descriptor.code,
            name=descriptor.name,
            package=descriptor.package,
            target_phase=descriptor.target_phase,
            status=descriptor.status,
            summary=descriptor.summary,
        )

    return router
