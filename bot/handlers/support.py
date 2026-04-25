import os
import logging
from telegram import Update
from telegram.ext import ContextTypes

from bot import messages
from bot import keyboards

logger = logging.getLogger(__name__)

SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "@yoursupport")


async def show_support(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.edit_message_text(
        messages.support_home(),
        parse_mode="HTML",
        reply_markup=keyboards.support_kb(),
    )


async def show_faq(update: Update, context: ContextTypes.DEFAULT_TYPE, key: str):
    q = update.callback_query
    await q.edit_message_text(
        messages.faq_answer(key),
        parse_mode="HTML",
        reply_markup=keyboards.faq_back_kb(),
    )


async def contact_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    text = (
        f"💬 <b>Contact Admin</b>\n\n"
        f"Reach out to our support team directly:\n"
        f"{SUPPORT_USERNAME}\n\n"
        f"Please include your user ID: <code>{update.effective_user.id}</code>"
    )
    await q.edit_message_text(
        text, parse_mode="HTML", reply_markup=keyboards.faq_back_kb()
    )
