"""Tes menu Telegram, otorisasi, pengaturan persisten, offset update, format pesan."""

from __future__ import annotations

import pytest
import requests

import main as app
from scanner.models import BEAR, BULL
from storage.state_manager import StateManager
from telegram_bot import keyboards as kb
from telegram_bot import messages as msg
from telegram_bot.client import TelegramClient, TelegramError, split_message
from telegram_bot.handlers import (
    BotContext,
    handle_text,
    is_authorized,
    keyboard_for_reply,
    normalize,
    process_update,
)

from .test_state import make_signal

OWNER = 111


def make_ctx(tmp_path, **kw):
    state = StateManager(str(tmp_path)).load()
    return BotContext(state, allowed_chat_ids=(OWNER,), admin_ids=kw.get("admins", ()))


def update(text, uid=1, chat=OWNER, user=OWNER):
    return {
        "update_id": uid,
        "message": {"chat": {"id": chat}, "from": {"id": user}, "text": text},
    }


def labels(markup):
    return [[b["text"] for b in row] for row in markup["keyboard"]]


# ------------------------------------------------------------- keyboard
def test_menu_utama_persisten_sesuai_susunan():
    m = kb.main_menu()
    assert labels(m) == [
        ["🔎 Mulai Scanner", "⏸️ Hentikan Scanner"],
        ["⚙️ Pengaturan Strategi", "📊 Status Scanner"],
        ["📡 Sinyal Terbaru", "📈 Statistik Signal"],
        ["💹 Daftar Pair", "ℹ️ Bantuan"],
    ]
    assert m["resize_keyboard"] is True and m["is_persistent"] is True


def test_submenu_pengaturan_punya_tombol_kembali(tmp_path):
    ctx = make_ctx(tmp_path)
    m = kb.settings_menu(ctx.state.settings)
    flat = [t for row in labels(m) for t in row]
    assert "D1 → H1: ON ✅" in flat and "H4 → M15: ON ✅" in flat and "H1 → M5: ON ✅" in flat
    assert kb.BTN_RR in flat and kb.BTN_BUFFER in flat and kb.BTN_LIKUIDITAS in flat
    assert kb.BTN_KEMBALI_UTAMA in flat
    for builder in (kb.rr_menu, kb.buffer_menu, kb.liquidity_menu):
        assert kb.BTN_KEMBALI_PENGATURAN in [t for r in labels(builder(ctx.state.settings)) for t in r]


def test_setiap_tombol_menu_punya_fungsi(tmp_path):
    """Tidak ada tombol dekorasi: setiap label di setiap keyboard menghasilkan
    balasan selain 'perintah tidak dikenali'."""
    ctx = make_ctx(tmp_path)
    for menu in ("utama", "pengaturan", "rr", "buffer", "likuiditas"):
        for row in labels(kb.keyboard_for(menu, ctx.state.settings)):
            for text in row:
                replies = handle_text(text, ctx)
                assert replies, text
                assert replies[0].text != msg.text_unknown(), f"tombol mati: {text}"
                # kembalikan agar tes independen
                ctx.state.set_menu("utama")


def test_navigasi_submenu_dan_kembali(tmp_path):
    ctx = make_ctx(tmp_path)
    r = handle_text(kb.BTN_PENGATURAN, ctx)[0]
    assert r.menu == "pengaturan" and "PENGATURAN STRATEGI" in r.text
    r = handle_text(kb.BTN_RR, ctx)[0]
    assert r.menu == "rr"
    r = handle_text(kb.BTN_KEMBALI_PENGATURAN, ctx)[0]
    assert r.menu == "pengaturan"
    r = handle_text(kb.BTN_KEMBALI_UTAMA, ctx)[0]
    assert r.menu == "utama"


# ------------------------------------------------------------ otorisasi
def test_otorisasi():
    msg_ok = {"chat": {"id": OWNER}, "from": {"id": OWNER}}
    assert is_authorized(msg_ok, (OWNER,), ())
    assert not is_authorized({"chat": {"id": 5}, "from": {"id": 5}}, (OWNER,), ())
    assert not is_authorized(msg_ok, (), ())  # tanpa konfigurasi -> tolak semua
    grup = {"chat": {"id": -100}, "from": {"id": 7}}
    assert is_authorized(grup, (-100,), ())
    assert not is_authorized(grup, (-100,), (OWNER,))      # admin dibatasi
    assert is_authorized({"chat": {"id": -100}, "from": {"id": OWNER}}, (-100,), (OWNER,))


def test_pengguna_tidak_berwenang_ditolak_dan_tidak_mengubah_state(tmp_path):
    ctx = make_ctx(tmp_path)
    out = process_update(update(kb.BTN_MULAI, chat=999, user=999), ctx)
    assert out and out[0][1].text == msg.text_unauthorized() and out[0][1].menu is None
    assert ctx.state.scanner["active"] is False
    assert ctx.force_scan is False
    out = process_update(update("D1 → H1: ON ✅", chat=999, user=999), ctx)
    assert ctx.state.settings["strategies"]["D1_H1"] is True
    assert keyboard_for_reply(out[0][1], ctx) is None


def test_update_non_pesan_diabaikan(tmp_path):
    ctx = make_ctx(tmp_path)
    assert process_update({"update_id": 1, "edited_message": {}}, ctx) == []
    out = process_update(
        {"update_id": 2, "message": {"chat": {"id": OWNER}, "from": {"id": OWNER}}}, ctx
    )
    assert out[0][1].text == msg.text_unknown()


# ----------------------------------------------------- start / stop scanner
def test_mulai_dan_hentikan_scanner(tmp_path):
    ctx = make_ctx(tmp_path)
    r = handle_text(kb.BTN_MULAI, ctx)[0]
    assert ctx.state.scanner["active"] and ctx.force_scan
    assert "DIAKTIFKAN" in r.text and "GitHub Actions" in r.text
    r = handle_text(kb.BTN_MULAI, ctx)[0]
    assert "sudah dalam keadaan AKTIF" in r.text
    r = handle_text(kb.BTN_HENTI, ctx)[0]
    assert not ctx.state.scanner["active"] and "DIHENTIKAN" in r.text
    r = handle_text(kb.BTN_HENTI, ctx)[0]
    assert "tidak aktif" in r.text


def test_mulai_scanner_tanpa_strategi_aktif_memberi_peringatan(tmp_path):
    ctx = make_ctx(tmp_path)
    for s in ("D1_H1", "H4_M15", "H1_M5"):
        ctx.state.toggle_strategy(s)
    assert "Belum ada strategi" in handle_text(kb.BTN_MULAI, ctx)[0].text


# --------------------------------------------------- pengaturan persisten
def test_toggle_strategi_lewat_tombol_dan_persisten(tmp_path):
    ctx = make_ctx(tmp_path)
    r = handle_text("D1 → H1: ON ✅", ctx)[0]
    assert "OFF" in r.text and ctx.state.settings["strategies"]["D1_H1"] is False
    ctx.state.save()
    again = StateManager(str(tmp_path)).load()
    assert again.settings["strategies"]["D1_H1"] is False
    assert again.settings["strategies"]["H4_M15"] is True
    # label keyboard mengikuti state
    assert "D1 → H1: OFF ⛔" in [t for row in labels(kb.settings_menu(again.settings)) for t in row]
    handle_text("D1 → H1: OFF ⛔", ctx)
    assert ctx.state.settings["strategies"]["D1_H1"] is True


def test_semua_tiga_strategi_dapat_di_toggle(tmp_path):
    ctx = make_ctx(tmp_path)
    for label, sid in (("H4 → M15: ON ✅", "H4_M15"), ("H1 → M5: ON ✅", "H1_M5")):
        handle_text(label, ctx)
        assert ctx.state.settings["strategies"][sid] is False


def test_ubah_rr_buffer_likuiditas(tmp_path):
    ctx = make_ctx(tmp_path)
    handle_text("RR 1:3", ctx)
    assert ctx.state.settings["rr"] == 3
    handle_text("✅ RR 1:5", ctx)
    assert ctx.state.settings["rr"] == 5
    handle_text("Buffer 0.30%", ctx)
    assert ctx.state.settings["sl_buffer_pct"] == 0.30
    handle_text("≥ 5 jt USDT", ctx)
    assert ctx.state.settings["min_turnover_usdt"] == 5_000_000
    handle_text("✅ ≥ 50 jt USDT", ctx)
    assert ctx.state.settings["min_turnover_usdt"] == 50_000_000
    ctx.state.save()
    again = StateManager(str(tmp_path)).load()
    assert (again.settings["rr"], again.settings["sl_buffer_pct"],
            again.settings["min_turnover_usdt"]) == (5, 0.30, 50_000_000)


def test_nilai_di_luar_opsi_ditolak(tmp_path):
    ctx = make_ctx(tmp_path)
    handle_text("RR 1:99", ctx)
    handle_text("Buffer 7.00%", ctx)
    assert ctx.state.settings["rr"] == 4
    assert ctx.state.settings["sl_buffer_pct"] == 0.10


def test_tombol_informasi(tmp_path):
    ctx = make_ctx(tmp_path)
    for btn, expected in (
        (kb.BTN_STATUS, "STATUS SCANNER"),
        (kb.BTN_SINYAL, "SINYAL TERBARU"),
        (kb.BTN_STATISTIK, "STATISTIK SIGNAL"),
        (kb.BTN_PAIR, "DAFTAR PAIR"),
        (kb.BTN_BANTUAN, "BANTUAN"),
    ):
        assert expected in handle_text(btn, ctx)[0].text


def test_slash_start_hanya_menampilkan_menu(tmp_path):
    ctx = make_ctx(tmp_path)
    r = process_update(update("/start"), ctx)[0][1]
    assert r.menu == "utama" and "Menu Utama" in r.text


def test_normalisasi_teks():
    assert normalize("  ⏸️   Hentikan  Scanner ") == normalize("⏸ Hentikan Scanner")
    assert normalize("D1 -> H1") == "d1 → h1"


# --------------------------------------------------------------- pesan
def test_format_signal_long_dan_short():
    long_text = msg.format_signal(make_signal(direction=BULL))
    for part in ("🔥 WRAITH FUTURES AI", "🟢 SIGNAL LONG — BTC_USDT", "HIGHER TIMEFRAME: H4",
                 "✅ Bullish Order Block", "✅ OB + Imbalance", "✅ Bullish BOS",
                 "LOWER TIMEFRAME: M15", "✅ Bullish CHoCH", "📍 ENTRY ZONE:",
                 "99.0 – 100.0".replace(".0", ".00"), "🛑 STOP LOSS:", "🎯 TAKE PROFIT:",
                 "⚖️ RISK REWARD: 1:4", "📌 STATUS: SELURUH KONDISI TERKONFIRMASI",
                 "bukan jaminan profit"):
        assert part in long_text, part
    short_text = msg.format_signal(make_signal(direction=BEAR))
    assert "🔴 SIGNAL SHORT" in short_text and "Bearish CHoCH" in short_text
    assert "Bullish" not in short_text


def test_format_harga_koin_murah():
    assert msg.fmt_price(0.00001234) == "0.00001234"
    assert msg.fmt_price(65000.5) == "65000.50"
    assert msg.fmt_price(1.5) == "1.50"
    assert msg.fmt_price(float("nan")) == "-"


def test_status_menampilkan_semua_field(tmp_path):
    ctx = make_ctx(tmp_path)
    text = msg.text_status(ctx.state.data)
    for part in ("Status:", "Pair", "Setup HTF aktif ditemukan", "OB HTF yang sedang ditunggu",
                 "Setup LTF yang sedang dipantau", "Sinyal terkirim", "Pemindaian terakhir"):
        assert part in text


def test_split_message_panjang():
    text = "\n".join(f"baris {i} " + "x" * 50 for i in range(300))
    chunks = split_message(text)
    assert len(chunks) > 1 and all(len(c) <= 3900 for c in chunks)
    assert "\n".join(chunks) == text


# ---------------------------------------------- update offset & pengiriman
class FakeClient:
    def __init__(self, batches):
        self.batches = list(batches)
        self.sent = []
        self.offsets = []

    def get_updates(self, offset, timeout=0):
        self.offsets.append(offset)
        return self.batches.pop(0) if self.batches else []

    def send_message(self, chat_id, text, keyboard=None):
        self.sent.append((chat_id, text, keyboard))


def test_offset_disimpan_sehingga_update_tidak_diproses_ulang(tmp_path):
    ctx = make_ctx(tmp_path)
    client = FakeClient([[update("D1 → H1: ON ✅", uid=10), update(kb.BTN_STATUS, uid=11)]])
    outbox = app.Outbox(client, dry_run=False)
    assert app.process_pending_updates(client, outbox, ctx, timeout=0) == 2
    assert ctx.state.offset == 12
    assert ctx.state.settings["strategies"]["D1_H1"] is False
    assert len(client.sent) == 2 and client.sent[0][2]["is_persistent"] is True

    # "workflow berikutnya": state dimuat ulang -> offset dipakai, tidak ada toggle ganda
    again = BotContext(StateManager(str(tmp_path)).load(), (OWNER,), ())
    client2 = FakeClient([[]])
    app.process_pending_updates(client2, app.Outbox(client2, False), again, 0)
    assert client2.offsets == [12]
    assert again.state.settings["strategies"]["D1_H1"] is False


def test_error_handler_tidak_menghentikan_update_lain(tmp_path, monkeypatch):
    ctx = make_ctx(tmp_path)
    real = app.process_update
    def boom(u, c):
        if u["update_id"] == 1:
            raise RuntimeError("rusak")
        return real(u, c)
    monkeypatch.setattr(app, "process_update", boom)
    client = FakeClient([[update("x", uid=1), update(kb.BTN_STATUS, uid=2)]])
    app.process_pending_updates(client, app.Outbox(client, False), ctx, 0)
    assert ctx.state.offset == 3 and len(client.sent) == 1


# ------------------------------------------------------- klien Telegram
class RaisingSession:
    def __init__(self, exc):
        self.exc = exc

    def post(self, url, json=None, timeout=None):
        raise self.exc


class RespSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.posts = []

    def post(self, url, json=None, timeout=None):
        self.posts.append((url, json))
        return self.responses.pop(0)


class R:
    def __init__(self, status, body):
        self.status_code, self._b = status, body

    def json(self):
        return self._b


def test_token_tidak_bocor_di_pesan_error():
    token = "1234" + "56789:" + "SECRET_TOKEN_VALUE_" + "abcdefghijklmnopqrst"  # dirakit saat runtime
    exc = requests.ConnectionError(f"HTTPSConnectionPool url=/bot{token}/getUpdates")
    c = TelegramClient(token, session=RaisingSession(exc), sleep=lambda s: None)
    with pytest.raises(TelegramError) as info:
        c.get_updates(0)
    assert token not in str(info.value)
    assert "SECRET_TOKEN" not in repr(info.value)


def test_klien_tanpa_token_ditolak():
    with pytest.raises(TelegramError):
        TelegramClient("")


def test_retry_429_lalu_berhasil():
    sess = RespSession([
        R(429, {"ok": False, "parameters": {"retry_after": 1}}),
        R(200, {"ok": True, "result": [{"update_id": 1}]}),
    ])
    sleeps = []
    c = TelegramClient("t", session=sess, sleep=sleeps.append)
    assert c.get_updates(5, 0) == [{"update_id": 1}]
    assert sleeps and sess.posts[0][1]["offset"] == 5


def test_send_message_keyboard_hanya_di_potongan_terakhir():
    sess = RespSession([R(200, {"ok": True, "result": {}})] * 5)
    c = TelegramClient("t", session=sess, sleep=lambda s: None)
    c.send_message(1, "\n".join("y" * 100 for _ in range(120)), kb.main_menu())
    payloads = [p for _, p in sess.posts]
    assert len(payloads) >= 2
    assert all("reply_markup" not in p for p in payloads[:-1])
    assert payloads[-1]["reply_markup"]["is_persistent"] is True


def test_telegram_ok_false_menjadi_error():
    c = TelegramClient("t", session=RespSession([R(401, {"ok": False, "description": "Unauthorized"})]),
                       sleep=lambda s: None)
    with pytest.raises(TelegramError) as info:
        c.delete_webhook()
    assert "Unauthorized" in str(info.value)
