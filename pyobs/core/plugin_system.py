"""Studio One v4.0.0 Plugin & Extension System (installable .s1plugin / .zip / .py plugins + built-in starter plugins)."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import threading
import time
import urllib.request
import zipfile
from dataclasses import dataclass, field, asdict
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np


def default_plugins_dir() -> str:
    base = os.path.join(os.path.expanduser("~"), ".studio-one", "plugins")
    os.makedirs(base, exist_ok=True)
    return base


@dataclass
class PluginManifest:
    id: str
    name: str
    version: str = "1.0.0"
    author: str = "Community"
    description: str = ""
    category: str = "streaming"  # streaming | video_filter | audio_fx | overlay | automation
    entry: str = "main.py"
    builtin: bool = False
    path: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any], path: str = "", builtin: bool = False) -> "PluginManifest":
        pid = str(data.get("id") or os.path.basename(path) or "custom_plugin").strip().lower().replace(" ", "_")
        return cls(
            id=pid,
            name=str(data.get("name") or pid),
            version=str(data.get("version", "1.0.0")),
            author=str(data.get("author", "Community")),
            description=str(data.get("description", "")),
            category=str(data.get("category", "streaming")),
            entry=str(data.get("entry", "main.py")),
            builtin=builtin,
            path=path,
        )


class PluginContext:
    """Safe API surface passed to every Studio One plugin."""

    def __init__(self, plugin_id: str, manager: "PluginManager"):
        self.plugin_id = plugin_id
        self._manager = manager
        self._settings: Dict[str, Any] = {}
        self.actions: Dict[str, Callable[[], Any]] = {}

    def log(self, message: str) -> None:
        self._manager._append_log(f"[{self.plugin_id}] {message}")

    def notify(self, message: str) -> None:
        self._manager._emit_notify(f"🧩 {message}")

    def play_sound(self, name_or_sfx: str) -> bool:
        return self._manager._invoke_host("play_sound", name_or_sfx)

    def switch_scene(self, scene_name: str) -> bool:
        return self._manager._invoke_host("switch_scene", scene_name)

    def save_replay(self) -> bool:
        return self._manager._invoke_host("save_replay")

    def register_action(self, label: str, callback: Callable[[], Any]) -> None:
        self.actions[str(label)] = callback

    def get_setting(self, key: str, default: Any = None) -> Any:
        return self._settings.get(key, default)

    def set_setting(self, key: str, value: Any) -> None:
        self._settings[key] = value


class StudioOnePlugin:
    """Base class for Studio One plugins. Override only the hooks you need."""

    plugin_id: str = ""
    plugin_name: str = ""
    plugin_version: str = "1.0.0"
    plugin_author: str = "Community"
    plugin_description: str = ""
    plugin_category: str = "streaming"

    def __init__(self) -> None:
        self.ctx: Optional[PluginContext] = None

    def on_load(self, ctx: PluginContext) -> None:
        self.ctx = ctx

    def on_unload(self) -> None:
        pass

    def process_video_frame(self, frame_bgr: np.ndarray) -> np.ndarray:
        return frame_bgr

    def process_audio_block(self, pcm_float32: np.ndarray, sample_rate: int) -> np.ndarray:
        return pcm_float32

    def on_chat_message(self, msg: Dict[str, Any]) -> None:
        pass

    def on_scene_change(self, scene_name: str) -> None:
        pass

    def on_stream_start(self, info: Dict[str, Any]) -> None:
        pass

    def on_stream_stop(self) -> None:
        pass


# ------------------------------------------------------------------
# 3 Built-In Official Starter Plugins
# ------------------------------------------------------------------
class StreamWatermarkClockPlugin(StudioOnePlugin):
    plugin_id = "builtin_watermark_clock"
    plugin_name = "Stream Badge & Live Clock"
    plugin_version = "4.0.0"
    plugin_author = "Studio One"
    plugin_description = "Draws a sleek translucent LIVE badge and local clock in the top-right corner of your stream."
    plugin_category = "overlay"

    def on_load(self, ctx: PluginContext) -> None:
        super().on_load(ctx)
        ctx.set_setting("badge_text", "STUDIO ONE LIVE")
        ctx.register_action("Cycle Badge Style", self._cycle_style)
        self._style = 0

    def _cycle_style(self) -> str:
        self._style = (self._style + 1) % 3
        names = ["Kick Green", "Cyber Blue", "Gold Pro"]
        if self.ctx:
            self.ctx.notify(f"Badge style: {names[self._style]}")
        return names[self._style]

    def process_video_frame(self, frame_bgr: np.ndarray) -> np.ndarray:
        h, w = frame_bgr.shape[:2]
        if w < 320 or h < 180:
            return frame_bgr
        out = frame_bgr.copy()
        now_txt = time.strftime("%H:%M:%S")
        label = f"LIVE  |  {now_txt}"
        colors = [(24, 252, 83), (248, 189, 56), (36, 191, 251)]  # BGR: Kick Green, Cyan, Gold
        accent = colors[getattr(self, "_style", 0) % len(colors)]
        bw, bh = 210, 36
        x1 = max(12, w - bw - 22)
        y1 = 18
        roi = out[y1 : y1 + bh, x1 : x1 + bw]
        if roi.shape[:2] == (bh, bw):
            bg = np.full_like(roi, (18, 22, 32))
            cv2.addWeighted(bg, 0.72, roi, 0.28, 0.0, dst=roi)
            cv2.rectangle(out, (x1, y1), (x1 + bw - 1, y1 + bh - 1), accent, 2, cv2.LINE_AA)
            cv2.circle(out, (x1 + 18, y1 + bh // 2), 6, accent, -1, cv2.LINE_AA)
            cv2.putText(
                out, label, (x1 + 34, y1 + 24),
                cv2.FONT_HERSHEY_SIMPLEX, 0.56, (245, 248, 255), 2, cv2.LINE_AA,
            )
        return out


class ChatCommandBotPlugin(StudioOnePlugin):
    plugin_id = "builtin_chat_bot"
    plugin_name = "Kick / Twitch Chat Command Bot"
    plugin_version = "4.0.0"
    plugin_author = "Studio One"
    plugin_description = "Listens to Kick & Twitch chat for !horn, !clap, !bruh, !airhorn, !clip and triggers soundboard / replay with cooldown."
    plugin_category = "streaming"

    COMMAND_MAP = {
        "!horn": "airhorn",
        "!airhorn": "airhorn",
        "!clap": "applause",
        "!applause": "applause",
        "!bruh": "sad_trombone",
        "!fail": "sad_trombone",
        "!laugh": "crowd_laugh",
        "!gg": "victory",
        "!win": "victory",
        "!boom": "explosion",
    }

    def on_load(self, ctx: PluginContext) -> None:
        super().on_load(ctx)
        self._last_trigger: Dict[str, float] = {}
        self.cooldown_sec: float = 8.0
        self.triggered_count: int = 0
        ctx.register_action("Test !horn Command", lambda: self.on_chat_message({"user": "TestViewer", "text": "!horn"}))

    def on_chat_message(self, msg: Dict[str, Any]) -> None:
        txt = str(msg.get("text", "")).strip().lower()
        tokens = [tok.rstrip(".,!?;:") for tok in txt.split()]
        cmd = next((tok for tok in tokens if tok.startswith("!") and (tok == "!clip" or tok in self.COMMAND_MAP)), "")
        if not cmd:
            return
        now = time.perf_counter()
        if now - self._last_trigger.get(cmd, 0.0) < self.cooldown_sec:
            return
        if cmd == "!clip":
            self._last_trigger[cmd] = now
            self.triggered_count += 1
            if self.ctx:
                self.ctx.save_replay()
                self.ctx.notify(f"Chat Bot: {msg.get('user', 'Viewer')} triggered !clip")
            return
        sfx = self.COMMAND_MAP.get(cmd)
        if sfx and self.ctx:
            self._last_trigger[cmd] = now
            self.triggered_count += 1
            self.ctx.play_sound(sfx)
            self.ctx.notify(f"Chat Bot: {msg.get('user', 'Viewer')} played {cmd}")


class StreamGoalBarPlugin(StudioOnePlugin):
    plugin_id = "builtin_goal_bar"
    plugin_name = "Live Follower / Win Goal Bar"
    plugin_version = "4.0.0"
    plugin_author = "Studio One"
    plugin_description = "Draws a customizable Kick-green Follower or Win Goal bar on stream with 1-click +1 / Reset actions."
    plugin_category = "overlay"

    def on_load(self, ctx: PluginContext) -> None:
        super().on_load(ctx)
        self.title = "FOLLOWER GOAL"
        self.current = 4
        self.target = 10
        ctx.register_action("+1 Goal Progress", self.increment)
        ctx.register_action("Reset Goal (0)", self.reset)

    def increment(self) -> int:
        self.current += 1
        if self.ctx:
            self.ctx.notify(f"{self.title}: {self.current}/{self.target}")
        return self.current

    def reset(self) -> int:
        self.current = 0
        if self.ctx:
            self.ctx.notify(f"{self.title} reset to 0/{self.target}")
        return self.current

    def process_video_frame(self, frame_bgr: np.ndarray) -> np.ndarray:
        h, w = frame_bgr.shape[:2]
        if w < 360 or h < 200:
            return frame_bgr
        out = frame_bgr.copy()
        bw, bh = 310, 42
        x1, y1 = 22, 18
        roi = out[y1 : y1 + bh, x1 : x1 + bw]
        if roi.shape[:2] == (bh, bw):
            bg = np.full_like(roi, (16, 20, 30))
            cv2.addWeighted(bg, 0.78, roi, 0.22, 0.0, dst=roi)
            frac = max(0.0, min(1.0, self.current / float(max(1, self.target))))
            fill_w = int(round((bw - 8) * frac))
            if fill_w > 0:
                cv2.rectangle(out, (x1 + 4, y1 + bh - 12), (x1 + 4 + fill_w, y1 + bh - 5), (24, 252, 83), -1)
            cv2.rectangle(out, (x1, y1), (x1 + bw - 1, y1 + bh - 1), (48, 220, 96), 1, cv2.LINE_AA)
            cv2.putText(
                out,
                f"{self.title}: {self.current} / {self.target}",
                (x1 + 12, y1 + 22),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (245, 250, 255),
                1,
                cv2.LINE_AA,
            )
        return out


BUILTIN_PLUGIN_CLASSES = [
    StreamWatermarkClockPlugin,
    ChatCommandBotPlugin,
    StreamGoalBarPlugin,
]


PLUGIN_TEMPLATE_MAIN = '''"""Custom Studio One Plugin — edit any hook below and reload inside Studio One!"""

from pyobs.core.plugin_system import StudioOnePlugin, PluginContext


class CustomPlugin(StudioOnePlugin):
    plugin_id = "{plugin_id}"
    plugin_name = "{plugin_name}"
    plugin_version = "1.0.0"
    plugin_author = "{author}"
    plugin_description = "{description}"
    plugin_category = "{category}"

    def on_load(self, ctx: PluginContext) -> None:
        super().on_load(ctx)
        ctx.log("Loaded successfully!")
        ctx.register_action("Say Hello", self.say_hello)

    def say_hello(self) -> str:
        if self.ctx:
            self.ctx.notify("Hello from {plugin_name}!")
        return "ok"

    def on_chat_message(self, msg: dict) -> None:
        # React to live Kick / Twitch chat messages: msg = {{"user": "...", "text": "..."}}
        if "!hello" in str(msg.get("text", "")).lower() and self.ctx:
            self.ctx.notify(f"Hello {{msg.get('user', 'viewer')}}!")

    def process_video_frame(self, frame_bgr):
        # Return modified BGR numpy frame, or return frame_bgr untouched for zero overhead
        return frame_bgr


def create_plugin() -> StudioOnePlugin:
    return CustomPlugin()
'''


@dataclass
class LoadedPluginRecord:
    manifest: PluginManifest
    enabled: bool = False
    instance: Optional[StudioOnePlugin] = None
    ctx: Optional[PluginContext] = None
    error: str = ""
    has_video_hook: bool = False
    has_audio_hook: bool = False


class PluginManager:
    """Discovers, installs, loads, enables/disables, and dispatches hooks to Studio One plugins."""

    def __init__(
        self,
        plugins_dir: Optional[str] = None,
        enabled_map: Optional[Dict[str, bool]] = None,
    ):
        self.plugins_dir = plugins_dir or default_plugins_dir()
        os.makedirs(self.plugins_dir, exist_ok=True)
        self._enabled_map: Dict[str, bool] = dict(enabled_map or {})
        self._lock = threading.RLock()
        self._records: Dict[str, LoadedPluginRecord] = {}
        self._host_callbacks: Dict[str, Callable[..., Any]] = {}
        self._notify_callbacks: List[Callable[[str], None]] = []
        self._logs: List[str] = []
        self.discover_and_load()

    def set_host_callback(self, name: str, fn: Callable[..., Any]) -> None:
        self._host_callbacks[name] = fn

    def add_notify_callback(self, fn: Callable[[str], None]) -> None:
        if fn not in self._notify_callbacks:
            self._notify_callbacks.append(fn)

    def _invoke_host(self, name: str, *args: Any) -> bool:
        fn = self._host_callbacks.get(name)
        if fn is None:
            return False
        try:
            res = fn(*args)
            return True if res is None else bool(res)
        except Exception as exc:
            self._append_log(f"[host:{name}] error: {exc}")
            return False

    def _emit_notify(self, text: str) -> None:
        self._append_log(text)
        for cb in list(self._notify_callbacks):
            try:
                cb(text)
            except Exception:
                pass

    def _append_log(self, line: str) -> None:
        self._logs.append(f"{time.strftime('%H:%M:%S')} {line}")
        if len(self._logs) > 200:
            self._logs = self._logs[-120:]

    def get_logs(self) -> List[str]:
        return list(self._logs)

    @staticmethod
    def _overrides_method(instance: StudioOnePlugin, method_name: str) -> bool:
        return type(instance).__dict__.get(method_name) is not None or (
            getattr(type(instance), method_name, None) is not getattr(StudioOnePlugin, method_name, None)
        )

    def _activate_record(self, rec: LoadedPluginRecord) -> None:
        if rec.instance is None:
            return
        ctx = PluginContext(rec.manifest.id, self)
        rec.ctx = ctx
        rec.has_video_hook = self._overrides_method(rec.instance, "process_video_frame")
        rec.has_audio_hook = self._overrides_method(rec.instance, "process_audio_block")
        try:
            rec.instance.on_load(ctx)
            rec.error = ""
        except Exception as exc:
            rec.error = f"on_load error: {exc}"
            rec.enabled = False

    def _load_external_module(self, py_path: str, plugin_id: str) -> StudioOnePlugin:
        mod_name = f"studio_one_user_plugin_{plugin_id}_{int(time.time() * 1000)}"
        spec = importlib.util.spec_from_file_location(mod_name, py_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Could not load Python module: {py_path}")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)

        if hasattr(mod, "create_plugin") and callable(mod.create_plugin):
            inst = mod.create_plugin()
            if isinstance(inst, StudioOnePlugin):
                return inst
        for obj in vars(mod).values():
            if isinstance(obj, type) and issubclass(obj, StudioOnePlugin) and obj is not StudioOnePlugin:
                return obj()
        raise RuntimeError(f"Plugin '{py_path}' must define a StudioOnePlugin subclass or create_plugin().")

    def discover_and_load(self) -> List[LoadedPluginRecord]:
        with self._lock:
            # Unload any previously active plugins cleanly
            for rec in self._records.values():
                if rec.enabled and rec.instance is not None:
                    try:
                        rec.instance.on_unload()
                    except Exception:
                        pass
            self._records.clear()

            # 1. Built-in starter plugins
            for cls in BUILTIN_PLUGIN_CLASSES:
                manifest = PluginManifest(
                    id=cls.plugin_id,
                    name=cls.plugin_name,
                    version=cls.plugin_version,
                    author=cls.plugin_author,
                    description=cls.plugin_description,
                    category=cls.plugin_category,
                    builtin=True,
                )
                enabled = bool(self._enabled_map.get(manifest.id, False))
                inst = cls()
                rec = LoadedPluginRecord(manifest=manifest, enabled=enabled, instance=inst)
                if enabled:
                    self._activate_record(rec)
                self._records[manifest.id] = rec

            # 2. User-installed plugins in self.plugins_dir
            if os.path.isdir(self.plugins_dir):
                for entry_name in sorted(os.listdir(self.plugins_dir)):
                    full = os.path.join(self.plugins_dir, entry_name)
                    if os.path.isdir(full):
                        mf_path = os.path.join(full, "plugin.json")
                        entry_py = os.path.join(full, "main.py")
                        if os.path.isfile(mf_path):
                            try:
                                with open(mf_path, "r", encoding="utf-8") as f:
                                    manifest = PluginManifest.from_dict(json.load(f), path=full, builtin=False)
                                entry_py = os.path.join(full, manifest.entry)
                            except Exception as exc:
                                self._append_log(f"Invalid manifest {mf_path}: {exc}")
                                continue
                        elif os.path.isfile(entry_py):
                            manifest = PluginManifest(id=entry_name.lower(), name=entry_name, path=full, builtin=False)
                        else:
                            continue
                        self._register_external(manifest, entry_py)
                    elif entry_name.endswith(".py") and not entry_name.startswith("_"):
                        pid = os.path.splitext(entry_name)[0].lower()
                        manifest = PluginManifest(id=pid, name=pid.replace("_", " ").title(), entry=entry_name, path=full, builtin=False)
                        self._register_external(manifest, full)

            return list(self._records.values())

    def _register_external(self, manifest: PluginManifest, py_path: str) -> None:
        enabled = bool(self._enabled_map.get(manifest.id, True))
        rec = LoadedPluginRecord(manifest=manifest, enabled=enabled)
        try:
            inst = self._load_external_module(py_path, manifest.id)
            if inst.plugin_name and manifest.name == manifest.id:
                manifest.name = inst.plugin_name
            if inst.plugin_description and not manifest.description:
                manifest.description = inst.plugin_description
            if inst.plugin_author and manifest.author == "Community":
                manifest.author = inst.plugin_author
            if inst.plugin_category:
                manifest.category = inst.plugin_category
            rec.instance = inst
            if enabled:
                self._activate_record(rec)
        except Exception as exc:
            rec.error = str(exc)
            rec.enabled = False
        self._records[manifest.id] = rec

    def list_plugins(self) -> List[LoadedPluginRecord]:
        with self._lock:
            return list(self._records.values())

    def get_plugin(self, plugin_id: str) -> Optional[LoadedPluginRecord]:
        with self._lock:
            return self._records.get(plugin_id)

    def set_enabled(self, plugin_id: str, enabled: bool) -> bool:
        with self._lock:
            rec = self._records.get(plugin_id)
            if rec is None:
                return False
            self._enabled_map[plugin_id] = bool(enabled)
            if enabled and not rec.enabled:
                rec.enabled = True
                if rec.instance is not None:
                    self._activate_record(rec)
            elif not enabled and rec.enabled:
                rec.enabled = False
                if rec.instance is not None:
                    try:
                        rec.instance.on_unload()
                    except Exception:
                        pass
            return rec.enabled

    def export_enabled_map(self) -> Dict[str, bool]:
        with self._lock:
            return {pid: rec.enabled for pid, rec in self._records.items()}

    def install_plugin_from_path(self, source_path: str) -> Tuple[bool, str]:
        """Install a plugin from a .s1plugin / .zip archive, a single .py file, or a folder."""
        src = os.path.abspath(source_path)
        if not os.path.exists(src):
            return False, f"File not found: {src}"
        try:
            if os.path.isfile(src) and src.lower().endswith((".zip", ".s1plugin")):
                stem = os.path.splitext(os.path.basename(src))[0].lower().replace(" ", "_")
                dest_dir = os.path.join(self.plugins_dir, stem)
                if os.path.exists(dest_dir):
                    shutil.rmtree(dest_dir)
                os.makedirs(dest_dir, exist_ok=True)
                with zipfile.ZipFile(src, "r") as zf:
                    # Safe extraction (prevent zip-slip traversal)
                    for member in zf.namelist():
                        target = os.path.abspath(os.path.join(dest_dir, member))
                        if not target.startswith(os.path.abspath(dest_dir)):
                            raise ValueError(f"Unsafe path in plugin archive: {member}")
                    zf.extractall(dest_dir)
                # Flatten single nested folder if archive wrapped everything in one dir
                entries = [e for e in os.listdir(dest_dir) if not e.startswith("__MACOSX")]
                if len(entries) == 1 and os.path.isdir(os.path.join(dest_dir, entries[0])):
                    nested = os.path.join(dest_dir, entries[0])
                    if os.path.isfile(os.path.join(nested, "plugin.json")) or os.path.isfile(os.path.join(nested, "main.py")):
                        for item in os.listdir(nested):
                            shutil.move(os.path.join(nested, item), os.path.join(dest_dir, item))
                        shutil.rmtree(nested)
            elif os.path.isfile(src) and src.lower().endswith(".py"):
                dest_file = os.path.join(self.plugins_dir, os.path.basename(src))
                shutil.copy2(src, dest_file)
            elif os.path.isdir(src):
                dest_dir = os.path.join(self.plugins_dir, os.path.basename(src))
                if os.path.exists(dest_dir):
                    shutil.rmtree(dest_dir)
                shutil.copytree(src, dest_dir)
            else:
                return False, "Unsupported plugin format. Use .s1plugin, .zip, .py, or a plugin folder."

            self.discover_and_load()
            return True, f"Installed plugin from {os.path.basename(src)}!"
        except Exception as exc:
            return False, f"Plugin install failed: {exc}"

    def install_plugin_from_url(self, url: str, timeout: float = 10.0) -> Tuple[bool, str]:
        """Download and install a .s1plugin, .zip, or .py plugin directly from an HTTPS URL."""
        u = (url or "").strip()
        if not u.startswith(("https://", "http://")):
            return False, "Please enter a valid https:// URL to a .s1plugin, .zip, or .py plugin."
        fname = os.path.basename(u.split("?")[0]) or "downloaded_plugin.py"
        if not fname.lower().endswith((".py", ".zip", ".s1plugin")):
            fname += ".py"
        tmp_path = os.path.join(self.plugins_dir, f"_tmp_{fname}")
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "StudioOne-PluginManager/4.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp_path, "wb") as f:
                f.write(resp.read(25 * 1024 * 1024))
            ok, msg = self.install_plugin_from_path(tmp_path)
            return ok, msg
        except Exception as exc:
            return False, f"Download failed: {exc}"
        finally:
            if os.path.isfile(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def uninstall_plugin(self, plugin_id: str) -> Tuple[bool, str]:
        with self._lock:
            rec = self._records.get(plugin_id)
            if rec is None:
                return False, "Plugin not found."
            if rec.manifest.builtin:
                return False, "Built-in starter plugins cannot be deleted (you can disable them anytime)."
            if rec.enabled and rec.instance is not None:
                try:
                    rec.instance.on_unload()
                except Exception:
                    pass
            p = rec.manifest.path
            try:
                if p and os.path.isdir(p):
                    shutil.rmtree(p)
                elif p and os.path.isfile(p):
                    os.remove(p)
            except Exception as exc:
                return False, f"Failed to remove plugin files: {exc}"
            self._enabled_map.pop(plugin_id, None)
            self.discover_and_load()
            return True, f"Uninstalled plugin '{rec.manifest.name}'."

    def create_plugin_template(
        self,
        name: str,
        author: str = "You",
        category: str = "streaming",
        description: str = "My custom Studio One plugin",
    ) -> Tuple[bool, str]:
        """Generate a ready-to-edit Studio One plugin folder (plugin.json + main.py) and load it immediately."""
        clean_name = (name or "My Custom Plugin").strip()
        pid = "".join(c if c.isalnum() or c == "_" else "_" for c in clean_name.lower()).strip("_") or "custom_plugin"
        dest = os.path.join(self.plugins_dir, pid)
        os.makedirs(dest, exist_ok=True)
        manifest = {
            "id": pid,
            "name": clean_name,
            "version": "1.0.0",
            "author": author or "You",
            "category": category or "streaming",
            "description": description,
            "entry": "main.py",
        }
        with open(os.path.join(dest, "plugin.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
        with open(os.path.join(dest, "main.py"), "w", encoding="utf-8") as f:
            f.write(
                PLUGIN_TEMPLATE_MAIN.format(
                    plugin_id=pid,
                    plugin_name=clean_name.replace('"', "'"),
                    author=(author or "You").replace('"', "'"),
                    description=description.replace('"', "'"),
                    category=category or "streaming",
                )
            )
        self._enabled_map[pid] = True
        self.discover_and_load()
        return True, dest

    # ------------------------------------------------------------------
    # Real-time Hook Dispatchers (zero overhead when no plugin overrides hook)
    # ------------------------------------------------------------------
    def apply_video_hooks(self, frame_bgr: np.ndarray) -> np.ndarray:
        out = frame_bgr
        for rec in list(self._records.values()):
            if rec.enabled and rec.has_video_hook and rec.instance is not None:
                try:
                    res = rec.instance.process_video_frame(out)
                    if res is not None and isinstance(res, np.ndarray):
                        out = res
                except Exception as exc:
                    rec.error = f"video hook error: {exc}"
        return out

    def apply_audio_hooks(self, pcm_float32: np.ndarray, sample_rate: int) -> np.ndarray:
        out = pcm_float32
        for rec in list(self._records.values()):
            if rec.enabled and rec.has_audio_hook and rec.instance is not None:
                try:
                    res = rec.instance.process_audio_block(out, sample_rate)
                    if res is not None and isinstance(res, np.ndarray):
                        out = res
                except Exception as exc:
                    rec.error = f"audio hook error: {exc}"
        return out

    def emit_chat_message(self, msg: Dict[str, Any]) -> None:
        for rec in list(self._records.values()):
            if rec.enabled and rec.instance is not None:
                try:
                    rec.instance.on_chat_message(msg)
                except Exception as exc:
                    rec.error = f"chat hook error: {exc}"

    def emit_scene_change(self, scene_name: str) -> None:
        for rec in list(self._records.values()):
            if rec.enabled and rec.instance is not None:
                try:
                    rec.instance.on_scene_change(scene_name)
                except Exception as exc:
                    rec.error = f"scene hook error: {exc}"

    def emit_stream_start(self, info: Dict[str, Any]) -> None:
        for rec in list(self._records.values()):
            if rec.enabled and rec.instance is not None:
                try:
                    rec.instance.on_stream_start(info)
                except Exception as exc:
                    rec.error = f"stream_start hook error: {exc}"

    def emit_stream_stop(self) -> None:
        for rec in list(self._records.values()):
            if rec.enabled and rec.instance is not None:
                try:
                    rec.instance.on_stream_stop()
                except Exception as exc:
                    rec.error = f"stream_stop hook error: {exc}"
