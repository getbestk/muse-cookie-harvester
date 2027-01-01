# Muse Cookie Harvester

[English](./README.md) | [简体中文](./README_CN.md)

[![CI](https://img.shields.io/badge/CI-pytest%20%2B%20ruff-blue)](./.github/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

面向 **Meta Muse (`https://muse.ai/`)** 的本地化批量登录（支持**密码直登 / 邮箱接码 / 密码+备用接码混合凭证**）与 Cookie 提取工具，内置多节点 **Mihomo** Sidecar 代理隔离池、**Patchright** 反检测浏览器自动化、单节点 + 全局双层风控熔断机制以及中英双语本地 Web 控制台。

> [!WARNING]
> **合规与免责声明**
> - 本项目**仅限用于个人自有账号的 Cookie 备份、自托管自动化研究与学习用途**。
> - 本项目**不包含**任何图形验证码破解、人机校验绕过或反风控攻击功能；遇到需要验证或受限的账号时会自动标记并跳过（支持账号所有者通过「人工辅助」自行手动完成验证）。
> - 使用者应自行遵守目标平台的服务条款及所在地区法律法规，合理控制并发与频率，切勿滥用。

---

## 核心特性

- **多节点隔离并发代理池（Mihomo Sidecar）**
  - 支持在 Web 控制台直接上传任意 Clash / Mihomo 订阅 `.yaml`（也可自动探测本机 FlClash / Clash Verge 常见配置目录），自动拉起独立的轻量 `mihomo` sidecar 为每个节点映射**独立本地端口**，完全不干扰日常系统代理。
  - 支持 **2~3 窗口并发**，调度器强制每个并发 Worker 独占不同出口节点，避免多窗口同 IP 并发关联。
  - 自动按出口节点地区匹配浏览器时区与语言，默认过滤流量信息行与 HK 节点，同时兼容「固定本地代理」和「外部代理列表」模式。
  - 跨平台支持（Windows / macOS / Linux），内置一键下载官方 `mihomo` 内核脚本与界面按钮。
- **反检测自适应登录（密码直登 + 混合接码 + 2FA 自动切邮箱）**
  - 基于 [Patchright](https://github.com/Kaliiiiiiiiii-Vinyzu/patchright-python) 驱动本机 Chrome / Edge / Chromium，每账号使用全新隔离上下文与拟人输入节奏。
  - 支持**纯接码**、**纯密码**与**密码 + 备用接码链接**三种凭证组合；主界面工具栏提供即时生效的「**策略：优先密码 / 策略：优先接码**」下拉切换器，支持自动点击 `Use password instead` / `Enter password instead` 或切回接码，遇密码后异地二次验证或可切邮箱的两步验证页（含 `Try another way` → `Email`）时自动接码完成，过期验证码支持自动刷新基线重发 1 次。
- **三级通用接码引擎（自动兼容未知新接码网站）**
  - **L1 极速 HTTP**：原生支持 XMmail HTML、通用 JSON、`/a/<token>` SPA（自动解析 `/api/v1/code/<token>?format=json`）及 `tempmail.plus`；直连优先，网络不通时自动回退至当前代理节点。
  - **L2 无头浏览器渲染 + XHR 自动嗅探**：遇到未适配的未知 JS SPA 接码站时，按需启动无头浏览器监听页面 JSON XHR 响应与渲染 DOM（自动跳过纯须知弹窗与刷新，**遇到人机验证/鉴权墙立即中止，绝不绕过**）。
  - **L3 域名规则自动学习与复用**：捕获到有效 JSON 接口后自动泛化 `{email}` / `{token}` 模板并做纯 HTTP 重放校验，落盘至本地 SQLite，后续同域名账号秒切回极速 HTTP；接口改版时自动失效重学。控制台提供「**🧪 测试接码**」弹窗一键验证新链接与管理已学规则。
  - 支持**登录前邮箱预检**：自动识别邮箱内已有的 Meta 人机验证 / 30 天申诉、封禁通知或失效邮箱别名，直接跳过不消耗代理节点信誉。
- **精细异常分类、双层风控熔断与有头人工辅助**
  - 自动区分 `success`、`need_verify`、`need_2fa`、`wrong_password`、`invalid_or_banned`、`mail_timeout`、`proxy_error`、`unknown_error`，非成功项均自动留存页面截图便于排查；遇到 `Add card` 绑卡提示或登录后 Meta Checkpoint（`checkpoint_required`）自动标记 `need_verify`，云端工作区禁用（`vm_state=DISABLED`）自动标记 `invalid_or_banned`。
  - **自动重试与熔断**：代理/网络异常自动换节点重试；单节点连续触发风控自动进入冷却期；全局跨节点连续触发风控自动熔断暂停整个任务（`wrong_password`、`need_2fa` 与账号本身封禁不计入风控熔断）。
  - **有头人工辅助模式**：针对 `need_verify` 等异常账号，可在 Web 界面一键弹窗人工完成验证（自动预填邮箱与密码，并在 Meta Checkpoint 未通过前保持窗口不提前关闭），验证通过并确认 `/api/session` 分配有效工作区后自动提取保存完整 Cookie。
- **严格 Cookie 复检、按需勾选导出与 `muse2api` 对接**
  - 通过 `GET https://muse.ai/api/session` 严格校验会话状态（自动过滤 `checkpoint_required`、`unavailable` 与 `vm_state=DISABLED`），失效账号可一键回队重登。
  - 导出与 `muse2api` 推送**默认严格仅包含「成功且 Cookie 有效」的账号**，并支持在主列表或「导出与推送」页内联勾选指定账号导出/推送；支持 `muse2api` 批量格式（`email | hatch_sess=...`）、Cookie Header、完整 JSON 以及可直接重导的动态列失败清单。
- **SQLite 持久化与本地敏感数据隔离**
  - 支持多 `.txt` 批量上传与文本粘贴导入，自动按邮箱去重、断点续传；所有数据库、Cookie、截图与临时代理配置均落在 `.gitignore` 排除的 `data/` 目录中。

---

## 界面预览

![任务与账号管理面板](./docs/images/dashboard.png)

![多节点代理池与延迟测速](./docs/images/proxies.png)

---

## 快速开始

### 环境要求
- Python **3.12+** 与 [uv](https://docs.astral.sh/uv/)
- 本机已安装 Google Chrome / Microsoft Edge，或运行 `uv run patchright install chromium`

### 1. 克隆并安装依赖
```bash
git clone https://github.com/getbestk/muse-cookie-harvester.git
cd muse-cookie-harvester
uv sync
```

### 2. 下载 Mihomo 内核（多节点并发模式需要）
```bash
uv run python -m muse_harvester.download_mihomo
```
*(也可以直接启动 Web 控制台后，在「代理节点池」页点击「一键下载 Mihomo」；若仅使用固定代理或外部代理列表，可跳过此步。)*

### 3. 启动本地 Web 控制台
```bash
uv run python run.py
```
浏览器将自动打开 `http://127.0.0.1:8765`（支持 `--host`、`--port`、`--no-browser`；传入 `--demo` 可启动全脱敏模拟演示模式，方便录制演示视频而不暴露真实账号与节点）。

---

## 账号导入格式

参考 [examples/accounts.example.txt](./examples/accounts.example.txt)。支持 `----`（2 个及以上短横线）、`:`、`|`、Tab 分隔，兼容带中文标签前缀（如 `账号：`、`密码：`、`备用验证码网址：`）的行，空行、说明文字与尾列 `【...】` 教程块会自动忽略；同邮箱二次导入时会自动合并补全缺失凭证：

```text
user1@example.com----https://mail.example.com/api/mail/demo-uuid-0001
user2@example.org----MyPass#2026!
user2b@example.org:MyPass#2026!
账号：user3@example.net----密码：MyPass#2026!----备用验证码网址(仅二次校验备用)：https://mail.example.com/a/user3@example.net
# 可选携带已有 Cookie JSON（导入时勾选“导入旧 Cookie”即可先批量复检有效性）：
user4@example.net----https://mail.example.com/api/mail/demo-uuid-0004----[{"name":"hatch_sess","value":"...","domain":".muse.ai"}]
```

---

## 架构文档

- 领域术语表：[CONTEXT.md](./CONTEXT.md)
- 架构决策记录（ADR）：
  - [ADR-0001：混合凭证、自适应密码登录与 SPA 接码](./docs/adr/0001-hybrid-credentials-and-adaptive-login.md)
  - [ADR-0002：区分邮箱二次验证与外部 2FA 及验证码单次重发](./docs/adr/0002-email-challenge-vs-external-2fa.md)
  - [ADR-0003：三级通用接码引擎（XHR 自动嗅探与域名规则复用）](./docs/adr/0003-tiered-universal-mailbox-resolver.md)

## 开发与测试

```bash
uv sync --dev
uv run ruff check src tests
uv run pytest -v
```

## 开源协议

[MIT](./LICENSE)
