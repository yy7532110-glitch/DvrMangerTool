import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { icon, brandMark } from "./icons.mjs";
import { scene, mapSvg } from "./scenes.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const outDir = path.resolve(here, "..");
const cssDir = path.join(here, "styles");
const baseCss = fs.readFileSync(path.join(cssDir, "base.css"), "utf8");

const themes = [
  {
    id: "a",
    file: "concept-a",
    themeCss: "theme-a.css",
    name: "石墨蓝 · 专业控制台",
    short: "石墨蓝",
    mapAccent: "#6caeff",
    brand: { from: "#7db5ff", mid: "#4d8cf2", to: "#2f63c8" },
    overview: "A",
  },
  {
    id: "b",
    file: "concept-b",
    themeCss: "theme-b.css",
    name: "深空青 · 沉浸视频",
    short: "深空青",
    mapAccent: "#46d5c3",
    brand: { from: "#7cebdd", mid: "#32bdad", to: "#177873" },
    overview: "B",
  },
  {
    id: "c",
    file: "concept-c",
    themeCss: "theme-c.css",
    name: "日间灰 · 明亮办公",
    short: "日间灰",
    mapAccent: "#5b9bff",
    brand: { from: "#6fa7ff", mid: "#3875ee", to: "#2355c5" },
    overview: "C",
  },
  {
    id: "d",
    file: "concept-d",
    themeCss: "theme-d.css",
    name: "液态玻璃 · Liquid Glass",
    short: "液态玻璃",
    mapAccent: "#5aa7ff",
    brand: { from: "#8ce3ff", mid: "#3b8dff", to: "#6c63ff" },
    overview: "D",
  },
];

let serial = 0;
let currentBrand = { from: "#7db5ff", mid: "#4d8cf2", to: "#2f63c8" };

const statusDot = (tone = "success") => `<span class="dot ${tone}"></span>`;

const chip = (text, iconName, size = 14) =>
  `<span class="appbar-chip">${icon(iconName, size)}<span>${text}</span></span>`;

const taskChip = (count = 1, soft = false) =>
  `<span class="appbar-chip">${icon("download", 13)}<span>导出任务</span><span class="badge${soft ? " soft" : ""}">${count}</span></span>`;

function appbar(activeKey) {
  const tabs = [
    ["live", "video", "实时预览"],
    ["online", "replay", "在线回放"],
    ["local", "local", "本地回放"],
  ];
  return `
  <header class="appbar">
    <div class="brand">
      <div class="brand-mark">${brandMark(currentBrand)}</div>
      <div class="brand-copy">
        <div class="brand-title">DvrMangerTool</div>
        <div class="brand-sub">车载 DVR 工作台</div>
      </div>
    </div>
    <nav class="primary-nav" aria-label="一级工作区">
      ${tabs
        .map(
          ([key, iconName, label]) =>
            `<div class="nav-item${activeKey === key ? " active" : ""}">${icon(iconName, 16)}<span>${label}</span></div>`,
        )
        .join("")}
    </nav>
    <div class="appbar-right">
      ${chip("2 台设备在线", "video")}
      ${taskChip(1)}
      <span class="appbar-chip">${icon("shield", 14)}<span>管理员</span></span>
    </div>
  </header>`;
}

function statusItem(html) {
  return `<span class="status-item">${html}</span>`;
}

function statusbar(left, right) {
  return `
  <footer class="statusbar">
    <div class="status-left">${left.join('<span class="status-sep"></span>')}</div>
    <div class="status-right">${right.join('<span class="status-sep"></span>')}</div>
  </footer>`;
}

function deviceItem({ name, meta, selected = false, offline = false }) {
  return `
  <div class="device-item${selected ? " selected" : ""}${offline ? " offline" : ""}">
    <div class="device-icon">${icon("dvr", 17)}</div>
    <div class="device-copy">
      <div class="device-name">${name}</div>
      <div class="device-meta">${meta}</div>
    </div>
    <span class="device-status${offline ? " offline" : ""}">
      ${offline ? "" : `${statusDot("success")}`}<span>${offline ? "离线" : "在线"}</span>
    </span>
  </div>`;
}

function infoCell(label, value, mono = false, wide = false) {
  return `<div class="info-cell${wide ? " wide" : ""}">
    <div class="label">${label}</div>
    <div class="value${mono ? " mono" : ""}">${value}</div>
  </div>`;
}

function deviceRail() {
  return `
  <aside class="device-rail">
    <div class="rail-heading">
      <h2>设备</h2>
      <span class="count-badge">3</span>
      <button class="icon-btn" type="button" aria-label="添加设备">${icon("plus", 17)}</button>
    </div>
    <div class="search-row">
      <label class="search-field">
        ${icon("search", 15)}
        <input type="text" placeholder="搜索设备名 / IP" readonly>
      </label>
      <button class="icon-btn" type="button" aria-label="扫描局域网">${icon("scan", 17)}</button>
    </div>
    <div class="scan-hint">
      ${icon("scan", 13)}
      <span>局域网扫描 · 端口 5677</span>
      <span class="text-btn scan-link">重新扫描 ${icon("chevron-right", 11)}</span>
    </div>
    <div class="device-list">
      ${deviceItem({ name: "苏A·8K327 车载终端", meta: "192.168.1.108 · 4 通道", selected: true })}
      ${deviceItem({ name: "沪B·7M210 测试终端", meta: "192.168.1.132 · 4 通道" })}
      ${deviceItem({ name: "车库备用机", meta: "192.168.1.164 · 2 通道", offline: true })}
    </div>
    <div class="rail-section-head">
      <span>当前设备</span>
      <span class="text-btn">设备详情 ${icon("arrow-up-right", 11)}</span>
    </div>
    <div class="device-card">
      <div class="device-card-head">
        <div>
          <div class="device-card-title">苏A·8K327 车载终端</div>
          <div class="device-card-sub">车载硬盘录像终端 · 4 路输入</div>
        </div>
        <span class="pill success">${statusDot("success")}在线</span>
      </div>
      <div class="info-grid">
        ${infoCell("设备型号", "DS-M5504")}
        ${infoCell("视频通道", "4 路")}
        ${infoCell("软件版本", "V3.2.18")}
        ${infoCell("硬件版本", "H1.2")}
        ${infoCell("IP 地址", "192.168.1.108", true)}
        ${infoCell("设备 ID", "DR-8K327", true)}
      </div>
      <button class="btn btn-soft" type="button">${icon("replay", 14)}查看该设备录像 ${icon("arrow-right", 13)}</button>
    </div>
    <div class="rail-tip">
      ${icon("info", 14)}
      <span>可在在线回放中按日期查看该设备的录像片段。</span>
    </div>
  </aside>`;
}

function videoTile({
  channel,
  label,
  kind,
  selected = false,
  offline = false,
  quality = "1080P",
  meta = "14:06:32",
  controls = false,
}) {
  const uid = `v${serial++}`;
  const cls = [
    "video-tile",
    selected ? "selected" : "",
    offline ? "offline" : "",
    controls || selected ? "show-controls" : "",
  ]
    .filter(Boolean)
    .join(" ");
  const qualityChip = quality ? `<span class="tile-quality">${quality}</span>` : "";
  const offlineLayer = offline
    ? `<div class="tile-offline">
        <div class="tile-offline-inner">
          <span class="tile-offline-icon">${icon("video-off", 21)}</span>
          <span class="tile-offline-title">通道离线</span>
          <span class="tile-offline-note">未能获取 ${channel} 的视频流</span>
          <span class="retry">${icon("refresh", 12)}重试</span>
        </div>
      </div>`
    : "";
  const controlBar =
    controls || selected
      ? `<div class="tile-controls">
          <div class="tile-meta">
            <b>${channel} ${label}</b><span class="meta-dot"></span>
            <span class="mono">${meta}</span><span class="meta-dot"></span>
            <span>1080P · 25 fps</span>
          </div>
          <div class="tile-actions">
            <button class="tile-action accent" type="button" aria-label="暂停">${icon("pause", 13)}</button>
            <button class="tile-action" type="button" aria-label="静音">${icon("volume-x", 13)}</button>
            <button class="tile-action" type="button" aria-label="抓拍">${icon("camera", 13)}</button>
            <button class="tile-action" type="button" aria-label="放大">${icon("maximize", 12)}</button>
          </div>
        </div>`
      : "";
  return `
  <div class="${cls}">
    <div class="scene">${scene(kind, uid)}</div>
    <div class="video-tint"></div>
    ${offlineLayer}
    <div class="tile-top">
      <span class="tile-label">
        <span class="status-pip"></span>
        <span class="channel-no">${channel}</span><span>${label}</span>
      </span>
      ${qualityChip}
    </div>
    ${controlBar}
  </div>`;
}

function numberTile(n, selected = false) {
  return `<button type="button" class="${selected ? "active" : ""}">${n}</button>`;
}

function liveScreen() {
  return `
  <div class="screen" data-view="live">
    ${appbar("live")}
    <main class="live-layout">
      ${deviceRail()}
      <section class="live-main">
        <div class="workspace-toolbar">
          <div class="toolbar-context">
            <span class="context-device">${statusDot("success")}<span>苏A·8K327</span></span>
            <span class="pill accent">${icon("video", 12)}实时预览</span>
          </div>
          <span class="toolbar-divider"></span>
          <div class="tool-group">
            <span class="group-label">分格</span>
            <div class="segmented">
              ${numberTile(1)}
              ${numberTile(4, true)}
              ${numberTile(9)}
              ${numberTile(16)}
            </div>
          </div>
          <span class="toolbar-divider"></span>
          <div class="tool-group">
            <span class="group-label">码流</span>
            <span class="select">主码流 ${icon("chevron-down", 13)}</span>
          </div>
          <div class="toolbar-spacer"></div>
          <div class="toolbar-actions">
            <button class="toolbar-action" type="button">${icon("camera", 15)}抓拍</button>
            <button class="toolbar-action" type="button">${icon("bookmark", 15)}关键帧</button>
            <button class="toolbar-action" type="button">${icon("maximize", 14)}全屏</button>
            <button class="toolbar-action" type="button" aria-label="更多">${icon("more", 16)}</button>
            <button class="toolbar-action" type="button" aria-label="参数配置">${icon("settings", 15)}</button>
          </div>
        </div>
        <div class="video-stage">
          <div class="video-grid">
            ${videoTile({ channel: "CH01", label: "前视", kind: "front", selected: true, meta: "14:06:32" })}
            ${videoTile({ channel: "CH02", label: "驾驶室", kind: "cabin" })}
            ${videoTile({ channel: "CH03", label: "后视", kind: "rear", offline: true, quality: "" })}
            ${videoTile({ channel: "CH04", label: "右侧", kind: "side" })}
          </div>
        </div>
      </section>
    </main>
    ${statusbar(
      [
        statusItem(`${statusDot("success")}就绪 · 正在预览 3 路`),
        statusItem("1 路通道离线"),
        statusItem("抓拍保存至 snapshots/"),
      ],
      [
        statusItem("延迟 38 ms"),
        statusItem("FFmpeg 已就绪"),
        statusItem(`${icon("shield", 12)}管理员模式`),
      ],
    )}
  </div>`;
}

function flowSteps(active, completed = []) {
  const labels = ["选择录像", "播放定位", "导出任务"];
  return labels
    .map((label, i) => {
      const step = i + 1;
      const state = step === active ? "active" : completed.includes(step) ? "done" : "";
      const symbol = completed.includes(step) ? icon("check", 11) : step;
      return `${i > 0 ? '<span class="flow-line"></span>' : ""}
        <span class="flow-step ${state}"><span class="num">${symbol}</span><span>${label}</span></span>`;
    })
    .join("");
}

function calendarDays() {
  const start = new Date(Date.UTC(2026, 11, 1));
  const mondayOffset = (start.getUTCDay() + 6) % 7;
  const recorded = new Set([15, 16, 18, 21, 22, 24, 26, 27, 28, 29, 30]);
  const cells = [];
  for (let i = 0; i < 35; i += 1) {
    const dayNumber = i - mondayOffset + 1;
    const isCurrent = dayNumber >= 1 && dayNumber <= 31;
    const weekday = i % 7;
    const displayDay = isCurrent ? dayNumber : dayNumber <= 0 ? 30 + dayNumber : dayNumber - 31;
    const classes = ["cal-day"];
    if (!isCurrent) classes.push("muted");
    if (weekday >= 5) classes.push("weekend");
    if (isCurrent && recorded.has(dayNumber)) classes.push("has-rec");
    if (isCurrent && dayNumber === 29) classes.push("selected");
    if (isCurrent && dayNumber === 29) classes.push("today");
    cells.push(`<span class="${classes.join(" ")}">${displayDay}</span>`);
  }
  return cells.join("");
}

function channelCell(index, name) {
  return `<div class="channel-cell ch${index}"><span class="channel-mark"></span><b>CH0${index}</b><span>${name}</span></div>`;
}

function queryRows() {
  const names = ["前视", "驾驶室", "后视", "右侧"];
  const groups = [
    {
      start: "14:02:00",
      end: "14:12:00",
      duration: "10:00",
      sizes: ["286.4 MB", "251.8 MB", "243.1 MB", "267.9 MB"],
      types: [
        ["danger", "碰撞报警"],
        ["warning", "急刹报警"],
        ["normal", "普通录像"],
        ["normal", "普通录像"],
      ],
      selected: true,
    },
    {
      start: "14:12:00",
      end: "14:24:00",
      duration: "12:00",
      sizes: ["342.6 MB", "318.2 MB", "329.5 MB", "351.0 MB"],
      types: [
        ["normal", "普通录像"],
        ["normal", "普通录像"],
        ["warning", "超速报警"],
        ["normal", "普通录像"],
      ],
    },
    {
      start: "14:24:00",
      end: "14:36:00",
      duration: "12:00",
      sizes: ["298.3 MB", "276.9 MB", "304.8 MB", "281.5 MB"],
      types: [
        ["normal", "普通录像"],
        ["normal", "普通录像"],
        ["normal", "手动录像"],
        ["normal", "普通录像"],
      ],
    },
  ];
  const rows = [];
  groups.forEach((group) => {
    for (let i = 0; i < 4; i += 1) {
      const type = group.types[i];
      const typeHtml =
        type[0] === "normal"
          ? `<span class="pill neutral">${type[1]}</span>`
          : `<span class="pill ${type[0]}">${statusDot(type[0])}${type[1]}</span>`;
      rows.push(`
        <tr class="${group.selected ? "selected" : ""}">
          <td class="check-cell"><span class="checkbox${group.selected ? " checked" : ""}">${group.selected ? icon("check", 10) : ""}</span></td>
          <td>${channelCell(i + 1, names[i])}</td>
          <td class="time-cell">${group.start}</td>
          <td class="time-cell">${group.end}</td>
          <td class="duration-cell">${group.duration}</td>
          <td>${typeHtml}</td>
          <td><span class="state-cell">${statusDot("success")}可回放</span></td>
          <td class="size-cell">${group.sizes[i]}</td>
        </tr>`);
    }
  });
  return rows.join("");
}

function queryScreen() {
  return `
  <div class="screen" data-view="query">
    ${appbar("online")}
    <main class="workspace-page">
      <div class="workspace-bar">
        <div class="workspace-heading">
          <h1>选择录像</h1><span class="slash">/</span><span class="crumb">在线回放</span>
        </div>
        <div class="flow-steps">${flowSteps(1)}</div>
      </div>
      <div class="query-page">
        <aside class="filter-panel">
          <div class="filter-head">
            <h2>查询条件</h2>
            <span class="text-btn">重置</span>
          </div>
          <div class="filter-block">
            <span class="form-label">设备</span>
            <div class="device-picker">
              <span class="picker-icon">${icon("dvr", 16)}</span>
              <div class="picker-copy">
                <div class="picker-name">苏A·8K327 车载终端</div>
                <div class="picker-meta">192.168.1.108 · 4 通道 · 在线</div>
              </div>
              ${icon("chevron-down", 14)}
            </div>
          </div>
          <div class="filter-block">
            <div class="date-grid">
              <div>
                <span class="form-label">开始时间</span>
                <div class="date-field">
                  ${icon("calendar", 14)}
                  <div class="date-copy">
                    <span class="date-value">2026-12-29</span>
                    <span class="date-time">00:00:00</span>
                  </div>
                </div>
              </div>
              <div>
                <span class="form-label">结束时间</span>
                <div class="date-field">
                  ${icon("calendar", 14)}
                  <div class="date-copy">
                    <span class="date-value">2026-12-29</span>
                    <span class="date-time">23:59:59</span>
                  </div>
                </div>
              </div>
            </div>
            <div class="quick-chips">
              <span class="chip active">今天</span>
              <span class="chip">近 3 天</span>
              <span class="chip">近 7 天</span>
              <span class="chip">本月</span>
            </div>
          </div>
          <div class="calendar">
            <div class="cal-head">
              <div class="cal-title">2026 年 12 月<span>DEC</span></div>
              <div class="cal-nav">
                <span class="icon-btn sm">${icon("chevron-left", 14)}</span>
                <span class="icon-btn sm">${icon("chevron-right", 14)}</span>
              </div>
            </div>
            <div class="cal-week"><span>一</span><span>二</span><span>三</span><span>四</span><span>五</span><span>六</span><span>日</span></div>
            <div class="cal-grid">${calendarDays()}</div>
          </div>
          <div class="date-grid" style="margin-top: 13px">
            <div>
              <span class="form-label">通道</span>
              <span class="select" style="display: flex; width: 100%">全部通道 ${icon("chevron-down", 13)}</span>
            </div>
            <div>
              <span class="form-label">录像类型</span>
              <span class="select" style="display: flex; width: 100%">全部类型 ${icon("chevron-down", 13)}</span>
            </div>
          </div>
          <div class="availability">
            <div class="avail-head">
              <span>有录像的日期</span>
              <span class="avail-count">11 天</span>
            </div>
            <div class="avail-dates">
              ${[15, 16, 18, 21, 22, 24, 26, 27, 28, 29, 30]
                .map(
                  (day) =>
                    `<span class="avail-date${day === 29 ? " active" : ""}">12/${String(day).padStart(2, "0")}</span>`,
                )
                .join("")}
            </div>
            <div class="avail-note">
              ${icon("info", 12)}
              <span>先查有录像的日期，再点选日期读取当天片段。</span>
            </div>
          </div>
          <div class="filter-foot">
            <button class="btn btn-primary btn-lg" type="button">${icon("search", 15)}查询录像</button>
          </div>
        </aside>
        <section class="results-panel">
          <div class="results-head">
            <div class="results-title">
              <h2>录像片段</h2>
              <span class="results-meta">2026-12-29 · 4 个通道 · 12 个片段</span>
            </div>
            <div class="results-tools">
              <label class="search-field">
                ${icon("search", 14)}
                <input type="text" placeholder="搜索通道 / 报警类型" readonly>
              </label>
              <span class="icon-btn" style="width: 34px; height: 34px">${icon("settings", 15)}</span>
            </div>
          </div>
          <div class="table-card">
            <div class="table-scroll">
              <table class="results-table">
                <colgroup>
                  <col style="width: 5.2%" />
                  <col style="width: 15%" />
                  <col style="width: 13%" />
                  <col style="width: 13%" />
                  <col style="width: 10%" />
                  <col style="width: 16.5%" />
                  <col style="width: 13%" />
                  <col style="width: 14.3%" />
                </colgroup>
                <thead>
                  <tr>
                    <th class="check-cell"><span class="checkbox partial">${icon("minus", 10)}</span></th>
                    <th>通道</th>
                    <th>开始时间</th>
                    <th>结束时间</th>
                    <th>时长</th>
                    <th>类型 / 报警</th>
                    <th>状态</th>
                    <th>大小</th>
                  </tr>
                </thead>
                <tbody>
                  ${queryRows()}
                </tbody>
              </table>
            </div>
            <div class="selection-bar">
              <div class="selection-info">
                <span class="check-circle">${icon("check", 12)}</span>
                <span>已选 <strong>4</strong> 段录像</span>
                <span class="selection-divider"></span>
                <span>同时段 <strong>14:02 – 14:12</strong></span>
                <span class="selection-divider"></span>
                <span>预计 1.0 GB</span>
              </div>
              <div class="selection-actions">
                <button class="btn btn-secondary" type="button">${icon("download", 14)}导出所选</button>
                <button class="btn btn-primary" type="button">${icon("play", 13)}开始回放</button>
              </div>
            </div>
          </div>
        </section>
      </div>
    </main>
    ${statusbar(
      [
        statusItem(`${statusDot("success")}查询完成 · 已找到 12 个录像片段`),
        statusItem("数据来自 192.168.1.108"),
      ],
      [statusItem("设备在线 2 台"), statusItem("FFmpeg 已就绪"), statusItem(`${icon("shield", 12)}管理员模式`)],
    )}
  </div>`;
}

function timelineEvents() {
  const events = [
    [22, "warning"],
    [38, "danger"],
    [55, "warning"],
    [72, "warning"],
    [88, "danger"],
  ];
  return events.map(([pos, kind]) => `<span class="timeline-event ${kind}" style="left:${pos}%"></span>`).join("");
}

function playerScreen(mapAccent) {
  const uid = `map${serial++}`;
  return `
  <div class="screen" data-view="player">
    ${appbar("online")}
    <main class="workspace-page">
      <div class="workspace-bar">
        <button class="btn btn-ghost btn-sm" type="button" style="margin-left: -8px">${icon("arrow-left", 14)}返回查询</button>
        <div class="workspace-heading" style="min-width: 168px">
          <h1>播放与定位</h1><span class="slash">/</span><span class="crumb">在线回放</span>
        </div>
        <div class="flow-steps">${flowSteps(2, [1])}</div>
        <div class="workspace-actions">
          <span class="appbar-chip">${icon("clock", 13)}<span>第 2 / 3 组</span></span>
          <button class="btn btn-soft btn-sm" type="button">${icon("download", 13)}导出本时段</button>
        </div>
      </div>
      <div class="player-layout">
        <section class="stage-shell">
          <div class="player-grid">
            ${videoTile({ channel: "CH01", label: "前视", kind: "front", selected: true, quality: "1080P", meta: "14:06:32" })}
            ${videoTile({ channel: "CH02", label: "驾驶室", kind: "cabin", quality: "720P" })}
            ${videoTile({ channel: "CH03", label: "后视", kind: "rear", quality: "720P" })}
            ${videoTile({ channel: "CH04", label: "右侧", kind: "side", quality: "720P" })}
          </div>
          <div class="transport-card">
            <div class="transport-row">
              <button class="transport-btn primary" type="button">${icon("pause", 12)}暂停</button>
              <button class="transport-btn icon-only" type="button" aria-label="停止">${icon("stop", 12)}</button>
              <button class="transport-btn icon-only" type="button" aria-label="上一组">${icon("skip-back", 14)}</button>
              <button class="transport-btn icon-only" type="button" aria-label="下一组">${icon("skip-forward", 14)}</button>
              <span class="transport-time">14:06:32 <span class="total">/ 10:00</span></span>
              <span class="select transport-speed" style="margin-left: 4px">1.0× ${icon("chevron-down", 12)}</span>
              <div class="transport-spacer"></div>
              <button class="transport-btn" type="button">${icon("camera", 14)}抓图</button>
              <div class="volume-control">
                ${icon("volume", 15)}
                <span class="volume-track"></span>
              </div>
              <span class="transport-sep"></span>
              <span class="select transport-select" style="height: 31px; background: var(--stage-control); border-color: var(--stage-border); color: var(--stage-text)">${icon("grid", 14)}4 分格 ${icon("chevron-down", 12)}</span>
              <button class="transport-btn icon-only" type="button" aria-label="全屏">${icon("maximize", 13)}</button>
            </div>
            <div class="timeline">
              <span class="timeline-track"></span>
              <span class="timeline-buffer"></span>
              <span class="timeline-progress"></span>
              ${timelineEvents()}
              <span class="timeline-tooltip">14:06:32</span>
              <span class="timeline-handle"></span>
            </div>
            <div class="timeline-labels">
              <span>14:02:00</span>
              <span class="buffer-label">已缓冲 72%</span>
              <span>14:12:00</span>
            </div>
          </div>
          <div class="sensors-strip">
            <span class="sensors-title">${icon("activity", 14)}传感器与 IO</span>
            <div class="sensor-values">
              <span class="sensor-chip">速度 <b>42 km/h</b></span>
              <span class="sensor-chip">电压 <b>12.4 V</b></span>
              <span class="sensor-chip">转速 <b>1860 rpm</b></span>
              <span class="sensor-chip">IO <b>1 / 4</b></span>
            </div>
            <span class="sensors-expand">展开 ${icon("chevron-down", 12)}</span>
          </div>
        </section>
        <aside class="context-panel">
          <div class="context-tabs">
            <span class="context-tab active">${icon("map", 14)}轨迹地图<span class="tab-count">4</span></span>
            <span class="context-tab">${icon("video", 14)}通道<span class="tab-count">4</span></span>
            <span class="icon-btn sm">${icon("settings", 14)}</span>
          </div>
          <div class="map-wrap">
            ${mapSvg(mapAccent, uid)}
            <span class="map-chip top-left">${statusDot("accent")}轨迹回放</span>
            <span class="map-chip top-right">高德地图 ${icon("chevron-down", 11)}</span>
            <div class="map-north">N</div>
            <span class="map-chip bottom-left">
              <span class="legend-item"><span class="legend-dot start"></span>起点</span>
              <span class="legend-item"><span class="legend-dot played"></span>已播放</span>
              <span class="legend-item"><span class="legend-dot alarm"></span>报警</span>
            </span>
            <span class="map-chip bottom-right">${icon("settings", 12)}地图设置</span>
          </div>
          <div class="events">
            <div class="events-head"><h3>关键事件</h3><span class="count">3 条记录</span></div>
            <div class="events-list">
              <div class="event-row">
                <span class="event-time">14:05:18</span>
                <span class="event-icon warning">${icon("alert-triangle", 14)}</span>
                <div class="event-copy">
                  <div class="event-title">急刹报警</div>
                  <div class="event-meta">速度 58 → 21 km/h · 0.9 g</div>
                </div>
              </div>
              <div class="event-row">
                <span class="event-time">14:06:08</span>
                <span class="event-icon danger">${icon("alert-circle", 14)}</span>
                <div class="event-copy">
                  <div class="event-title">碰撞报警</div>
                  <div class="event-meta">纵向加速度 1.42 g · 持续 0.4 s</div>
                </div>
              </div>
              <div class="event-row">
                <span class="event-time">14:07:46</span>
                <span class="event-icon accent">${icon("map-pin", 14)}</span>
                <div class="event-copy">
                  <div class="event-title">进入限速区</div>
                  <div class="event-meta">限速 60 km/h · 当前 72 km/h</div>
                </div>
              </div>
            </div>
            <div class="events-foot">
              <span>点击事件可定位到录像时刻</span>
              <span class="text-btn">查看全部 ${icon("chevron-right", 11)}</span>
            </div>
          </div>
        </aside>
      </div>
    </main>
    ${statusbar(
      [
        statusItem(`${statusDot("success")}同步回放中 · 4 通道`),
        statusItem("2026-12-29 14:02 – 14:12"),
        statusItem("主时钟 1.0×"),
      ],
      [statusItem("磁盘 I/O 12.6 MB/s"), statusItem("FFmpeg 已就绪"), statusItem(`${icon("shield", 12)}管理员模式`)],
    )}
  </div>`;
}

function documentFor(theme, view) {
  serial = { a: 100, b: 300, c: 500, d: 700 }[theme.id] ?? 100;
  currentBrand = theme.brand;
  const screens = {
    live: liveScreen(),
    query: queryScreen(),
    player: playerScreen(theme.mapAccent),
  };
  const themeCss = fs.readFileSync(path.join(cssDir, theme.themeCss), "utf8");
  return `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=1440, initial-scale=1">
  <title>DvrMangerTool UI 概念 ${theme.overview} · ${theme.short}</title>
  <style>
${baseCss}
${themeCss}
  </style>
</head>
<body>
  ${screens.live}
  ${screens.query}
  ${screens.player}
  <script>
    (() => {
      const requested = new URLSearchParams(location.search).get("view");
      const views = ["live", "query", "player"];
      const view = views.includes(requested) ? requested : "live";
      document.querySelectorAll(".screen").forEach((screen) => {
        screen.hidden = screen.dataset.view !== view;
      });
    })();
  </script>
</body>
</html>`;
}

for (const theme of themes) {
  const file = path.join(outDir, `${theme.file}.html`);
  fs.writeFileSync(file, documentFor(theme, "live"), "utf8");
  console.log(`wrote ${path.relative(process.cwd(), file)}`);
}
