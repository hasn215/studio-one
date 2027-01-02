"""Live Kick (Pusher WSS) & Twitch (IRC) Chat Client, Shared Chat Bus, and Chat-Triggered Soundboard."""

from __future__ import annotations

import base64
import json
import os
import random
import re
import socket
import ssl
import struct
import threading
import time
import urllib.request
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Deque, Dict, List, Optional


_USER_COLORS = [
    "#53fc18", "#38bdf8", "#f97316", "#a78bfa",
    "#fbbf24", "#fb7185", "#34d399", "#60a5fa",
]

_DEMO_MESSAGES = [
    ("KickLegend", "W stream!! Quality is SO crisp 🔥", "#53fc18", "SUB"),
    ("SaudGamer", "No lag at all! What bitrate is this?!", "#38bdf8", "VIP"),
    ("ProClipper", "INSANE clutch!! !horn", "#f97316", ""),
    ("NightOwl", "Hype!! Drop a !gg in chat!", "#a78bfa", "MOD"),
    ("TurboFPS", "Studio One v4 looking clean 👀", "#fbbf24", ""),
    ("ShadowKSA", "Yo that voice changer was hilarious 😂 !laugh", "#34d399", "SUB"),
]


@dataclass
class ChatMessage:
    platform: str
    user: str
    text: str
    color: str = "#53fc18"
    badge: str = ""
    timestamp: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "platform": self.platform,
            "user": self.user,
            "text": self.text,
            "color": self.color,
            "badge": self.badge,
            "timestamp": self.timestamp,
        }


def parse_twitch_irc_line(line: str) -> Optional[ChatMessage]:
    """Parse a standard Twitch IRC PRIVMSG line into a ChatMessage."""
    if " PRIVMSG #" not in line:
        return None
    m = re.match(r"^:([^!]+)![^\s]+ PRIVMSG #[^\s]+ :(.*)$", line.strip())
    if not m:
        return None
    user, text = m.group(1), m.group(2).strip()
    if not text:
        return None
    color = _USER_COLORS[abs(hash(user)) % len(_USER_COLORS)]
    return ChatMessage(platform="twitch", user=user, text=text, color=color, timestamp=time.time())


def parse_kick_pusher_event(raw_json: str) -> Optional[ChatMessage]:
    """Parse a Kick Pusher WebSocket JSON payload (App\\Events\\ChatMessageEvent) into ChatMessage."""
    try:
        outer = json.loads(raw_json)
    except Exception:
        return None
    event = str(outer.get("event", ""))
    if "ChatMessageEvent" not in event:
        return None
    data = outer.get("data", {})
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except Exception:
            return None
    if not isinstance(data, dict):
        return None
    content = str(data.get("content", "")).strip()
    if not content:
        return None
    sender = data.get("sender") or {}
    user = str(sender.get("username") or "KickViewer")
    ident = sender.get("identity") or {}
    color = str(ident.get("color") or _USER_COLORS[abs(hash(user)) % len(_USER_COLORS)])
    badges = ident.get("badges") or []
    badge = ""
    if badges and isinstance(badges, list) and isinstance(badges[0], dict):
        badge = str(badges[0].get("type", "")).upper()[:4]
    return ChatMessage(platform="kick", user=user, text=content, color=color, badge=badge, timestamp=time.time())


class _SimpleWSSClient:
    """Minimal pure-stdlib RFC 6455 TLS WebSocket client (zero external dependency for PyInstaller)."""

    def __init__(self, host: str, path: str, port: int = 443, timeout: float = 8.0):
        self.host = host
        self.path = path
        self.port = port
        self.timeout = timeout
        self._sock: Optional[ssl.SSLSocket] = None

    def connect(self) -> None:
        raw = socket.create_connection((self.host, self.port), timeout=self.timeout)
        ctx = ssl.create_default_context()
        sock = ctx.wrap_socket(raw, server_hostname=self.host)
        sock.settimeout(self.timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req.encode("ascii"))
        resp = b""
        while b"\r\n\r\n" not in resp and len(resp) < 8192:
            chunk = sock.recv(1024)
            if not chunk:
                break
            resp += chunk
        if b"101" not in resp.split(b"\r\n", 1)[0]:
            sock.close()
            raise RuntimeError("WebSocket handshake rejected")
        sock.settimeout(1.5)
        self._sock = sock

    def send_text(self, text: str) -> None:
        if self._sock is None:
            return
        payload = text.encode("utf-8")
        mask = os.urandom(4)
        header = bytearray([0x81])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack("!H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack("!Q", n)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self._sock.sendall(bytes(header) + masked)

    def _recv_exact(self, n: int) -> bytes:
        assert self._sock is not None
        buf = bytearray()
        while len(buf) < n:
            chunk = self._sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("WebSocket closed")
            buf += chunk
        return bytes(buf)

    def recv_text(self) -> Optional[str]:
        if self._sock is None:
            return None
        try:
            hdr = self._recv_exact(2)
        except socket.timeout:
            return None
        opcode = hdr[0] & 0x0F
        masked = bool(hdr[1] & 0x80)
        length = hdr[1] & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._recv_exact(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._recv_exact(8))[0]
        mask_key = self._recv_exact(4) if masked else b""
        payload = self._recv_exact(length) if length > 0 else b""
        if masked:
            payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
        if opcode == 0x8:
            raise ConnectionError("WebSocket close frame")
        if opcode == 0x9:  # Ping -> send Pong
            self._sock.sendall(b"\x8A\x80" + os.urandom(4))
            return None
        if opcode == 0x1:
            return payload.decode("utf-8", errors="replace")
        return None

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None


class LiveChatManager:
    """Connects to Kick or Twitch live chat and broadcasts messages to overlays, HUD, plugins & soundboard."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._messages: Deque[ChatMessage] = deque(maxlen=120)
        self._listeners: List[Callable[[ChatMessage], None]] = []
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.platform: str = "kick"
        self.channel: str = ""
        self.connected: bool = False
        self.status: str = "Disconnected"
        self._demo_idx: int = 0
        self._seq: int = 0

    @property
    def sequence(self) -> int:
        return self._seq

    def add_listener(self, cb: Callable[[ChatMessage], None]) -> None:
        with self._lock:
            if cb not in self._listeners:
                self._listeners.append(cb)

    def remove_listener(self, cb: Callable[[ChatMessage], None]) -> None:
        with self._lock:
            if cb in self._listeners:
                self._listeners.remove(cb)

    def get_recent_messages(self, limit: int = 20) -> List[ChatMessage]:
        with self._lock:
            return list(self._messages)[-max(1, limit) :]

    def push_message(
        self,
        user: str,
        text: str,
        platform: str = "kick",
        color: str = "",
        badge: str = "",
    ) -> ChatMessage:
        msg = ChatMessage(
            platform=platform,
            user=str(user or "Viewer"),
            text=str(text or "").strip(),
            color=color or _USER_COLORS[abs(hash(user)) % len(_USER_COLORS)],
            badge=badge,
            timestamp=time.time(),
        )
        with self._lock:
            self._messages.append(msg)
            self._seq += 1
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(msg)
            except Exception:
                pass
        return msg

    def push_demo_message(self) -> ChatMessage:
        user, text, color, badge = _DEMO_MESSAGES[self._demo_idx % len(_DEMO_MESSAGES)]
        self._demo_idx += 1
        return self.push_message(user=user, text=text, platform=self.platform or "kick", color=color, badge=badge)

    def connect(self, platform: str, channel: str) -> None:
        self.disconnect()
        plat = (platform or "kick").strip().lower()
        chan = (channel or "").strip().lstrip("@#").lower()
        self.platform = plat
        self.channel = chan
        if not chan:
            self.status = "Enter a channel name"
            return
        self._stop_event.clear()
        self.status = f"Connecting to {plat.title()} #{chan}..."
        target = self._run_twitch if plat == "twitch" else self._run_kick
        self._thread = threading.Thread(target=target, args=(chan,), daemon=True)
        self._thread.start()

    def disconnect(self) -> None:
        self._stop_event.set()
        self.connected = False
        t = self._thread
        self._thread = None
        if t is not None and t.is_alive():
            t.join(timeout=2.0)
        self.status = "Disconnected"

    def _run_twitch(self, channel: str) -> None:
        sock: Optional[socket.socket] = None
        try:
            sock = socket.create_connection(("irc.chat.twitch.tv", 6667), timeout=8.0)
            sock.settimeout(1.5)
            nick = f"justinfan{random.randint(10000, 99999)}"
            sock.sendall(f"PASS SCHMOOPIIE\r\nNICK {nick}\r\nJOIN #{channel}\r\n".encode("utf-8"))
            self.connected = True
            self.status = f"Connected to Twitch #{channel}"
            buf = ""
            while not self._stop_event.is_set():
                try:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk.decode("utf-8", errors="replace")
                    while "\r\n" in buf:
                        line, buf = buf.split("\r\n", 1)
                        if line.startswith("PING"):
                            sock.sendall(line.replace("PING", "PONG", 1).encode("utf-8") + b"\r\n")
                        else:
                            msg = parse_twitch_irc_line(line)
                            if msg is not None:
                                self.push_message(msg.user, msg.text, "twitch", msg.color, msg.badge)
                except socket.timeout:
                    continue
        except Exception as exc:
            self.status = f"Twitch chat error: {exc}"
        finally:
            self.connected = False
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass

    def _resolve_kick_chatroom_id(self, channel: str) -> Optional[int]:
        if channel.isdigit():
            return int(channel)
        req = urllib.request.Request(
            f"https://kick.com/api/v2/channels/{channel}",
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) StudioOne/4.0"},
        )
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        cr = data.get("chatroom") or {}
        cid = cr.get("id")
        return int(cid) if cid is not None else None

    def _run_kick(self, channel: str) -> None:
        ws: Optional[_SimpleWSSClient] = None
        try:
            chatroom_id = self._resolve_kick_chatroom_id(channel)
            if not chatroom_id:
                self.status = f"Kick channel '{channel}' not found (or pass numeric chatroom ID)"
                return
            ws = _SimpleWSSClient(
                "ws-us2.pusher.com",
                "/app/32cbd69e4b950bf97679?protocol=7&client=js&version=8.4.0-rc2&flash=false",
                port=443,
            )
            ws.connect()
            ws.send_text(
                json.dumps(
                    {
                        "event": "pusher:subscribe",
                        "data": {"auth": "", "channel": f"chatrooms.{chatroom_id}.v2"},
                    }
                )
            )
            self.connected = True
            self.status = f"Connected to Kick #{channel} (room {chatroom_id})"
            last_ping = time.perf_counter()
            while not self._stop_event.is_set():
                txt = ws.recv_text()
                if txt:
                    msg = parse_kick_pusher_event(txt)
                    if msg is not None:
                        self.push_message(msg.user, msg.text, "kick", msg.color, msg.badge)
                if time.perf_counter() - last_ping > 45.0:
                    ws.send_text(json.dumps({"event": "pusher:ping", "data": {}}))
                    last_ping = time.perf_counter()
        except Exception as exc:
            self.status = f"Kick chat: {exc}"
        finally:
            self.connected = False
            if ws is not None:
                ws.close()


_GLOBAL_CHAT: Optional[LiveChatManager] = None


def get_live_chat_bus() -> LiveChatManager:
    global _GLOBAL_CHAT
    if _GLOBAL_CHAT is None:
        _GLOBAL_CHAT = LiveChatManager()
    return _GLOBAL_CHAT
