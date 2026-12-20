"""Orkestrasi pemindaian seluruh pasar USDT-M Futures MEXC.

Satu putaran pemindaian dibatasi waktu (``budget_seconds``) agar muat dalam
satu eksekusi GitHub Actions. Pair yang belum sempat dipindai dilanjutkan pada
putaran berikutnya lewat ``cursor`` yang disimpan di state. Pair yang punya
setup aktif selalu diprioritaskan.
"""

from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

from config import (
    MAX_CONSECUTIVE_API_ERRORS,
    MIN_CANDLES,
    SCAN_BUDGET_SECONDS,
    STRATEGIES,
    STRATEGY_BY_ID,
    TF_CANDLE_COUNT,
    StrategyConfig,
)
from storage.state_manager import StateManager

from .market_data import MarketDataError
from .market_filter import select_symbols
from .models import (
    BULL,
    Candle,
    ST_DIPANTAU,
    ST_MENUNGGU,
    ST_SINYAL,
    SetupRecord,
    Signal,
    direction_label,
)
from .signal_engine import analyze_symbol

log = logging.getLogger(__name__)

Notifier = Callable[[Signal], bool]


@dataclass
class ScanSummary:
    started_ts: int = 0
    finished_ts: int = 0
    total_contracts: int = 0
    eligible: int = 0
    scanned: int = 0
    errors: int = 0
    signals_sent: int = 0
    signals_failed: int = 0
    rejected: Dict[str, int] = field(default_factory=dict)
    budget_hit: bool = False
    aborted: bool = False
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _describe_record(rec: SetupRecord) -> str:
    arah = direction_label(rec.direction)
    base = f"{rec.htf}→{rec.ltf} {arah}"
    if rec.status == ST_MENUNGGU:
        return f"{base}: OB HTF menunggu harga"
    if rec.status == ST_DIPANTAU:
        return f"{base}: OB HTF tersentuh, LTF {rec.ltf_state or 'dipantau'}"
    if rec.status == ST_SINYAL:
        return f"{base}: signal terkirim"
    return f"{base}: {rec.status}"


class Scanner:
    def __init__(
        self,
        state: StateManager,
        market,
        notifier: Notifier,
        budget_seconds: float = SCAN_BUDGET_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.state = state
        self.market = market
        self.notifier = notifier
        self.budget = budget_seconds
        self.clock = clock

    # ------------------------------------------------------------------
    def enabled_strategies(self) -> List[StrategyConfig]:
        flags = self.state.settings["strategies"]
        return [s for s in STRATEGIES if flags.get(s.id, False)]

    def run(self) -> ScanSummary:
        summary = ScanSummary(started_ts=self.state.now())
        enabled = self.enabled_strategies()
        if not enabled:
            summary.note = "Tidak ada strategi yang aktif."
            summary.finished_ts = self.state.now()
            self._store_summary(summary)
            return summary

        try:
            contracts = self.market.get_contracts()
            tickers = self.market.get_tickers()
        except MarketDataError as exc:
            summary.aborted = True
            summary.errors += 1
            summary.note = f"Gagal mengambil daftar kontrak: {exc}"
            summary.finished_ts = self.state.now()
            self._store_summary(summary)
            return summary

        min_turnover = float(self.state.settings["min_turnover_usdt"])
        eligible, rejected = select_symbols(contracts, tickers, min_turnover)
        summary.total_contracts = len(contracts)
        summary.eligible = len(eligible)
        summary.rejected = rejected
        symbols = [s for s, _ in eligible]

        order = self._order(symbols)
        deadline = self.clock() + self.budget
        consecutive_errors = 0

        for idx, symbol in enumerate(order):
            if self.clock() > deadline:
                summary.budget_hit = True
                break
            try:
                had_error = self._scan_symbol(symbol, enabled, summary)
            except MarketDataError as exc:  # pragma: no cover - dijaga di _scan_symbol
                log.warning("Error data %s: %s", symbol, exc)
                had_error = True
            summary.scanned += 1
            if had_error:
                summary.errors += 1
                consecutive_errors += 1
                if consecutive_errors >= MAX_CONSECUTIVE_API_ERRORS:
                    summary.aborted = True
                    summary.note = (
                        "Pemindaian dihentikan: API MEXC terus gagal "
                        f"({consecutive_errors} kali beruntun)."
                    )
                    break
            else:
                consecutive_errors = 0
            if (idx + 1) % 20 == 0:
                self.state.save()

        # Kemajuan cursor untuk rotasi pair non-prioritas
        if symbols:
            cursor = int(self.state.scanner.get("cursor", 0))
            self.state.scanner["cursor"] = (cursor + summary.scanned) % len(symbols)

        self.state.expire_stale_setups()
        summary.finished_ts = self.state.now()
        self._store_summary(summary)
        self.state.save()
        return summary

    # ------------------------------------------------------------------
    def _order(self, symbols: Sequence[str]) -> List[str]:
        alive_symbols = {s["symbol"] for s in self.state.alive_setups()}
        priority = [s for s in symbols if s in alive_symbols]
        rest = [s for s in symbols if s not in alive_symbols]
        if rest:
            cursor = int(self.state.scanner.get("cursor", 0)) % len(rest)
            rest = rest[cursor:] + rest[:cursor]
        return priority + rest

    def _store_summary(self, summary: ScanSummary) -> None:
        self.state.scanner["last_scan_ts"] = summary.finished_ts or self.state.now()
        self.state.scanner["last_summary"] = summary.to_dict()

    def _scan_symbol(
        self, symbol: str, enabled: Sequence[StrategyConfig], summary: ScanSummary
    ) -> bool:
        """Pindai satu simbol. Mengembalikan True bila terjadi error data."""
        cache: Dict[str, Sequence[Candle]] = {}

        def candles(tf: str) -> Sequence[Candle]:
            if tf not in cache:
                cache[tf] = self.market.get_klines(symbol, tf, TF_CANDLE_COUNT[tf])
            return cache[tf]

        settings = self.state.settings
        skip_ids = self.state.terminal_setup_ids()
        lines: List[str] = []
        had_error = False
        incomplete = False

        for cfg in enabled:
            try:
                htf = candles(cfg.htf)
                if len(htf) < MIN_CANDLES:
                    incomplete = True
                    continue
                analysis = analyze_symbol(
                    symbol,
                    cfg,
                    htf,
                    lambda c=cfg: self._ltf(candles, c),
                    settings,
                    skip_ltf_ids=skip_ids,
                    now=self.state.now(),
                )
            except MarketDataError as exc:
                log.warning("Data %s %s gagal: %s", symbol, cfg.id, exc)
                had_error = True
                continue

            for rec in analysis.records:
                self.state.register_setup(rec)
            for signal in analysis.signals:
                self._dispatch(signal, summary)
            # Status pair diambil dari registry agar mencerminkan keadaan terbaru.
            for rec in analysis.records:
                reg = self.state.data["setups"].get(rec.setup_id)
                if reg and reg["status"] not in ("invalid", "kedaluwarsa"):
                    shown = SetupRecord(**{k: reg[k] for k in SetupRecord.__dataclass_fields__})
                    lines.append(_describe_record(shown))

        if lines:
            text = "; ".join(lines)
        elif had_error:
            text = "gagal mengambil data"
        elif incomplete:
            text = "data tidak lengkap"
        else:
            text = "tidak ada setup aktif"
        self.state.set_pair_status(symbol, text)
        return had_error

    def _ltf(self, candles, cfg: StrategyConfig) -> Sequence[Candle]:
        ltf = candles(cfg.ltf)
        if len(ltf) < MIN_CANDLES:
            raise MarketDataError(f"data {cfg.ltf} tidak lengkap")
        return ltf

    def _dispatch(self, signal: Signal, summary: ScanSummary) -> None:
        if self.state.is_duplicate(signal):
            return
        try:
            ok = bool(self.notifier(signal))
        except Exception as exc:  # jangan sampai satu kegagalan kirim menghentikan scan
            log.error("Gagal mengirim signal: %s", type(exc).__name__)
            ok = False
        if ok:
            self.state.mark_signal_sent(signal)
            summary.signals_sent += 1
            self.state.save()  # simpan segera agar tidak terkirim dua kali
        else:
            summary.signals_failed += 1
