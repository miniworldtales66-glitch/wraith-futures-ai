"""Pembentukan Order Block (OB) dan evaluasi mitigasi/invalidasi.

Definisi OB (konfigurasi, bukan definisi universal):

* Untuk penembusan struktur BULLISH (swing high ``s`` ditembus di candle ``t``),
  cari candle dengan LOW terendah pada rentang [s, t] -> awal impuls naik.
  OB bullish = candle BEARISH (close < open) terakhir pada atau sebelum candle
  tersebut (mundur paling jauh ``ob_lookback`` candle, tidak melewati ``s``).
* OB bearish simetris (candle bullish terakhir sebelum high tertinggi).
* Tidak setiap candle berlawanan warna dianggap OB: harus menjadi asal impuls
  yang menembus struktur dan (di modul smc) diikuti FVG searah.
* Zona = high-low candle OB (``ob_use_body=False``) atau body-nya.

Mitigasi : candle (setelah setup terkonfirmasi) yang rentangnya masuk zona.
Invalidasi: candle CLOSE menembus sisi jauh zona (bullish: close < batas bawah,
            bearish: close > batas atas).
"""

from __future__ import annotations

from typing import Optional, Sequence

from config import SMCParams

from .models import BEAR, BULL, Candle, OrderBlock, StructureEvent, ZoneState


def build_order_block(
    candles: Sequence[Candle], event: StructureEvent, params: SMCParams
) -> Optional[OrderBlock]:
    s, t = event.swing_index, event.index
    if s < 0 or t >= len(candles) or s >= t:
        return None

    if event.direction == BULL:
        k = min(range(s, t + 1), key=lambda i: candles[i].low)
        wanted = lambda c: c.close < c.open  # noqa: E731 (candle bearish)
    else:
        k = max(range(s, t + 1), key=lambda i: candles[i].high)
        wanted = lambda c: c.close > c.open  # noqa: E731 (candle bullish)

    lo = max(s, k - params.ob_lookback)
    start = min(k, t - 1)
    ob_index = None
    for i in range(start, lo - 1, -1):
        if wanted(candles[i]):
            ob_index = i
            break
    if ob_index is None:
        return None

    c = candles[ob_index]
    if params.ob_use_body:
        top, bottom = max(c.open, c.close), min(c.open, c.close)
    else:
        top, bottom = c.high, c.low
    if not (top > bottom > 0):
        return None
    return OrderBlock(event.direction, ob_index, c.ts, top, bottom)


def overlaps(candle: Candle, top: float, bottom: float) -> bool:
    return candle.low <= top and candle.high >= bottom


def is_invalidated(candle: Candle, direction: int, top: float, bottom: float) -> bool:
    if direction == BULL:
        return candle.close < bottom
    return candle.close > top


def evaluate_zone(
    candles: Sequence[Candle],
    direction: int,
    top: float,
    bottom: float,
    start: int,
) -> ZoneState:
    """Telusuri candle dari ``start``: cari sentuhan pertama dan invalidasi pertama.

    Invalidasi diperiksa lebih dulu pada tiap candle, sehingga candle yang
    menyentuh sekaligus close menembus sisi jauh zona dianggap invalid.
    """
    state = ZoneState()
    for j in range(max(start, 0), len(candles)):
        c = candles[j]
        if is_invalidated(c, direction, top, bottom):
            state.invalid_index = j
            break
        if state.touch_index is None and overlaps(c, top, bottom):
            state.touch_index = j
    return state
