"""Tes scanner end-to-end (pasar tiruan), siklus main, duplikasi, error API."""

from __future__ import annotations

import pytest

import config
import main as app
import scanner.runner as runner_mod
from config import SMCParams
from scanner.market_data import MarketDataError
from scanner.models import ST_SINYAL
from scanner.runner import Scanner
from storage.state_manager import StateManager
from telegram_bot import keyboards as kb

from .helpers import htf_candles, ltf_candles

OWNER = 111
CONTRACTS = [
    {"symbol": "AAA_USDT", "quoteCoin": "USDT", "state": 0},
    {"symbol": "BBB_USDT", "quoteCoin": "USDT", "state": 0},
    {"symbol": "LOW_USDT", "quoteCoin": "USDT", "state": 0},
]
TICKERS = [
    {"symbol": "AAA_USDT", "lastPrice": 100, "amount24": 5e7},
    {"symbol": "BBB_USDT", "lastPrice": 100, "amount24": 4e7},
    {"symbol": "LOW_USDT", "lastPrice": 100, "amount24": 10},
]


@pytest.fixture(autouse=True)
def patches(monkeypatch):
    p = SMCParams(2, 2, 3, 3, 0.0, False)
    monkeypatch.setitem(config.SMC_PARAMS_BY_TF, "H4", p)
    monkeypatch.setitem(config.SMC_PARAMS_BY_TF, "M15", p)
    monkeypatch.setattr(runner_mod, "MIN_CANDLES", 10)


class FakeMarket:
    def __init__(self, data, fail=None, contracts=CONTRACTS, tickers=TICKERS):
        self.data = data            # {(symbol, tf): candles}
        self.fail = fail or set()   # simbol yang selalu error
        self.contracts = contracts
        self.tickers = tickers
        self.kline_calls = []
        self.list_error = False

    def get_contracts(self):
        if self.list_error:
            raise MarketDataError("down")
        return self.contracts

    def get_tickers(self):
        return self.tickers

    def get_klines(self, symbol, tf, count, now=None):
        self.kline_calls.append((symbol, tf))
        if symbol in self.fail:
            raise MarketDataError("timeout")
        return self.data.get((symbol, tf), [])


class Clock:
    def __init__(self):
        self.t = 1_700_100_000

    def __call__(self):
        return self.t


def bullish_market(**kw):
    data = {
        ("AAA_USDT", "H4"): htf_candles(),
        ("AAA_USDT", "M15"): ltf_candles(),
        ("BBB_USDT", "H4"): htf_candles(bearish=True),
        ("BBB_USDT", "M15"): ltf_candles(bearish=True),
    }
    return FakeMarket(data, **kw)


def make_state(tmp_path, only=("H4_M15",)):
    sm = StateManager(str(tmp_path), clock=Clock()).load()
    for sid in list(sm.settings["strategies"]):
        sm.settings["strategies"][sid] = sid in only
    sm.set_scanner_active(True)
    return sm


def test_scan_menghasilkan_long_dan_short_dan_memfilter_likuiditas(tmp_path):
    sm = make_state(tmp_path)
    market = bullish_market()
    sent = []
    summary = Scanner(sm, market, lambda s: sent.append(s) or True).run()
    assert summary.total_contracts == 3 and summary.eligible == 2
    assert summary.rejected == {"likuiditas rendah": 1}
    assert summary.scanned == 2 and summary.signals_sent == 2
    assert {s.symbol: s.direction for s in sent} == {"AAA_USDT": 1, "BBB_USDT": -1}
    assert all(sym != "LOW_USDT" for sym, _ in market.kline_calls)
    assert sm.data["stats"]["long"] == 1 and sm.data["stats"]["short"] == 1
    assert sm.data["pairs"]["AAA_USDT"]["s"].endswith("signal terkirim")


def test_tidak_ada_signal_duplikat_pada_scan_berikutnya(tmp_path):
    sm = make_state(tmp_path)
    sent = []
    Scanner(sm, bullish_market(), lambda s: sent.append(s) or True).run()
    assert len(sent) == 2
    # workflow berikutnya: state dimuat ulang dari disk
    sm2 = StateManager(str(tmp_path), clock=Clock()).load()
    market2 = bullish_market()
    sent2 = []
    summary = Scanner(sm2, market2, lambda s: sent2.append(s) or True).run()
    assert sent2 == [] and summary.signals_sent == 0
    # setup yang sudah berstatus sinyal tidak lagi menarik data LTF
    assert not any(tf == "M15" for _, tf in market2.kline_calls)
    assert all(e["status"] == ST_SINYAL for e in sm2.data["setups"].values())


def test_gagal_kirim_telegram_tidak_menandai_terkirim_dan_dicoba_lagi(tmp_path):
    sm = make_state(tmp_path)
    summary = Scanner(sm, bullish_market(), lambda s: False).run()
    assert summary.signals_sent == 0 and summary.signals_failed == 2
    assert sm.data["stats"]["sent"] == 0
    sent = []
    Scanner(sm, bullish_market(), lambda s: sent.append(s) or True).run()
    assert len(sent) == 2


def test_notifier_yang_melempar_exception_tidak_menghentikan_scan(tmp_path):
    sm = make_state(tmp_path)

    def boom(_):
        raise RuntimeError("jaringan")

    summary = Scanner(sm, bullish_market(), boom).run()
    assert summary.scanned == 2 and summary.signals_failed == 2


def test_pengaturan_strategi_off_tidak_dipindai(tmp_path):
    sm = make_state(tmp_path, only=("D1_H1",))  # H4_M15 OFF
    market = bullish_market()
    sent = []
    Scanner(sm, market, lambda s: sent.append(s) or True).run()
    assert sent == []
    assert all(tf in ("D1", "H1") for _, tf in market.kline_calls)


def test_semua_strategi_off(tmp_path):
    sm = make_state(tmp_path, only=())
    market = bullish_market()
    summary = Scanner(sm, market, lambda s: True).run()
    assert "Tidak ada strategi" in summary.note and market.kline_calls == []


def test_rr_dan_buffer_dari_pengaturan_dipakai(tmp_path):
    sm = make_state(tmp_path)
    sm.set_rr(2)
    sm.set_sl_buffer(0.5)
    sent = []
    Scanner(sm, bullish_market(), lambda s: sent.append(s) or True).run()
    s = next(x for x in sent if x.direction == 1)
    assert s.rr == 2
    assert s.stop_loss == pytest.approx(98.8 * (1 - 0.005))
    assert (s.take_profit - s.entry_high) / (s.entry_high - s.stop_loss) == pytest.approx(2)


def test_filter_likuiditas_dari_pengaturan(tmp_path):
    sm = make_state(tmp_path)
    sm.set_min_turnover(45_000_000)  # hanya AAA (5e7) yang lolos
    market = bullish_market()
    summary = Scanner(sm, market, lambda s: True).run()
    assert summary.eligible == 1
    assert {sym for sym, _ in market.kline_calls} == {"AAA_USDT"}


def test_error_api_satu_pair_tidak_menghentikan_pair_lain(tmp_path):
    sm = make_state(tmp_path)
    market = bullish_market(fail={"AAA_USDT"})
    sent = []
    summary = Scanner(sm, market, lambda s: sent.append(s) or True).run()
    assert summary.errors == 1 and summary.scanned == 2
    assert [s.symbol for s in sent] == ["BBB_USDT"]
    assert sm.data["pairs"]["AAA_USDT"]["s"] == "gagal mengambil data"


def test_error_beruntun_menghentikan_scan(tmp_path, monkeypatch):
    monkeypatch.setattr(runner_mod, "MAX_CONSECUTIVE_API_ERRORS", 2)
    contracts = [{"symbol": f"C{i}_USDT", "quoteCoin": "USDT", "state": 0} for i in range(6)]
    tickers = [{"symbol": f"C{i}_USDT", "lastPrice": 1, "amount24": 9e9} for i in range(6)]
    market = FakeMarket({}, fail={f"C{i}_USDT" for i in range(6)}, contracts=contracts, tickers=tickers)
    sm = make_state(tmp_path)
    summary = Scanner(sm, market, lambda s: True).run()
    assert summary.aborted and summary.scanned == 2 and "API MEXC" in summary.note


def test_daftar_kontrak_gagal_tidak_crash(tmp_path):
    sm = make_state(tmp_path)
    market = bullish_market()
    market.list_error = True
    summary = Scanner(sm, market, lambda s: True).run()
    assert summary.aborted and "Gagal mengambil daftar kontrak" in summary.note
    assert sm.scanner["last_summary"]["aborted"] is True


def test_data_kosong_atau_tidak_lengkap(tmp_path):
    sm = make_state(tmp_path)
    market = FakeMarket({("AAA_USDT", "H4"): htf_candles()[:5]})
    summary = Scanner(sm, market, lambda s: True).run()
    assert summary.errors == 0
    assert sm.data["pairs"]["AAA_USDT"]["s"] == "data tidak lengkap"
    assert sm.data["pairs"]["BBB_USDT"]["s"] == "data tidak lengkap"


def test_budget_waktu_membatasi_dan_cursor_melanjutkan(tmp_path):
    sm = make_state(tmp_path)
    market = FakeMarket({}, )
    ticks = iter(range(0, 1000))
    clock = lambda: next(ticks) * 100.0  # noqa: E731 setiap panggilan = +100 detik
    summary = Scanner(sm, market, lambda s: True, budget_seconds=150, clock=clock).run()
    assert summary.budget_hit and summary.scanned < summary.eligible
    assert sm.scanner["cursor"] == summary.scanned % summary.eligible


def test_pair_aktif_diprioritaskan(tmp_path):
    sm = make_state(tmp_path)
    Scanner(sm, bullish_market(), lambda s: False).run()  # setup 'dipantau' terdaftar
    sc = Scanner(sm, bullish_market(), lambda s: True)
    order = sc._order(["ZZZ_USDT", "AAA_USDT", "BBB_USDT"])
    assert set(order[:2]) == {"AAA_USDT", "BBB_USDT"} and order[2] == "ZZZ_USDT"


# --------------------------------------------------------- siklus main
class CycleClient:
    def __init__(self, batches):
        self.batches = list(batches)
        self.sent = []
        self.webhook_deleted = False

    def delete_webhook(self):
        self.webhook_deleted = True

    def get_updates(self, offset, timeout=0):
        return self.batches.pop(0) if self.batches else []

    def send_message(self, chat_id, text, keyboard=None):
        self.sent.append((chat_id, text, keyboard))


def upd(text, uid):
    return {"update_id": uid, "message": {"chat": {"id": OWNER}, "from": {"id": OWNER}, "text": text}}


def test_siklus_penuh_tombol_mulai_lalu_scan_dan_signal(tmp_path, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123:TESTTOKEN")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", str(OWNER))
    monkeypatch.delenv("TELEGRAM_ADMIN_IDS", raising=False)
    client = CycleClient([[upd("D1 → H1: ON ✅", 1), upd("H1 → M5: ON ✅", 2), upd(kb.BTN_MULAI, 3)]])
    market = bullish_market()
    monkeypatch.setattr(app, "TelegramClient", lambda token: client)
    monkeypatch.setattr(app, "MexcClient", lambda: market)

    code = app.run_cycle(str(tmp_path), listen_seconds=0, scan_budget=60, no_scan=False, dry_run=False)
    assert code == 0 and client.webhook_deleted
    texts = [t for _, t, _ in client.sent]
    assert any("DIAKTIFKAN" in t for t in texts)
    assert sum("SIGNAL LONG — AAA_USDT" in t for t in texts) == 1
    assert sum("SIGNAL SHORT — BBB_USDT" in t for t in texts) == 1
    # balasan tombol membawa keyboard persisten; pesan signal tidak mengganti keyboard
    for _, text, keyboard in client.sent:
        if "SIGNAL" in text:
            assert keyboard is None
        else:
            assert keyboard["is_persistent"] is True

    saved = StateManager(str(tmp_path)).load()
    assert saved.scanner["active"] is True and saved.offset == 4
    assert saved.settings["strategies"] == {"D1_H1": False, "H4_M15": True, "H1_M5": False}
    assert saved.data["stats"]["sent"] == 2


def test_siklus_tanpa_token_gagal_dengan_pesan_jelas(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert app.run_cycle(str(tmp_path), 0, 10, False, dry_run=False) == 2
    assert "BOT_TOKEN" in capsys.readouterr().err


def test_scanner_tidak_berjalan_bila_tidak_aktif(tmp_path, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123:TESTTOKEN")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", str(OWNER))
    client = CycleClient([[]])
    market = bullish_market()
    monkeypatch.setattr(app, "TelegramClient", lambda token: client)
    monkeypatch.setattr(app, "MexcClient", lambda: market)
    assert app.run_cycle(str(tmp_path), 0, 60, False, False) == 0
    assert market.kline_calls == [] and client.sent == []


def test_interval_scan_minimum_dihormati(tmp_path, monkeypatch):
    import time

    monkeypatch.setenv("BOT_TOKEN", "123:T")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", str(OWNER))
    sm = StateManager(str(tmp_path)).load()  # jam nyata, sama seperti run_cycle
    sm.set_scanner_active(True)
    sm.scanner["last_scan_ts"] = int(time.time())  # baru saja scan
    sm.save()
    market = bullish_market()
    monkeypatch.setattr(app, "TelegramClient", lambda token: CycleClient([[]]))
    monkeypatch.setattr(app, "MexcClient", lambda: market)
    app.run_cycle(str(tmp_path), 0, 60, False, False)
    assert market.kline_calls == []  # terlalu cepat -> tidak memindai

    # tombol Mulai Scanner memaksa scan walau baru saja memindai
    client = CycleClient([[upd(kb.BTN_MULAI, 9)]])
    monkeypatch.setattr(app, "TelegramClient", lambda token: client)
    app.run_cycle(str(tmp_path), 0, 60, False, False)
    assert market.kline_calls != []


def test_redact_filter_menyembunyikan_token():
    import logging

    f = app.RedactFilter(["SECRET123"])
    rec = logging.LogRecord("x", logging.INFO, "", 0, "token=SECRET123 gagal", (), None)
    f.filter(rec)
    assert "SECRET123" not in rec.getMessage() and "***" in rec.getMessage()
