import logging
from telegram import Update
from telegram.ext import ContextTypes

from bot import db
from bot import messages
from bot import keyboards

logger = logging.getLogger(__name__)


async def show_referral(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    user = update.effective_user
    me = await context.bot.get_me()
    ref_link = f"https://t.me/{me.username}?start=ref{user.id}"
    refs = await db.count_referrals(user.id)
    await q.edit_message_text(
        messages.referral_view(ref_link, refs),
        parse_mode="HTML",
        reply_markup=keyboards.referral_kb(ref_link),
    )
