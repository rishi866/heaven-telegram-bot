"""Fan-out notifications to all bot users."""

from __future__ import annotations

import os
import asyncio
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from bot import db

logger = logging.getLogger(__name__)

PER_MESSAGE_DELAY = 0.05  # 20 msg / sec — well under Telegram's 30/s bot limit


async def broadcast_stock_added(ptb_app, product: dict, count: int) -> None:
    if ptb_app is None or count <= 0:
        return

    uids = await db.all_user_ids()
    if not uids:
        return

    currency = os.getenv("CURRENCY", "USDT")
    price = float(product.get("price", 0))
    text = (
        f"🛒 <b>Fresh stock!</b>\n\n"
        f"<b>{product['name']}</b> — {count} new unit{'s' if count != 1 else ''} added\n"
        f"From <b>{price:.2f} {currency}</b> per unit\n\n"
        f"Tap below to grab it 👇"
    )
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🏪 Visit Shop", callback_data="menu:shop", style="success"),
    ]])

    sent = failed = 0
    for uid in uids:
        try:
            await ptb_app.bot.send_message(
                chat_id=uid,
                text=text,
                parse_mode="HTML",
                reply_markup=kb,
            )
            sent += 1
        except Exception as e:
            failed += 1
            logger.debug("stock broadcast skip %s: %s", uid, e.__class__.__name__)
        await asyncio.sleep(PER_MESSAGE_DELAY)

    logger.info(
        "Stock broadcast for product %s (+%d): %d sent, %d failed",
        product.get("_id"), count, sent, failed,
    )
