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

## ✨ Why Studio One v4.0?

- **🧩 User-Installable Plugin & Extension System (`NEW in v4.0`)** — Install community or custom streaming & app plugins directly from **`.s1plugin`**, **`.zip`**, **`.py`**, or an **HTTPS URL** right inside the **`🧩 Plugins & Packs`** tab! Includes real-time hooks (`process_video_frame`, `process_audio_block`, `on_chat_message`, `on_scene_change`, `on_stream_start`, `on_stream_stop`), **3 built-in starter plugins** (*Stream Badge & Live Clock*, *Kick/Twitch Chat Command Bot*, *Live Follower/Win Goal Bar*), and a **1-Click Create Plugin Template** generator.
- **💬 Live Kick & Twitch Chat + Single-Monitor Click-Through Game HUD (`NEW in v4.0`)** — Connect directly to **Kick** (Pusher WebSocket) or **Twitch** (IRC) with zero login friction. Read chat on an **Always-On-Top Click-Through Game HUD** (with live Stream Health & Mic status), drop a transparent **On-Screen Chat Source** onto your canvas, and let viewers trigger Soundboard clips via chat commands (`!horn`, `!gg`, `!bruh`, `!clip`).
- **📱 Dual Canvas: Simultaneous 16:9 + Vertical 9:16 Recording & Live Streaming (`NEW in v4.0`)** — Record or multistream **16:9 Kick/YouTube** and **1080×1920 Vertical 9:16 TikTok/Shorts** at the same time (*Split-Cam* facecam-over-gameplay or *Blurred Background Fill*), plus optional **Auto-9:16 Instant Replay** export.
- **🧠 Broadcast AI Spectral Noise Suppression & Smart Auto-Ducking (`NEW in v4.0`)** — Real-time adaptive Wiener STFT spectral denoiser strips PC fan/AC/keyboard noise in `< 1 ms`, while **Smart Auto-Ducking** smoothly dips game & desktop audio whenever you speak on your mic.
- **🎨 5 Complete 1-Click 4-Scene Animated Stream Packs + Stingers + Live WASD Input Overlay (`NEW in v4.0`)** — Instantly load *Kick Acid Green*, *Cyber Neon*, *Esports Gold*, *Minimal Clean Pro*, or *Retro Synthwave* (4 scenes each), switch scenes with vectorized **Diagonal Motion Stingers**, and show live **Keyboard & Mouse Input (WASD/Space/Shift/LMB/RMB)** on stream.
- **⚡ Multi-Action Macros (Built-In Stream Deck) + `.s1pack` Backup + Auto Scene Switcher + Phone Remote v2 (`NEW in v4.0`)** — Chain scene switches, voice FX, soundboard hits, and instant replays into 1 button; back up or share your entire studio safely as a **`.s1pack`** (private stream keys are stripped automatically!); auto-switch scenes when games launch; and control macros, 9:16 Dual Canvas, Game HUD, and live chat from your phone.
- **🎬 Clips Studio v2: Auto-Montage Maker, TikTok Captions & PNG Thumbnails (`NEW in v4.0`)** — Stitch multiple clips into a 1-click highlight **Montage**, burn bold **TikTok/Shorts caption banners** onto clips, and export crisp **PNG YouTube/Kick thumbnails** with stylized titles.
- **🌍 Bilingual English + Arabic (`العربية` RTL) UI (`NEW in v4.0`)** — Switch instantly between English (LTR) and Arabic (RTL) inside Settings.
- **📡 Rock-Solid Anti-UNSTABLE Live Streaming for Kick, Twitch & YouTube** — Built to Kick's official Amazon IVS spec (**H.264 `main` profile**, **0 B-frames**, **Strict CBR** `nal-hrd=cbr`, locked **2-second keyframes**, `rtmps://...:443/app` auto-normalization across NVENC / AMF / QSV / VideoToolbox / x264), **zero FFmpeg input-probe startup stall**, **50% less pipe traffic via SIMD `YUV420p`**, **`TCP_NODELAY`**, **Auto-Reconnect**, **Live Stream Health HUD**, and **1-Click Upload Speed & Ingest Ping Optimizer**.
- **⚡ Windows DXGI GPU Capture (Up to 240 FPS), Global Hotkeys, 3-Track Audio, Virtual Cam, 30 Real Sounds & 27-Voice STFT Changer** — Everything bundled with zero Python/FFmpeg setup and a built-in **In-App Auto-Updater**.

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
