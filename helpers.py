"""Data candle sintetis untuk tes (dibuat tangan, deterministik).

Skenario BULLISH lengkap:

* HTF (H4): swing high 105 ditembus (BOS) oleh candle impuls ke-7 yang berasal
  dari candle bearish ke-6 (OB bullish 98-101) dan meninggalkan FVG 101-104.
  Candle terakhir HTF menyentuh zona OB tersebut.
* LTF (M15): setelah menyentuh zona OB HTF terbentuk BOS bearish lalu CHoCH
  bullish yang berasal dari candle bearish (OB LTF 98.8-99.4) dengan FVG
  99.4-101.8. Candle terakhir menyentuh OB LTF -> entry signal.

Skenario BEARISH dibuat dengan mencerminkan harga (p' = 200 - p).
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

from scanner.models import Candle

Row = Tuple[float, float, float, float]

T0 = 1_700_006_400  # kelipatan 14400 (batas candle H4)
H4 = 14400
M15 = 900

# --- HTF (H4) ------------------------------------------------------------
HTF_ROWS: List[Row] = [
    (100, 101, 99, 100),
    (100, 102, 99.5, 101),
    (101, 105, 100.5, 104),     # swing high 105
    (104, 104.5, 102, 103),
    (103, 103.5, 101, 102),
    (102, 102.5, 100, 100.5),
    (100.5, 101, 98, 99),       # OB bullish (bearish candle) zona 98-101
    (99, 106, 98.8, 105.5),     # impuls: close 105.5 > 105 -> BOS bullish
    (105.5, 108, 104, 107),     # FVG bullish 101-104 (candle 6,7,8)
    (107, 109, 106, 108),
    (108, 108.5, 106.5, 107),
    (107, 107.5, 106, 106.5),
    (106.5, 107, 105.5, 106.8),
    (106.5, 106.8, 103, 103.5),
    (103.5, 104, 100.5, 101.5),  # indeks 14: menyentuh zona OB HTF
]
HTF_TOUCH_INDEX = 14
HTF_ZONE = (98.0, 101.0)  # (bawah, atas)

# --- LTF (M15), indeks 6 = candle pertama pada/ setelah sentuhan HTF ------
LTF_ROWS: List[Row] = [
    (104.0, 104.5, 103.5, 104.2),
    (104.2, 104.8, 104.0, 104.6),
    (104.6, 105.0, 104.2, 104.4),
    (104.4, 104.6, 103.6, 103.8),
    (103.8, 104.0, 103.0, 103.2),
    (103.2, 103.4, 102.0, 102.2),
    (102.2, 102.6, 101.0, 101.2),  # 6: menyentuh zona HTF (low 101)
    (101.2, 102.0, 101.1, 101.8),
    (101.8, 102.4, 101.5, 102.2),
    (102.2, 102.3, 100.0, 100.2),  # 9: BOS bearish
    (100.2, 100.5, 99.0, 99.2),
    (99.2, 99.6, 98.4, 98.6),
    (98.6, 99.0, 98.5, 98.9),
    (98.9, 99.8, 98.8, 99.6),
    (99.6, 100.6, 99.5, 100.4),
    (100.4, 101.4, 100.2, 101.0),  # 15: lower high 101.4
    (101.0, 101.1, 100.0, 100.3),
    (100.3, 100.9, 99.7, 100.1),
    (100.1, 100.3, 99.0, 99.2),
    (99.2, 99.4, 98.8, 99.0),      # 19: OB LTF bullish (bearish candle) 98.8-99.4
    (99.0, 102.5, 98.9, 102.2),    # 20: close 102.2 > 101.4 -> CHoCH bullish
    (102.2, 103.5, 101.8, 103.2),  # 21: FVG 99.4-101.8
    (103.2, 103.6, 102.0, 102.5),
    (102.5, 102.8, 100.0, 100.5),
    (100.5, 100.8, 99.3, 99.9),    # 24: kembali masuk OB LTF -> entry
]
LTF_OFFSET = 6  # LTF[6].ts == HTF[HTF_TOUCH_INDEX].ts
LTF_OB_ZONE = (98.8, 99.4)


def mirror_rows(rows: Sequence[Row], pivot: float = 200.0) -> List[Row]:
    return [(pivot - o, pivot - l, pivot - h, pivot - c) for (o, h, l, c) in rows]


def make_candles(rows: Sequence[Row], first_ts: int, step: int) -> List[Candle]:
    return [
        Candle(first_ts + i * step, float(o), float(h), float(l), float(c), 1000.0)
        for i, (o, h, l, c) in enumerate(rows)
    ]


def htf_candles(bearish: bool = False, rows: Sequence[Row] | None = None) -> List[Candle]:
    base = list(rows if rows is not None else HTF_ROWS)
    if bearish:
        base = mirror_rows(base)
    return make_candles(base, T0, H4)


def ltf_candles(bearish: bool = False, rows: Sequence[Row] | None = None) -> List[Candle]:
    base = list(rows if rows is not None else LTF_ROWS)
    if bearish:
        base = mirror_rows(base)
    htf_touch_ts = T0 + HTF_TOUCH_INDEX * H4
    first_ts = htf_touch_ts - LTF_OFFSET * M15
    return make_candles(base, first_ts, M15)
