// Holds the native-messaging connection so downloads keep running after the popup closes.
const HOST = "com.local.ytdlp_helper";

let port = null;
let job = null; // { url, title, status, stage, percent, speed, eta, path, error }

function broadcast() {
  chrome.runtime.sendMessage({ cmd: "jobUpdate", job }).catch(() => {});
  const badge = job && job.status === "running" && job.percent != null ? `${Math.floor(job.percent)}%` : "";
  chrome.action.setBadgeText({ text: badge });
  chrome.action.setBadgeBackgroundColor({ color: "#cc0000" });
}

// Export YouTube cookies in Netscape format so yt-dlp can access age-restricted videos.
async function youtubeCookies() {
  const cookies = await chrome.cookies.getAll({ domain: "youtube.com" });
  const lines = ["# Netscape HTTP Cookie File"];
  for (const c of cookies) {
    const domain = c.hostOnly ? c.domain : (c.domain.startsWith(".") ? c.domain : "." + c.domain);
    lines.push([
      domain,
      c.hostOnly ? "FALSE" : "TRUE",
      c.path,
      c.secure ? "TRUE" : "FALSE",
      c.session ? 0 : Math.floor(c.expirationDate || 0),
      c.name,
      c.value,
    ].join("\t"));
  }
  return lines.join("\n") + "\n";
}

function nativeError() {
  const msg = chrome.runtime.lastError?.message || "";
  if (/not found|forbidden/i.test(msg)) {
    return "Helper not installed. Run install.sh in the extension folder, then restart Chrome.";
  }
  return msg || "Could not reach the helper.";
}

async function getFormats(url) {
  const cookies = await youtubeCookies();
  return new Promise((resolve) => {
    chrome.runtime.sendNativeMessage(HOST, { type: "formats", url, cookies }, (resp) => {
      if (chrome.runtime.lastError) return resolve({ type: "error", message: nativeError() });
      resolve(resp);
    });
  });
}

async function startDownload(opts) {
  if (job && job.status === "running") return { ok: false, error: "A download is already running." };
  const cookies = await youtubeCookies();
  job = { url: opts.url, title: opts.title, status: "running", stage: "Starting…", percent: null };
  broadcast();

  port = chrome.runtime.connectNative(HOST);
  port.onMessage.addListener((m) => {
    if (!job) return;
    switch (m.type) {
      case "stage": job.stage = m.text; job.percent = null; break;
      case "progress": Object.assign(job, { percent: m.percent, speed: m.speed, eta: m.eta, total: m.total }); break;
      case "done": Object.assign(job, { status: "done", path: m.path, percent: 100, stage: "Finished" }); break;
      case "cancelled": Object.assign(job, { status: "cancelled", stage: "Cancelled" }); break;
      case "error": Object.assign(job, { status: "error", error: m.message }); break;
    }
    broadcast();
    if (job.status !== "running") { port.disconnect(); port = null; }
  });
  port.onDisconnect.addListener(() => {
    if (job && job.status === "running") {
      Object.assign(job, { status: "error", error: nativeError() });
      broadcast();
    }
    port = null;
  });
  port.postMessage({ type: "download", cookies, ...opts });
  return { ok: true };
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  (async () => {
    switch (msg.cmd) {
      case "getJob": return { job };
      case "formats": return getFormats(msg.url);
      case "download": return startDownload(msg.opts);
      case "cancel": port?.postMessage({ type: "cancel" }); return { ok: true };
      case "clear": if (!job || job.status !== "running") job = null; broadcast(); return { ok: true };
      case "reveal":
        chrome.runtime.sendNativeMessage(HOST, { type: "reveal", path: msg.path }, () => void chrome.runtime.lastError);
        return { ok: true };
    }
  })().then(sendResponse);
  return true;
});
