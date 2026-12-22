# YT Local Downloader

A Chrome extension for macOS that downloads YouTube videos to your Mac with [`yt-dlp`](https://github.com/yt-dlp/yt-dlp). You pick the exact video and audio streams, the output format and the folder. The download runs on your own computer, with no third-party download service in between.

The extension needs a small helper program on your Mac, so loading it in Chrome is not enough by itself. Follow all of the [setup steps](#setup).

## Features

- Lists every video and audio format YouTube offers for a video, with resolution, frame rate, codec, bitrate and size where known.
- Downloads video with audio, video only, or audio only.
- Saves video as mp4, mkv, webm, mov or the original container.
- Converts audio-only downloads to mp3, m4a, opus, wav or flac, or keeps the original.
- Saves to any folder you choose, and remembers the folder and format choices.
- Shows progress, speed and time left. Downloads continue when the popup is closed, with the percentage on the extension icon.
- Lets you cancel a download, or show the finished file in Finder.
- Uses your YouTube sign-in, so videos your account can watch, such as age-restricted or members-only ones, can work too.

## Requirements

- macOS. The installer and "Show in Finder" are Mac-only; Windows and Linux are not supported.
- Google Chrome (including Beta and Canary), Chromium, Brave or Microsoft Edge.
- [Homebrew](https://brew.sh), to install the tools below.

| Tool | Used for |
| --- | --- |
| `python3` | Running the helper |
| `yt-dlp` | Reading formats and downloading |
| `ffmpeg` | Merging video with audio, and converting files |
| `deno` | JavaScript runtime yt-dlp uses for YouTube |

## Setup

1. **Install the tools.**

   ```bash
   brew install python yt-dlp ffmpeg deno
   ```

2. **Get the code.** Put it somewhere permanent, because Chrome and the helper both run from this folder.

   ```bash
   git clone https://github.com/akhil-code/youtube-downloader-chrome-extension.git
   cd youtube-downloader-chrome-extension
   ```

3. **Register the helper.** Open your browser at least once first, so that its profile folder exists.

   ```bash
   ./install.sh
   ```

   This creates `host/run_host.sh` and registers the helper with each supported browser it finds. It does not need `sudo`.

4. **Load the extension.**
   1. Open `chrome://extensions`.
   2. Turn on **Developer mode**.
   3. Click **Load unpacked** and select the `extension/` folder inside this project, not the project folder itself.
   4. Check that the extension ID is `bdjlhcnoemhephcmfoepdnokdllddedk`. The helper only accepts this ID.

5. **Restart the browser** so it picks up the helper. Pin the extension to the toolbar if you want to see its progress badge.

## Usage

1. Open a YouTube video and click the extension icon. Formats load automatically. You can also paste a YouTube URL into the popup and click **Get formats**.
2. Choose the video and audio. Pick **None** for one of them to download only the other.
3. Choose the container or audio file type, and the save folder (default `~/Downloads`).
4. Click **Download**.

Files are named `Title [video id].ext`. One download runs at a time, and playlist links download only the single video. Keep the browser open until the download finishes, because quitting it cancels the download.

## How it works

```
popup  <->  background service worker  <->  ytdlp_host.py  ->  yt-dlp / ffmpeg
            (Chrome native messaging)
```

The popup sends your choices to the background service worker, which holds the connection to the helper. Chrome starts the helper through its native messaging feature. The helper runs `yt-dlp` and sends progress back.

| Path | Purpose |
| --- | --- |
| `extension/manifest.json` | Extension settings (Manifest V3), including the key that fixes the extension ID |
| `extension/popup.html`, `popup.css`, `popup.js` | The popup |
| `extension/background.js` | Cookie export, helper connection, job state and icon badge |
| `host/ytdlp_host.py` | The helper that runs `yt-dlp` |
| `host/run_host.sh` | Launcher created by `install.sh` with paths for your Mac; not in the repository |
| `install.sh` | Creates the launcher and registers the helper |

## Permissions and privacy

| Permission | Why |
| --- | --- |
| `nativeMessaging` | Talk to the helper |
| `cookies` and access to `youtube.com` | Pass your YouTube sign-in to `yt-dlp` |
| `activeTab` | Read the current tab's URL |
| `storage` | Remember your folder and format choices |

Each time you load formats or start a download, the extension passes your `youtube.com` cookies to the helper. The helper writes them to a temporary file that only your user account can read, gives that file to `yt-dlp`, and deletes it when the run ends. If you quit the browser during a download, or the helper is stopped abruptly, the file (named `ytdl-cookies-*.txt`) can be left in the macOS temporary folder. The extension sends your cookies nowhere else.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| "Helper not installed" | Run `./install.sh`, then restart the browser. Check the extension ID matches the one above. |
| It stopped after you moved or renamed the folder | Run `./install.sh` again and reload the extension from its new location. |
| You installed another supported browser | Run `./install.sh` again, then load the extension there. |
| Formats fail to load, or downloads that used to work now fail | Run `brew upgrade yt-dlp deno`. YouTube changes often, and a newer `yt-dlp` usually fixes it. |
| Merging or converting fails | Check that `ffmpeg` is installed. If it is, try `mkv`, which accepts most codec combinations. |
| A restricted video fails | Check that you are signed in to YouTube in the same browser profile and can play the video there. |

## Updating

```bash
git pull
./install.sh
```

Then click the reload icon on the extension's card in `chrome://extensions`.

## Uninstalling

Remove the extension in `chrome://extensions`, then delete the helper registration. For Google Chrome:

```bash
rm "$HOME/Library/Application Support/Google/Chrome/NativeMessagingHosts/com.local.ytdlp_helper.json"
```

Other browsers keep the same file in the `NativeMessagingHosts` folder of their own profile directory. After that, delete the project folder.

## Responsible use

Download only videos you own or have permission to download, and follow YouTube's Terms of Service and the copyright law where you live.
