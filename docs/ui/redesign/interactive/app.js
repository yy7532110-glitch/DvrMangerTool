/* DvrMangerTool · Liquid Glass interactive prototype (demo data only). */
(() => {
  "use strict";

  const { icon, brandMark, scene, mapSvg } = window.LGArt;
  const app = document.getElementById("app");
  const modalRoot = document.getElementById("modal-root");
  const toastHost = document.getElementById("toast-host");
  const cinemaExitHost = document.getElementById("cinema-exit-host");

  const TODAY = { y: 2026, m: 12, d: 29 };
  const LAYOUTS = [1, 4, 9, 16];
  const MONTH_EN = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
  const QUICK_LABELS = { today: "今天", "3d": "近 3 天", "7d": "近 7 天", month: "本月" };
  const MAP_PROVIDERS = ["高德地图", "百度地图", "谷歌地图"];
  const BRAND = { from: "#8ce3ff", mid: "#3b8dff", to: "#6c63ff" };
  const CHANNELS = {
    1: { name: "前视", kind: "front" },
    2: { name: "驾驶室", kind: "cabin" },
    3: { name: "后视", kind: "rear" },
    4: { name: "右侧", kind: "side" },
  };
  const LOCAL_SOURCES = [
    { id: "disk-main", name: "录像盘 · 主存储分区", meta: "GENERAL · 128 GB · 已挂载" },
    { id: "folder-backup", name: "本地文件夹 · 录像备份", meta: "D:/DVR_Backup · 今日已同步" },
    { id: "downloads", name: "已下载文件", meta: "12 个本地录像文件" },
  ];

  const devices = [
    {
      id: "d1",
      name: "苏A·8K327 车载终端",
      ip: "192.168.1.108",
      port: 5677,
      channels: 4,
      online: true,
      model: "DS-M5504",
      firmware: "V3.2.18",
      hardware: "H1.2",
      devId: "DR-8K327",
    },
    {
      id: "d2",
      name: "沪B·7M210 测试终端",
      ip: "192.168.1.132",
      port: 5677,
      channels: 4,
      online: true,
      model: "DS-M5504",
      firmware: "V3.2.12",
      hardware: "H1.2",
      devId: "DR-7M210",
    },
    {
      id: "d3",
      name: "车库备用机",
      ip: "192.168.1.164",
      port: 5677,
      channels: 2,
      online: false,
      model: "DS-M5202",
      firmware: "V2.9.08",
      hardware: "H1.0",
      devId: "DR-0B164",
    },
  ];

  const GROUP_TEMPLATES = [
    {
      start: "14:02:00",
      end: "14:12:00",
      sizes: [286.4, 251.8, 243.1, 267.9],
      types: [
        { label: "碰撞报警", category: "alarm", tone: "danger" },
        { label: "急刹报警", category: "alarm", tone: "warning" },
        { label: "普通录像", category: "normal", tone: "neutral" },
        { label: "普通录像", category: "normal", tone: "neutral" },
      ],
    },
    {
      start: "14:12:00",
      end: "14:24:00",
      sizes: [342.6, 318.2, 329.5, 351.0],
      types: [
        { label: "普通录像", category: "normal", tone: "neutral" },
        { label: "普通录像", category: "normal", tone: "neutral" },
        { label: "超速报警", category: "alarm", tone: "warning" },
        { label: "普通录像", category: "normal", tone: "neutral" },
      ],
    },
    {
      start: "14:24:00",
      end: "14:36:00",
      sizes: [298.3, 276.9, 304.8, 281.5],
      types: [
        { label: "普通录像", category: "normal", tone: "neutral" },
        { label: "普通录像", category: "normal", tone: "neutral" },
        { label: "手动录像", category: "manual", tone: "neutral" },
        { label: "普通录像", category: "normal", tone: "neutral" },
      ],
    },
  ];

  const QUICK_RANGES = {
    today: { from: { ...TODAY }, to: { ...TODAY }, fromTime: "00:00:00", toTime: "23:59:59" },
    "3d": {
      from: shiftDate(TODAY, -2),
      to: { ...TODAY },
      fromTime: "00:00:00",
      toTime: "23:59:59",
    },
    "7d": {
      from: shiftDate(TODAY, -6),
      to: { ...TODAY },
      fromTime: "00:00:00",
      toTime: "23:59:59",
    },
    month: {
      from: { y: TODAY.y, m: TODAY.m, d: 1 },
      to: { ...TODAY },
      fromTime: "00:00:00",
      toTime: "23:59:59",
    },
  };

  let seq = 1;
  let cinemaTarget = null;
  let modalCloseTimer = null;
  let onboardingShown = false;
  let lastTick = performance.now();

  /* ------------------------------------------------------------------ */
  /* Small utilities                                                     */
  /* ------------------------------------------------------------------ */

  function esc(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function uid(prefix = "u") {
    return `${prefix}${seq++}`;
  }

  function pad2(n) {
    return String(n).padStart(2, "0");
  }

  function timeStr(totalSeconds) {
    const sec = ((Math.floor(totalSeconds) % 86400) + 86400) % 86400;
    return `${pad2(Math.floor(sec / 3600))}:${pad2(Math.floor((sec % 3600) / 60))}:${pad2(sec % 60)}`;
  }

  function parseTime(text) {
    const [h, m, s] = text.split(":").map(Number);
    return h * 3600 + m * 60 + s;
  }

  function durationClock(totalSeconds) {
    const sec = Math.max(0, Math.round(totalSeconds));
    return `${pad2(Math.floor(sec / 60))}:${pad2(sec % 60)}`;
  }

  function formatGB(mb) {
    return `${(mb / 1024).toFixed(1)} GB`;
  }

  function formatSize(mb) {
    return `${mb.toFixed(1)} MB`;
  }

  function sumBy(items, pick) {
    return items.reduce((sum, item) => sum + pick(item), 0);
  }

  function statusDot(tone = "success") {
    return `<span class="dot ${tone}"></span>`;
  }

  function statusItem(html) {
    return `<span class="status-item">${html}</span>`;
  }

  function shiftDate(date, days) {
    const d = new Date(Date.UTC(date.y, date.m - 1, date.d + days));
    return { y: d.getUTCFullYear(), m: d.getUTCMonth() + 1, d: d.getUTCDate() };
  }

  function dateKey(date) {
    return `${date.y}-${pad2(date.m)}-${pad2(date.d)}`;
  }

  function sameDate(a, b) {
    return a && b && a.y === b.y && a.m === b.m && a.d === b.d;
  }

  function daysInMonth(y, m) {
    return new Date(Date.UTC(y, m, 0)).getUTCDate();
  }

  function recordedDays(y, m) {
    if (y === 2026 && m === 12) {
      return new Set([15, 16, 18, 21, 22, 24, 26, 27, 28, 29, 30]);
    }
    const max = daysInMonth(y, m);
    return new Set([3, 5, 8, 11, 14, 16, 19, 22, 24, 27, 29].filter((day) => day <= max));
  }

  function addMonth(view, delta) {
    const total = view.y * 12 + (view.m - 1) + delta;
    return { y: Math.floor(total / 12), m: (total % 12) + 1 };
  }

  function channelName(ch) {
    return CHANNELS[ch]?.name || `通道 ${ch}`;
  }

  function channelKind(ch) {
    return ["front", "cabin", "rear", "side"][(ch - 1) % 4];
  }

  function channelCode(ch) {
    return `CH${pad2(ch)}`;
  }

  /* ------------------------------------------------------------------ */
  /* Demo data models                                                    */
  /* ------------------------------------------------------------------ */

  function quickRange(key) {
    const range = QUICK_RANGES[key] || QUICK_RANGES.today;
    return {
      from: dateKey(range.from),
      to: dateKey(range.to),
      fromTime: range.fromTime,
      toTime: range.toTime,
    };
  }

  function makePlayerState() {
    return {
      playing: true,
      elapsed: 272,
      speed: 1,
      volume: 70,
      muted: false,
      grid: 4,
      focusChannel: 1,
      contextTab: "map",
      sensorsOpen: false,
      mapProvider: 0,
      currentGroup: 0,
      clipIds: [],
    };
  }

  function taskName(clip) {
    const start = clip.startLabel.replace(/:/g, "");
    const end = clip.endLabel.replace(/:/g, "");
    return `${channelCode(clip.ch)}_${clip.chName}_${start}-${end}.mp4`;
  }

  function makeExportInfo(mode) {
    const info = {
      path: `D:/DVR_Export/${dateKey(TODAY).replace(/-/g, "")}`,
      tasks: [],
      running: false,
    };
    if (mode === "online") {
      info.tasks.push({
        id: "seed-online-task",
        clipId: null,
        name: "CH01_前视_140200-141200.mp4",
        ch: 1,
        chName: "前视",
        startLabel: "14:02:00",
        endLabel: "14:12:00",
        sizeMB: 286.4,
        progress: 100,
        status: "done",
      });
    }
    return info;
  }

  function makeReplayState(mode) {
    const range = quickRange("today");
    return {
      mode,
      view: "query",
      deviceId: "d1",
      sourceId: "disk-main",
      selectedDate: { ...TODAY },
      calView: { y: TODAY.y, m: TODAY.m },
      quick: "today",
      dateRange: range,
      filters: { channel: "all", type: "all" },
      search: "",
      clips: [],
      selectedIds: new Set(),
      queryLoading: false,
      player: makePlayerState(),
      exportInfo: makeExportInfo(mode),
    };
  }

  const state = {
    workspace: "live",
    live: {
      deviceId: "d1",
      layout: 4,
      stream: "main",
      search: "",
      selectedChannel: 1,
      tiles: {},
      scanning: false,
    },
    online: makeReplayState("online"),
    local: makeReplayState("local"),
  };

  function buildClips(mode, date) {
    const clips = [];
    GROUP_TEMPLATES.forEach((group, groupIndex) => {
      const startSec = parseTime(group.start);
      const endSec = parseTime(group.end);
      for (let ch = 1; ch <= 4; ch += 1) {
        const type = group.types[ch - 1];
        clips.push({
          id: `${mode}-${dateKey(date)}-g${groupIndex}-ch${ch}`,
          mode,
          ch,
          chName: channelName(ch),
          chKind: channelKind(ch),
          startSec,
          endSec,
          startLabel: group.start,
          endLabel: group.end,
          durationSec: endSec - startSec,
          durationLabel: durationClock(endSec - startSec),
          sizeMB: group.sizes[ch - 1],
          typeLabel: type.label,
          category: type.category,
          tone: type.tone,
          dateKey: dateKey(date),
          groupIndex,
        });
      }
    });
    return clips;
  }

  function loadClipsForQuery(ws, resetSelection = true) {
    const r = state[ws];
    const date = r.selectedDate;
    let hasData = recordedDays(date.y, date.m).has(date.d);
    if (ws === "online") {
      const device = deviceById(r.deviceId);
      if (!device || !device.online) hasData = false;
    }
    if (!hasData) {
      r.clips = [];
      r.selectedIds.clear();
      r.queryLoading = false;
      r.player = makePlayerState();
      return;
    }
    r.clips = buildClips(ws, date);
    const valid = new Set(r.clips.map((clip) => clip.id));
    if (resetSelection) {
      r.selectedIds = new Set(r.clips.slice(0, 8).map((clip) => clip.id));
    } else {
      r.selectedIds = new Set([...r.selectedIds].filter((id) => valid.has(id)));
    }
    r.player = makePlayerState();
  }

  loadClipsForQuery("online", true);
  loadClipsForQuery("local", true);

  function deviceById(id) {
    return devices.find((device) => device.id === id);
  }

  function liveDevice() {
    return deviceById(state.live.deviceId) || devices[0];
  }

  function localSource(id) {
    return LOCAL_SOURCES.find((source) => source.id === id) || LOCAL_SOURCES[0];
  }

  function onlineCount() {
    return devices.filter((device) => device.online).length;
  }

  function totalTaskCount() {
    return state.online.exportInfo.tasks.length + state.local.exportInfo.tasks.length;
  }

  function ensureTileState(device, ch) {
    const key = `${device.id}:${ch}`;
    if (!state.live.tiles[key]) {
      state.live.tiles[key] = {
        offline: !device.online || (device.id === "d1" && ch === 3),
        paused: false,
        audio: false,
        connecting: false,
      };
    }
    return state.live.tiles[key];
  }

  function visibleDevices() {
    const query = state.live.search.trim().toLowerCase();
    if (!query) return devices;
    return devices.filter((device) =>
      `${device.name} ${device.ip} ${device.devId}`.toLowerCase().includes(query),
    );
  }

  function visibleClips(ws) {
    const r = state[ws];
    const query = r.search.trim().toLowerCase();
    return r.clips.filter((clip) => {
      if (r.filters.channel !== "all" && String(clip.ch) !== r.filters.channel) return false;
      if (r.filters.type !== "all" && clip.category !== r.filters.type) return false;
      if (
        query &&
        !`${channelCode(clip.ch)} ${clip.chName} ${clip.typeLabel} ${clip.startLabel} ${clip.endLabel}`
          .toLowerCase()
          .includes(query)
      ) {
        return false;
      }
      return true;
    });
  }

  function selectedClips(ws) {
    const r = state[ws];
    return r.clips.filter((clip) => r.selectedIds.has(clip.id));
  }

  function groupClips(clips) {
    const sorted = [...clips].sort((a, b) => a.startSec - b.startSec || a.ch - b.ch);
    const groups = [];
    const byStart = new Map();
    sorted.forEach((clip) => {
      let group = byStart.get(clip.startSec);
      if (!group) {
        group = {
          startSec: clip.startSec,
          endSec: clip.endSec,
          clips: [],
        };
        byStart.set(clip.startSec, group);
        groups.push(group);
      }
      group.endSec = Math.max(group.endSec, clip.endSec);
      group.clips.push(clip);
    });
    return groups;
  }

  function playerGroups(ws) {
    const r = state[ws];
    const allowed = new Set(r.player.clipIds);
    return groupClips(r.clips.filter((clip) => allowed.has(clip.id)));
  }

  function playerGroup(ws) {
    const groups = playerGroups(ws);
    if (!groups.length) return null;
    const p = state[ws].player;
    p.currentGroup = Math.max(0, Math.min(groups.length - 1, p.currentGroup));
    return groups[p.currentGroup];
  }

  function playerIndex(ws) {
    const groups = playerGroups(ws);
    if (!groups.length) return -1;
    return Math.max(0, Math.min(groups.length - 1, state[ws].player.currentGroup));
  }

  /* ------------------------------------------------------------------ */
  /* App chrome                                                          */
  /* ------------------------------------------------------------------ */

  function bootShell() {
    app.innerHTML = [
      '<header id="appbar" class="appbar glass-sheen"></header>',
      '<main id="workspace-root" class="workspace-host"></main>',
      '<footer id="statusbar" class="statusbar"></footer>',
      '<div class="night-stars" aria-hidden="true"></div>',
    ].join("");
  }

  function headerHtml() {
    const tabs = [
      ["live", "video", "实时预览"],
      ["online", "replay", "在线回放"],
      ["local", "local", "本地回放"],
    ];
    const tasks = totalTaskCount();
    const dark = document.documentElement.classList.contains("theme-dark");
    const themeHint = dark ? "切换到浅色玻璃" : "切换到星夜玻璃";
    return `
      <button class="brand" type="button" data-action="go-live" aria-label="回到实时预览">
        <span class="brand-mark">${brandMark(BRAND)}</span>
        <span class="brand-copy">
          <span class="brand-title">DvrMangerTool</span>
          <span class="brand-sub">车载 DVR 工作台</span>
        </span>
      </button>
      <nav class="primary-nav" aria-label="一级工作区">
        ${tabs
          .map(
            ([key, iconName, label]) => `
          <button class="nav-item${state.workspace === key ? " active" : ""}" type="button" data-action="nav" data-workspace="${key}" aria-pressed="${state.workspace === key}">
            ${icon(iconName, 16)}<span>${label}</span>
          </button>`,
          )
          .join("")}
      </nav>
      <div class="appbar-right">
        <span class="appbar-chip">${icon("video", 14)}<span>${onlineCount()} 台设备在线</span></span>
        <button class="appbar-chip" type="button" data-action="open-tasks" title="打开导出任务">
          ${icon("download", 13)}<span>导出任务</span><span class="badge${tasks ? "" : " soft"}">${tasks}</span>
        </button>
        <button class="appbar-chip theme-toggle" type="button" data-action="toggle-theme" title="${themeHint}" aria-label="${themeHint}">${icon(dark ? "sun" : "moon", 15)}</button>
        <span class="appbar-chip">${icon("shield", 14)}<span>管理员</span></span>
      </div>`;
  }

  function footerHtml(left, right) {
    return `
      <div class="status-left">${left.join('<span class="status-sep"></span>')}</div>
      <div class="status-right">${right.join('<span class="status-sep"></span>')}</div>`;
  }

  function renderFooterBar() {
    const bar = document.getElementById("statusbar");
    if (!bar) return;
    const rights = [
      statusItem(`${onlineCount()} 台设备在线`),
      statusItem("FFmpeg 已就绪"),
      statusItem(`${icon("shield", 12)}管理员模式`),
    ];
    if (state.workspace === "live") {
      const device = liveDevice();
      const layout = state.live.layout;
      let playing = 0;
      let offline = 0;
      for (let ch = 1; ch <= layout; ch += 1) {
        const tile = ch <= device.channels ? ensureTileState(device, ch) : null;
        if (!tile || tile.offline || tile.connecting) offline += 1;
        else if (!tile.paused) playing += 1;
      }
      bar.innerHTML = footerHtml(
        [
          statusItem(`${statusDot("success")}就绪 · 正在预览 ${playing} 路`),
          statusItem(offline ? `${offline} 路通道离线` : "全部通道在线"),
          statusItem("抓拍保存至 snapshots/"),
        ],
        [statusItem("延迟 38 ms"), ...rights.slice(1)],
      );
      return;
    }
    const ws = state.workspace;
    const r = state[ws];
    const label = ws === "online" ? "在线回放" : "本地回放";
    if (r.view === "query") {
      let left;
      if (r.queryLoading) {
        left = [statusItem(`${statusDot("accent")}正在查询录像…`), statusItem(label)];
      } else if (!r.clips.length) {
        left = [statusItem(`${statusDot("warning")}未找到录像片段`), statusItem(dateKey(r.selectedDate))];
      } else {
        left = [
          statusItem(`${statusDot("success")}查询完成 · 已找到 ${r.clips.length} 个录像片段`),
          statusItem(ws === "online" ? `数据来自 ${deviceById(r.deviceId)?.ip || "-"}` : localSource(r.sourceId).meta),
        ];
      }
      bar.innerHTML = footerHtml(left, rights);
      return;
    }
    if (r.view === "player") {
      const group = playerGroup(ws);
      if (!group) {
        bar.innerHTML = footerHtml([statusItem(`${statusDot("warning")}暂无可播放片段`)], rights);
        return;
      }
      const p = r.player;
      bar.innerHTML = footerHtml(
        [
          statusItem(`${statusDot(p.playing ? "success" : "warning")}${p.playing ? "同步回放中" : "回放已暂停"} · ${group.clips.length} 通道`),
          statusItem(`${dateKey(r.selectedDate)} ${timeStr(group.startSec)} – ${timeStr(group.endSec)}`),
          statusItem(`主时钟 ${p.speed}×`),
        ],
        rights,
      );
      return;
    }
    const ex = r.exportInfo;
    const done = ex.tasks.filter((task) => task.status === "done").length;
    let prefix = "暂无导出任务";
    let tone = "warning";
    if (ex.running) {
      prefix = `导出中 · 已完成 ${done} / ${ex.tasks.length}`;
      tone = "accent";
    } else if (ex.tasks.length) {
      prefix = done === ex.tasks.length ? "全部导出完成" : "导出队列已暂停";
      tone = done === ex.tasks.length ? "success" : "warning";
    }
    bar.innerHTML = footerHtml(
      [
        statusItem(`${statusDot(tone)}${prefix}`),
        statusItem(`${label} · ${ex.path}`),
      ],
      rights,
    );
  }

  function renderPage() {
    const cinemaKind = cinemaTarget
      ? cinemaTarget.classList.contains("stage-shell")
        ? "player"
        : "live"
      : null;
    clearCinemaDom();
    const head = document.getElementById("appbar");
    if (head) head.innerHTML = headerHtml();
    const root = document.getElementById("workspace-root");
    if (root) {
      root.innerHTML =
        state.workspace === "live" ? renderLive() : renderReplay(state.workspace);
    }
    renderFooterBar();
    if (cinemaKind) {
      const target =
        cinemaKind === "live"
          ? document.querySelector(".live-layout .video-grid")
          : document.querySelector(".player-layout .stage-shell");
      if (target) activateCinemaDom(target);
    }
  }

  /* ------------------------------------------------------------------ */
  /* Live preview                                                        */
  /* ------------------------------------------------------------------ */

  function deviceListHtml() {
    const list = visibleDevices();
    if (!list.length) {
      return `<div class="devices-empty">没有匹配的设备，试试其他名称或 IP。</div>`;
    }
    return list
      .map((device) => {
        const selected = device.id === state.live.deviceId;
        return `
        <button class="device-item${selected ? " selected" : ""}${device.online ? "" : " offline"}" type="button" data-action="select-device" data-device-id="${esc(device.id)}" aria-pressed="${selected}">
          <span class="device-icon">${icon("dvr", 17)}</span>
          <span class="device-copy">
            <span class="device-name">${esc(device.name)}</span>
            <span class="device-meta">${esc(device.ip)}:${device.port} · ${device.channels} 通道</span>
          </span>
          <span class="device-status${device.online ? "" : " offline"}">${device.online ? statusDot("success") : ""}<span>${device.online ? "在线" : "离线"}</span></span>
        </button>`;
      })
      .join("");
  }

  function updateDeviceListUI() {
    const list = document.getElementById("device-list");
    if (list) list.innerHTML = deviceListHtml();
  }

  function liveStageTileCount() {
    const device = liveDevice();
    let online = 0;
    let offline = 0;
    for (let ch = 1; ch <= state.live.layout; ch += 1) {
      const tile = ch <= device.channels ? ensureTileState(device, ch) : null;
      if (!tile || tile.offline || tile.connecting) offline += 1;
      else online += 1;
    }
    return { online, offline, total: state.live.layout };
  }

  function renderDeviceCard(device) {
    return `
      <div class="device-card glass-sheen">
        <div class="device-card-head">
          <div>
            <div class="device-card-title">${esc(device.name)}</div>
            <div class="device-card-sub">车载硬盘录像终端 · ${device.channels} 路输入</div>
          </div>
          <span class="pill ${device.online ? "success" : "neutral"}">${device.online ? statusDot("success") : ""}${device.online ? "在线" : "离线"}</span>
        </div>
        <div class="info-grid">
          <div class="info-cell"><div class="label">设备型号</div><div class="value">${esc(device.model)}</div></div>
          <div class="info-cell"><div class="label">视频通道</div><div class="value">${device.channels} 路</div></div>
          <div class="info-cell"><div class="label">软件版本</div><div class="value">${esc(device.firmware)}</div></div>
          <div class="info-cell"><div class="label">硬件版本</div><div class="value">${esc(device.hardware)}</div></div>
          <div class="info-cell"><div class="label">IP 地址</div><div class="value mono">${esc(device.ip)}</div></div>
          <div class="info-cell"><div class="label">设备 ID</div><div class="value mono">${esc(device.devId)}</div></div>
        </div>
        <button class="btn btn-soft" type="button" data-action="open-online-device">${icon("replay", 14)}查看该设备录像 ${icon("arrow-right", 13)}</button>
      </div>`;
  }

  function renderDeviceRail() {
    const device = liveDevice();
    const scanning = state.live.scanning;
    return `
      <aside class="device-rail glass-sheen">
        <div class="rail-heading">
          <h2>设备</h2>
          <span class="count-badge">${devices.length}</span>
          <button class="icon-btn" type="button" data-action="add-device" aria-label="添加设备">${icon("plus", 17)}</button>
        </div>
        <div class="search-row">
          <label class="search-field">
            ${icon("search", 15)}
            <input id="device-search" type="text" data-input-action="device-search" placeholder="搜索设备名 / IP" value="${esc(state.live.search)}" autocomplete="off" aria-label="搜索设备">
          </label>
          <button class="icon-btn${scanning ? " scan-running" : ""}" type="button" data-action="scan-devices" aria-label="扫描局域网" ${scanning ? "disabled" : ""}>${icon("scan", 17)}</button>
        </div>
        <div class="scan-hint">
          ${icon("scan", 13)}
          <span>${scanning ? "正在扫描局域网…" : "局域网扫描 · 端口 5677"}</span>
          <button class="text-btn scan-link" type="button" data-action="scan-devices" ${scanning ? "disabled" : ""}>重新扫描 ${icon("chevron-right", 11)}</button>
        </div>
        <div id="device-list" class="device-list">${deviceListHtml()}</div>
        <div class="rail-section-head">
          <span>当前设备</span>
          <button class="text-btn" type="button" data-action="device-info">设备详情 ${icon("arrow-up-right", 11)}</button>
        </div>
        ${renderDeviceCard(device)}
        <div class="rail-tip">
          ${icon("info", 14)}
          <span>可在在线回放中按日期查看该设备的录像片段。</span>
        </div>
      </aside>`;
  }

  function selectHtml({ changeAction, value, options, ariaLabel, className = "" }) {
    const selected = options.find((option) => String(option.value) === String(value)) || options[0];
    return `
      <label class="select lg-select ${className}">
        <span class="lg-select-text">${esc(selected.label)}</span>
        ${icon("chevron-down", 13, "select-caret")}
        <select data-change-action="${changeAction}" aria-label="${esc(ariaLabel)}">
          ${options
            .map(
              (option) =>
                `<option value="${esc(option.value)}"${String(option.value) === String(selected.value) ? " selected" : ""}>${esc(option.label)}</option>`,
            )
            .join("")}
        </select>
      </label>`;
  }

  function layoutButtonsHtml() {
    return LAYOUTS.map(
      (n) =>
        `<button type="button" class="${state.live.layout === n ? "active" : ""}" data-action="layout" data-layout="${n}" aria-pressed="${state.live.layout === n}" aria-label="${n} 分格">${n}</button>`,
    ).join("");
  }

  function liveOfflineLayerHtml(ch, canRetry) {
    return `
      <div class="tile-offline">
        <div class="tile-offline-inner">
          <span class="tile-offline-icon">${icon("video-off", 21)}</span>
          <span class="tile-offline-title">${canRetry ? "通道离线" : "未接入通道"}</span>
          <span class="tile-offline-note">${canRetry ? `未能获取 ${channelCode(ch)} 的视频流` : "该设备没有对应通道"}</span>
          ${canRetry ? `<button class="retry" type="button" data-action="retry-channel" data-channel="${ch}">${icon("refresh", 12)}重试</button>` : ""}
        </div>
      </div>`;
  }

  function liveTileHtml(device, ch) {
    const p = state.live;
    const exists = ch <= device.channels;
    const tileState = exists
      ? ensureTileState(device, ch)
      : { offline: true, paused: false, audio: false, connecting: false };
    const noSource = !exists;
    const offline = noSource || tileState.offline;
    const connecting = !noSource && tileState.connecting;
    const selected = ch === p.selectedChannel;
    const paused = !offline && !connecting && tileState.paused;
    const playing = !offline && !connecting && !paused;
    const classes = [
      "video-tile",
      selected ? "selected" : "",
      offline ? "offline" : "",
      connecting ? "connecting" : "",
      paused ? "paused" : "",
      playing ? "playing" : "",
    ]
      .filter(Boolean)
      .join(" ");
    const code = channelCode(ch);
    const label = channelName(ch);
    const qualityText = offline || connecting ? "" : paused ? "已暂停" : p.stream === "main" ? "1080P" : "720P";
    const quality = qualityText ? `<span class="tile-quality">${qualityText}</span>` : "";
    let overlay = "";
    if (noSource) overlay = liveOfflineLayerHtml(ch, false);
    else if (connecting) {
      overlay = `<div class="tile-connecting"><span class="spinner"></span><span>正在重连 ${code}…</span></div>`;
    } else if (offline) overlay = liveOfflineLayerHtml(ch, true);
    const controls =
      selected && !offline && !connecting
        ? `
        <div class="tile-controls">
          <div class="tile-meta">
            <b>${code} ${esc(label)}</b><span class="meta-dot"></span>
            <span class="mono">${paused ? "已暂停" : "实时"}</span><span class="meta-dot"></span>
            <span>${p.stream === "main" ? "1080P" : "720P"} · 25 fps</span>
          </div>
          <div class="tile-actions">
            <button class="tile-action accent" type="button" data-action="tile-toggle-play" data-channel="${ch}" aria-label="${paused ? "继续预览" : "暂停预览"}">${icon(paused ? "play" : "pause", 13)}</button>
            <button class="tile-action${tileState.audio ? " audio-on" : ""}" type="button" data-action="tile-audio" data-channel="${ch}" aria-label="${tileState.audio ? "关闭音频" : "开启音频"}">${icon(tileState.audio ? "volume" : "volume-x", 13)}</button>
            <button class="tile-action" type="button" data-action="live-snapshot" aria-label="抓拍">${icon("camera", 13)}</button>
            <button class="tile-action" type="button" data-action="toggle-cinema" data-target="live" aria-label="全屏显示">${icon("maximize", 12)}</button>
          </div>
        </div>`
        : "";
    return `
      <div class="${classes}" data-action="select-tile" data-channel="${ch}" data-kind="${channelKind(ch)}" aria-label="选择 ${code} ${esc(label)}">
        ${noSource ? "" : `<div class="scene">${scene(channelKind(ch), uid("live"))}</div>`}
        <div class="video-tint"></div>
        ${overlay}
        <div class="tile-top">
          <span class="tile-label">
            <span class="status-pip"></span>
            <span class="channel-no">${code}</span><span>${esc(label)}</span>
          </span>
          ${quality}
        </div>
        ${controls}
      </div>`;
  }

  function renderLiveMain() {
    const device = liveDevice();
    const p = state.live;
    const stage = liveStageTileCount();
    const tiles = Array.from({ length: p.layout }, (_, index) => liveTileHtml(device, index + 1)).join("");
    const streamSelect = selectHtml({
      changeAction: "stream",
      value: p.stream,
      options: [
        { value: "main", label: "主码流" },
        { value: "sub", label: "子码流" },
      ],
      ariaLabel: "码流",
    });
    return `
      <section class="live-main">
        <div class="workspace-toolbar glass-sheen">
          <div class="toolbar-context">
            <span class="context-device">${statusDot(device.online ? "success" : "warning")}<span>${esc(device.name)}</span></span>
            <span class="pill accent">${icon("video", 12)}实时预览</span>
          </div>
          <span class="toolbar-divider"></span>
          <div class="tool-group">
            <span class="group-label">分格</span>
            <div class="segmented">${layoutButtonsHtml()}</div>
          </div>
          <span class="toolbar-divider"></span>
          <div class="tool-group">
            <span class="group-label">码流</span>
            ${streamSelect}
          </div>
          <div class="toolbar-spacer"></div>
          <div class="toolbar-actions">
            <button class="toolbar-action" type="button" data-action="live-snapshot">${icon("camera", 15)}抓拍</button>
            <button class="toolbar-action" type="button" data-action="live-keyframe">${icon("bookmark", 15)}关键帧</button>
            <button class="toolbar-action" type="button" data-action="toggle-cinema" data-target="live">${icon("maximize", 14)}全屏</button>
            <button class="toolbar-action" type="button" data-action="open-help" aria-label="原型帮助">${icon("more", 16)}</button>
            <button class="toolbar-action" type="button" data-action="open-settings" aria-label="参数配置">${icon("settings", 15)}</button>
          </div>
        </div>
        <div class="video-stage">
          <div class="video-grid" data-grid="${p.layout}">${tiles}</div>
        </div>
      </section>`;
  }

  function renderLive() {
    return `
      <div class="live-layout view-enter">
        ${renderDeviceRail()}
        ${renderLiveMain()}
      </div>`;
  }

  /* ------------------------------------------------------------------ */
  /* Replay: workspace chrome and query                                  */
  /* ------------------------------------------------------------------ */

  function flowSteps(active, completed = []) {
    const labels = ["选择录像", "播放定位", "导出任务"];
    return labels
      .map((label, index) => {
        const step = index + 1;
        const stateClass = step === active ? "active" : completed.includes(step) ? "done" : "";
        const symbol = completed.includes(step) ? icon("check", 11) : step;
        return `${index > 0 ? '<span class="flow-line"></span>' : ""}
          <span class="flow-step ${stateClass}"><span class="num">${symbol}</span><span>${label}</span></span>`;
      })
      .join("");
  }

  function replayLabel(ws) {
    return ws === "online" ? "在线回放" : "本地回放";
  }

  function workspaceBarHtml(ws) {
    const r = state[ws];
    const label = replayLabel(ws);
    const back = `<button class="btn btn-ghost btn-sm" type="button" data-action="replay-back" style="margin-left:-8px">${icon("arrow-left", 14)}返回查询</button>`;
    if (r.view === "query") {
      return `
        <div class="workspace-bar glass-sheen">
          <div class="workspace-heading">
            <h1>选择录像</h1><span class="slash">/</span><span class="crumb">${label}</span>
          </div>
          <div class="flow-steps">${flowSteps(1)}</div>
        </div>`;
    }
    if (r.view === "player") {
      const groups = playerGroups(ws);
      const index = playerIndex(ws);
      return `
        <div class="workspace-bar glass-sheen">
          ${back}
          <div class="workspace-heading" style="min-width:168px">
            <h1>播放与定位</h1><span class="slash">/</span><span class="crumb">${label}</span>
          </div>
          <div class="flow-steps">${flowSteps(2, [1])}</div>
          <div class="workspace-actions">
            <span class="appbar-chip">${icon("clock", 13)}<span>第 ${Math.max(1, index + 1)} / ${Math.max(1, groups.length)} 组</span></span>
            <button class="btn btn-soft btn-sm" type="button" data-action="player-export">${icon("download", 13)}导出本时段</button>
          </div>
        </div>`;
    }
    return `
      <div class="workspace-bar glass-sheen">
        ${back}
        <div class="workspace-heading" style="min-width:168px">
          <h1>导出任务</h1><span class="slash">/</span><span class="crumb">${label}</span>
        </div>
        <div class="flow-steps">${flowSteps(3, [1, 2])}</div>
      </div>`;
  }

  function renderReplay(ws) {
    const r = state[ws];
    let content;
    if (r.view === "query") content = renderQueryContent(ws);
    else if (r.view === "player") content = renderPlayerContent(ws);
    else content = renderExportContent(ws);
    return `
      <div class="workspace-page view-enter">
        ${workspaceBarHtml(ws)}
        ${content}
      </div>`;
  }

  function calendarData(year, month, selectedDate) {
    const firstDay = new Date(Date.UTC(year, month - 1, 1)).getUTCDay();
    const offset = (firstDay + 6) % 7;
    const dim = daysInMonth(year, month);
    const total = Math.ceil((offset + dim) / 7) * 7;
    const recorded = recordedDays(year, month);
    let html = "";
    for (let i = 0; i < total; i += 1) {
      const dayNum = i - offset + 1;
      const weekday = i % 7;
      let y = year;
      let m = month;
      let d = dayNum;
      let muted = false;
      if (dayNum < 1) {
        const prev = addMonth({ y: year, m: month }, -1);
        y = prev.y;
        m = prev.m;
        d = daysInMonth(prev.y, prev.m) + dayNum;
        muted = true;
      } else if (dayNum > dim) {
        const next = addMonth({ y: year, m: month }, 1);
        y = next.y;
        m = next.m;
        d = dayNum - dim;
        muted = true;
      }
      const classes = ["cal-day"];
      if (muted) classes.push("muted");
      if (weekday >= 5) classes.push("weekend");
      if (!muted && recorded.has(d)) classes.push("has-rec");
      if (!muted && sameDate({ y, m, d }, selectedDate)) classes.push("selected");
      if (!muted && y === TODAY.y && m === TODAY.m && d === TODAY.d) classes.push("today");
      if (muted) {
        html += `<span class="${classes.join(" ")}" aria-hidden="true">${d}</span>`;
      } else {
        html += `<button class="${classes.join(" ")}" type="button" data-action="select-date" data-date="${dateKey({ y, m, d })}" aria-pressed="${classes.includes("selected")}" aria-label="${y} 年 ${m} 月 ${d} 日${recorded.has(d) ? "，有录像" : ""}">${d}</button>`;
      }
    }
    return { html, rows: total / 7 };
  }

  function emptyInfo(ws) {
    const r = state[ws];
    if (ws === "online") {
      const device = deviceById(r.deviceId);
      if (!device || !device.online) {
        return { iconName: "video-off", title: "设备当前离线", note: "请选择在线的设备，或重新搜索局域网。" };
      }
    }
    if (!r.clips.length) {
      return {
        iconName: "calendar",
        title: "当天没有录像",
        note: "请选择带绿色标记的日期，或切换到有录像的日期。",
      };
    }
    return {
      iconName: "search",
      title: "没有符合条件的录像",
      note: "试试调整通道、类型，或清空搜索关键词。",
    };
  }

  function emptyStateHtml({ iconName, title, note }) {
    return `
      <div class="empty-state">
        <span class="empty-icon">${icon(iconName || "search", 22)}</span>
        <h3>${esc(title)}</h3>
        <p>${esc(note)}</p>
      </div>`;
  }

  function headCheckState(ws) {
    const visible = visibleClips(ws);
    if (!visible.length) return "";
    const r = state[ws];
    const chosen = visible.filter((clip) => r.selectedIds.has(clip.id)).length;
    if (chosen === visible.length) return "checked";
    if (chosen > 0) return "partial";
    return "";
  }

  function clipRowsHtml(ws) {
    const r = state[ws];
    const visible = visibleClips(ws);
    if (!visible.length) {
      const info = emptyInfo(ws);
      return `<tr><td colspan="8" class="table-empty">${emptyStateHtml(info)}</td></tr>`;
    }
    return visible
      .map((clip) => {
        const selected = r.selectedIds.has(clip.id);
        const typeMarkup =
          clip.tone === "neutral"
            ? `<span class="pill neutral">${esc(clip.typeLabel)}</span>`
            : `<span class="pill ${clip.tone}">${statusDot(clip.tone)}${esc(clip.typeLabel)}</span>`;
        return `
          <tr class="${selected ? "selected" : ""}" data-action="toggle-clip" data-clip-id="${esc(clip.id)}">
            <td class="check-cell">
              <button class="checkbox${selected ? " checked" : ""}" type="button" data-action="toggle-clip" data-clip-id="${esc(clip.id)}" aria-label="${selected ? "取消选择" : "选择"} ${channelCode(clip.ch)} ${esc(clip.chName)}" aria-pressed="${selected}">${selected ? icon("check", 10) : ""}</button>
            </td>
            <td><div class="channel-cell ch${clip.ch}"><span class="channel-mark"></span><b>${channelCode(clip.ch)}</b><span>${esc(clip.chName)}</span></div></td>
            <td class="time-cell">${clip.startLabel}</td>
            <td class="time-cell">${clip.endLabel}</td>
            <td class="duration-cell">${clip.durationLabel}</td>
            <td>${typeMarkup}</td>
            <td><span class="state-cell">${statusDot("success")}可回放</span></td>
            <td class="size-cell">${formatSize(clip.sizeMB)}</td>
          </tr>`;
      })
      .join("");
  }

  function selectionBarHtml(ws) {
    const picks = selectedClips(ws);
    const n = picks.length;
    const info = n
      ? `
        <span>已选 <strong>${n}</strong> 段录像</span>
        <span class="selection-divider"></span>
        <span><strong>${new Set(picks.map((clip) => clip.startSec)).size}</strong> 个时段</span>
        <span class="selection-divider"></span>
        <span>预计 ${formatGB(sumBy(picks, (clip) => clip.sizeMB))}</span>`
      : `<span>请选择要回放或导出的录像片段</span>`;
    return `
      <div class="selection-info">
        <span class="check-circle">${icon(n ? "check" : "info", 12)}</span>
        ${info}
      </div>
      <div class="selection-actions">
        <button class="btn btn-secondary" type="button" data-action="query-export" ${n ? "" : "disabled"}>${icon("download", 14)}导出所选</button>
        <button class="btn btn-primary" type="button" data-action="query-play" ${n ? "" : "disabled"}>${icon("play", 13)}开始回放</button>
      </div>`;
  }

  function resultsMetaText(ws) {
    const r = state[ws];
    const total = r.clips.length;
    const visible = visibleClips(ws).length;
    if (ws === "online") {
      const device = deviceById(r.deviceId);
      if (!device || !device.online) return `${dateKey(r.selectedDate)} · 设备离线`;
    }
    if (!total) return `${dateKey(r.selectedDate)} · 当天没有录像`;
    if (visible !== total) return `${dateKey(r.selectedDate)} · 显示 ${visible} / ${total} 个片段`;
    return `${dateKey(r.selectedDate)} · 4 个通道 · ${total} 个片段`;
  }

  function updateQueryResultsUI(ws) {
    if (state.workspace !== ws || state[ws].view !== "query") return;
    const tbody = document.getElementById("clip-rows");
    if (!tbody) return;
    tbody.innerHTML = clipRowsHtml(ws);
    const checkAll = document.getElementById("clip-check-all");
    if (checkAll) {
      const stateClass = headCheckState(ws);
      checkAll.className = `checkbox${stateClass ? ` ${stateClass}` : ""}`;
      checkAll.innerHTML = stateClass === "checked" ? icon("check", 10) : stateClass === "partial" ? icon("minus", 10) : "";
      checkAll.setAttribute("aria-checked", stateClass === "checked" ? "true" : stateClass === "partial" ? "mixed" : "false");
    }
    const meta = document.getElementById("clips-meta");
    if (meta) meta.textContent = resultsMetaText(ws);
    const selection = document.getElementById("query-selection");
    if (selection) selection.innerHTML = selectionBarHtml(ws);
  }

  function pickerHtml(ws) {
    const r = state[ws];
    if (ws === "online") {
      const device = deviceById(r.deviceId) || devices[0];
      return `
        <label class="device-picker lg-select">
          <span class="picker-icon">${icon("dvr", 16)}</span>
          <span class="picker-copy">
            <span class="picker-name">${esc(device.name)}</span>
            <span class="picker-meta">${esc(device.ip)}:${device.port} · ${device.channels} 通道 · ${device.online ? "在线" : "离线"}</span>
          </span>
          ${icon("chevron-down", 14, "select-caret")}
          <select data-change-action="query-device" aria-label="选择设备">
            ${devices
              .map(
                (item) =>
                  `<option value="${esc(item.id)}"${item.id === r.deviceId ? " selected" : ""}>${esc(item.name)} · ${item.online ? "在线" : "离线"}</option>`,
              )
              .join("")}
          </select>
        </label>`;
    }
    const source = localSource(r.sourceId);
    return `
      <label class="device-picker lg-select">
        <span class="picker-icon">${icon("local", 16)}</span>
        <span class="picker-copy">
          <span class="picker-name">${esc(source.name)}</span>
          <span class="picker-meta">${esc(source.meta)}</span>
        </span>
        ${icon("chevron-down", 14, "select-caret")}
        <select data-change-action="query-device" aria-label="选择录像来源">
          ${LOCAL_SOURCES.map(
            (item) =>
              `<option value="${esc(item.id)}"${item.id === r.sourceId ? " selected" : ""}>${esc(item.name)}</option>`,
          ).join("")}
        </select>
      </label>`;
  }

  function availabilityHtml(ws) {
    const r = state[ws];
    const year = r.calView.y;
    const month = r.calView.m;
    const days = [...recordedDays(year, month)].sort((a, b) => a - b);
    return `
      <div class="availability">
        <div class="avail-head">
          <span>有录像的日期</span>
          <span class="avail-count">${days.length} 天</span>
        </div>
        <div class="avail-dates">
          ${
            days.length
              ? days
                  .map((day) => {
                    const date = { y: year, m: month, d: day };
                    const active = sameDate(r.selectedDate, date);
                    return `<button class="avail-date${active ? " active" : ""}" type="button" data-action="select-date" data-date="${dateKey(date)}" title="${dateKey(date)}" aria-pressed="${active}">${pad2(month)}/${pad2(day)}</button>`;
                  })
                  .join("")
              : `<span class="muted" style="font-size:10px">这个月暂无录像日期</span>`
          }
        </div>
        <div class="avail-note">
          ${icon("info", 12)}
          <span>先查有录像的日期，再点选日期读取当天片段。</span>
        </div>
      </div>`;
  }

  function renderQueryContent(ws) {
    const r = state[ws];
    const year = r.calView.y;
    const month = r.calView.m;
    const cal = calendarData(year, month, r.selectedDate);
    const channelOptions = [
      { value: "all", label: "全部通道" },
      ...[1, 2, 3, 4].map((ch) => ({ value: String(ch), label: `${channelCode(ch)} ${channelName(ch)}` })),
    ];
    const typeOptions = [
      { value: "all", label: "全部类型" },
      { value: "normal", label: "普通录像" },
      { value: "alarm", label: "报警录像" },
      { value: "manual", label: "手动录像" },
    ];
    const quickButtons = ["today", "3d", "7d", "month"]
      .map(
        (key) =>
          `<button class="chip${r.quick === key ? " active" : ""}" type="button" data-action="quick-range" data-quick="${key}" aria-pressed="${r.quick === key}">${QUICK_LABELS[key]}</button>`,
      )
      .join("");
    const channelSelect = selectHtml({
      changeAction: "filter-channel",
      value: r.filters.channel,
      options: channelOptions,
      ariaLabel: "筛选通道",
      className: "filter-select",
    });
    const typeSelect = selectHtml({
      changeAction: "filter-type",
      value: r.filters.type,
      options: typeOptions,
      ariaLabel: "筛选录像类型",
      className: "filter-select",
    });
    const queryButton = r.queryLoading
      ? `<button class="btn btn-primary btn-lg btn-block is-loading" type="button" data-action="run-query" disabled><span class="spinner"></span>查询中…</button>`
      : `<button class="btn btn-primary btn-lg btn-block" type="button" data-action="run-query">${icon("search", 15)}查询录像</button>`;
    return `
      <div class="query-page">
        <aside class="filter-panel glass-sheen">
          <div class="filter-head">
            <h2>查询条件</h2>
            <button class="text-btn" type="button" data-action="query-reset">重置</button>
          </div>
          <div class="filter-block">
            <span class="form-label">${ws === "online" ? "设备" : "录像来源"}</span>
            ${pickerHtml(ws)}
          </div>
          <div class="filter-block">
            <div class="date-grid">
              <div>
                <span class="form-label">开始时间</span>
                <div class="date-field">
                  ${icon("calendar", 14)}
                  <div class="date-copy">
                    <span class="date-value">${esc(r.dateRange.from)}</span>
                    <span class="date-time">${esc(r.dateRange.fromTime)}</span>
                  </div>
                </div>
              </div>
              <div>
                <span class="form-label">结束时间</span>
                <div class="date-field">
                  ${icon("calendar", 14)}
                  <div class="date-copy">
                    <span class="date-value">${esc(r.dateRange.to)}</span>
                    <span class="date-time">${esc(r.dateRange.toTime)}</span>
                  </div>
                </div>
              </div>
            </div>
            <div class="quick-chips">${quickButtons}</div>
          </div>
          <div class="calendar">
            <div class="cal-head">
              <div class="cal-title">${year} 年 ${month} 月<span>${MONTH_EN[month - 1]}</span></div>
              <div class="cal-nav">
                <button class="icon-btn sm" type="button" data-action="cal-prev" aria-label="上个月">${icon("chevron-left", 14)}</button>
                <button class="icon-btn sm" type="button" data-action="cal-next" aria-label="下个月">${icon("chevron-right", 14)}</button>
              </div>
            </div>
            <div class="cal-week"><span>一</span><span>二</span><span>三</span><span>四</span><span>五</span><span>六</span><span>日</span></div>
            <div class="cal-grid${cal.rows === 6 ? " six-rows" : ""}">${cal.html}</div>
          </div>
          <div class="date-grid" style="margin-top: 13px">
            <div>
              <span class="form-label">通道</span>
              ${channelSelect}
            </div>
            <div>
              <span class="form-label">录像类型</span>
              ${typeSelect}
            </div>
          </div>
          ${availabilityHtml(ws)}
          <div class="filter-foot">${queryButton}</div>
        </aside>
        <section class="results-panel">
          <div class="results-head">
            <div class="results-title">
              <h2>录像片段</h2>
              <span class="results-meta" id="clips-meta">${esc(resultsMetaText(ws))}</span>
            </div>
            <div class="results-tools">
              <label class="search-field">
                ${icon("search", 14)}
                <input type="search" data-input-action="query-search" value="${esc(r.search)}" placeholder="搜索通道 / 报警类型" autocomplete="off" aria-label="搜索录像片段">
              </label>
              <button class="icon-btn" type="button" data-action="table-settings" aria-label="列表显示设置">${icon("settings", 15)}</button>
            </div>
          </div>
          <div class="table-card glass-sheen">
            <div class="table-scroll">
              <table class="results-table">
                <colgroup>
                  <col style="width: 5.2%">
                  <col style="width: 15%">
                  <col style="width: 13%">
                  <col style="width: 13%">
                  <col style="width: 10%">
                  <col style="width: 16.5%">
                  <col style="width: 13%">
                  <col style="width: 14.3%">
                </colgroup>
                <thead>
                  <tr>
                    <th class="check-cell">
                      <button id="clip-check-all" class="checkbox${headCheckState(ws) ? ` ${headCheckState(ws)}` : ""}" type="button" data-action="query-toggle-all" aria-label="选择全部可见片段" aria-checked="${headCheckState(ws) === "checked" ? "true" : headCheckState(ws) === "partial" ? "mixed" : "false"}">${headCheckState(ws) === "checked" ? icon("check", 10) : headCheckState(ws) === "partial" ? icon("minus", 10) : ""}</button>
                    </th>
                    <th>通道</th>
                    <th>开始时间</th>
                    <th>结束时间</th>
                    <th>时长</th>
                    <th>类型 / 报警</th>
                    <th>状态</th>
                    <th>大小</th>
                  </tr>
                </thead>
                <tbody id="clip-rows">${clipRowsHtml(ws)}</tbody>
              </table>
            </div>
            <div class="selection-bar" id="query-selection">${selectionBarHtml(ws)}</div>
          </div>
        </section>
      </div>`;
  }

  /* ------------------------------------------------------------------ */
  /* Replay: player                                                      */
  /* ------------------------------------------------------------------ */

  function playerEvents(group) {
    return [
      {
        offset: 198,
        title: "急刹报警",
        meta: "速度 58 → 21 km/h · 0.9 g",
        tone: "warning",
        iconName: "alert-triangle",
      },
      {
        offset: 248,
        title: "碰撞报警",
        meta: "纵向加速度 1.42 g · 持续 0.4 s",
        tone: "danger",
        iconName: "alert-circle",
      },
      {
        offset: 346,
        title: "进入限速区",
        meta: "限速 60 km/h · 当前 72 km/h",
        tone: "accent",
        iconName: "map-pin",
      },
    ]
      .filter((event) => event.offset < group.endSec - group.startSec)
      .map((event) => ({ ...event, timeLabel: timeStr(group.startSec + event.offset) }));
  }

  function sensorCardsHtml() {
    const cards = [
      { label: "车速", value: "42", unit: "km/h", tone: "", path: "M0 26C22 22 30 27 46 21S76 10 92 17 124 28 142 14 170 8 200 12" },
      { label: "发动机转速", value: "1860", unit: "rpm", tone: "amber", path: "M0 21C20 13 36 25 55 21S92 6 112 18 148 26 166 12 186 8 200 9" },
      { label: "设备电压", value: "12.4", unit: "V", tone: "mint", path: "M0 16H30L46 12 62 20S90 22 104 17 140 10 160 12 184 8 200 11" },
    ];
    return `
      <div class="sensors-panel">
        ${cards
          .map(
            (card) => `
          <div class="sensor-card">
            <div class="sensor-card-head">
              <span class="sensor-card-label">${card.label}</span>
              <span class="sensor-card-value">${card.value}<span>${card.unit}</span></span>
            </div>
            <svg viewBox="0 0 200 36" preserveAspectRatio="none" aria-hidden="true">
              <path class="sensor-line ${card.tone}" d="${card.path}"/>
            </svg>
          </div>`,
          )
          .join("")}
      </div>`;
  }

  function playerTileHtml(ws, clip, group, p, focusChannel) {
    const selected = clip.ch === focusChannel;
    const classes = [
      "video-tile",
      selected ? "selected" : "",
      p.playing ? "playing" : "paused",
    ]
      .filter(Boolean)
      .join(" ");
    const code = channelCode(clip.ch);
    const label = clip.chName;
    const current = timeStr(group.startSec + p.elapsed);
    const audioActive = selected && !p.muted;
    const quality = p.playing ? "1080P" : "已暂停";
    const controls = selected
      ? `
        <div class="tile-controls">
          <div class="tile-meta">
            <b>${code} ${esc(label)}</b><span class="meta-dot"></span>
            <span class="mono" data-player-current>${current}</span><span class="meta-dot"></span>
            <span>1080P · 25 fps</span>
          </div>
          <div class="tile-actions">
            <button class="tile-action accent" type="button" data-action="player-toggle" aria-label="${p.playing ? "暂停" : "继续播放"}">${icon(p.playing ? "pause" : "play", 13)}</button>
            <button class="tile-action${audioActive ? " audio-on" : ""}" type="button" data-action="player-tile-audio" data-channel="${clip.ch}" aria-label="${audioActive ? "关闭音频" : "开启音频"}">${icon(audioActive ? "volume" : "volume-x", 13)}</button>
            <button class="tile-action" type="button" data-action="player-snapshot" aria-label="抓图">${icon("camera", 13)}</button>
            <button class="tile-action" type="button" data-action="toggle-cinema" data-target="player" aria-label="全屏">${icon("maximize", 12)}</button>
          </div>
        </div>`
      : "";
    return `
      <div class="${classes}" data-action="select-tile" data-channel="${clip.ch}" data-kind="${clip.chKind}" aria-label="选择 ${code} ${esc(label)}">
        <div class="scene">${scene(clip.chKind, uid("player"))}</div>
        <div class="video-tint"></div>
        <div class="tile-top">
          <span class="tile-label">
            <span class="status-pip"></span>
            <span class="channel-no">${code}</span><span>${esc(label)}</span>
          </span>
          <span class="tile-quality">${quality}</span>
        </div>
        ${controls}
      </div>`;
  }

  function channelsPanelHtml(group, p, focusChannel) {
    if (!group.clips.length) {
      return `<div class="channels-panel"><div class="channels-empty">没有可显示的通道</div></div>`;
    }
    return `
      <div class="channels-panel">
        ${group.clips
          .map((clip) => {
            const active = clip.ch === focusChannel;
            return `
            <button class="channel-row${active ? " active" : ""}" type="button" data-action="player-focus-channel" data-channel="${clip.ch}" aria-pressed="${active}">
              <span class="channel-thumb" data-kind="${clip.chKind}">${scene(clip.chKind, uid("thumb"))}</span>
              <span class="channel-row-copy">
                <span class="channel-row-title">${channelCode(clip.ch)} ${esc(clip.chName)}</span>
                <span class="channel-row-meta">${clip.startLabel} – ${clip.endLabel} · 已同步</span>
              </span>
              ${active ? `<span class="eq-bars playing-bars" aria-hidden="true"><i></i><i></i><i></i></span>` : ""}
            </button>`;
          })
          .join("")}
      </div>`;
  }

  function renderPlayerContent(ws) {
    const r = state[ws];
    const p = r.player;
    const groups = playerGroups(ws);
    const group = playerGroup(ws);
    if (!group) {
      return `<div class="empty-state">${emptyStateHtml({ iconName: "video", title: "暂无可播放片段", note: "请返回查询页选择至少一段录像。" })}</div>`;
    }
    const index = playerIndex(ws);
    const duration = Math.max(1, group.endSec - group.startSec);
    const elapsed = Math.max(0, Math.min(duration, p.elapsed));
    const percent = Math.max(0, Math.min(100, (elapsed / duration) * 100));
    const current = timeStr(group.startSec + elapsed);
    const focusChannel = p.grid === 1 ? group.clips[0].ch : p.focusChannel || group.clips[0].ch;
    const events = playerEvents(group);
    const mapName = MAP_PROVIDERS[p.mapProvider] || MAP_PROVIDERS[0];
    const gridOptions = LAYOUTS.map((n) => ({ value: String(n), label: `${n} 分格` }));
    const speedOptions = [0.5, 1, 2, 4].map((value) => ({ value: String(value), label: `${value}×` }));
    const gridSelect = selectHtml({
      changeAction: "player-grid",
      value: String(p.grid),
      options: gridOptions,
      ariaLabel: "播放分格",
      className: "transport-select",
    });
    const speedSelect = selectHtml({
      changeAction: "player-speed",
      value: String(p.speed),
      options: speedOptions,
      ariaLabel: "播放速度",
      className: "transport-speed",
    });
    const tileMarkup = group.clips
      .map((clip) => playerTileHtml(ws, clip, group, p, focusChannel))
      .join("");
    const timelineMarkers = events
      .map((event) => {
        const left = Math.min(100, (event.offset / duration) * 100);
        const clash = event.tone === "danger" ? " danger" : "";
        return `<span class="timeline-event${clash}" style="left:${left.toFixed(2)}%"></span>`;
      })
      .join("");
    const timelineEvents = p.sensorsOpen
      ? `<div class="sensors-panel-wrap">${sensorCardsHtml()}</div>`
      : "";

    let contextContent;
    if (p.contextTab === "channels") {
      contextContent = channelsPanelHtml(group, p, focusChannel);
    } else {
      contextContent = `
        <div class="map-wrap">
          ${mapSvg("#5aa7ff", uid("map"))}
          <span class="map-chip top-left">${statusDot("accent")}轨迹回放</span>
          <button class="map-chip top-right" type="button" data-action="cycle-map-provider" title="切换地图服务（演示）">${esc(mapName)} ${icon("chevron-down", 11)}</button>
          <div class="map-north">N</div>
          <span class="map-chip bottom-left">
            <span class="legend-item"><span class="legend-dot start"></span>起点</span>
            <span class="legend-item"><span class="legend-dot played"></span>已播放</span>
            <span class="legend-item"><span class="legend-dot alarm"></span>报警</span>
          </span>
          <button class="map-chip bottom-right" type="button" data-action="map-settings">${icon("settings", 12)}地图设置</button>
        </div>
        <div class="events">
          <div class="events-head"><h3>关键事件</h3><span class="count">${events.length} 条记录</span></div>
          <div class="events-list">
            ${events
              .map(
                (event) => `
              <div class="event-row">
                <span class="event-time">${event.timeLabel}</span>
                <span class="event-icon ${event.tone}">${icon(event.iconName, 14)}</span>
                <div class="event-copy">
                  <div class="event-title">${event.title}</div>
                  <div class="event-meta">${event.meta}</div>
                </div>
              </div>`,
              )
              .join("")}
          </div>
          <div class="events-foot">
            <span>点击事件可定位到录像时刻</span>
            <button class="text-btn" type="button" data-action="events-all">查看全部 ${icon("chevron-right", 11)}</button>
          </div>
        </div>`;
    }

    return `
      <div class="player-layout">
        <section class="stage-shell">
          <div class="player-grid grid-${p.grid}">${tileMarkup}</div>
          <div class="transport-card">
            <div class="transport-row">
              <button class="transport-btn primary" type="button" data-action="player-toggle">${icon(p.playing ? "pause" : "play", 12)}${p.playing ? "暂停" : "播放"}</button>
              <button class="transport-btn icon-only" type="button" data-action="player-stop" aria-label="停止并回到起点">${icon("stop", 12)}</button>
              <button class="transport-btn icon-only" type="button" data-action="player-prev" aria-label="上一组" ${index > 0 ? "" : "disabled"}>${icon("skip-back", 14)}</button>
              <button class="transport-btn icon-only" type="button" data-action="player-next" aria-label="下一组" ${index < groups.length - 1 ? "" : "disabled"}>${icon("skip-forward", 14)}</button>
              <span class="transport-time"><span data-player-current>${current}</span> <span class="total">/ ${durationClock(duration)}</span></span>
              ${speedSelect}
              <div class="transport-spacer"></div>
              <button class="transport-btn" type="button" data-action="player-snapshot">${icon("camera", 14)}抓图</button>
              <div class="volume-control">
                <button class="transport-btn icon-only" type="button" data-action="player-mute" aria-label="${p.muted ? "取消静音" : "静音"}" aria-pressed="${p.muted}">${icon(p.muted ? "volume-x" : "volume", 15)}</button>
                <input class="volume-range" type="range" min="0" max="100" value="${p.volume}" style="--val:${p.volume}%" data-input-action="player-volume" aria-label="音量">
              </div>
              <span class="transport-sep"></span>
              ${gridSelect}
              <button class="transport-btn icon-only" type="button" data-action="toggle-cinema" data-target="player" aria-label="全屏">${icon("maximize", 13)}</button>
            </div>
            <div class="timeline" data-action="timeline-seek" role="slider" aria-label="播放进度" aria-valuemin="0" aria-valuemax="${duration}" aria-valuenow="${Math.floor(elapsed)}" tabindex="0">
              <span class="timeline-track"></span>
              <span class="timeline-buffer"></span>
              <span class="timeline-progress" data-player-progress style="width:${percent}%"></span>
              ${timelineMarkers}
              <span class="timeline-tooltip" data-player-tooltip style="left:${Math.max(4, Math.min(96, percent))}%">${current}</span>
              <span class="timeline-handle" data-player-handle style="left:${percent}%"></span>
            </div>
            <div class="timeline-labels">
              <span>${timeStr(group.startSec)}</span>
              <span class="buffer-label">已缓冲 72%</span>
              <span>${timeStr(group.endSec)}</span>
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
            <button class="sensors-expand" type="button" data-action="player-sensors" aria-expanded="${p.sensorsOpen}">${p.sensorsOpen ? "收起" : "展开"} ${icon(p.sensorsOpen ? "chevron-up" : "chevron-down", 12)}</button>
          </div>
          ${timelineEvents}
        </section>
        <aside class="context-panel glass-sheen">
          <div class="context-tabs">
            <button class="context-tab${p.contextTab === "map" ? " active" : ""}" type="button" data-action="player-context" data-tab="map">${icon("map", 14)}轨迹地图<span class="tab-count">${events.length}</span></button>
            <button class="context-tab${p.contextTab === "channels" ? " active" : ""}" type="button" data-action="player-context" data-tab="channels">${icon("video", 14)}通道<span class="tab-count">${group.clips.length}</span></button>
            <button class="icon-btn sm" type="button" data-action="map-settings" aria-label="地图设置">${icon("settings", 14)}</button>
          </div>
          ${contextContent}
        </aside>
      </div>`;
  }

  function updatePlayerClockUI() {
    const ws = state.workspace;
    if (ws === "live") return;
    const r = state[ws];
    if (r.view !== "player") return;
    const group = playerGroup(ws);
    if (!group) return;
    const p = r.player;
    const duration = Math.max(1, group.endSec - group.startSec);
    const elapsed = Math.max(0, Math.min(duration, p.elapsed));
    const percent = Math.max(0, Math.min(100, (elapsed / duration) * 100));
    const current = timeStr(group.startSec + elapsed);
    document.querySelectorAll("[data-player-current]").forEach((node) => {
      node.textContent = current;
    });
    const progress = document.querySelector("[data-player-progress]");
    if (progress) progress.style.width = `${percent}%`;
    const handle = document.querySelector("[data-player-handle]");
    if (handle) handle.style.left = `${percent}%`;
    const tooltip = document.querySelector("[data-player-tooltip]");
    if (tooltip) {
      tooltip.style.left = `${Math.max(4, Math.min(96, percent))}%`;
      tooltip.textContent = current;
    }
    const timeline = document.querySelector(".timeline");
    if (timeline) timeline.setAttribute("aria-valuenow", String(Math.floor(elapsed)));
  }

  /* ------------------------------------------------------------------ */
  /* Replay: export queue                                                */
  /* ------------------------------------------------------------------ */

  const TASK_LABELS = {
    wait: "等待中",
    run: "导出中",
    done: "已完成",
    cancel: "已取消",
  };

  function exportProgress(ws) {
    const tasks = state[ws].exportInfo.tasks;
    if (!tasks.length) return 0;
    const total = sumBy(tasks, (task) => task.sizeMB) || tasks.length;
    const weighted = sumBy(tasks, (task) => task.progress * (task.sizeMB || 1));
    return Math.round(weighted / total);
  }

  function exportStateSummary(ws) {
    const ex = state[ws].exportInfo;
    const tasks = ex.tasks;
    const done = tasks.filter((task) => task.status === "done").length;
    const allDone = tasks.length > 0 && done === tasks.length;
    const hasCancel = tasks.some((task) => task.status === "cancel");
    const runningTask = tasks.find((task) => task.status === "run");
    const runIndex = runningTask ? tasks.indexOf(runningTask) : -1;
    return { tasks, done, allDone, hasCancel, running: ex.running, runIndex };
  }

  function exportCtaTitle(ws) {
    const info = exportStateSummary(ws);
    if (info.running) return `正在导出 · 第 ${info.runIndex + 1} / ${info.tasks.length} 个任务`;
    if (info.allDone) return "全部导出完成";
    if (info.hasCancel) return "导出队列已暂停";
    return "准备导出";
  }

  function exportCtaSub(ws) {
    const tasks = state[ws].exportInfo.tasks;
    return `${tasks.length} 个片段 · 预计 ${formatGB(sumBy(tasks, (task) => task.sizeMB))} · 按队列串行导出`;
  }

  function exportStartAction(ws) {
    const info = exportStateSummary(ws);
    if (info.running) {
      return { html: `<span class="spinner"></span>导出中…`, disabled: true };
    }
    if (info.allDone) return { html: `${icon("check", 14)}全部已完成`, disabled: true };
    if (info.hasCancel) return { html: `${icon("refresh", 14)}继续导出`, disabled: false };
    return { html: `${icon("download", 15)}开始导出`, disabled: false };
  }

  function exportFooterInfoHtml(ws) {
    const ex = state[ws].exportInfo;
    const info = exportStateSummary(ws);
    return `
      <span class="check-circle">${icon(info.allDone ? "check" : "download", 12)}</span>
      <span>共 <strong>${info.tasks.length}</strong> 个片段</span>
      <span class="selection-divider"></span>
      <span>已完成 <strong>${info.done}</strong> 个</span>
      <span class="selection-divider"></span>
      <span>${info.allDone ? "全部完成" : info.hasCancel ? "已暂停" : ex.running ? "正在导出" : "等待开始"}</span>`;
  }

  function exportRowHtml(task) {
    return `
      <tr data-task-id="${esc(task.id)}">
        <td class="time-cell" title="${esc(task.name)}">${esc(task.name)}</td>
        <td><div class="channel-cell ch${task.ch}"><span class="channel-mark"></span><b>${channelCode(task.ch)}</b><span>${esc(task.chName)}</span></div></td>
        <td class="time-cell">${esc(task.startLabel)} – ${esc(task.endLabel)}</td>
        <td class="size-cell">${formatSize(task.sizeMB)}</td>
        <td>
          <div class="export-progress-cell">
            <div class="export-mini-bar" data-task-bar style="--pct:${task.progress}%"><span></span></div>
            <span class="export-progress-value" data-task-pct>${Math.round(task.progress)}%</span>
          </div>
        </td>
        <td><span class="export-state ${task.status}" data-task-state>${TASK_LABELS[task.status] || task.status}</span></td>
      </tr>`;
  }

  function renderExportContent(ws) {
    const ex = state[ws].exportInfo;
    const tasks = ex.tasks;
    if (!tasks.length) {
      return `
        <div class="export-page">
          <div class="export-empty glass-sheen">
            <div class="empty-state">
              <span class="empty-icon">${icon("download", 22)}</span>
              <h3>暂无导出任务</h3>
              <p>在查询页勾选需要保留的录像片段，点击“导出所选”后，任务会出现在这里。</p>
              <button class="btn btn-primary" type="button" data-action="replay-back">${icon("search", 14)}去查询页选择</button>
            </div>
          </div>
        </div>`;
    }
    const info = exportStateSummary(ws);
    const start = exportStartAction(ws);
    const percent = exportProgress(ws);
    return `
      <div class="export-page">
        <div class="export-top">
          <div class="export-path-card glass-sheen">
            <span class="export-section-label">导出位置</span>
            <div class="export-path-row">
              <span class="export-path mono" title="${esc(ex.path)}">${esc(ex.path)}</span>
              <button class="btn btn-secondary btn-sm" type="button" data-action="export-path">${icon("folder", 13)}更改路径</button>
              <button class="icon-btn" type="button" data-action="export-open-dir" aria-label="打开导出目录">${icon("arrow-up-right", 15)}</button>
            </div>
            <div class="export-path-hint">${icon("info", 12)}<span>按队列依次导出，可离开当前页面；完成的文件会出现在该目录。</span></div>
          </div>
          <div class="export-cta-card glass-sheen">
            <div class="export-cta-copy">
              <div class="export-cta-title" data-export-cta-title>${esc(exportCtaTitle(ws))}</div>
              <div class="export-cta-sub" data-export-cta-sub>${esc(exportCtaSub(ws))}</div>
            </div>
            <div class="export-cta-actions">
              <button class="btn btn-primary" type="button" data-action="export-start" data-export-start ${start.disabled ? "disabled" : ""}>${start.html}</button>
              <button class="btn btn-secondary" type="button" data-action="export-cancel" data-export-cancel ${info.running ? "" : "disabled"}>${icon("stop", 13)}全部取消</button>
            </div>
          </div>
        </div>
        <div class="table-card export-table-card glass-sheen">
          <div class="export-table-head">
            <h2>导出队列</h2>
            <span class="export-count">${tasks.length} 个任务</span>
            <span class="export-location">${esc(ex.path)}</span>
          </div>
          <div class="table-scroll">
            <table class="results-table export-table">
              <colgroup>
                <col style="width: 29%">
                <col style="width: 12%">
                <col style="width: 19%">
                <col style="width: 10%">
                <col style="width: 19%">
                <col style="width: 11%">
              </colgroup>
              <thead>
                <tr>
                  <th>文件名</th>
                  <th>通道</th>
                  <th>时间段</th>
                  <th>大小</th>
                  <th>进度</th>
                  <th>状态</th>
                </tr>
              </thead>
              <tbody>${tasks.map(exportRowHtml).join("")}</tbody>
            </table>
          </div>
          <div class="selection-bar export-footer" id="export-footer">
            <div class="selection-info" id="export-footer-info">${exportFooterInfoHtml(ws)}</div>
            <div class="export-total-progress">
              <span class="export-section-label" style="margin:0">总进度</span>
              <div class="export-total-bar" data-export-total-bar style="--pct:${percent}%"><span></span></div>
              <span class="export-total-value" data-export-total-value>${percent}%</span>
            </div>
            <div class="selection-actions">
              <button class="btn btn-secondary btn-sm" type="button" data-action="export-clear" data-export-clear ${info.running ? "disabled" : ""}>${icon("x", 12)}清除任务</button>
            </div>
          </div>
        </div>
      </div>`;
  }

  function updateExportProgressUI(ws) {
    if (state.workspace !== ws || state[ws].view !== "export") return;
    const ex = state[ws].exportInfo;
    const tasks = ex.tasks;
    const info = exportStateSummary(ws);
    tasks.forEach((task) => {
      const row = document.querySelector(`tr[data-task-id="${task.id}"]`);
      if (!row) return;
      const bar = row.querySelector("[data-task-bar]");
      if (bar) bar.style.setProperty("--pct", `${task.progress}%`);
      const pct = row.querySelector("[data-task-pct]");
      if (pct) pct.textContent = `${Math.round(task.progress)}%`;
      const stateEl = row.querySelector("[data-task-state]");
      if (stateEl) {
        stateEl.className = `export-state ${task.status}`;
        stateEl.textContent = TASK_LABELS[task.status] || task.status;
      }
    });
    const percent = exportProgress(ws);
    const totalBar = document.querySelector("[data-export-total-bar]");
    if (totalBar) totalBar.style.setProperty("--pct", `${percent}%`);
    const totalValue = document.querySelector("[data-export-total-value]");
    if (totalValue) totalValue.textContent = `${percent}%`;
    const title = document.querySelector("[data-export-cta-title]");
    if (title) title.textContent = exportCtaTitle(ws);
    const sub = document.querySelector("[data-export-cta-sub]");
    if (sub) sub.textContent = exportCtaSub(ws);
    const startBtn = document.querySelector("[data-export-start]");
    if (startBtn) {
      const action = exportStartAction(ws);
      startBtn.innerHTML = action.html;
      startBtn.disabled = action.disabled;
    }
    const cancelBtn = document.querySelector("[data-export-cancel]");
    if (cancelBtn) cancelBtn.disabled = !ex.running;
    const clearBtn = document.querySelector("[data-export-clear]");
    if (clearBtn) clearBtn.disabled = ex.running;
    const footerInfo = document.getElementById("export-footer-info");
    if (footerInfo) footerInfo.innerHTML = exportFooterInfoHtml(ws);
    const footer = document.getElementById("export-footer");
    if (footer) footer.dataset.running = ex.running ? "1" : "0";
    const count = document.querySelector(".export-table-head .export-count");
    if (count) count.textContent = `${info.tasks.length} 个任务`;
  }

  /* ------------------------------------------------------------------ */
  /* Toasts, modals and cinema                                           */
  /* ------------------------------------------------------------------ */

  function toastIcon(tone) {
    return {
      success: "check",
      warning: "alert-triangle",
      danger: "alert-circle",
      info: "info",
    }[tone] || "info";
  }

  function showToast(message, tone = "info", duration = 2600) {
    if (!toastHost) return;
    while (toastHost.children.length >= 3) toastHost.firstElementChild.remove();
    const toast = document.createElement("div");
    toast.className = `toast ${tone}`;
    toast.innerHTML = `<span class="toast-icon">${icon(toastIcon(tone), 14)}</span><span>${esc(message)}</span>`;
    toastHost.appendChild(toast);
    window.setTimeout(() => {
      toast.classList.add("leaving");
      window.setTimeout(() => toast.remove(), 240);
    }, duration);
  }

  function modalHeadHtml(kicker, title, sub = "") {
    return `
      <div class="modal-head">
        <div>
          <div class="modal-kicker">${esc(kicker)}</div>
          <h2 class="modal-title" id="modal-title">${esc(title)}</h2>
          ${sub ? `<p class="modal-sub">${esc(sub)}</p>` : ""}
        </div>
        <button class="icon-btn sm modal-close" type="button" data-action="modal-close" aria-label="关闭">${icon("x", 15)}</button>
      </div>`;
  }

  function openModal(innerHtml) {
    window.clearTimeout(modalCloseTimer);
    modalRoot.innerHTML = innerHtml;
    modalRoot.hidden = false;
    window.requestAnimationFrame(() => modalRoot.classList.add("open"));
    window.setTimeout(() => {
      const focusable = modalRoot.querySelector("input, select, .modal-actions .btn-primary");
      if (focusable) focusable.focus();
    }, 80);
  }

  function closeModal() {
    if (!modalRoot || modalRoot.hidden) return;
    modalRoot.classList.remove("open");
    window.clearTimeout(modalCloseTimer);
    modalCloseTimer = window.setTimeout(() => {
      modalRoot.hidden = true;
      modalRoot.innerHTML = "";
    }, 230);
  }

  function modalOpen() {
    return modalRoot && !modalRoot.hidden;
  }

  function openAddDeviceModal() {
    openModal(`
      <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="modal-title">
        ${modalHeadHtml("ADD DEVICE", "添加设备", "输入设备地址，加入当前工作台并立即开始连接。")}
        <form class="modal-body" data-form="add-device">
          <div class="modal-fields">
            <label class="modal-field">
              <span>设备名称</span>
              <input class="modal-input" name="device-name" type="text" maxlength="28" placeholder="例如：沪A·12345 车载终端" autocomplete="off">
            </label>
            <div class="modal-row">
              <label class="modal-field">
                <span>IP 地址</span>
                <input class="modal-input" name="device-ip" type="text" inputmode="decimal" placeholder="192.168.1.200" autocomplete="off">
              </label>
              <label class="modal-field">
                <span>端口</span>
                <input class="modal-input" name="device-port" type="number" min="1" max="65535" value="5677">
              </label>
            </div>
            <label class="modal-field">
              <span>视频通道数</span>
              <input class="modal-input" name="device-channels" type="number" min="1" max="8" value="4">
            </label>
            <div class="modal-error" data-modal-error></div>
          </div>
          <div class="modal-actions">
            <button class="btn btn-secondary" type="button" data-action="modal-close">取消</button>
            <button class="btn btn-primary" type="submit">${icon("plus", 14)}添加并连接</button>
          </div>
        </form>
      </div>`);
  }

  function openDeviceInfoModal(device) {
    if (!device) return;
    openModal(`
      <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="modal-title">
        ${modalHeadHtml("DEVICE INFO", "设备详情", device.name)}
        <div class="modal-body">
          <div class="info-grid-modal">
            <div><div class="label">设备型号</div><div class="value">${esc(device.model)}</div></div>
            <div><div class="label">视频通道</div><div class="value">${device.channels} 路</div></div>
            <div><div class="label">软件版本</div><div class="value">${esc(device.firmware)}</div></div>
            <div><div class="label">硬件版本</div><div class="value">${esc(device.hardware)}</div></div>
            <div class="wide"><div class="label">设备名称</div><div class="value">${esc(device.name)}</div></div>
            <div><div class="label">IP 地址</div><div class="value mono">${esc(device.ip)}:${device.port}</div></div>
            <div><div class="label">设备 ID</div><div class="value mono">${esc(device.devId)}</div></div>
            <div><div class="label">连接状态</div><div class="value">${device.online ? "在线" : "离线"}</div></div>
          </div>
          <div class="modal-actions">
            <button class="btn btn-primary" type="button" data-action="modal-close">知道了</button>
          </div>
        </div>
      </div>`);
  }

  function openSettingsModal() {
    openModal(`
      <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="modal-title">
        ${modalHeadHtml("PREFERENCES", "参数配置", "视觉与交互原型说明")}
        <div class="modal-body">
          <p style="margin:0">当前版本是液态玻璃视觉与核心工作流的交互原型。真实的设备端口、抓拍目录、默认码流与启动分格等参数，正式实现时会沿用现有的设置页与持久化配置。</p>
          <div class="proto-note">本原型不会写入系统设置，也不会连接真实设备或读取磁盘。</div>
          <div class="modal-actions">
            <button class="btn btn-secondary" type="button" data-action="open-help">查看交互说明</button>
            <button class="btn btn-primary" type="button" data-action="modal-close">知道了</button>
          </div>
        </div>
      </div>`);
  }

  function openMapSettingsModal() {
    const ws = state.workspace;
    const current = ws === "live" ? 0 : state[ws].player.mapProvider;
    openModal(`
      <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="modal-title">
        ${modalHeadHtml("MAP SERVICE", "地图设置", "切换轨迹地图使用的底图服务（原型演示，不请求在线地图）。")}
        <form class="modal-body" data-form="map-settings">
          <div class="modal-fields">
            <label class="modal-field">
              <span>地图服务</span>
              <select class="modal-input" name="map-provider">
                ${MAP_PROVIDERS.map((name, index) => `<option value="${index}"${index === current ? " selected" : ""}>${name}</option>`).join("")}
              </select>
            </label>
            <div class="modal-error" data-modal-error></div>
          </div>
          <div class="modal-actions">
            <button class="btn btn-secondary" type="button" data-action="modal-close">取消</button>
            <button class="btn btn-primary" type="submit">${icon("check", 14)}保存地图服务</button>
          </div>
        </form>
      </div>`);
  }

  function openPathModal(ws) {
    openModal(`
      <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="modal-title">
        ${modalHeadHtml("EXPORT PATH", "更改导出路径", "示例路径仅保存在当前页面状态中。")}
        <form class="modal-body" data-form="export-path" data-ws="${esc(ws)}">
          <div class="modal-fields">
            <label class="modal-field">
              <span>导出目录</span>
              <input class="modal-input" name="export-path" type="text" value="${esc(state[ws].exportInfo.path)}" spellcheck="false" autocomplete="off">
            </label>
            <div class="modal-error" data-modal-error></div>
          </div>
          <div class="modal-actions">
            <button class="btn btn-secondary" type="button" data-action="modal-close">取消</button>
            <button class="btn btn-primary" type="submit">${icon("check", 14)}保存路径</button>
          </div>
        </form>
      </div>`);
  }

  function openHelpModal() {
    const items = [
      ["切换工作区", "顶部三个页签切换实时预览、在线回放和本地回放。"],
      ["实时预览", "选择设备、切换 1/4/9/16 分格、选择画面后使用暂停、声音、抓拍与全屏。"],
      ["在线 / 本地查询", "点日历或有录像日期、输入搜索词、切换通道与类型筛选；点行勾选片段。"],
      ["播放器", "播放 / 暂停、切换组、调速、拖放时间轴、点击画面选择通道；右侧切换地图与通道。"],
      ["空间与背景", "支持展开传感器曲线、切换地图服务；导出或切换页面后可回到任务继续查看。"],
      ["键盘快捷键", "播放器内：空格 播放/暂停 · ←/→ 快退/快进 5 秒 · M 静音 · F 全屏 · Esc 退出全屏。"],
    ];
    openModal(`
      <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="modal-title">
        ${modalHeadHtml("PROTOTYPE GUIDE", "交互原型说明", "这是一个只用于演示的本地页面，不连接真实设备。")}
        <div class="modal-body">
          <ul class="help-list">
            ${items.map(([title, text]) => `<li>${icon("info", 14)}<span><b>${title}</b>：${text}</span></li>`).join("")}
          </ul>
          <div class="proto-note">示例设备、日期、录像、事件和地图画面均为演示数据；所有状态只存在于当前浏览器页面中。</div>
          <div class="modal-actions">
            <button class="btn btn-primary" type="button" data-action="modal-close">开始体验</button>
          </div>
        </div>
      </div>`);
  }

  function activateCinemaDom(target) {
    if (!target) return;
    target.classList.add("cinema-object");
    app.classList.add("cinema-on");
    cinemaTarget = target;
    cinemaExitHost.innerHTML = `<button class="cinema-exit" type="button" data-action="exit-cinema">${icon("arrow-left", 14)}退出全屏 <span style="opacity:.6;font-family:var(--font-mono);font-size:9px">Esc</span></button>`;
  }

  function clearCinemaDom() {
    if (cinemaTarget) cinemaTarget.classList.remove("cinema-object");
    if (app) app.classList.remove("cinema-on");
    cinemaTarget = null;
    if (cinemaExitHost) cinemaExitHost.innerHTML = "";
  }

  function toggleCinema(kind) {
    if (cinemaTarget) {
      clearCinemaDom();
      return;
    }
    if (kind === "live") {
      const device = liveDevice();
      const ch = state.live.selectedChannel;
      const tileState = ch <= device.channels ? ensureTileState(device, ch) : null;
      if (!tileState || tileState.offline || tileState.connecting) {
        showToast("当前通道未连接，无法进入全屏预览", "warning");
        return;
      }
      activateCinemaDom(document.querySelector(".live-layout .video-grid"));
      return;
    }
    if (state.workspace === "live") return;
    if (state[state.workspace].view !== "player") return;
    activateCinemaDom(document.querySelector(".player-layout .stage-shell"));
  }

  function flashTile(ch) {
    const tile = document.querySelector(`.video-tile[data-channel="${ch}"]`);
    if (!tile) return;
    tile.classList.remove("flash");
    void tile.offsetWidth;
    tile.classList.add("flash");
    window.setTimeout(() => tile.classList.remove("flash"), 560);
  }

  /* ------------------------------------------------------------------ */
  /* Playback and export runtime                                         */
  /* ------------------------------------------------------------------ */

  function pausePlayer(ws) {
    if (ws === "online" || ws === "local") state[ws].player.playing = false;
  }

  function tickPlayback(dt) {
    ["online", "local"].forEach((ws) => {
      const r = state[ws];
      if (r.view !== "player" || !r.player.playing) return;
      const group = playerGroup(ws);
      if (!group) return;
      const duration = Math.max(1, group.endSec - group.startSec);
      r.player.elapsed += dt * r.player.speed;
      if (r.player.elapsed >= duration) r.player.elapsed %= duration;
      if (state.workspace === ws && r.view === "player") updatePlayerClockUI();
    });
  }

  function tickExports(dt) {
    ["online", "local"].forEach((ws) => {
      const ex = state[ws].exportInfo;
      if (!ex.running) return;
      let current = ex.tasks.find((task) => task.status === "run");
      if (!current) {
        current = ex.tasks.find((task) => task.status === "wait");
        if (!current) {
          ex.running = false;
          return;
        }
        current.status = "run";
      }
      current.progress = Math.min(100, current.progress + dt * 65);
      if (current.progress >= 100) {
        current.progress = 100;
        current.status = "done";
        const next = ex.tasks.find((task) => task.status === "wait");
        if (next) {
          next.status = "run";
        } else {
          ex.running = false;
          const label = ws === "online" ? "在线回放" : "本地回放";
          showToast(`${label} · 全部导出完成`, "success", 3200);
        }
      }
      if (state.workspace === ws && state[ws].view === "export") {
        updateExportProgressUI(ws);
        renderFooterBar();
      }
    });
  }

  function tick() {
    const now = performance.now();
    const dt = Math.min(0.6, Math.max(0, (now - lastTick) / 1000));
    lastTick = now;
    tickPlayback(dt);
    tickExports(dt);
  }

  function prepareExport(ws, clips) {
    if (!clips.length) return false;
    const r = state[ws];
    if (r.exportInfo.running) {
      showToast("已有导出任务正在进行，请先在导出页处理或取消", "warning");
      return false;
    }
    r.exportInfo.tasks = clips.map((clip) => ({
      id: uid("task"),
      clipId: clip.id,
      name: taskName(clip),
      ch: clip.ch,
      chName: clip.chName,
      startLabel: clip.startLabel,
      endLabel: clip.endLabel,
      sizeMB: clip.sizeMB,
      progress: 0,
      status: "wait",
    }));
    r.exportInfo.running = false;
    pausePlayer(ws);
    r.view = "export";
    renderPage();
    showToast(`已创建 ${clips.length} 个导出任务`, "success");
    return true;
  }

  function startExport(ws) {
    const ex = state[ws].exportInfo;
    if (ex.running || !ex.tasks.length) return;
    if (ex.tasks.every((task) => task.status === "done")) return;
    ex.tasks.forEach((task) => {
      if (task.status === "cancel") task.status = "wait";
    });
    let current = ex.tasks.find((task) => task.status === "run");
    if (!current) {
      current = ex.tasks.find((task) => task.status === "wait");
      if (current) current.status = "run";
    }
    if (!current) return;
    ex.running = true;
    renderPage();
  }

  function cancelExport(ws) {
    const ex = state[ws].exportInfo;
    if (!ex.running) return;
    ex.running = false;
    ex.tasks.forEach((task) => {
      if (task.status === "run" || task.status === "wait") task.status = "cancel";
    });
    renderPage();
    showToast("已取消剩余导出任务", "warning");
  }

  function clearExport(ws) {
    const ex = state[ws].exportInfo;
    if (ex.running) return;
    ex.tasks = [];
    renderPage();
    showToast("已清除导出任务", "info");
  }

  function openTasksPage() {
    const current = state.workspace;
    let target;
    if (current !== "live") {
      if (state[current].exportInfo.tasks.length) target = current;
      else if (state.online.exportInfo.tasks.length) target = "online";
      else if (state.local.exportInfo.tasks.length) target = "local";
      else target = current;
    } else if (state.online.exportInfo.tasks.length) target = "online";
    else if (state.local.exportInfo.tasks.length) target = "local";
    else target = "online";
    if (current !== "live" && current !== target) pausePlayer(current);
    state.workspace = target;
    state[target].view = "export";
    renderPage();
  }

  /* ------------------------------------------------------------------ */
  /* Replay navigation helpers                                           */
  /* ------------------------------------------------------------------ */

  function switchWorkspace(target) {
    if (target === state.workspace) return;
    if (state.workspace !== "live") pausePlayer(state.workspace);
    clearCinemaDom();
    state.workspace = target;
    renderPage();
  }

  function applyDate(ws, dateStr) {
    const [y, m, d] = String(dateStr).split("-").map(Number);
    if (!y || !m || !d) return;
    const r = state[ws];
    r.selectedDate = { y, m, d };
    r.calView = { y, m };
    r.quick = null;
    r.dateRange = {
      from: dateStr,
      to: dateStr,
      fromTime: "00:00:00",
      toTime: "23:59:59",
    };
    loadClipsForQuery(ws, true);
    if (state.workspace === ws) renderPage();
    if (!r.clips.length) {
      showToast(`${dateStr} 没有可用的录像片段`, "warning");
    }
  }

  function applyQuickRange(ws, key) {
    if (!QUICK_RANGES[key]) return;
    const r = state[ws];
    r.quick = key;
    r.selectedDate = { ...TODAY };
    r.calView = { y: TODAY.y, m: TODAY.m };
    r.dateRange = quickRange(key);
    loadClipsForQuery(ws, true);
    if (state.workspace === ws) renderPage();
  }

  function changeCalendar(ws, delta) {
    const r = state[ws];
    r.calView = addMonth(r.calView, delta);
    if (state.workspace === ws) renderPage();
  }

  function startPlayer(ws) {
    const picks = selectedClips(ws);
    if (!picks.length) {
      showToast("请先勾选至少一段录像", "warning");
      return;
    }
    const groups = groupClips(picks);
    if (!groups.length) return;
    const previous = state[ws].player;
    const p = makePlayerState();
    p.clipIds = picks.map((clip) => clip.id);
    p.currentGroup = 0;
    p.elapsed = 272;
    p.playing = true;
    p.focusChannel = groups[0].clips[0].ch;
    p.mapProvider = previous.mapProvider || 0;
    state[ws].player = p;
    state[ws].view = "player";
    renderPage();
  }

  function backToQuery(ws) {
    pausePlayer(ws);
    state[ws].view = "query";
    renderPage();
  }

  function resetQuery(ws) {
    const r = state[ws];
    r.selectedDate = { ...TODAY };
    r.calView = { y: TODAY.y, m: TODAY.m };
    r.quick = "today";
    r.dateRange = quickRange("today");
    r.filters = { channel: "all", type: "all" };
    r.search = "";
    r.queryLoading = false;
    loadClipsForQuery(ws, true);
    renderPage();
    showToast("已重置查询条件", "info");
  }

  function runQuery(ws) {
    const r = state[ws];
    if (r.queryLoading) return;
    if (ws === "online") {
      const device = deviceById(r.deviceId);
      if (!device || !device.online) {
        showToast("设备当前离线，无法查询录像", "warning");
        return;
      }
    }
    r.queryLoading = true;
    renderPage();
    window.setTimeout(() => {
      const current = state[ws];
      if (!current.queryLoading) return;
      current.queryLoading = false;
      if (current.view !== "query") return;
      loadClipsForQuery(ws, true);
      if (state.workspace === ws) renderPage();
      if (current.clips.length) {
        showToast(`查询完成 · 找到 ${current.clips.length} 个录像片段`, "success");
      } else {
        showToast("未查到录像，请调整日期或设备", "warning");
      }
    }, 850);
  }

  function goToChannelFromReplay(ws, ch) {
    const p = state[ws].player;
    if (p.grid === 1) return;
    p.focusChannel = ch;
    renderPage();
  }

  /* ------------------------------------------------------------------ */
  /* Live interaction helpers                                            */
  /* ------------------------------------------------------------------ */

  function selectLiveChannel(ch) {
    if (ch === state.live.selectedChannel) return;
    state.live.selectedChannel = ch;
    renderPage();
  }

  function currentLiveTileInfo() {
    const device = liveDevice();
    const ch = state.live.selectedChannel;
    if (ch > device.channels) {
      return { ok: false, reason: "该通道未接入", device, ch };
    }
    const tileState = ensureTileState(device, ch);
    if (tileState.offline) {
      return { ok: false, reason: "当前通道离线", device, ch, tileState };
    }
    if (tileState.connecting) {
      return { ok: false, reason: "当前通道正在重连", device, ch, tileState };
    }
    return { ok: true, device, ch, tileState };
  }

  function toggleLiveTilePlay(ch) {
    const device = liveDevice();
    if (ch > device.channels) return;
    const tileState = ensureTileState(device, ch);
    if (tileState.offline || tileState.connecting) {
      showToast("通道未连接，暂时无法预览", "warning");
      return;
    }
    tileState.paused = !tileState.paused;
    renderPage();
  }

  function toggleLiveAudio(ch) {
    const device = liveDevice();
    if (ch > device.channels) return;
    const tileState = ensureTileState(device, ch);
    if (tileState.offline || tileState.connecting) {
      showToast("通道未连接，无法开启音频", "warning");
      return;
    }
    if (!tileState.audio) {
      for (let other = 1; other <= device.channels; other += 1) {
        ensureTileState(device, other).audio = false;
      }
      tileState.audio = true;
    } else {
      tileState.audio = false;
    }
    renderPage();
  }

  function retryLiveChannel(ch) {
    const device = liveDevice();
    if (ch > device.channels) return;
    const tileState = ensureTileState(device, ch);
    if (tileState.connecting) return;
    tileState.connecting = true;
    renderPage();
    window.setTimeout(() => {
      tileState.connecting = false;
      const canConnect = device.online || (device.id === "d1" && ch === 3);
      if (canConnect) {
        tileState.offline = false;
        tileState.paused = false;
        showToast(`${channelCode(ch)} ${channelName(ch)} 已重新连接`, "success");
      } else {
        tileState.offline = true;
        showToast("设备当前离线，暂时无法连接", "danger");
      }
      if (state.workspace === "live" && state.live.deviceId === device.id) renderPage();
    }, 1050);
  }

  function liveSnapshot() {
    const info = currentLiveTileInfo();
    if (!info.ok) {
      showToast(`${info.reason}，无法抓拍`, "warning");
      return;
    }
    flashTile(info.ch);
    showToast(`已抓拍 ${channelCode(info.ch)} ${channelName(info.ch)} · 保存到 snapshots/`, "success");
  }

  function liveKeyframe() {
    const info = currentLiveTileInfo();
    if (!info.ok) {
      showToast(`${info.reason}，无法请求关键帧`, "warning");
      return;
    }
    flashTile(info.ch);
    showToast(`已请求关键帧 · ${channelCode(info.ch)} ${channelName(info.ch)}`, "success");
  }

  function scanDevices() {
    if (state.live.scanning) return;
    state.live.scanning = true;
    renderPage();
    window.setTimeout(() => {
      state.live.scanning = false;
      if (state.workspace === "live") renderPage();
      showToast(`扫描完成 · 当前网络共 ${devices.length} 台设备`, "success");
    }, 1050);
  }

  /* ------------------------------------------------------------------ */
  /* Player interaction helpers                                          */
  /* ------------------------------------------------------------------ */

  function togglePlayer(ws) {
    const r = state[ws];
    if (r.view !== "player" || !playerGroup(ws)) return;
    r.player.playing = !r.player.playing;
    renderPage();
  }

  function stopPlayer(ws) {
    const r = state[ws];
    if (r.view !== "player") return;
    r.player.playing = false;
    r.player.elapsed = 0;
    renderPage();
  }

  function goPlayerGroup(ws, delta) {
    const r = state[ws];
    if (r.view !== "player") return;
    const groups = playerGroups(ws);
    const next = playerIndex(ws) + delta;
    if (next < 0 || next >= groups.length) return;
    r.player.currentGroup = next;
    r.player.elapsed = 0;
    r.player.playing = true;
    r.player.focusChannel = groups[next].clips[0].ch;
    renderPage();
  }

  function seekTimeline(ws, el, event) {
    const r = state[ws];
    if (r.view !== "player") return;
    const group = playerGroup(ws);
    if (!group) return;
    const rect = el.getBoundingClientRect();
    const fraction = Math.max(0, Math.min(1, (event.clientX - rect.left) / Math.max(1, rect.width)));
    const duration = Math.max(1, group.endSec - group.startSec);
    r.player.elapsed = duration * fraction;
    updatePlayerClockUI();
  }

  function focusPlayerChannel(ws, ch) {
    const r = state[ws];
    if (r.view !== "player") return;
    r.player.focusChannel = ch;
    renderPage();
  }

  function playerSnapshot(ws) {
    const r = state[ws];
    if (r.view !== "player") return;
    const group = playerGroup(ws);
    if (!group) return;
    const p = r.player;
    const ch = p.grid === 1 ? group.clips[0].ch : p.focusChannel;
    flashTile(ch);
    showToast(`已抓取 ${channelCode(ch)} ${channelName(ch)} 当前画面`, "success");
  }

  /* ------------------------------------------------------------------ */
  /* Modal form handlers                                                 */
  /* ------------------------------------------------------------------ */

  function submitAddDevice(form) {
    const error = form.querySelector("[data-modal-error]");
    const name = form.elements["device-name"].value.trim();
    const ip = form.elements["device-ip"].value.trim();
    const port = Math.max(1, Math.min(65535, Number(form.elements["device-port"].value) || 5677));
    const channels = Math.max(1, Math.min(8, Number(form.elements["device-channels"].value) || 4));
    if (!name) {
      error.textContent = "请输入设备名称。";
      form.elements["device-name"].focus();
      return;
    }
    if (!/^(\d{1,3}\.){3}\d{1,3}$/.test(ip)) {
      error.textContent = "请输入有效的 IPv4 地址，例如 192.168.1.200。";
      form.elements["device-ip"].focus();
      return;
    }
    if (devices.some((device) => device.ip === ip)) {
      error.textContent = "这个 IP 已经在设备列表中。";
      form.elements["device-ip"].focus();
      return;
    }
    const id = uid("device");
    const device = {
      id,
      name,
      ip,
      port,
      channels,
      online: true,
      model: channels > 4 ? "DS-M6508" : "DS-M5504",
      firmware: "V3.3.01",
      hardware: "H1.3",
      devId: `DR-${String(Date.now()).slice(-5)}`,
    };
    devices.push(device);
    state.live.deviceId = id;
    state.live.selectedChannel = 1;
    state.live.search = "";
    state.workspace = "live";
    closeModal();
    renderPage();
    showToast(`已添加并连接 ${name}`, "success");
  }

  function submitExportPath(form) {
    const ws = form.dataset.ws;
    const error = form.querySelector("[data-modal-error]");
    const value = form.elements["export-path"].value.trim();
    if (!value) {
      error.textContent = "请输入导出目录。";
      return;
    }
    if (!state[ws]) return;
    state[ws].exportInfo.path = value;
    closeModal();
    if (state.workspace === ws) renderPage();
    showToast("导出路径已更新", "success");
  }

  function submitMapSettings(form) {
    const ws = state.workspace;
    if (ws === "live") {
      closeModal();
      return;
    }
    const provider = Number(form.elements["map-provider"].value) || 0;
    state[ws].player.mapProvider = Math.max(0, Math.min(MAP_PROVIDERS.length - 1, provider));
    closeModal();
    renderPage();
    showToast(`地图服务已切换为 ${MAP_PROVIDERS[state[ws].player.mapProvider]}`, "success");
  }

  /* ------------------------------------------------------------------ */
  /* Action dispatcher                                                   */
  /* ------------------------------------------------------------------ */

  function activeReplay() {
    return state.workspace === "online" || state.workspace === "local"
      ? state.workspace
      : null;
  }

  function replayView(view) {
    const ws = activeReplay();
    return ws && state[ws].view === view ? ws : null;
  }

  const actions = {
    "go-live": () => switchWorkspace("live"),

    nav: (el) => switchWorkspace(el.dataset.workspace),

    "open-tasks": () => openTasksPage(),

    "toggle-theme": () => {
      const dark = document.documentElement.classList.toggle("theme-dark");
      const button = document.querySelector(".theme-toggle");
      if (button) {
        const hint = dark ? "切换到浅色玻璃" : "切换到星夜玻璃";
        button.innerHTML = icon(dark ? "sun" : "moon", 15);
        button.title = hint;
        button.setAttribute("aria-label", hint);
      }
      showToast(dark ? "已切换为星夜玻璃" : "已切换为浅色玻璃", "info", 1500);
    },

    "select-device": (el) => {
      if (el.dataset.deviceId === state.live.deviceId) return;
      state.live.deviceId = el.dataset.deviceId;
      state.live.selectedChannel = 1;
      renderPage();
    },

    "add-device": () => openAddDeviceModal(),

    "scan-devices": () => scanDevices(),

    "device-info": () => openDeviceInfoModal(liveDevice()),

    "open-online-device": () => {
      if (state.workspace !== "live") pausePlayer(state.workspace);
      state.online.deviceId = liveDevice().id;
      state.online.view = "query";
      loadClipsForQuery("online", true);
      state.workspace = "online";
      renderPage();
      showToast("已打开在线回放 · 查看该设备录像", "info");
    },

    layout: (el) => {
      const layout = Number(el.dataset.layout);
      if (!LAYOUTS.includes(layout)) return;
      state.live.layout = layout;
      if (state.live.selectedChannel > layout) state.live.selectedChannel = 1;
      renderPage();
    },

    "select-tile": (el) => {
      const ch = Number(el.dataset.channel);
      if (state.workspace === "live") {
        selectLiveChannel(ch);
        return;
      }
      const ws = replayView("player");
      if (ws) focusPlayerChannel(ws, ch);
    },

    "tile-toggle-play": (el) => toggleLiveTilePlay(Number(el.dataset.channel)),

    "tile-audio": (el) => toggleLiveAudio(Number(el.dataset.channel)),

    "retry-channel": (el) => retryLiveChannel(Number(el.dataset.channel)),

    "live-snapshot": () => liveSnapshot(),

    "live-keyframe": () => liveKeyframe(),

    "toggle-cinema": (el) => toggleCinema(el.dataset.target || "live"),

    "exit-cinema": () => clearCinemaDom(),

    "open-help": () => openHelpModal(),

    "open-settings": () => openSettingsModal(),

    "table-settings": () => {
      if (replayView("query")) showToast("列表显示设置会在正式版本中提供", "info");
    },

    "query-reset": () => {
      const ws = replayView("query");
      if (ws) resetQuery(ws);
    },

    "quick-range": (el) => {
      const ws = replayView("query");
      if (ws) applyQuickRange(ws, el.dataset.quick);
    },

    "cal-prev": () => {
      const ws = replayView("query");
      if (ws) changeCalendar(ws, -1);
    },

    "cal-next": () => {
      const ws = replayView("query");
      if (ws) changeCalendar(ws, 1);
    },

    "select-date": (el) => {
      const ws = replayView("query");
      if (ws) applyDate(ws, el.dataset.date);
    },

    "toggle-clip": (el) => {
      const ws = replayView("query");
      if (!ws) return;
      const r = state[ws];
      const id = el.dataset.clipId;
      if (!id) return;
      if (r.selectedIds.has(id)) r.selectedIds.delete(id);
      else r.selectedIds.add(id);
      updateQueryResultsUI(ws);
    },

    "query-toggle-all": () => {
      const ws = replayView("query");
      if (!ws) return;
      const r = state[ws];
      const visible = visibleClips(ws);
      if (!visible.length) return;
      const allSelected = visible.every((clip) => r.selectedIds.has(clip.id));
      if (allSelected) visible.forEach((clip) => r.selectedIds.delete(clip.id));
      else visible.forEach((clip) => r.selectedIds.add(clip.id));
      updateQueryResultsUI(ws);
    },

    "run-query": () => {
      const ws = replayView("query");
      if (ws) runQuery(ws);
    },

    "query-play": () => {
      const ws = replayView("query");
      if (ws) startPlayer(ws);
    },

    "query-export": () => {
      const ws = replayView("query");
      if (ws) prepareExport(ws, selectedClips(ws));
    },

    "replay-back": () => {
      const ws = activeReplay();
      if (ws) backToQuery(ws);
    },

    "player-toggle": () => {
      const ws = replayView("player");
      if (ws) togglePlayer(ws);
    },

    "player-stop": () => {
      const ws = replayView("player");
      if (ws) stopPlayer(ws);
    },

    "player-prev": () => {
      const ws = replayView("player");
      if (ws) goPlayerGroup(ws, -1);
    },

    "player-next": () => {
      const ws = replayView("player");
      if (ws) goPlayerGroup(ws, 1);
    },

    "player-mute": () => {
      const ws = replayView("player");
      if (!ws) return;
      state[ws].player.muted = !state[ws].player.muted;
      renderPage();
    },

    "player-snapshot": () => {
      const ws = replayView("player");
      if (ws) playerSnapshot(ws);
    },

    "player-sensors": () => {
      const ws = replayView("player");
      if (!ws) return;
      state[ws].player.sensorsOpen = !state[ws].player.sensorsOpen;
      renderPage();
    },

    "player-context": (el) => {
      const ws = replayView("player");
      if (!ws) return;
      state[ws].player.contextTab = el.dataset.tab === "channels" ? "channels" : "map";
      renderPage();
    },

    "player-focus-channel": (el) => {
      const ws = replayView("player");
      if (ws) focusPlayerChannel(ws, Number(el.dataset.channel));
    },

    "player-tile-audio": (el) => {
      const ws = replayView("player");
      if (!ws) return;
      const p = state[ws].player;
      const ch = Number(el.dataset.channel);
      if (p.focusChannel === ch && !p.muted) p.muted = true;
      else {
        p.focusChannel = ch;
        p.muted = false;
      }
      renderPage();
    },

    "cycle-map-provider": () => {
      const ws = replayView("player");
      if (!ws) return;
      const p = state[ws].player;
      p.mapProvider = (p.mapProvider + 1) % MAP_PROVIDERS.length;
      renderPage();
      showToast(`地图服务已切换为 ${MAP_PROVIDERS[p.mapProvider]}（演示）`, "info");
    },

    "map-settings": () => openMapSettingsModal(),

    "events-all": () => showToast("已显示当前时段全部关键事件（示例）", "info"),

    "timeline-seek": (el, event) => {
      const ws = replayView("player");
      if (ws) seekTimeline(ws, el, event);
    },

    "player-export": () => {
      const ws = replayView("player");
      if (!ws) return;
      const group = playerGroup(ws);
      if (group) prepareExport(ws, group.clips);
    },

    "export-start": () => {
      const ws = replayView("export");
      if (ws) startExport(ws);
    },

    "export-cancel": () => {
      const ws = replayView("export");
      if (ws) cancelExport(ws);
    },

    "export-path": () => {
      const ws = replayView("export");
      if (ws) openPathModal(ws);
    },

    "export-open-dir": () => {
      const ws = replayView("export");
      if (ws) showToast(`已在文件管理器中打开 ${state[ws].exportInfo.path}（演示）`, "info");
    },

    "export-clear": () => {
      const ws = replayView("export");
      if (ws) clearExport(ws);
    },

    "modal-close": () => closeModal(),
  };

  /* ------------------------------------------------------------------ */
  /* DOM events                                                          */
  /* ------------------------------------------------------------------ */

  function syncSelectText(select) {
    const wrap = select.closest(".lg-select");
    if (!wrap) return;
    const text = wrap.querySelector(".lg-select-text");
    if (text) text.textContent = select.options[select.selectedIndex]?.textContent || "";
  }

  function handleSelectChange(event) {
    const select = event.target.closest("select[data-change-action]");
    if (!select) return;
    const action = select.dataset.changeAction;
    syncSelectText(select);
    if (action === "stream") {
      if (state.workspace !== "live") return;
      state.live.stream = select.value === "sub" ? "sub" : "main";
      renderPage();
      return;
    }
    if (action === "query-device") {
      const ws = replayView("query");
      if (!ws) return;
      const r = state[ws];
      if (ws === "online") r.deviceId = select.value;
      else r.sourceId = select.value;
      loadClipsForQuery(ws, true);
      renderPage();
      if (ws === "online" && !deviceById(r.deviceId)?.online) {
        showToast("设备当前离线，无法读取该设备的录像", "warning");
      }
      return;
    }
    if (action === "filter-channel" || action === "filter-type") {
      const ws = replayView("query");
      if (!ws) return;
      if (action === "filter-channel") state[ws].filters.channel = select.value;
      else state[ws].filters.type = select.value;
      updateQueryResultsUI(ws);
      return;
    }
    if (action === "player-speed") {
      const ws = replayView("player");
      if (!ws) return;
      state[ws].player.speed = Number(select.value) || 1;
      return;
    }
    if (action === "player-grid") {
      const ws = replayView("player");
      if (!ws) return;
      const p = state[ws].player;
      p.grid = LAYOUTS.includes(Number(select.value)) ? Number(select.value) : 4;
      if (p.grid === 1) {
        const group = playerGroup(ws);
        if (group) p.focusChannel = group.clips[0].ch;
      }
      renderPage();
    }
  }

  function handleInput(event) {
    const input = event.target.closest("[data-input-action]");
    if (!input) return;
    const action = input.dataset.inputAction;
    if (action === "device-search") {
      state.live.search = input.value;
      updateDeviceListUI();
      return;
    }
    if (action === "query-search") {
      const ws = replayView("query");
      if (!ws) return;
      state[ws].search = input.value;
      updateQueryResultsUI(ws);
      return;
    }
    if (action === "player-volume") {
      const ws = replayView("player");
      if (!ws) return;
      const value = Math.max(0, Math.min(100, Number(input.value) || 0));
      state[ws].player.volume = value;
      input.style.setProperty("--val", `${value}%`);
    }
  }

  function handleSubmit(event) {
    const form = event.target.closest("form[data-form]");
    if (!form) return;
    event.preventDefault();
    if (form.dataset.form === "add-device") submitAddDevice(form);
    else if (form.dataset.form === "export-path") submitExportPath(form);
    else if (form.dataset.form === "map-settings") submitMapSettings(form);
  }

  function handleKeydown(event) {
    if (event.key === "Escape") {
      if (modalOpen()) {
        closeModal();
        return;
      }
      if (cinemaTarget) {
        clearCinemaDom();
        return;
      }
      return;
    }
    if (modalOpen()) return;
    const target = event.target;
    if (
      target instanceof Element &&
      target.closest("input, textarea, select, button, a, [contenteditable='true']")
    ) {
      return;
    }
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const ws = replayView("player");
    if (!ws) return;
    const r = state[ws];
    const p = r.player;
    const group = playerGroup(ws);
    if (!group) return;
    const duration = Math.max(1, group.endSec - group.startSec);
    if (event.code === "Space") {
      event.preventDefault();
      togglePlayer(ws);
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      p.elapsed = Math.max(0, p.elapsed - 5);
      updatePlayerClockUI();
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      p.elapsed = Math.min(duration, p.elapsed + 5);
      updatePlayerClockUI();
    } else if (event.key.toLowerCase() === "m") {
      p.muted = !p.muted;
      renderPage();
    } else if (event.key.toLowerCase() === "f") {
      toggleCinema("player");
    }
  }

  function handlePointerSheen(event) {
    if (!(event.target instanceof Element)) return;
    const surface = event.target.closest(".glass-sheen");
    if (!surface) return;
    const rect = surface.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    surface.style.setProperty("--gx", `${(((event.clientX - rect.left) / rect.width) * 100).toFixed(1)}%`);
    surface.style.setProperty("--gy", `${(((event.clientY - rect.top) / rect.height) * 100).toFixed(1)}%`);
  }

  function bindEvents() {
    document.addEventListener("click", (event) => {
      if (event.target === modalRoot) {
        closeModal();
        return;
      }
      const target = event.target instanceof Element ? event.target.closest("[data-action]") : null;
      if (!target) return;
      const handler = actions[target.dataset.action];
      if (handler) handler(target, event);
    });
    document.addEventListener("change", handleSelectChange);
    document.addEventListener("input", handleInput);
    document.addEventListener("submit", handleSubmit);
    document.addEventListener("keydown", handleKeydown);
    document.addEventListener("pointermove", handlePointerSheen, { passive: true });
  }

  function boot() {
    bootShell();
    bindEvents();
    lastTick = performance.now();
    renderPage();
    window.setInterval(tick, 200);
    if (!onboardingShown) {
      onboardingShown = true;
      window.setTimeout(() => {
        showToast("可交互原型：试试切换页签、设备、分屏或勾选录像片段", "info", 4600);
      }, 550);
    }
  }

  boot();
})();
