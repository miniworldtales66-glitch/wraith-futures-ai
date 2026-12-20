"""Penanganan pesan/tombol Telegram.

Setiap tombol keyboard menghasilkan pesan teks biasa (ReplyKeyboard). Handler
ini murni logika: menerima teks, mengubah state, dan mengembalikan balasan.
Pengiriman dilakukan oleh ``main.py`` sehingga mudah diuji tanpa jaringan.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from config import (
    BUFFER_OPTIONS,
    LIQUIDITY_OPTIONS,
    RR_OPTIONS,
    STRATEGIES,
)
from storage.state_manager import StateManager

from . import keyboards as kb
from . import messages as msg


@dataclass
class Reply:
    text: str
    menu: Optional[str] = "utama"  # None = tanpa keyboard (mis. akses ditolak)


@dataclass
class BotContext:
    state: StateManager
    allowed_chat_ids: Sequence[int] = ()
    admin_ids: Sequence[int] = ()
    force_scan: bool = False  # diset True saat tombol Mulai Scanner ditekan


def normalize(text: str) -> str:
    t = (text or "").replace("\ufe0f", "").replace("->", "→")
    t = re.sub(r"\s+", " ", t).strip().lower()
    return t


def is_authorized(
    message: Dict[str, Any], allowed: Sequence[int], admins: Sequence[int]
) -> bool:
    """Hanya pemilik terdaftar yang boleh mengontrol bot."""
    if not allowed and not admins:
        return False
    chat_id = (message.get("chat") or {}).get("id")
    user_id = (message.get("from") or {}).get("id")
    if admins and user_id not in admins:
        return False
    if allowed and chat_id not in allowed:
        return False
    return True


def _set_menu(ctx: BotContext, menu: str) -> str:
    ctx.state.set_menu(menu)
    return menu


def _enabled_labels(state: StateManager) -> List[str]:
    flags = state.settings["strategies"]
    return [s.label for s in STRATEGIES if flags.get(s.id)]


# ----------------------------------------------------------------------
# Aksi tombol
# ----------------------------------------------------------------------
def _act_start(ctx: BotContext) -> List[Reply]:
    already = bool(ctx.state.scanner.get("active"))
    if not already:
        ctx.state.set_scanner_active(True)
    ctx.force_scan = True
    return [
        Reply(
            msg.text_scanner_started(already, _enabled_labels(ctx.state)),
            _set_menu(ctx, "utama"),
        )
    ]


def _act_stop(ctx: BotContext) -> List[Reply]:
    was_active = bool(ctx.state.scanner.get("active"))
    if was_active:
        ctx.state.set_scanner_active(False)
    return [Reply(msg.text_scanner_stopped(was_active), _set_menu(ctx, "utama"))]


def _act_settings(ctx: BotContext) -> List[Reply]:
    return [Reply(msg.text_settings(ctx.state.settings), _set_menu(ctx, "pengaturan"))]


def _act_status(ctx: BotContext) -> List[Reply]:
    return [Reply(msg.text_status(ctx.state.data), ctx.state.menu)]


def _act_latest(ctx: BotContext) -> List[Reply]:
    return [Reply(msg.text_latest(ctx.state.data), ctx.state.menu)]


def _act_stats(ctx: BotContext) -> List[Reply]:
    return [Reply(msg.text_stats(ctx.state.data), ctx.state.menu)]


def _act_pairs(ctx: BotContext) -> List[Reply]:
    return [Reply(msg.text_pairs(ctx.state.data), ctx.state.menu)]


def _act_help(ctx: BotContext) -> List[Reply]:
    return [Reply(msg.text_help(), ctx.state.menu)]


def _act_rr_menu(ctx: BotContext) -> List[Reply]:
    return [Reply(msg.text_rr_menu(ctx.state.settings), _set_menu(ctx, "rr"))]


def _act_buffer_menu(ctx: BotContext) -> List[Reply]:
    return [Reply(msg.text_buffer_menu(ctx.state.settings), _set_menu(ctx, "buffer"))]


def _act_liquidity_menu(ctx: BotContext) -> List[Reply]:
    return [
        Reply(msg.text_liquidity_menu(ctx.state.settings), _set_menu(ctx, "likuiditas"))
    ]


def _act_back_main(ctx: BotContext) -> List[Reply]:
    return [Reply(msg.text_main_menu(), _set_menu(ctx, "utama"))]


def _act_back_settings(ctx: BotContext) -> List[Reply]:
    return _act_settings(ctx)


_EXACT_ACTIONS = {
    kb.BTN_MULAI: _act_start,
    kb.BTN_HENTI: _act_stop,
    kb.BTN_PENGATURAN: _act_settings,
    kb.BTN_STATUS: _act_status,
    kb.BTN_SINYAL: _act_latest,
    kb.BTN_STATISTIK: _act_stats,
    kb.BTN_PAIR: _act_pairs,
    kb.BTN_BANTUAN: _act_help,
    kb.BTN_RR: _act_rr_menu,
    kb.BTN_BUFFER: _act_buffer_menu,
    kb.BTN_LIKUIDITAS: _act_liquidity_menu,
    kb.BTN_KEMBALI_UTAMA: _act_back_main,
    kb.BTN_KEMBALI_PENGATURAN: _act_back_settings,
}
EXACT_ACTIONS = {normalize(label): fn for label, fn in _EXACT_ACTIONS.items()}

_RR_RE = re.compile(r"^(?:✅\s*)?rr\s*1:(\d+(?:\.\d+)?)$")
_BUFFER_RE = re.compile(r"^(?:✅\s*)?buffer\s*(\d+(?:\.\d+)?)%$")
_LIQ_LABELS = {normalize(kb.liquidity_label(v)): v for v in LIQUIDITY_OPTIONS}


def _match_option(value: float, options: Sequence[float]) -> Optional[float]:
    for opt in options:
        if abs(float(opt) - value) < 1e-9:
            return float(opt)
    return None


def _try_toggle(t: str, ctx: BotContext) -> Optional[List[Reply]]:
    for s in STRATEGIES:
        if t.startswith(normalize(s.label)):
            new_value = ctx.state.toggle_strategy(s.id)
            note = ""
            if not any(ctx.state.settings["strategies"].values()):
                note = "\n⚠️ Semua strategi OFF — scanner tidak akan menghasilkan signal."
            text = (
                f"{'✅' if new_value else '⛔'} Strategi {s.label} sekarang "
                f"{'ON' if new_value else 'OFF'}. Tersimpan permanen.{note}\n\n"
                + msg.text_settings(ctx.state.settings)
            )
            return [Reply(text, _set_menu(ctx, "pengaturan"))]
    return None


def _try_option(t: str, ctx: BotContext) -> Optional[List[Reply]]:
    m = _RR_RE.match(t)
    if m:
        rr = _match_option(float(m.group(1)), RR_OPTIONS)
        if rr is not None:
            ctx.state.set_rr(int(rr) if rr == int(rr) else rr)
            text = f"✅ Risk Reward diubah menjadi 1:{rr:g}. Tersimpan permanen.\n\n"
            return [Reply(text + msg.text_settings(ctx.state.settings), _set_menu(ctx, "pengaturan"))]
    m = _BUFFER_RE.match(t)
    if m:
        buf = _match_option(float(m.group(1)), BUFFER_OPTIONS)
        if buf is not None:
            ctx.state.set_sl_buffer(buf)
            text = f"✅ Buffer Stop Loss diubah menjadi {buf:.2f}%. Tersimpan permanen.\n\n"
            return [Reply(text + msg.text_settings(ctx.state.settings), _set_menu(ctx, "pengaturan"))]
    key = t[1:].strip() if t.startswith("✅") else t
    if key in _LIQ_LABELS:
        value = _LIQ_LABELS[key]
        ctx.state.set_min_turnover(value)
        text = (
            f"✅ Filter likuiditas diubah menjadi {kb.liquidity_label(value)}. "
            "Tersimpan permanen.\n\n"
        )
        return [Reply(text + msg.text_settings(ctx.state.settings), _set_menu(ctx, "pengaturan"))]
    return None


def handle_text(text: str, ctx: BotContext) -> List[Reply]:
    t = normalize(text)
    if t in ("/start", "/menu", "menu", "start"):
        return _act_back_main(ctx)
    if t == "/help":
        return _act_help(ctx)
    action = EXACT_ACTIONS.get(t)
    if action is not None:
        return action(ctx)
    for finder in (_try_toggle, _try_option):
        replies = finder(t, ctx)
        if replies is not None:
            return replies
    return [Reply(msg.text_unknown(), ctx.state.menu)]


def process_update(update: Dict[str, Any], ctx: BotContext) -> List[Tuple[int, Reply]]:
    """Proses satu update Telegram. Mengembalikan daftar (chat_id, Reply)."""
    message = update.get("message")
    if not isinstance(message, dict):
        return []
    chat_id = (message.get("chat") or {}).get("id")
    if chat_id is None:
        return []
    if not is_authorized(message, ctx.allowed_chat_ids, ctx.admin_ids):
        return [(chat_id, Reply(msg.text_unauthorized(), None))]
    text = message.get("text")
    if not isinstance(text, str) or not text.strip():
        return [(chat_id, Reply(msg.text_unknown(), ctx.state.menu))]
    return [(chat_id, r) for r in handle_text(text, ctx)]


def keyboard_for_reply(reply: Reply, ctx: BotContext) -> Optional[dict]:
    if reply.menu is None:
        return None
    return kb.keyboard_for(reply.menu, ctx.state.settings)
