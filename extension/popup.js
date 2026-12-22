const $ = (id) => document.getElementById(id);
const send = (msg) => chrome.runtime.sendMessage(msg);

let current = null; // last formats response
let currentUrl = "";

const fmtSize = (b) => {
  if (!b) return "";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
  return `${b.toFixed(b < 10 && i > 1 ? 1 : 0)} ${u[i]}`;
};
const fmtTime = (s) => {
  if (s == null) return "";
  s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return (h ? `${h}:${String(m).padStart(2, "0")}` : `${m}`) + `:${String(sec).padStart(2, "0")}`;
};
const codec = (c) => (c || "").split(".")[0];

function showMessage(text, isError = false) {
  const el = $("message");
  el.hidden = !text;
  el.textContent = text || "";
  el.classList.toggle("error", isError);
}

function isYouTube(url) {
  try {
    const h = new URL(url).hostname.replace(/^(www|m|music)\./, "");
    return h === "youtube.com" || h === "youtu.be";
  } catch { return false; }
}

function videoLabel(f) {
  const res = f.height ? `${f.height}p${f.fps && f.fps > 30 ? Math.round(f.fps) : ""}` : (f.note || "video");
  const parts = [res, f.ext, codec(f.vcodec)];
  if (f.acodec !== "none") parts.push("has audio");
  if (f.protocol.includes("m3u8")) parts.push("hls");
  if (f.size) parts.push(fmtSize(f.size));
  return `${parts.join(" · ")}  (id ${f.id})`;
}

function audioLabel(f) {
  const parts = [f.ext, codec(f.acodec)];
  const br = f.abr || f.tbr;
  if (br) parts.push(`${Math.round(br)} kbps`);
  if (f.lang) parts.push(f.lang);
  if (f.note && !/^(low|medium|high)$/i.test(f.note)) parts.push(f.note);
  if (f.size) parts.push(fmtSize(f.size));
  return `${parts.join(" · ")}  (id ${f.id})`;
}

function fillSelect(sel, items, labelFn, noneLabel) {
  sel.innerHTML = "";
  const add = (value, text) => { const o = document.createElement("option"); o.value = value; o.textContent = text; sel.append(o); };
  add("best", "Best available");
  for (const f of items) add(f.id, labelFn(f));
  add("", noneLabel);
}

function updateOptionVisibility() {
  const v = $("videoSel").value, a = $("audioSel").value;
  $("containerWrap").hidden = !v;
  $("convertWrap").hidden = !(a && !v);
  $("downloadBtn").disabled = !v && !a;

  const pick = (list, id) => list.find((f) => f.id === id);
  const vf = current && pick(current.video, v), af = current && pick(current.audio, a);
  const total = (vf?.size || 0) + (af?.size || 0);
  let note = total ? `Estimated size: ${fmtSize(total)}` : "";
  if (vf && vf.acodec !== "none" && a) note += (note ? " · " : "") + "This video format already includes audio.";
  if (!v && !a) note = "Pick at least one stream.";
  $("estimate").textContent = note;
}

async function fetchFormats() {
  const url = $("url").value.trim();
  if (!isYouTube(url)) return showMessage("Enter a YouTube video URL.", true);
  currentUrl = url;
  $("fetchBtn").disabled = true;
  $("options").hidden = true;
  $("info").hidden = true;
  showMessage("Reading available formats…");
  const resp = await send({ cmd: "formats", url });
  $("fetchBtn").disabled = false;
  if (!resp || resp.type === "error") return showMessage(resp?.message || "Failed to read formats.", true);

  current = resp;
  showMessage("");
  $("thumb").src = resp.thumbnail || "";
  $("title").textContent = resp.title || "";
  $("meta").textContent = [resp.channel, fmtTime(resp.duration)].filter(Boolean).join(" · ");
  $("info").hidden = false;
  fillSelect($("videoSel"), resp.video, videoLabel, "None (audio only)");
  fillSelect($("audioSel"), resp.audio, audioLabel, "None (video only)");
  $("options").hidden = false;
  updateOptionVisibility();
}

async function download() {
  const outDir = $("outDir").value.trim() || "~/Downloads";
  chrome.storage.local.set({ outDir, container: $("containerSel").value, convert: $("convertSel").value });
  const resp = await send({
    cmd: "download",
    opts: {
      url: currentUrl,
      title: current?.title,
      video: $("videoSel").value,
      audio: $("audioSel").value,
      container: $("containerSel").value,
      audioConvert: $("convertSel").value,
      outDir,
    },
  });
  if (!resp?.ok) showMessage(resp?.error || "Could not start download.", true);
}

function renderJob(job) {
  const active = !!job;
  $("job").hidden = !active;
  $("urlRow").hidden = active;
  if (active) { $("options").hidden = true; $("info").hidden = true; showMessage(""); }
  if (!active) return;

  $("jobTitle").textContent = job.title || job.url;
  const fill = $("barFill");
  const indeterminate = job.status === "running" && job.percent == null;
  fill.classList.toggle("indeterminate", indeterminate);
  fill.style.width = indeterminate ? "" : `${job.percent || 0}%`;

  let status = "";
  if (job.status === "running") {
    status = job.stage || "";
    if (job.percent != null) {
      status = `${job.stage ? job.stage + " " : ""}${job.percent.toFixed(1)}%`;
      if (job.total) status += ` of ${fmtSize(job.total)}`;
      if (job.speed) status += ` · ${fmtSize(job.speed)}/s`;
      if (job.eta != null) status += ` · ${fmtTime(job.eta)} left`;
    }
  } else if (job.status === "done") status = `Saved: ${job.path || "done"}`;
  else if (job.status === "cancelled") status = "Cancelled.";
  else if (job.status === "error") status = `Error: ${job.error}`;
  $("jobStatus").textContent = status;
  $("jobStatus").classList.toggle("error", job.status === "error");

  const running = job.status === "running";
  $("cancelBtn").hidden = !running;
  $("revealBtn").hidden = !(job.status === "done" && job.path);
  $("clearBtn").hidden = running;
}

chrome.runtime.onMessage.addListener((msg) => { if (msg.cmd === "jobUpdate") renderJob(msg.job); });

$("fetchBtn").addEventListener("click", fetchFormats);
$("url").addEventListener("keydown", (e) => { if (e.key === "Enter") fetchFormats(); });
$("videoSel").addEventListener("change", updateOptionVisibility);
$("audioSel").addEventListener("change", updateOptionVisibility);
$("downloadBtn").addEventListener("click", download);
$("cancelBtn").addEventListener("click", () => send({ cmd: "cancel" }));
$("revealBtn").addEventListener("click", async () => {
  const { job } = await send({ cmd: "getJob" });
  if (job?.path) send({ cmd: "reveal", path: job.path });
});
$("clearBtn").addEventListener("click", async () => {
  await send({ cmd: "clear" });
  renderJob(null);
  if (currentUrl) fetchFormats();
});

(async function init() {
  const saved = await chrome.storage.local.get(["outDir", "container", "convert"]);
  $("outDir").value = saved.outDir || "~/Downloads";
  if (saved.container != null) $("containerSel").value = saved.container;
  if (saved.convert != null) $("convertSel").value = saved.convert;

  const { job } = await send({ cmd: "getJob" });
  if (job) return renderJob(job);

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab?.url && isYouTube(tab.url)) {
    $("url").value = tab.url;
    fetchFormats();
  }
})();
