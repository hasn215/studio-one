<div align="center">
  <img src="assets/studio_one.png" alt="Studio One" width="92" />
  <h1>Studio One</h1>
  <p><strong>Calm, ultra-user-friendly Game Recorder, Clips Trimmer, 26-Voice Changer, 30-Sound Real Soundboard, Virtual Cam &amp; Live Broadcaster.</strong></p>
  <p>Built to feel effortless — <em>not</em> like an airplane cockpit. <strong>100% Free &amp; Open Source. Zero Python or FFmpeg setup required.</strong></p>

  <p>
    <a href="https://github.com/hasn215/studio-one/releases/latest">
      <img src="https://img.shields.io/github/v/release/hasn215/studio-one?style=for-the-badge&color=f97316&label=Download%20Latest" alt="Latest Release" />
    </a>
    <a href="https://github.com/hasn215/studio-one/releases">
      <img src="https://img.shields.io/github/downloads/hasn215/studio-one/total?style=for-the-badge&color=1f2937&label=Downloads" alt="Total Downloads" />
    </a>
    <a href="https://github.com/hasn215/studio-one/actions/workflows/build-release.yml">
      <img src="https://img.shields.io/github/actions/workflow/status/hasn215/studio-one/build-release.yml?style=for-the-badge&label=CI%20Build" alt="Build Status" />
    </a>
    <a href="LICENSE">
      <img src="https://img.shields.io/github/license/hasn215/studio-one?style=for-the-badge&color=2563eb" alt="MIT License" />
    </a>
  </p>

  <h3>
    <a href="https://github.com/hasn215/studio-one/releases/latest">⬇ Download Studio One for Windows (1-Click Installer)</a>
    &nbsp;&nbsp;•&nbsp;&nbsp;
    <a href="https://github.com/hasn215/studio-one/releases/latest">macOS &amp; Linux</a>
  </h3>

  <br />
  <img src="docs/screenshots/studio-one-tour.gif" alt="Studio One Tour" width="900" />
</div>

---

## ⚡ Download & Install (No Python or FFmpeg Needed)

Everything (Python, FFmpeg, PortAudio, Chromium WebEngine, 30 real sound clips, and Face Tracking) is bundled inside the standalone download — and Studio One includes a built-in **In-App Auto-Updater** so future updates install right from inside the app!

| Platform | Download | How to Run |
| :--- | :--- | :--- |
| **Windows (Recommended)** | [**`Studio-One-Setup.exe`**](https://github.com/hasn215/studio-one/releases/latest) | **1-click installer** — no Admin/UAC required. Adds Start Menu & Desktop shortcuts and clean uninstaller. |
| **Windows (Portable)** | [**`Studio-One-Windows.zip`**](https://github.com/hasn215/studio-one/releases/latest) | Unzip anywhere and double-click `Studio-One.exe`. |
| **macOS (Apple Silicon)** | [**`Studio-One-macOS-arm64.zip`**](https://github.com/hasn215/studio-one/releases/latest) | Unzip and open `Studio-One.app`. |
| **Linux (x86_64)** | [**`Studio-One-Linux-x86_64.tar.gz`**](https://github.com/hasn215/studio-one/releases/latest) | Extract and run `./Studio-One/Studio-One`. |

> **WinGet package manifests** are included in [`packaging/winget/`](packaging/winget/) and generated automatically via [`scripts/generate_winget_manifest.py`](scripts/generate_winget_manifest.py) so `Studio-One-Setup.exe` is ready for `winget` distribution.

---

## ✨ Why Studio One?

- **📡 Rock-Solid Anti-UNSTABLE Live Streaming Engine (`v3.7.0`)** — Eliminates Twitch's *"unstable connection"* warning with **True Strict CBR** (`nal-hrd=cbr`, forced 2-second keyframes, tight VBV buffer across NVENC / AMF / QSV / VideoToolbox / x264), **zero FFmpeg input-probe startup stall**, **50% less pipe traffic via SIMD `YUV420p` (`I420`) with static-frame identity caching**, **`TCP_NODELAY`** + instant FLV flush, **Auto-Reconnect** (up to 10 retries), **Live Stream Health HUD** (real-time bitrate, FPS, STABLE/UNSTABLE badge), **1-Click Upload Speed & Regional Ingest Ping Optimizer**, **Recommended Platform Presets**, and **Twitch Bandwidth Test Mode**.
- **⚡ Windows DXGI GPU Capture (Up to 240 FPS) & Zero-CPU Idle Compositor** — Captures directly from Windows D3D11/DXGI GPU with automatic static-frame caching, lazy Chromium loading, and OpenCL GPU probing.
- **🎮 Fullscreen Global Hotkeys + Soundboard Pad Keys + Floating Corner Toast** — Native Windows `RegisterHotKey` works inside fullscreen games (`Ctrl+F10` Replay, `Ctrl+F9` Record, `Ctrl+F7` Discord Copy, plus custom global keys on any of the 30 Soundboard pads) with click-through HUD notifications.
- **🎛️ True 3-Track Audio Recording + Per-App Audio + 📷 Virtual Camera** — Save **3 separate audio tracks** (*Full Mix*, *Mic & Voice FX*, *Game & Desktop*) inside one `.mp4`/`.mkv`, isolate game audio via Windows WASAPI Process Loopback, and send your scene directly to **Discord, Zoom, or Teams** as a Virtual Camera.
- **⚡ Auto-Game Replay, Hype Markers & 1-Click 9:16 TikTok/Shorts Export** — Automatically starts Replay Buffer when a game launches, auto-marks loud clutch/laugh audio spikes on the timeline (**Jump to Hype**), trims losslessly in ~1 second, and exports vertical **1080×1920 9:16 Shorts/TikToks** with blurred background fill.
- **🌐 Live Chromium Browser Source (Alerts, Chat & Widgets)** — StreamElements, Streamlabs, chat boxes, or 4 built-in transparent HTML/CSS/JS widgets with true alpha transparency, Custom CSS injection, and a live **Interact** window.
- **🔊 30 Real Recorded Soundboard Clips (Zero Synth Beeps)** — 30 loudness-normalized real recordings (*Air Horn, Sad Trombone, Ba Dum Tss, Applause, Crowd Laugh/Ooh/Boo, Crickets, Wrong Buzzer, Cha-Ching, Door Knock, Glass Shatter, Explosion, Wilhelm Scream, Evil Laugh, Police Siren, Vinyl Scratch*, etc.) with categories, search, and custom MP3/WAV support.
- **🎙️ 27-Voice STFT Formant Voice Changer + Auto-Tune + Push-to-Talk** — Phase-vocoder formant-shifted **Woman / Female**, **Man / Deep Male**, **Auto-Tune Vocal**, **Young Girl / Anime**, **Movie Narrator**, **Gigachad Bass**, **2009 Xbox Mic**, **Whisper / ASMR**, **Dark Lord**, and 18 more — auditioned on a **real human voice**.
- **🚀 In-App Auto-Updater & 📋 1-Click Copy for Discord (`Ctrl+F7`)** — Automatically checks GitHub Releases, verifies SHA-256, and installs updates from inside Studio One — plus 1-click Discord compression & clipboard copy.

---

## 📸 Inside Studio One

| Live Studio (Calm, Non-OBS Canvas) | Visual Clips Gallery (Sorted by Game) |
| :---: | :---: |
| ![Live Studio](docs/screenshots/live-studio.png) | ![Clips Gallery](docs/screenshots/clips-gallery.png) |

| 1-Second Lossless Clip Trimmer | 12-Voice Real-Time Voice Changer & DSP |
| :---: | :---: |
| ![Clip Trimmer](docs/screenshots/clip-trimmer.png) | ![Audio & Voice Changer](docs/screenshots/audio-voice.png) |

<details>
<summary><strong>🎚️ See Recording &amp; Quality Settings</strong></summary>
<br />
<img src="docs/screenshots/recording-quality.png" alt="Recording & Quality Settings" width="880" />
</details>

---

## 🛡️ Security, Trust & Windows SmartScreen FAQ

**Why does Windows say *"Windows protected your PC"* on first install?**

Studio One is a **100% free, indie open-source project** and does not pay for a ~$400/year commercial EV code-signing certificate. Windows SmartScreen automatically flags *any* new unsigned `.exe` until enough people install it.

- **How to install:** Click **`More info`** → **`Run anyway`**.
- **100% Transparent Builds:** Every single `.exe`, `.app`, and `.tar.gz` on the Releases page is compiled publicly from this repository's exact source code by [**GitHub Actions**](https://github.com/hasn215/studio-one/actions/workflows/build-release.yml) — never uploaded from a private machine.
- **Verify it yourself:** You can inspect every line of code in this repo, check the public build log for each release, or scan any download on [VirusTotal](https://www.virustotal.com/).

---

## ⌨️ Default Keyboard Shortcuts

All shortcuts can be customized on the **Hotkeys** page:

| Action | Default Shortcut |
| :--- | :--- |
| Save Instant Replay | `Ctrl+F10` |
| Start / Stop Recording | `Ctrl+F9` |
| Copy Last Clip for Discord (`Ctrl+V`) | `Ctrl+F7` |
| Take Screenshot | `Ctrl+F11` |
| Mute / Unmute Audio | `Ctrl+F6` |
| Toggle Voice Changer | `Ctrl+Shift+V` |
| Start / Stop Live Stream | `Ctrl+Shift+S` |
| Toggle Dual Stage | `Ctrl+Shift+M` |
| Trigger Transition | `Ctrl+Space` |
| Undo / Redo Layer Edit | `Ctrl+Z` / `Ctrl+Y` |
| Nudge Selected Layer (1 px / 10 px) | `Arrow Keys` / `Shift + Arrow` |

---

## 🛠️ Building From Source (Developers)

```bash
git clone https://github.com/hasn215/studio-one.git
cd studio-one
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

- Run test suite: `pytest -v`
- Build standalone package locally: `python scripts/build_standalone.py`
- Build Windows 1-click installer (requires [Inno Setup 6](https://jrsoftware.org/isinfo.php)): `iscc installer/studio_one.iss`

---

## 📄 License

MIT License — see [LICENSE](LICENSE). Free forever, open source, and community-driven.
