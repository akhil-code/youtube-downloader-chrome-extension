const $ = (id) => document.getElementById(id);
const send = (msg) => chrome.runtime.sendMessage(msg);

let current = null; // last formats response, with the URL it belongs to
let fetchCount = 0; // tells the newest request apart from older ones still in flight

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

function selectedFormats() {
  return {
    vf: current?.video.find((f) => f.id === $("videoSel").value),
    af: current?.audio.find((f) => f.id === $("audioSel").value),
  };
}

// Turn off containers that can't hold the chosen streams, and move off one that was selected.
function updateContainers({ vf, af }) {
  const sel = $("containerSel");
  const acodec = vf && vf.acodec !== "none" ? vf.acodec : af?.acodec;
  for (const o of sel.options) {
    const fits = YT.containerFits(o.value, vf?.vcodec, acodec);
    o.disabled = !fits;
    o.textContent = (o.value || "original") + (fits ? "" : " (doesn't fit these streams)");
  }
  if (sel.selectedOptions[0]?.disabled) sel.value = "mp4";
}

function updateOptions() {
  const v = $("videoSel").value, a = $("audioSel").value;
  $("containerWrap").hidden = !v;
  $("convertWrap").hidden = !(a && !v);
  $("downloadBtn").disabled = !v && !a;

  const { vf, af } = selectedFormats();
  updateContainers({ vf, af });
  const hasAudio = vf && vf.acodec !== "none";
  const total = (vf?.size || 0) + (hasAudio ? 0 : af?.size || 0);
  const notes = [];
  if (total) notes.push(`Estimated size: ${fmtSize(total)}`);
  if (hasAudio && a) notes.push("This video format already includes audio, so the audio choice is ignored.");
  if (!v && !a) notes.push("Pick at least one stream.");
  $("estimate").textContent = notes.join(" · ");
}

async function fetchFormats() {
  const url = $("url").value.trim();
  if (!YT.videoId(url)) return showMessage("Enter the link of a single YouTube video.", true);
  const mine = ++fetchCount;
  current = null;
  $("fetchBtn").disabled = true;
  $("options").hidden = true;
  $("info").hidden = true;
  showMessage("Reading available formats…");
  const resp = await send({ cmd: "formats", url }).catch((e) => ({ type: "error", message: e.message }));
  if (mine !== fetchCount) return; // a newer request took over
  $("fetchBtn").disabled = false;
  if (!resp || resp.type === "error") return showMessage(resp?.message || "Failed to read formats.", true);

  current = { ...resp, url };
  showMessage([resp.warning, resp.signedIn && "This video needs your YouTube sign-in, so your YouTube cookies are used for it."]
    .filter(Boolean).join(" "));
  $("thumb").hidden = !resp.thumbnail;
  if (resp.thumbnail) $("thumb").src = resp.thumbnail;
  $("title").textContent = resp.title || "";
  $("meta").textContent = [resp.channel, fmtTime(resp.duration)].filter(Boolean).join(" · ");
  $("info").hidden = false;
  fillSelect($("videoSel"), resp.video, videoLabel, "None (audio only)");
  fillSelect($("audioSel"), resp.audio, audioLabel, "None (video only)");
  $("options").hidden = false;
  updateOptions();
}

async function download() {
  if (!current) return;
  $("downloadBtn").disabled = true;
  const outDir = $("outDir").value.trim() || "~/Downloads";
  const { vf } = selectedFormats();
  chrome.storage.local.set({ outDir, container: $("containerSel").value, convert: $("convertSel").value });
  const resp = await send({
    cmd: "download",
    opts: {
      url: current.url,
      title: current.title,
      signedIn: !!current.signedIn,
      video: $("videoSel").value,
      audio: vf && vf.acodec !== "none" ? "" : $("audioSel").value,
      container: $("containerSel").value,
      audioConvert: $("convertSel").value,
      outDir,
    },
  }).catch((e) => ({ ok: false, error: e.message }));
  $("downloadBtn").disabled = false;
  if (!resp?.ok) showMessage(resp?.error || "Could not start download.", true);
}

function renderJob(job) {
  const active = !!job;
  $("job").hidden = !active;
  $("urlRow").hidden = active;
  if (!active) return;
  fetchCount++; // drop any formats request still in flight
  $("fetchBtn").disabled = false;
  $("options").hidden = true;
  $("info").hidden = true;
  showMessage("");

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
  if (!running && !job.seen) send({ cmd: "seen" });
}

chrome.runtime.onMessage.addListener((msg) => { if (msg.cmd === "jobUpdate") renderJob(msg.job); });

$("fetchBtn").addEventListener("click", fetchFormats);
$("url").addEventListener("keydown", (e) => { if (e.key === "Enter") fetchFormats(); });
$("videoSel").addEventListener("change", updateOptions);
$("audioSel").addEventListener("change", updateOptions);
$("downloadBtn").addEventListener("click", download);
$("cancelBtn").addEventListener("click", () => send({ cmd: "cancel" }));
$("revealBtn").addEventListener("click", async () => {
  const { job } = await send({ cmd: "getJob" });
  if (!job?.path) return;
  const resp = await send({ cmd: "reveal", path: job.path });
  if (resp?.type === "error") showMessage(resp.message, true);
});
$("clearBtn").addEventListener("click", async () => {
  await send({ cmd: "clear" });
  renderJob(null);
  if (YT.videoId($("url").value.trim())) fetchFormats();
});

(async function init() {
  const saved = await chrome.storage.local.get(["outDir", "container", "convert"]);
  $("outDir").value = saved.outDir || "~/Downloads";
  if (saved.container != null) $("containerSel").value = saved.container;
  if (saved.convert != null) $("convertSel").value = saved.convert;

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const onVideo = !!YT.videoId(tab?.url || "");
  if (onVideo) $("url").value = tab.url;

  const { job } = await send({ cmd: "getJob" });
  if (job && !job.seen) return renderJob(job);
  if (job) await send({ cmd: "clear" }); // its result was already shown last time
  if (onVideo) fetchFormats();
  else showMessage("Open a YouTube video, or paste its link above.");
})();
