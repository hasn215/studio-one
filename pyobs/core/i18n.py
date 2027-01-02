"""Bilingual UI Translation & RTL Layout Engine (English & Arabic — العربية)."""

from __future__ import annotations

from typing import Dict


SUPPORTED_LANGUAGES = [
    ("en", "English"),
    ("ar", "العربية (Arabic RTL)"),
]


TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "en": {
        "nav_studio": "Live Studio",
        "nav_clips": "Clips",
        "nav_screenshots": "Screenshots",
        "nav_audio": "Audio & Voice",
        "nav_recording": "Recording",
        "nav_hotkeys": "Hotkeys",
        "nav_plugins": "Plugins & Packs",
        "nav_settings": "General",
        "btn_record": "⏺  Record",
        "btn_stop_rec": "⏹  Stop Rec",
        "btn_go_live": "📡  Go Live",
        "btn_end_live": "⏹  End Live",
        "btn_replay": "⏪  Replay",
        "btn_copy_discord": "📋  Copy for Discord",
        "btn_snap": "📸  Snap",
        "btn_compress": "🗜  Compress",
        "btn_virtual_cam": "📷  Virtual Cam",
        "btn_game_hud": "🎮  Game HUD",
        "btn_vertical": "📱  9:16 Dual",
        "status_offline": "● OFFLINE",
        "status_ready": "● READY",
        "lang_label": "App language",
    },
    "ar": {
        "nav_studio": "الاستوديو المباشر",
        "nav_clips": "المقاطع",
        "nav_screenshots": "لقطات الشاشة",
        "nav_audio": "الصوت ومغيّر الصوت",
        "nav_recording": "التسجيل",
        "nav_hotkeys": "الاختصارات",
        "nav_plugins": "الإضافات والحزم",
        "nav_settings": "الإعدادات العامة",
        "btn_record": "⏺  تسجيل",
        "btn_stop_rec": "⏹  إيقاف التسجيل",
        "btn_go_live": "📡  بدء البث",
        "btn_end_live": "⏹  إنهاء البث",
        "btn_replay": "⏪  إعادة فورية",
        "btn_copy_discord": "📋  نسخ لديسكورد",
        "btn_snap": "📸  لقطة",
        "btn_compress": "🗜  ضغط",
        "btn_virtual_cam": "📷  كاميرا افتراضية",
        "btn_game_hud": "🎮  شاشة اللعبة",
        "btn_vertical": "📱  بث عمودي 9:16",
        "status_offline": "● غير متصل",
        "status_ready": "● جاهز",
        "lang_label": "لغة التطبيق",
    },
}


def tr(key: str, lang: str = "en", fallback: str = "") -> str:
    code = "ar" if (lang or "en").lower().startswith("ar") else "en"
    return TRANSLATIONS.get(code, TRANSLATIONS["en"]).get(key, fallback or TRANSLATIONS["en"].get(key, key))


def is_rtl(lang: str) -> bool:
    return (lang or "en").lower().startswith("ar")
