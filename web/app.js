// RAID Lab frontend: plain JS, no build step.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const state = { raid: "RAID 5", scanned: false };
const COLORS = { usable: "#c72454", parity: "#8b1739", mirror: "#e9c7cf" };

async function api(url, opts) {
  const r = await fetch(url, opts);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail || "Something went wrong.");
  return body;
}
const post = (url, data) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
const tile = (k, v, hot) => `<div class="tile${hot ? " hot" : ""}"><div class="k">${k}</div><div class="v">${v}</div></div>`;
function msg(el, text, err) { el.hidden = !text; el.textContent = text || ""; el.classList.toggle("err", !!err); }
function table(el, cols, rows) {
  el.innerHTML = `<thead><tr>${cols.map((c) => `<th>${esc(c[1])}</th>`).join("")}</tr></thead>` +
    `<tbody>${rows.map((r) => `<tr>${cols.map((c) => `<td>${esc(r[c[0]] ?? "-")}</td>`).join("")}</tr>`).join("")}</tbody>`;
}

// ---------- 1. scan ----------
async function scan(path) {
  const btn = document.querySelector("#scanForm .primary");
  btn.disabled = true; msg($("scanMsg"), "Scanning...");
  try {
    const d = await post("/api/scan", { path });
    msg($("scanMsg"));
    state.scanned = true;
    $("scanOut").hidden = false;
    $("scanTiles").innerHTML = tile("Files", d.files, true) + tile("Images", d.images) + tile("Videos", d.videos) +
      tile("Total size", `${d.total_mb} <small>MB</small>`);
    $("typeChips").innerHTML = d.types.map((t) => `<span class="chip">${esc(t.ext)} · ${t.count}</span>`).join("");
    table($("fileTable"), [["name", "File"], ["ext", "Type"], ["size_kb", "Size (KB)"], ["resolution", "Resolution"]], d.rows);
    msg($("runMsg"));
  } catch (e) { $("scanOut").hidden = true; state.scanned = false; msg($("scanMsg"), e.message, true); }
  btn.disabled = false;
}
$("scanForm").addEventListener("submit", (e) => { e.preventDefault(); scan($("path").value); });
$("demoBtn").addEventListener("click", async () => {
  try {
    const d = await api("/api/demo");
    if (!d.exists) return msg($("scanMsg"), "The sample_media folder was not found next to the app.", true);
    $("path").value = d.path; scan(d.path);
  } catch (e) { msg($("scanMsg"), e.message, true); }
});

// ---------- 2. configure ----------
async function refreshCalc() {
  const disks = +$("disks").value;
  $("disksVal").textContent = disks;
  try {
    const d = await api(`/api/calc?disks=${disks}&raid=${encodeURIComponent(state.raid)}`);
    msg($("calcMsg"));
    $("calcTiles").innerHTML = tile("Usable", `${d.usable_pct}<small>%</small>`, true) + tile("Redundancy", `${d.redundancy_pct}<small>%</small>`) +
      tile("Survives", `${d.fault_tolerance} <small>disk failure${d.fault_tolerance === 1 ? "" : "s"}</small>`) + tile("Write penalty", `${d.write_penalty}<small>×</small>`);
  } catch (e) { $("calcTiles").innerHTML = ""; msg($("calcMsg"), e.message, true); }
}
$("disks").addEventListener("input", refreshCalc);
$("levels").addEventListener("click", (e) => {
  const b = e.target.closest(".level"); if (!b) return;
  document.querySelectorAll(".level").forEach((x) => x.classList.toggle("active", x === b));
  state.raid = b.dataset.raid; refreshCalc();
});

function needScan() {
  if (state.scanned) return false;
  msg($("runMsg"), "Scan a folder first (step 1). Tip: click \"Use demo files\".", true);
  $("load").scrollIntoView(); return true;
}
async function withBusy(btn, label, fn) {
  const old = btn.textContent; btn.disabled = true; btn.textContent = label;
  try { await fn(); } catch (e) { msg($("runMsg"), e.message, true); }
  btn.disabled = false; btn.textContent = old;
}

$("runBtn").addEventListener("click", () => {
  if (needScan()) return;
  withBusy($("runBtn"), "Simulating...", async () => {
    msg($("runMsg"));
    const d = await post("/api/simulate", { disks: +$("disks").value, raid: state.raid });
    renderResults(d);
  });
});
$("cmpBtn").addEventListener("click", () => {
  if (needScan()) return;
  withBusy($("cmpBtn"), "Comparing...", async () => {
    msg($("runMsg"));
    const disks = +$("disks").value;
    const rows = await post("/api/compare", { disks, raid: state.raid });
    $("cmpDisks").textContent = disks; $("cmpOut").hidden = false;
    const ok = rows.filter((r) => !r.error);
    const best = (k, dir) => ok.length ? ok.reduce((a, b) => (dir * (b[k] - a[k]) > 0 ? b : a))[k] : null;
    const bUse = best("usable_pct", 1), bR = best("read_ms", -1), bW = best("write_ms", -1), bFT = best("fault_tolerance", 1);
    const cell = (v, b, unit = "") => `<td class="${v === b ? "best" : ""}">${v}${unit}</td>`;
    $("cmpTable").innerHTML = `<thead><tr><th>Level</th><th>Usable</th><th>Survives</th><th>Write penalty</th><th>Read</th><th>Write</th><th>Array IOPS</th></tr></thead><tbody>` +
      rows.map((r) => r.error ? `<tr><td>${esc(r.raid_level)}</td><td colspan="6">${esc(r.error)}</td></tr>` :
        `<tr><td><b>${esc(r.raid_level)}</b></td>${cell(r.usable_pct, bUse, "%")}${cell(r.fault_tolerance, bFT, " disk(s)")}<td>${r.write_penalty}×</td>${cell(r.read_ms, bR, " ms")}${cell(r.write_ms, bW, " ms")}<td>${r.array_iops}</td></tr>`).join("") + "</tbody>";
  });
});

// ---------- 3. results ----------
function renderResults(d) {
  $("results").hidden = false;
  $("resTitle").textContent = `${d.raid_level} · ${d.disks} disks`;
  $("resSub").textContent = `${d.files} files · ${d.total_mb} MB simulated and written to the reports folder.`;
  $("resTiles").innerHTML = tile("Usable", `${d.usable_pct}<small>%</small>`, true) + tile("Read", `${d.read_ms} <small>ms</small>`) +
    tile("Write", `${d.write_ms} <small>ms</small>`) + tile("Array IOPS", d.array_iops) + tile("Survives", `${d.fault_tolerance} <small>failure${d.fault_tolerance === 1 ? "" : "s"}</small>`);

  const maxB = Math.max(...d.layout.map((x) => x.bytes), 1);
  $("array").innerHTML = d.layout.map((x) => {
    const more = x.files + x.parity - x.items.length;
    return `<div class="drive"><h5>Disk ${x.disk}<span>${x.files} files${x.parity ? ` + ${x.parity} parity` : ""}</span></h5>
      <div class="fill"><i style="width:0" data-w="${(x.bytes / maxB) * 100}%"></i></div>
      <ul>${x.items.map((i) => `<li class="${i.parity ? "parity" : ""}" title="${esc(i.name)}">${esc(i.name)}</li>`).join("")}</ul>
      ${more > 0 ? `<div class="more">+ ${more} more</div>` : ""}</div>`;
  }).join("");

  // donut
  const parts = Object.entries(d.breakdown).filter(([, v]) => v > 0);
  const total = parts.reduce((a, [, v]) => a + v, 0);
  let acc = 0;
  $("donut").style.background = `conic-gradient(${parts.map(([k, v]) => { const s = acc; acc += (v / total) * 100; return `${COLORS[k]} ${s}% ${acc}%`; }).join(",")})`;
  $("donutLegend").innerHTML = parts.map(([k, v]) => `<li><i style="background:${COLORS[k]}"></i><b>${k[0].toUpperCase() + k.slice(1)}</b> ${((v / total) * 100).toFixed(1)}% <small>(${v} of ${total} disks)</small></li>`).join("");

  // bars
  const vals = [["Read", d.read_ms, "#c72454"], ["Write", d.write_ms, "#8b1739"], ["Total", d.total_ms, "#221417"]];
  const mx = Math.max(...vals.map((v) => v[1]), 1);
  $("bars").innerHTML = vals.map(([n, v, c]) => `<div class="bar"><span>${Math.round(v)} ms</span><i style="height:0;background:${c}" data-h="${(v / mx) * 78}%"></i><small>${n}</small></div>`).join("");

  $("reqTiles").innerHTML = tile("Service time", `${d.service_time_ms} <small>ms</small>`) + tile("IOPS / disk", d.iops_per_disk) +
    tile("For capacity (Dc)", d.dc) + tile("For performance (Dp)", d.dp) + tile("Disks required", d.disks_required, true) + tile("Bottleneck", d.bottleneck);

  $("steps").innerHTML = d.steps.map((s) => `<li><b>${esc(s.title)}</b><p>${esc(s.text)}</p></li>`).join("");
  $("downloads").innerHTML = d.downloads.map((x) => `<a class="chip" href="/api/download?path=${encodeURIComponent(x.path)}">${esc(x.label)}</a>`).join("");
  table($("runTable"), [["metric", "Metric"], ["value", "Value"]], d.run_table);
  table($("statsTable"), [["metric", "Stat of"], ["mean", "Mean"], ["median", "Median"], ["min", "Min"], ["max", "Max"]], d.stats_table);

  $("results").scrollIntoView();
  requestAnimationFrame(() => requestAnimationFrame(() => {   // animate fills
    document.querySelectorAll(".fill i").forEach((i) => (i.style.width = i.dataset.w));
    document.querySelectorAll(".bar i").forEach((i) => (i.style.height = i.dataset.h));
  }));
}

// ---------- nav highlight ----------
const links = [...document.querySelectorAll(".links a")];
const io = new IntersectionObserver((entries) => {
  entries.forEach((en) => {
    if (en.isIntersecting) links.forEach((a) => a.classList.toggle("active", a.getAttribute("href") === "#" + en.target.id));
  });
}, { rootMargin: "-35% 0px -55% 0px" });
["load", "configure", "results", "how"].forEach((id) => io.observe($(id)));

refreshCalc();
