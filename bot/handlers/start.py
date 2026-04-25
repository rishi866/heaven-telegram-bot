import logging
from telegram import Update
from telegram.ext import ContextTypes

from bot import db
from bot import messages
from bot import keyboards

logger = logging.getLogger(__name__)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    args = context.args or []
    referred_by = None
    if args and args[0].startswith("ref"):
        raw = args[0].replace("ref", "").lstrip("=_-")
        if raw.isdigit():
            rid = int(raw)
            if rid != user.id:
                referred_by = rid

    try:
        await db.ensure_user(
            telegram_id=user.id,
            username=user.username,
            full_name=user.full_name,
            referred_by=referred_by,
        )
    except Exception as e:
        logger.error("ensure_user failed: %s", e, exc_info=True)

    text = messages.welcome(user.first_name or "")
    await update.effective_chat.send_message(
        text,
        parse_mode="HTML",
        reply_markup=keyboards.main_menu(),
        disable_web_page_preview=True,
    )


async def show_home(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Edit current message back to the welcome home screen."""
    user = update.effective_user
    text = messages.welcome(user.first_name or "")
    q = update.callback_query
    try:
        await q.edit_message_text(
            text, parse_mode="HTML", reply_markup=keyboards.main_menu(),
            disable_web_page_preview=True,
        )
    except Exception:
        await update.effective_chat.send_message(
            text, parse_mode="HTML", reply_markup=keyboards.main_menu(),
            disable_web_page_preview=True,
        )
