"""Keyboard Telegram (ReplyKeyboardMarkup persisten, bukan perintah slash)."""

from __future__ import annotations

from typing import Dict, List

from config import (
    BUFFER_OPTIONS,
    LIQUIDITY_OPTIONS,
    RR_OPTIONS,
    STRATEGIES,
)

# Label menu utama (dipakai juga oleh handler untuk mencocokkan teks tombol)
BTN_MULAI = "🔎 Mulai Scanner"
BTN_HENTI = "⏸️ Hentikan Scanner"
BTN_PENGATURAN = "⚙️ Pengaturan Strategi"
BTN_STATUS = "📊 Status Scanner"
BTN_SINYAL = "📡 Sinyal Terbaru"
BTN_STATISTIK = "📈 Statistik Signal"
BTN_PAIR = "💹 Daftar Pair"
BTN_BANTUAN = "ℹ️ Bantuan"

BTN_RR = "⚖️ Risk Reward"
BTN_BUFFER = "🛡️ Buffer Stop Loss"
BTN_LIKUIDITAS = "💧 Filter Likuiditas"
BTN_KEMBALI_UTAMA = "⬅️ Kembali ke Menu Utama"
BTN_KEMBALI_PENGATURAN = "⬅️ Kembali ke Pengaturan"


def _markup(rows: List[List[str]]) -> dict:
    return {
        "keyboard": [[{"text": text} for text in row] for row in rows],
        "resize_keyboard": True,
        "is_persistent": True,
        "input_field_placeholder": "Pilih menu di bawah",
    }


def format_idr_short(value: float) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:g} jt"
    return f"{value / 1_000:g} rb"


def liquidity_label(value: float) -> str:
    return f"≥ {format_idr_short(value)} USDT"


def rr_label(value: float) -> str:
    return f"RR 1:{value:g}"


def buffer_label(value: float) -> str:
    return f"Buffer {value:.2f}%"


def main_menu() -> dict:
    return _markup(
        [
            [BTN_MULAI, BTN_HENTI],
            [BTN_PENGATURAN, BTN_STATUS],
            [BTN_SINYAL, BTN_STATISTIK],
            [BTN_PAIR, BTN_BANTUAN],
        ]
    )


def toggle_label(label: str, enabled: bool) -> str:
    return f"{label}: {'ON ✅' if enabled else 'OFF ⛔'}"


def settings_menu(settings: Dict) -> dict:
    flags = settings["strategies"]
    rows = [[toggle_label(s.label, bool(flags.get(s.id))) for s in STRATEGIES]]
    rows.append([BTN_RR, BTN_BUFFER])
    rows.append([BTN_LIKUIDITAS])
    rows.append([BTN_KEMBALI_UTAMA])
    return _markup(rows)


def _selected(label: str, selected: bool) -> str:
    return f"✅ {label}" if selected else label


def rr_menu(settings: Dict) -> dict:
    current = float(settings["rr"])
    buttons = [_selected(rr_label(v), float(v) == current) for v in RR_OPTIONS]
    return _markup([buttons, [BTN_KEMBALI_PENGATURAN]])


def buffer_menu(settings: Dict) -> dict:
    current = float(settings["sl_buffer_pct"])
    buttons = [
        _selected(buffer_label(v), abs(float(v) - current) < 1e-9) for v in BUFFER_OPTIONS
    ]
    rows = [buttons[:3], buttons[3:], [BTN_KEMBALI_PENGATURAN]]
    return _markup([r for r in rows if r])


def liquidity_menu(settings: Dict) -> dict:
    current = float(settings["min_turnover_usdt"])
    buttons = [
        _selected(liquidity_label(v), abs(float(v) - current) < 1e-6)
        for v in LIQUIDITY_OPTIONS
    ]
    rows = [buttons[:2], buttons[2:4], buttons[4:], [BTN_KEMBALI_PENGATURAN]]
    return _markup([r for r in rows if r])


def keyboard_for(menu: str, settings: Dict) -> dict:
    if menu == "pengaturan":
        return settings_menu(settings)
    if menu == "rr":
        return rr_menu(settings)
    if menu == "buffer":
        return buffer_menu(settings)
    if menu == "likuiditas":
        return liquidity_menu(settings)
    return main_menu()
