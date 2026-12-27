# Installio

A Windows app that downloads videos and songs from links, splits long videos into clips, and edits sound. It runs on your own PC.

<img src="ui/logo.svg" alt="Installio logo" width="96">

## What it does

- **Watch:** after pasting a link, press **Watch** on the picture to play the post without saving it. YouTube plays at up to 720p.
- **Download:** YouTube, Instagram, TikTok, X, Facebook, Pinterest and Spotify links (Spotify songs come from the matching song on YouTube).
- **Audio tools:** trim, split voice and background, speed, pitch, fades and effects, from a link or a file. Drag on the strip under the waveform to give one part of the song its own sound. Smooth in and Smooth out set how gradually it blends. The loop button repeats the selection or the picked part.
- **Clips:** open a long video, then choose **Automatic** or **By hand**. By hand, you mark where each clip starts and ends (I and O keys). Automatic makes every shot its own clip. Tick the ones you want and save them, cut on the exact frame, to the `Clips` folder. **Cuts** sets how small a change counts as a cut. Clips are H.264 with a steady frame rate, for CapCut and After Effects. Slow fades between shots can be missed; split those by hand.
- **Phone:** share a post on your phone, pick **Video to PC** or **Audio to PC**, and it downloads here. Links sent while the app is closed wait until you open it.

## What you need

- Windows 10 or 11
- [uv](https://docs.astral.sh/uv/), which sets up Python 3.12 for you
- [FFmpeg](https://ffmpeg.org/) and [Node.js](https://nodejs.org/)
- Several GB of free space. The setup includes PyTorch, which is large.
- An NVIDIA graphics card is best for splitting voice from background. Without one, expect it to be much slower.

## Install

Open PowerShell and install the tools you don't have yet:

```powershell
winget install astral-sh.uv
winget install Gyan.FFmpeg
winget install OpenJS.NodeJS.LTS
```

Close PowerShell and open it again. Download this repository (**Code > Download ZIP**, then unzip it) and put the folder where you want to keep it. Open PowerShell in that folder and run:

```powershell
$env:UV_PROJECT_ENVIRONMENT="$HOME\.multi-downloader\venv"
uv sync
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

This puts Installio on your desktop and in the Start menu. If you move the folder, run `install.ps1` again.

The first time you split voice and background, the app downloads an AI model of about 640 MB. It is not part of this repository.

## Use

Open **Installio** from the desktop or Start menu, or double-click `Installio.cmd`.

Files save to `Videos\Multi downloader` unless you change the folder in the app. The folders inside it show up as buttons. Add, rename or delete them in Windows and the app follows.

The **Phone** feature needs your own free Discord bot. The app shows you the steps.

## Where your data is kept

The Python environment, the queue and the phone settings are in `%USERPROFILE%\.multi-downloader`. Your phone keys are encrypted for your Windows account.

## If a site stops working

Update the downloader from this folder:

```powershell
$env:UV_PROJECT_ENVIRONMENT="$HOME\.multi-downloader\venv"
uv sync --upgrade-package yt-dlp --upgrade-package yt-dlp-ejs
```

TikTok links only work where TikTok is available. In India and other places that block it, the app says so.

## Tests

```powershell
& "$HOME\.multi-downloader\venv\Scripts\python.exe" -m pytest tests
```

## Please note

Only download things you own or have permission to save, and follow each site's rules. Installio is not connected to any of the sites it supports.

## Support

If Installio helps you, you can [buy me a coffee](https://buymeacoffee.com/forox1).

## Credits

Built with [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org/), [python-audio-separator](https://github.com/nomadkaraoke/python-audio-separator), [pywebview](https://pywebview.flowrl.com/) and [ytmusicapi](https://github.com/sigma67/ytmusicapi). The QR code library [segno](https://github.com/heuer/segno) is included in `vendor` under its own BSD license.

## License

[MIT](LICENSE). The bundled `segno` library keeps its own BSD license.
