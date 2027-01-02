"""Studio One v4.0.0 Plugins & Studio Hub Page: Plugin Manager, Live Kick/Twitch Chat, Stream Packs, Macros & Dual 9:16."""

from __future__ import annotations

import os
from typing import Optional

from PyQt6.QtCore import Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from pyobs.core.live_chat import LiveChatManager
from pyobs.core.macros import export_studio_pack, import_studio_pack
from pyobs.core.plugin_system import PluginManager
from pyobs.core.stream_packs import STREAM_PACK_CATALOG
from pyobs.models import MacroConfig, MacroStep, StudioProject
from pyobs.ui.widgets import SettingsCard, ToggleSwitch


class PluginsHubPage(QWidget):
    """Unified v4.0.0 hub for Plugins, Live Kick/Twitch Chat, 1-Click Stream Packs, Macros & Dual 9:16."""

    status_message = pyqtSignal(str)
    plugins_changed = pyqtSignal()
    stream_pack_requested = pyqtSignal(str)
    macro_triggered = pyqtSignal(str)
    game_hud_toggled = pyqtSignal(bool)
    add_chat_layer_requested = pyqtSignal()
    add_input_layer_requested = pyqtSignal()
    vertical_record_toggled = pyqtSignal()
    vertical_stream_toggled = pyqtSignal()
    studio_pack_imported = pyqtSignal(object)

    def __init__(
        self,
        project: StudioProject,
        plugin_manager: PluginManager,
        chat_manager: LiveChatManager,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.project = project
        self.plugin_manager = plugin_manager
        self.chat_manager = chat_manager

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)

        hdr = QLabel("Plugins, Live Chat, Stream Packs & Dual 9:16")
        hdr.setObjectName("pageTitle")
        sub = QLabel("Install custom streaming & app plugins, connect Kick/Twitch chat, apply 1-click packs, run macros & Dual 9:16")
        sub.setObjectName("pageSubtitle")
        root.addWidget(hdr)
        root.addWidget(sub)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_plugins_tab(), "🧩 Plugins & Extensions")
        self.tabs.addTab(self._build_chat_tab(), "💬 Live Chat & Game HUD")
        self.tabs.addTab(self._build_packs_macros_tab(), "🎨 Stream Packs & Macros")
        self.tabs.addTab(self._build_vertical_tab(), "📱 Dual 9:16 & Auto-Switch")
        root.addWidget(self.tabs, 1)

    # ------------------------------------------------------------------
    # Tab 1: Plugins & Extensions
    # ------------------------------------------------------------------
    def _build_plugins_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 12, 8, 8)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        self.btn_install_file = QPushButton("➕ Install Plugin (.s1plugin / .zip / .py)")
        self.btn_install_file.setObjectName("accentActionBtn")
        self.btn_install_file.clicked.connect(self._install_plugin_file)

        self.btn_install_url = QPushButton("🌐 Install from URL")
        self.btn_install_url.clicked.connect(self._install_plugin_url)

        self.btn_new_template = QPushButton("✨ Create Plugin Template")
        self.btn_new_template.clicked.connect(self._create_plugin_template)

        self.btn_reload_plugins = QPushButton("🔄 Reload")
        self.btn_reload_plugins.clicked.connect(self._reload_plugins)

        self.btn_open_plugins_dir = QPushButton("📂 Folder")
        self.btn_open_plugins_dir.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.plugin_manager.plugins_dir))
        )

        for b in (
            self.btn_install_file,
            self.btn_install_url,
            self.btn_new_template,
            self.btn_reload_plugins,
            self.btn_open_plugins_dir,
        ):
            bar.addWidget(b)
        bar.addStretch(1)
        lay.addLayout(bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._plugins_container = QWidget()
        self._plugins_lay = QVBoxLayout(self._plugins_container)
        self._plugins_lay.setSpacing(10)
        self._plugins_lay.setContentsMargins(0, 4, 4, 4)
        scroll.setWidget(self._plugins_container)
        lay.addWidget(scroll, 1)

        self.refresh_plugins_list()
        return w

    def refresh_plugins_list(self) -> None:
        while self._plugins_lay.count():
            item = self._plugins_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        records = self.plugin_manager.list_plugins()
        for rec in records:
            mf = rec.manifest
            card = QFrame()
            card.setObjectName("settingsCardBox")
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(14, 12, 14, 12)
            c_lay.setSpacing(6)

            top = QHBoxLayout()
            badge = "BUILT-IN" if mf.builtin else mf.category.upper()
            title = QLabel(f"<b>{mf.name}</b>  <span style='color:#94a3b8;font-size:11px;'>v{mf.version} • by {mf.author} • [{badge}]</span>")
            top.addWidget(title, 1)

            toggle = ToggleSwitch(rec.enabled)
            toggle.toggled.connect(lambda val, pid=mf.id: self._toggle_plugin(pid, val))
            top.addWidget(toggle)
            c_lay.addLayout(top)

            desc = QLabel(mf.description or "Custom Studio One plugin")
            desc.setWordWrap(True)
            desc.setStyleSheet("color: #a9b5cc; font-size: 12px; background: transparent;")
            c_lay.addWidget(desc)

            if rec.error:
                err_l = QLabel(f"⚠ {rec.error}")
                err_l.setStyleSheet("color: #f87171; font-size: 11px; background: transparent;")
                c_lay.addWidget(err_l)

            act_row = QHBoxLayout()
            if rec.enabled and rec.ctx is not None and rec.ctx.actions:
                for label, cb in rec.ctx.actions.items():
                    ab = QPushButton(f"▶ {label}")
                    ab.setObjectName("toolBtn")
                    ab.clicked.connect(lambda _c=False, fn=cb, lbl=label: self._run_plugin_action(lbl, fn))
                    act_row.addWidget(ab)
            act_row.addStretch(1)
            if not mf.builtin:
                rm_btn = QPushButton("🗑 Uninstall")
                rm_btn.setObjectName("toolBtn")
                rm_btn.clicked.connect(lambda _c=False, pid=mf.id: self._uninstall_plugin(pid))
                act_row.addWidget(rm_btn)
            if act_row.count() > 1 or not mf.builtin:
                c_lay.addLayout(act_row)

            self._plugins_lay.addWidget(card)
        self._plugins_lay.addStretch(1)

    def _toggle_plugin(self, plugin_id: str, enabled: bool) -> None:
        self.plugin_manager.set_enabled(plugin_id, enabled)
        self.project.enabled_plugins = self.plugin_manager.export_enabled_map()
        self.refresh_plugins_list()
        self.plugins_changed.emit()
        self.status_message.emit(f"Plugin '{plugin_id}' {'enabled' if enabled else 'disabled'}")

    def _run_plugin_action(self, label: str, fn) -> None:
        try:
            fn()
        except Exception as exc:
            self.status_message.emit(f"Plugin action '{label}' failed: {exc}")

    def _install_plugin_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Install Studio One Plugin",
            "",
            "Studio One Plugins (*.s1plugin *.zip *.py);;All Files (*)",
        )
        if not path:
            return
        ok, msg = self.plugin_manager.install_plugin_from_path(path)
        self.project.enabled_plugins = self.plugin_manager.export_enabled_map()
        self.refresh_plugins_list()
        self.plugins_changed.emit()
        self.status_message.emit(msg)
        if not ok:
            QMessageBox.warning(self, "Plugin Install", msg)

    def _install_plugin_url(self) -> None:
        url, ok_in = QInputDialog.getText(
            self,
            "Install Plugin from URL",
            "Paste direct HTTPS link to a .s1plugin, .zip, or .py plugin:",
        )
        if not ok_in or not url.strip():
            return
        ok, msg = self.plugin_manager.install_plugin_from_url(url.strip())
        self.project.enabled_plugins = self.plugin_manager.export_enabled_map()
        self.refresh_plugins_list()
        self.plugins_changed.emit()
        self.status_message.emit(msg)
        if not ok:
            QMessageBox.warning(self, "Plugin URL Install", msg)

    def _create_plugin_template(self) -> None:
        name, ok_in = QInputDialog.getText(
            self,
            "Create New Plugin",
            "Plugin name (creates ready-to-edit plugin.json + main.py):",
            text="My Stream Plugin",
        )
        if not ok_in or not name.strip():
            return
        ok, dest = self.plugin_manager.create_plugin_template(name.strip())
        if ok:
            self.project.enabled_plugins = self.plugin_manager.export_enabled_map()
            self.refresh_plugins_list()
            self.plugins_changed.emit()
            self.status_message.emit(f"Created & loaded plugin template at {dest}")

    def _uninstall_plugin(self, plugin_id: str) -> None:
        ok, msg = self.plugin_manager.uninstall_plugin(plugin_id)
        self.project.enabled_plugins = self.plugin_manager.export_enabled_map()
        self.refresh_plugins_list()
        self.plugins_changed.emit()
        self.status_message.emit(msg)

    def _reload_plugins(self) -> None:
        self.plugin_manager.discover_and_load()
        self.refresh_plugins_list()
        self.plugins_changed.emit()
        self.status_message.emit(f"Reloaded {len(self.plugin_manager.list_plugins())} plugins")

    # ------------------------------------------------------------------
    # Tab 2: Live Kick & Twitch Chat + Single-Monitor Game HUD
    # ------------------------------------------------------------------
    def _build_chat_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setSpacing(12)

        ch_card = SettingsCard("Live Kick & Twitch Chat Connection")
        self.chat_platform = QComboBox()
        self.chat_platform.addItem("Kick (Pusher WSS)", "kick")
        self.chat_platform.addItem("Twitch (Anonymous IRC — No Login)", "twitch")
        pi = self.chat_platform.findData(self.project.chat.platform)
        if pi >= 0:
            self.chat_platform.setCurrentIndex(pi)
        self.chat_platform.currentIndexChanged.connect(
            lambda _: setattr(self.project.chat, "platform", str(self.chat_platform.currentData()))
        )
        ch_card.add_row("Chat platform", self.chat_platform)

        chan_wrap = QWidget()
        cw_lay = QHBoxLayout(chan_wrap)
        cw_lay.setContentsMargins(0, 0, 0, 0)
        self.chat_channel_edit = QLineEdit(self.project.chat.channel)
        self.chat_channel_edit.setPlaceholderText("Channel username (e.g. hasn215)")
        self.chat_channel_edit.textChanged.connect(lambda t: setattr(self.project.chat, "channel", t.strip()))
        self.btn_chat_connect = QPushButton("🔌 Connect")
        self.btn_chat_connect.clicked.connect(self._toggle_chat_connect)
        self.btn_chat_demo = QPushButton("💬 Test Msg")
        self.btn_chat_demo.clicked.connect(self._send_demo_chat)
        cw_lay.addWidget(self.chat_channel_edit, 1)
        cw_lay.addWidget(self.btn_chat_connect)
        cw_lay.addWidget(self.btn_chat_demo)
        ch_card.add_row("Channel name", chan_wrap)

        self.hud_toggle = ToggleSwitch(self.project.chat.show_game_hud)
        self.hud_toggle.toggled.connect(self._on_hud_toggled)
        ch_card.add_row(
            "Always-On-Top Game HUD",
            self.hud_toggle,
            "Click-through floating chat & stream health overlay for 1-monitor gaming",
        )

        self.chat_sfx_toggle = ToggleSwitch(self.project.chat.chat_sound_triggers)
        self.chat_sfx_toggle.toggled.connect(lambda v: setattr(self.project.chat, "chat_sound_triggers", v))
        ch_card.add_row(
            "Chat-triggered Soundboard",
            self.chat_sfx_toggle,
            "Let viewers type !horn, !clap, !bruh, !laugh, !gg in chat with cooldown",
        )

        ov_row = QWidget()
        ov_lay = QHBoxLayout(ov_row)
        ov_lay.setContentsMargins(0, 0, 0, 0)
        b_add_chat = QPushButton("➕ Add On-Screen Chat Layer")
        b_add_chat.clicked.connect(self.add_chat_layer_requested.emit)
        b_add_inp = QPushButton("⌨ Add WASD/Mouse Input Overlay")
        b_add_inp.clicked.connect(self.add_input_layer_requested.emit)
        ov_lay.addWidget(b_add_chat)
        ov_lay.addWidget(b_add_inp)
        ov_lay.addStretch(1)
        ch_card.add_row("Quick canvas overlays", ov_row)
        lay.addWidget(ch_card)

        self.chat_status_lbl = QLabel("Status: Disconnected")
        self.chat_status_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lay.addWidget(self.chat_status_lbl)

        self.chat_feed = QTextEdit()
        self.chat_feed.setReadOnly(True)
        self.chat_feed.setMinimumHeight(210)
        self.chat_feed.setPlaceholderText("Live Kick / Twitch chat messages will appear here...")
        lay.addWidget(self.chat_feed, 1)

        scroll.setWidget(inner)
        return scroll

    def _toggle_chat_connect(self) -> None:
        if self.chat_manager.connected:
            self.chat_manager.disconnect()
            self.btn_chat_connect.setText("🔌 Connect")
            self.chat_status_lbl.setText("Status: Disconnected")
            return
        plat = str(self.chat_platform.currentData() or "kick")
        chan = self.chat_channel_edit.text().strip()
        self.project.chat.platform = plat
        self.project.chat.channel = chan
        if not chan:
            self.status_message.emit("Enter your Kick or Twitch channel username first")
            return
        self.chat_manager.connect(plat, chan)
        self.btn_chat_connect.setText("⏹ Disconnect")
        self.chat_status_lbl.setText(f"Status: {self.chat_manager.status}")

    def _send_demo_chat(self) -> None:
        self.chat_manager.push_demo_message()
        self.refresh_chat_feed()

    def _on_hud_toggled(self, val: bool) -> None:
        self.project.chat.show_game_hud = val
        self.game_hud_toggled.emit(val)

    def refresh_chat_feed(self) -> None:
        self.chat_status_lbl.setText(f"Status: {self.chat_manager.status}")
        if self.chat_manager.connected:
            self.btn_chat_connect.setText("⏹ Disconnect")
        msgs = self.chat_manager.get_recent_messages(30)
        lines = []
        for m in msgs:
            safe_u = m.user.replace("<", "&lt;")
            safe_t = m.text.replace("<", "&lt;")
            b_html = f"<span style='color:#53fc18;'>[{m.badge}]</span> " if m.badge else ""
            lines.append(f"{b_html}<b style='color:{m.color};'>{safe_u}:</b> {safe_t}")
        html = "<br/>".join(lines)
        if html != getattr(self, "_last_chat_html", ""):
            self._last_chat_html = html
            self.chat_feed.setHtml(html)
            sb = self.chat_feed.verticalScrollBar()
            if sb is not None:
                sb.setValue(sb.maximum())

    # ------------------------------------------------------------------
    # Tab 3: 1-Click Stream Packs, Multi-Action Macros & .s1pack Backup
    # ------------------------------------------------------------------
    def _build_packs_macros_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setSpacing(14)

        pk_card = SettingsCard("1-Click Complete 4-Scene Animated Stream Packs")
        for pid, cfg in STREAM_PACK_CATALOG.items():
            btn = QPushButton(f"✨ Install {cfg['name']}")
            btn.clicked.connect(lambda _c=False, p=pid: self.stream_pack_requested.emit(p))
            pk_card.add_row(f"{cfg['emoji']} {cfg['name']}", btn, cfg["description"])
        lay.addWidget(pk_card)

        mac_card = SettingsCard("Multi-Action Macros (Built-In Stream Deck)")
        self._macros_wrap = QWidget()
        self._macros_lay = QVBoxLayout(self._macros_wrap)
        self._macros_lay.setContentsMargins(0, 0, 0, 0)
        self._macros_lay.setSpacing(6)
        mac_card.add_widget_block(self._macros_wrap)

        b_add_mac = QPushButton("➕ Create Custom Macro")
        b_add_mac.clicked.connect(self._add_custom_macro)
        mac_card.add_row("New macro", b_add_mac, "Chain sounds, scene switches, replays & voice FX into 1 button")
        lay.addWidget(mac_card)

        bk_card = SettingsCard("Studio Backup & Share (.s1pack)")
        bk_row = QWidget()
        bk_lay = QHBoxLayout(bk_row)
        bk_lay.setContentsMargins(0, 0, 0, 0)
        b_exp = QPushButton("📦 Export .s1pack")
        b_exp.clicked.connect(self._export_pack)
        b_imp = QPushButton("📥 Import .s1pack")
        b_imp.clicked.connect(self._import_pack)
        bk_lay.addWidget(b_exp)
        bk_lay.addWidget(b_imp)
        bk_lay.addStretch(1)
        bk_card.add_row(
            "Portable Studio Pack",
            bk_row,
            "Exports scenes, overlays, macros & plugins safely (private stream keys are stripped automatically)",
        )
        lay.addWidget(bk_card)
        lay.addStretch(1)

        self.refresh_macros()
        scroll.setWidget(inner)
        return scroll

    def refresh_macros(self) -> None:
        while self._macros_lay.count():
            it = self._macros_lay.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()
        for m in self.project.macros:
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 2, 0, 2)
            steps_desc = " → ".join(f"{s.action}({s.param})" if s.param else s.action for s in m.steps)
            lbl = QLabel(f"<b>{m.emoji} {m.name}</b>  <span style='color:#94a3b8;font-size:11px;'>{steps_desc}</span>")
            btn = QPushButton("▶ Run")
            btn.setObjectName("accentActionBtn")
            btn.setFixedWidth(84)
            btn.clicked.connect(lambda _c=False, mid=m.id: self.macro_triggered.emit(mid))
            rl.addWidget(lbl, 1)
            rl.addWidget(btn)
            self._macros_lay.addWidget(row)

    def _add_custom_macro(self) -> None:
        name, ok = QInputDialog.getText(self, "New Macro", "Macro name:", text="Clip + Air Horn")
        if not ok or not name.strip():
            return
        self.project.macros.append(
            MacroConfig(
                name=name.strip(),
                emoji="⚡",
                color="#53fc18",
                steps=[
                    MacroStep(action="play_sound", param="airhorn"),
                    MacroStep(action="save_replay", param="", delay_ms=200),
                ],
            )
        )
        self.refresh_macros()
        self.status_message.emit(f"Added macro '{name.strip()}' (also available on Phone Remote!)")

    def _export_pack(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Studio One Pack", "MyStudio.s1pack", "Studio Pack (*.s1pack)")
        if not path:
            return
        ok, res = export_studio_pack(self.project, path, plugins_dir=self.plugin_manager.plugins_dir)
        self.status_message.emit(f"Exported Studio Pack → {os.path.basename(res)}" if ok else res)

    def _import_pack(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Studio One Pack", "", "Studio Pack (*.s1pack)")
        if not path:
            return
        proj, msg = import_studio_pack(path, plugins_dir=self.plugin_manager.plugins_dir)
        if proj is not None:
            self.studio_pack_imported.emit(proj)
        self.status_message.emit(msg)

    # ------------------------------------------------------------------
    # Tab 4: Dual 9:16 Vertical Engine & Auto Scene Switcher
    # ------------------------------------------------------------------
    def _build_vertical_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setSpacing(14)

        vd = self.project.vertical_dual
        v_card = SettingsCard("Dual Canvas — Simultaneous 16:9 + Vertical 9:16 (TikTok / Shorts)")
        self.vert_layout_combo = QComboBox()
        self.vert_layout_combo.addItem("Split Facecam Top + Gameplay Bottom (9:16)", "split_cam")
        self.vert_layout_combo.addItem("Blurred Full-Bleed Backdrop + Centered 16:9", "blur_fill")
        vi = self.vert_layout_combo.findData(vd.layout)
        if vi >= 0:
            self.vert_layout_combo.setCurrentIndex(vi)
        self.vert_layout_combo.currentIndexChanged.connect(
            lambda _: setattr(self.project.vertical_dual, "layout", str(self.vert_layout_combo.currentData()))
        )
        v_card.add_row("Vertical 9:16 layout", self.vert_layout_combo)

        self.vert_vbr = QSpinBox()
        self.vert_vbr.setRange(2000, 12000)
        self.vert_vbr.setSingleStep(500)
        self.vert_vbr.setSuffix(" kbps")
        self.vert_vbr.setValue(vd.bitrate_kbps)
        self.vert_vbr.valueChanged.connect(lambda v: setattr(self.project.vertical_dual, "bitrate_kbps", int(v)))
        v_card.add_row("Vertical bitrate", self.vert_vbr)

        self.vert_url = QLineEdit(vd.dual_stream_url)
        self.vert_url.setPlaceholderText("TikTok / YouTube Shorts RTMP URL")
        self.vert_url.setFixedWidth(250)
        self.vert_url.textChanged.connect(lambda t: setattr(self.project.vertical_dual, "dual_stream_url", t.strip()))
        v_card.add_row("Vertical RTMP URL", self.vert_url)

        self.vert_key = QLineEdit(vd.dual_stream_key)
        self.vert_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.vert_key.setPlaceholderText("Vertical stream key")
        self.vert_key.setFixedWidth(250)
        self.vert_key.textChanged.connect(lambda t: setattr(self.project.vertical_dual, "dual_stream_key", t.strip()))
        v_card.add_row("Vertical stream key", self.vert_key)

        self.auto_vert_replay = ToggleSwitch(vd.auto_vertical_replay)
        self.auto_vert_replay.toggled.connect(lambda v: setattr(self.project.vertical_dual, "auto_vertical_replay", v))
        v_card.add_row(
            "Auto-export 9:16 Instant Replays",
            self.auto_vert_replay,
            "Every time you hit Save Replay (Ctrl+F10), also saves a ready-to-post 9:16 TikTok MP4",
        )

        act_row = QWidget()
        al = QHBoxLayout(act_row)
        al.setContentsMargins(0, 0, 0, 0)
        self.btn_vert_rec = QPushButton("⏺ Start 9:16 Dual Recording")
        self.btn_vert_rec.clicked.connect(self.vertical_record_toggled.emit)
        self.btn_vert_stream = QPushButton("📡 Start 9:16 Dual Live Stream")
        self.btn_vert_stream.clicked.connect(self.vertical_stream_toggled.emit)
        al.addWidget(self.btn_vert_rec)
        al.addWidget(self.btn_vert_stream)
        al.addStretch(1)
        v_card.add_row("Dual 9:16 controls", act_row)
        lay.addWidget(v_card)

        # Auto Scene Switcher card
        sw = self.project.auto_switcher
        sw_card = SettingsCard("Auto Scene Switcher (Game Window Watcher)")
        self.sw_toggle = ToggleSwitch(sw.enabled)
        self.sw_toggle.toggled.connect(lambda v: setattr(self.project.auto_switcher, "enabled", v))
        sw_card.add_row(
            "Enable Auto Scene Switcher",
            self.sw_toggle,
            "Automatically switches to your In-Game scene when a game is active, and back when you Alt-Tab",
        )
        self.sw_game_edit = QLineEdit(sw.game_scene_name)
        self.sw_game_edit.setFixedWidth(200)
        self.sw_game_edit.textChanged.connect(lambda t: setattr(self.project.auto_switcher, "game_scene_name", t.strip()))
        sw_card.add_row("In-Game scene name", self.sw_game_edit)

        self.sw_idle_edit = QLineEdit(sw.idle_scene_name)
        self.sw_idle_edit.setFixedWidth(200)
        self.sw_idle_edit.textChanged.connect(lambda t: setattr(self.project.auto_switcher, "idle_scene_name", t.strip()))
        sw_card.add_row("Idle / Chatting scene name", self.sw_idle_edit)
        lay.addWidget(sw_card)
        lay.addStretch(1)

        scroll.setWidget(inner)
        return scroll
