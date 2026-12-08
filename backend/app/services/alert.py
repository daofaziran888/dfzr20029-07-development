"""预警事件领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.handover import handover_ledger


class AlertService(BaseModuleService):
    MODULE = "alert"
    ENTITY = "预警事件"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["事件编号", "舆情编号", "预警等级", "触发规则", "触发时间", "通知状态", "处理状态"]
    REQUIRED_FIELDS = ["事件编号", "舆情编号", "预警等级"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交预警事件": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _run_action(self, entry_id: int, action: str):
        # 预警事件列表与详情共用同一份事件编号；若该事件关联的交接号已被
        # 来源端独占持有，预警端的流转动作必须让位，按原交接号核对后续办。
        entry = self.get_entry(entry_id)
        if entry is not None:
            blocked = handover_ledger.alert_action_blocked(str(entry.get("事件编号") or ""))
            if blocked:
                return None, blocked
        return super()._run_action(entry_id, action)
