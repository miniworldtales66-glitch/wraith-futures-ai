"""Tes pengaturan timeframe/strategi, pemetaan konfigurasi, dan jaminan
bahwa tidak ada fungsi trading otomatis di dalam proyek."""

from __future__ import annotations

import pathlib
import re

import config

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_tiga_konfigurasi_timeframe_sesuai_spesifikasi():
    pairs = [(s.id, s.htf, s.ltf) for s in config.STRATEGIES]
    assert pairs == [("D1_H1", "D1", "H1"), ("H4_M15", "H4", "M15"), ("H1_M5", "H1", "M5")]


def test_semua_timeframe_punya_pemetaan_lengkap():
    used = {t for s in config.STRATEGIES for t in (s.htf, s.ltf)}
    for tf in used:
        assert tf in config.TF_INTERVAL and tf in config.TF_SECONDS
        assert tf in config.TF_CANDLE_COUNT and config.TF_CANDLE_COUNT[tf] >= config.MIN_CANDLES


def test_htf_lebih_besar_dari_ltf():
    for s in config.STRATEGIES:
        assert config.TF_SECONDS[s.htf] > config.TF_SECONDS[s.ltf]


def test_default_rr_1_banding_4_dan_semua_strategi_aktif():
    assert config.DEFAULT_SETTINGS["rr"] == 4
    assert all(config.DEFAULT_SETTINGS["strategies"].values())
    assert set(config.DEFAULT_SETTINGS["strategies"]) == {s.id for s in config.STRATEGIES}


def test_default_settings_tidak_termutasi_oleh_state(tmp_path):
    from storage.state_manager import StateManager

    sm = StateManager(str(tmp_path)).load()
    sm.toggle_strategy("D1_H1")
    sm.set_rr(2)
    assert config.DEFAULT_SETTINGS["rr"] == 4
    assert config.DEFAULT_SETTINGS["strategies"]["D1_H1"] is True


def test_opsi_menu_mencakup_default():
    assert config.DEFAULT_SETTINGS["rr"] in config.RR_OPTIONS
    assert config.DEFAULT_SETTINGS["sl_buffer_pct"] in config.BUFFER_OPTIONS
    assert config.DEFAULT_SETTINGS["min_turnover_usdt"] in config.LIQUIDITY_OPTIONS


def test_chat_id_dan_admin_dibaca_dari_environment(monkeypatch):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123, -100456 ;abc")
    assert config.get_allowed_chat_ids() == (123, -100456)
    monkeypatch.delenv("TELEGRAM_CHAT_ID")
    assert config.get_allowed_chat_ids() == ()
    monkeypatch.setenv("TELEGRAM_ADMIN_IDS", "9,x")
    assert config.get_admin_ids() == (9,)


# ------------------------------------------------- tanpa trading otomatis
FORBIDDEN_API_PATHS = [
    "/api/v1/private",
    "/api/v1/order",
    "submit_order",
    "place_order",
    "create_order",
    "cancel_order",
    "close_position",
    "open_position",
    "change_leverage",
]


def python_files():
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT)
        if rel.parts[0] in ("tests", ".github", "__pycache__") or "__pycache__" in rel.parts:
            continue
        yield p


def test_tidak_ada_fungsi_atau_endpoint_trading():
    offenders = []
    for path in python_files():
        text = path.read_text(encoding="utf-8").lower()
        for needle in FORBIDDEN_API_PATHS:
            if needle in text:
                offenders.append((path.name, needle))
    assert offenders == []


def test_tidak_ada_api_key_atau_penandatanganan_request():
    pattern = re.compile(r"(api[_-]?key|api[_-]?secret|hmac|signature|x-mexc-apikey)", re.I)
    hits = [p.name for p in python_files() if pattern.search(p.read_text(encoding="utf-8"))]
    assert hits == []


def test_klien_mexc_hanya_memakai_get_dan_endpoint_publik():
    text = (ROOT / "scanner" / "market_data.py").read_text(encoding="utf-8")
    assert ".post(" not in text and ".put(" not in text and ".delete(" not in text
    paths = set(re.findall(r'"(/api/v1/[^"{}]*)', text)) | set(re.findall(r'f"\{self\.base_url\}(/[^"]*)"', text))
    for p in paths:
        assert p.startswith("/api/v1/contract/"), p


def test_tidak_ada_token_tertulis_di_source():
    token_like = re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b")
    for path in ROOT.rglob("*"):
        if path.is_file() and path.suffix in {".py", ".yml", ".md", ".txt", ".ini"}:
            assert not token_like.search(path.read_text(encoding="utf-8", errors="ignore")), path


def test_workflow_memakai_github_secrets():
    wf = (ROOT / ".github" / "workflows" / "scanner.yml").read_text(encoding="utf-8")
    assert "secrets.BOT_TOKEN" in wf and "secrets.TELEGRAM_CHAT_ID" in wf
    assert "cron:" in wf and "workflow_dispatch" in wf
    assert "bot-state" in wf  # state persisten di branch khusus
