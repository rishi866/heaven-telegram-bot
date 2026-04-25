import logging
from telegram import Update
from telegram.ext import ContextTypes

from bot import db
from bot import messages
from bot import keyboards

logger = logging.getLogger(__name__)


async def show_profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    user = await db.get_user(update.effective_user.id)
    if not user:
        await db.ensure_user(update.effective_user.id, update.effective_user.username, update.effective_user.full_name)
        user = await db.get_user(update.effective_user.id)
    orders = await db.count_orders(user["telegram_id"])
    refs = await db.count_referrals(user["telegram_id"])
    await q.edit_message_text(
        messages.profile_view(user, orders, refs),
        parse_mode="HTML",
        reply_markup=keyboards.profile_kb(),
    )


async def show_orders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    orders = await db.recent_orders(update.effective_user.id, 10)
    await q.edit_message_text(
        messages.orders_list(orders),
        parse_mode="HTML",
        reply_markup=keyboards.profile_kb(),
    )
