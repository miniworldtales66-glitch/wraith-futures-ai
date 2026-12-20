"""Penyimpanan state persisten dalam satu file JSON.

Di GitHub Actions, folder state di-checkout dari branch khusus ``bot-state``
dan di-commit kembali setelah tiap eksekusi (lihat workflow). Dengan begitu
pengaturan, offset Telegram, registry setup, dan riwayat signal bertahan antar
eksekusi walaupun runner Actions selalu bersih di awal.

Penulisan atomik (file sementara + ``os.replace``). File yang rusak dipindah ke
``state.json.corrupt`` dan state default dipakai kembali.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

from config import (
    ALIVE_SETUP_STALE_SECONDS,
    DEFAULT_SETTINGS,
    MAX_RECENT_SIGNALS,
    MAX_REGISTRY_SIZE,
    SIGNAL_KEY_RETENTION_DAYS,
    TERMINAL_SETUP_RETENTION_DAYS,
)
from scanner.models import (
    BULL,
    SetupRecord,
    Signal,
    ST_DIPANTAU,
    ST_INVALID,
    ST_KEDALUWARSA,
    ST_MENUNGGU,
    ST_SINYAL,
    TERMINAL_STATUSES,
)

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1


def default_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "telegram": {"offset": 0, "menu": "utama"},
        "scanner": {
            "active": False,
            "started_ts": None,
            "stopped_ts": None,
            "last_scan_ts": None,
            "cursor": 0,
            "last_summary": {},
        },
        "settings": copy.deepcopy(DEFAULT_SETTINGS),
        "setups": {},
        "signals_sent": {},
        "recent_signals": [],
        "stats": {
            "long": 0,
            "short": 0,
            "setup_valid": 0,
            "setup_invalid": 0,
            "sent": 0,
        },
        "pairs": {},
    }


def _merge_defaults(loaded: Any, defaults: Any) -> Any:
    """Isi kunci yang hilang dengan nilai default (migrasi ringan)."""
    if not isinstance(defaults, dict):
        return loaded if loaded is not None else defaults
    if not isinstance(loaded, dict):
        return copy.deepcopy(defaults)
    merged = dict(loaded)
    for key, value in defaults.items():
        if key not in merged:
            merged[key] = copy.deepcopy(value)
        elif isinstance(value, dict) and key not in ("setups", "signals_sent", "pairs"):
            merged[key] = _merge_defaults(merged[key], value)
    return merged


class StateManager:
    def __init__(self, directory: str, clock=time.time) -> None:
        self.directory = directory
        self.path = os.path.join(directory, "state.json")
        self._clock = clock
        self.data: Dict[str, Any] = default_state()

    # ------------------------------------------------------------------
    # Muat / simpan
    # ------------------------------------------------------------------
    def load(self) -> "StateManager":
        os.makedirs(self.directory, exist_ok=True)
        if not os.path.exists(self.path):
            self.data = default_state()
            return self
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if not isinstance(loaded, dict):
                raise ValueError("state bukan objek JSON")
            self.data = _merge_defaults(loaded, default_state())
        except (OSError, ValueError) as exc:
            log.error("State rusak (%s). Disimpan sebagai .corrupt, memakai default.", exc)
            try:
                os.replace(self.path, self.path + ".corrupt")
            except OSError:
                pass
            self.data = default_state()
        return self

    def save(self) -> None:
        os.makedirs(self.directory, exist_ok=True)
        self.prune()
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, ensure_ascii=False, indent=1, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path)

    def now(self) -> int:
        return int(self._clock())

    # ------------------------------------------------------------------
    # Telegram
    # ------------------------------------------------------------------
    @property
    def offset(self) -> int:
        return int(self.data["telegram"].get("offset", 0))

    def set_offset(self, offset: int) -> None:
        if offset > self.offset:
            self.data["telegram"]["offset"] = int(offset)

    @property
    def menu(self) -> str:
        return str(self.data["telegram"].get("menu", "utama"))

    def set_menu(self, menu: str) -> None:
        self.data["telegram"]["menu"] = menu

    # ------------------------------------------------------------------
    # Pengaturan
    # ------------------------------------------------------------------
    @property
    def settings(self) -> Dict[str, Any]:
        return self.data["settings"]

    def toggle_strategy(self, strategy_id: str) -> bool:
        strategies = self.settings["strategies"]
        if strategy_id not in strategies:
            raise KeyError(strategy_id)
        strategies[strategy_id] = not bool(strategies[strategy_id])
        return bool(strategies[strategy_id])

    def set_rr(self, rr: float) -> None:
        self.settings["rr"] = rr

    def set_sl_buffer(self, pct: float) -> None:
        self.settings["sl_buffer_pct"] = pct

    def set_min_turnover(self, usdt: float) -> None:
        self.settings["min_turnover_usdt"] = usdt

    # ------------------------------------------------------------------
    # Scanner
    # ------------------------------------------------------------------
    @property
    def scanner(self) -> Dict[str, Any]:
        return self.data["scanner"]

    def set_scanner_active(self, active: bool) -> None:
        sc = self.scanner
        sc["active"] = bool(active)
        sc["started_ts" if active else "stopped_ts"] = self.now()

    # ------------------------------------------------------------------
    # Registry setup
    # ------------------------------------------------------------------
    def alive_setups(self) -> List[Dict[str, Any]]:
        return [
            s for s in self.data["setups"].values() if s["status"] not in TERMINAL_STATUSES
        ]

    def terminal_setup_ids(self) -> set:
        return {
            sid
            for sid, s in self.data["setups"].items()
            if s["status"] in TERMINAL_STATUSES
        }

    def register_setup(self, rec: SetupRecord) -> None:
        """Catat/perbarui setup. Setup yang pertama kali terlihat sudah
        invalid/kedaluwarsa TIDAK dicatat (bukan setup valid yang pernah dipantau)."""
        now = self.now()
        registry = self.data["setups"]
        stats = self.data["stats"]
        cur = registry.get(rec.setup_id)
        if cur is None:
            if rec.status in (ST_INVALID, ST_KEDALUWARSA):
                return
            entry = rec.to_dict()
            entry["first_seen"] = now
            entry["updated"] = now
            registry[rec.setup_id] = entry
            stats["setup_valid"] += 1
            return
        if cur["status"] in TERMINAL_STATUSES:
            return
        previous = cur["status"]
        cur["status"] = rec.status
        cur["touch_ts"] = rec.touch_ts
        cur["ltf_state"] = rec.ltf_state
        cur["note"] = rec.note
        cur["updated"] = now
        if rec.status in (ST_INVALID, ST_KEDALUWARSA) and previous not in TERMINAL_STATUSES:
            stats["setup_invalid"] += 1

    def is_duplicate(self, signal: Signal) -> bool:
        if signal.key in self.data["signals_sent"]:
            return True
        entry = self.data["setups"].get(signal.setup_id)
        return bool(entry and entry["status"] == ST_SINYAL)

    def mark_signal_sent(self, signal: Signal) -> None:
        now = self.now()
        self.data["signals_sent"][signal.key] = now
        entry = self.data["setups"].get(signal.setup_id)
        if entry is not None:
            entry["status"] = ST_SINYAL
            entry["ltf_state"] = "signal terkirim"
            entry["updated"] = now
        stats = self.data["stats"]
        stats["long" if signal.direction == BULL else "short"] += 1
        stats["sent"] += 1
        recent = self.data["recent_signals"]
        recent.append(signal.to_dict())
        if len(recent) > MAX_RECENT_SIGNALS:
            del recent[: len(recent) - MAX_RECENT_SIGNALS]

    def expire_stale_setups(self) -> int:
        now = self.now()
        count = 0
        for entry in self.data["setups"].values():
            if entry["status"] in TERMINAL_STATUSES:
                continue
            if now - int(entry.get("updated", now)) > ALIVE_SETUP_STALE_SECONDS:
                entry["status"] = ST_KEDALUWARSA
                entry["updated"] = now
                self.data["stats"]["setup_invalid"] += 1
                count += 1
        return count

    # ------------------------------------------------------------------
    # Status pair
    # ------------------------------------------------------------------
    def set_pair_status(self, symbol: str, text: str) -> None:
        self.data["pairs"][symbol] = {"s": text, "t": self.now()}

    # ------------------------------------------------------------------
    def prune(self) -> None:
        now = self.now()
        # Kunci signal lama
        keep_after = now - SIGNAL_KEY_RETENTION_DAYS * 86400
        sent = self.data["signals_sent"]
        for key in [k for k, ts in sent.items() if ts < keep_after]:
            del sent[key]
        # Registry: buang setup terminal lama, lalu batasi ukuran
        registry = self.data["setups"]
        drop_before = now - TERMINAL_SETUP_RETENTION_DAYS * 86400
        for sid in [
            sid
            for sid, s in registry.items()
            if s["status"] in TERMINAL_STATUSES and int(s.get("updated", now)) < drop_before
        ]:
            del registry[sid]
        if len(registry) > MAX_REGISTRY_SIZE:
            ordered = sorted(registry.items(), key=lambda kv: int(kv[1].get("updated", 0)))
            for sid, s in ordered[: len(registry) - MAX_REGISTRY_SIZE]:
                if s["status"] in TERMINAL_STATUSES:
                    del registry[sid]
        # Status pair untuk simbol yang sudah lama tidak diperbarui
        pairs = self.data["pairs"]
        for sym in [s for s, v in pairs.items() if now - int(v.get("t", now)) > 3 * 86400]:
            del pairs[sym]
