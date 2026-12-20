"""Tes deteksi swing, BOS, CHoCH, Order Block, FVG, mitigasi/invalidasi."""

from __future__ import annotations

import pytest

from config import SMCParams
from scanner.imbalance import find_fvgs
from scanner.models import BEAR, BULL, Candle
from scanner.order_block import evaluate_zone
from scanner.smc import detect_setups
from scanner.structure import detect_structure, find_swings

from .helpers import (
    HTF_ROWS,
    LTF_ROWS,
    htf_candles,
    ltf_candles,
    make_candles,
    mirror_rows,
)

P = SMCParams(swing_left=2, swing_right=2, ob_lookback=3, fvg_max_gap=3,
              fvg_min_pct=0.0, ob_use_body=False)


# ----------------------------------------------------------------- swing
def test_swing_dikonfirmasi_setelah_candle_kanan_close():
    c = htf_candles()
    swings = find_swings(c, 2, 2)
    high = next(s for s in swings if s.kind == "high" and s.index == 2)
    assert high.price == 105
    assert high.confirmed_at == 4  # index + right
    low = next(s for s in swings if s.kind == "low" and s.index == 6)
    assert low.price == 98 and low.confirmed_at == 8


def test_swing_parameter_dapat_diubah():
    c = htf_candles()
    assert find_swings(c, 2, 2) != find_swings(c, 1, 1)
    with pytest.raises(ValueError):
        find_swings(c, 0, 2)


# ------------------------------------------------------- BOS / tanpa look-ahead
def test_bos_bullish_terdeteksi():
    c = htf_candles()
    events = detect_structure(c, find_swings(c, 2, 2))
    assert [(e.kind, e.direction, e.index, e.level) for e in events] == [
        ("BOS", BULL, 7, 105)
    ]


def test_bos_bearish_terdeteksi_simetris():
    c = htf_candles(bearish=True)
    events = detect_structure(c, find_swings(c, 2, 2))
    assert [(e.kind, e.direction, e.index) for e in events] == [("BOS", BEAR, 7)]


def test_struktur_tidak_memakai_candle_masa_depan():
    """Event pada data terpotong harus identik dengan event pada data penuh
    yang indeksnya masih dalam rentang potongan (bukti tanpa look-ahead)."""
    full = ltf_candles()
    full_events = detect_structure(full, find_swings(full, 2, 2))
    for k in range(8, len(full) + 1):
        cut = full[:k]
        cut_events = detect_structure(cut, find_swings(cut, 2, 2))
        expected = [e for e in full_events if e.index < k]
        assert cut_events == expected, f"look-ahead terdeteksi pada potongan {k}"


def test_swing_tidak_dipakai_sebelum_terkonfirmasi():
    full = htf_candles()
    for k in range(5, len(full)):
        cut = full[:k]
        for s in find_swings(cut, 2, 2):
            assert s.confirmed_at <= k - 1


# --------------------------------------------------------------- CHoCH
def test_choch_bullish_setelah_bos_bearish():
    c = ltf_candles()
    events = detect_structure(c, find_swings(c, 2, 2))
    assert [(e.kind, e.direction, e.index) for e in events] == [
        ("BOS", BEAR, 9),
        ("CHOCH", BULL, 20),
    ]


def test_choch_bearish_setelah_bos_bullish():
    c = ltf_candles(bearish=True)
    events = detect_structure(c, find_swings(c, 2, 2))
    assert [(e.kind, e.direction, e.index) for e in events] == [
        ("BOS", BULL, 9),
        ("CHOCH", BEAR, 20),
    ]


def test_penembusan_sumbu_tanpa_close_bukan_bos():
    rows = list(HTF_ROWS[:7]) + [(99, 106, 98.8, 104.5)] + list(HTF_ROWS[8:])
    c = make_candles(rows, 0, 14400)  # sumbu 106 tetapi close 104.5 < 105
    assert [e for e in detect_structure(c, find_swings(c, 2, 2)) if e.index == 7] == []


# ---------------------------------------------------------- Order Block + FVG
def test_ob_bullish_valid_dengan_fvg_dan_bos():
    setups = detect_setups(htf_candles(), P, "BOS")
    assert len(setups) == 1
    s = setups[0]
    assert s.direction == BULL
    assert s.ob.index == 6
    assert (s.ob.bottom, s.ob.top) == (98, 101)
    assert (s.fvg.bottom, s.fvg.top) == (101, 104)
    assert s.confirmed_index == 8


def test_ob_bearish_valid_simetris():
    s = detect_setups(htf_candles(bearish=True), P, "BOS")[0]
    assert s.direction == BEAR and s.ob.index == 6
    assert (s.ob.bottom, s.ob.top) == (99, 102)
    assert (s.fvg.bottom, s.fvg.top) == (96, 99)


def test_tidak_setiap_candle_berlawanan_warna_menjadi_ob():
    """Hanya SATU OB dari seluruh deret walau ada banyak candle bearish."""
    c = htf_candles()
    bearish_candles = [i for i, x in enumerate(c) if x.close < x.open]
    assert len(bearish_candles) >= 5
    assert len(detect_setups(c, P, "BOS")) == 1


def test_ob_tanpa_fvg_ditolak():
    rows = list(HTF_ROWS)
    rows[8] = (105.5, 108, 100.5, 107)  # low candle 8 turun -> tidak ada celah
    assert detect_setups(make_candles(rows, 0, 14400), P, "BOS") == []


def test_fvg_bullish_dan_bearish():
    rows = [(10, 11, 9, 10.5), (10.5, 15, 10.4, 14.8), (14.8, 16, 13, 15.5)]
    f = find_fvgs(make_candles(rows, 0, 60))
    assert len(f) == 1 and f[0].direction == BULL
    assert (f[0].bottom, f[0].top) == (11, 13)
    f2 = find_fvgs(make_candles(mirror_rows(rows), 0, 60))
    assert len(f2) == 1 and f2[0].direction == BEAR
    assert (f2[0].bottom, f2[0].top) == (187, 189)


def test_fvg_ukuran_minimum():
    rows = [(10, 11, 9, 10.5), (10.5, 15, 10.4, 14.8), (14.8, 16, 11.001, 15.5)]
    c = make_candles(rows, 0, 60)
    assert len(find_fvgs(c, 0.0)) == 1
    assert find_fvgs(c, 0.01) == []


def test_ob_menggunakan_body_bila_dikonfigurasi():
    body = SMCParams(2, 2, 3, 3, 0.0, True)
    s = detect_setups(htf_candles(), body, "BOS")[0]
    assert (s.ob.bottom, s.ob.top) == (99, 100.5)


def test_break_kind_tidak_valid():
    with pytest.raises(ValueError):
        detect_setups(htf_candles(), P, "XYZ")


def test_ltf_setup_choch_lengkap():
    s = detect_setups(ltf_candles(), P, "CHOCH")
    assert len(s) == 1
    assert s[0].direction == BULL and s[0].ob.index == 19
    assert (s[0].ob.bottom, s[0].ob.top) == (98.8, 99.4)
    assert s[0].confirmed_index == 21


# ------------------------------------------------------ mitigasi / invalidasi
def test_mitigasi_dan_invalidasi_bullish():
    c = htf_candles()
    ok = evaluate_zone(c, BULL, 101, 98, 9)
    assert ok.touch_index == 14 and ok.invalid_index is None

    rows = list(HTF_ROWS) + [(101.5, 101.8, 96, 97.5)]  # close 97.5 < 98
    inv = evaluate_zone(make_candles(rows, 0, 14400), BULL, 101, 98, 9)
    assert inv.touch_index == 14 and inv.invalid_index == 15


def test_candle_sentuh_sekaligus_close_tembus_dianggap_invalid():
    rows = list(HTF_ROWS[:14]) + [(103.5, 104, 96, 97)]
    st = evaluate_zone(make_candles(rows, 0, 14400), BULL, 101, 98, 9)
    assert st.invalid_index == 14 and st.touch_index is None


def test_mitigasi_dan_invalidasi_bearish():
    c = htf_candles(bearish=True)
    st = evaluate_zone(c, BEAR, 102, 99, 9)
    assert st.touch_index == 14 and st.invalid_index is None
    rows = mirror_rows(list(HTF_ROWS) + [(101.5, 101.8, 96, 97.5)])
    st2 = evaluate_zone(make_candles(rows, 0, 14400), BEAR, 102, 99, 9)
    assert st2.invalid_index == 15


def test_data_terlalu_pendek_tidak_error():
    c = [Candle(i * 60, 1, 1.1, 0.9, 1.0) for i in range(4)]
    assert detect_setups(c, P, "BOS") == []
