# 余额监控悬浮窗（DeepSeek + 智谱 + Kimi）

Windows 桌面上的余额监控小工具：始终置顶的半透明悬浮窗，定时查询 DeepSeek 余额、BigModel（智谱）积分、Kimi 余额，余额过低时余额数字变为橙色告警。

## 运行

环境要求：Windows + Python 3（已测 3.10）。**零第三方依赖**，无需 `pip install`。

```powershell
python main.py
```

首次运行会弹出对话框让你输入各供应商的 API Key（存在本地 `config.json`，明文保存，请勿外传该文件）。

## 使用说明

| 操作 | 说明 |
|---|---|
| 拖动窗口 | 按住窗口任意位置拖动 |
| 双击 | 立即刷新 |
| 右键 | 菜单顶部为供应商开关（✓ 显示 / ○ 隐藏），点击后菜单原位重开可连续点选；其后为立即刷新 / 修改 API Key / 设置告警阈值 / 退出 |
| — | 最小化到托盘（后台运行） |
| 托盘图标 | 左键单击恢复窗口 / 右键菜单 |
| ✕ | 关闭并退出 |

## 配置 `config.json`

| 字段 | 默认 | 说明 |
|---|---|---|
| `refresh_interval_seconds` | `300` | 刷新间隔（秒），即 5 分钟 |
| `low_balance_threshold` | `5.0` | 余额低于该值（元）时余额数字变为橙色 |
| `providers[].enabled` | `true` | 是否显示该供应商（右键菜单「供应商显示」可切换；切换后等下一轮定时刷新生效，或手动「立即刷新」） |
| `providers[].api_key` | `""` | 各供应商 API Key（DeepSeek / BigModel / Kimi） |
| `providers[].base_url` | 见接口说明 | 接口根地址 |

## 接口说明

- DeepSeek：`GET https://api.deepseek.com/user/balance`，认证头 `Authorization: Bearer <API_KEY>`。
  返回 `balance_infos`（CNY/USD 的 `total_balance` / `granted_balance` / `topped_up_balance`）。
  参考：[DeepSeek 官方文档](https://api-docs.deepseek.com/zh-cn/api/get-user-balance/)
- BigModel（智谱）：`GET https://open.bigmodel.cn/api/monitor/usage/quota/limit`，
  认证头 `Authorization: <API_KEY>`（裸 key，不带 `Bearer` 前缀）。
  返回 `data.limits[]` 中的 `CREDIT_LIMIT` 条目：`currentValue` 为已用积分、`usage` 为总积分。
- Kimi（开放平台）：`GET https://api.moonshot.cn/v1/users/me/balance`，
  认证头 `Authorization: Bearer <API_KEY>`。
  返回 `data.available_balance`（可用余额，单位 CNY）。

## 目录结构

```
token_scan/
├── main.py              # 悬浮窗 + 轮询 + 告警
├── config.json          # 运行时生成
└── providers/
    ├── base.py          # BaseProvider 抽象
    ├── deepseek.py      # DeepSeekProvider
    ├── bigmodel.py      # BigModelProvider（智谱积分）
    └── kimi.py          # KimiProvider（Kimi 开放平台余额）
```

## 扩展新平台

1. 在 `providers/` 下新增一个继承 `BaseProvider` 的类，实现 `fetch_balance()`；
2. 在 `main.py` 的 `build_providers()` 里加一行 `elif ptype == "...": ...`；
3. 在 `config.json` 的 `providers` 里追加一段配置即可，主体代码无需改动。
