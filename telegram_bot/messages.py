"""Teks pesan Telegram (seluruhnya Bahasa Indonesia)."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from config import APP_NAME, STRATEGIES, WIB_OFFSET_HOURS
from scanner.models import BULL, ST_DIPANTAU, ST_MENUNGGU, Signal, direction_label

from .keyboards import liquidity_label

DISCLAIMER = "Catatan: Signal merupakan hasil analisis teknikal, bukan jaminan profit."
LIMITATION_NOTE = (
    "ℹ️ Bot berjalan di GitHub Actions: tombol dan pemindaian hanya diproses saat "
    "workflow aktif, sehingga respons bisa tertunda beberapa menit."
)


def fmt_price(x: float) -> str:
    """Format harga dengan presisi sesuai magnitudo (koin murah butuh banyak desimal)."""
    if x is None or not math.isfinite(x) or x <= 0:
        return "-"
    if x >= 1000:
        decimals = 2
    elif x >= 1:
        decimals = 4
    else:
        decimals = min(10, int(-math.floor(math.log10(x))) + 4)
    text = f"{x:.{decimals}f}"
    whole, _, frac = text.partition(".")
    frac = frac.rstrip("0").ljust(2, "0")
    return f"{whole}.{frac}"


def fmt_ts_wib(ts: Optional[float]) -> str:
    if not ts:
        return "belum pernah"
    tz = timezone(timedelta(hours=WIB_OFFSET_HOURS))
    return datetime.fromtimestamp(ts, tz=tz).strftime("%d-%m-%Y %H:%M WIB")


def fmt_rr(rr: float) -> str:
    return f"1:{rr:g}"


def format_signal(signal: Signal) -> str:
    bull = signal.direction == BULL
    arah = direction_label(signal.direction)
    dot = "🟢" if bull else "🔴"
    sisi = "Bullish" if bull else "Bearish"
    return (
        f"🔥 {APP_NAME}\n\n"
        f"{dot} SIGNAL {arah} — {signal.symbol}\n\n"
        f"📊 HIGHER TIMEFRAME: {signal.htf}\n"
        f"✅ {sisi} Order Block\n"
        f"✅ OB + Imbalance\n"
        f"✅ {sisi} BOS\n\n"
        f"📊 LOWER TIMEFRAME: {signal.ltf}\n"
        f"✅ {sisi} Order Block\n"
        f"✅ OB + Imbalance\n"
        f"✅ {sisi} CHoCH\n\n"
        f"📍 ENTRY ZONE:\n{fmt_price(signal.entry_low)} – {fmt_price(signal.entry_high)}\n\n"
        f"🛑 STOP LOSS:\n{fmt_price(signal.stop_loss)}\n\n"
        f"🎯 TAKE PROFIT:\n{fmt_price(signal.take_profit)}\n\n"
        f"⚖️ RISK REWARD: {fmt_rr(signal.rr)}\n\n"
        f"🕒 Candle {signal.ltf} menyentuh OB: {fmt_ts_wib(signal.entry_ts)}\n"
        f"📌 STATUS: SELURUH KONDISI TERKONFIRMASI\n\n"
        f"{DISCLAIMER}"
    )


def format_signal_brief(d: Dict[str, Any]) -> str:
    s = Signal.from_dict(d)
    arah = direction_label(s.direction)
    dot = "🟢" if s.direction == BULL else "🔴"
    return (
        f"{dot} {arah} {s.symbol} ({s.htf} → {s.ltf})\n"
        f"   Entry: {fmt_price(s.entry_low)} – {fmt_price(s.entry_high)}\n"
        f"   SL: {fmt_price(s.stop_loss)} | TP: {fmt_price(s.take_profit)} | RR {fmt_rr(s.rr)}\n"
        f"   OB HTF: {fmt_price(s.htf_ob_bottom)} – {fmt_price(s.htf_ob_top)} | "
        f"OB LTF: {fmt_price(s.ltf_ob_bottom)} – {fmt_price(s.ltf_ob_top)}\n"
        f"   Analisis: OB + FVG + BOS ({s.htf}), OB + FVG + CHoCH ({s.ltf})\n"
        f"   Waktu: {fmt_ts_wib(s.entry_ts)}"
    )


# ----------------------------------------------------------------------
# Pesan respons tombol
# ----------------------------------------------------------------------
def text_unauthorized() -> str:
    return "⛔ Akses ditolak. Bot ini hanya dapat dikontrol oleh pemilik yang terdaftar."


def text_unknown() -> str:
    return "❓ Perintah tidak dikenali. Silakan gunakan tombol menu di bagian bawah layar."


def text_main_menu() -> str:
    return f"🏠 Menu Utama {APP_NAME}\nPilih salah satu tombol di bawah."


def text_scanner_started(already_active: bool, enabled_labels: list) -> str:
    head = "🔎 Scanner sudah dalam keadaan AKTIF." if already_active else "🔎 Scanner DIAKTIFKAN."
    if enabled_labels:
        strat = "Strategi aktif: " + ", ".join(enabled_labels) + "."
        timing = (
            "Pemindaian dimulai pada siklus workflow ini juga, lalu berulang pada "
            "setiap siklus terjadwal GitHub Actions (sekitar tiap 5 menit, dapat "
            "tertunda). Signal dikirim otomatis saat semua syarat terpenuhi."
        )
    else:
        strat = "⚠️ Belum ada strategi yang aktif. Aktifkan minimal satu di ⚙️ Pengaturan Strategi."
        timing = "Scanner baru akan memindai setelah ada strategi aktif."
    return f"{head}\n{strat}\n{timing}\n\n{LIMITATION_NOTE}"


def text_scanner_stopped(was_active: bool) -> str:
    head = "⏸️ Scanner DIHENTIKAN." if was_active else "⏸️ Scanner memang sedang tidak aktif."
    return (
        f"{head}\nTidak ada pemindaian dan tidak ada signal baru sampai Anda menekan "
        "🔎 Mulai Scanner. Pengaturan dan riwayat signal tetap tersimpan."
    )


def text_settings(settings: Dict[str, Any]) -> str:
    flags = settings["strategies"]
    lines = ["⚙️ PENGATURAN STRATEGI", ""]
    for s in STRATEGIES:
        lines.append(f"• {s.label}: {'ON ✅' if flags.get(s.id) else 'OFF ⛔'}")
    lines += [
        f"• Risk Reward: 1:{settings['rr']:g}",
        f"• Buffer Stop Loss: {settings['sl_buffer_pct']:.2f}%",
        f"• Filter likuiditas: {liquidity_label(settings['min_turnover_usdt'])} (turnover 24 jam)",
        "",
        "Tekan tombol untuk mengubah. Perubahan tersimpan permanen dan berlaku pada "
        "pemindaian berikutnya.",
    ]
    return "\n".join(lines)


def text_rr_menu(settings: Dict[str, Any]) -> str:
    return (
        f"⚖️ RISK REWARD\nSaat ini: 1:{settings['rr']:g}\n"
        "Pilih rasio. TP dihitung dari tepi zona OB LTF yang paling jauh dari SL."
    )


def text_buffer_menu(settings: Dict[str, Any]) -> str:
    return (
        f"🛡️ BUFFER STOP LOSS\nSaat ini: {settings['sl_buffer_pct']:.2f}% dari harga\n"
        "Buffer ditambahkan di luar batas OB LTF untuk menentukan Stop Loss."
    )


def text_liquidity_menu(settings: Dict[str, Any]) -> str:
    return (
        f"💧 FILTER LIKUIDITAS\nSaat ini: {liquidity_label(settings['min_turnover_usdt'])}\n"
        "Pair dengan turnover 24 jam di bawah batas ini tidak dianalisis."
    )


def text_status(state_data: Dict[str, Any]) -> str:
    sc = state_data["scanner"]
    stats = state_data["stats"]
    settings = state_data["settings"]
    setups = state_data["setups"].values()
    menunggu = sum(1 for s in setups if s["status"] == ST_MENUNGGU)
    dipantau = sum(1 for s in setups if s["status"] == ST_DIPANTAU)
    summ = sc.get("last_summary") or {}
    aktif = [s.label for s in STRATEGIES if settings["strategies"].get(s.id)]

    lines = [
        "📊 STATUS SCANNER",
        "",
        f"Status: {'🟢 AKTIF' if sc.get('active') else '🔴 BERHENTI'}",
        f"Strategi aktif: {', '.join(aktif) if aktif else 'tidak ada'}",
    ]
    if summ:
        lines += [
            f"Pair layak (lolos filter): {summ.get('eligible', 0)} "
            f"dari {summ.get('total_contracts', 0)} kontrak",
            f"Pair dipindai pada putaran terakhir: {summ.get('scanned', 0)}",
        ]
    else:
        lines.append("Pair dipindai: belum ada pemindaian")
    lines += [
        f"Setup HTF aktif ditemukan: {menunggu + dipantau} "
        f"(total tercatat sejak awal: {stats['setup_valid']})",
        f"OB HTF yang sedang ditunggu: {menunggu}",
        f"Setup LTF yang sedang dipantau: {dipantau}",
        f"Sinyal terkirim: {stats['sent']}",
        f"Pemindaian terakhir: {fmt_ts_wib(sc.get('last_scan_ts'))}",
    ]
    if summ.get("budget_hit"):
        lines.append("⏱️ Putaran dibatasi waktu; pair sisanya dilanjutkan pada putaran berikutnya.")
    if summ.get("errors"):
        lines.append(f"⚠️ Pair dengan error data pada putaran terakhir: {summ['errors']}")
    if summ.get("note"):
        lines.append(f"⚠️ {summ['note']}")
    lines += ["", LIMITATION_NOTE]
    return "\n".join(lines)


def text_stats(state_data: Dict[str, Any]) -> str:
    st = state_data["stats"]
    return (
        "📈 STATISTIK SIGNAL\n\n"
        f"🟢 Signal LONG: {st['long']}\n"
        f"🔴 Signal SHORT: {st['short']}\n"
        f"✅ Setup valid tercatat: {st['setup_valid']}\n"
        f"❌ Setup invalid/kedaluwarsa: {st['setup_invalid']}\n"
        f"📨 Total signal terkirim: {st['sent']}\n\n"
        "Statistik ini hanya menghitung jumlah, bukan hasil profit/loss. Bot belum "
        "melakukan backtest, jadi tidak ada klaim profitabilitas."
    )


def text_latest(state_data: Dict[str, Any], limit: int = 5) -> str:
    recent = state_data["recent_signals"][-limit:]
    if not recent:
        return "📡 SINYAL TERBARU\n\nBelum ada signal yang terkirim."
    blocks = [format_signal_brief(d) for d in reversed(recent)]
    return "📡 SINYAL TERBARU\n\n" + "\n\n".join(blocks)


def text_pairs(state_data: Dict[str, Any], max_active: int = 60, max_idle: int = 40) -> str:
    pairs = state_data["pairs"]
    summ = state_data["scanner"].get("last_summary") or {}
    settings = state_data["settings"]
    if not pairs:
        return (
            "💹 DAFTAR PAIR\n\nBelum ada pair yang dipindai. Tekan 🔎 Mulai Scanner dan "
            "tunggu siklus workflow berikutnya."
        )
    idle_text = "tidak ada setup aktif"
    active = sorted((s, v["s"]) for s, v in pairs.items() if v["s"] != idle_text)
    idle = sorted(s for s, v in pairs.items() if v["s"] == idle_text)
    lines = [
        "💹 DAFTAR PAIR",
        f"Filter likuiditas: {liquidity_label(settings['min_turnover_usdt'])}",
        f"Pair layak terakhir: {summ.get('eligible', '-')} | status tersimpan: {len(pairs)}",
        "",
        f"🎯 Pair dengan status khusus ({len(active)}):",
    ]
    if active:
        for sym, text in active[:max_active]:
            lines.append(f"• {sym} — {text}")
        if len(active) > max_active:
            lines.append(f"… dan {len(active) - max_active} pair lainnya")
    else:
        lines.append("• belum ada setup aktif")
    lines += ["", f"⚪ Dipantau tanpa setup aktif ({len(idle)}):"]
    if idle:
        lines.append(", ".join(idle[:max_idle]) + (" …" if len(idle) > max_idle else ""))
    return "\n".join(lines)


def text_help() -> str:
    return (
        f"ℹ️ BANTUAN {APP_NAME}\n\n"
        "Bot ini HANYA menganalisis market dan mengirim signal. Bot tidak membuka, "
        "menutup, atau mengeksekusi order apa pun.\n\n"
        "🔎 Mulai Scanner — aktifkan pemindaian semua pair USDT-M Futures MEXC.\n"
        "⏸️ Hentikan Scanner — hentikan pemindaian.\n"
        "⚙️ Pengaturan Strategi — ON/OFF D1→H1, H4→M15, H1→M5; atur Risk Reward, "
        "Buffer Stop Loss, dan Filter Likuiditas.\n"
        "📊 Status Scanner — status, jumlah pair, setup, dan waktu scan terakhir.\n"
        "📡 Sinyal Terbaru — daftar signal terakhir beserta detail analisis.\n"
        "📈 Statistik Signal — jumlah LONG, SHORT, setup valid/invalid, signal terkirim.\n"
        "💹 Daftar Pair — pair yang dipantau dan status analisisnya.\n\n"
        "Cara kerja signal: (1) HTF harus punya Order Block + FVG + BOS; (2) tunggu "
        "harga menyentuh OB HTF; (3) di LTF harus terbentuk Order Block + FVG + CHoCH; "
        "(4) signal dikirim saat harga masuk ke OB LTF. Semua memakai candle yang "
        "sudah close.\n\n"
        "⚠️ Keterbatasan: bot berjalan di GitHub Actions, bukan server yang selalu "
        "hidup. Tombol hanya diproses saat workflow berjalan (jadwal sekitar tiap 5 "
        "menit, kadang tertunda). Signal dikirim setelah candle penyentuh OB close, "
        "jadi bukan eksekusi instan.\n\n"
        f"{DISCLAIMER}"
    )
