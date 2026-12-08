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
| 右键 | 菜单顶部为供应商开关与开机自启开关（勾选项带 ✓，未勾选无标记），点击后菜单原位重开可连续点选；其后为立即刷新 / 修改 API Key / 设置告警阈值 / 退出 |
| — | 最小化到托盘（后台运行） |
| 托盘图标 | 左键单击恢复窗口 / 右键菜单 |
| ✕ | 关闭并退出 |

## 开机自启动（打包为 exe）

可选做法：把脚本打包成独立 exe，双击即用、不依赖 Python，并可开机自启。

1. 双击 `build.bat`（或命令行运行），一键完成：生成图标 → 打包 → 复制 exe 到根目录 → 清理中间产物。脚本会自动安装 PyInstaller（若缺失），并优先使用 `py -3.10`（避免 MSYS2 Python 的证书/打包问题）。

2. 产物为 **目录分发（onedir）**：项目根目录出现 `token-scan.exe` 和 `_internal/` 依赖目录，两者必须放在一起，与 `config.json` 同级共享配置。
   > 之所以不用单文件（onefile）：onefile 每次启动都要把运行时解压到 `%TEMP%`，在临时目录受限/磁盘紧张/杀软拦截的环境会报 `could not create temporary directory`。onedir 不做临时解压，启动更快、更稳、更不容易被杀软误报。
3. 运行 exe 后，右键 → 配置区「开机自启」即可开启；登录后自动启动；再点一次关闭。
   > 开启时会弹出 **UAC 授权窗口（用户账户控制），点击「是」即可**——这是正常软件的标准提权流程（写入开机启动项需要授权）。
   > 若所有自动通道均被安全软件拦截（极少数情况），程序会生成 `_autostart_setup.bat` 并弹窗提示，双击运行一次即可。
4. exe 模式的配置、错误日志都落在 exe 所在目录，与脚本模式共享 `config.json`；升级时只需替换 `token-scan.exe` 与 `_internal/`，`config.json` 保留即可。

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
├── config.json          # 运行时生成（含 API Key，勿提交）
├── tray.py              # 系统托盘（零依赖，ctypes）
├── autostart.py         # 开机自启（注册表）
├── make_icon.py         # 生成图标
├── build.spec           # PyInstaller 打包配置
├── build.bat            # 一键打包脚本（双击运行）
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
