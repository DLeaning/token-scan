"""BigModel（智谱）积分额度查询。

接口: GET {base_url}/api/monitor/usage/quota/limit
认证: Authorization: <API_KEY>（裸 key，不带 Bearer 前缀）
返回 data.limits[]，其中 CREDIT_LIMIT 条目：
  usage        -> 总积分
  currentValue -> 已使用积分
  remaining    -> 剩余积分
参考: https://github.com/focksor/pi-glm-quota
"""
import json
import urllib.error
import urllib.request

from .base import BalanceEntry, BalanceResult, BaseProvider, net_error, urlopen_retry


def _fmt_num(v) -> str:
    """把数字整理成整洁字符串（去掉多余的 .0）。"""
    try:
        f = float(v)
        if f.is_integer():
            return str(int(f))
        return f"{f:.2f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return str(v)


def _as_float(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


class BigModelProvider(BaseProvider):
    name = "BigModel"

    def __init__(self, config: dict):
        super().__init__(config)
        self.base_url = config.get("base_url", "https://open.bigmodel.cn").rstrip("/")

    def fetch_balance(self) -> BalanceResult:
        url = f"{self.base_url}/api/monitor/usage/quota/limit"
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": self.api_key,  # 裸 key，不带 Bearer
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
        except Exception as e:
            return BalanceResult(ok=False, name=self.name, error="请求失败")

        if not isinstance(data, dict):
            return BalanceResult(ok=False, name=self.name, error="返回数据异常")

        # BigModel 用 JSON body 返回业务错误（HTTP 200 但 code!=200 / success=false）
        if data.get("success") is False or data.get("code", 200) != 200:
            return BalanceResult(ok=False, name=self.name, error=data.get("msg") or "查询失败")

        limits = (data.get("data") or {}).get("limits") or []
        credits = [l for l in limits if l.get("type") == "CREDIT_LIMIT"]
        if not credits:
            return BalanceResult(
                ok=False, name=self.name, error="未找到积分额度"
            )

        # unit=3 → 小时维度（5 小时池），unit=6 → 周维度（周池）
        # 每行一个池：「标签 已用/总额」，5 小时池在上；\n 分隔供 UI 上下排布
        def _pool_label(l: dict) -> str:
            unit = l.get("unit")
            if unit == 3:
                return f"{_fmt_num(l.get('number')) or 5}h"
            if unit == 6:
                return "周"
            return f"池{unit}"

        pools = []
        for l in sorted(credits, key=lambda x: _as_float(x.get("unit"))):
            used = _fmt_num(l.get("currentValue"))
            total = _fmt_num(l.get("usage"))
            pools.append(f"{_pool_label(l)}  {used}/{total}")
        display = "\n".join(pools)

        entry = BalanceEntry(currency="积分", total="", display=display)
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
