"""Provider 抽象层。"""
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import List, Optional


def net_error(reason) -> str:
    """把 urllib 网络错误原因归类成简短提示。"""
    r = str(reason)
    low = r.lower()
    if "timed out" in low or "timeout" in low:
        return "连接超时"
    if "getaddrinfo" in r or "name resolution" in low or "name or service" in low:
        return "域名解析失败"
    if "refused" in low or "10061" in r or "10054" in r:
        return "连接被拒绝"
    if "ssl" in low or "certificate" in low:
        return "SSL 证书错误"
    return "网络错误"


def urlopen_retry(req, retries=3, timeout=30):
    """带重试的 urlopen。

    依次尝试两种通道，每种重试 retries 次：
      1. 系统默认（跟随系统代理）
      2. 直连（强制不走代理）
    代理软件没开但系统代理还开着时，第 1 通道会「连接被拒绝」，
    自动回退到直连，保证两种场景都能正常工作。
    HTTP 错误（401/403/429 等）说明服务器已响应，不重试。
    """
    openers = (
        urllib.request.build_opener(),                                  # 跟随系统代理
        urllib.request.build_opener(urllib.request.ProxyHandler({})),   # 直连
    )
    last_exc = None
    for opener in openers:
        for i in range(retries):
            try:
                return opener.open(req, timeout=timeout)
            except urllib.error.HTTPError:
                raise
            except (urllib.error.URLError, OSError) as e:
                last_exc = e
                if i < retries - 1:
                    time.sleep(1 + i)
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("无法建立连接")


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
