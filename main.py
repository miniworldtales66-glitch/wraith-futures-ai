"""WRAITH FUTURES AI — titik masuk (satu siklus GitHub Actions).

Satu eksekusi ``python main.py run`` melakukan:

1. Memuat state persisten (pengaturan, offset Telegram, registry setup, dll).
2. Membaca tombol/pesan Telegram yang menunggu (getUpdates + offset tersimpan)
   dan membalasnya.
3. Jika scanner AKTIF: memindai pasar MEXC dan mengirim signal yang lolos.
4. (Opsional) tetap "mendengarkan" tombol selama ``--listen-seconds`` detik.
5. Menyimpan state. Workflow lalu meng-commit state ke branch ``bot-state``.

Bot ini hanya menganalisis dan mengirim pesan. TIDAK ada kode eksekusi order.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from typing import Callable, List, Optional, Sequence

import config
from scanner.market_data import MexcClient
from scanner.models import Signal
from scanner.runner import Scanner
from storage.state_manager import StateManager
from telegram_bot import messages
from telegram_bot.client import TelegramClient, TelegramError
from telegram_bot.handlers import (
    BotContext,
    keyboard_for_reply,
    process_update,
)

log = logging.getLogger("wraith")


class RedactFilter(logging.Filter):
    """Pastikan token tidak pernah muncul di log."""

    def __init__(self, secrets: Sequence[str]) -> None:
        super().__init__()
        self._secrets = [s for s in secrets if s]

    def filter(self, record: logging.LogRecord) -> bool:
        if self._secrets:
            text = record.getMessage()
            for s in self._secrets:
                if s in text:
                    record.msg = text.replace(s, "***")
                    record.args = ()
                    text = record.msg
        return True


def setup_logging(secrets: Sequence[str]) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactFilter(secrets))
    logging.getLogger("urllib3").setLevel(logging.WARNING)


# ----------------------------------------------------------------------
# Pengiriman pesan
# ----------------------------------------------------------------------
class Outbox:
    """Pembungkus pengiriman: Telegram sungguhan atau mode dry-run (cetak saja)."""

    def __init__(self, client: Optional[TelegramClient], dry_run: bool) -> None:
        self.client = client
        self.dry_run = dry_run

    def send(self, chat_id: int, text: str, keyboard: Optional[dict] = None) -> None:
        if self.dry_run or self.client is None:
            print(f"--- [DRY-RUN] ke {chat_id} ---\n{text}\n")
            return
        self.client.send_message(chat_id, text, keyboard)


def build_notifier(
    outbox: Outbox, chat_ids: Sequence[int]
) -> Callable[[Signal], bool]:
    """Signal dikirim tanpa reply_markup: keyboard menu di chat tetap utuh."""

    def notify(signal: Signal) -> bool:
        if not chat_ids:
            return False
        text = messages.format_signal(signal)
        delivered = False
        for chat_id in chat_ids:
            try:
                outbox.send(chat_id, text)
                delivered = True
            except TelegramError as exc:
                log.error("Gagal kirim signal ke %s: %s", chat_id, exc)
        return delivered

    return notify


def deliver_replies(
    outbox: Outbox, ctx: BotContext, replies: List[tuple]
) -> None:
    for chat_id, reply in replies:
        try:
            outbox.send(chat_id, reply.text, keyboard_for_reply(reply, ctx))
        except TelegramError as exc:
            log.error("Gagal membalas %s: %s", chat_id, exc)


def process_pending_updates(
    client: Optional[TelegramClient],
    outbox: Outbox,
    ctx: BotContext,
    timeout: int,
) -> int:
    """Ambil dan proses update. Offset disimpan SEBELUM balasan dikirim agar
    aksi yang mengubah state (mis. toggle) tidak terproses dua kali."""
    if client is None:
        return 0
    state = ctx.state
    updates = client.get_updates(state.offset, timeout)
    handled = 0
    for update in updates:
        update_id = update.get("update_id")
        if not isinstance(update_id, int):
            continue
        try:
            replies = process_update(update, ctx)
        except Exception:  # noqa: BLE001 - satu pesan buruk tidak boleh menghentikan bot
            log.exception("Gagal memproses update %s", update_id)
            replies = []
        state.set_offset(update_id + 1)
        state.save()
        deliver_replies(outbox, ctx, replies)
        handled += 1
    return handled


# ----------------------------------------------------------------------
# Siklus utama
# ----------------------------------------------------------------------
def maybe_scan(
    state: StateManager,
    ctx: BotContext,
    notifier: Callable[[Signal], bool],
    budget: float,
    force: bool,
) -> bool:
    if not state.scanner.get("active"):
        return False
    last = state.scanner.get("last_scan_ts") or 0
    if not force and state.now() - last < config.MIN_SCAN_INTERVAL_SECONDS:
        return False
    log.info("Memulai pemindaian (budget %.0f detik)...", budget)
    summary = Scanner(state, MexcClient(), notifier, budget_seconds=budget).run()
    log.info(
        "Pemindaian selesai: layak=%s dipindai=%s error=%s signal=%s%s",
        summary.eligible,
        summary.scanned,
        summary.errors,
        summary.signals_sent,
        " (dibatasi waktu)" if summary.budget_hit else "",
    )
    if summary.note:
        log.warning(summary.note)
    state.save()
    return True


def run_cycle(
    state_dir: str,
    listen_seconds: int,
    scan_budget: float,
    no_scan: bool,
    dry_run: bool,
) -> int:
    token = config.get_bot_token()
    chat_ids = config.get_allowed_chat_ids()
    admin_ids = config.get_admin_ids()

    if not dry_run:
        if not token:
            print("❌ BOT_TOKEN belum diatur (GitHub Secrets → BOT_TOKEN).", file=sys.stderr)
            return 2
        if not chat_ids:
            print("❌ TELEGRAM_CHAT_ID belum diatur (GitHub Secrets).", file=sys.stderr)
            return 2

    state = StateManager(state_dir).load()
    ctx = BotContext(state, allowed_chat_ids=chat_ids, admin_ids=admin_ids)
    client = None if dry_run else TelegramClient(token)
    outbox = Outbox(client, dry_run)
    notifier = build_notifier(outbox, chat_ids)

    if client is not None:
        try:
            client.delete_webhook()  # getUpdates tidak jalan jika webhook aktif
            process_pending_updates(client, outbox, ctx, timeout=0)
        except TelegramError as exc:
            log.error("Telegram bermasalah: %s", exc)

    if not no_scan:
        force = ctx.force_scan
        ctx.force_scan = False
        maybe_scan(state, ctx, notifier, scan_budget, force)
    state.save()

    deadline = time.monotonic() + max(0, listen_seconds)
    while client is not None and (deadline - time.monotonic()) > 3:
        remaining = int(deadline - time.monotonic())
        try:
            process_pending_updates(
                client, outbox, ctx, timeout=min(config.TELEGRAM_POLL_TIMEOUT, remaining)
            )
        except TelegramError as exc:
            log.error("Telegram bermasalah saat mendengarkan: %s", exc)
            time.sleep(5)
            continue
        if not no_scan and (ctx.force_scan or state.scanner.get("active")):
            force = ctx.force_scan
            ctx.force_scan = False
            maybe_scan(state, ctx, notifier, scan_budget, force)
        state.save()

    state.save()
    log.info("Siklus selesai.")
    return 0


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=f"{config.APP_NAME} — bot signal SMC (analisis saja)")
    sub = p.add_subparsers(dest="command")
    run = sub.add_parser("run", help="jalankan satu siklus (default)")
    for target in (p, run):
        target.add_argument("--listen-seconds", type=int, default=None)
        target.add_argument("--scan-budget", type=float, default=None)
        target.add_argument("--state-dir", default=None)
        target.add_argument("--no-scan", action="store_true", help="hanya proses tombol Telegram")
        target.add_argument(
            "--dry-run", action="store_true", help="cetak pesan ke layar, tidak memakai Telegram"
        )
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    token = config.get_bot_token()
    setup_logging([token])
    listen = (
        args.listen_seconds
        if args.listen_seconds is not None
        else config.env_int("WRAITH_LISTEN_SECONDS", config.LISTEN_SECONDS_DEFAULT)
    )
    budget = (
        args.scan_budget
        if args.scan_budget is not None
        else float(config.env_int("WRAITH_SCAN_BUDGET_SECONDS", config.SCAN_BUDGET_SECONDS))
    )
    dry = bool(args.dry_run or config.env_str("WRAITH_DRY_RUN") in ("1", "true", "yes"))
    state_dir = args.state_dir or config.get_state_dir()
    return run_cycle(state_dir, listen, budget, args.no_scan, dry)


if __name__ == "__main__":
    sys.exit(main())
