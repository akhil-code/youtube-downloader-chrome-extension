# YT Local Downloader

A Chrome extension for macOS that downloads YouTube videos to your Mac with [`yt-dlp`](https://github.com/yt-dlp/yt-dlp). You pick the exact video and audio streams, the output format and the folder. The download runs on your own computer, with no third-party download service in between.

The extension needs a small helper program on your Mac, so loading it in Chrome is not enough by itself. `install.sh` sets the helper up, and you then load the extension by hand. Follow both [setup steps](#setup).

## Features

- Lists every video and audio format YouTube offers for a video, with resolution, frame rate, codec, bitrate and size where known.
- Downloads video with audio, video only, or audio only.
- Saves video as mp4, mkv, webm, mov or the original container.
- Converts audio-only downloads to mp3, m4a, opus, wav or flac, or keeps the original.
- Saves to any folder you choose, and remembers the folder and format choices.
- Shows progress, speed and time left. Downloads continue when the popup is closed, with the percentage on the extension icon.
- Notifies you when a download finishes or fails.
- Lets you cancel a download, or show the finished file in Finder. Cancelled and failed downloads leave no partial files.
- Uses your YouTube sign-in only for videos that need it, such as age-restricted or members-only ones your account can watch.

## Requirements

- macOS. The installer and "Show in Finder" are Mac-only; Windows and Linux are not supported.
- Google Chrome (including Beta and Canary), Chromium, Brave or Microsoft Edge.
- [Homebrew](https://brew.sh). The installer uses it to add any of these tools you don't have yet:

| Tool | Used for |
| --- | --- |
| `python3` (3.8 or newer) | Running the helper |
| `yt-dlp` | Reading formats and downloading |
| `ffmpeg` | Merging video with audio, and converting files |
| `deno` | JavaScript runtime yt-dlp uses for YouTube |

## Setup

Before you start, install [Homebrew](https://brew.sh) if you don't have it, and open your browser at least once.

### 1. Run the installer

Open Terminal and paste:

```bash
git clone https://github.com/akhil-code/youtube-downloader-chrome-extension.git ~/youtube-downloader-chrome-extension
bash ~/youtube-downloader-chrome-extension/install.sh
```

The first line downloads the project to your home folder. To keep it elsewhere, change the path in both lines, but choose a permanent place, because the browser and the helper both run from this folder.

The installer adds missing tools with Homebrew, registers the helper with each supported browser it finds, and checks that the helper works. It does not use `sudo`, and it is safe to run again.

**Without git:** on the GitHub page, click **Code**, then **Download ZIP**. Unzip it, move the folder somewhere permanent, type `bash ` in Terminal (with the space), drag `install.sh` onto the Terminal window and press Return.

### 2. Load the extension

1. Open `chrome://extensions`.
2. Turn on **Developer mode**.
3. Click **Load unpacked** and select the `extension/` folder inside the project, not the project folder itself.
4. Check that the extension ID is `bdjlhcnoemhephcmfoepdnokdllddedk`. The helper only accepts this ID.

Then open a YouTube video and click the extension icon. Pin the extension to the toolbar if you want to see its progress badge. If the popup says the helper is not installed, restart the browser once.

## Usage

1. Open a YouTube video and click the extension icon. Formats load automatically. You can also paste a YouTube URL into the popup and click **Get formats**.
2. Choose the video and audio. Pick **None** for one of them to download only the other.
3. Choose the container or audio file type, and the save folder (default `~/Downloads`).
4. Click **Download**.

Files are named `Title [video id] 1080p.ext`, without the resolution for audio. If that name is taken, a number is added, so existing files are never replaced. One download runs at a time. Links to a video inside a playlist download only that video; channel, playlist and home pages are not supported.

Containers that can't hold the streams you picked are turned off in the list. mp4 and mkv accept everything YouTube offers. Keep the browser open until the download finishes, because quitting it cancels the download.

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
| `extension/shared.js` | Link and container checks |
| `extension/background.js` | Cookie export, helper connection, job state, icon badge and notifications |
| `host/ytdlp_host.py` | The helper that runs `yt-dlp` |
| `host/run_host.sh` | Launcher created by `install.sh` with paths for your Mac; not in the repository |
| `install.sh`, `uninstall.sh` | Set up and remove the helper |
| `tests/` | Automated tests |

## Permissions and privacy

| Permission | Why |
| --- | --- |
| `nativeMessaging` | Talk to the helper |
| `cookies` and access to `youtube.com` | Pass your YouTube sign-in to `yt-dlp` for videos that need it |
| `activeTab` | Read the current tab's URL |
| `storage` | Remember your folder and format choices, and the last result |
| `notifications` | Tell you when a download finishes or fails |

Videos are first requested without your account. Only if YouTube asks for a sign-in does the extension try again with your `youtube.com` cookies, and the popup tells you when it does. The helper writes them to a temporary file that only your user account can read, gives that file to `yt-dlp`, and deletes it when the run ends, is cancelled or the browser quits. If the helper is killed outright, for example by a power cut, the file is deleted the next time the helper starts. The extension sends your cookies nowhere else.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| "Helper not installed" | Run `install.sh`, then restart the browser. Check the extension ID matches the one above. |
| It stopped after you moved or renamed the folder | Run `install.sh` again and reload the extension from its new location. |
| You installed another supported browser | Run `install.sh` again, then load the extension there. |
| Formats fail to load, or downloads that used to work now fail | Run `brew upgrade yt-dlp deno`. YouTube changes often, and a newer `yt-dlp` usually fixes it. |
| Merging or converting fails | Run `install.sh` to check `ffmpeg`, or try `mkv`. |
| The file won't play in QuickTime | It may not support the codecs. Pick an `avc1` video and an `mp4a` audio format, or use a player such as VLC. |
| No notifications | Allow your browser under System Settings > Notifications. |
| A restricted video fails | Check that you are signed in to YouTube in the same browser profile and can play the video there. |

## Updating

```bash
cd ~/youtube-downloader-chrome-extension
git pull
bash install.sh
```

Then click the reload icon on the extension's card in `chrome://extensions`.

## Uninstalling

```bash
bash ~/youtube-downloader-chrome-extension/uninstall.sh
```

Then remove the extension in `chrome://extensions` and delete the project folder. The Homebrew tools stay installed.

## Development

The tests need no network and no extra packages:

```bash
python3 -m unittest discover tests
node --test
```

## Responsible use

Download only videos you own or have permission to download, and follow YouTube's Terms of Service and the copyright law where you live.
