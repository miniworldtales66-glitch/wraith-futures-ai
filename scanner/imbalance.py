"""Deteksi Fair Value Gap (imbalance) tiga candle.

Bullish FVG pada candle tengah i: ``low[i+1] > high[i-1]`` (celah antara high
candle i-1 dan low candle i+1). Bearish FVG: ``high[i+1] < low[i-1]``.
FVG baru terkonfirmasi setelah candle i+1 close.
"""

from __future__ import annotations

from typing import List, Optional, Sequence

from config import SMCParams

from .models import BEAR, BULL, Candle, FVG, OrderBlock, StructureEvent


def find_fvgs(candles: Sequence[Candle], min_pct: float = 0.0) -> List[FVG]:
    fvgs: List[FVG] = []
    for i in range(1, len(candles) - 1):
        a, c = candles[i - 1], candles[i + 1]
        if c.low > a.high:
            gap = c.low - a.high
            ref = (c.low + a.high) / 2.0
            if ref > 0 and gap / ref >= min_pct:
                fvgs.append(FVG(BULL, i - 1, i, top=c.low, bottom=a.high))
        elif c.high < a.low:
            gap = a.low - c.high
            ref = (a.low + c.high) / 2.0
            if ref > 0 and gap / ref >= min_pct:
                fvgs.append(FVG(BEAR, i - 1, i, top=a.low, bottom=c.high))
    return fvgs


def find_following_fvg(
    fvgs: Sequence[FVG],
    ob: OrderBlock,
    event: StructureEvent,
    params: SMCParams,
) -> Optional[FVG]:
    """FVG searah yang mengikuti OB.

    Syarat: candle pertama FVG berada di OB atau paling jauh ``fvg_max_gap``
    candle sesudahnya, dan FVG terbentuk paling lambat satu candle setelah
    candle penembus struktur (bagian dari impuls yang sama).
    """
    for fvg in fvgs:
        if fvg.direction != ob.direction:
            continue
        if fvg.first_index < ob.index:
            continue
        if fvg.first_index > ob.index + params.fvg_max_gap:
            continue
        if fvg.mid_index > event.index + 1:
            continue
        return fvg
    return None
