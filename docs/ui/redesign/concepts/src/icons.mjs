const ICONS = {
  video:
    '<rect x="3" y="6" width="12.5" height="12" rx="2.2"/><path d="m15.5 10.2 5.5-3.1v9.8l-5.5-3.1z"/>',
  "video-off":
    '<path d="M8 6h5.5a2 2 0 0 1 2 2v3.6M15.5 14v2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 1.3-1.9M21 7.1v9.8l-5.5-3.1"/><path d="M3 3l18 18"/>',
  replay:
    '<path d="M3.5 12a8.5 8.5 0 1 0 2.6-6.1L3.5 8.1"/><path d="M3.5 3.5v4.6h4.6"/><path d="M10.2 8.7l5.4 3.3-5.4 3.3z" fill="currentColor" stroke="none"/>',
  local:
    '<rect x="3" y="4.5" width="18" height="15" rx="2.2"/><path d="M3 13.2h18"/><path d="M6.8 16.5h3.2"/><circle cx="16.2" cy="16.5" r="0.8" fill="currentColor" stroke="none"/>',
  download:
    '<path d="M12 3.5v11.2"/><path d="m7.5 10.6 4.5 4.5 4.5-4.5"/><path d="M4.5 20h15"/>',
  shield:
    '<path d="M12 3.2 5 6.1v5.1c0 4.1 2.7 7.6 7 9.6 4.3-2 7-5.5 7-9.6V6.1z"/><path d="m8.9 11.9 2.1 2.1 4.1-4.2"/>',
  search:
    '<circle cx="10.8" cy="10.8" r="6.3"/><path d="m15.5 15.5 4.5 4.5"/>',
  plus:
    '<path d="M12 5v14M5 12h14"/>',
  scan:
    '<path d="M4 9V5.8A1.8 1.8 0 0 1 5.8 4H9M15 4h3.2A1.8 1.8 0 0 1 20 5.8V9M20 15v3.2a1.8 1.8 0 0 1-1.8 1.8H15M9 20H5.8A1.8 1.8 0 0 1 4 18.2V15"/><circle cx="12" cy="12" r="2.4"/><path d="M12 8.8V7M12 17v-1.8M8.8 12H7M17 12h-1.8"/>',
  refresh:
    '<path d="M20 7v5h-5"/><path d="M4.6 16.8 4 12a8 8 0 0 1 13.8-5L20 9.2"/><path d="M4 17v-5h5"/><path d="M19.4 7.2 20 12a8 8 0 0 1-13.8 5L4 14.8"/>',
  dvr:
    '<rect x="3" y="4" width="18" height="12.5" rx="2.2"/><path d="M8 20h8M12 16.5V20"/><circle cx="7" cy="9" r="1" fill="currentColor" stroke="none"/><path d="M11.2 9.2h5.3M7 12.3h9.5"/>',
  "chevron-down":
    '<path d="m6.5 9.2 5.5 5.5 5.5-5.5"/>',
  "chevron-up":
    '<path d="m6.5 14.8 5.5-5.5 5.5 5.5"/>',
  "chevron-left":
    '<path d="m14.5 6 -6 6 6 6"/>',
  "chevron-right":
    '<path d="m9.5 6 6 6-6 6"/>',
  "arrow-right":
    '<path d="M4.5 12h15"/><path d="m14 6.5 5.5 5.5-5.5 5.5"/>',
  "arrow-left":
    '<path d="M19.5 12h-15"/><path d="m10 6.5-5.5 5.5 5.5 5.5"/>',
  "arrow-up-right":
    '<path d="M7 17 17 7M8 7h9v9"/>',
  settings:
    '<path d="M4 7h8M16.5 7H20M4 17h2.5M11 17h9"/><circle cx="14.2" cy="7" r="2.2"/><circle cx="8.8" cy="17" r="2.2"/>',
  camera:
    '<path d="M4.2 7.6h2.9l1.3-2h6.8l1.3 2h3.3A1.7 1.6 0 0 1 21.5 9v9.4a1.7 1.6 0 0 1-1.7 1.6H4.2a1.7 1.6 0 0 1-1.7-1.6V9.2a1.7 1.6 0 0 1 1.7-1.6Z"/><circle cx="12" cy="13.3" r="3.5"/>',
  bookmark:
    '<path d="M6.5 4.5h11v16l-5.5-3.7-5.5 3.7z"/>',
  maximize:
    '<path d="M8.5 3.5H4A.5.5 0 0 0 3.5 4v4.5M15.5 3.5H20a.5.5 0 0 1 .5.5v4.5M20.5 15.5V20a.5.5 0 0 1-.5.5h-4.5M8.5 20.5H4a.5.5 0 0 1-.5-.5v-4.5"/>',
  more:
    '<circle cx="5.5" cy="12" r="1.1" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.1" fill="currentColor" stroke="none"/><circle cx="18.5" cy="12" r="1.1" fill="currentColor" stroke="none"/>',
  info:
    '<circle cx="12" cy="12" r="9"/><path d="M12 10.8v5.3"/><circle cx="12" cy="7.7" r=".9" fill="currentColor" stroke="none"/>',
  grid:
    '<rect x="3.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.6"/>',
  play:
    '<path d="M8.5 5.3v13.4L19 12z" fill="currentColor" stroke="none"/>',
  pause:
    '<rect x="6.8" y="5.2" width="3.7" height="13.6" rx="1" fill="currentColor" stroke="none"/><rect x="13.5" y="5.2" width="3.7" height="13.6" rx="1" fill="currentColor" stroke="none"/>',
  stop:
    '<rect x="6.2" y="6.2" width="11.6" height="11.6" rx="1.3" fill="currentColor" stroke="none"/>',
  "skip-back":
    '<path d="M6.2 5.5v13"/><path d="M18.5 6.1v11.8L8.7 12z" fill="currentColor" stroke="none"/>',
  "skip-forward":
    '<path d="M17.8 5.5v13"/><path d="M5.5 6.1v11.8L15.3 12z" fill="currentColor" stroke="none"/>',
  volume:
    '<path d="M3.5 9.4h3.7l4.5-3.8v12.8l-4.5-3.8H3.5z"/><path d="M15.1 9.1a4.1 4.1 0 0 1 0 5.8M17.8 6.5a7.7 7.7 0 0 1 0 11"/>',
  "volume-x":
    '<path d="M3.5 9.4h3.7l4.5-3.8v12.8l-4.5-3.8H3.5z"/><path d="m15.6 9.3 5 5.4M20.6 9.3l-5 5.4"/>',
  image:
    '<rect x="3.5" y="4.5" width="17" height="15" rx="2.2"/><circle cx="8.3" cy="9.2" r="1.3"/><path d="m4.5 17 4.8-4.6 3.2 3 2.5-2.3 4.5 4"/>',
  expand:
    '<path d="M8.5 3.5H4A.5.5 0 0 0 3.5 4v4.5M15.5 3.5H20a.5.5 0 0 1 .5.5v4.5M20.5 15.5V20a.5.5 0 0 1-.5.5h-4.5M8.5 20.5H4a.5.5 0 0 1-.5-.5v-4.5"/>',
  map:
    '<path d="m3.5 6 5.4-2.2 6.2 2.4 5.4-2.2v13.9l-5.4 2.2-6.2-2.4-5.4 2.2z"/><path d="M8.9 3.8v13.9M15.1 6.2v13.9"/>',
  activity:
    '<path d="M3 12.2h4.2l2.4-6.2 4.3 12.1 2.5-5.9H21"/>',
  check:
    '<path d="m5 12.4 4.4 4.4L19.2 6.9"/>',
  minus:
    '<path d="M6 12h12"/>',
  x:
    '<path d="M6 6l12 12M18 6 6 18"/>',
  "alert-triangle":
    '<path d="M10.3 4.2 2.7 17.5A1.7 1.7 0 0 0 4.2 20h15.6a1.7 1.7 0 0 0 1.5-2.5L13.7 4.2a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4.5"/><circle cx="12" cy="16.6" r=".9" fill="currentColor" stroke="none"/>',
  "alert-circle":
    '<circle cx="12" cy="12" r="9"/><path d="M12 7.2v5.7"/><circle cx="12" cy="16.5" r=".9" fill="currentColor" stroke="none"/>',
  "map-pin":
    '<path d="M12 21s6.3-5.2 6.3-11A6.3 6.3 0 0 0 5.7 10c0 5.8 6.3 11 6.3 11Z"/><circle cx="12" cy="10" r="2.1"/>',
  calendar:
    '<rect x="3.5" y="5.2" width="17" height="15" rx="2.2"/><path d="M7.5 3v4.4M16.5 3v4.4M3.5 9.8h17"/>',
  clock:
    '<circle cx="12" cy="12" r="9"/><path d="M12 7v5.6l3.4 2"/>',
  list:
    '<path d="M8.5 6.5h12M8.5 12h12M8.5 17.5h12"/><circle cx="4.2" cy="6.5" r=".9" fill="currentColor" stroke="none"/><circle cx="4.2" cy="12" r=".9" fill="currentColor" stroke="none"/><circle cx="4.2" cy="17.5" r=".9" fill="currentColor" stroke="none"/>',
  folder:
    '<path d="M3 6.2A1.7 1.7 0 0 1 4.7 4.5h4.5l2 2.2h8.1A1.7 1.7 0 0 1 21 8.4v9.3a1.7 1.7 0 0 1-1.7 1.7H4.7A1.7 1.7 0 0 1 3 17.7z"/>',
  route:
    '<circle cx="5.5" cy="18.5" r="2"/><circle cx="18.5" cy="5.5" r="2"/><path d="M7.5 18.5h4.8a3 3 0 0 0 0-6h-.6a3 3 0 0 1 0-6h4.8"/>',
  gauge:
    '<path d="M4.1 15.6a8.5 8.5 0 1 1 15.8 0"/><path d="m12 14.2 3.4-4.1"/><circle cx="12" cy="15" r="1.4" fill="currentColor" stroke="none"/>',
  "clock-alert":
    '<circle cx="12" cy="12" r="9"/><path d="M12 7.3v5.2l3 1.9"/>',
  sun:
    '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2.2M12 19.3v2.2M4.6 4.6l1.6 1.6M17.8 17.8l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.6 19.4l1.6-1.6M17.8 6.2l1.6-1.6"/>',
  moon:
    '<path d="M20.3 14.2A8.6 8.6 0 0 1 9.8 3.7a8.7 8.7 0 1 0 10.5 10.5Z"/>',
};

export function icon(name, size = 18, extraClass = "") {
  const body = ICONS[name];
  if (!body) {
    throw new Error(`Unknown icon: ${name}`);
  }
  return `<svg class="icon ${extraClass}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
}

export function brandMark({
  from = "#7db5ff",
  mid = "#4d8cf2",
  to = "#2f63c8",
} = {}) {
  return [
    '<svg width="30" height="30" viewBox="0 0 32 32" aria-hidden="true">',
    "<defs>",
    '<linearGradient id="brand-bg" x1="0" y1="0" x2="1" y2="1">',
    `<stop offset="0" stop-color="${from}"/>`,
    `<stop offset="0.52" stop-color="${mid}"/>`,
    `<stop offset="1" stop-color="${to}"/>`,
    "</linearGradient>",
    "</defs>",
    '<rect width="32" height="32" rx="8" fill="url(#brand-bg)"/>',
    '<rect x="6.8" y="6.8" width="7.2" height="7.2" rx="1.6" fill="#ffffff" fill-opacity=".96"/>',
    '<rect x="16.2" y="6.8" width="9" height="7.2" rx="1.6" fill="#ffffff" fill-opacity=".34"/>',
    '<rect x="6.8" y="16.2" width="7.2" height="9" rx="1.6" fill="#ffffff" fill-opacity=".34"/>',
    '<path d="M17.7 16.2 25 20.6l-7.3 4.6z" fill="#ffffff" fill-opacity=".96"/>',
    '<circle cx="20.7" cy="10.4" r="1.25" fill="#ffffff" fill-opacity=".92"/>',
    "</svg>",
  ].join("");
}
