"""尚未接入完整自动闭环的模块占位。"""
from dataclasses import dataclass

from garden_pilot.sp.engine.daily_flow.contracts import EvidenceLevel, ModuleResult, ModuleStatus


@dataclass
class UnavailableModule:
    module_id: str
    title: str
    order: int
    evidence_level: EvidenceLevel = EvidenceLevel.PLANNED
    config_key: str = ''

    def __post_init__(self):
        if not self.config_key:
            self.config_key = self.title

    def run(self, task, lease, gateway) -> ModuleResult:
        return ModuleResult(
            module_id=self.module_id,
            title=self.title,
            status=ModuleStatus.NOT_IMPLEMENTED,
            evidence_level=self.evidence_level,
            note='尚未完成自动导航、执行、核验和返回闭环，禁止自动输入。',
        )
