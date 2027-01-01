let currentSettings = {};
let accountsCache = [];
let exportAccountsCache = [];
let lastOrchestrator = null;
let lastProxySummary = null;
let selectedIds = new Set();
let searchTimer = null;

const I18N = {
  zh: {
    "tab.accounts": "账号与任务",
    "tab.proxies": "代理节点池",
    "tab.export": "导出与推送",
    "tab.settings": "风控与设置",
    "state.idle": "空闲",
    "state.running": "运行中",
    "state.paused": "已暂停",
    "state.circuit_broken": "已风控熔断",
    "state.stopping": "正在停止...",
    "proxy.loading": "代理初始化中...",
    "circuit.title": "⚡ 已触发全局风控熔断暂停：",
    "circuit.resume": "解除熔断并继续",
    "stat.total": "账号总数",
    "stat.pending": "待处理",
    "stat.success": "成功提取",
    "stat.verify": "需验证 / 2FA",
    "stat.banned": "失效 / 被封",
    "stat.wrongPwd": "密码错误",
    "stat.transient": "超时 / 代理异常",
    "card.workers": "任务控制与并发 Worker 状态",
    "card.logs": "实时运行日志",
    "card.proxies": "多节点 Mihomo Sidecar 代理池",
    "card.exportLocal": "本地多格式导出",
    "card.pushM2a": "一键推送至 muse2api 账号池 (Admin API)",
    "card.exportPick": "勾选要导出/推送的账号（与账号列表勾选同步）",
    "card.settings": "并发、防风控与代理设置",
    "btn.start": "▶ 开始处理待跑账号",
    "btn.pause": "⏸ 暂停",
    "btn.resume": "▶ 继续",
    "btn.stop": "⏹ 停止",
    "btn.import": "📥 导入账号",
    "btn.mailTest": "🧪 测试接码",
    "btn.runMailTest": "▶ 测试接码",
    "btn.clearMailRules": "清空全部规则",
    "btn.validate": "🔍 复检 Cookie",
    "btn.validateRequeue": "🔄 复检并回队失效号",
    "btn.refresh": "刷新",
    "btn.retryTransient": "🔁 重试超时与网络异常",
    "btn.retrySelected": "🔁 重置所选",
    "btn.runSelected": "▶ 仅运行所选",
    "btn.exportSelected": "⬇ 导出所选",
    "btn.deleteSelected": "🗑 删除所选",
    "btn.selectValid": "☑ 全选成功且有效",
    "btn.clearSelect": "☐ 清空勾选",
    "btn.clear": "清屏",
    "btn.uploadYaml": "📄 上传 Clash YAML",
    "btn.downloadMihomo": "⬇ 一键下载 Mihomo",
    "btn.testAll": "⚡ 全部测速",
    "btn.testEnabled": "⚡ 仅测已启用",
    "btn.reloadProxy": "🔄 重载代理池",
    "btn.expM2a": "⬇ 导出 muse2api 批量格式 (email | hatch_sess=...)",
    "btn.expJson": "⬇ 导出完整 JSON (含 raw_cookies)",
    "btn.expHeader": "⬇ 导出 Cookie Header (email----cookie)",
    "btn.expFailed": "⬇ 导出异常/失败清单",
    "btn.pushM2a": "🚀 推送成功且有效账号至 muse2api",
    "btn.pushM2aSelected": "🚀 推送所选账号至 muse2api",
    "exp.scopeAll": "导出/推送范围：全部符合条件",
    "exp.scopeSelected": "导出/推送范围：仅所选勾选账号",
    "exp.validOnly": "仅成功且 Cookie 有效",
    "btn.save": "💾 保存设置",
    "btn.cancel": "取消",
    "btn.confirmImport": "确认导入",
    "filter.all": "全部状态",
    "search.placeholder": "搜索邮箱 / 原因 / 来源文件...",
    "th.email": "邮箱账号",
    "th.credential": "凭证",
    "th.status": "状态",
    "th.valid": "Cookie 有效性",
    "th.node": "最近节点",
    "th.reason": "详情 / 失败原因",
    "th.source": "来源",
    "th.actions": "操作",
    "th.enabled": "启用",
    "th.nodeName": "节点名称",
    "th.proto": "协议",
    "th.region": "地区",
    "th.port": "本地端口",
    "th.latency": "muse.ai 延迟",
    "th.risk": "风控次数 / 冷却",
    "th.used": "使用次数",
    "status.pending": "待处理",
    "status.running": "登录中",
    "status.success": "成功",
    "status.need_verify": "需验证",
    "status.need_2fa": "需2FA",
    "status.wrong_password": "密码错误",
    "status.invalid_or_banned": "失效/被封",
    "status.mail_timeout": "接码超时",
    "status.proxy_error": "代理异常",
    "status.unknown_error": "未知异常",
    "cred.hybrid": "密码+接码",
    "cred.password": "密码",
    "cred.mail": "接码",
    "cred.none": "无凭证",
    "set.concurrency": "并发浏览器窗口数 (推荐 2~3，每窗口独立节点)",
    "set.delayMin": "单账号最小随机间隔 (秒)",
    "set.delayMax": "单账号最大随机间隔 (秒)",
    "set.mailTimeout": "接码轮询超时 (秒)",
    "set.browser": "浏览器内核通道",
    "set.headless": "无头模式运行（关闭=有头显示窗口，风控更低）",
    "set.proxyRetry": "代理异常自动换节点重试次数",
    "set.nodeThreshold": "单节点连续风控冷却阈值 (次)",
    "set.nodeCooldown": "单节点风控冷却时长 (秒)",
    "set.globalThreshold": "全局跨节点连续风控熔断阈值 (次)",
    "set.precheck": "登录前预检邮箱，发现 Meta 验证/封禁邮件直接跳过",
    "set.hybridPref": "混合凭证优先登录方式 (同时含密码 + 接码链接时)",
    "set.hybridPrefPwd": "优先密码直登（二次校验自动接码）",
    "set.hybridPrefMail": "优先邮箱接码（无码入口时回退密码）",
    "quick.pwdFirst": "策略：优先密码",
    "quick.mailFirst": "策略：优先接码",
    "set.excludeHk": "默认禁用香港 (HK) 节点",
    "set.proxyMode": "代理模式",
    "set.clashPath": "Clash/Mihomo 订阅 YAML 路径 (留空自动探测或使用已上传文件)",
    "set.clashPathPh": "留空自动探测本机 Clash/FlClash 配置或使用已上传 YAML",
    "set.fixedProxy": "固定本地代理地址 (fixed 模式)",
    "set.basePort": "Mihomo 本地起始端口",
    "set.customList": "自定义外部代理列表 (custom_list 模式，每行一个：ip:port / ip:port:user:pass / socks5://...)",
    "modal.importTitle": "导入 Muse 账号",
    "modal.importFiles": "方式 1：选择一个或多个 .txt 文件（支持 接码URL / 密码 / 密码+接码URL 及带「账号：/密码：」前缀格式，同邮箱自动合并补全）",
    "modal.importText": "方式 2：直接粘贴文本（支持 邮箱----接码URL / 邮箱----密码 / 邮箱----密码----接码URL / 邮箱:密码）",
    "modal.importExisting": "如果文件第 3 列已包含旧 Cookie JSON，先直接导入以便批量复检有效性（不勾选则全部设为待重新登录）",
    "modal.mailTestTitle": "🧪 通用接码测试器 & 已学站点规则",
    "modal.mailTestUrl": "接码链接 (Mailbox Link)",
    "modal.mailTestEmail": "对应邮箱（可选，留空自动从链接提取）",
    "modal.mailTestBrowser": "未知 SPA 自动启用无头浏览器 + XHR 嗅探 (L2)",
    "modal.mailRulesTitle": "已自动学习的接码域名规则（重启保留）",
    "th.ruleHost": "域名",
    "th.ruleMode": "模式",
    "th.ruleTpl": "学到的接口模板",
    "msg.noRules": "暂无已学域名规则（遇到未知 SPA 接码站时会自动学习并缓存）",
    "act.delete": "删除",
    "msg.noWorkers": "当前无活跃 Worker。点击「开始处理待跑账号」启动并发任务。",
    "msg.validating": "正在批量复检 Cookie...",
    "msg.noAccounts": "暂无账号，请点击上方「导入账号」上传 TXT 文件。",
    "msg.noProxies": "未加载到代理节点，请上传 Clash YAML 或检查设置后重载。",
    "act.assist": "人工辅助",
    "act.detail": "详情",
    "act.shot": "截图",
    "act.test": "测速",
    "detail.password": "登录密码（本地脱敏存储，按需查看）",
    "detail.mailUrl": "接码链接 (Mailbox Link)",
    "detail.show": "显示",
    "detail.hide": "隐藏",
    "detail.copy": "复制",
    "detail.open": "打开",
    "detail.copied": "已复制到剪贴板",
    "valid.ok": "有效",
    "valid.bad": "已失效",
    "valid.none": "未复检",
    "lat.untested": "未测",
    "lat.fail": "不可达",
  },
  en: {
    "tab.accounts": "Accounts & Run",
    "tab.proxies": "Proxy Pool",
    "tab.export": "Export & Push",
    "tab.settings": "Risk & Settings",
    "state.idle": "Idle",
    "state.running": "Running",
    "state.paused": "Paused",
    "state.circuit_broken": "Circuit Broken",
    "state.stopping": "Stopping...",
    "proxy.loading": "Initializing proxies...",
    "circuit.title": "⚡ Global risk circuit breaker triggered:",
    "circuit.resume": "Reset & Resume",
    "stat.total": "Total Accounts",
    "stat.pending": "Pending",
    "stat.success": "Harvested",
    "stat.verify": "Verify / 2FA",
    "stat.banned": "Invalid / Banned",
    "stat.wrongPwd": "Wrong Password",
    "stat.transient": "Timeout / Proxy Err",
    "card.workers": "Batch Control & Concurrent Workers",
    "card.logs": "Live Event Log",
    "card.proxies": "Multi-Node Mihomo Sidecar Proxy Pool",
    "card.exportLocal": "Local Multi-Format Export",
    "card.pushM2a": "Push to muse2api Pool (Admin API)",
    "card.exportPick": "Select Accounts to Export / Push (synced with Accounts tab)",
    "card.settings": "Concurrency, Anti-Risk & Proxy Settings",
    "btn.start": "▶ Start Pending Batch",
    "btn.pause": "⏸ Pause",
    "btn.resume": "▶ Resume",
    "btn.stop": "⏹ Stop",
    "btn.import": "📥 Import Accounts",
    "btn.mailTest": "🧪 Test Mailbox",
    "btn.runMailTest": "▶ Test Link",
    "btn.clearMailRules": "Clear All Rules",
    "btn.validate": "🔍 Validate Cookies",
    "btn.validateRequeue": "🔄 Validate & Requeue Expired",
    "btn.refresh": "Refresh",
    "btn.retryTransient": "🔁 Retry Timeouts & Proxy Errors",
    "btn.retrySelected": "🔁 Reset Selected",
    "btn.runSelected": "▶ Run Selected",
    "btn.exportSelected": "⬇ Export Selected",
    "btn.deleteSelected": "🗑 Delete Selected",
    "btn.selectValid": "☑ Select Valid Only",
    "btn.clearSelect": "☐ Clear Selection",
    "btn.clear": "Clear",
    "btn.uploadYaml": "📄 Upload Clash YAML",
    "btn.downloadMihomo": "⬇ Download Mihomo",
    "btn.testAll": "⚡ Test All Nodes",
    "btn.testEnabled": "⚡ Test Enabled",
    "btn.reloadProxy": "🔄 Reload Sidecar",
    "btn.expM2a": "⬇ Export muse2api Batch (email | hatch_sess=...)",
    "btn.expJson": "⬇ Export Full JSON (with raw_cookies)",
    "btn.expHeader": "⬇ Export Cookie Header (email----cookie)",
    "btn.expFailed": "⬇ Export Failed Accounts List",
    "btn.pushM2a": "🚀 Push Valid Harvested Accounts to muse2api",
    "btn.pushM2aSelected": "🚀 Push Selected Accounts to muse2api",
    "exp.scopeAll": "Scope: All Matching Accounts",
    "exp.scopeSelected": "Scope: Checked Accounts Only",
    "exp.validOnly": "Success & Valid Cookies Only",
    "btn.save": "💾 Save Settings",
    "btn.cancel": "Cancel",
    "btn.confirmImport": "Import",
    "filter.all": "All Statuses",
    "search.placeholder": "Search email / reason / source file...",
    "th.email": "Email",
    "th.credential": "Credential",
    "th.status": "Status",
    "th.valid": "Cookie Validity",
    "th.node": "Last Proxy Node",
    "th.reason": "Details / Reason",
    "th.source": "Source",
    "th.actions": "Actions",
    "th.enabled": "On",
    "th.nodeName": "Node Name",
    "th.proto": "Type",
    "th.region": "Region",
    "th.port": "Local Port",
    "th.latency": "muse.ai Latency",
    "th.risk": "Risk Hits / Cooldown",
    "th.used": "Used",
    "status.pending": "Pending",
    "status.running": "Running",
    "status.success": "Success",
    "status.need_verify": "Need Verify",
    "status.need_2fa": "Need 2FA",
    "status.wrong_password": "Wrong Password",
    "status.invalid_or_banned": "Invalid / Banned",
    "status.mail_timeout": "Mail Timeout",
    "status.proxy_error": "Proxy Error",
    "status.unknown_error": "Unknown Error",
    "cred.hybrid": "Pwd + Mail",
    "cred.password": "Password",
    "cred.mail": "Mail",
    "cred.none": "None",
    "set.concurrency": "Concurrent Browser Windows (2-3 recommended, 1 node per worker)",
    "set.delayMin": "Min Random Delay Between Accounts (sec)",
    "set.delayMax": "Max Random Delay Between Accounts (sec)",
    "set.mailTimeout": "Mail OTP Poll Timeout (sec)",
    "set.browser": "Browser Channel",
    "set.headless": "Run Headless (unchecked = headed window, lower bot detection)",
    "set.proxyRetry": "Auto-retry Count on Proxy/Network Error",
    "set.nodeThreshold": "Per-Node Consecutive Risk Cooldown Threshold",
    "set.nodeCooldown": "Per-Node Cooldown Duration (sec)",
    "set.globalThreshold": "Global Cross-Node Circuit Breaker Threshold",
    "set.precheck": "Pre-check mailbox before login and skip Meta verify/suspension notices",
    "set.hybridPref": "Hybrid Credential Login Preference (when both password & mail link exist)",
    "set.hybridPrefPwd": "Password First (auto-OTP on secondary check)",
    "set.hybridPrefMail": "Mail OTP First (fallback to password if needed)",
    "quick.pwdFirst": "Mode: Password First",
    "quick.mailFirst": "Mode: Mail OTP First",
    "set.excludeHk": "Disable Hong Kong (HK) nodes by default",
    "set.proxyMode": "Proxy Mode",
    "set.clashPath": "Clash/Mihomo YAML Path (leave blank to auto-detect or use uploaded YAML)",
    "set.clashPathPh": "Leave blank to auto-detect local Clash/FlClash config or use uploaded YAML",
    "set.fixedProxy": "Fixed Local Proxy URL (fixed mode)",
    "set.basePort": "Mihomo Starting Local Port",
    "set.customList": "Custom Proxy List (custom_list mode, one per line: ip:port / ip:port:user:pass / socks5://...)",
    "modal.importTitle": "Import Muse Accounts",
    "modal.importFiles": "Option 1: Select .txt files (mail URL, password, or hybrid + labeled lines; existing emails merge credentials)",
    "modal.importText": "Option 2: Paste lines directly (email----mail_url / email----password / email----password----mail_url / email:password)",
    "modal.importExisting": "Import existing Cookie JSON from column 3 (if present) for immediate validation instead of re-logging in",
    "modal.mailTestTitle": "🧪 Universal Mailbox Tester & Learned Rules",
    "modal.mailTestUrl": "Mailbox Link",
    "modal.mailTestEmail": "Email (optional, auto-detected from URL)",
    "modal.mailTestBrowser": "Auto-run Headless Browser + XHR Sniffing (L2) for unknown SPA sites",
    "modal.mailRulesTitle": "Learned Domain Endpoint Rules (persisted locally)",
    "th.ruleHost": "Domain",
    "th.ruleMode": "Mode",
    "th.ruleTpl": "Learned API Template",
    "msg.noRules": "No learned domain rules yet (auto-discovered when encountering unknown SPA mailbox sites)",
    "act.delete": "Delete",
    "msg.noWorkers": "No active workers. Click 'Start Pending Batch' to begin.",
    "msg.validating": "Validating stored cookies...",
    "msg.noAccounts": "No accounts yet. Click 'Import Accounts' above to upload TXT files.",
    "msg.noProxies": "No proxy nodes loaded. Upload a Clash YAML or adjust proxy settings.",
    "act.assist": "Assist",
    "act.detail": "Details",
    "act.shot": "Shot",
    "act.test": "Test",
    "detail.password": "Password (stored locally, revealed on demand)",
    "detail.mailUrl": "Mailbox Link",
    "detail.show": "Show",
    "detail.hide": "Hide",
    "detail.copy": "Copy",
    "detail.open": "Open",
    "detail.copied": "Copied to clipboard",
    "valid.ok": "Valid",
    "valid.bad": "Expired",
    "valid.none": "Unchecked",
    "lat.untested": "Untested",
    "lat.fail": "Unreachable",
  },
};

let currentLang = localStorage.getItem("muse_harvester_lang") || ((navigator.language || "").toLowerCase().startsWith("zh") ? "zh" : "en");

function t(key) {
  return (I18N[currentLang] && I18N[currentLang][key]) || I18N.zh[key] || key;
}

function applyI18n() {
  document.documentElement.lang = currentLang === "zh" ? "zh-CN" : "en";
  document.getElementById("langToggle").textContent = currentLang === "zh" ? "EN" : "中文";
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const k = el.getAttribute("data-i18n");
    if (k) el.textContent = t(k);
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const k = el.getAttribute("data-i18n-placeholder");
    if (k) el.placeholder = t(k);
  });
  if (lastOrchestrator) renderOrchestrator(lastOrchestrator);
  if (lastProxySummary) renderProxyBadge(lastProxySummary);
  renderAccountsTable();
  renderExportAccountsTable();
  updateExportSummary();
}

function toggleLang() {
  currentLang = currentLang === "zh" ? "en" : "zh";
  localStorage.setItem("muse_harvester_lang", currentLang);
  applyI18n();
}

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 3200);
}

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `HTTP ${res.status}`);
  }
  return data;
}

// Tabs
document.querySelectorAll(".nav-tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".nav-tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    if (btn.dataset.tab === "proxies") loadProxies();
    if (btn.dataset.tab === "export") loadExportAccounts();
    if (btn.dataset.tab === "settings") fillSettingsForm(currentSettings);
  });
});

function renderStats(stats) {
  if (!stats || !stats.counts) return;
  const c = stats.counts;
  document.getElementById("statTotal").textContent = stats.total || 0;
  document.getElementById("statPending").textContent = (c.pending || 0) + (c.running || 0);
  document.getElementById("statSuccess").textContent = c.success || 0;
  document.getElementById("statVerify").textContent = (c.need_verify || 0) + (c.need_2fa || 0);
  document.getElementById("statBanned").textContent = c.invalid_or_banned || 0;
  document.getElementById("statWrongPwd").textContent = c.wrong_password || 0;
  document.getElementById("statTransient").textContent =
    (c.mail_timeout || 0) + (c.proxy_error || 0) + (c.unknown_error || 0);
}

function renderOrchestrator(orch) {
  if (!orch) return;
  lastOrchestrator = orch;
  const badge = document.getElementById("runStateBadge");
  const banner = document.getElementById("circuitBanner");
  const clsMap = {
    idle: "",
    running: "running",
    paused: "paused",
    circuit_broken: "danger",
    stopping: "paused",
  };
  let label = t(`state.${orch.state}`) || orch.state;
  if (orch.state === "running") {
    label = `${t("state.running")} (${orch.completed_in_batch}/${orch.total_in_batch})`;
  }
  badge.textContent = label;
  badge.className = `badge-pill ${clsMap[orch.state] || ""}`;

  const running = orch.state === "running";
  const paused = orch.state === "paused" || orch.state === "circuit_broken";
  document.getElementById("btnStart").style.display = orch.state === "idle" ? "" : "none";
  document.getElementById("btnPause").style.display = running ? "" : "none";
  document.getElementById("btnResume").style.display = paused ? "" : "none";
  document.getElementById("btnStop").style.display = orch.state !== "idle" ? "" : "none";

  if (orch.state === "circuit_broken") {
    banner.style.display = "flex";
    document.getElementById("circuitReason").textContent = orch.circuit_reason || "";
  } else {
    banner.style.display = "none";
  }

  const wc = document.getElementById("workersContainer");
  if (!orch.workers || orch.workers.length === 0) {
    wc.innerHTML = `<div class="muted">${esc(orch.validating ? t("msg.validating") : t("msg.noWorkers"))}</div>`;
  } else {
    wc.innerHTML = orch.workers
      .map(
        (w) => `
      <div class="worker-card">
        <div class="w-top">
          <span>Worker #${w.worker_id}</span>
          <span class="status-tag status-${w.status === "working" ? "running" : "pending"}">${esc(w.status)}</span>
        </div>
        <div class="w-meta">${esc(t("th.email"))}: ${esc(w.email || "-")}</div>
        <div class="w-meta">${esc(t("th.node"))}: ${esc(w.proxy_node || "-")}</div>
        <div class="w-meta" style="color:var(--text); margin-top:4px;">${esc(w.message || "")}</div>
      </div>`
      )
      .join("");
  }
}

function renderProxyBadge(summary) {
  if (!summary) return;
  lastProxySummary = summary;
  const el = document.getElementById("proxyStateBadge");
  if (summary.sidecar_error) {
    el.textContent = `Proxy Error: ${summary.sidecar_error.slice(0, 28)}`;
    el.className = "badge-pill danger";
  } else if (summary.mode === "flclash_mihomo") {
    el.textContent = `Mihomo Sidecar: ${summary.node_count} nodes`;
    el.className = `badge-pill ${summary.sidecar_running ? "running" : "danger"}`;
  } else {
    el.textContent = `Proxy (${summary.mode}): ${summary.node_count}`;
    el.className = "badge-pill running";
  }
}

function appendLog(ev) {
  const box = document.getElementById("logBox");
  const div = document.createElement("div");
  div.className = `log-line log-${ev.level || "info"}`;
  const parts = [`[${ev.created_at || ""}]`];
  if (ev.account_email) parts.push(`[${ev.account_email}]`);
  if (ev.proxy_node) parts.push(`(${ev.proxy_node})`);
  parts.push(ev.message || "");
  div.textContent = parts.join(" ");
  box.appendChild(div);
  while (box.children.length > 250) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}

function clearLogView() {
  document.getElementById("logBox").innerHTML = "";
}

async function loadOverview() {
  const data = await api("/api/overview");
  const demoEl = document.getElementById("demoBadge");
  if (demoEl) demoEl.style.display = data.demo_mode ? "" : "none";
  currentSettings = data.settings || {};
  renderStats(data.stats);
  renderOrchestrator(data.orchestrator);
  renderProxyBadge(data.proxy_summary);
  fillSettingsForm(currentSettings);
  document.getElementById("pushUrl").value = currentSettings.muse2api_url || "";
  document.getElementById("pushKey").value = currentSettings.muse2api_admin_key || "";
  const box = document.getElementById("logBox");
  box.innerHTML = "";
  (data.events || []).forEach(appendLog);
}

async function loadAccounts() {
  const status = document.getElementById("filterStatus").value;
  const search = document.getElementById("searchInput").value.trim();
  const data = await api(`/api/accounts?status=${encodeURIComponent(status)}&search=${encodeURIComponent(search)}&limit=1000`);
  accountsCache = data.items || [];
  renderStats(data.stats);
  renderAccountsTable();
}

function debounceLoadAccounts() {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(loadAccounts, 250);
}

function renderAccountsTable() {
  const tbody = document.getElementById("accountsTbody");
  if (!accountsCache.length) {
    tbody.innerHTML = `<tr><td colspan="10" class="muted" style="text-align:center; padding:24px;">${esc(t("msg.noAccounts"))}</td></tr>`;
    return;
  }
  tbody.innerHTML = accountsCache
    .map((a) => {
      const checked = selectedIds.has(a.id) ? "checked" : "";
      const credType = a.credential_type || (a.has_password && a.has_mail_url ? "hybrid" : a.has_password ? "password" : a.has_mail_url ? "mail" : "none");
      const credTag = `<span class="cred-tag cred-${esc(credType)}">${esc(t(`cred.${credType}`))}</span>`;
      let validTag = `<span class="muted">-</span>`;
      if (a.has_cookies) {
        if (a.cookie_valid === 1) validTag = `<span class="status-tag status-success">${esc(t("valid.ok"))}</span>`;
        else if (a.cookie_valid === 0) validTag = `<span class="status-tag status-invalid_or_banned">${esc(t("valid.bad"))}</span>`;
        else validTag = `<span class="status-tag status-pending">${esc(t("valid.none"))}</span>`;
      }
      const actions = [];
      actions.push(`<button class="sm" onclick="viewAccountDetail(${a.id})">${esc(t("act.detail"))}</button>`);
      if (a.has_cookies) {
        actions.push(`<button class="sm" onclick="viewCookie(${a.id})">Cookie</button>`);
      }
      if (a.screenshot_path) {
        actions.push(`<button class="sm" onclick="viewScreenshot('${esc(a.screenshot_path)}','${esc(a.email)}')">${esc(t("act.shot"))}</button>`);
      }
      if (a.status !== "running") {
        actions.push(`<button class="sm warn" onclick="startAssist(${a.id})">${esc(t("act.assist"))}</button>`);
      }
      return `
        <tr>
          <td><input type="checkbox" ${checked} onchange="toggleOne(${a.id}, this.checked)" /></td>
          <td class="mono muted">${a.id}</td>
          <td class="mono">${esc(a.email)}</td>
          <td>${credTag}</td>
          <td><span class="status-tag status-${esc(a.status)}">${esc(t(`status.${a.status}`) || a.status)}</span></td>
          <td>${validTag}</td>
          <td class="muted">${esc(a.last_proxy_node || "-")}</td>
          <td class="truncate" title="${esc(a.reason || "")}">${esc(a.reason || "-")}</td>
          <td class="muted">${esc(a.source_file || "-")}</td>
          <td><div class="toolbar">${actions.join("")}</div></td>
        </tr>`;
    })
    .join("");
}

function toggleOne(id, checked) {
  if (checked) selectedIds.add(id);
  else selectedIds.delete(id);
  updateExportSummary();
}

function toggleSelectAll(checked) {
  selectedIds.clear();
  if (checked) accountsCache.forEach((a) => selectedIds.add(a.id));
  renderAccountsTable();
  renderExportAccountsTable();
  updateExportSummary();
}

// Actions
async function startBatch() {
  try {
    const res = await api("/api/batch/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ statuses: ["pending"] }),
    });
    renderOrchestrator(res);
    toast(currentLang === "zh" ? "批量任务已启动" : "Batch started");
  } catch (e) {
    toast(e.message);
  }
}

async function startSelected() {
  const ids = Array.from(selectedIds);
  if (!ids.length) return toast(currentLang === "zh" ? "请先勾选要运行的账号" : "Select accounts first");
  try {
    const res = await api("/api/batch/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_ids: ids }),
    });
    renderOrchestrator(res);
    toast(currentLang === "zh" ? `已启动所选 ${ids.length} 个账号` : `Started ${ids.length} accounts`);
  } catch (e) {
    toast(e.message);
  }
}

async function pauseBatch() {
  renderOrchestrator(await api("/api/batch/pause", { method: "POST" }));
}
async function resumeBatch() {
  renderOrchestrator(await api("/api/batch/resume", { method: "POST" }));
}
async function stopBatch() {
  renderOrchestrator(await api("/api/batch/stop", { method: "POST" }));
}

async function retryByStatus(statuses) {
  const res = await api("/api/accounts/retry", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ statuses }),
  });
  toast(currentLang === "zh" ? `已重置 ${res.reset_count} 个账号` : `Reset ${res.reset_count} accounts`);
  loadAccounts();
}

async function retrySelected() {
  const ids = Array.from(selectedIds);
  if (!ids.length) return toast(currentLang === "zh" ? "请先勾选账号" : "Select accounts first");
  const res = await api("/api/accounts/retry", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ account_ids: ids }),
  });
  toast(currentLang === "zh" ? `已重置 ${res.reset_count} 个账号` : `Reset ${res.reset_count} accounts`);
  loadAccounts();
}

async function deleteSelected() {
  const ids = Array.from(selectedIds);
  if (!ids.length) return toast(currentLang === "zh" ? "请先勾选账号" : "Select accounts first");
  const msg = currentLang === "zh" ? `确定删除所选的 ${ids.length} 个账号吗？` : `Delete ${ids.length} selected accounts?`;
  if (!confirm(msg)) return;
  const res = await api("/api/accounts/delete", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ account_ids: ids }),
  });
  selectedIds.clear();
  toast(currentLang === "zh" ? `已删除 ${res.deleted} 个账号` : `Deleted ${res.deleted} accounts`);
  loadAccounts();
}

async function startAssist(accountId) {
  try {
    await api(`/api/accounts/${accountId}/assist`, { method: "POST" });
    toast(currentLang === "zh" ? "已打开有头浏览器，完成验证后将自动提取 Cookie" : "Headed browser opened. Cookies will be captured once logged in.");
  } catch (e) {
    toast(e.message);
  }
}

async function validateAllCookies(requeueInvalid) {
  toast(t("msg.validating"));
  try {
    const res = await api("/api/cookies/validate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ requeue_invalid: requeueInvalid }),
    });
    toast(currentLang === "zh" ? `复检完成：有效 ${res.valid}，失效 ${res.invalid}` : `Done: ${res.valid} valid, ${res.invalid} expired`);
    loadAccounts();
  } catch (e) {
    toast(e.message);
  }
}

// Import modal
function openImportModal() {
  document.getElementById("importFiles").value = "";
  document.getElementById("importText").value = "";
  document.getElementById("importModal").classList.add("open");
}

// Mail Resolver tester modal
async function openMailTestModal() {
  document.getElementById("mailTestResult").style.display = "none";
  document.getElementById("mailTestModal").classList.add("open");
  await loadMailRules();
}

function renderMailRules(items) {
  const tbody = document.getElementById("mailRulesTbody");
  if (!tbody) return;
  if (!items || !items.length) {
    tbody.innerHTML = `<tr><td colspan="4" class="muted" style="text-align:center; padding:14px;">${esc(t("msg.noRules"))}</td></tr>`;
    return;
  }
  tbody.innerHTML = items
    .map(
      (r) => `
      <tr>
        <td class="mono">${esc(r.host)}</td>
        <td><span class="cred-tag ${r.mode === "http_template" ? "cred-mail" : "cred-password"}">${esc(r.mode)}</span></td>
        <td class="mono truncate" title="${esc(r.url_template || "-")}">${esc(r.url_template || "(browser_dom)")}</td>
        <td><button class="sm danger" onclick="deleteMailRule('${esc(r.host)}')">${esc(t("act.delete"))}</button></td>
      </tr>`
    )
    .join("");
}

async function loadMailRules() {
  try {
    const data = await api("/api/mail/rules");
    renderMailRules(data.items || []);
  } catch (e) {
    toast(e.message);
  }
}

async function deleteMailRule(host) {
  const data = await api(`/api/mail/rules/${encodeURIComponent(host)}`, { method: "DELETE" });
  renderMailRules(data.items || []);
  toast(currentLang === "zh" ? `已删除规则: ${host}` : `Deleted rule: ${host}`);
}

async function clearMailRules() {
  await api("/api/mail/rules", { method: "DELETE" });
  renderMailRules([]);
  toast(currentLang === "zh" ? "已清空所有已学接码规则" : "Cleared all learned mail rules");
}

async function runMailTest() {
  const mail_url = document.getElementById("mailTestUrl").value.trim();
  const email = document.getElementById("mailTestEmail").value.trim();
  const allow_browser = document.getElementById("mailTestAllowBrowser").checked;
  const btn = document.getElementById("btnRunMailTest");
  const out = document.getElementById("mailTestResult");
  if (!mail_url) return toast(currentLang === "zh" ? "请先粘贴接码链接" : "Enter a Mailbox Link first");

  btn.disabled = true;
  out.style.display = "block";
  out.innerHTML = `<div class="muted">${currentLang === "zh" ? "正在探测接码链接（未知 SPA 站点首次可能需要 5~10 秒）..." : "Testing mailbox link (L2 sniffing may take 5-10s)..."}</div>`;
  try {
    const res = await api("/api/mail/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mail_url, email, allow_browser }),
    });
    const lines = [];
    lines.push(`<div><strong>Via:</strong> <span class="cred-tag cred-mail">${esc(res.resolved_via || "-")}</span></div>`);
    if (res.is_gated) {
      lines.push(`<div class="log-error"><strong>Mailbox Gate:</strong> ${esc(res.gate_reason)}</div>`);
    } else if (res.is_invalid_mailbox) {
      lines.push(`<div class="log-error"><strong>Invalid Mailbox:</strong> ${esc(res.invalid_reason)}</div>`);
    } else {
      lines.push(`<div><strong>Code:</strong> <span class="log-success">${esc(res.code || "(none)")}</span> | <strong>Time:</strong> ${esc(res.timestamp || "-")}</div>`);
      lines.push(`<div><strong>Subject:</strong> ${esc(res.subject || "-")}</div>`);
      if (res.is_suspended_notice) lines.push(`<div class="log-warn"><strong>Warning:</strong> Detected Meta suspension/verify email!</div>`);
      if (res.learned_template) lines.push(`<div class="log-success"><strong>Learned L3 Template:</strong> ${esc(res.learned_template)}</div>`);
      if (res.body_preview) lines.push(`<div class="muted" style="margin-top:4px;">${esc(res.body_preview)}</div>`);
    }
    out.innerHTML = lines.join("");
    if (res.rules) renderMailRules(res.rules);
  } catch (e) {
    out.innerHTML = `<div class="log-error">${esc(e.message)}</div>`;
  } finally {
    btn.disabled = false;
  }
}

function closeModal(id) {
  document.getElementById(id).classList.remove("open");
}

async function submitImport() {
  const files = document.getElementById("importFiles").files;
  const text = document.getElementById("importText").value.trim();
  const importExisting = document.getElementById("importExistingCookies").checked;

  try {
    let summary = [];
    if (files.length > 0) {
      const fd = new FormData();
      for (const f of files) fd.append("files", f);
      fd.append("import_existing_cookies", importExisting ? "true" : "false");
      const r = await api("/api/accounts/upload", { method: "POST", body: fd });
      summary.push(`+${r.inserted}${r.updated ? `, ~${r.updated} upd` : ""} (${r.duplicates} dup)`);
    }
    if (text) {
      const r = await api("/api/accounts/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, source_name: "pasted.txt", import_existing_cookies: importExisting }),
      });
      summary.push(`+${r.inserted}${r.updated ? `, ~${r.updated} upd` : ""} (${r.duplicates} dup)`);
    }
    if (!summary.length) return toast(currentLang === "zh" ? "请选择文件或粘贴文本" : "Select files or paste text");
    closeModal("importModal");
    toast(`Imported: ${summary.join(", ")}`);
    loadAccounts();
  } catch (e) {
    toast(e.message);
  }
}

async function copyText(val) {
  try {
    await navigator.clipboard.writeText(val);
    toast(t("detail.copied"));
  } catch {
    const ta = document.createElement("textarea");
    ta.value = val;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand("copy");
      toast(t("detail.copied"));
    } catch {}
    document.body.removeChild(ta);
  }
}

function toggleDetailPwd() {
  const inp = document.getElementById("detailPwdInput");
  const btn = document.getElementById("detailPwdToggle");
  if (!inp || !btn) return;
  const hidden = inp.type === "password";
  inp.type = hidden ? "text" : "password";
  btn.textContent = hidden ? t("detail.hide") : t("detail.show");
}

function copyDetailInput(id) {
  const el = document.getElementById(id);
  if (el) copyText(el.value);
}

async function viewAccountDetail(id) {
  const data = await api(`/api/accounts/${id}/detail`);
  document.getElementById("previewTitle").textContent = `${t("act.detail")} — ${data.email}`;
  const blocks = [];
  blocks.push(`
    <div class="toolbar" style="margin-bottom:12px;">
      <span class="cred-tag cred-${esc(data.credential_type)}">${esc(t(`cred.${data.credential_type}`))}</span>
      <span class="status-tag status-${esc(data.status)}">${esc(t(`status.${data.status}`) || data.status)}</span>
      <span class="muted">${esc(data.last_proxy_node || "")}</span>
    </div>
  `);
  if (data.reason) {
    blocks.push(`<div class="field" style="margin-bottom:10px;"><label>${esc(t("th.reason"))}</label><input type="text" readonly value="${esc(data.reason)}" /></div>`);
  }
  if (data.has_password) {
    blocks.push(`
      <div class="field" style="margin-bottom:10px;">
        <label>${esc(t("detail.password"))}</label>
        <div class="toolbar">
          <input type="password" id="detailPwdInput" readonly class="mono" style="flex:1; min-width:220px;" value="${esc(data.password)}" />
          <button class="sm" id="detailPwdToggle" onclick="toggleDetailPwd()">${esc(t("detail.show"))}</button>
          <button class="sm primary" onclick="copyDetailInput('detailPwdInput')">${esc(t("detail.copy"))}</button>
        </div>
      </div>
    `);
  }
  if (data.has_mail_url) {
    blocks.push(`
      <div class="field" style="margin-bottom:10px;">
        <label>${esc(t("detail.mailUrl"))}</label>
        <div class="toolbar">
          <input type="text" id="detailMailInput" readonly class="mono" style="flex:1; min-width:220px;" value="${esc(data.mail_url)}" />
          <button class="sm" onclick="copyDetailInput('detailMailInput')">${esc(t("detail.copy"))}</button>
          <a href="${esc(data.mail_url)}" target="_blank" rel="noopener noreferrer" class="btn sm" style="text-decoration:none;">${esc(t("detail.open"))}</a>
        </div>
      </div>
    `);
  }
  if (data.hatch_sess) {
    blocks.push(`
      <div class="field" style="margin-bottom:10px;">
        <label>hatch_sess</label>
        <textarea rows="2" readonly class="mono">${esc(data.hatch_sess)}</textarea>
      </div>
      <div class="field" style="margin-bottom:10px;">
        <label>Cookie Header (muse2api)</label>
        <textarea rows="3" readonly class="mono">${esc(data.cookie_header)}</textarea>
      </div>
    `);
  }
  document.getElementById("previewBody").innerHTML = blocks.join("");
  document.getElementById("previewModal").classList.add("open");
}

// Previews
async function viewCookie(id) {
  const data = await api(`/api/accounts/${id}/cookie`);
  document.getElementById("previewTitle").textContent = `Cookie — ${data.email}`;
  document.getElementById("previewBody").innerHTML = `
    <div class="field" style="margin-bottom:10px;">
      <label>hatch_sess</label>
      <textarea rows="3" readonly class="mono">${esc(data.hatch_sess)}</textarea>
    </div>
    <div class="field" style="margin-bottom:10px;">
      <label>Cookie Header (muse2api)</label>
      <textarea rows="4" readonly class="mono">${esc(data.cookie_header)}</textarea>
    </div>
    <div class="field">
      <label>Full JSON</label>
      <textarea rows="8" readonly class="mono">${esc(data.cookies_json)}</textarea>
    </div>
  `;
  document.getElementById("previewModal").classList.add("open");
}

function viewScreenshot(filename, email) {
  document.getElementById("previewTitle").textContent = `${t("act.shot")} — ${email}`;
  document.getElementById("previewBody").innerHTML = `<img src="/api/screenshots/${encodeURIComponent(filename)}" alt="screenshot" />`;
  document.getElementById("previewModal").classList.add("open");
}

// Proxies
async function loadProxies() {
  const data = await api("/api/proxies");
  renderProxyBadge(data.summary);
  const s = data.summary || {};
  document.getElementById("proxyMeta").textContent =
    `Mode: ${s.mode} | Profile: ${s.active_profile_path || "-"} | Mihomo: ${s.mihomo_binary_exists ? (s.sidecar_running ? "Running" : "Stopped") : "Missing"} ${s.sidecar_error ? "| " + s.sidecar_error : ""}`;

  const tbody = document.getElementById("proxiesTbody");
  const nodes = data.nodes || [];
  if (!nodes.length) {
    tbody.innerHTML = `<tr><td colspan="9" class="muted" style="text-align:center; padding:20px;">${esc(t("msg.noProxies"))}</td></tr>`;
    return;
  }
  tbody.innerHTML = nodes
    .map((n) => {
      let lat = `<span class="muted">${esc(t("lat.untested"))}</span>`;
      if (n.latency_ms === -1) lat = `<span class="status-tag status-invalid_or_banned">${esc(t("lat.fail"))}</span>`;
      else if (n.latency_ms > 0) lat = `<span class="status-tag status-success">${n.latency_ms} ms</span>`;
      const riskTxt = n.cooldown_until ? `Cooldown -> ${n.cooldown_until} (${n.risk_hits})` : `${n.risk_hits || 0}`;
      return `
        <tr>
          <td><input type="checkbox" ${n.enabled ? "checked" : ""} onchange="toggleProxy('${esc(n.name)}', this.checked)" /></td>
          <td>${esc(n.name)}</td>
          <td class="mono muted">${esc(n.node_type)}</td>
          <td>${esc(n.region)}</td>
          <td class="mono">${n.local_port ? "127.0.0.1:" + n.local_port : "-"}</td>
          <td>${lat}</td>
          <td class="muted">${esc(riskTxt)}</td>
          <td>${n.total_used || 0}</td>
          <td><button class="sm" onclick="testSingleProxy('${esc(n.name)}')">${esc(t("act.test"))}</button></td>
        </tr>`;
    })
    .join("");
}

async function uploadClashYaml(input) {
  if (!input.files || !input.files.length) return;
  const fd = new FormData();
  fd.append("file", input.files[0]);
  try {
    toast(currentLang === "zh" ? "正在上传并解析 Clash YAML..." : "Uploading Clash YAML...");
    const r = await api("/api/proxies/upload-yaml", { method: "POST", body: fd });
    toast(currentLang === "zh" ? `已解析 ${r.parsed_nodes} 个代理节点` : `Loaded ${r.parsed_nodes} proxy nodes`);
    loadProxies();
  } catch (e) {
    toast(e.message);
  } finally {
    input.value = "";
  }
}

async function downloadMihomo() {
  const btn = document.getElementById("btnDownloadMihomo");
  btn.disabled = true;
  try {
    toast(currentLang === "zh" ? "正在从 GitHub 下载最新版 Mihomo..." : "Downloading latest Mihomo from GitHub...");
    const r = await api("/api/proxies/download-mihomo", { method: "POST" });
    toast(`Mihomo ${r.version} ready`);
    loadProxies();
  } catch (e) {
    toast(e.message);
  } finally {
    btn.disabled = false;
  }
}

async function toggleProxy(name, enabled) {
  await api(`/api/proxies/${encodeURIComponent(name)}/toggle`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
  toast(`${name}: ${enabled ? "ON" : "OFF"}`);
}

async function testSingleProxy(name) {
  toast(`Testing ${name}...`);
  const r = await api(`/api/proxies/${encodeURIComponent(name)}/test`, { method: "POST" });
  toast(r.ok ? `${name}: ${r.latency_ms} ms` : `${name}: ${r.error || "failed"}`);
  loadProxies();
}

async function testAllProxies(onlyEnabled) {
  toast(currentLang === "zh" ? "正在并发测速，请稍候..." : "Testing proxy latency...");
  const r = await api(`/api/proxies/test-all?only_enabled=${onlyEnabled}`, { method: "POST" });
  const ok = (r.results || []).filter((x) => x.ok).length;
  toast(`${ok}/${(r.results || []).length} OK`);
  loadProxies();
}

async function reloadProxies() {
  await api("/api/proxies/reload", { method: "POST" });
  loadProxies();
  toast(currentLang === "zh" ? "代理池已重载" : "Proxy pool reloaded");
}

// Export & Push
function isValidExportAccount(a) {
  return a.status === "success" && a.cookie_valid === 1 && Boolean(a.has_cookies);
}

async function loadExportAccounts() {
  const data = await api("/api/accounts?status=all&limit=5000");
  exportAccountsCache = data.items || [];
  renderExportAccountsTable();
  updateExportSummary();
}

function renderExportAccountsTable() {
  const tbody = document.getElementById("exportAccountsTbody");
  if (!tbody) return;
  if (!exportAccountsCache.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="muted" style="text-align:center; padding:18px;">${esc(t("msg.noAccounts"))}</td></tr>`;
    return;
  }
  const ordered = [...exportAccountsCache].sort((a, b) => {
    const score = (x) => (isValidExportAccount(x) ? 0 : x.has_cookies ? 1 : 2);
    return score(a) - score(b) || a.id - b.id;
  });
  tbody.innerHTML = ordered
    .map((a) => {
      const checked = selectedIds.has(a.id) ? "checked" : "";
      const credType = a.credential_type || "none";
      const credTag = `<span class="cred-tag cred-${esc(credType)}">${esc(t(`cred.${credType}`))}</span>`;
      let validTag = `<span class="muted">-</span>`;
      if (a.has_cookies) {
        if (a.cookie_valid === 1) validTag = `<span class="status-tag status-success">${esc(t("valid.ok"))}</span>`;
        else if (a.cookie_valid === 0) validTag = `<span class="status-tag status-invalid_or_banned">${esc(t("valid.bad"))}</span>`;
        else validTag = `<span class="status-tag status-pending">${esc(t("valid.none"))}</span>`;
      }
      return `
        <tr>
          <td><input type="checkbox" ${checked} onchange="toggleExportOne(${a.id}, this.checked)" /></td>
          <td class="mono muted">${a.id}</td>
          <td class="mono">${esc(a.email)}</td>
          <td>${credTag}</td>
          <td><span class="status-tag status-${esc(a.status)}">${esc(t(`status.${a.status}`) || a.status)}</span></td>
          <td>${validTag}</td>
          <td class="truncate" title="${esc(a.reason || "")}">${esc(a.reason || "-")}</td>
        </tr>`;
    })
    .join("");
}

function toggleExportOne(id, checked) {
  if (checked) selectedIds.add(id);
  else selectedIds.delete(id);
  renderAccountsTable();
  updateExportSummary();
}

function toggleSelectAllExport(checked) {
  selectedIds.clear();
  if (checked) exportAccountsCache.forEach((a) => selectedIds.add(a.id));
  renderAccountsTable();
  renderExportAccountsTable();
  updateExportSummary();
}

function selectValidExportAccounts() {
  selectedIds.clear();
  const list = exportAccountsCache.length ? exportAccountsCache : accountsCache;
  list.filter(isValidExportAccount).forEach((a) => selectedIds.add(a.id));
  const scopeEl = document.getElementById("exportScope");
  if (scopeEl) scopeEl.value = "selected";
  renderAccountsTable();
  renderExportAccountsTable();
  updateExportSummary();
}

function clearExportSelection() {
  selectedIds.clear();
  const chk1 = document.getElementById("chkAll");
  const chk2 = document.getElementById("chkAllExport");
  if (chk1) chk1.checked = false;
  if (chk2) chk2.checked = false;
  renderAccountsTable();
  renderExportAccountsTable();
  updateExportSummary();
}

function updateExportSummary() {
  const meta = document.getElementById("exportScopeMeta");
  const scopeEl = document.getElementById("exportScope");
  const validEl = document.getElementById("exportValidOnly");
  const pushBtn = document.getElementById("btnPushM2a");
  const list = exportAccountsCache.length ? exportAccountsCache : accountsCache;
  const scope = scopeEl ? scopeEl.value : "all";
  const validOnly = validEl ? validEl.checked : true;

  const totalValid = list.filter(isValidExportAccount).length;
  const totalWithCookie = list.filter((a) => a.has_cookies).length;
  const selList = list.filter((a) => selectedIds.has(a.id));
  const selValid = selList.filter(isValidExportAccount).length;
  const selWithCookie = selList.filter((a) => a.has_cookies).length;

  if (meta) {
    if (currentLang === "zh") {
      meta.textContent =
        scope === "selected"
          ? `已勾选 ${selectedIds.size} 个账号（其中成功且 Cookie 有效 ${selValid} 个 / 含 Cookie ${selWithCookie} 个）`
          : `全库共 ${list.length} 个账号（成功且 Cookie 有效 ${totalValid} 个 / 含 Cookie ${totalWithCookie} 个）`;
    } else {
      meta.textContent =
        scope === "selected"
          ? `Selected ${selectedIds.size} accounts (${selValid} success & valid / ${selWithCookie} with cookies)`
          : `Total ${list.length} accounts (${totalValid} success & valid / ${totalWithCookie} with cookies)`;
    }
  }
  if (pushBtn) {
    if (scope === "selected") {
      const cnt = validOnly ? selValid : selWithCookie;
      pushBtn.textContent = `${t("btn.pushM2aSelected")} (${cnt})`;
    } else {
      const cnt = validOnly ? totalValid : totalWithCookie;
      pushBtn.textContent = `${t("btn.pushM2a")} (${cnt})`;
    }
  }
}

function exportSelectedFromAccounts() {
  if (!selectedIds.size) {
    return toast(currentLang === "zh" ? "请先勾选要导出的账号" : "Select accounts first");
  }
  const scopeEl = document.getElementById("exportScope");
  if (scopeEl) scopeEl.value = "selected";
  document.querySelectorAll(".nav-tab").forEach((b) => b.classList.remove("active"));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
  const expTab = document.querySelector('.nav-tab[data-tab="export"]');
  if (expTab) expTab.classList.add("active");
  document.getElementById("tab-export").classList.add("active");
  loadExportAccounts();
}

async function downloadExport(fmt) {
  const scope = document.getElementById("exportScope")?.value || "all";
  const validOnly = document.getElementById("exportValidOnly")?.checked ?? true;
  const params = new URLSearchParams();
  params.set("valid_only", validOnly ? "true" : "false");

  if (scope === "selected") {
    const ids = Array.from(selectedIds);
    if (!ids.length) {
      return toast(currentLang === "zh" ? "请先勾选要导出的账号" : "Select accounts first");
    }
    params.set("ids", ids.join(","));
  }

  try {
    const res = await fetch(`/api/export/${encodeURIComponent(fmt)}?${params.toString()}`);
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    const text = await res.text();
    const isEmptyJson = fmt === "json" && (!text.trim() || JSON.parse(text).accounts?.length === 0);
    if (!text.trim() || isEmptyJson) {
      return toast(
        currentLang === "zh"
          ? "没有符合条件的账号可导出（默认仅导出成功且 Cookie 有效的账号）"
          : "No matching accounts to export (default: success & valid cookies only)"
      );
    }
    const disp = res.headers.get("Content-Disposition") || "";
    const m = disp.match(/filename="([^"]+)"/);
    const filename = m ? m[1] : `${fmt}.txt`;
    const blob = new Blob([text], { type: res.headers.get("Content-Type") || "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  } catch (e) {
    toast(e.message);
  }
}

async function pushToMuse2Api() {
  const gateway_url = document.getElementById("pushUrl").value.trim();
  const admin_key = document.getElementById("pushKey").value.trim();
  const scope = document.getElementById("exportScope")?.value || "all";
  const valid_only = document.getElementById("exportValidOnly")?.checked ?? true;
  const pre = document.getElementById("pushResult");

  const payload = { gateway_url, admin_key, valid_only };
  if (scope === "selected") {
    const ids = Array.from(selectedIds);
    if (!ids.length) {
      return toast(currentLang === "zh" ? "请先勾选要推送的账号" : "Select accounts first");
    }
    payload.account_ids = ids;
  }

  try {
    const res = await api("/api/export/push-muse2api", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    pre.style.display = "block";
    pre.textContent = JSON.stringify(res, null, 2);
    toast(`Pushed: ${res.succeeded}/${res.total}`);
  } catch (e) {
    toast(e.message);
  }
}

// Settings
const SETTING_KEYS = [
  "concurrency",
  "delay_min_sec",
  "delay_max_sec",
  "headless",
  "browser_channel",
  "mail_poll_timeout_sec",
  "proxy_retry_max",
  "node_risk_threshold",
  "node_cooldown_sec",
  "global_risk_threshold",
  "skip_suspended_mail_precheck",
  "hybrid_login_preference",
  "exclude_hk_nodes",
  "proxy_mode",
  "flclash_profile_path",
  "fixed_proxy_url",
  "mihomo_base_port",
  "custom_proxies_text",
  "muse2api_url",
  "muse2api_admin_key",
];

function fillSettingsForm(s) {
  SETTING_KEYS.forEach((k) => {
    const el = document.getElementById(`set_${k}`);
    if (!el) return;
    if (el.type === "checkbox") el.checked = Boolean(s[k]);
    else el.value = s[k] ?? "";
  });
  const qEl = document.getElementById("quickHybridPref");
  if (qEl) qEl.value = s.hybrid_login_preference || "password_first";
}

async function quickSwitchHybridPref(val) {
  try {
    currentSettings = await api("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ settings: { hybrid_login_preference: val } }),
    });
    fillSettingsForm(currentSettings);
    const label = val === "mail_first" ? t("quick.mailFirst") : t("quick.pwdFirst");
    toast(currentLang === "zh" ? `已切换并保存：${label}` : `Saved: ${label}`);
  } catch (e) {
    toast(e.message);
  }
}

async function saveSettings() {
  const patch = {};
  SETTING_KEYS.forEach((k) => {
    const el = document.getElementById(`set_${k}`);
    if (!el) return;
    if (el.type === "checkbox") patch[k] = el.checked;
    else if (el.type === "number") patch[k] = Number(el.value);
    else patch[k] = el.value;
  });
  try {
    currentSettings = await api("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ settings: patch }),
    });
    fillSettingsForm(currentSettings);
    document.getElementById("pushUrl").value = currentSettings.muse2api_url || "";
    document.getElementById("pushKey").value = currentSettings.muse2api_admin_key || "";
    toast(currentLang === "zh" ? "设置已保存" : "Settings saved");
    loadProxies();
  } catch (e) {
    toast(e.message);
  }
}

// SSE Live stream
function connectSSE() {
  const es = new EventSource("/api/events/stream");
  es.onmessage = (e) => {
    try {
      const msg = JSON.parse(e.data);
      if (msg.type === "hello" || msg.type === "status") renderOrchestrator(msg.data);
      else if (msg.type === "stats") renderStats(msg.data);
      else if (msg.type === "log") appendLog(msg.data);
      else if (msg.type === "account_updated") loadAccounts();
    } catch (_) {}
  };
  es.onerror = () => {
    es.close();
    setTimeout(connectSSE, 3000);
  };
}

// Boot
(async function init() {
  applyI18n();
  await loadOverview();
  await loadAccounts();
  connectSSE();
})();
