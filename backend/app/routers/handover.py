"""交接清单接口：签出、按原交接号领取、恢复、双侧核对与结清。

路径刻意挂在 ``/api/handover`` 下并在统一资源路由之前注册，
避免 ``/api/{module}/{entry_id}`` 把 ``recover`` 当成整数编号。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.services.handover import HandoverError, handover_ledger

router = APIRouter(prefix="/api/handover", tags=["跨模块交接清单"])


class CheckoutPayload(BaseModel):
    source_id: int | None = None
    handover_no: str | None = None
    source_module: str = "source"
    page: int = 2
    page_size: int = 200
    total: int = 0
    filters: dict[str, str] = Field(default_factory=dict)
    known_missing_pages: list[int] | None = None
    source_name: str = ""
    source_owner: str = ""
    source_status: str = ""
    event_no: str = ""
    alert_id: int | None = None
    next_handler: str | None = None
    note: str = ""
    side: str | None = None


class SidePayload(BaseModel):
    side: str


class ClaimPayload(SidePayload):
    operator: str | None = None


class ReconcilePayload(SidePayload):
    claimed_numbers: list[Any] | None = None
    missing_pages: list[int] | None = None
    next_handler: str | None = None
    note: str | None = None


def _error(exc: HandoverError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"ok": False, "message": exc.message, "ticket": exc.ticket},
    )


@router.get("")
def list_handovers(
    side: str | None = Query(default=None),
    status: str | None = Query(default=None),
    handover_no: str | None = Query(default=None),
    source_id: int | None = Query(default=None),
) -> dict[str, Any]:
    items = handover_ledger.list_tickets(
        side=side, status=status, handover_no=handover_no, source_id=source_id
    )
    return {"items": items, "total": len(items)}


@router.get("/{handover_no}")
def get_handover(handover_no: str) -> dict[str, Any]:
    ticket = handover_ledger.get(handover_no)
    if ticket is None:
        return JSONResponse(status_code=404, content={"ok": False, "message": f"交接号 {handover_no} 不存在"})  # type: ignore[return-value]
    return ticket


@router.post("/checkout")
def checkout(payload: CheckoutPayload) -> JSONResponse:
    try:
        ticket, created = handover_ledger.checkout(payload.model_dump())
    except HandoverError as exc:
        return _error(exc)
    return JSONResponse(
        status_code=201 if created else 200,
        content={"ok": True, "message": "已签入交接清单" if created else "交接号已存在，按原号续办",
                 "ticket": ticket, "created": created},
    )


@router.post("/recover")
def recover(payload: SidePayload) -> JSONResponse:
    try:
        result = handover_ledger.recover(payload.side)
    except HandoverError as exc:
        return _error(exc)
    return JSONResponse(content={"ok": True, **result})


@router.post("/{handover_no}/claim")
def claim(handover_no: str, payload: ClaimPayload) -> JSONResponse:
    try:
        ticket, already_held = handover_ledger.claim(
            handover_no, payload.side, payload.operator
        )
    except HandoverError as exc:
        return _error(exc)
    return JSONResponse(
        content={
            "ok": True,
            "message": "本端已持有该交接号，可直接续办" if already_held else "领取成功，本端可按原交接号办理",
            "ticket": ticket,
            "already_held": already_held,
        }
    )


@router.post("/{handover_no}/reconcile")
def reconcile(handover_no: str, payload: ReconcilePayload) -> JSONResponse:
    try:
        ticket = handover_ledger.reconcile(
            handover_no,
            payload.side,
            claimed_numbers=payload.claimed_numbers,
            missing_pages=payload.missing_pages,
            next_handler=payload.next_handler,
            note=payload.note,
        )
    except HandoverError as exc:
        return _error(exc)
    return JSONResponse(content={"ok": True, "message": "已核对已领取号、已知缺页与下一位补件人", "ticket": ticket})


@router.post("/{handover_no}/settle")
def settle(handover_no: str, payload: SidePayload) -> JSONResponse:
    try:
        ticket = handover_ledger.settle(handover_no, payload.side)
    except HandoverError as exc:
        return _error(exc)
    return JSONResponse(content={"ok": True, "message": "交班已结清", "ticket": ticket})
