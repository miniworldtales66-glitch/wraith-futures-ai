"""Mesin signal: HTF (OB + FVG + BOS) -> sentuhan zona -> LTF (OB + FVG + CHoCH)
-> entry di zona OB LTF -> kalkulasi Entry / SL / TP.

Alur per simbol dan konfigurasi (semuanya dihitung ulang dari candle close
setiap siklus, sehingga hasilnya deterministik dan tidak bergantung pada
memori di luar registry setup):

1. ``detect_setups(HTF, "BOS")`` -> setup HTF yang valid.
2. ``evaluate_zone`` pada HTF -> menunggu / dipantau / invalid / kedaluwarsa.
3. Hanya setup berstatus ``dipantau`` (OB HTF sudah tersentuh) yang memicu
   pengambilan data LTF. Sebelum sentuhan, TIDAK ada entry signal dari LTF.
4. ``detect_setups(LTF, "CHOCH")`` searah, terbentuk setelah sentuhan, dan
   beririsan dengan zona OB HTF.
5. Setelah OB + FVG + CHoCH LTF terkonfirmasi, tunggu candle LTF yang masuk ke
   zona OB LTF -> signal.
"""

from __future__ import annotations

import hashlib
import math
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

from config import (
    HTF_MAX_AGE_CANDLES,
    HTF_MONITOR_MAX_CANDLES,
    MAX_RISK_PCT,
    MAX_ZONE_WIDTH_PCT,
    REQUIRE_LTF_OVERLAP_HTF,
    SIGNAL_MAX_AGE_CANDLES,
    StrategyConfig,
    get_smc_params,
)

from .models import (
    BULL,
    Candle,
    SetupRecord,
    Signal,
    SMCSetup,
    ST_DIPANTAU,
    ST_INVALID,
    ST_KEDALUWARSA,
    ST_MENUNGGU,
    ST_SINYAL,
    TradePlan,
)
from .order_block import evaluate_zone, overlaps
from .smc import detect_setups

# Status tahap LTF (untuk tampilan)
LTF_BELUM = "menunggu konfirmasi LTF"
LTF_MENUNGGU_ENTRY = "menunggu harga masuk OB LTF"
LTF_SINYAL = "signal terkirim"
LTF_TIDAK_ADA_ENTRY = "tidak ada entry baru/valid"
LTF_TANPA_DATA = "data LTF belum sinkron"


def make_setup_id(symbol: str, htf: str, ltf: str, direction: int, ob_ts: int) -> str:
    raw = f"{symbol}|{htf}|{ltf}|{direction}|{ob_ts}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


def compute_trade_plan(
    direction: int,
    zone_bottom: float,
    zone_top: float,
    rr: float,
    sl_buffer_pct: float,
    max_zone_width_pct: float = MAX_ZONE_WIDTH_PCT,
    max_risk_pct: float = MAX_RISK_PCT,
) -> Tuple[Optional[TradePlan], str]:
    """Hitung rentang entry, SL, TP. Mengembalikan (plan, alasan_penolakan).

    Acuan risiko memakai sisi zona yang PALING JAUH dari SL (LONG: batas atas
    zona, SHORT: batas bawah zona). Dengan begitu TP minimal bernilai RR yang
    diminta untuk SELURUH rentang entry; entry yang terisi lebih dalam di zona
    akan menghasilkan RR sebenarnya yang lebih besar.
    """
    values = (zone_bottom, zone_top, rr, sl_buffer_pct)
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
        return None, "nilai harga tidak valid"
    if zone_bottom <= 0 or zone_top <= zone_bottom:
        return None, "zona OB tidak valid"
    if rr <= 0:
        return None, "Risk Reward tidak valid"
    if sl_buffer_pct < 0:
        return None, "buffer SL tidak valid"

    mid = (zone_top + zone_bottom) / 2.0
    width_pct = (zone_top - zone_bottom) / mid * 100.0
    if width_pct > max_zone_width_pct:
        return None, f"zona OB terlalu lebar ({width_pct:.2f}%)"

    if direction == BULL:
        stop_loss = zone_bottom * (1.0 - sl_buffer_pct / 100.0)
        entry_ref = zone_top
        risk = entry_ref - stop_loss
        take_profit = entry_ref + rr * risk
        ok = stop_loss < zone_bottom <= zone_top < take_profit
    else:
        stop_loss = zone_top * (1.0 + sl_buffer_pct / 100.0)
        entry_ref = zone_bottom
        risk = stop_loss - entry_ref
        take_profit = entry_ref - rr * risk
        ok = take_profit > 0 and take_profit < zone_bottom <= zone_top < stop_loss

    if risk <= 0 or not ok:
        return None, "kalkulasi Entry/SL/TP tidak konsisten"
    risk_pct = risk / entry_ref * 100.0
    if risk_pct > max_risk_pct:
        return None, f"risiko terlalu besar ({risk_pct:.2f}%)"
    plan = TradePlan(
        direction=direction,
        entry_low=zone_bottom,
        entry_high=zone_top,
        stop_loss=stop_loss,
        take_profit=take_profit,
        rr=float(rr),
        risk_pct=risk_pct,
    )
    return plan, ""


@dataclass
class SymbolAnalysis:
    records: List[SetupRecord] = field(default_factory=list)
    signals: List[Signal] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


def _first_index_at_or_after(candles: Sequence[Candle], ts: int) -> Optional[int]:
    for i, c in enumerate(candles):
        if c.ts >= ts:
            return i
    return None


def _classify_htf(
    htf_candles: Sequence[Candle], setup: SMCSetup, htf: str
) -> Tuple[str, Optional[int]]:
    n = len(htf_candles)
    zs = evaluate_zone(
        htf_candles,
        setup.direction,
        setup.ob.top,
        setup.ob.bottom,
        setup.confirmed_index + 1,
    )
    if zs.invalid_index is not None:
        return ST_INVALID, zs.touch_index
    if zs.touch_index is None:
        return ST_MENUNGGU, None
    monitor_max = HTF_MONITOR_MAX_CANDLES.get(htf, 8)
    if (n - 1 - zs.touch_index) > monitor_max:
        return ST_KEDALUWARSA, zs.touch_index
    return ST_DIPANTAU, zs.touch_index


def _analyze_ltf(
    symbol: str,
    cfg: StrategyConfig,
    htf_setup: SMCSetup,
    htf_touch_ts: int,
    ltf_candles: Sequence[Candle],
    setup_id: str,
    settings: dict,
    now_ts: int,
) -> Tuple[str, Optional[Signal], str]:
    """Kembalikan (status_ltf, signal, catatan)."""
    direction = htf_setup.direction
    htf_top, htf_bottom = htf_setup.ob.top, htf_setup.ob.bottom
    n = len(ltf_candles)

    start = _first_index_at_or_after(ltf_candles, htf_touch_ts)
    if start is None:
        return LTF_TANPA_DATA, None, ""

    ltf_touch = None
    for j in range(start, n):
        if overlaps(ltf_candles[j], htf_top, htf_bottom):
            ltf_touch = j
            break
    if ltf_touch is None:
        return LTF_TANPA_DATA, None, ""

    params = get_smc_params(cfg.ltf)
    candidates = [
        s
        for s in detect_setups(ltf_candles, params, "CHOCH")
        if s.direction == direction and s.ob.index >= ltf_touch
    ]
    if REQUIRE_LTF_OVERLAP_HTF:
        candidates = [
            s for s in candidates if s.ob.bottom <= htf_top and s.ob.top >= htf_bottom
        ]
    if not candidates:
        return LTF_BELUM, None, ""

    state = LTF_TIDAK_ADA_ENTRY
    note = ""
    for cand in sorted(candidates, key=lambda s: s.confirmed_index, reverse=True):
        zs = evaluate_zone(
            ltf_candles,
            direction,
            cand.ob.top,
            cand.ob.bottom,
            cand.confirmed_index + 1,
        )
        if zs.invalid_index is not None:
            continue
        if zs.touch_index is None:
            state = LTF_MENUNGGU_ENTRY
            continue
        age = (n - 1) - zs.touch_index
        if age > SIGNAL_MAX_AGE_CANDLES - 1:
            continue  # sentuhan sudah lama; jangan kirim signal basi
        entry_candle = ltf_candles[zs.touch_index]
        # Candle LTF tidak boleh close menembus sisi jauh zona OB HTF.
        if direction == BULL and entry_candle.close < htf_bottom:
            continue
        if direction != BULL and entry_candle.close > htf_top:
            continue
        plan, reason = compute_trade_plan(
            direction,
            cand.ob.bottom,
            cand.ob.top,
            float(settings["rr"]),
            float(settings["sl_buffer_pct"]),
        )
        if plan is None:
            note = f"ditolak: {reason}"
            continue
        signal = Signal(
            symbol=symbol,
            htf=cfg.htf,
            ltf=cfg.ltf,
            direction=direction,
            setup_id=setup_id,
            entry_ts=entry_candle.ts,
            entry_low=plan.entry_low,
            entry_high=plan.entry_high,
            stop_loss=plan.stop_loss,
            take_profit=plan.take_profit,
            rr=plan.rr,
            risk_pct=plan.risk_pct,
            htf_ob_top=htf_top,
            htf_ob_bottom=htf_bottom,
            ltf_ob_top=cand.ob.top,
            ltf_ob_bottom=cand.ob.bottom,
            created_ts=now_ts,
        )
        return LTF_SINYAL, signal, ""
    return state, None, note


def analyze_symbol(
    symbol: str,
    cfg: StrategyConfig,
    htf_candles: Sequence[Candle],
    get_ltf: Callable[[], Sequence[Candle]],
    settings: dict,
    skip_ltf_ids: Iterable[str] = (),
    now: Optional[float] = None,
) -> SymbolAnalysis:
    """Analisis satu simbol untuk satu konfigurasi HTF -> LTF.

    ``get_ltf`` dipanggil hanya jika ada setup HTF yang OB-nya sudah tersentuh.
    """
    now_ts = int(now if now is not None else time.time())
    skip = set(skip_ltf_ids)
    result = SymbolAnalysis()
    n = len(htf_candles)
    params = get_smc_params(cfg.htf)
    max_age = HTF_MAX_AGE_CANDLES.get(cfg.htf, 100)

    ltf_cache: List[Optional[Sequence[Candle]]] = [None]

    def ltf() -> Sequence[Candle]:
        if ltf_cache[0] is None:
            ltf_cache[0] = get_ltf()
        return ltf_cache[0]  # type: ignore[return-value]

    for setup in detect_setups(htf_candles, params, "BOS"):
        if setup.confirmed_index < n - max_age:
            continue
        status, touch_index = _classify_htf(htf_candles, setup, cfg.htf)
        setup_id = make_setup_id(symbol, cfg.htf, cfg.ltf, setup.direction, setup.ob.ts)
        record = SetupRecord(
            setup_id=setup_id,
            symbol=symbol,
            htf=cfg.htf,
            ltf=cfg.ltf,
            direction=setup.direction,
            ob_top=setup.ob.top,
            ob_bottom=setup.ob.bottom,
            ob_ts=setup.ob.ts,
            status=status,
            touch_ts=htf_candles[touch_index].ts if touch_index is not None else None,
        )
        if status == ST_DIPANTAU and touch_index is not None and setup_id not in skip:
            ltf_state, signal, note = _analyze_ltf(
                symbol,
                cfg,
                setup,
                htf_candles[touch_index].ts,
                ltf(),
                setup_id,
                settings,
                now_ts,
            )
            record.ltf_state = ltf_state
            record.note = note
            if signal is not None:
                result.signals.append(signal)
        result.records.append(record)
    return result
