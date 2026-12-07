"""Kimi 开放平台（Moonshot API）余额查询。

接口: GET {base_url}/v1/users/me/balance
认证: Authorization: Bearer <API_KEY>
返回: data.available_balance（可用余额）/ voucher_balance / cash_balance
参考: https://platform.moonshot.cn/docs/api/balance
"""
import json
import urllib.error
import urllib.request

from .base import BalanceEntry, BalanceResult, BaseProvider, net_error, urlopen_retry


class KimiProvider(BaseProvider):
    name = "Kimi"

    def __init__(self, config: dict):
        super().__init__(config)
        self.base_url = config.get("base_url", "https://api.moonshot.cn").rstrip("/")

    def fetch_balance(self) -> BalanceResult:
        url = f"{self.base_url}/v1/users/me/balance"
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Accept": "application/json",
            },
        )
        try:
            with urlopen_retry(req) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return BalanceResult(ok=False, name=self.name, error=self._http_error(e))
        except urllib.error.URLError as e:
            return BalanceResult(ok=False, name=self.name, error=net_error(e.reason))
        except Exception:
            return BalanceResult(ok=False, name=self.name, error="请求失败")

        if not isinstance(data, dict):
            return BalanceResult(ok=False, name=self.name, error="返回数据异常")

        # 余额字段可能在 data 下，也可能直接平铺
        bal = data.get("data")
        if not isinstance(bal, dict):
            bal = data
        available = bal.get("available_balance")
        if available is None:
            return BalanceResult(ok=False, name=self.name, error="未找到余额")

        try:
            total = f"{float(available):.2f}"
        except (TypeError, ValueError):
            total = str(available)

        entry = BalanceEntry(currency="CNY", total=total)
        return BalanceResult(ok=True, name=self.name, entries=[entry])

    @staticmethod
    def _http_error(e: urllib.error.HTTPError) -> str:
        if e.code == 401:
            return "密钥无效"
        if e.code == 403:
            return "无权限"
        if e.code == 429:
            return "请求过于频繁"
        return f"HTTP 错误 {e.code}"
