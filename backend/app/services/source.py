"""信息源管理领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.handover import handover_ledger


class SourceService(BaseModuleService):
    MODULE = "source"
    ENTITY = "信息源"
    OPERATION_TERM = "提交确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["源名称", "源类型", "URL", "采集频率", "负责人", "是否启用", "备注"]
    REQUIRED_FIELDS = ["源名称", "源类型", "URL"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交确认": "待确认", "提交信息源": "已确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _run_action(self, entry_id: int, action: str):
        # 跨模块交接：该来源若已被预警端按交接号独占持有，来源端不得再办理，
        # 保证一笔来源最终只能一岗持有；未签出/本端持有/无交接时走原流程。
        blocked = handover_ledger.source_action_blocked(entry_id)
        if blocked:
            return None, blocked
        return super()._run_action(entry_id, action)
