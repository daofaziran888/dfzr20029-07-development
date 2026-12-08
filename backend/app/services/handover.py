"""跨模块交接清单（来源端 ↔ 预警端）。

业务背景：值班员在信息源列表按页续取（每页 200 条），第 2 页请求在途时
转去预警事件，旧分页链不能再发起第 3 页。离开来源页的瞬间，边界来源
（401 条数据、每页 200 时即第 201 号，第 2 页首行）由交接清单按“原交接号”
签出。来源端与预警端各自持有办理副本，任一侧先恢复都要能交付可实际领取
的部分；领取是独占的——一笔来源最终只能一岗持有；双侧恢复后核对已领取号、
已知缺页与下一位补件人，核对无误才能结清交班。

持久化复用仓库的 sqlite 文件，单独建 ``handover_ledger`` 表，避免改动
``modules`` 表中 20 个业务模块的种子契约。
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

from app.store import store

HANDOVER_TABLE = "handover_ledger"

# 模块 key 即地址段，也是交接岗位侧别：来源列表 /api/source、预警列表 /api/alert。
SIDES: dict[str, str] = {
    "source": "来源端",
    "alert": "预警端",
}
SIDE_ALIASES = {
    "source": "source",
    "sources": "source",
    "来源": "source",
    "来源端": "source",
    "信息源": "source",
    "alert": "alert",
    "alerts": "alert",
    "预警": "alert",
    "预警端": "alert",
    "预警事件": "alert",
}

# 仍在交班流程中的状态：已签出（等待领取）、已领取（某岗持有办理）。
ACTIVE_STATUSES = ("已签出", "已领取")
STATUS_CHECKED_OUT = "已签出"
STATUS_CLAIMED = "已领取"
STATUS_SETTLED = "已结清"


class HandoverError(Exception):
    """交接业务错误，路由层按 status_code 转成 HTTP 响应。"""

    def __init__(self, message: str, *, status_code: int = 400, ticket: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.ticket = ticket


class HandoverConflict(HandoverError):
    def __init__(self, message: str, ticket: dict[str, Any] | None = None):
        super().__init__(message, status_code=409, ticket=ticket)


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def normalize_side(side: str | None) -> str:
    if side is None:
        raise HandoverError("缺少岗位侧别 side（source=来源端，alert=预警端）")
    key = SIDE_ALIASES.get(str(side).strip())
    if key is None:
        raise HandoverError(f"未知交接岗位：{side}（只允许 source / alert）")
    return key


def derive_missing_pages(page: int, page_size: int, total: int, explicit: list[Any] | None) -> list[int]:
    if explicit:
        pages = sorted({int(p) for p in explicit if int(p) > page})
        return pages
    if total and page_size:
        last_page = (int(total) + int(page_size) - 1) // int(page_size)
        return [p for p in range(int(page) + 1, last_page + 1)]
    return []


class HandoverLedger:
    """交接清单的 durable 仓库；所有写操作走 BEGIN IMMEDIATE 事务。"""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else store.path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.execute(
                f"CREATE TABLE IF NOT EXISTS {HANDOVER_TABLE} ("
                "handover_no TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at TEXT NOT NULL)"
            )
            db.commit()

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    # ------------------------------------------------------------------ read
    def _all(self, db: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = db.execute(
            f"SELECT payload FROM {HANDOVER_TABLE} ORDER BY rowid"
        ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def list_tickets(
        self,
        *,
        side: str | None = None,
        status: str | None = None,
        handover_no: str | None = None,
        source_id: int | None = None,
    ) -> list[dict[str, Any]]:
        with closing(self.connect()) as db:
            tickets = self._all(db)
        if handover_no:
            tickets = [t for t in tickets if t.get("handover_no") == handover_no]
        if status:
            tickets = [t for t in tickets if t.get("status") == status]
        if source_id is not None:
            tickets = [t for t in tickets if int(t.get("source_id", -1)) == int(source_id)]
        if side:
            side_key = normalize_side(side)
            tickets = [
                t
                for t in tickets
                if t.get("holder_side") == side_key
                or side_key in (t.get("recovered_sides") or [])
            ]
        return tickets

    def get(self, handover_no: str) -> dict[str, Any] | None:
        with closing(self.connect()) as db:
            row = db.execute(
                f"SELECT payload FROM {HANDOVER_TABLE} WHERE handover_no = ?",
                (handover_no,),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def _get_locked(self, db: sqlite3.Connection, handover_no: str) -> dict[str, Any] | None:
        row = db.execute(
            f"SELECT payload FROM {HANDOVER_TABLE} WHERE handover_no = ?",
            (handover_no,),
        ).fetchone()
        return json.loads(row[0]) if row else None

    def active_for_source(self, source_module: str, source_id: int) -> dict[str, Any] | None:
        for ticket in self.list_tickets(source_id=int(source_id)):
            if ticket.get("source_module") == source_module and ticket.get("status") in ACTIVE_STATUSES:
                return ticket
        return None

    def active_for_event(self, event_no: str) -> dict[str, Any] | None:
        if not event_no:
            return None
        for ticket in self.list_tickets():
            if ticket.get("event_no") == event_no and ticket.get("status") in ACTIVE_STATUSES:
                return ticket
        return None

    # ----------------------------------------------------------------- write
    @staticmethod
    def _event(ticket: dict[str, Any], kind: str, side: str | None = None, detail: str = "") -> None:
        ticket.setdefault("events", []).append(
            {"at": now_text(), "type": kind, "side": side, "detail": detail}
        )

    def _upsert(self, db: sqlite3.Connection, ticket: dict[str, Any]) -> None:
        ticket["updated_at"] = now_text()
        db.execute(
            f"INSERT INTO {HANDOVER_TABLE} (handover_no, payload, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(handover_no) DO UPDATE SET payload = excluded.payload, "
            "updated_at = excluded.updated_at",
            (ticket["handover_no"], json.dumps(ticket, ensure_ascii=False), ticket["updated_at"]),
        )

    def _enrich_from_source(self, ticket: dict[str, Any]) -> None:
        """用来源模块里的真实记录补全名称/负责人/状态（迟到的第二页也能对上）。"""
        source_module = ticket.get("source_module", "source")
        source_id = int(ticket.get("source_id", 0))
        try:
            row = store.find(source_module, source_id)
        except Exception:  # 仓库不可用时交接清单本身仍可独立交付
            row = None
        if row:
            ticket.setdefault("source_name", row.get("源名称", ""))
            ticket.setdefault("source_owner", row.get("负责人", ""))
            ticket.setdefault("source_status", row.get("status", ""))
            if not ticket.get("next_handler"):
                ticket["next_handler"] = str(row.get("负责人") or "") or "待核对补件人"
            if not ticket.get("source_ref"):
                ticket["source_ref"] = f"SOURCE-{source_id:04d}"

    def checkout(self, payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """把一条来源登记到交接清单；同一来源的有效签出幂等返回原交接号。"""
        source_module = str(payload.get("source_module") or "source")
        if source_module not in SIDES and source_module != "source":
            raise HandoverError(f"交接来源模块必须是 source，收到 {source_module!r}")
        raw_source_id = payload.get("source_id")
        if raw_source_id is None or str(raw_source_id).strip() == "":
            raise HandoverError("签出交接必须提供 source_id（来源记录号）")
        source_id = int(raw_source_id)
        handover_no = str(payload.get("handover_no") or f"HJ-{source_id}").strip()

        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            existing = self._get_locked(db, handover_no)
            if existing is None:
                for candidate in self._all(db):
                    if (
                        candidate.get("source_module") == source_module
                        and int(candidate.get("source_id", -1)) == source_id
                        and candidate.get("status") in ACTIVE_STATUSES
                    ):
                        existing = candidate
                        handover_no = candidate["handover_no"]
                        break

            if existing is not None:
                changed = False
                for key in ("source_name", "source_owner", "source_status", "source_ref",
                            "event_no", "alert_id", "next_handler", "note"):
                    value = payload.get(key)
                    if value not in (None, "") and existing.get(key) != value:
                        existing[key] = value
                        changed = True
                if payload.get("filters") and not existing.get("filters"):
                    existing["filters"] = payload["filters"]
                    changed = True
                missing = derive_missing_pages(
                    int(existing.get("page") or payload.get("page") or 2),
                    int(existing.get("page_size") or payload.get("page_size") or 200),
                    int(existing.get("total") or payload.get("total") or 0),
                    payload.get("known_missing_pages"),
                )
                if missing and set(missing) != set(existing.get("known_missing_pages") or []):
                    existing["known_missing_pages"] = missing
                    changed = True
                if changed:
                    self._event(existing, "checkout-update", payload.get("side"),
                                "迟到页响应补全交接信息")
                    self._upsert(db, existing)
                return existing, False

            page = int(payload.get("page") or 2)
            page_size = int(payload.get("page_size") or 200)
            total = int(payload.get("total") or 0)
            ticket: dict[str, Any] = {
                "id": int(payload.get("id") or 0),
                "handover_no": handover_no,
                "source_module": source_module,
                "source_id": source_id,
                "source_ref": payload.get("source_ref") or f"SOURCE-{source_id:04d}",
                "source_name": payload.get("source_name") or "",
                "source_owner": payload.get("source_owner") or "",
                "source_status": payload.get("source_status") or "",
                "page": page,
                "page_size": page_size,
                "total": total,
                "filters": payload.get("filters") or {},
                "known_missing_pages": derive_missing_pages(
                    page, page_size, total, payload.get("known_missing_pages")
                ),
                "event_no": payload.get("event_no") or "",
                "alert_id": payload.get("alert_id"),
                "status": STATUS_CHECKED_OUT,
                "holder_side": None,
                "claimed_by": None,
                "claim_token": None,
                "claimed_at": None,
                "claimed_numbers": list(payload.get("claimed_numbers") or []),
                "recovered_sides": [],
                "reconciled_sides": [],
                "reconciled": False,
                "next_handler": payload.get("next_handler") or "待核对补件人",
                "note": payload.get("note") or "",
                "created_at": now_text(),
                "updated_at": now_text(),
                "events": [],
            }
            # 编号 id 取清单内最大序号 +1（handover_no 才是用户续办用的原交接号）。
            tickets = self._all(db)
            ticket["id"] = max((int(t.get("id", 0)) for t in tickets), default=0) + 1
            self._enrich_from_source(ticket)
            self._event(ticket, "checkout", payload.get("side") or "source",
                        f"来源 {source_id} 在第 {page} 页交接边界被签出")
            self._upsert(db, ticket)
            return ticket, True

    def claim(self, handover_no: str, side: str, operator: str | None = None) -> tuple[dict[str, Any], bool]:
        """按原交接号领取；独占，重复领取返回幂等结果，异岗领取冲突 409。"""
        side_key = normalize_side(side)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            ticket = self._get_locked(db, handover_no)
            if ticket is None:
                raise HandoverError(f"交接号 {handover_no} 不在交接清单中", status_code=404)
            if ticket.get("status") == STATUS_SETTLED:
                raise HandoverConflict(f"交接号 {handover_no} 已结清，不能再领取", ticket)
            holder = ticket.get("holder_side")
            if holder == side_key:
                return ticket, True
            if holder in SIDES:
                raise HandoverConflict(
                    f"交接号 {handover_no} 已由{SIDES[holder]}领取持有；"
                    "一笔来源最终只能一岗持有，请勿重复领取",
                    ticket,
                )
            ticket["status"] = STATUS_CLAIMED
            ticket["holder_side"] = side_key
            ticket["claimed_by"] = operator or SIDES[side_key]
            ticket["claim_token"] = uuid.uuid4().hex
            ticket["claimed_at"] = now_text()
            if side_key not in ticket.setdefault("recovered_sides", []):
                ticket["recovered_sides"].append(side_key)
            self._event(ticket, "claim", side_key,
                        f"{SIDES[side_key]}按原交接号 {handover_no}领取可办理部分")
            self._upsert(db, ticket)
            return ticket, False

    def recover(self, side: str) -> dict[str, Any]:
        """某一端恢复：立即交付本端持有的副本与当前可领取部分，不等待对端上线。"""
        side_key = normalize_side(side)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            tickets = self._all(db)
            touched = False
            for ticket in tickets:
                if side_key not in ticket.setdefault("recovered_sides", []):
                    ticket["recovered_sides"].append(side_key)
                    self._event(ticket, "recover", side_key,
                                f"{SIDES[side_key]}恢复办理副本")
                    self._upsert(db, ticket)
                    touched = True
            if not touched:
                db.commit()
        held = [t for t in tickets if t.get("holder_side") == side_key]
        claimable = [
            t for t in tickets
            if t.get("status") == STATUS_CHECKED_OUT and not t.get("holder_side")
        ]
        other_held = [
            t for t in tickets
            if t.get("holder_side") in SIDES and t.get("holder_side") != side_key
        ]
        return {
            "side": side_key,
            "side_label": SIDES[side_key],
            "recovered_at": now_text(),
            "held": held,
            "claimable": claimable,
            "other_held": other_held,
            "tickets": tickets,
            "message": (
                f"{SIDES[side_key]}已恢复：可立即领取 {len(claimable)} 件，"
                f"本端持有 {len(held)} 件；无需等待另一端上线。"
            ),
        }

    def reconcile(
        self,
        handover_no: str,
        side: str,
        *,
        claimed_numbers: list[Any] | None = None,
        missing_pages: list[Any] | None = None,
        next_handler: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """对端恢复后核对：合并已领取号、已知缺页与下一位补件人。"""
        side_key = normalize_side(side)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            ticket = self._get_locked(db, handover_no)
            if ticket is None:
                raise HandoverError(f"交接号 {handover_no} 不在交接清单中", status_code=404)
            before = {
                "claimed": list(ticket.get("claimed_numbers") or []),
                "missing": list(ticket.get("known_missing_pages") or []),
                "handler": ticket.get("next_handler"),
            }
            merged_claimed = list(ticket.get("claimed_numbers") or [])
            for value in claimed_numbers or []:
                if value is None or str(value).strip() == "":
                    continue
                token = value if isinstance(value, (int, str)) else str(value)
                if token not in merged_claimed:
                    merged_claimed.append(token)
            ticket["claimed_numbers"] = merged_claimed

            merged_missing = list(ticket.get("known_missing_pages") or [])
            for page in missing_pages or []:
                page_no = int(page)
                if page_no not in merged_missing:
                    merged_missing.append(page_no)
            ticket["known_missing_pages"] = sorted(merged_missing)

            if next_handler and str(next_handler).strip():
                ticket["next_handler"] = str(next_handler).strip()
            if note:
                ticket["note"] = (ticket.get("note") or "") + f" [{now_text()} {SIDES[side_key]}] {note}"

            sides = ticket.setdefault("reconciled_sides", [])
            if side_key not in sides:
                sides.append(side_key)
            ticket["reconciled"] = len(set(sides)) >= 2 or bool(ticket.get("holder_side") and side_key == ticket.get("holder_side") and claimed_numbers is not None)
            self._event(
                ticket, "reconcile", side_key,
                f"核对已领取号 {before['claimed']}→{merged_claimed}；"
                f"缺页 {before['missing']}→{ticket['known_missing_pages']}；"
                f"补件人 {before['handler']}→{ticket.get('next_handler')}",
            )
            self._upsert(db, ticket)
            return ticket

    def settle(self, handover_no: str, side: str) -> dict[str, Any]:
        """交班结清：只有当前持有岗可以结清，杜绝旧请求被丢弃后无法交班。"""
        side_key = normalize_side(side)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            ticket = self._get_locked(db, handover_no)
            if ticket is None:
                raise HandoverError(f"交接号 {handover_no} 不在交接清单中", status_code=404)
            if ticket.get("status") == STATUS_SETTLED:
                return ticket
            if ticket.get("holder_side") != side_key:
                holder = ticket.get("holder_side")
                label = SIDES.get(holder, "未领取") if holder else "无人持有"
                raise HandoverConflict(
                    f"交接号 {handover_no} 由{label}持有，{SIDES[side_key]}无权结清；"
                    "一笔来源最终只能一岗持有",
                    ticket,
                )
            ticket["status"] = STATUS_SETTLED
            ticket["settled_at"] = now_text()
            ticket["reconciled"] = True
            self._event(ticket, "settle", side_key, f"{SIDES[side_key]}核对无误，交班结清")
            self._upsert(db, ticket)
            return ticket

    # ------------------------------------------------------- 业务动作守护
    def source_action_blocked(self, source_id: int) -> str | None:
        """来源模块对 #source_id 执行流转动作前的独占持有校验。"""
        ticket = self.active_for_source("source", int(source_id))
        if not ticket:
            return None
        holder = ticket.get("holder_side")
        no = ticket.get("handover_no")
        if ticket.get("status") == STATUS_CLAIMED and holder in SIDES and holder != "source":
            return (
                f"信息源 {source_id} 已按交接号 {no} 由{SIDES[holder]}领取持有，"
                "一笔来源最终只能一岗持有；请按原交接号续办或先完成交接核对"
            )
        return None

    def alert_action_blocked(self, event_no: str) -> str | None:
        """预警模块对某事件执行流转动作前，校验其关联交接是否被来源端独占。"""
        ticket = self.active_for_event(str(event_no or ""))
        if not ticket:
            return None
        holder = ticket.get("holder_side")
        no = ticket.get("handover_no")
        if ticket.get("status") == STATUS_CLAIMED and holder in SIDES and holder != "alert":
            return (
                f"事件 {event_no} 关联的交接号 {no} 已由{SIDES[holder]}领取持有，"
                "请按原交接号与来源端核对后再办理"
            )
        return None


# 进程内单例：路由与领域服务共用同一份清单。
handover_ledger = HandoverLedger()
