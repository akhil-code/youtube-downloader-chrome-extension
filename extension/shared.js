// Pure helpers shared by the popup and the background worker.
const YT = {
  // The id of the single video a YouTube URL points to, or "" for home, channel, playlist and other pages.
  videoId(url) {
    let u;
    try { u = new URL(url); } catch { return ""; }
    if (!/^https?:$/.test(u.protocol)) return "";
    const host = u.hostname.replace(/^(www|m|music)\./, "");
    const path = u.pathname.split("/").filter(Boolean);
    let id = "";
    if (host === "youtu.be") id = path[0];
    else if (host === "youtube.com") {
      if (path[0] === "watch") id = u.searchParams.get("v");
      else if (["shorts", "live", "embed", "v"].includes(path[0])) id = path[1];
    }
    return /^[A-Za-z0-9_-]{11}$/.test(id || "") ? id : "";
  },

  // Whether a container can hold these streams. A missing or "best" stream never rules one out,
  // because the helper then picks a stream that fits.
  containerFits(container, vcodec, acodec) {
    const rules = {
      webm: { v: /^(vp0?[89]|av01)/, a: /^(opus|vorbis)/ },
      mov: { v: /^(avc1|h264|hvc1|hev1)/, a: /^(mp4a|aac)/ },
    }[container];
    if (!rules) return true;
    const ok = (codec, re) => !codec || codec === "none" || re.test(codec);
    return ok(vcodec, rules.v) && ok(acodec, rules.a);
  },
};
