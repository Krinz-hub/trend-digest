"""Telegram bot listener for triggering the trend digest via /start or /digest."""

from __future__ import annotations

import logging
import sys
import time

import requests

from src.config import load_pipeline_config
from src.main import run_pipeline
from src.telegram_sender import send_telegram_message

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("bot")


def poll_bot() -> None:
    """Long-poll Telegram for /start or /digest commands from the configured chat."""
    cfg = load_pipeline_config(require_telegram=True)
    base_url = f"https://api.telegram.org/bot{cfg.telegram_bot_token}"
    offset: int | None = None

    logger.info("Telegram bot listening for /start and /digest (chat_id=%s)...", cfg.telegram_chat_id)

    while True:
        try:
            params: dict[str, int] = {"timeout": 30}
            if offset is not None:
                params["offset"] = offset
            resp = requests.get(f"{base_url}/getUpdates", params=params, timeout=40)
            resp.raise_for_status()
            updates = resp.json().get("result", [])
        except Exception as exc:
            logger.warning("Telegram polling error: %s", exc)
            time.sleep(5)
            continue

        for update in updates:
            offset = update["update_id"] + 1
            message = update.get("message") or {}
            chat_id = str((message.get("chat") or {}).get("id", ""))
            text = (message.get("text") or "").strip()

            if chat_id != cfg.telegram_chat_id or not text:
                continue

            cmd = text.split()[0].split("@")[0].lower()
            if cmd in {"/start", "/digest"}:
                send_telegram_message(
                    bot_token=cfg.telegram_bot_token,
                    chat_id=cfg.telegram_chat_id,
                    html_text="Fetching fresh AI/ML YouTube trends...",
                )
                try:
                    run_pipeline()
                except Exception as exc:
                    logger.exception("Pipeline run failed from Telegram command: %s", exc)
                    send_telegram_message(
                        bot_token=cfg.telegram_bot_token,
                        chat_id=cfg.telegram_chat_id,
                        html_text=f"Pipeline failed: <code>{exc}</code>",
                    )
            elif cmd == "/help":
                send_telegram_message(
                    bot_token=cfg.telegram_bot_token,
                    chat_id=cfg.telegram_chat_id,
                    html_text="Commands:\n/start or /digest — Run trend digest now\n/help — Show this message",
                )


def main() -> int:
    try:
        poll_bot()
        return 0
    except KeyboardInterrupt:
        logger.info("Bot stopped.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
