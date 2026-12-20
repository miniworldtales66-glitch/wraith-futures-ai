"""Tes penyimpanan konfigurasi persisten, offset, registry, dan duplikasi signal."""

from __future__ import annotations

import json
import os

from config import DEFAULT_SETTINGS
from scanner.models import (
    BULL,
    ST_DIPANTAU,
    ST_INVALID,
    ST_KEDALUWARSA,
    ST_MENUNGGU,
    ST_SINYAL,
    SetupRecord,
    Signal,
)
from storage.state_manager import StateManager


class Clock:
    def __init__(self, t=1_700_000_000):
        self.t = t

    def __call__(self):
        return self.t


def make_signal(entry_ts=1000, setup_id="abc123", direction=BULL, symbol="BTC_USDT"):
    return Signal(
        symbol=symbol, htf="H4", ltf="M15", direction=direction, setup_id=setup_id,
        entry_ts=entry_ts, entry_low=99.0, entry_high=100.0, stop_loss=98.0,
        take_profit=104.0, rr=4, risk_pct=1.0, htf_ob_top=101, htf_ob_bottom=98,
        ltf_ob_top=100, ltf_ob_bottom=99, created_ts=1,
    )


def make_record(setup_id="abc123", status=ST_MENUNGGU, symbol="BTC_USDT"):
    return SetupRecord(
        setup_id=setup_id, symbol=symbol, htf="H4", ltf="M15", direction=BULL,
        ob_top=101, ob_bottom=98, ob_ts=500, status=status,
    )


def test_default_dan_file_dibuat(tmp_path):
    sm = StateManager(str(tmp_path), clock=Clock()).load()
    assert sm.settings == DEFAULT_SETTINGS
    assert sm.settings["rr"] == 4
    sm.save()
    assert os.path.exists(tmp_path / "state.json")


def test_pengaturan_bertahan_setelah_restart(tmp_path):
    sm = StateManager(str(tmp_path), clock=Clock()).load()
    assert sm.toggle_strategy("D1_H1") is False
    sm.set_rr(3)
    sm.set_sl_buffer(0.3)
    sm.set_min_turnover(5_000_000)
    sm.set_scanner_active(True)
    sm.set_offset(77)
    sm.save()

    again = StateManager(str(tmp_path), clock=Clock()).load()  # "workflow baru"
    assert again.settings["strategies"] == {"D1_H1": False, "H4_M15": True, "H1_M5": True}
    assert again.settings["rr"] == 3
    assert again.settings["sl_buffer_pct"] == 0.3
    assert again.settings["min_turnover_usdt"] == 5_000_000
    assert again.scanner["active"] is True
    assert again.offset == 77


def test_offset_tidak_pernah_mundur(tmp_path):
    sm = StateManager(str(tmp_path)).load()
    sm.set_offset(10)
    sm.set_offset(5)
    assert sm.offset == 10


def test_state_rusak_dipulihkan(tmp_path):
    (tmp_path / "state.json").write_text("{bukan json", encoding="utf-8")
    sm = StateManager(str(tmp_path)).load()
    assert sm.settings == DEFAULT_SETTINGS
    assert (tmp_path / "state.json.corrupt").exists()
    sm.save()
    assert json.loads((tmp_path / "state.json").read_text())["version"] == 1


def test_state_lama_dilengkapi_default(tmp_path):
    (tmp_path / "state.json").write_text(
        json.dumps({"settings": {"rr": 2}, "telegram": {"offset": 9}}), encoding="utf-8"
    )
    sm = StateManager(str(tmp_path)).load()
    assert sm.settings["rr"] == 2
    assert sm.settings["strategies"] == DEFAULT_SETTINGS["strategies"]
    assert sm.offset == 9
    assert "stats" in sm.data and "setups" in sm.data


def test_penyimpanan_atomik_tanpa_file_sementara(tmp_path):
    sm = StateManager(str(tmp_path)).load()
    sm.save()
    assert not os.path.exists(tmp_path / "state.json.tmp")


def test_duplikasi_signal_berdasarkan_kunci_dan_setup(tmp_path):
    sm = StateManager(str(tmp_path), clock=Clock()).load()
    sm.register_setup(make_record(status=ST_DIPANTAU))
    s = make_signal()
    assert not sm.is_duplicate(s)
    sm.mark_signal_sent(s)
    assert sm.is_duplicate(s)                       # kunci identik
    assert sm.is_duplicate(make_signal(entry_ts=2000))  # setup yang sama, candle lain
    assert not sm.is_duplicate(make_signal(setup_id="lain"))
    assert sm.data["stats"]["long"] == 1 and sm.data["stats"]["sent"] == 1
    assert sm.data["setups"]["abc123"]["status"] == ST_SINYAL


def test_duplikasi_bertahan_antar_eksekusi(tmp_path):
    sm = StateManager(str(tmp_path), clock=Clock()).load()
    sm.register_setup(make_record(status=ST_DIPANTAU))
    sm.mark_signal_sent(make_signal())
    sm.save()
    again = StateManager(str(tmp_path), clock=Clock()).load()
    assert again.is_duplicate(make_signal())


def test_setup_invalid_ditandai_dan_dihitung(tmp_path):
    sm = StateManager(str(tmp_path), clock=Clock()).load()
    sm.register_setup(make_record(status=ST_MENUNGGU))
    assert sm.data["stats"]["setup_valid"] == 1
    sm.register_setup(make_record(status=ST_INVALID))
    assert sm.data["setups"]["abc123"]["status"] == ST_INVALID
    assert sm.data["stats"]["setup_invalid"] == 1
    # status terminal tidak "hidup kembali"
    sm.register_setup(make_record(status=ST_DIPANTAU))
    assert sm.data["setups"]["abc123"]["status"] == ST_INVALID
    assert sm.data["stats"]["setup_invalid"] == 1


def test_setup_pertama_kali_terlihat_sudah_invalid_tidak_dicatat(tmp_path):
    sm = StateManager(str(tmp_path), clock=Clock()).load()
    sm.register_setup(make_record(status=ST_INVALID))
    sm.register_setup(make_record(setup_id="x2", status=ST_KEDALUWARSA))
    assert sm.data["setups"] == {}
    assert sm.data["stats"]["setup_valid"] == 0


def test_setup_hidup_basi_ditandai_kedaluwarsa(tmp_path):
    clock = Clock()
    sm = StateManager(str(tmp_path), clock=clock).load()
    sm.register_setup(make_record(status=ST_MENUNGGU))
    clock.t += 3 * 86400
    assert sm.expire_stale_setups() == 1
    assert sm.data["setups"]["abc123"]["status"] == ST_KEDALUWARSA
    assert sm.data["stats"]["setup_invalid"] == 1


def test_prune_membuang_data_lama(tmp_path):
    clock = Clock()
    sm = StateManager(str(tmp_path), clock=clock).load()
    sm.register_setup(make_record(status=ST_DIPANTAU))
    sm.mark_signal_sent(make_signal())
    clock.t += 30 * 86400
    sm.prune()
    assert sm.data["signals_sent"] == {}
    assert sm.data["setups"] == {}


def test_signal_terbaru_dibatasi(tmp_path):
    sm = StateManager(str(tmp_path), clock=Clock()).load()
    for i in range(40):
        sm.register_setup(make_record(setup_id=f"s{i}", status=ST_DIPANTAU))
        sm.mark_signal_sent(make_signal(setup_id=f"s{i}", entry_ts=i))
    assert len(sm.data["recent_signals"]) == 30
    assert sm.data["recent_signals"][-1]["setup_id"] == "s39"


def test_toggle_strategi_tidak_dikenal(tmp_path):
    sm = StateManager(str(tmp_path)).load()
    try:
        sm.toggle_strategy("XX_YY")
    except KeyError:
        return
    raise AssertionError("seharusnya KeyError")
