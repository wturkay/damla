"use strict";
const $ = (id) => document.getElementById(id);
const media = $("media"), player = $("player");
let S = { jobs: [], stats: {}, configured: false };
let mode = "video", tab = "video", current = null;

// ---------- helpers ----------
const mb = (b) => b >= 1e9 ? (b / 1e9).toFixed(2) + " GB" : (b / 1e6).toFixed(1) + " MB";
const fmt = (s) => {
  if (!isFinite(s)) s = 0;
  s = Math.floor(s);
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${x}` : `${m}:${x}`;
};
const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
let toastT;
function toast(msg, err) {
  const t = $("toast");
  t.textContent = msg; t.className = "toast" + (err ? " err" : ""); t.hidden = false;
  clearTimeout(toastT); toastT = setTimeout(() => (t.hidden = true), err ? 6000 : 3000);
}
async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.error) throw new Error(j.error || "Hata");
  return j;
}

// ---------- state & list ----------
async function refresh() {
  try { S = await api("/api/state"); } catch { return; }
  $("spent").textContent = mb(S.stats.downloaded || 0);
  $("saved").textContent = mb(S.stats.saved || 0);
  renderList();
}

const ICON_V = '<svg viewBox="0 0 24 24"><path d="M10 8v8l6-4-6-4Zm-6-3h16v14H4V5Z" opacity=".6"/></svg>';
const ICON_A = '<svg viewBox="0 0 24 24"><path d="M12 3v10.6A4 4 0 1 0 14 17V7h4V3h-6Z" opacity=".6"/></svg>';

function statusHtml(j) {
  const i = j.info || {};
  switch (j.status) {
    case "probing": return `<div class="status wait"><span class="spin"></span>Boyutu hesaplanıyor…</div>`;
    case "probed": {
      const sp = i.sponsor_seconds > 0 ? ` · ${fmt(i.sponsor_seconds)} sponsor atılacak` : "";
      const orig = i.original_mb ? ` <span class="s">(YouTube'da ~${mb(i.original_mb * 1e6)})</span>` : "";
      return `<div class="quote">Tahmini <b>${i.estimate_mb} MB</b>${orig}${sp}</div>
        <div class="btns"><button class="primary" data-act="approve">Hazırla</button><button data-act="delete">Vazgeç</button></div>`;
    }
    case "compressing": return `<div class="status wait"><span class="spin"></span>GitHub'da sıkıştırılıyor… (uzun sürebilir)</div>
        <div class="btns"><button data-act="delete">Listeden kaldır</button></div>`;
    case "downloading": {
      const p = j.size ? Math.round(100 * (j.got || 0) / j.size) : 0;
      return `<div class="status wait">İndiriliyor %${p} · ${mb(j.got || 0)} / ${mb(j.size || 0)}</div><div class="dlbar"><i style="width:${p}%"></i></div>`;
    }
    case "ready": return `<div class="status ok">Hazır · ${mb(j.size)}${j.saved ? ` · ${mb(j.saved)} kurtarıldı` : ""}</div>
        <div class="btns"><button data-act="delete">Sil</button></div>`;
    case "error": return `<div class="status err">${esc(j.error || "Hata")}</div>
        <div class="btns"><button data-act="retry">Tekrar dene</button><button data-act="delete">Sil</button></div>`;
  }
  return "";
}

function renderList() {
  const list = $("list");
  const jobs = S.jobs.filter((j) => j.mode === tab);
  if (!S.configured) { list.innerHTML = `<li class="emptyList">Önce sağ üstteki ayarlardan GitHub bilgilerini gir.</li>`; return; }
  if (!jobs.length) { list.innerHTML = `<li class="emptyList">${tab === "video" ? "Henüz video yok." : "Henüz ses yok."} Yukarıya link yapıştır.</li>`; return; }
  list.innerHTML = jobs.map((j) => {
    const i = j.info || {};
    const pos = +localStorage.getItem("pos:" + j.id) || 0;
    const prog = i.duration && pos ? `<div class="prog" style="width:${Math.min(100, 100 * pos / i.duration)}%"></div>` : "";
    const warn = j.last_error && j.status !== "error" ? `<div class="status err" title="${esc(j.last_error)}">Bağlantı sorunu, tekrar denenecek</div>` : "";
    return `<li class="item ${j.status === "ready" ? "playable" : ""} ${current?.id === j.id ? "current" : ""}" data-id="${j.id}">
      <div class="thumb">${j.mode === "audio" ? ICON_A : ICON_V}${i.duration ? `<span class="dur">${fmt(i.duration)}</span>` : ""}${prog}</div>
      <div class="meta"><div class="t">${esc(j.title)}</div>
        ${i.channel ? `<div class="s">${esc(i.channel)}</div>` : ""}
        ${statusHtml(j)}${warn}</div></li>`;
  }).join("");
}

$("list").addEventListener("click", async (e) => {
  const li = e.target.closest(".item"); if (!li) return;
  const job = S.jobs.find((j) => j.id === li.dataset.id);
  const act = e.target.closest("[data-act]")?.dataset.act;
  if (act) {
    e.stopPropagation();
    if (act === "delete" && job.status === "ready" && !confirm("Bu dosya bilgisayarından silinsin mi?")) return;
    try {
      await api("/api/" + act, { id: job.id });
      if (act === "delete" && current?.id === job.id) unload();
      if (act === "approve") toast("Sıkıştırma başladı. Hazır olunca kendiliğinden inecek.");
    } catch (err) { toast(err.message, true); }
    return refresh();
  }
  if (job.status === "ready") load(job);
});

document.querySelectorAll(".tabs button").forEach((b) => b.onclick = () => {
  tab = b.dataset.tab;
  document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("on", x === b));
  renderList();
});
document.querySelectorAll(".seg button").forEach((b) => b.onclick = () => {
  mode = b.dataset.mode;
  document.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b));
});

$("addForm").onsubmit = async (e) => {
  e.preventDefault();
  const url = $("url").value.trim(); if (!url) return;
  if (!S.configured) { openSettings(); return; }
  $("addBtn").disabled = true;
  try {
    await api("/api/probe", { url, mode });
    $("url").value = "";
    toast("Boyutu hesaplanıyor, 1-2 dakika sürebilir.");
    tab = mode; document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("on", x.dataset.tab === tab));
  } catch (err) { toast(err.message, true); }
  $("addBtn").disabled = false;
  refresh();
};

// ---------- settings ----------
function openSettings() { $("repo").value = S.repo || ""; $("token").value = ""; $("settings").showModal(); }
$("gear").onclick = openSettings;
$("setCancel").onclick = () => $("settings").close();
$("setForm").onsubmit = async (e) => {
  e.preventDefault();
  try {
    await api("/api/settings", { repo: $("repo").value, token: $("token").value });
    $("settings").close(); toast("Kaydedildi, bağlantı tamam."); refresh();
  } catch (err) { toast(err.message, true); }
};

// ---------- player ----------
function load(job) {
  current = job;
  player.classList.remove("empty");
  player.classList.toggle("audio", job.mode === "audio");
  media.src = "/media/" + job.file;
  const pos = +localStorage.getItem("pos:" + job.id) || 0;
  media.addEventListener("loadedmetadata", () => {
    if (pos > 5 && pos < media.duration - 5) media.currentTime = pos;
    media.play().catch(() => {});
  }, { once: true });
  $("nowInfo").hidden = false;
  $("nowTitle").textContent = job.title;
  const i = job.info || {};
  $("nowSub").textContent = [i.channel, mb(job.size), job.saved ? mb(job.saved) + " kurtarıldı" : ""].filter(Boolean).join(" · ");
  document.title = job.title + " · Damla";
  renderList();
  window.scrollTo({ top: 0, behavior: "smooth" });
}
function unload() {
  current = null; media.removeAttribute("src"); media.load();
  player.classList.add("empty"); $("nowInfo").hidden = true; document.title = "Damla";
}

const togglePlay = () => { if (!current) return; media.paused ? media.play() : media.pause(); };
const seek = (d) => { if (current) media.currentTime = Math.max(0, Math.min(media.duration || 0, media.currentTime + d)); };
media.onclick = togglePlay;
media.ondblclick = () => toggleFs();
$("playBtn").onclick = togglePlay;
$("back").onclick = () => seek(-10);
$("fwd").onclick = () => seek(10);

function syncPlay() {
  player.classList.toggle("paused", media.paused);
  $("playIcon").setAttribute("d", media.paused ? "M8 5v14l11-7z" : "M6 5h4v14H6zm8 0h4v14h-4z");
}
media.onplay = media.onpause = syncPlay;

let lastSave = 0;
media.ontimeupdate = () => {
  const d = media.duration || 0, t = media.currentTime;
  $("fill").style.width = $("knob").style.left = (d ? 100 * t / d : 0) + "%";
  $("time").textContent = `${fmt(t)} / ${fmt(d)}`;
  if (current && Date.now() - lastSave > 2000) {
    lastSave = Date.now();
    localStorage.setItem("pos:" + current.id, t > d - 10 ? 0 : t);
  }
};
media.onprogress = () => {
  const d = media.duration, b = media.buffered;
  if (d && b.length) $("buf").style.width = (100 * b.end(b.length - 1) / d) + "%";
};
media.onended = () => current && localStorage.setItem("pos:" + current.id, 0);

// progress bar drag
const bar = $("bar");
const ratio = (e) => { const r = bar.getBoundingClientRect(); return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)); };
let dragging = false;
bar.onpointerdown = (e) => { dragging = true; bar.setPointerCapture(e.pointerId); media.currentTime = ratio(e) * (media.duration || 0); };
bar.onpointermove = (e) => {
  const x = ratio(e);
  $("hoverTime").style.left = x * 100 + "%";
  $("hoverTime").textContent = fmt(x * (media.duration || 0));
  if (dragging) media.currentTime = x * (media.duration || 0);
};
bar.onpointerup = () => (dragging = false);

// volume
const vol = $("volume");
vol.value = localStorage.getItem("vol") ?? 1;
media.volume = +vol.value;
vol.oninput = () => { media.volume = +vol.value; media.muted = media.volume === 0; };
$("muteBtn").onclick = () => (media.muted = !media.muted);
media.onvolumechange = () => {
  localStorage.setItem("vol", media.volume);
  const off = media.muted || media.volume === 0;
  vol.value = off ? 0 : media.volume;
  $("volIcon").setAttribute("d", off
    ? "M4 9v6h4l5 5V4L8 9H4Zm12.6 3 2.7-2.7-1.4-1.4-2.7 2.7-2.7-2.7-1.4 1.4 2.7 2.7-2.7 2.7 1.4 1.4 2.7-2.7 2.7 2.7 1.4-1.4-2.7-2.7Z"
    : "M4 9v6h4l5 5V4L8 9H4Zm12.5 3A4.5 4.5 0 0 0 14 8v8a4.5 4.5 0 0 0 2.5-4Z");
};

// speed
const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];
function setSpeed(s) {
  media.playbackRate = s; localStorage.setItem("speed", s);
  $("speedBtn").textContent = s + "x";
  $("speedMenu").innerHTML = SPEEDS.slice().reverse().map((x) => `<button class="${x === s ? "on" : ""}" data-s="${x}">${x}x</button>`).join("");
}
setSpeed(+localStorage.getItem("speed") || 1);
media.onloadedmetadata = () => (media.playbackRate = +localStorage.getItem("speed") || 1);
$("speedBtn").onclick = (e) => { e.stopPropagation(); $("speedMenu").hidden = !$("speedMenu").hidden; };
$("speedMenu").onclick = (e) => { const b = e.target.closest("[data-s]"); if (b) { setSpeed(+b.dataset.s); $("speedMenu").hidden = true; } };
document.addEventListener("click", () => ($("speedMenu").hidden = true));

// fullscreen
const toggleFs = () => document.fullscreenElement ? document.exitFullscreen() : player.requestFullscreen();
$("fsBtn").onclick = toggleFs;

// auto-hide controls
let idleT;
player.onpointermove = () => {
  player.classList.remove("idle"); clearTimeout(idleT);
  idleT = setTimeout(() => player.classList.add("idle"), 2500);
};
player.onpointerleave = () => player.classList.add("idle");

// keyboard
document.addEventListener("keydown", (e) => {
  if (e.target.matches("input, textarea") || $("settings").open || !current) return;
  const k = e.key;
  if (k === " " || k === "k") { e.preventDefault(); togglePlay(); }
  else if (k === "ArrowLeft") { e.preventDefault(); seek(-5); }
  else if (k === "ArrowRight") { e.preventDefault(); seek(5); }
  else if (k === "j") seek(-10);
  else if (k === "l") seek(10);
  else if (k === "ArrowUp") { e.preventDefault(); media.volume = Math.min(1, media.volume + 0.05); media.muted = false; }
  else if (k === "ArrowDown") { e.preventDefault(); media.volume = Math.max(0, media.volume - 0.05); }
  else if (k === "m") media.muted = !media.muted;
  else if (k === "f") toggleFs();
  else if (k === ">" || k === "<") {
    const i = SPEEDS.indexOf(media.playbackRate);
    setSpeed(SPEEDS[Math.max(0, Math.min(SPEEDS.length - 1, (i < 0 ? 2 : i) + (k === ">" ? 1 : -1)))]);
  } else if (/^[0-9]$/.test(k)) media.currentTime = (media.duration || 0) * (+k / 10);
});

syncPlay();
refresh();
setInterval(refresh, 3000);
