"""Admin-facing slash commands (custom emoji capture, cancel)."""

from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes


async def getemoji_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["emoji_capture"] = True
    context.user_data.pop("coupon_flow", None)
    await update.effective_message.reply_text(
        "🎬 <b>Auto-save mode ON</b>\n\n"
        "Just send animated emojis from your Premium keyboard — I'll "
        "<b>save them automatically</b> with smart keywords. No copy-paste needed.\n\n"
        "💡 Tip: spam as many animated emojis as you want in one or many "
        "messages. Send /cancel when done.",
        parse_mode="HTML",
    )


async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    changed = False
    for key in ("emoji_capture", "coupon_flow"):
        if key in context.user_data:
            context.user_data.pop(key, None)
            changed = True
    msg = "❌ Capture cancelled." if changed else "Nothing to cancel."
    await update.effective_message.reply_text(msg)


async def myid_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    await update.effective_message.reply_text(
        f"🆔 Your Telegram ID: <code>{user.id}</code>",
        parse_mode="HTML",
    )


