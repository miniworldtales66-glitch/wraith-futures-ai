"""Tes kalkulasi Entry/SL/TP dan alur HTF -> LTF -> signal."""

from __future__ import annotations

import math

import pytest

import config
from config import SMCParams, STRATEGY_BY_ID
from scanner.models import (
    BEAR,
    BULL,
    ST_DIPANTAU,
    ST_INVALID,
    ST_KEDALUWARSA,
    ST_MENUNGGU,
)
from scanner.signal_engine import (
    LTF_BELUM,
    analyze_symbol,
    compute_trade_plan,
    make_setup_id,
)

from .helpers import (
    HTF_ROWS,
    LTF_ROWS,
    htf_candles,
    ltf_candles,
    make_candles,
    mirror_rows,
)

CFG = STRATEGY_BY_ID["H4_M15"]
SETTINGS = {"rr": 4, "sl_buffer_pct": 0.1}


@pytest.fixture(autouse=True)
def params(monkeypatch):
    p = SMCParams(2, 2, 3, 3, 0.0, False)
    monkeypatch.setitem(config.SMC_PARAMS_BY_TF, "H4", p)
    monkeypatch.setitem(config.SMC_PARAMS_BY_TF, "M15", p)


# ------------------------------------------------------------ kalkulasi
def test_plan_long_matematis_benar():
    plan, reason = compute_trade_plan(BULL, 98.8, 99.4, 4, 0.1)
    assert plan is not None and reason == ""
    assert plan.stop_loss < plan.entry_low <= plan.entry_high < plan.take_profit
    risk = plan.entry_high - plan.stop_loss
    assert math.isclose((plan.take_profit - plan.entry_high) / risk, 4.0)
    assert math.isclose(plan.stop_loss, 98.8 * (1 - 0.001))


def test_plan_short_matematis_benar():
    plan, _ = compute_trade_plan(BEAR, 100.6, 101.2, 4, 0.1)
    assert plan is not None
    assert plan.take_profit < plan.entry_low <= plan.entry_high < plan.stop_loss
    risk = plan.stop_loss - plan.entry_low
    assert math.isclose((plan.entry_low - plan.take_profit) / risk, 4.0)
    assert math.isclose(plan.stop_loss, 101.2 * 1.001)


@pytest.mark.parametrize("rr", [2, 3, 4, 5])
def test_rr_dapat_dikonfigurasi(rr):
    plan, _ = compute_trade_plan(BULL, 98.8, 99.4, rr, 0.1)
    assert math.isclose(
        (plan.take_profit - plan.entry_high) / (plan.entry_high - plan.stop_loss), rr
    )


def test_buffer_sl_dapat_dikonfigurasi():
    a, _ = compute_trade_plan(BULL, 100, 100.5, 4, 0.05)
    b, _ = compute_trade_plan(BULL, 100, 100.5, 4, 0.50)
    assert b.stop_loss < a.stop_loss < 100


@pytest.mark.parametrize(
    "bottom,top,rr,buf",
    [
        (100, 100, 4, 0.1),          # zona nol
        (101, 100, 4, 0.1),          # terbalik
        (0, 10, 4, 0.1),             # harga nol
        (-1, 5, 4, 0.1),
        (100, 110, 4, 0.1),          # terlalu lebar
        (100, 100.5, 0, 0.1),        # RR nol
        (100, 100.5, 4, -1),         # buffer negatif
        (float("nan"), 100.5, 4, 0.1),
        (100, float("inf"), 4, 0.1),
    ],
)
def test_plan_ditolak_bila_tidak_valid(bottom, top, rr, buf):
    plan, reason = compute_trade_plan(BULL, bottom, top, rr, buf)
    assert plan is None and reason


def test_plan_short_ditolak_bila_tp_negatif():
    plan, reason = compute_trade_plan(BEAR, 1.0, 1.02, 100, 0.1, max_risk_pct=1000)
    assert plan is None


def test_plan_ditolak_bila_risiko_terlalu_besar():
    plan, reason = compute_trade_plan(BULL, 100, 101, 4, 5.0)
    assert plan is None and "risiko" in reason


# ------------------------------------------------------------- alur lengkap
@pytest.mark.parametrize("bearish", [False, True])
def test_signal_lengkap_long_dan_short(bearish):
    htf, ltf = htf_candles(bearish), ltf_candles(bearish)
    calls = []
    res = analyze_symbol("TEST_USDT", CFG, htf, lambda: calls.append(1) or ltf, SETTINGS, now=123)
    assert len(res.records) == 1 and res.records[0].status == ST_DIPANTAU
    assert len(res.signals) == 1 and len(calls) == 1
    s = res.signals[0]
    assert s.direction == (BEAR if bearish else BULL)
    assert (s.htf, s.ltf) == ("H4", "M15")
    assert s.entry_ts == ltf[-1].ts
    assert s.rr == 4 and s.created_ts == 123
    if bearish:
        assert s.take_profit < s.entry_low < s.entry_high < s.stop_loss
    else:
        assert s.stop_loss < s.entry_low < s.entry_high < s.take_profit
    assert s.setup_id == res.records[0].setup_id
    assert s.key.count("|") == 5  # symbol|htf|ltf|ts|arah|setup_id


def test_tidak_ada_entry_ltf_sebelum_ob_htf_tersentuh():
    rows = list(HTF_ROWS[:14]) + [(103.5, 105, 102.5, 104.0)]  # tidak menyentuh 98-101
    htf = make_candles(rows, htf_candles()[0].ts, 14400)
    calls = []
    res = analyze_symbol("T_USDT", CFG, htf, lambda: calls.append(1) or ltf_candles(), SETTINGS)
    assert res.records[0].status == ST_MENUNGGU
    assert res.signals == [] and calls == []  # LTF bahkan tidak diambil


def test_setup_htf_invalid_tidak_memicu_ltf():
    rows = list(HTF_ROWS) + [(101.5, 101.8, 96, 97.5)]
    htf = make_candles(rows, htf_candles()[0].ts, 14400)
    calls = []
    res = analyze_symbol("T_USDT", CFG, htf, lambda: calls.append(1) or ltf_candles(), SETTINGS)
    assert res.records[0].status == ST_INVALID
    assert res.signals == [] and calls == []


def test_setup_htf_kedaluwarsa_setelah_terlalu_lama_dipantau(monkeypatch):
    monkeypatch.setitem(config.HTF_MONITOR_MAX_CANDLES, "H4", 2)
    rows = list(HTF_ROWS) + [(101.5, 104, 101.2, 103)] * 4  # tidak invalid, tidak menyentuh
    htf = make_candles(rows, htf_candles()[0].ts, 14400)
    res = analyze_symbol("T_USDT", CFG, htf, lambda: ltf_candles(), SETTINGS)
    assert res.records[0].status == ST_KEDALUWARSA and res.signals == []


def test_ltf_belum_terkonfirmasi_tidak_mengirim_signal():
    # LTF hanya sampai sebelum CHoCH (indeks 19)
    ltf = ltf_candles()[:19]
    res = analyze_symbol("T_USDT", CFG, htf_candles(), lambda: ltf, SETTINGS)
    assert res.signals == []
    assert res.records[0].ltf_state == LTF_BELUM


def test_menunggu_harga_masuk_ob_ltf_tidak_mengirim_signal():
    ltf = ltf_candles()[:24]  # sampai candle 23 (belum kembali ke OB LTF)
    res = analyze_symbol("T_USDT", CFG, htf_candles(), lambda: ltf, SETTINGS)
    assert res.signals == []
    assert "menunggu harga masuk OB LTF" == res.records[0].ltf_state


def test_signal_basi_tidak_dikirim():
    rows = list(LTF_ROWS) + [(99.9, 104, 99.8, 103.5)] * 3  # sentuhan sudah 3 candle lalu
    ltf = ltf_candles(rows=rows)
    res = analyze_symbol("T_USDT", CFG, htf_candles(), lambda: ltf, SETTINGS)
    assert res.signals == []


def test_ob_ltf_invalid_setelah_close_menembus():
    rows = list(LTF_ROWS[:24]) + [(100.5, 100.8, 97.0, 97.5)]  # close di bawah OB LTF & HTF
    ltf = ltf_candles(rows=rows)
    res = analyze_symbol("T_USDT", CFG, htf_candles(), lambda: ltf, SETTINGS)
    assert res.signals == []


def test_zona_ltf_terlalu_lebar_tidak_mengirim_signal():
    ltf = ltf_candles()
    # lebarkan candle OB LTF (indeks 19) menjadi >2.5%
    rows = list(LTF_ROWS)
    rows[19] = (99.2, 102.0, 96.5, 99.0)
    res = analyze_symbol(
        "T_USDT", CFG, htf_candles(), lambda: ltf_candles(rows=rows), SETTINGS
    )
    assert res.signals == []


def test_ltf_harus_searah_dengan_htf():
    # HTF bullish tetapi LTF bearish (cermin): tidak boleh ada signal
    res = analyze_symbol(
        "T_USDT", CFG, htf_candles(), lambda: ltf_candles(bearish=True), SETTINGS
    )
    assert res.signals == []


def test_setup_id_stabil_dan_unik():
    a = make_setup_id("BTC_USDT", "H4", "M15", BULL, 1000)
    assert a == make_setup_id("BTC_USDT", "H4", "M15", BULL, 1000)
    assert a != make_setup_id("BTC_USDT", "H4", "M15", BEAR, 1000)
    assert a != make_setup_id("ETH_USDT", "H4", "M15", BULL, 1000)
    assert a != make_setup_id("BTC_USDT", "D1", "H1", BULL, 1000)


def test_skip_ltf_untuk_setup_yang_sudah_terminal():
    res0 = analyze_symbol("T_USDT", CFG, htf_candles(), lambda: ltf_candles(), SETTINGS)
    sid = res0.records[0].setup_id
    calls = []
    res = analyze_symbol(
        "T_USDT", CFG, htf_candles(), lambda: calls.append(1) or ltf_candles(),
        SETTINGS, skip_ltf_ids={sid},
    )
    assert res.signals == [] and calls == []
