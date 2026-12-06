"""Provider 抽象层。"""
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class BalanceEntry:
    """单条余额记录（按币种）。"""
    currency: str = ""
    total: str = ""          # 主数值（DeepSeek 余额）
    granted: str = ""        # 未过期赠金
    topped_up: str = ""      # 充值余额
    display: str = ""        # 自定义显示文本（BigModel 用「已用/总额」），优先于 currency+total


@dataclass
class BalanceResult:
    """一次查询的统一返回结构。"""
    ok: bool
    name: str
    entries: List[BalanceEntry] = field(default_factory=list)
    error: Optional[str] = None


class BaseProvider:
    """所有平台 Provider 的基类。"""

    name = "provider"

    def __init__(self, config: dict):
        self.config = config
        self.name = config.get("name", self.name)
        self.api_key = config.get("api_key", "")

    def fetch_balance(self) -> BalanceResult:
        raise NotImplementedError
