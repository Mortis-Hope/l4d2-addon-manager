/* L4D2 模组管理器 — front-end */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const KIND_ICON = {
  campaign: "🗺️", character: "🧍", weapon: "⚔️", material: "🎨",
  sound: "🔊", effect: "✨", hud: "🖥️", plugin: "🧩", other: "📦",
};

const S = {
  addons: [],
  byId: new Map(),
  kindOrder: [],
  kindLabels: {},
  weaponSlots: [],
  weaponSlot: null,
  conflicts: [],
  dupes: [],
  counts: {},
  q: "",
  filter: "all",
  kind: null,
  sort: "name",
  view: "grid",
  selected: new Set(),
  drawerId: null,
  detail: null,
  importItems: [],
  root: "",
  gameRunning: false,
  scannedAt: 0,
  scanMs: 0,
  loading: true,
};

/* ------------------------------------------------------------------ */
/* utilities                                                           */
/* ------------------------------------------------------------------ */
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
));

function fmtSize(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0, n = bytes;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return `${n >= 100 || i < 2 ? n.toFixed(0) : n.toFixed(1)} ${units[i]}`;
}

function fmtDate(seconds) {
  if (!seconds) return "—";
  const d = new Date(seconds * 1000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function thumbUrl(id) {
  return `/api/thumb?id=${encodeURIComponent(id)}`;
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let data = {};
  try { data = await res.json(); } catch (_) { /* ignore */ }
  if (!res.ok) throw new Error(data.error || `请求失败 (${res.status})`);
  return data;
}

let toastTimer = 0;
function toast(message, kind = "ok") {
  const box = $("#toasts");
  const el = document.createElement("div");
  el.className = `toast ${kind === "err" ? "err" : "ok"}`;
  el.textContent = message;
  box.appendChild(el);
  setTimeout(() => {
    el.style.transition = "opacity .25s, transform .25s";
    el.style.opacity = "0";
    el.style.transform = "translateY(6px)";
    setTimeout(() => el.remove(), 260);
  }, 2600);
  toastTimer = Date.now();
}

/* ------------------------------------------------------------------ */
/* state                                                               */
/* ------------------------------------------------------------------ */
function hydrate(data) {
  S.addons = data.addons || [];
  S.byId = new Map(S.addons.map((a) => [a.id, a]));
  S.kindOrder = data.kinds || [];
  S.kindLabels = Object.fromEntries(S.kindOrder.map((k) => [k.key, k.label]));
  S.weaponSlots = data.weapon_slots || [];
  S.conflicts = data.conflicts || [];
  S.dupes = data.dupes || [];
  S.root = data.root || "";
  S.gameRunning = !!data.game_running;
  S.scannedAt = data.scanned_at || 0;
  S.scanMs = data.scan_ms || 0;
  S.selected = new Set([...S.selected].filter((id) => S.byId.has(id)));
  recount();
}

function recount() {
  const c = { all: 0, enabled: 0, disabled: 0, workshop: 0, local: 0, errors: 0, size: 0 };
  const kinds = {};
  const enabledSize = { value: 0 };
  for (const a of S.addons) {
    c.all += 1;
    c.size += a.size || 0;
    if (a.enabled) { c.enabled += 1; enabledSize.value += a.size || 0; } else c.disabled += 1;
    if (a.workshop_id) c.workshop += 1; else c.local += 1;
    if (a.error) c.errors += 1;
    kinds[a.kind] = (kinds[a.kind] || 0) + 1;
  }
  c.kinds = kinds;
  c.conflicts = new Set(S.conflicts.flatMap((p) => [p.a, p.b])).size;
  c.dupes = new Set(S.dupes.flat()).size;
  c.enabledSize = enabledSize.value;
  S.counts = c;
}

async function loadState(fresh = false) {
  S.loading = true;
  try {
    const data = await api(`/api/state${fresh ? "?fresh=1" : ""}`);
    hydrate(data);
    render();
  } catch (err) {
    toast(err.message, "err");
  } finally {
    S.loading = false;
  }
}

/* ------------------------------------------------------------------ */
/* filtering / sorting                                                 */
/* ------------------------------------------------------------------ */
function matchesQuery(a, q) {
  if (!q) return true;
  const hay = `${a.name} ${a.file} ${a.author || ""} ${a.workshop_id || ""}`.toLowerCase();
  return q.split(/\s+/).filter(Boolean).every((w) => hay.includes(w));
}

function visibleAddons() {
  const q = S.q.trim().toLowerCase();
  let list = S.addons;
  switch (S.filter) {
    case "enabled": list = list.filter((a) => a.enabled); break;
    case "disabled": list = list.filter((a) => !a.enabled); break;
    case "workshop": list = list.filter((a) => a.workshop_id); break;
    case "local": list = list.filter((a) => !a.workshop_id); break;
    case "conflicts": list = list.filter((a) => a.conflict > 0); break;
    case "dupes": list = list.filter((a) => a.dupe !== null && a.dupe !== undefined); break;
    case "errors": list = list.filter((a) => a.error); break;
    default: break;
  }
  if (S.kind) list = list.filter((a) => a.kind === S.kind);
  if (S.weaponSlot) {
    list = list.filter((a) => ((a.weapon && a.weapon.slot) || "other") === S.weaponSlot);
  }
  if (q) list = list.filter((a) => matchesQuery(a, q));

  const cmp = {
    name: (x, y) => x.name.localeCompare(y.name, "zh-CN", { numeric: true }),
    size: (x, y) => y.size - x.size,
    date: (x, y) => y.mtime - x.mtime,
    conflict: (x, y) => (y.conflict || 0) - (x.conflict || 0) || x.name.localeCompare(y.name, "zh-CN"),
    kind: (x, y) => (S.kindLabels[x.kind] || "").localeCompare(S.kindLabels[y.kind] || "", "zh-CN") || x.name.localeCompare(y.name, "zh-CN"),
  }[S.sort] || ((x, y) => x.name.localeCompare(y.name, "zh-CN"));
  return list.sort(cmp);
}

/* ------------------------------------------------------------------ */
/* rendering                                                           */
/* ------------------------------------------------------------------ */
function render() {
  renderKindNav();
  renderNav();
  renderSubbar();
  renderSummary();
  renderGrid();
  renderBatch();
  $("#gameNotice").hidden = !S.gameRunning;
  $("#rootPath").textContent = S.root;
  $("#rootPath").title = S.root;
  $("#totalSize").textContent = fmtSize(S.counts.size);
  $("#enabledSize").textContent = fmtSize(S.counts.enabledSize);
}

function renderNav() {
  $$(".nav-item[data-filter]").forEach((btn) => {
    btn.classList.toggle("active", !S.kind && S.filter === btn.dataset.filter);
  });
  $$("#kindNav .nav-item").forEach((btn) => {
    btn.classList.toggle("active", S.kind === btn.dataset.kind);
  });
  const map = {
    all: S.counts.all, enabled: S.counts.enabled, disabled: S.counts.disabled,
    conflicts: S.counts.conflicts, dupes: S.counts.dupes,
    workshop: S.counts.workshop, local: S.counts.local, errors: S.counts.errors,
  };
  for (const [key, value] of Object.entries(map)) {
    const el = $(`[data-count="${key}"]`);
    if (el) el.textContent = value;
  }
}

function renderKindNav() {
  const host = $("#kindNav");
  if (!host || !S.kindOrder.length) return;
  if (host.dataset.ready !== String(S.kindOrder.length)) {
    host.innerHTML = S.kindOrder.map((k) => `
      <button class="nav-item" data-kind="${k.key}">
        <span class="nav-ico">${KIND_ICON[k.key] || "📦"}</span>
        <span class="nav-label">${esc(k.label)}</span>
        <span class="nav-count" data-kind-count="${k.key}">0</span>
      </button>`).join("");
    host.dataset.ready = String(S.kindOrder.length);
  }
  S.kindOrder.forEach((k) => {
    const el = $(`[data-kind-count="${k.key}"]`);
    if (el) el.textContent = S.counts.kinds?.[k.key] || 0;
  });
}

function renderSubbar() {
  const bar = $("#subbar");
  if (S.kind !== "weapon") {
    bar.hidden = true;
    bar.innerHTML = "";
    return;
  }
  const weapons = S.addons.filter((a) => a.kind === "weapon");
  const counts = {};
  weapons.forEach((a) => {
    const slot = (a.weapon && a.weapon.slot) || "other";
    counts[slot] = (counts[slot] || 0) + 1;
  });
  const chips = [`<button class="subchip ${S.weaponSlot ? "" : "active"}" data-slot="">全部 <b>${weapons.length}</b></button>`];
  S.weaponSlots.forEach((slot) => {
    const n = counts[slot.key] || 0;
    if (!n) return;
    chips.push(`<button class="subchip ${S.weaponSlot === slot.key ? "active" : ""}" data-slot="${slot.key}">${esc(slot.label)} <b>${n}</b></button>`);
  });
  bar.innerHTML = `<span class="subbar-label">武器类型</span>${chips.join("")}`;
  bar.hidden = false;
}

function renderSummary() {
  const total = S.addons.length;
  const shown = visibleAddons().length;
  const parts = [];
  parts.push(`<strong>${shown}</strong> / ${total} 个模组`);
  if (S.weaponSlot) {
    const label = (S.weaponSlots.find((s) => s.key === S.weaponSlot) || {}).label || S.weaponSlot;
    parts.push(`<span class="chip">武器类型：<b>${esc(label)}</b></span>`);
  }
  parts.push(`<span class="sep"></span>`);
  parts.push(`<span class="chip">共 <b>${fmtSize(S.counts.size)}</b></span>`);
  parts.push(`<span class="chip">启用 <b>${S.counts.enabled}</b></span>`);
  if (S.counts.conflicts) parts.push(`<span class="chip">冲突模组 <b>${S.counts.conflicts}</b></span>`);
  if (S.counts.dupes) parts.push(`<span class="chip">疑似重复 <b>${S.counts.dupes}</b></span>`);
  if (S.scanMs) parts.push(`<span class="chip">扫描 <b>${S.scanMs} ms</b></span>`);
  let html = `<div>${parts.join(" ")}</div>`;

  if (S.filter === "conflicts" && S.conflicts.length) {
    const rows = S.conflicts.slice(0, 8).map((p) => `
      <div class="conflict-item" data-jump="${esc(p.a)}">
        <span class="cname">${esc(p.a_name)} <span style="color:var(--dim)">↔</span> ${esc(p.b_name)}</span>
        <span class="cnum">${p.n} 个文件</span>
      </div>`).join("");
    html += `<div class="d-section" style="margin:12px 2px 0;width:100%">
      <div class="d-h">重叠最多的模组对（前 8 组，点击查看）</div>
      <div class="conflict-list">${rows}</div>
    </div>`;
  }
  $("#summary").innerHTML = html;
}

function cardHTML(a) {
  const icon = KIND_ICON[a.kind] || "📦";
  const selected = S.selected.has(a.id);
  const typeLabel = a.weapon ? a.weapon.label : (S.kindLabels[a.kind] || a.kind);
  const img = a.image
    ? `<img class="thumb-media" src="${thumbUrl(a.id)}" loading="lazy" alt="" onerror="this.remove()">`
    : "";
  const pills = [];
  if (a.workshop_id) pills.push(`<span class="pill ws" title="通过 Steam 创意工坊订阅">工坊</span>`);
  if (a.conflict) pills.push(`<span class="pill conflict" title="与其它模组共用了 ${a.conflict} 个文件路径">冲突 ${a.conflict}</span>`);
  if (a.dupe !== null && a.dupe !== undefined) pills.push(`<span class="pill dupe" title="文件结构与另一个模组完全相同">重复</span>`);
  if (!a.enabled) pills.push(`<span class="pill off" title="游戏不会加载此模组">已禁用</span>`);
  const targets = a.weapon && a.weapon.targets ? a.weapon.targets.slice(0, 2).join(" / ") : "";
  return `<article class="card ${a.enabled ? "" : "off"} ${selected ? "selected" : ""}" data-id="${esc(a.id)}">
    <div class="thumb">
      <div class="thumb-ph">${icon}</div>${img}
      <div class="thumb-top">
        <button class="selbox" data-act="select" title="选择"></button>
        <button class="switch ${a.enabled ? "on" : ""}" data-act="toggle" title="${a.enabled ? "点击禁用" : "点击启用"}"></button>
      </div>
      <div class="thumb-bottom">${pills.join("")}<span class="size" style="margin-left:auto">${fmtSize(a.size)}</span></div>
    </div>
    <div class="card-body">
      <h3 class="card-name" title="${esc(a.name)}">${esc(a.name)}</h3>
      <div class="card-sub">
        <span class="kind-chip">${esc(typeLabel)}</span>
        ${targets ? `<span class="target-chip" title="替换的武器">${esc(targets)}</span>` : ""}
        <span class="dot"></span><span>${a.entries} 个文件</span>
      </div>
    </div>
  </article>`;
}

function rowHTML(a) {
  const icon = KIND_ICON[a.kind] || "📦";
  const selected = S.selected.has(a.id);
  const typeLabel = a.weapon
    ? `${a.weapon.label}${a.weapon.targets && a.weapon.targets.length ? " · " + a.weapon.targets.join(" / ") : ""}`
    : (S.kindLabels[a.kind] || a.kind);
  const img = a.image
    ? `<img src="${thumbUrl(a.id)}" loading="lazy" alt="" onerror="this.remove()">`
    : `<div class="thumb-ph">${icon}</div>`;
  const tags = [];
  if (a.workshop_id) tags.push("创意工坊");
  if (a.conflict) tags.push(`冲突 ${a.conflict}`);
  if (a.dupe !== null && a.dupe !== undefined) tags.push("疑似重复");
  if (!a.enabled) tags.push("已禁用");
  return `<div class="row ${a.enabled ? "" : "off"} ${selected ? "selected" : ""}" data-id="${esc(a.id)}">
    <button class="selbox" data-act="select" title="选择"></button>
    <div class="row-thumb">${img}</div>
    <div class="row-main">
      <div class="row-name" title="${esc(a.name)}">${esc(a.name)}</div>
      <div class="row-meta">
        <span>${esc(typeLabel)}</span>
        <span>${esc(a.file)}</span>
        ${tags.map((t) => `<span>${t}</span>`).join("")}
      </div>
    </div>
    <div class="row-side">
      <span class="row-size">${fmtSize(a.size)}</span>
      <button class="switch ${a.enabled ? "on" : ""}" data-act="toggle" title="${a.enabled ? "点击禁用" : "点击启用"}"></button>
    </div>
  </div>`;
}

function renderGrid() {
  const grid = $("#grid");
  const list = visibleAddons();
  grid.classList.toggle("list", S.view === "list");
  grid.innerHTML = list.map(S.view === "list" ? rowHTML : cardHTML).join("");
  $("#empty").hidden = list.length > 0;
}

function renderBatch() {
  const bar = $("#batchbar");
  bar.hidden = S.selected.size === 0;
  $("#selCount").textContent = S.selected.size;
}

/* ------------------------------------------------------------------ */
/* actions                                                             */
/* ------------------------------------------------------------------ */
function setBusy(el, busy) {
  if (!el) return;
  el.disabled = busy;
  el.style.opacity = busy ? "0.5" : "";
}

async function toggleAddons(ids, enabled) {
  const targets = ids.map((id) => S.byId.get(id)).filter(Boolean);
  if (!targets.length) return;
  const before = targets.map((a) => a.enabled);
  targets.forEach((a) => { a.enabled = enabled; });
  recount(); renderNav(); renderSummary(); renderGrid(); renderBatch();
  try {
    const res = await api("/api/toggle", {
      method: "POST", body: JSON.stringify({ ids, enabled }),
    });
    if (typeof res.game_running === "boolean") {
      S.gameRunning = res.game_running;
      $("#gameNotice").hidden = !S.gameRunning;
    }
    toast(res.message || "已更新");
  } catch (err) {
    targets.forEach((a, i) => { a.enabled = before[i]; });
    recount(); renderNav(); renderSummary(); renderGrid();
    toast(err.message, "err");
  }
}

async function deleteAddons(ids) {
  const names = ids.map((id) => S.byId.get(id)?.name || id);
  const sample = names.slice(0, 5).map((n) => `· ${n}`).join("\n");
  const more = names.length > 5 ? `\n…以及另外 ${names.length - 5} 个` : "";
  const hasWorkshop = ids.some((id) => S.byId.get(id)?.workshop_id);
  const workshopNote = hasWorkshop
    ? "\n\n注意：选中的包含创意工坊订阅内容，只删本地文件的话 Steam 可能会重新下载；如需彻底移除请到工坊取消订阅。"
    : "";
  if (!confirm(`确定把 ${ids.length} 个模组移入回收站？\n\n${sample}${more}\n\n（可从 Windows 回收站还原）${workshopNote}`)) return;
  try {
    const res = await api("/api/delete", {
      method: "POST", body: JSON.stringify({ ids }),
    });
    toast(res.message || "已删除");
    S.selected.clear();
    if (S.drawerId && ids.includes(S.drawerId)) closeDrawer();
    await loadState();
  } catch (err) {
    toast(err.message, "err");
  }
}

async function renameAddon(id) {
  const addon = S.byId.get(id);
  if (!addon) return;
  if (addon.workshop_id) {
    if (!confirm("这是创意工坊订阅的模组，重命名后游戏可能无法正确识别，Steam 也可能重新下载。继续？")) return;
  }
  const name = prompt("新的文件名（不含路径，可保留 .vpk 后缀）", addon.file);
  if (name === null) return;
  const trimmed = name.trim();
  if (!trimmed || trimmed === addon.file) return;
  try {
    const res = await api("/api/rename", {
      method: "POST", body: JSON.stringify({ id, name: trimmed }),
    });
    toast(res.message || "已重命名");
    await loadState();
    if ($("#drawer").classList.contains("open")) openDrawer(res.id);
  } catch (err) {
    toast(err.message, "err");
  }
}

async function revealAddon(id) {
  try {
    const res = await api("/api/reveal", { method: "POST", body: JSON.stringify({ id }) });
    toast(res.message || "已在资源管理器中打开");
  } catch (err) { toast(err.message, "err"); }
}

/* ------------------------------------------------------------------ */
/* drawer                                                              */
/* ------------------------------------------------------------------ */
function openDrawer(id) {
  S.drawerId = id;
  S.detail = null;
  const drawer = $("#drawer");
  drawer.classList.add("open");
  drawer.setAttribute("aria-hidden", "false");
  drawer.scrollTop = 0;
  $("#scrim").hidden = false;
  drawer.innerHTML = `<div class="drawer-skel">
    <div class="skel" style="height:180px;border-radius:12px"></div>
    <div class="skel" style="width:70%"></div>
    <div class="skel" style="width:45%"></div>
    <div class="skel"></div><div class="skel" style="width:80%"></div>
  </div>`;
  api(`/api/addon?id=${encodeURIComponent(id)}`)
    .then((detail) => {
      if (S.drawerId !== id) return;
      S.detail = detail;
      renderDrawer(detail);
    })
    .catch((err) => {
      if (S.drawerId !== id) return;
      drawer.innerHTML = `<div class="drawer-skel"><p style="color:var(--red)">${esc(err.message)}</p></div>`;
    });
}

function closeDrawer() {
  S.drawerId = null;
  S.detail = null;
  const drawer = $("#drawer");
  drawer.classList.remove("open");
  drawer.setAttribute("aria-hidden", "true");
  $("#scrim").hidden = true;
}

function renderDrawer(d) {
  const drawer = $("#drawer");
  const icon = KIND_ICON[d.kind] || "📦";
  const hero = d.image
    ? `<img src="${thumbUrl(d.id)}" alt="" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'thumb-ph',textContent:'${icon}'}))">`
    : `<div class="thumb-ph">${icon}</div>`;
  const chips = [
    `<span class="d-chip ${d.enabled ? "on" : "off"}">${d.enabled ? "已启用" : "已禁用"}</span>`,
    `<span class="d-chip">${esc(d.weapon ? d.weapon.label : (S.kindLabels[d.kind] || d.kind))}</span>`,
    d.workshop_id ? `<span class="d-chip ws">创意工坊</span>` : `<span class="d-chip">本地文件</span>`,
    d.format === "zip" ? `<span class="d-chip">ZIP 包</span>` : "",
    !d.in_list ? `<span class="d-chip off" title="游戏尚未记录该文件，首次开关时会写入 addonlist.txt">未登记</span>` : "",
    (d.dupe !== null && d.dupe !== undefined) ? `<span class="d-chip off">疑似重复</span>` : "",
  ].filter(Boolean).join("");

  const metaCells = (() => {
    const cells = [
      ["体积", fmtSize(d.size)],
      ["包含文件", `${d.entries} 个`],
      ["修改日期", fmtDate(d.mtime)],
      ["作者", d.author || "—"],
      ["版本", d.version || "—"],
      ["状态记录", d.in_list ? "addonlist.txt" : "等待游戏扫描"],
    ];
    if (d.weapon) {
      cells.splice(2, 0,
        ["武器类型", d.weapon.label],
        ["替换目标", (d.weapon.targets || []).join(" / ") || "—"]);
    }
    return cells.map(([k, v]) => `<div class="d-cell"><span>${k}</span><strong>${esc(v)}</strong></div>`).join("");
  })();

  const workshopCell = d.workshop_url
    ? `<div class="d-cell" style="grid-column:1/-1"><span>创意工坊页面</span><strong><a href="${d.workshop_url}" target="_blank" rel="noreferrer">ID ${esc(d.workshop_id)} ↗</a></strong></div>`
    : "";

  const groups = (d.groups || []).slice(0, 9);
  const maxCount = Math.max(1, ...groups.map((g) => g.count));
  const bars = groups.map((g) => `
    <div class="bar-row">
      <span title="${esc(g.name)}" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(g.name)}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${Math.max(3, (g.count / maxCount) * 100)}%"></div></div>
      <b>${g.count}</b>
    </div>`).join("");

  const conflicts = (d.conflict_list || []).slice(0, 12).map((c) => `
    <div class="conflict-item" data-jump="${esc(c.id)}">
      <span class="cname">${esc(c.name)}</span>
      <span class="cnum">${c.n} 个文件</span>
    </div>`).join("");

  const files = (d.sample_paths || []).map((p) => `<div title="${esc(p)}">${esc(p)}</div>`).join("");

  const desc = d.desc ? `<div class="d-section"><div class="d-h">简介</div><div class="d-desc">${esc(d.desc)}</div></div>` : "";

  drawer.innerHTML = `
    <div class="d-hero">${hero}<button class="d-close" data-act="close">✕</button></div>
    <div class="d-body">
      <h2 class="d-title">${esc(d.name)}</h2>
      <div class="d-file">${esc(d.id)}</div>
      <div class="d-chips">${chips}</div>
      <div class="d-actions">
        <button class="primary" data-act="toggle">${d.enabled ? "禁用此模组" : "启用此模组"}</button>
        <button data-act="reveal">打开位置</button>
        <button data-act="rename">重命名</button>
        <button class="danger" data-act="delete">删除</button>
      </div>
      ${desc}
      <div class="d-section">
        <div class="d-h">基本信息</div>
        <div class="d-grid">${metaCells}${workshopCell}</div>
      </div>
      <div class="d-section">
        <div class="d-h">内容构成（按目录）</div>
        <div class="bars">${bars || '<div class="d-desc">无文件记录</div>'}</div>
      </div>
      <div class="d-section">
        <div class="d-h">文件重叠 ${d.conflict_list && d.conflict_list.length ? `（${d.conflict_list.length} 个模组）` : ""}</div>
        ${conflicts ? `<div class="conflict-list">${conflicts}</div>
          <div class="samples" style="margin-top:8px">${esc((d.conflict_list[0]?.samples || []).slice(0, 3).join("  ·  "))}</div>`
        : '<div class="d-desc">没有与其他模组共用文件。</div>'}
      </div>
      <div class="d-section">
        <details>
          <summary>查看包含的文件（前 ${Math.min(300, d.entries)} 个）</summary>
          <div class="files">${files}</div>
        </details>
      </div>
    </div>`;
}

/* ------------------------------------------------------------------ */
/* import                                                              */
/* ------------------------------------------------------------------ */
const CONTAINER_LABEL = {
  vpk: "VPK",
  zip: "ZIP",
  "zip-folder": "ZIP · 文件夹模组",
  "zip-plugin": "ZIP · 插件",
  "7z": "7Z",
  "7z-folder": "7Z · 文件夹模组",
  "7z-plugin": "7Z · 插件",
  folder: "文件夹",
  archive: "压缩包",
  unknown: "未知",
};

function relTarget(info) {
  const target = (info.targets || [])[0] || "";
  if (S.root && target.toLowerCase().startsWith(S.root.toLowerCase())) {
    return target.slice(S.root.length).replace(/^[\\/]+/, "");
  }
  return target;
}

function kindLabelOf(info) {
  if (info.kind === "folder") return "文件夹模组";
  if (info.weapon) return `${info.weapon.label}${info.weapon.targets.length ? " · " + info.weapon.targets[0] : ""}`;
  return S.kindLabels[info.kind] || info.kind || "—";
}

function defaultName(info) {
  const target = (info.targets || [])[0] || "";
  return target ? target.split(/[\\/]/).pop() : info.name;
}

function importItemHTML(item, index) {
  const info = item.info;
  const ok = !!info.ok;
  const cls = ok ? "import-item" : "import-item bad";
  const tags = [`<span class="ii-tag ${esc(info.container)}">${esc(CONTAINER_LABEL[info.container] || info.container)}</span>`];
  if (ok && info.kind) tags.push(`<span class="ii-tag">${esc(kindLabelOf(info))}</span>`);

  const size = info.size ? fmtSize(info.size) : "";
  const metaBits = [];
  if (info.title && info.title !== info.name) metaBits.push(esc(info.title));
  if (info.author) metaBits.push("作者 " + esc(info.author));
  if (info.entries) metaBits.push(`${info.entries} 个文件`);
  const meta = metaBits.join(" · ");

  const dirs = (info.dirs || []).slice(0, 5)
    .map((d) => `<span>${esc(d.name)} ${d.count}</span>`).join("");

  let target = "";
  if (ok && info.targets.length === 1) {
    target = `<div class="ii-target"><span>保存为</span>
      <input data-name-idx="${index}" value="${esc(item.name)}" spellcheck="false">
      <span class="ii-dir">→ addons\\</span>
    </div>`;
  } else if (ok) {
    const names = info.targets.map((t) => t.split(/[\\/]/).pop());
    const chips = names.slice(0, 8).map((n) => `<span class="ii-file">${esc(n)}</span>`).join("");
    const rest = names.length > 8 ? `<span class="ii-more">…等 ${names.length} 个</span>` : "";
    target = `<div class="ii-target"><span>将解出</span><div class="ii-files">${chips}${rest}</div></div>`;
  }

  const warnings = (info.warnings || []).map((w) => `<div class="ii-warn">⚠ ${esc(w)}</div>`).join("");
  const conflicts = (info.conflicts || []).length
    ? `<div class="ii-conflict">与 ${esc(info.conflicts.slice(0, 3).map((c) => `「${c.name}」`).join(""))} 分别重叠 ${info.conflicts.slice(0, 3).map((c) => c.n).join(" / ")} 个文件</div>`
    : "";
  const error = ok ? "" : `<div class="ii-error">✕ ${esc(info.error || "无法识别")}</div>`;
  const dirRow = dirs ? `<div class="ii-dirs">${dirs}</div>` : "";

  return `<div class="${cls}" data-idx="${index}">
    <div class="ii-head">
      <input type="checkbox" class="ii-chk" data-chk-idx="${index}" ${item.include ? "checked" : ""} ${ok ? "" : "disabled"}>
      <span class="ii-name">${esc(info.name)}</span>
      ${tags.join("")}
      <span class="ii-size">${size}</span>
      <button class="ii-remove" data-import="remove" data-idx="${index}" title="移除">✕</button>
    </div>
    ${meta ? `<div class="ii-meta">${meta}</div>` : ""}
    ${target}${dirRow}${warnings}${conflicts}${error}
  </div>`;
}

function renderImport() {
  const list = $("#importList");
  list.innerHTML = S.importItems.map(importItemHTML).join("");
  const chosen = S.importItems.filter((i) => i.include && i.info.ok);
  const files = chosen.reduce((sum, i) => sum + Math.max(1, (i.info.targets || []).length), 0);
  $("#importSummary").textContent = chosen.length ? `将导入 ${chosen.length} 项 / ${files} 个文件` : "";
  $("#importRun").disabled = chosen.length === 0;
}

function openImport() {
  $("#importMask").hidden = false;
  $("#importGameWarn").hidden = !S.gameRunning;
  renderImport();
}

function closeImport() {
  $("#importMask").hidden = true;
}

async function pickImportFiles() {
  const btn = $("#importPickBtn");
  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = "请在弹出的窗口中选择…";
  try {
    const res = await api("/api/import/pick", { method: "POST", body: "{}" });
    if (res.paths && res.paths.length) await inspectImport(res.paths);
    else toast("没有选择文件");
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = label;
  }
}

async function pickImportFolder() {
  const btn = $("#importPickFolderBtn");
  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = "请选择文件夹…";
  try {
    const res = await api("/api/import/pick-folder", { method: "POST", body: "{}" });
    if (res.path) await inspectImport([res.path]);
    else toast("没有选择文件夹");
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = label;
  }
}

async function inspectImport(paths) {
  const unique = [...new Set(paths.map((p) => p.trim()).filter(Boolean))];
  if (!unique.length) return;
  try {
    const res = await api("/api/import/inspect", {
      method: "POST", body: JSON.stringify({ paths: unique }),
    });
    for (const info of res.items || []) {
      const item = { info, include: !!info.ok, name: defaultName(info) };
      const at = S.importItems.findIndex((x) => x.info.path === info.path);
      if (at >= 0) S.importItems[at] = item;
      else S.importItems.push(item);
    }
    const added = (res.items || []).length;
    if (added > 1) toast(`已识别 ${added} 个模组，确认后导入`);
    renderImport();
  } catch (err) {
    toast(err.message, "err");
  }
}

async function runImport() {
  const chosen = S.importItems.filter((i) => i.include && i.info.ok);
  if (!chosen.length) return;
  const btn = $("#importRun");
  btn.disabled = true;
  btn.textContent = "导入中…";
  try {
    const res = await api("/api/import/run", {
      method: "POST",
      body: JSON.stringify({
        items: chosen.map((i) => ({ path: i.info.path, name: i.name })),
        move: $("#importMove").checked,
        enable: $("#importEnable").checked,
      }),
    });
    const failed = (res.results || []).filter((r) => !r.ok);
    if (res.imported) {
      toast(res.message || "导入完成");
      await loadState();
      S.importItems = S.importItems.filter((i) => !chosen.includes(i));
      renderImport();
      if (!S.importItems.length) closeImport();
    }
    if (failed.length) {
      toast(failed[0].error || `${failed.length} 个文件导入失败`, "err");
    }
  } catch (err) {
    toast(err.message, "err");
  } finally {
    btn.textContent = "开始导入";
    renderImport();
  }
}

/* ------------------------------------------------------------------ */
/* events                                                              */
/* ------------------------------------------------------------------ */
function bindEvents() {
  // sidebar filters
  $("#nav").addEventListener("click", (e) => {
    const item = e.target.closest(".nav-item");
    if (!item) return;
    if (item.dataset.kind) {
      S.kind = S.kind === item.dataset.kind ? null : item.dataset.kind;
      S.filter = "all";
      S.weaponSlot = null;
    } else if (item.dataset.filter) {
      S.filter = S.filter === item.dataset.filter && !S.kind ? "all" : item.dataset.filter;
      S.kind = null;
      S.weaponSlot = null;
    }
    render();
    if (window.innerWidth <= 900) $("#sidebar").classList.remove("open");
  });

  // weapon sub-type chips
  $("#subbar").addEventListener("click", (e) => {
    const chip = e.target.closest("[data-slot]");
    if (!chip) return;
    S.weaponSlot = chip.dataset.slot || null;
    render();
  });

  // search
  let searchTimer = 0;
  $("#search").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    const value = e.target.value;
    searchTimer = setTimeout(() => { S.q = value; renderSummary(); renderGrid(); }, 90);
  });

  // sort / view
  $("#sort").addEventListener("change", (e) => { S.sort = e.target.value; renderGrid(); });
  $("#viewToggle").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-view]");
    if (!btn) return;
    S.view = btn.dataset.view;
    $$("#viewToggle button").forEach((b) => b.classList.toggle("active", b === btn));
    renderGrid();
  });

  // refresh
  $("#refreshBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.style.transition = "transform .6s";
    btn.style.transform = "rotate(360deg)";
    setTimeout(() => { btn.style.transition = ""; btn.style.transform = ""; }, 620);
    await loadState(true);
    toast(`已重新扫描 ${S.addons.length} 个模组`);
  });

  $("#openRoot").addEventListener("click", async () => {
    try { await api("/api/open-root", { method: "POST", body: "{}" }); }
    catch (err) { toast(err.message, "err"); }
  });

  // grid interactions
  const onListClick = (e) => {
    const item = e.target.closest("[data-id]");
    if (!item) return;
    const id = item.dataset.id;
    const act = e.target.closest("[data-act]")?.dataset.act;
    if (act === "toggle") { e.stopPropagation(); toggleAddons([id], !S.byId.get(id)?.enabled); return; }
    if (act === "select" || e.ctrlKey || e.metaKey) {
      e.stopPropagation();
      toggleSelect(id, e.shiftKey);
      return;
    }
    openDrawer(id);
  };
  $("#grid").addEventListener("click", onListClick);
  $("#grid").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      const item = e.target.closest("[data-id]");
      if (item) openDrawer(item.dataset.id);
    }
  });

  // summary conflict jump
  $("#summary").addEventListener("click", (e) => {
    const hit = e.target.closest("[data-jump]");
    if (hit) openDrawer(hit.dataset.jump);
  });

  // batch bar
  $("#batchbar").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-batch]");
    if (!btn) return;
    const action = btn.dataset.batch;
    if (action === "clear") { S.selected.clear(); renderGrid(); renderBatch(); return; }
    if (action === "select-all") {
      visibleAddons().forEach((a) => S.selected.add(a.id));
      renderGrid(); renderBatch(); return;
    }
    if (action === "invert") {
      const vis = visibleAddons();
      vis.forEach((a) => { S.selected.has(a.id) ? S.selected.delete(a.id) : S.selected.add(a.id); });
      renderGrid(); renderBatch(); return;
    }
    const ids = [...S.selected];
    if (!ids.length) return;
    if (action === "enable") await toggleAddons(ids, true);
    if (action === "disable") await toggleAddons(ids, false);
    if (action === "delete") await deleteAddons(ids);
  });

  // drawer
  $("#drawer").addEventListener("click", async (e) => {
    const jump = e.target.closest("[data-jump]");
    if (jump) { openDrawer(jump.dataset.jump); return; }
    const act = e.target.closest("[data-act]")?.dataset.act;
    if (!act || !S.drawerId) return;
    const id = S.drawerId;
    if (act === "close") closeDrawer();
    if (act === "toggle") {
      const addon = S.byId.get(id);
      await toggleAddons([id], !addon.enabled);
      if (S.drawerId === id) api(`/api/addon?id=${encodeURIComponent(id)}`).then((d) => {
        if (S.drawerId === id) { S.detail = d; renderDrawer(d); }
      });
    }
    if (act === "reveal") revealAddon(id);
    if (act === "rename") renameAddon(id);
    if (act === "delete") deleteAddons([id]);
  });
  $("#scrim").addEventListener("click", closeDrawer);

  // apply pending changes by restarting the game
  $("#restartGameBtn").addEventListener("click", async () => {
    if (!confirm("将关闭正在运行的 L4D2，并通过 Steam 重新启动，让新的模组开关生效。\n\n确定继续？")) return;
    const btn = $("#restartGameBtn");
    btn.disabled = true;
    btn.textContent = "正在重启…";
    try {
      const res = await api("/api/game/restart", { method: "POST", body: "{}" });
      toast(res.message || "已重启游戏");
      setTimeout(() => loadState(), 10000);
    } catch (err) {
      toast(err.message, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = "重启游戏以应用";
    }
  });

  // import modal
  $("#importBtn").addEventListener("click", openImport);
  $("#importRun").addEventListener("click", runImport);
  $("#importMask").addEventListener("click", (e) => {
    if (e.target === $("#importMask")) { closeImport(); return; }
    const action = e.target.closest("[data-import]")?.dataset.import;
    if (!action) return;
    if (action === "close") closeImport();
    else if (action === "pick") pickImportFiles();
    else if (action === "pick-folder") pickImportFolder();
    else if (action === "toggle-paste") $("#pasteBox").hidden = !$("#pasteBox").hidden;
    else if (action === "inspect-paste") {
      const paths = $("#importPaths").value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
      if (paths.length) inspectImport(paths);
      else toast("请先粘贴至少一个路径", "err");
    } else if (action === "remove") {
      const idx = Number(e.target.closest("[data-idx]")?.dataset.idx);
      if (!Number.isNaN(idx)) { S.importItems.splice(idx, 1); renderImport(); }
    }
  });
  $("#importList").addEventListener("input", (e) => {
    const input = e.target.closest("[data-name-idx]");
    if (input) S.importItems[Number(input.dataset.nameIdx)].name = input.value;
  });
  $("#importList").addEventListener("change", (e) => {
    const chk = e.target.closest("[data-chk-idx]");
    if (!chk) return;
    S.importItems[Number(chk.dataset.chkIdx)].include = chk.checked;
    renderImport();
  });

  // sidebar mobile
  $("#menuBtn").addEventListener("click", () => $("#sidebar").classList.toggle("open"));
  $("#sidebarClose").addEventListener("click", () => $("#sidebar").classList.remove("open"));

  // keyboard
  document.addEventListener("keydown", (e) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "");
    if (e.key === "Escape") {
      if (!$("#importMask").hidden) { closeImport(); return; }
      if (S.drawerId) closeDrawer();
      else if (typing) document.activeElement.blur();
      else if (S.selected.size) { S.selected.clear(); renderGrid(); renderBatch(); }
    }
    if (e.key === "/" && !typing && !S.drawerId) {
      e.preventDefault();
      $("#search").focus();
      $("#search").select();
    }
    if (e.key === "a" && (e.ctrlKey || e.metaKey) && !typing) {
      e.preventDefault();
      visibleAddons().forEach((a) => S.selected.add(a.id));
      renderGrid(); renderBatch();
    }
  });

  // clear filters
  $("#clearFilters").addEventListener("click", () => {
    S.q = ""; S.kind = null; S.filter = "all"; $("#search").value = "";
    render();
  });
}

function toggleSelect(id, range = false) {
  if (S.selected.has(id)) {
    S.selected.delete(id);
  } else {
    S.selected.add(id);
  }
  renderGrid();
  renderBatch();
}

/* ------------------------------------------------------------------ */
/* boot                                                                */
/* ------------------------------------------------------------------ */
(async function boot() {
  bindEvents();

  // deep links: ?view=list&filter=conflicts&kind=weapon&q=...&open=<id>
  const params = new URLSearchParams(location.search);
  const view = params.get("view");
  if (view === "list" || view === "grid") {
    S.view = view;
    $$("#viewToggle button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  }
  if (params.get("filter")) S.filter = params.get("filter");
  if (params.get("kind")) S.kind = params.get("kind");
  if (params.get("weapon")) S.weaponSlot = params.get("weapon");
  if (params.get("q")) {
    S.q = params.get("q");
    $("#search").value = S.q;
  }

  await loadState();
  if (!S.addons.length) {
    toast("没有找到任何 .vpk 模组，请检查 addons 路径", "err");
  }
  const deep = params.get("open");
  if (deep && S.byId.has(deep)) openDrawer(deep);

  const importPaths = params.get("import_paths");
  if (importPaths) {
    openImport();
    await inspectImport(importPaths.split("|"));
  } else if (params.get("import")) {
    openImport();
  }
})();
