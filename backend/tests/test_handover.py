"""跨模块交接清单测试：签出、独占领取、恢复交付、双侧核对与结清。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.handover import HandoverConflict, HandoverLedger


@pytest.fixture()
def ledger(tmp_path):
    return HandoverLedger(tmp_path / "handover.sqlite3")


@pytest.fixture()
def client(monkeypatch, tmp_path):
    """用临时清单替换路由与领域服务共用的单例，保证测试互不污染。"""
    fresh = HandoverLedger(tmp_path / "handover-api.sqlite3")
    import app.routers.handover as handover_router_mod
    import app.services.alert as alert_mod
    import app.services.source as source_mod

    monkeypatch.setattr(handover_router_mod, "handover_ledger", fresh)
    monkeypatch.setattr(source_mod, "handover_ledger", fresh)
    monkeypatch.setattr(alert_mod, "handover_ledger", fresh)
    return TestClient(app), fresh


class TestCheckout:
    def test_checkout_derives_original_no_and_missing_pages(self, ledger):
        ticket, created = ledger.checkout(
            {"source_id": 201, "page": 2, "page_size": 200, "total": 401,
             "filters": {"源类型": "社交媒体"}}
        )
        assert created is True
        assert ticket["handover_no"] == "HJ-201"
        assert ticket["status"] == "已签出"
        assert ticket["holder_side"] is None
        assert ticket["known_missing_pages"] == [3]
        assert ticket["filters"] == {"源类型": "社交媒体"}

    def test_checkout_is_idempotent_for_same_source(self, ledger):
        first, created_first = ledger.checkout({"source_id": 201, "total": 401})
        second, created_second = ledger.checkout({"source_id": 201, "total": 401})
        assert created_first is True
        assert created_second is False
        assert first["handover_no"] == second["handover_no"] == "HJ-201"
        assert len(ledger.list_tickets()) == 1

    def test_checkout_requires_source_id(self, ledger):
        with pytest.raises(Exception):
            ledger.checkout({"page": 2})


class TestExclusiveClaim:
    def test_first_side_claims_and_other_side_conflicts(self, ledger):
        ledger.checkout({"source_id": 201, "total": 401})
        ticket, already = ledger.claim("HJ-201", "alert", operator="值班员甲")
        assert already is False
        assert ticket["status"] == "已领取"
        assert ticket["holder_side"] == "alert"
        assert ticket["claimed_by"] == "值班员甲"

        again, already_held = ledger.claim("HJ-201", "alert")
        assert already_held is True
        assert again["holder_side"] == "alert"

        with pytest.raises(HandoverConflict) as exc:
            ledger.claim("HJ-201", "source")
        assert exc.value.status_code == 409
        assert "只能一岗持有" in exc.value.message

    def test_unknown_no_404(self, ledger):
        with pytest.raises(Exception) as exc:
            ledger.claim("HJ--999", "source")
        assert exc.value.status_code == 404


class TestRecovery:
    def test_recovering_side_delivers_claimable_without_waiting(self, ledger):
        ledger.checkout({"source_id": 201, "total": 401})
        # 预警端先恢复：立即拿到可领取部分，不等待来源端。
        recovered = ledger.recover("alert")
        assert recovered["side"] == "alert"
        assert [t["handover_no"] for t in recovered["claimable"]] == ["HJ-201"]
        assert recovered["held"] == []

        ledger.claim("HJ-201", "alert")
        # 来源端后恢复：看到对端持有，自己没有可领取的同一笔。
        source_recovery = ledger.recover("source")
        assert source_recovery["claimable"] == []
        assert [t["handover_no"] for t in source_recovery["other_held"]] == ["HJ-201"]
        assert ledger.get("HJ-201")["recovered_sides"] == ["alert", "source"]


class TestReconcileAndSettle:
    def test_reconcile_merges_claimed_missing_and_handler(self, ledger):
        ledger.checkout({"source_id": 201, "total": 401})
        ledger.claim("HJ-201", "source")

        ticket = ledger.reconcile(
            "HJ-201", "alert",
            claimed_numbers=["HJ-201", "HJ-202"],
            missing_pages=[3],
            next_handler="补件岗-周磊",
        )
        assert ticket["claimed_numbers"] == ["HJ-201", "HJ-202"]
        assert ticket["known_missing_pages"] == [3]
        assert ticket["next_handler"] == "补件岗-周磊"
        assert "alert" in ticket["reconciled_sides"]

        # 持有端再核对一次，合并去重。
        ticket = ledger.reconcile(
            "HJ-201", "source",
            claimed_numbers=["HJ-202"],
            missing_pages=[3, 4],
            next_handler="补件岗-周磊",
        )
        assert ticket["claimed_numbers"] == ["HJ-201", "HJ-202"]
        assert ticket["known_missing_pages"] == [3, 4]
        assert ticket["reconciled"] is True

    def test_only_holder_can_settle(self, ledger):
        ledger.checkout({"source_id": 201, "total": 401})
        ledger.claim("HJ-201", "alert")
        with pytest.raises(HandoverConflict):
            ledger.settle("HJ-201", "source")
        settled = ledger.settle("HJ-201", "alert")
        assert settled["status"] == "已结清"
        # 结清后不能再被领取。
        with pytest.raises(HandoverConflict):
            ledger.claim("HJ-201", "source")


class TestHandoverAPI:
    def test_full_api_flow_and_action_guards(self, client):
        http, fresh = client
        resp = http.post("/api/handover/checkout",
                         json={"source_id": 201, "page": 2, "total": 401})
        assert resp.status_code == 201
        assert resp.json()["ticket"]["handover_no"] == "HJ-201"

        resp = http.post("/api/handover/HJ-201/claim", json={"side": "alert"})
        assert resp.status_code == 200
        assert resp.json()["ticket"]["holder_side"] == "alert"

        # 异岗领取被拒。
        resp = http.post("/api/handover/HJ-201/claim", json={"side": "source"})
        assert resp.status_code == 409
        assert resp.json()["ok"] is False

        # 来源端对 201 的流转动作被独占守护拦截。
        resp = http.post("/api/source/201/actions", json={"action": "提交确认"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is False
        assert "HJ-201" in body["message"]

        # 恢复接口让来源端看到对端持有。
        resp = http.post("/api/handover/recover", json={"side": "source"})
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["other_held"]) == 1
        assert data["claimable"] == []

        # 核对 + 结清。
        resp = http.post("/api/handover/HJ-201/reconcile",
                         json={"side": "source", "missing_pages": [3],
                               "next_handler": "补件人-赵磊"})
        assert resp.status_code == 200
        assert resp.json()["ticket"]["next_handler"] == "补件人-赵磊"
        resp = http.post("/api/handover/HJ-201/settle", json={"side": "alert"})
        assert resp.status_code == 200
        assert resp.json()["ticket"]["status"] == "已结清"

    def test_recover_first_side_returns_claimable_over_http(self, client):
        http, _ = client
        http.post("/api/handover/checkout", json={"source_id": 305, "total": 500})
        resp = http.post("/api/handover/recover", json={"side": "source"})
        assert resp.status_code == 200
        nos = [t["handover_no"] for t in resp.json()["claimable"]]
        assert "HJ-305" in nos

    def test_alert_action_blocked_when_source_holds_linked_event(self, client):
        http, fresh = client
        # 造一条关联到种子预警事件 ALERT-20261201-002（alert id=2）的交接，
        # 并由来源端独占持有。
        fresh.checkout({"source_id": 402, "event_no": "ALERT-20261201-002"})
        fresh.claim("HJ-402", "source")
        resp = http.post("/api/alert/2/actions", json={"action": "提交确认"})
        body = resp.json()
        assert body["ok"] is False
        assert "HJ-402" in body["message"]
