"""Struktur data bersama untuk modul scanner."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Optional

BULL = 1
BEAR = -1

# Status siklus hidup setup HTF
ST_MENUNGGU = "menunggu"        # OB HTF valid, menunggu harga kembali ke zona
ST_DIPANTAU = "dipantau"        # OB HTF tersentuh, LTF sedang dipantau
ST_SINYAL = "sinyal"            # signal sudah terkirim
ST_INVALID = "invalid"          # OB HTF diinvalidasi (close menembus zona)
ST_KEDALUWARSA = "kedaluwarsa"  # terlalu lama / tidak lagi relevan

TERMINAL_STATUSES = (ST_SINYAL, ST_INVALID, ST_KEDALUWARSA)


def direction_label(direction: int) -> str:
    return "LONG" if direction == BULL else "SHORT"


@dataclass(frozen=True)
class Candle:
    ts: int       # waktu BUKA candle (detik, UTC)
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass(frozen=True)
class Swing:
    index: int
    price: float
    kind: str          # "high" | "low"
    confirmed_at: int  # indeks candle saat swing baru dapat diketahui


@dataclass(frozen=True)
class StructureEvent:
    kind: str          # "BOS" | "CHOCH"
    direction: int     # BULL / BEAR
    index: int         # candle close yang menembus level
    level: float       # level swing yang ditembus
    swing_index: int   # indeks swing yang ditembus


@dataclass(frozen=True)
class FVG:
    direction: int
    first_index: int   # candle pertama dari tiga candle (i-1)
    mid_index: int     # candle tengah (i); FVG terkonfirmasi di i+1
    top: float
    bottom: float


@dataclass(frozen=True)
class OrderBlock:
    direction: int
    index: int
    ts: int
    top: float
    bottom: float


@dataclass(frozen=True)
class SMCSetup:
    direction: int
    event: StructureEvent
    ob: OrderBlock
    fvg: FVG
    confirmed_index: int  # indeks tempat OB + FVG + BOS/CHoCH semuanya sudah diketahui


@dataclass
class ZoneState:
    touch_index: Optional[int] = None
    invalid_index: Optional[int] = None


@dataclass
class TradePlan:
    direction: int
    entry_low: float
    entry_high: float
    stop_loss: float
    take_profit: float
    rr: float
    risk_pct: float


@dataclass
class SetupRecord:
    """Ringkasan setup HTF untuk registry/status/daftar pair."""
    setup_id: str
    symbol: str
    htf: str
    ltf: str
    direction: int
    ob_top: float
    ob_bottom: float
    ob_ts: int
    status: str
    touch_ts: Optional[int] = None
    ltf_state: str = ""
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Signal:
    symbol: str
    htf: str
    ltf: str
    direction: int
    setup_id: str
    entry_ts: int            # waktu buka candle LTF yang menyentuh OB LTF
    entry_low: float
    entry_high: float
    stop_loss: float
    take_profit: float
    rr: float
    risk_pct: float
    htf_ob_top: float
    htf_ob_bottom: float
    ltf_ob_top: float
    ltf_ob_bottom: float
    created_ts: int = 0

    @property
    def key(self) -> str:
        return (
            f"{self.symbol}|{self.htf}|{self.ltf}|{self.entry_ts}|"
            f"{direction_label(self.direction)}|{self.setup_id}"
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "Signal":
        fields = Signal.__dataclass_fields__.keys()
        return Signal(**{k: d[k] for k in fields if k in d})
