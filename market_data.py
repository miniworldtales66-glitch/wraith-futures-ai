"""Klien API publik MEXC USDT-M Futures (hanya endpoint data market, GET).

Tidak ada API key, tidak ada endpoint privat/trading. Fitur:
* throttle antar-request + retry dengan backoff (timeout, koneksi gagal, 429, 5xx),
* validasi respons (``success``/``code``, struktur kline, angka valid),
* hanya candle CLOSED yang dikembalikan (candle berjalan dibuang).

Catatan: format respons mengikuti dokumentasi publik MEXC Futures
(https://mexcdevelop.github.io/apidocs/contract_v1_en/). Selalu cek dokumentasi
terbaru bila ada perubahan API.
"""

from __future__ import annotations

import logging
import math
import time
from typing import Any, Callable, Dict, List, Optional

import requests

from config import (
    MEXC_BASE_URL,
    MEXC_MAX_RETRIES,
    MEXC_MIN_REQUEST_INTERVAL,
    REQUEST_TIMEOUT,
    TF_INTERVAL,
    TF_SECONDS,
)

from .models import Candle

log = logging.getLogger(__name__)


class MarketDataError(Exception):
    """Kegagalan mengambil/memvalidasi data market."""


def parse_klines(data: Any, interval_seconds: int, now_ts: float) -> List[Candle]:
    """Ubah payload kline MEXC menjadi daftar Candle CLOSED, terurut naik."""
    if not isinstance(data, dict):
        raise MarketDataError("format kline tidak dikenal")
    keys = ("time", "open", "high", "low", "close")
    for k in keys:
        if not isinstance(data.get(k), list):
            raise MarketDataError(f"kolom kline '{k}' tidak ada")
    n = len(data["time"])
    if any(len(data[k]) != n for k in keys):
        raise MarketDataError("panjang kolom kline tidak sama")
    vols = data.get("vol")
    if not isinstance(vols, list) or len(vols) != n:
        vols = [0.0] * n

    seen = set()
    candles: List[Candle] = []
    for i in range(n):
        try:
            ts = int(data["time"][i])
            o = float(data["open"][i])
            h = float(data["high"][i])
            low = float(data["low"][i])
            c = float(data["close"][i])
            v = float(vols[i])
        except (TypeError, ValueError):
            continue
        if not all(math.isfinite(x) for x in (o, h, low, c, v)):
            continue
        if min(o, h, low, c) <= 0 or h < low or h < max(o, c) or low > min(o, c):
            continue
        if ts in seen:
            continue
        seen.add(ts)
        # Candle berjalan (belum close) dibuang.
        if ts + interval_seconds > now_ts:
            continue
        candles.append(Candle(ts, o, h, low, c, v))
    candles.sort(key=lambda x: x.ts)
    return candles


class MexcClient:
    def __init__(
        self,
        base_url: str = MEXC_BASE_URL,
        session: Optional[requests.Session] = None,
        min_interval: float = MEXC_MIN_REQUEST_INTERVAL,
        max_retries: int = MEXC_MAX_RETRIES,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.min_interval = min_interval
        self.max_retries = max(1, max_retries)
        self._sleep = sleep
        self._clock = clock
        self._wall = wall_clock
        self._last_request = 0.0

    # ------------------------------------------------------------------
    def _throttle(self) -> None:
        wait = self.min_interval - (self._clock() - self._last_request)
        if wait > 0:
            self._sleep(wait)
        self._last_request = self._clock()

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        url = f"{self.base_url}{path}"
        last_error = "tidak diketahui"
        for attempt in range(self.max_retries):
            self._throttle()
            try:
                resp = self.session.get(url, params=params, timeout=REQUEST_TIMEOUT)
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_error = f"{type(exc).__name__}"
                self._sleep(1.0 * (attempt + 1))
                continue
            except requests.RequestException as exc:
                raise MarketDataError(f"request gagal: {type(exc).__name__}") from exc

            if resp.status_code == 429:
                last_error = "HTTP 429 (rate limit)"
                self._sleep(2.0 * (attempt + 1))
                continue
            if resp.status_code >= 500:
                last_error = f"HTTP {resp.status_code}"
                self._sleep(1.0 * (attempt + 1))
                continue
            if resp.status_code != 200:
                raise MarketDataError(f"HTTP {resp.status_code} untuk {path}")
            try:
                payload = resp.json()
            except ValueError as exc:
                raise MarketDataError("respons bukan JSON") from exc
            if not isinstance(payload, dict):
                raise MarketDataError("respons API tidak dikenal")
            if not payload.get("success", False):
                code = payload.get("code")
                if code == 510:  # batas request terlampaui
                    last_error = "API rate limit (510)"
                    self._sleep(2.0 * (attempt + 1))
                    continue
                raise MarketDataError(f"API error code={code}")
            data = payload.get("data")
            if data is None:
                raise MarketDataError("data kosong")
            return data
        raise MarketDataError(f"gagal setelah {self.max_retries} percobaan: {last_error}")

    # ------------------------------------------------------------------
    def get_contracts(self) -> List[dict]:
        data = self._get("/api/v1/contract/detail")
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            raise MarketDataError("daftar kontrak tidak dikenal")
        return [d for d in data if isinstance(d, dict)]

    def get_tickers(self) -> List[dict]:
        data = self._get("/api/v1/contract/ticker")
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            raise MarketDataError("daftar ticker tidak dikenal")
        return [d for d in data if isinstance(d, dict)]

    def get_klines(
        self, symbol: str, tf: str, count: int, now: Optional[float] = None
    ) -> List[Candle]:
        if tf not in TF_INTERVAL:
            raise MarketDataError(f"timeframe tidak didukung: {tf}")
        seconds = TF_SECONDS[tf]
        now_ts = float(now if now is not None else self._wall())
        start = int(now_ts - (count + 2) * seconds)
        params = {"interval": TF_INTERVAL[tf], "start": start, "end": int(now_ts)}
        data = self._get(f"/api/v1/contract/kline/{symbol}", params)
        candles = parse_klines(data, seconds, now_ts)
        return candles[-count:] if len(candles) > count else candles
