import logging
from telegram import Update
from telegram.ext import ContextTypes

from bot import db
from bot import messages
from bot import keyboards

logger = logging.getLogger(__name__)

DEPOSIT_ADDRESSES = {
    "usdt_trc20": ("USDT (TRC20)", "TJRyWw8vE2BkE2XvM8bQdemoAddr1234567"),
    "usdt_bep20": ("USDT (BEP20)", "0xDEMO0000000000000000000000000000deadbeef"),
    "usdc_bep20": ("USDC (BEP20)", "0xDEMO0000000000000000000000000000beadfeed"),
    "btc":        ("BTC",          "bc1qdemoxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"),
}


async def show_deposit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    bal = await db.get_balance(update.effective_user.id)
    await q.edit_message_text(
        messages.deposit_home(bal),
        parse_mode="HTML",
        reply_markup=keyboards.deposit_methods_kb(),
    )


async def show_method(update: Update, context: ContextTypes.DEFAULT_TYPE, method: str):
    q = update.callback_query
    info = DEPOSIT_ADDRESSES.get(method)
    if not info:
        await q.answer("Unknown method", show_alert=True)
        return
    name, addr = info
    await q.edit_message_text(
        messages.deposit_method(name, addr),
        parse_mode="HTML",
        reply_markup=keyboards.deposit_confirm_kb(method),
    )


async def paid_claim(update: Update, context: ContextTypes.DEFAULT_TYPE, method: str):
    q = update.callback_query
    await q.answer(
        "We'll verify your transaction and credit your balance within a few minutes.",
        show_alert=True,
    )
