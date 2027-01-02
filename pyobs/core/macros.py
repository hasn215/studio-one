"""Multi-Action Macro Engine (Built-In Stream Deck) & .s1pack Studio Backup Export/Import."""

from __future__ import annotations

import json
import os
import threading
import time
import zipfile
from typing import Any, Callable, Dict, Optional, Tuple

from pyobs.models import MacroConfig, StudioProject


class MacroEngine:
    """Executes chained Multi-Action Macros asynchronously without blocking the UI thread."""

    def __init__(self, action_dispatcher: Callable[[str, str], None]):
        self._dispatch = action_dispatcher
        self._lock = threading.Lock()
        self.executed_steps: int = 0

    def run_macro(self, macro: MacroConfig, blocking: bool = False) -> None:
        def _exec() -> None:
            for step in list(macro.steps):
                if step.delay_ms > 0:
                    time.sleep(step.delay_ms / 1000.0)
                if step.action == "wait_ms":
                    try:
                        ms = max(0, min(30000, int(step.param or 0)))
                        if ms > 0:
                            time.sleep(ms / 1000.0)
                    except ValueError:
                        pass
                    continue
                try:
                    self._dispatch(step.action, step.param)
                    with self._lock:
                        self.executed_steps += 1
                except Exception:
                    pass

        if blocking:
            _exec()
        else:
            threading.Thread(target=_exec, daemon=True).start()


def export_studio_pack(
    project: StudioProject,
    output_path: str,
    plugins_dir: Optional[str] = None,
) -> Tuple[bool, str]:
    """Bundle StudioProject config (excluding secret stream keys!) + user plugins into a portable .s1pack."""
    out = output_path if output_path.lower().endswith(".s1pack") else f"{output_path}.s1pack"
    try:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        data = project.to_dict()
        # Strip private stream keys before exporting so users can safely share .s1pack files!
        if isinstance(data.get("stream"), dict):
            data["stream"]["stream_key"] = ""
            for d in data["stream"].get("extra_destinations", []):
                if isinstance(d, dict):
                    d["stream_key"] = ""
        if isinstance(data.get("vertical_dual"), dict):
            data["vertical_dual"]["dual_stream_key"] = ""

        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("studio_project.json", json.dumps(data, indent=2))
            if plugins_dir and os.path.isdir(plugins_dir):
                for root, _dirs, files in os.walk(plugins_dir):
                    for fn in files:
                        if fn.endswith((".py", ".json")):
                            full = os.path.join(root, fn)
                            rel = os.path.relpath(full, plugins_dir)
                            zf.write(full, os.path.join("plugins", rel))
        return True, out
    except Exception as exc:
        return False, f"Export failed: {exc}"


def import_studio_pack(
    pack_path: str,
    plugins_dir: Optional[str] = None,
) -> Tuple[Optional[StudioProject], str]:
    """Restore a StudioProject (and any bundled plugins) from a .s1pack archive."""
    if not os.path.isfile(pack_path):
        return None, f"Pack not found: {pack_path}"
    try:
        with zipfile.ZipFile(pack_path, "r") as zf:
            if "studio_project.json" not in zf.namelist():
                return None, "Invalid .s1pack file (missing studio_project.json)."
            raw = json.loads(zf.read("studio_project.json").decode("utf-8"))
            proj = StudioProject.from_dict(raw)

            if plugins_dir:
                os.makedirs(plugins_dir, exist_ok=True)
                for member in zf.namelist():
                    if member.startswith("plugins/") and not member.endswith("/"):
                        rel = member[len("plugins/") :]
                        target = os.path.abspath(os.path.join(plugins_dir, rel))
                        if target.startswith(os.path.abspath(plugins_dir)):
                            os.makedirs(os.path.dirname(target), exist_ok=True)
                            with zf.open(member) as src_f, open(target, "wb") as dst_f:
                                dst_f.write(src_f.read())
        return proj, f"Imported Studio Pack '{proj.collection_name}' ({len(proj.scenes)} scenes)!"
    except Exception as exc:
        return None, f"Import failed: {exc}"
