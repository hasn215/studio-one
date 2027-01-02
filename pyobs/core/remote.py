"""Built-in Wi-Fi Phone/Tablet 'Stream Deck' Web Remote HTTP Server."""

from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Optional

_REMOTE_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no"/>
<title>Studio One v4 — Studio Remote Deck</title>
<style>
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: #0c0f17; color: #e8edf8; padding: 14px; }
  h1 { font-size: 16px; margin: 0 0 12px; display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
  .pill { font-size: 11px; padding: 4px 10px; border-radius: 99px; background: #1c2233; color: #8fa3c8; font-weight: 700; }
  .pill.live { background: #16a34a; color: #fff; }
  .pill.warn { background: #d97706; color: #fff; }
  .pill.rec { background: #dc2626; color: #fff; }
  .sec { margin-bottom: 16px; }
  .sec h2 { font-size: 11px; text-transform: uppercase; letter-spacing: 1px; color: #7f8ea8; margin: 0 0 8px; }
  .grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }
  .grid3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
  button {
    background: #171c2b; color: #eef2ff; border: 1px solid #2b344d; border-radius: 10px;
    padding: 13px 10px; font-size: 13px; font-weight: 600; cursor: pointer; transition: transform .08s, background .15s;
  }
  button:active { transform: scale(0.96); }
  button.active { background: #2563eb; border-color: #60a5fa; color: #fff; }
  button.danger { background: #b91c1c; border-color: #f87171; color: #fff; }
  button.success { background: #15803d; border-color: #4ade80; color: #fff; }
  button.accent { background: #7c3aed; border-color: #a78bfa; color: #fff; }
  #chatbox { background: #111625; border: 1px solid #25304a; border-radius: 10px; padding: 10px; max-height: 165px; overflow-y: auto; font-size: 12px; line-height: 1.45; }
  .cmsg { margin-bottom: 4px; }
</style>
</head>
<body>
  <h1>
    <span>⚡ Studio One v4 Deck</span>
    <span id="badges"><span class="pill" id="b-live">OFFLINE</span> <span class="pill" id="b-rec">IDLE</span></span>
  </h1>

  <div class="sec">
    <h2>Broadcast &amp; Dual Output</h2>
    <div class="grid">
      <button id="btn-rec" onclick="act('toggle_recording')">⏺ Record</button>
      <button id="btn-stream" onclick="act('toggle_streaming')">📡 Go Live</button>
      <button class="accent" onclick="act('save_replay')">⏪ Save Replay</button>
      <button id="btn-vert" onclick="act('toggle_vertical_dual')">📱 Dual 9:16</button>
      <button id="btn-hud" onclick="act('toggle_game_hud')">🎮 Game HUD</button>
      <button onclick="act('toggle_mute_all')">🔇 Mute All</button>
    </div>
  </div>

  <div class="sec">
    <h2>Multi-Action Macros</h2>
    <div class="grid" id="macros"></div>
  </div>

  <div class="sec">
    <h2>Scenes</h2>
    <div class="grid" id="scenes"></div>
  </div>

  <div class="sec">
    <h2>Live Kick / Twitch Chat</h2>
    <div id="chatbox">Waiting for chat messages...</div>
  </div>

  <div class="sec">
    <h2>Voice Changer</h2>
    <div class="grid3" id="voices"></div>
  </div>

  <div class="sec">
    <h2>Soundboard</h2>
    <div class="grid" id="pads"></div>
  </div>

<script>
async function act(action, payload={}) {
  await fetch('/api/action', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({action, ...payload})
  });
  setTimeout(refresh, 120);
}
async function refresh() {
  try {
    const r = await fetch('/api/state');
    const s = await r.json();
    const bl = document.getElementById('b-live');
    if (s.is_streaming) {
      const br = s.stream_bitrate_kbps ? ` ${Math.round(s.stream_bitrate_kbps)}k` : '';
      const hl = s.stream_health || 'LIVE';
      bl.textContent = `LIVE${br} • ${hl}`;
      bl.className = 'pill ' + (hl === 'UNSTABLE' || hl === 'RECONNECTING' ? 'warn' : 'live');
    } else {
      bl.textContent = 'OFFLINE';
      bl.className = 'pill';
    }
    const br = document.getElementById('b-rec');
    br.textContent = s.is_recording ? 'REC' : 'IDLE';
    br.className = 'pill' + (s.is_recording ? ' rec' : '');
    document.getElementById('btn-rec').className = s.is_recording ? 'danger' : '';
    document.getElementById('btn-stream').className = s.is_streaming ? 'success' : '';
    document.getElementById('btn-vert').className = s.is_vertical_active ? 'accent' : '';
    document.getElementById('btn-hud').className = s.game_hud_visible ? 'active' : '';

    function buildBtns(containerId, items, makeBtn) {
      const el = document.getElementById(containerId);
      el.textContent = '';
      for (const item of items) {
        el.appendChild(makeBtn(item));
      }
    }

    buildBtns('macros', s.macros || [], m => {
      const b = document.createElement('button');
      b.style.borderLeft = `4px solid ${m.color || '#53fc18'}`;
      b.textContent = `${m.emoji || '⚡'} ${m.name}`;
      b.addEventListener('click', () => act('run_macro', {id: m.id}));
      return b;
    });

    buildBtns('scenes', s.scenes || [], sc => {
      const b = document.createElement('button');
      if (sc.active) b.className = 'active';
      b.textContent = sc.name;
      b.addEventListener('click', () => act('select_scene', {id: sc.id}));
      return b;
    });

    buildBtns('voices', s.voices || [], v => {
      const b = document.createElement('button');
      if (v.active) b.className = 'accent';
      b.textContent = `${v.emoji} ${v.short}`;
      b.addEventListener('click', () => act('set_voice', {preset: v.id}));
      return b;
    });

    buildBtns('pads', s.pads || [], p => {
      const b = document.createElement('button');
      b.style.borderLeft = `4px solid ${p.color || '#f97316'}`;
      b.textContent = `🔊 ${p.name}`;
      b.addEventListener('click', () => act('trigger_pad', {id: p.id}));
      return b;
    });

    const cb = document.getElementById('chatbox');
    const msgs = s.chat_messages || [];
    if (msgs.length) {
      cb.textContent = '';
      for (const m of msgs.slice(-12)) {
        const div = document.createElement('div');
        div.className = 'cmsg';
        const u = document.createElement('b');
        u.style.color = m.color || '#53fc18';
        u.textContent = `${m.user}: `;
        div.appendChild(u);
        div.appendChild(document.createTextNode(m.text));
        cb.appendChild(div);
      }
      cb.scrollTop = cb.scrollHeight;
    }
  } catch (e) {}
}
refresh();
setInterval(refresh, 1500);
</script>
</body>
</html>
"""


def get_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


class RemoteDeckServer:
    """Runs a local HTTP server for phone/tablet touch control of the studio."""

    def __init__(
        self,
        get_state: Callable[[], Dict[str, Any]],
        dispatch_action: Callable[[str, Dict[str, Any]], None],
        port: int = 8765,
    ):
        self._get_state = get_state
        self._dispatch = dispatch_action
        self.port = int(port)
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def is_running(self) -> bool:
        return self._httpd is not None

    @property
    def url(self) -> str:
        return f"http://{get_local_ip()}:{self.port}"

    def start(self) -> str:
        if self._httpd is not None:
            return self.url

        get_state_fn = self._get_state
        dispatch_fn = self._dispatch

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_GET(self):
                if self.path in ("/", "/index.html"):
                    body = _REMOTE_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/api/state":
                    body = json.dumps(get_state_fn()).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self):
                if self.path == "/api/action":
                    try:
                        length = int(self.headers.get("Content-Length", "0"))
                        if length < 0 or length > 65536:
                            raise ValueError("Payload too large")
                        raw = self.rfile.read(length) if length > 0 else b"{}"
                        data = json.loads(raw.decode("utf-8"))
                        action = str(data.get("action", ""))
                        if action:
                            dispatch_fn(action, data)
                        resp = b'{"ok":true}'
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(resp)))
                        self.end_headers()
                        self.wfile.write(resp)
                    except Exception as exc:
                        err_body = str(exc).encode("utf-8")
                        self.send_response(400)
                        self.send_header("Content-Length", str(len(err_body)))
                        self.end_headers()
                        self.wfile.write(err_body)
                else:
                    self.send_response(404)
                    self.end_headers()

        self._httpd = ThreadingHTTPServer(("0.0.0.0", self.port), _Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
            self._thread = None
