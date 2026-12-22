// Run with: node --test
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "..", "extension", "shared.js"), "utf8");
const YT = new Function(`${source}; return YT;`)();

test("videoId finds single videos", () => {
  for (const url of [
    "https://www.youtube.com/watch?v=abcdefghijk&list=PL1",
    "https://youtu.be/abcdefghijk?t=5",
    "https://m.youtube.com/shorts/abcdefghijk",
    "https://music.youtube.com/watch?v=abcdefghijk",
    "https://www.youtube.com/live/abcdefghijk",
  ]) assert.equal(YT.videoId(url), "abcdefghijk", url);
});

test("videoId rejects everything else", () => {
  for (const url of [
    "", "abc", "https://www.youtube.com/", "https://www.youtube.com/@someone", "https://www.youtube.com/watch",
    "https://www.youtube.com/playlist?list=PL1", "https://example.com/watch?v=abcdefghijk",
    "https://notyoutube.com/watch?v=abcdefghijk", "javascript://youtube.com/watch?v=abcdefghijk",
  ]) assert.equal(YT.videoId(url), "", url);
});

test("containerFits", () => {
  assert.equal(YT.containerFits("webm", "avc1.4d401e", "opus"), false);
  assert.equal(YT.containerFits("webm", "vp9", "mp4a.40.2"), false);
  assert.equal(YT.containerFits("webm", "vp09.00.50.08", "opus"), true);
  assert.equal(YT.containerFits("webm", "av01.0.08M.08", undefined), true);
  assert.equal(YT.containerFits("mov", "vp9", "opus"), false);
  assert.equal(YT.containerFits("mov", "avc1.4d401e", "mp4a.40.2"), true);
  for (const c of ["mp4", "mkv", ""]) assert.equal(YT.containerFits(c, "vp9", "opus"), true);
});
