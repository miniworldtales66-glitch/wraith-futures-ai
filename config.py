"""Konfigurasi pusat WRAITH FUTURES AI.

Semua nilai di sini adalah DEFAULT. Pengaturan yang bisa diubah pengguna lewat
menu Telegram (strategi ON/OFF, Risk Reward, buffer SL, filter likuiditas)
disimpan secara persisten di ``state.json`` oleh ``storage/state_manager.py``.

PENTING: bot ini hanya menganalisis market dan mengirim signal. Tidak ada
kode untuk membuka/menutup posisi atau mengirim order, dan tidak ada API key
trading yang dipakai.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, Tuple

APP_NAME = "WRAITH FUTURES AI"
VERSION = "1.0.0"

# --------------------------------------------------------------------------
# MEXC USDT-M Futures (API publik, tanpa autentikasi)
# --------------------------------------------------------------------------
MEXC_BASE_URL = "https://contract.mexc.com"
REQUEST_TIMEOUT = (10, 25)  # (connect, read) dalam detik
MEXC_MIN_REQUEST_INTERVAL = 0.15  # detik antar request (anti rate limit)
MEXC_MAX_RETRIES = 3
MAX_CONSECUTIVE_API_ERRORS = 12  # hentikan pemindaian jika API terus gagal

# Pemetaan timeframe bot -> interval kline MEXC Futures
TF_INTERVAL: Dict[str, str] = {
    "D1": "Day1",
    "H4": "Hour4",
    "H1": "Min60",
    "M15": "Min15",
    "M5": "Min5",
}
TF_SECONDS: Dict[str, int] = {
    "D1": 86400,
    "H4": 14400,
    "H1": 3600,
    "M15": 900,
    "M5": 300,
}
# Jumlah candle yang diambil per timeframe
TF_CANDLE_COUNT: Dict[str, int] = {
    "D1": 200,
    "H4": 300,
    "H1": 300,
    "M15": 400,
    "M5": 500,
}
MIN_CANDLES = 80  # di bawah ini data dianggap tidak lengkap


# --------------------------------------------------------------------------
# Konfigurasi strategi multi-timeframe
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class StrategyConfig:
    id: str
    htf: str
    ltf: str
    label: str


STRATEGIES: Tuple[StrategyConfig, ...] = (
    StrategyConfig("D1_H1", "D1", "H1", "D1 → H1"),
    StrategyConfig("H4_M15", "H4", "M15", "H4 → M15"),
    StrategyConfig("H1_M5", "H1", "M5", "H1 → M5"),
)
STRATEGY_BY_ID: Dict[str, StrategyConfig] = {s.id: s for s in STRATEGIES}


# --------------------------------------------------------------------------
# Parameter deteksi SMC (terdokumentasi di README; bukan definisi universal)
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class SMCParams:
    swing_left: int = 3          # candle di kiri pivot
    swing_right: int = 3         # candle di kanan pivot (konfirmasi swing)
    ob_lookback: int = 3         # mundur maksimal dari candle low/high impuls
    fvg_max_gap: int = 3         # FVG harus mulai paling jauh N candle setelah OB
    fvg_min_pct: float = 0.0003  # ukuran FVG minimum (0.03% dari harga)
    ob_use_body: bool = False    # False: zona = high-low (dengan sumbu); True: body


SMC_PARAMS_BY_TF: Dict[str, SMCParams] = {
    "D1": SMCParams(swing_left=2, swing_right=2),
    "H4": SMCParams(swing_left=3, swing_right=3),
    "H1": SMCParams(swing_left=3, swing_right=3),
    "M15": SMCParams(swing_left=3, swing_right=3),
    "M5": SMCParams(swing_left=3, swing_right=3),
}


def get_smc_params(tf: str) -> SMCParams:
    return SMC_PARAMS_BY_TF.get(tf, SMCParams())


# --------------------------------------------------------------------------
# Siklus hidup setup
# --------------------------------------------------------------------------
# Umur maksimum setup HTF (dalam candle HTF sejak konfirmasi)
HTF_MAX_AGE_CANDLES: Dict[str, int] = {"D1": 60, "H4": 120, "H1": 150}
# Setelah OB HTF tersentuh, pantau LTF paling lama N candle HTF
HTF_MONITOR_MAX_CANDLES: Dict[str, int] = {"D1": 5, "H4": 8, "H1": 12}
# Signal hanya dikirim jika candle yang menyentuh OB LTF masih baru
SIGNAL_MAX_AGE_CANDLES = 3
# OB LTF wajib beririsan dengan zona OB HTF
REQUIRE_LTF_OVERLAP_HTF = True

# Penjaga kewajaran entry/SL/TP
MAX_ZONE_WIDTH_PCT = 2.5   # lebar zona OB LTF maksimum (% dari harga)
MAX_RISK_PCT = 3.0         # jarak entry-SL maksimum (% dari harga entry)


# --------------------------------------------------------------------------
# Pengaturan default pengguna (disimpan persisten di state)
# --------------------------------------------------------------------------
RR_OPTIONS: Tuple[int, ...] = (2, 3, 4, 5)
BUFFER_OPTIONS: Tuple[float, ...] = (0.05, 0.10, 0.20, 0.30, 0.50)  # % harga
LIQUIDITY_OPTIONS: Tuple[int, ...] = (
    250_000, 500_000, 1_000_000, 5_000_000, 10_000_000, 50_000_000,
)  # turnover 24 jam dalam USDT

DEFAULT_SETTINGS = {
    "strategies": {s.id: True for s in STRATEGIES},
    "rr": 4,
    "sl_buffer_pct": 0.10,
    "min_turnover_usdt": 1_000_000,
}


# --------------------------------------------------------------------------
# Pemindaian & penyimpanan
# --------------------------------------------------------------------------
SCAN_BUDGET_SECONDS = 150      # batas waktu satu putaran pemindaian
MIN_SCAN_INTERVAL_SECONDS = 240  # jangan scan ulang lebih cepat dari ini
LISTEN_SECONDS_DEFAULT = 0     # waktu tambahan "mendengarkan" tombol Telegram
TELEGRAM_POLL_TIMEOUT = 20     # detik long-polling getUpdates

MAX_RECENT_SIGNALS = 30
SIGNAL_KEY_RETENTION_DAYS = 14
TERMINAL_SETUP_RETENTION_DAYS = 14
ALIVE_SETUP_STALE_SECONDS = 2 * 86400
MAX_REGISTRY_SIZE = 3000

WIB_OFFSET_HOURS = 7  # tampilan waktu di pesan memakai WIB (UTC+7)


# --------------------------------------------------------------------------
# Rahasia & lingkungan (JANGAN pernah menulis token di kode)
# --------------------------------------------------------------------------
def env_str(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def get_bot_token() -> str:
    return env_str("BOT_TOKEN")


def get_allowed_chat_ids() -> Tuple[int, ...]:
    """TELEGRAM_CHAT_ID: satu atau beberapa ID dipisah koma."""
    raw = env_str("TELEGRAM_CHAT_ID")
    ids = []
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if part:
            try:
                ids.append(int(part))
            except ValueError:
                continue
    return tuple(ids)


def get_admin_ids() -> Tuple[int, ...]:
    """TELEGRAM_ADMIN_IDS (opsional): batasi kontrol ke user ID tertentu."""
    raw = env_str("TELEGRAM_ADMIN_IDS")
    ids = []
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if part:
            try:
                ids.append(int(part))
            except ValueError:
                continue
    return tuple(ids)


def get_state_dir() -> str:
    return env_str("WRAITH_STATE_DIR", "data")
