"""S9 API router — Grounded AI Companion, SSE Streaming & Prompt-to-BOM."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import rate_limit_ip
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.ai_assistant import service
from app.modules.ai_assistant.schemas import AssistantChatRequest, BomGenerateRequest

DESCRIPTOR = ModuleDescriptor(
    code="S9",
    name="AI Assistant",
    package="ai_assistant",
    target_phase=7,
    status="implemented",
    summary="Grounded engineering assistant with SSE streaming, numeric verification, and prompt-to-BOM.",
)

router = build_module_router(DESCRIPTOR, prefix="/assistant")


def _envelope(data: Any, request: Request) -> dict[str, Any]:
    return {
        "data": data,
        "meta": {
            "request_id": getattr(request.state, "request_id", None),
            "currency": "INR",
            "generated_at": datetime.now(UTC).isoformat(),
        },
    }


@router.get(
    "/provider-status",
    summary="Non-secret status of configured AI provider and grounding fallback mode",
)
async def assistant_provider_status(request: Request) -> dict[str, Any]:
    return _envelope(service.get_provider_status(), request)


@router.post(
    "/chat",
    summary="Grounded student recommendation chat with compatibility checks and numeric verification",
    dependencies=[Depends(rate_limit_ip("assistant_chat", 30, 60))],
)
async def assistant_chat(
    payload: AssistantChatRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await service.run_grounded_chat(
        db,
        message=payload.message,
        software_slugs=payload.software_slugs,
        max_budget_inr=payload.max_budget_inr,
        include_unpriced=payload.include_unpriced,
    )
    return _envelope(res.model_dump(mode="json"), request)


@router.post(
    "/chat/stream",
    summary="SSE streaming grounded assistant response",
    dependencies=[Depends(rate_limit_ip("assistant_chat_stream", 20, 60))],
)
async def assistant_chat_stream(
    payload: AssistantChatRequest,
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    res = await service.run_grounded_chat(
        db,
        message=payload.message,
        software_slugs=payload.software_slugs,
        max_budget_inr=payload.max_budget_inr,
        include_unpriced=payload.include_unpriced,
    )

    async def _sse_events() -> AsyncIterator[str]:
        for line in res.answer.splitlines():
            yield f"event: token\ndata: {json.dumps({'text': line})}\n\n"
        yield f"event: result\ndata: {json.dumps(res.model_dump(mode='json'))}\n\n"
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(
        _sse_events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/bom",
    summary="Generate a grounded, compatibility-checked Bill of Materials (with CSV export)",
    dependencies=[Depends(rate_limit_ip("assistant_bom", 20, 60))],
)
async def assistant_bom(
    payload: BomGenerateRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    bom = await service.generate_grounded_bom(
        db,
        goal=payload.goal,
        budget_inr=payload.budget_inr,
        max_items=payload.max_items,
    )
    return _envelope(bom.model_dump(mode="json"), request)
