"""Filter simbol: aktif, data lengkap, dan likuiditas memadai."""

from __future__ import annotations

import math
from collections import Counter
from typing import Dict, Iterable, List, Tuple


def _num(value) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def select_symbols(
    contracts: Iterable[dict],
    tickers: Iterable[dict],
    min_turnover_usdt: float,
) -> Tuple[List[Tuple[str, float]], Dict[str, int]]:
    """Pilih kontrak USDT-M yang layak dianalisis.

    Mengembalikan (daftar [(symbol, turnover24h)] urut turnover turun,
    hitungan alasan penolakan).
    """
    rejected: Counter = Counter()
    ticker_map: Dict[str, dict] = {}
    for t in tickers:
        sym = t.get("symbol")
        if isinstance(sym, str):
            ticker_map[sym] = t

    selected: List[Tuple[str, float]] = []
    seen = set()
    for c in contracts:
        sym = c.get("symbol")
        if not isinstance(sym, str) or not sym:
            rejected["data tidak lengkap"] += 1
            continue
        if sym in seen:
            continue
        seen.add(sym)
        if c.get("quoteCoin") != "USDT" and not sym.endswith("_USDT"):
            rejected["bukan USDT"] += 1
            continue
        state = c.get("state")
        if state is not None and state != 0:
            rejected["tidak aktif"] += 1
            continue
        if c.get("isHidden"):
            rejected["tidak aktif"] += 1
            continue
        t = ticker_map.get(sym)
        if t is None:
            rejected["data tidak lengkap"] += 1
            continue
        price = _num(t.get("lastPrice"))
        turnover = _num(t.get("amount24"))
        if price is None or price <= 0 or turnover is None:
            rejected["data tidak lengkap"] += 1
            continue
        if turnover < min_turnover_usdt:
            rejected["likuiditas rendah"] += 1
            continue
        selected.append((sym, turnover))
    selected.sort(key=lambda x: x[1], reverse=True)
    return selected, dict(rejected)
