"""Penggabung deteksi SMC: struktur + Order Block + FVG.

``detect_setups`` mengembalikan setup yang memenuhi TIGA syarat sekaligus:

1. Ada penembusan struktur sesuai jenis yang diminta (``BOS`` untuk HTF,
   ``CHOCH`` untuk LTF),
2. Ada Order Block yang menjadi asal impuls penembus itu,
3. OB tersebut diikuti FVG searah.

Semua indeks yang dipakai ``<= confirmed_index`` sehingga setup dapat dikenali
secara kausal (tanpa look-ahead) pada candle ``confirmed_index``.
"""

from __future__ import annotations

from typing import List, Sequence, Set, Tuple

from config import SMCParams

from .imbalance import find_following_fvg, find_fvgs
from .models import Candle, SMCSetup
from .order_block import build_order_block
from .structure import detect_structure, find_swings


def detect_setups(
    candles: Sequence[Candle], params: SMCParams, break_kind: str
) -> List[SMCSetup]:
    if break_kind not in ("BOS", "CHOCH"):
        raise ValueError("break_kind harus 'BOS' atau 'CHOCH'")
    if len(candles) < params.swing_left + params.swing_right + 5:
        return []

    swings = find_swings(candles, params.swing_left, params.swing_right)
    events = detect_structure(candles, swings)
    fvgs = find_fvgs(candles, params.fvg_min_pct)

    setups: List[SMCSetup] = []
    seen: Set[Tuple[int, int]] = set()
    for event in events:
        if event.kind != break_kind:
            continue
        ob = build_order_block(candles, event, params)
        if ob is None:
            continue
        key = (event.direction, ob.index)
        if key in seen:
            continue
        fvg = find_following_fvg(fvgs, ob, event, params)
        if fvg is None:
            continue
        seen.add(key)
        confirmed = max(event.index, fvg.mid_index + 1)
        setups.append(SMCSetup(event.direction, event, ob, fvg, confirmed))
    setups.sort(key=lambda s: s.confirmed_index)
    return setups
