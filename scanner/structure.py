"""Deteksi swing high/low, BOS, dan CHoCH.

Definisi yang dipakai (bukan definisi universal SMC; semuanya konfigurasi):

* Swing high (fractal): high candle ke-i LEBIH TINGGI dari ``left`` candle di
  kirinya dan SAMA/LEBIH TINGGI dari ``right`` candle di kanannya. Swing baru
  diketahui setelah ``right`` candle berikutnya close -> ``confirmed_at``.
  Swing low berlaku simetris.
* Struktur dibaca candle demi candle (kausal). Pada candle t hanya swing yang
  ``confirmed_at <= t`` yang boleh dipakai, sehingga TIDAK ada look-ahead bias.
* Penembusan dihitung berdasarkan HARGA CLOSE (bukan sumbu).
* Level yang ditembus adalah swing high/low terkonfirmasi TERBARU yang belum
  ditembus.
* BOS  : penembusan searah tren sebelumnya (atau penembusan pertama bila tren
         belum terbentuk).
* CHoCH: penembusan berlawanan dengan tren sebelumnya.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Sequence

from .models import BEAR, BULL, Candle, StructureEvent, Swing


def find_swings(candles: Sequence[Candle], left: int, right: int) -> List[Swing]:
    """Cari swing high/low fractal. Hanya memakai candle yang sudah close."""
    if left < 1 or right < 1:
        raise ValueError("left dan right harus >= 1")
    n = len(candles)
    swings: List[Swing] = []
    for i in range(left, n - right):
        high = candles[i].high
        low = candles[i].low
        is_high = all(high > candles[j].high for j in range(i - left, i)) and all(
            high >= candles[j].high for j in range(i + 1, i + right + 1)
        )
        is_low = all(low < candles[j].low for j in range(i - left, i)) and all(
            low <= candles[j].low for j in range(i + 1, i + right + 1)
        )
        if is_high:
            swings.append(Swing(i, high, "high", i + right))
        if is_low:
            swings.append(Swing(i, low, "low", i + right))
    swings.sort(key=lambda s: (s.confirmed_at, s.index))
    return swings


def detect_structure(
    candles: Sequence[Candle], swings: Sequence[Swing]
) -> List[StructureEvent]:
    """Telusuri candle satu per satu dan hasilkan event BOS / CHoCH."""
    by_confirm: Dict[int, List[Swing]] = defaultdict(list)
    for s in swings:
        by_confirm[s.confirmed_at].append(s)

    last_high: Swing | None = None
    last_low: Swing | None = None
    trend = 0  # 0 belum ada, +1 bullish, -1 bearish
    events: List[StructureEvent] = []

    for t, candle in enumerate(candles):
        for s in by_confirm.get(t, ()):  # swing yang baru terkonfirmasi di t
            if s.kind == "high":
                last_high = s
            else:
                last_low = s

        if last_high is not None and candle.close > last_high.price:
            kind = "CHOCH" if trend == BEAR else "BOS"
            events.append(
                StructureEvent(kind, BULL, t, last_high.price, last_high.index)
            )
            trend = BULL
            last_high = None
        elif last_low is not None and candle.close < last_low.price:
            kind = "CHOCH" if trend == BULL else "BOS"
            events.append(
                StructureEvent(kind, BEAR, t, last_low.price, last_low.index)
            )
            trend = BEAR
            last_low = None
    return events
