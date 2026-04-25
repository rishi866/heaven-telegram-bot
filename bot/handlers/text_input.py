"""Free-text input handlers (coupon code capture, etc.)."""

from __future__ import annotations

import logging
from telegram import Update
from telegram.ext import ContextTypes

from bot import db, messages, keyboards

logger = logging.getLogger(__name__)


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Route free-text messages to the relevant interactive flow."""
    if context.user_data.get("emoji_capture"):
        await _handle_emoji_capture(update, context)
        return
    flow = context.user_data.get("coupon_flow")
    if flow:
        await _handle_coupon_input(update, context, flow)
        return


async def _handle_emoji_capture(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    text = msg.text or msg.caption or ""
    entities = list(msg.entities or []) + list(msg.caption_entities or [])
    found: list[tuple[str, str]] = []  # (fallback, custom_id)
    for e in entities:
        if getattr(e, "type", None) == "custom_emoji":
            ch = text[e.offset:e.offset + e.length]
            found.append((ch, str(e.custom_emoji_id)))

    if not found:
        await msg.reply_text(
            "⚠️ No custom emojis detected.\n"
            "Open your Premium emoji keyboard and send <b>animated</b> emojis "
            "(the kind that moves). Plain unicode emojis won't work here.",
            parse_mode="HTML",
        )
        return

    from bot.services import emoji_fx
    saved = await emoji_fx.bulk_save(found, label="getemoji", auto_keywords=True)

    summary_lines = [
        f"✅ <b>Saved {saved} animated emoji{'s' if saved != 1 else ''}!</b>\n",
    ]
    seen: set[str] = set()
    for ch, eid in found:
        if ch in seen:
            continue
        seen.add(ch)
        kw = emoji_fx.KEYWORD_HINTS.get(ch)
        if kw:
            summary_lines.append(f"• {ch}  →  keyword <code>{kw}</code>")
        else:
            summary_lines.append(f"• {ch}  →  <i>no auto-keyword</i>")

    summary_lines.append(
        "\n<i>Aur emojis bhejna chahte ho? Bhej do — capture mode ON hai. "
        "Stop karne ke liye /cancel.</i>"
    )
    await msg.reply_text("\n".join(summary_lines), parse_mode="HTML")
    # keep capture mode ON so admin can keep dumping more emojis


async def _handle_coupon_input(update: Update, context: ContextTypes.DEFAULT_TYPE, flow: dict):
    user = update.effective_user
    text = (update.message.text or "").strip()
    pid = int(flow["pid"])
    qty = int(flow["qty"])
    chat_id = int(flow["chat_id"])
    message_id = int(flow["message_id"])

    context.user_data.pop("coupon_flow", None)

    p = await db.get_product(pid)
    if not p:
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=messages.out_of_stock("This product"),
                parse_mode="HTML",
                reply_markup=keyboards.back_home(),
            )
        except Exception:
            pass
        return

    ok, reason, coupon = await db.validate_coupon(text, pid, user.id, qty)
    coupon_err = None
    applied = None
    if ok and coupon:
        context.user_data[f"coupon:{pid}:{qty}"] = {
            "_id": coupon["_id"],
            "code": coupon["code"],
            "discount_percent": int(coupon["discount_percent"]),
        }
        applied = context.user_data[f"coupon:{pid}:{qty}"]
    else:
        coupon_err = messages.coupon_error(reason)

    subtotal = db.calc_total(p, qty)
    final_total = (
        db.apply_discount(subtotal, applied["discount_percent"]) if applied else subtotal
    )
    is_free = final_total <= 0

    try:
        await context.bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=messages.payment_select(p, qty, subtotal, coupon=applied, coupon_error=coupon_err),
            parse_mode="HTML",
            reply_markup=keyboards.payment_methods_kb(
                pid, qty,
                coupon_code=applied["code"] if applied else None,
                free=is_free,
            ),
        )
    except Exception as e:
        logger.debug("coupon re-render failed: %s", e)
