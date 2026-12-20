"""Klien Telegram Bot API minimal (requests). Token tidak pernah dicatat di log."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, List, Optional

import requests

log = logging.getLogger(__name__)

API_ROOT = "https://api.telegram.org"
MAX_MESSAGE_CHARS = 3900  # batas Telegram 4096; sisakan ruang


class TelegramError(Exception):
    """Kegagalan memanggil Telegram. Pesannya TIDAK memuat token."""


def split_message(text: str, limit: int = MAX_MESSAGE_CHARS) -> List[str]:
    if len(text) <= limit:
        return [text]
    chunks: List[str] = []
    current = ""
    for line in text.split("\n"):
        while len(line) > limit:  # baris tunggal super panjang
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


class TelegramClient:
    def __init__(
        self,
        token: str,
        session: Optional[requests.Session] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not token:
            raise TelegramError("BOT_TOKEN belum diatur")
        self._token = token
        self._session = session or requests.Session()
        self._sleep = sleep

    # ------------------------------------------------------------------
    def _call(
        self,
        method: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: float = 30,
        retries: int = 3,
    ) -> Any:
        url = f"{API_ROOT}/bot{self._token}/{method}"
        last = "tidak diketahui"
        for attempt in range(retries):
            try:
                resp = self._session.post(url, json=payload or {}, timeout=timeout)
            except (requests.Timeout, requests.ConnectionError) as exc:
                # Jangan mencetak exc: pesannya bisa memuat URL berisi token.
                last = type(exc).__name__
                self._sleep(1.5 * (attempt + 1))
                continue
            except requests.RequestException as exc:
                raise TelegramError(f"{method}: {type(exc).__name__}") from None
            try:
                body = resp.json()
            except ValueError:
                body = {}
            if resp.status_code == 429:
                retry_after = 2
                params = body.get("parameters") if isinstance(body, dict) else None
                if isinstance(params, dict):
                    retry_after = min(int(params.get("retry_after", 2)), 30)
                last = "HTTP 429"
                self._sleep(retry_after + 0.5)
                continue
            if resp.status_code >= 500:
                last = f"HTTP {resp.status_code}"
                self._sleep(1.5 * (attempt + 1))
                continue
            if resp.status_code != 200 or not isinstance(body, dict) or not body.get("ok"):
                desc = body.get("description", "") if isinstance(body, dict) else ""
                raise TelegramError(f"{method}: HTTP {resp.status_code} {desc}".strip())
            return body.get("result")
        raise TelegramError(f"{method}: gagal setelah {retries} percobaan ({last})")

    # ------------------------------------------------------------------
    def delete_webhook(self) -> None:
        """getUpdates tidak bisa dipakai bila webhook aktif."""
        self._call("deleteWebhook", {"drop_pending_updates": False})

    def get_updates(self, offset: int, timeout: int = 0) -> List[dict]:
        payload = {
            "offset": offset,
            "timeout": timeout,
            "allowed_updates": ["message"],
        }
        result = self._call("getUpdates", payload, timeout=timeout + 15)
        return result if isinstance(result, list) else []

    def send_message(
        self, chat_id: int, text: str, keyboard: Optional[dict] = None
    ) -> None:
        chunks = split_message(text)
        for i, chunk in enumerate(chunks):
            payload: Dict[str, Any] = {
                "chat_id": chat_id,
                "text": chunk,
                "disable_web_page_preview": True,
            }
            if keyboard is not None and i == len(chunks) - 1:
                payload["reply_markup"] = keyboard
            self._call("sendMessage", payload)
