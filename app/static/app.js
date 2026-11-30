"use strict";
const $ = (id) => document.getElementById(id);
const media = $("media"), player = $("player");
let S = { jobs: [], stats: {}, configured: false };
let mode = "video", tab = "video", current = null;
const QNAME = { tasarruf: "Tasarruf", dengeli: "Dengeli", yuksek: "Yüksek" };
const quality = () => $("quality").value;
const estOf = (est, fallback) => (est && est[quality()]) ?? fallback;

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
  if (current) {
    const fresh = S.jobs.find((j) => j.id === current.id);
    if (fresh) { current = fresh; if (stream) pump(); }
  }
  if (tab === "home" || tab === "subs") await syncFeed(tab).catch(() => {});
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
      const e = j.mode === "audio" ? (i.audio_mb ?? i.estimate_mb) : estOf(i.estimates, i.estimate_mb);
      return `<div class="quote">Tahmini <b>${e} MB</b>${j.mode === "video" ? ` <span class="qtag">${QNAME[quality()]}</span>` : ""}${orig}${sp}</div>
        <div class="btns"><button class="primary" data-act="approve">Hazırla</button><button data-act="delete">Vazgeç</button></div>`;
    }
    case "compressing": return `<div class="status wait"><span class="spin"></span>GitHub'da sıkıştırılıyor… (uzun sürebilir)</div>
        <div class="btns"><button data-act="delete">Listeden kaldır</button></div>`;
    case "downloading": {
      const p = j.size ? Math.round(100 * (j.got || 0) / j.size) : 0;
      return `<div class="status wait">İndiriliyor %${p} · ${mb(j.got || 0)} / ${mb(j.size || 0)}</div><div class="dlbar"><i style="width:${p}%"></i></div>`;
    }
    case "streaming": {
      const n = j.manifest?.n || 1, got = (j.chunks || []).length;
      return `<div class="status ok">İzlenebilir · %${Math.round(100 * got / n)} hazır · ${mb(j.got || 0)}</div><div class="dlbar"><i style="width:${100 * got / n}%"></i></div>`;
    }
    case "ready": return `<div class="status ok">Hazır · ${mb(j.size)}${j.quality ? ` <span class="qtag">${QNAME[j.quality]}</span>` : ""}${j.saved ? ` · ${mb(j.saved)} kurtarıldı` : ""}</div>
        <div class="btns"><button data-act="delete">Sil</button></div>`;
    case "error": return `<div class="status err">${esc(j.error || "Hata")}</div>
        <div class="btns"><button data-act="retry">Tekrar dene</button><button data-act="delete">Sil</button></div>`;
  }
  return "";
}

const okImg = (t) => typeof t === "string" && t.startsWith("data:image/") ? t : "";
const thumbOf = (j) => okImg(j.manifest?.thumb) || okImg(j.info?.thumb);

const ago = (t) => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "az önce" : m < 60 ? `${m} dk önce` : `${Math.round(m / 60)} saat önce`; };
// Feed items live here, fetched in pieces; the list grows without re-drawing what is already there.
const FEED = { home: { gen: -1, items: [], drawn: 0 }, subs: { gen: -1, items: [], drawn: 0 } };
let feedBusy = false;
async function syncFeed(kind) {
  const meta = (S.feeds || {})[kind], f = FEED[kind];
  if (!meta || feedBusy) return;
  if (meta.gen !== f.gen) { f.gen = meta.gen; f.items = []; f.drawn = 0; }
  if (meta.count <= f.items.length) return;
  feedBusy = true;
  try {
    const r = await api(`/api/feeditems?kind=${kind}&from=${f.items.length}`);
    if (r.gen === f.gen && r.from === f.items.length) f.items.push(...r.items);
  } finally { feedBusy = false; }
}
function resultsOf() {
  if (tab === "search") return S.search || {};
  const meta = (S.feeds || {})[tab] || {};
  return { ...meta, results: FEED[tab].items, feed: tab };
}

function renderSearch(list) {
  const s = resultsOf();
  const isFeed = tab !== "search";
  const head = isFeed ? `<li class="feedHead"><span>${s.status === "searching" && !s.append ? '<span class="spin"></span>Yenileniyor…'
      : s.updated ? `${s.count || 0} video · güncellendi ${ago(s.updated)}` : ""}</span><button data-refresh="${tab}">Yenile</button></li>` : "";
  if (!s.results?.length) {
    if (s.status === "searching") { list.innerHTML = head + `<li class="emptyList"><span class="spin"></span>Getiriliyor, yaklaşık 30 saniye…</li>`; return; }
    if (s.status === "error") { list.innerHTML = head + `<li class="emptyList status err">${esc(s.error)}</li>`; return; }
    list.innerHTML = head + `<li class="emptyList">${!isFeed ? "Sonuç yok." : s.status === "done" ? (tab === "subs" ? "Bu hesapta abonelik yok." : "Öneri yok.") : "Henüz hazır değil, arka planda getiriliyor."}</li>`; return;
  }
  if (isFeed) return renderFeed(list, s, head);
  list.innerHTML = head + s.results.map((r, i) => resHtml(r, i)).join("");
}

const views = (v) => !v ? "" : v >= 1e6 ? (v / 1e6).toFixed(1) + " Mn izlenme" : v >= 1e3 ? Math.round(v / 1e3) + " B izlenme" : v + " izlenme";
function resHtml(r, i) {
  return `<li class="res" data-i="${i}">
      <div class="thumb">${ICON_V}${okImg(r.thumb) ? `<img src="${okImg(r.thumb)}" alt="">` : ""}${r.duration ? `<span class="dur">${fmt(r.duration)}</span>` : ""}</div>
      <div class="meta"><div class="t">${esc(r.title)}</div>
      <div class="s">${esc(r.channel || "")}${r.views ? " · " + views(r.views) : ""}</div>
      <div class="btns"><button class="primary" data-start="video">Video · ~${estOf(r.estimates, r.video_mb)} MB</button>
        <button data-start="audio">Ses · ~${r.audio_mb} MB</button></div></div></li>`;
}

// Endless feed: append only new rows, keep a loader at the bottom, tell the server how far we scrolled.
let feedDrawnTab = null;
function renderFeed(list, s, head) {
  const f = FEED[tab];
  if (feedDrawnTab !== tab || !list.querySelector(".feedEnd") || f.drawn > f.items.length) {
    list.innerHTML = head + `<li class="feedEnd"></li>`;
    f.drawn = 0; feedDrawnTab = tab;
  } else {
    list.querySelector(".feedHead").outerHTML = head;
  }
  const end = list.querySelector(".feedEnd");
  if (f.drawn < f.items.length) {
    end.insertAdjacentHTML("beforebegin", f.items.slice(f.drawn).map((r, k) => resHtml(r, f.drawn + k)).join(""));
    f.drawn = f.items.length;
  }
  end.innerHTML = s.status === "searching" ? '<span class="spin"></span>Daha fazla video getiriliyor…' : "";
  reportSeen();
}
let seenSent = { home: 0, subs: 0 };
function reportSeen() {
  if (tab !== "home" && tab !== "subs") return;
  const rows = $("list").querySelectorAll(".res");
  let seen = 0;
  for (const r of rows) { if (r.getBoundingClientRect().top < innerHeight * 2) seen = +r.dataset.i + 1; else break; }
  if (seen > seenSent[tab]) { seenSent[tab] = seen; api("/api/feedseen", { kind: tab, seen }).catch(() => {}); }
}
let scrollT;
addEventListener("scroll", () => { clearTimeout(scrollT); scrollT = setTimeout(reportSeen, 150); }, { passive: true });

function renderList() {
  const list = $("list");
  $("cookieBar").hidden = !S.cookie_bad;
  if (S.search && S.search.status !== "idle") $("searchTab").hidden = false;
  if (tab === "search" || tab === "home" || tab === "subs") return renderSearch(list);
  const jobs = S.jobs.filter((j) => j.mode === tab);
  if (!S.configured) { list.innerHTML = `<li class="emptyList">Önce sağ üstteki ayarlardan GitHub bilgilerini gir.</li>`; return; }
  if (!jobs.length) { list.innerHTML = `<li class="emptyList">${tab === "video" ? "Henüz video yok." : "Henüz ses yok."} Yukarıya link yapıştır.</li>`; return; }
  list.innerHTML = jobs.map((j) => {
    const i = j.info || {};
    const pos = +localStorage.getItem("pos:" + j.id) || 0;
    const prog = i.duration && pos ? `<div class="prog" style="width:${Math.min(100, 100 * pos / i.duration)}%"></div>` : "";
    const warn = j.last_error && j.status !== "error" ? `<div class="status err" title="${esc(j.last_error)}">Bağlantı sorunu, tekrar denenecek</div>` : "";
    return `<li class="item ${playable(j) ? "playable" : ""} ${current?.id === j.id ? "current" : ""}" data-id="${j.id}">
      <div class="thumb">${j.mode === "audio" ? ICON_A : ICON_V}${thumbOf(j) ? `<img src="${thumbOf(j)}" alt="">` : ""}${i.duration ? `<span class="dur">${fmt(i.duration)}</span>` : ""}${prog}</div>
      <div class="meta"><div class="t">${esc(j.title)}</div>
        ${i.channel ? `<div class="s">${esc(i.channel)}</div>` : ""}
        ${statusHtml(j)}${warn}</div></li>`;
  }).join("");
}

$("list").addEventListener("click", async (e) => {
  const rf = e.target.closest("[data-refresh]");
  if (rf) { try { await api("/api/feed", { kind: rf.dataset.refresh }); } catch (err) { toast(err.message, true); } return refresh(); }
  const st = e.target.closest("[data-start]");
  if (st) {
    const r = resultsOf().results[+st.closest(".res").dataset.i];
    try {
      await api("/api/start", { result: r, mode: st.dataset.start, quality: quality() });
      toast("Hazırlanıyor. İlk parça gelince izleyebilirsin.");
      showTab(st.dataset.start);
    } catch (err) { toast(err.message, true); }
    return refresh();
  }
  const li = e.target.closest(".item"); if (!li) return;
  const job = S.jobs.find((j) => j.id === li.dataset.id);
  const act = e.target.closest("[data-act]")?.dataset.act;
  if (act) {
    e.stopPropagation();
    if (act === "delete" && job.status === "ready" && !confirm("Bu dosya bilgisayarından silinsin mi?")) return;
    try {
      await api("/api/" + act, { id: job.id, quality: quality() });
      if (act === "delete" && current?.id === job.id) unload();
      if (act === "approve") toast("Sıkıştırma başladı. Hazır olunca kendiliğinden inecek.");
    } catch (err) { toast(err.message, true); }
    return refresh();
  }
  if (playable(job)) load(job);
});

document.querySelectorAll(".tabs button[data-tab]").forEach((b) => b.onclick = () => showTab(b.dataset.tab));
document.querySelectorAll(".seg button").forEach((b) => b.onclick = () => {
  mode = b.dataset.mode;
  document.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b));
});

const isLink = (t) => /youtu\.?be|youtube\.com|^https?:/i.test(t);
$("quality").value = localStorage.getItem("quality") || "dengeli";
$("quality").onchange = () => { localStorage.setItem("quality", quality()); renderList(); };
$("url").addEventListener("input", () => {
  $("addBtn").textContent = !$("url").value.trim() || isLink($("url").value) ? "Boyutuna bak" : "Ara";
});
function showTab(t) {
  tab = t; feedDrawnTab = null;
  document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("on", x.dataset.tab === t));
  renderList();
}
$("addForm").onsubmit = async (e) => {
  e.preventDefault();
  const url = $("url").value.trim(); if (!url) return;
  if (!S.configured) { openSettings(); return; }
  $("addBtn").disabled = true;
  if (!isLink(url)) {
    try {
      S.search = await api("/api/search", { query: url });
      $("searchTab").hidden = false; showTab("search");
      toast("Aranıyor, yaklaşık 30 saniye sürer.");
    } catch (err) { toast(err.message, true); }
    $("addBtn").disabled = false;
    return;
  }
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
$("cookieFix").onclick = openSettings;
$("cookieFile").onchange = async () => {
  const f = $("cookieFile").files[0]; if (!f) return;
  try {
    await api("/api/cookies", { text: await f.text() });
    toast("Çerez GitHub'a yüklendi. Bilgisayardaki dosyayı silebilirsin.");
    $("cookieFile").value = ""; refresh();
  } catch (err) { toast(err.message, true); }
};
$("setForm").onsubmit = async (e) => {
  e.preventDefault();
  if (!$("token").value && !$("repo").value) return $("settings").close();
  try {
    await api("/api/settings", { repo: $("repo").value, token: $("token").value });
    $("settings").close(); toast("Kaydedildi, bağlantı tamam."); refresh();
  } catch (err) { toast(err.message, true); }
};

// ---------- streaming (MediaSource) ----------
const playable = (j) => j.status === "ready" ? !!(j.file || j.dir) : j.status === "streaming";
let stream = null; // {ms, vsb, asb, appended:Set, busy}

function waitUpdate(sb) { return sb.updating ? new Promise((r) => sb.addEventListener("updateend", r, { once: true })) : Promise.resolve(); }
async function appendTo(sb, buf) {
  await waitUpdate(sb);
  try { sb.appendBuffer(buf); }
  catch (e) {
    if (e.name !== "QuotaExceededError") throw e;
    evict(30); await waitUpdate(sb); sb.appendBuffer(buf);
  }
  await waitUpdate(sb);
}
function chunkAt(t) {
  const st = current.manifest.starts; let i = 0;
  while (i + 1 < st.length && st[i + 1] <= t + 0.01) i++;
  return i;
}
function evict(keepBehind) {
  if (!stream) return;
  const back = media.currentTime - keepBehind;
  if (back <= 0) return;
  const t = current.manifest.starts[chunkAt(back)];  // cut on a chunk boundary, never mid-chunk
  if (t <= 0) return;
  // Only video is evicted; audio is small and appended once, so it must stay.
  if (stream.vsb.updating) return;
  try { stream.vsb.remove(0, t); } catch { return; }
  const st = current.manifest.starts;
  for (const c of [...stream.appended]) if ((st[c + 1] ?? Infinity) <= t) stream.appended.delete(c);
}
async function pump() {
  if (!stream || stream.busy || stream.ms.readyState === "closed") return;
  stream.busy = true;
  const s0 = stream;
  try {
    const ready = new Set(current.chunks || []);
    const n = current.manifest.n, from = chunkAt(media.currentTime);
    for (let c = from; c < Math.min(n, from + 12); c++) {   // ~6 min ahead
      if (s0 !== stream) return;
      if (s0.appended.has(c)) continue;
      if (!ready.has(c)) break;
      const buf = await (await fetch(`/media/${current.dir}/v${String(c).padStart(3, "0")}.mp4`)).arrayBuffer();
      await waitUpdate(s0.vsb);
      s0.vsb.timestampOffset = current.manifest.starts[c];
      await appendTo(s0.vsb, buf);
      s0.appended.add(c);
    }
    if (media.currentTime > 120) evict(90);
    if (s0.appended.has(n - 1) && current.status === "ready") {
      await waitUpdate(s0.vsb);
      if (s0.asb) await waitUpdate(s0.asb);
      if (s0.ms.readyState === "open") s0.ms.endOfStream();  // lets the video finish and replay
    }
  } catch (e) { console.error(e); }
  finally { if (s0 === stream) stream.busy = false; }
}
async function openStream(job) {
  const ms = new MediaSource();
  media.src = URL.createObjectURL(ms);
  await new Promise((r) => ms.addEventListener("sourceopen", r, { once: true }));
  const man = job.manifest;
  ms.duration = man.duration;
  const vsb = ms.addSourceBuffer(`video/mp4; codecs="av01.0.${man.fps > 31 ? "09" : "08"}M.10"`);
  const audio = await (await fetch(`/media/${job.dir}/audio.mp4`)).arrayBuffer();
  const asb = audio.byteLength ? ms.addSourceBuffer('audio/mp4; codecs="opus"') : null;
  stream = { ms, vsb, asb, appended: new Set(), busy: false };
  if (asb) await appendTo(asb, audio);
  await pump();
}
media.addEventListener("seeking", () => pump());
media.addEventListener("waiting", () => pump());
media.addEventListener("timeupdate", () => { if (stream && media.currentTime - (stream.lastPump || 0) > 10) { stream.lastPump = media.currentTime; pump(); } });

// ---------- player ----------
async function load(job) {
  current = job;
  stream = null;
  player.classList.remove("empty");
  player.classList.toggle("audio", job.mode === "audio");
  ambCtx.clearRect(0, 0, amb.width, amb.height); ambSync();
  const pos = +localStorage.getItem("pos:" + job.id) || 0;
  media.addEventListener("loadedmetadata", () => {
    if (pos > 5 && pos < media.duration - 5) media.currentTime = pos;
    media.play().catch(() => {});
  }, { once: true });
  if (job.dir) {
    openStream(job).catch((e) => toast("Oynatılamadı: " + e.message, true));
  } else {
    media.src = "/media/" + job.file;
  }
  $("nowInfo").hidden = false;
  $("nowTitle").textContent = job.title;
  const i = job.info || {};
  $("nowSub").textContent = [i.channel, mb(job.size), job.saved ? mb(job.saved) + " kurtarıldı" : ""].filter(Boolean).join(" · ");
  document.title = job.title + " · Damla";
  renderList();
  window.scrollTo({ top: 0, behavior: "smooth" });
}
function unload() {
  current = null; stream = null; media.removeAttribute("src"); media.load();
  player.classList.add("empty"); $("nowInfo").hidden = true; ambSync(); document.title = "Damla";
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
// chapters: ticks on the bar, name next to the time
const chapters = () => (current && current.manifest && current.manifest.chapters) || [];
const chapterAt = (t) => { let c = null; for (const x of chapters()) if (x.start <= t + 0.01) c = x; return c; };
function drawTicks() {
  bar.querySelectorAll(".tick").forEach((x) => x.remove());
  const d = media.duration;
  if (!d || !isFinite(d)) return;
  for (const c of chapters()) if (c.start > 0.5) {
    const el = document.createElement("i"); el.className = "tick"; el.style.left = (100 * c.start / d) + "%"; bar.appendChild(el);
  }
}
media.addEventListener("durationchange", drawTicks);
media.addEventListener("emptied", drawTicks);
media.ontimeupdate = () => {
  const d = media.duration || 0, t = media.currentTime;
  const ch = chapterAt(t); $("chapName").textContent = ch ? ch.title : "";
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
  const ht = x * (media.duration || 0), hc = chapterAt(ht);
  $("hoverTime").textContent = fmt(ht) + (hc && hc.title ? " · " + hc.title : "");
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

// ambient light: soft glow of the video colours behind the player
const amb = $("ambient"), ambCtx = amb.getContext("2d"), ambWrap = amb.parentElement;
let ambOn = localStorage.getItem("ambient") !== "0", ambLast = 0;
function ambSync() {
  $("ambBtn").classList.toggle("on", ambOn);
  ambWrap.classList.toggle("on", ambOn && !!current && current.mode !== "audio");
}
$("ambBtn").onclick = () => { ambOn = !ambOn; localStorage.setItem("ambient", ambOn ? "1" : "0"); ambSync(); };
(function ambLoop(ts) {
  requestAnimationFrame(ambLoop);
  if (!ambOn || !current || current.mode === "audio" || media.readyState < 2 || ts - ambLast < 120) return;
  ambLast = ts;
  ambCtx.globalAlpha = media.paused ? 1 : 0.25;   // blend frames: smooth colour changes
  ambCtx.drawImage(media, 0, 0, amb.width, amb.height);
})(0);
media.addEventListener("loadeddata", ambSync);
media.addEventListener("emptied", ambSync);

syncPlay();
refresh();
setInterval(refresh, 3000);
