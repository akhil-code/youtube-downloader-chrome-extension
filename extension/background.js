// Holds the native-messaging connection so downloads keep running after the popup closes.
importScripts("shared.js");

const HOST = "com.local.ytdlp_helper";
const NOTIFICATION_ID = "download-result";

let port = null;
let job = null; // { url, title, status, stage, percent, speed, eta, total, path, error, seen }

// Chrome unloads this worker when it is idle, so keep the last job where the next start can find it.
const restored = chrome.storage.session.get("job").then(({ job: saved }) => {
  if (!saved || job) return;
  job = saved;
  if (job.status === "running") Object.assign(job, { status: "error", error: "The download was interrupted." });
});

function publish({ save = true } = {}) {
  if (save) chrome.storage.session.set({ job });
  chrome.runtime.sendMessage({ cmd: "jobUpdate", job }).catch(() => {});
  let text = "", color = "#cc0000";
  if (job?.status === "running" && job.percent != null) text = `${Math.floor(job.percent)}%`;
  else if (job?.seen) text = "";
  else if (job?.status === "done") { text = "✓"; color = "#188038"; }
  else if (job?.status === "error") text = "!";
  chrome.action.setBadgeText({ text });
  chrome.action.setBadgeBackgroundColor({ color });
}

function notifyResult() {
  const done = job.status === "done";
  chrome.notifications.create(NOTIFICATION_ID, {
    type: "basic",
    iconUrl: chrome.runtime.getURL("icons/128.png"),
    title: done ? "Download finished" : "Download failed",
    message: done ? (job.title || job.path) : `${job.title || job.url}\n${job.error}`,
  });
}

// Export YouTube cookies in Netscape format. Only used for videos that need a sign-in.
async function youtubeCookies() {
  const cookies = await chrome.cookies.getAll({ domain: "youtube.com" });
  const lines = ["# Netscape HTTP Cookie File"];
  for (const c of cookies) {
    const domain = c.hostOnly || c.domain.startsWith(".") ? c.domain : "." + c.domain;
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
    return "Helper not installed. Run install.sh in the project folder, then try again.";
  }
  if (/exited/i.test(msg)) return "The helper stopped unexpectedly. Run install.sh again, then retry.";
  return msg || "Could not reach the helper.";
}

function askHelper(msg) {
  return new Promise((resolve) => {
    chrome.runtime.sendNativeMessage(HOST, msg, (resp) => {
      if (chrome.runtime.lastError) resolve({ type: "error", message: nativeError() });
      else resolve(resp);
    });
  });
}

async function getFormats(url) {
  const resp = await askHelper({ type: "formats", url });
  if (resp.type !== "error" || !resp.needsSignIn) return resp;
  const retry = await askHelper({ type: "formats", url, cookies: await youtubeCookies() });
  return { ...retry, signedIn: true };
}

function startDownload(opts) {
  if (job?.status === "running") return { ok: false, error: "A download is already running." };
  job = { url: opts.url, title: opts.title, status: "running", stage: "Starting…", percent: null };
  chrome.notifications.clear(NOTIFICATION_ID);
  publish();
  runDownload(opts, !!opts.signedIn).catch((e) => finish({ status: "error", error: e.message }));
  return { ok: true };
}

function finish(changes) {
  Object.assign(job, changes);
  const old = port;
  port = null;
  old?.disconnect();
  publish();
  if (job.status !== "cancelled") notifyResult();
}

async function runDownload(opts, withCookies) {
  const thisJob = job;
  const request = { ...opts, type: "download" };
  delete request.signedIn;
  if (withCookies) request.cookies = await youtubeCookies();
  if (job !== thisJob || job.status !== "running") return; // cancelled while reading cookies

  const p = port = chrome.runtime.connectNative(HOST);
  p.onMessage.addListener((m) => {
    if (port !== p) return;
    switch (m.type) {
      case "stage":
        Object.assign(job, { stage: m.text, percent: null });
        return publish();
      case "progress":
        Object.assign(job, { stage: m.stage, percent: m.percent, speed: m.speed, eta: m.eta, total: m.total });
        return publish({ save: false });
      case "done": return finish({ status: "done", path: m.path, percent: 100 });
      case "cancelled": return finish({ status: "cancelled" });
      case "error":
        if (m.needsSignIn && !withCookies) {
          port = null;
          p.disconnect();
          Object.assign(job, { stage: "Retrying with your YouTube sign-in…", percent: null });
          publish();
          runDownload(opts, true).catch((e) => finish({ status: "error", error: e.message }));
          return;
        }
        return finish({ status: "error", error: m.message });
    }
  });
  p.onDisconnect.addListener(() => {
    const error = nativeError();
    if (port === p) finish({ status: "error", error });
  });
  p.postMessage(request);
}

function cancelDownload() {
  if (job?.status !== "running") return;
  if (port) port.postMessage({ type: "cancel" });
  else finish({ status: "cancelled" });
}

async function handle(msg) {
  await restored;
  switch (msg.cmd) {
    case "getJob": return { job };
    case "formats": return getFormats(msg.url);
    case "download": return startDownload(msg.opts);
    case "cancel": cancelDownload(); return { ok: true };
    case "seen": // the popup has shown the result, so the badge has done its work
      if (job && job.status !== "running" && !job.seen) { job.seen = true; publish(); }
      return { ok: true };
    case "clear":
      if (job?.status !== "running") { job = null; publish(); }
      return { ok: true };
    case "reveal": return askHelper({ type: "reveal", path: msg.path });
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  handle(msg).then(sendResponse, (e) => sendResponse({ type: "error", message: e.message, ok: false, error: e.message }));
  return true;
});

chrome.notifications.onClicked.addListener(async (id) => {
  if (id !== NOTIFICATION_ID) return;
  chrome.notifications.clear(id);
  await restored;
  if (job?.status === "done" && job.path) askHelper({ type: "reveal", path: job.path });
});
