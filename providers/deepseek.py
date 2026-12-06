"""DeepSeek 官方余额查询。

接口: GET https://api.deepseek.com/user/balance
认证: Authorization: Bearer <API_KEY>
参考: https://api-docs.deepseek.com/zh-cn/api/get-user-balance/
"""
import json
import urllib.error
import urllib.request

from .base import BalanceEntry, BalanceResult, BaseProvider


class DeepSeekProvider(BaseProvider):
    name = "DeepSeek"

    def __init__(self, config: dict):
        super().__init__(config)
        self.base_url = config.get("base_url", "https://api.deepseek.com").rstrip("/")

    def fetch_balance(self) -> BalanceResult:
        url = f"{self.base_url}/user/balance"
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return BalanceResult(ok=False, name=self.name, error=self._http_error(e))
        except urllib.error.URLError as e:
            return BalanceResult(ok=False, name=self.name, error=f"网络错误: {e.reason}")
        except Exception as e:  # 含 JSON 解析失败等
            return BalanceResult(ok=False, name=self.name, error=f"请求失败: {e}")

        entries = [
            BalanceEntry(
                currency=str(info.get("currency", "")),
                total=str(info.get("total_balance", "")),
                granted=str(info.get("granted_balance", "")),
                topped_up=str(info.get("topped_up_balance", "")),
            )
            for info in data.get("balance_infos", [])
        ]
        if not entries:
            return BalanceResult(ok=False, name=self.name, error=f"返回数据异常: {data}")

        return BalanceResult(ok=True, name=self.name, entries=entries)

    @staticmethod
    def _http_error(e: urllib.error.HTTPError) -> str:
        if e.code == 401:
            return "密钥无效 (401 Unauthorized)"
        if e.code == 403:
            return "无权限 (403 Forbidden)"
        if e.code == 429:
            return "请求过于频繁 (429 Too Many Requests)"
        return f"HTTP 错误 ({e.code})"
