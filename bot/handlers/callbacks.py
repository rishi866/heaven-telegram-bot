import logging
from telegram import Update
from telegram.ext import ContextTypes

from bot.handlers import start as h_start
from bot.handlers import shop as h_shop
from bot.handlers import deposit as h_deposit
from bot.handlers import profile as h_profile
from bot.handlers import support as h_support
from bot.handlers import referral as h_referral
from bot import messages

logger = logging.getLogger(__name__)


async def router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    data = q.data or ""
    try:
        await q.answer()
    except Exception:
        pass

    try:
        if data == "menu:home":
            await h_start.show_home(update, context)
        elif data == "menu:shop":
            await h_shop.show_shop(update, context)
        elif data == "menu:deposit":
            await h_deposit.show_deposit(update, context)
        elif data == "menu:profile":
            await h_profile.show_profile(update, context)
        elif data == "menu:support":
            await h_support.show_support(update, context)
        elif data == "menu:referral":
            await h_referral.show_referral(update, context)

        elif data.startswith("shop:cat:"):
            cid = int(data.split(":")[2])
            await h_shop.show_category(update, context, cid)
        elif data.startswith("shop:prod:"):
            pid = int(data.split(":")[2])
            await h_shop.show_product(update, context, pid)
        elif data.startswith("shop:qty:"):
            pid = int(data.split(":")[2])
            await h_shop.show_quantity(update, context, pid)
        elif data.startswith("shop:pick:"):
            _, _, pid, qty = data.split(":")
            await h_shop.choose_payment(update, context, int(pid), int(qty))
        elif data.startswith("shop:coup:apply:"):
            _, _, _, pid, qty = data.split(":")
            await h_shop.prompt_coupon(update, context, int(pid), int(qty))
        elif data.startswith("shop:coup:clear:"):
            _, _, _, pid, qty = data.split(":")
            await h_shop.clear_coupon(update, context, int(pid), int(qty))

        elif data.startswith("pay:sel:"):
            _, _, method, pid, qty = data.split(":")
            await h_shop.show_payment_method(update, context, method, int(pid), int(qty))

        elif data.startswith("order:status:"):
            oid = int(data.split(":")[2])
            await h_shop.check_order_status(update, context, oid)
        elif data.startswith("order:cancel:"):
            oid = int(data.split(":")[2])
            await h_shop.cancel_order(update, context, oid)

        elif data.startswith("dep:method:"):
            method = data.split(":", 2)[2]
            await h_deposit.show_method(update, context, method)
        elif data.startswith("dep:paid:"):
            method = data.split(":", 2)[2]
            await h_deposit.paid_claim(update, context, method)

        elif data == "profile:orders":
            await h_profile.show_orders(update, context)

        elif data.startswith("support:faq:"):
            key = data.split(":")[2]
            await h_support.show_faq(update, context, key)
        elif data == "support:contact":
            await h_support.contact_admin(update, context)

        else:
            await q.answer("Unknown action", show_alert=False)

    except Exception as e:
        logger.error("callback error on %s: %s", data, e, exc_info=True)
        try:
            await update.effective_chat.send_message(
                messages.error_text(),
                parse_mode="HTML",
            )
        except Exception:
            pass
