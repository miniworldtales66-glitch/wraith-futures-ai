"""Tes klien MEXC: pemetaan interval, candle closed, error API, retry."""

from __future__ import annotations

import pytest
import requests

from config import TF_INTERVAL, TF_SECONDS
from scanner.market_data import MarketDataError, MexcClient, parse_klines
from scanner.market_filter import select_symbols

NOW = 1_700_000_000


def kline_payload(n, interval, end_ts, closed_last=True):
    """Buat payload kline MEXC; candle terakhir dibuat 'berjalan' bila closed_last=False."""
    last_open = end_ts - (0 if closed_last else interval // 2) - interval
    times = [last_open - (n - 1 - i) * interval for i in range(n)]
    if not closed_last:
        times[-1] = end_ts - interval // 2  # buka separuh interval lalu -> belum close
    opens = [100 + i * 0.1 for i in range(n)]
    return {
        "time": times,
        "open": opens,
        "high": [o + 1 for o in opens],
        "low": [o - 1 for o in opens],
        "close": [o + 0.5 for o in opens],
        "vol": [10.0] * n,
        "amount": [1000.0] * n,
    }


class FakeResponse:
    def __init__(self, status=200, payload=None, json_error=False):
        self.status_code = status
        self._payload = payload
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError("bukan json")
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def client_with(responses):
    sess = FakeSession(responses)
    sleeps = []
    c = MexcClient(session=sess, min_interval=0, sleep=sleeps.append, wall_clock=lambda: NOW)
    return c, sess, sleeps


# ------------------------------------------------------------- interval
def test_pemetaan_interval_sesuai_timeframe():
    assert TF_INTERVAL == {
        "D1": "Day1", "H4": "Hour4", "H1": "Min60", "M15": "Min15", "M5": "Min5",
    }
    assert TF_SECONDS == {"D1": 86400, "H4": 14400, "H1": 3600, "M15": 900, "M5": 300}


@pytest.mark.parametrize("tf", ["D1", "H4", "H1", "M15", "M5"])
def test_get_klines_mengirim_interval_benar(tf):
    sec = TF_SECONDS[tf]
    payload = {"success": True, "code": 0, "data": kline_payload(50, sec, NOW)}
    c, sess, _ = client_with([FakeResponse(200, payload)])
    candles = c.get_klines("BTC_USDT", tf, 40)
    url, params, _ = sess.calls[0]
    assert url.endswith("/api/v1/contract/kline/BTC_USDT")
    assert params["interval"] == TF_INTERVAL[tf]
    assert params["end"] == NOW and params["start"] < NOW
    assert len(candles) == 40
    assert all(b.ts - a.ts == sec for a, b in zip(candles, candles[1:]))


def test_timeframe_tidak_didukung():
    c, _, _ = client_with([])
    with pytest.raises(MarketDataError):
        c.get_klines("BTC_USDT", "W1", 10)


# ------------------------------------------------------- candle closed saja
def test_candle_berjalan_dibuang():
    data = kline_payload(10, 900, NOW, closed_last=False)
    candles = parse_klines(data, 900, NOW)
    assert len(candles) == 9
    assert all(c.ts + 900 <= NOW for c in candles)


def test_baris_rusak_dibuang_dan_diurutkan():
    data = kline_payload(6, 900, NOW)
    data["time"] = list(reversed(data["time"]))
    data["open"][1] = "bukan angka"
    data["high"][2] = float("nan")
    data["low"][3] = -5          # harga negatif
    data["close"][4] = None
    candles = parse_klines(data, 900, NOW)
    assert len(candles) == 2
    assert candles == sorted(candles, key=lambda c: c.ts)


def test_timestamp_ganda_dideduplikasi():
    data = kline_payload(5, 900, NOW)
    data["time"][1] = data["time"][0]
    assert len(parse_klines(data, 900, NOW)) == 4


@pytest.mark.parametrize(
    "bad", [None, [], {"time": []}, {"time": [1], "open": [1], "high": [1], "low": [1]}]
)
def test_format_kline_tidak_dikenal(bad):
    with pytest.raises(MarketDataError):
        parse_klines(bad, 900, NOW)


def test_panjang_kolom_tidak_sama():
    data = kline_payload(5, 900, NOW)
    data["close"] = data["close"][:3]
    with pytest.raises(MarketDataError):
        parse_klines(data, 900, NOW)


# ----------------------------------------------------------- error API
def test_retry_pada_error_server_lalu_berhasil():
    payload = {"success": True, "code": 0, "data": kline_payload(20, 900, NOW)}
    c, sess, sleeps = client_with([FakeResponse(503), FakeResponse(200, payload)])
    assert len(c.get_klines("BTC_USDT", "M15", 10)) == 10
    assert len(sess.calls) == 2 and sleeps  # backoff terjadi


def test_timeout_berulang_menjadi_market_data_error():
    c, sess, _ = client_with([requests.Timeout("x")] * 3)
    with pytest.raises(MarketDataError):
        c.get_klines("BTC_USDT", "M15", 10)
    assert len(sess.calls) == 3


def test_koneksi_gagal_lalu_pulih():
    payload = {"success": True, "code": 0, "data": kline_payload(20, 900, NOW)}
    c, _, _ = client_with([requests.ConnectionError("down"), FakeResponse(200, payload)])
    assert c.get_klines("BTC_USDT", "M15", 10)


def test_rate_limit_429_dicoba_ulang():
    payload = {"success": True, "code": 0, "data": kline_payload(20, 900, NOW)}
    c, sess, sleeps = client_with([FakeResponse(429), FakeResponse(200, payload)])
    assert c.get_klines("BTC_USDT", "M15", 5)
    assert sleeps and len(sess.calls) == 2


def test_api_success_false_dan_kode_510():
    c, _, _ = client_with([FakeResponse(200, {"success": False, "code": 600})])
    with pytest.raises(MarketDataError):
        c.get_klines("BTC_USDT", "M15", 5)
    payload = {"success": True, "code": 0, "data": kline_payload(20, 900, NOW)}
    c2, sess, _ = client_with(
        [FakeResponse(200, {"success": False, "code": 510}), FakeResponse(200, payload)]
    )
    assert c2.get_klines("BTC_USDT", "M15", 5)


def test_data_kosong_dan_bukan_json():
    c, _, _ = client_with([FakeResponse(200, {"success": True, "code": 0, "data": None})])
    with pytest.raises(MarketDataError):
        c.get_klines("BTC_USDT", "M15", 5)
    c2, _, _ = client_with([FakeResponse(200, json_error=True)])
    with pytest.raises(MarketDataError):
        c2.get_klines("BTC_USDT", "M15", 5)


def test_http_4xx_tidak_diulang():
    c, sess, _ = client_with([FakeResponse(404)])
    with pytest.raises(MarketDataError):
        c.get_klines("XXX_USDT", "M15", 5)
    assert len(sess.calls) == 1


def test_kontrak_dan_ticker():
    c, _, _ = client_with(
        [
            FakeResponse(200, {"success": True, "data": [{"symbol": "BTC_USDT"}]}),
            FakeResponse(200, {"success": True, "data": [{"symbol": "BTC_USDT"}]}),
        ]
    )
    assert c.get_contracts()[0]["symbol"] == "BTC_USDT"
    assert c.get_tickers()[0]["symbol"] == "BTC_USDT"


# ------------------------------------------------------------- filter
def test_filter_simbol_aktif_lengkap_dan_likuid():
    contracts = [
        {"symbol": "BTC_USDT", "quoteCoin": "USDT", "state": 0},
        {"symbol": "ETH_USDT", "quoteCoin": "USDT", "state": 0},
        {"symbol": "OLD_USDT", "quoteCoin": "USDT", "state": 3},      # delisted
        {"symbol": "LOW_USDT", "quoteCoin": "USDT", "state": 0},      # likuiditas rendah
        {"symbol": "NOD_USDT", "quoteCoin": "USDT", "state": 0},      # tanpa ticker
        {"symbol": "BAD_USDT", "quoteCoin": "USDT", "state": 0},      # data tak lengkap
        {"symbol": "USD_USD", "quoteCoin": "USD", "state": 0},        # bukan USDT
        {"quoteCoin": "USDT", "state": 0},                            # tanpa simbol
        {"symbol": "HID_USDT", "quoteCoin": "USDT", "state": 0, "isHidden": True},
    ]
    tickers = [
        {"symbol": "BTC_USDT", "lastPrice": 60000, "amount24": 9e9},
        {"symbol": "ETH_USDT", "lastPrice": 3000, "amount24": 5e9},
        {"symbol": "OLD_USDT", "lastPrice": 1, "amount24": 9e9},
        {"symbol": "LOW_USDT", "lastPrice": 1, "amount24": 1000},
        {"symbol": "BAD_USDT", "lastPrice": None, "amount24": "x"},
        {"symbol": "HID_USDT", "lastPrice": 1, "amount24": 9e9},
    ]
    selected, rejected = select_symbols(contracts, tickers, 1_000_000)
    assert [s for s, _ in selected] == ["BTC_USDT", "ETH_USDT"]  # urut turnover
    assert rejected["tidak aktif"] == 2
    assert rejected["likuiditas rendah"] == 1
    assert rejected["data tidak lengkap"] == 3
    assert rejected["bukan USDT"] == 1
