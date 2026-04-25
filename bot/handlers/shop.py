import os
import logging
from telegram import Update
from telegram.ext import ContextTypes

from bot import db
from bot import messages
from bot import keyboards
from bot.services import verifier

logger = logging.getLogger(__name__)


PAYMENT_ADDRESSES = {
    "binance":    ("PAY_BINANCE_ID",  "heavenstore_binance_id"),
    "usdt_bep20": ("PAY_USDT_BEP20",  "0xDEMO_BEP20_USDT_REPLACE_ME"),
    "usdc_bep20": ("PAY_USDC_BEP20",  "0xDEMO_BEP20_USDC_REPLACE_ME"),
    "upi":        ("PAY_UPI_ID",      "heavenstore@upi"),
}


def _resolve_address(method: str) -> str:
    env_key, default = PAYMENT_ADDRESSES.get(method, ("", ""))
    return os.getenv(env_key, default) if env_key else default


def _coupon_key(pid: int, qty: int) -> str:
    return f"coupon:{pid}:{qty}"


def _get_coupon(context, pid: int, qty: int) -> dict | None:
    return context.user_data.get(_coupon_key(pid, qty))


def _set_coupon(context, pid: int, qty: int, coupon: dict | None):
    key = _coupon_key(pid, qty)
    if coupon:
        context.user_data[key] = coupon
    else:
        context.user_data.pop(key, None)


async def show_shop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    cats = await db.list_categories()
    await q.edit_message_text(
        messages.shop_home(),
        parse_mode="HTML",
        reply_markup=keyboards.categories_kb(cats),
    )


async def show_category(update: Update, context: ContextTypes.DEFAULT_TYPE, category_id: int):
    q = update.callback_query
    cats = {c["_id"]: c for c in await db.list_categories()}
    cat = cats.get(category_id)
    if not cat:
        await q.answer("Category not found", show_alert=True)
        return
    products = await db.list_products_by_category(category_id)
    await q.edit_message_text(
        messages.category_view(cat, len(products)),
        parse_mode="HTML",
        reply_markup=keyboards.products_kb(products, category_id),
    )


async def show_product(update: Update, context: ContextTypes.DEFAULT_TYPE, product_id: int):
    q = update.callback_query
    p = await db.get_product(product_id)
    if not p:
        await q.answer("Product unavailable", show_alert=True)
        return
    bal = await db.get_balance(update.effective_user.id)
    stock = int(p.get("stock", 0) or 0)
    await q.edit_message_text(
        messages.product_detail(p, bal),
        parse_mode="HTML",
        reply_markup=keyboards.product_detail_kb(product_id, stock),
    )


async def show_quantity(update: Update, context: ContextTypes.DEFAULT_TYPE, product_id: int):
    q = update.callback_query
    p = await db.get_product(product_id)
    if not p:
        await q.answer("Product unavailable", show_alert=True)
        return
    stock = int(p.get("stock", 0) or 0)
    if stock <= 0:
        await q.edit_message_text(
            messages.out_of_stock(p["name"]),
            parse_mode="HTML",
            reply_markup=keyboards.back_home(),
        )
        return
    bal = await db.get_balance(update.effective_user.id)
    await q.edit_message_text(
        messages.quantity_prompt(p, bal),
        parse_mode="HTML",
        reply_markup=keyboards.quantity_kb(p, stock),
    )


async def choose_payment(update: Update, context: ContextTypes.DEFAULT_TYPE, product_id: int, qty: int):
    q = update.callback_query
    user = update.effective_user
    p = await db.get_product(product_id)
    if not p:
        await q.edit_message_text(
            messages.out_of_stock("This product"),
            parse_mode="HTML",
            reply_markup=keyboards.back_home(),
        )
        return
    stock = int(p.get("stock", 0) or 0)
    if qty <= 0 or qty > stock:
        await q.edit_message_text(
            messages.out_of_stock(p["name"]),
            parse_mode="HTML",
            reply_markup=keyboards.back_home(),
        )
        return

    subtotal = db.calc_total(p, qty)
    coupon = _get_coupon(context, product_id, qty) if qty == 1 else None
    coupon_err: str | None = None
    if qty != 1:
        _set_coupon(context, product_id, qty, None)
    if coupon:
        ok, reason, _ = await db.validate_coupon(coupon["code"], product_id, user.id, qty)
        if not ok:
            coupon_err = messages.coupon_error(reason)
            _set_coupon(context, product_id, qty, None)
            coupon = None

    final_total = db.apply_discount(subtotal, coupon["discount_percent"]) if coupon else subtotal
    is_free = final_total <= 0

    await q.edit_message_text(
        messages.payment_select(p, qty, subtotal, coupon=coupon, coupon_error=coupon_err),
        parse_mode="HTML",
        reply_markup=keyboards.payment_methods_kb(
            product_id, qty,
            coupon_code=coupon["code"] if coupon else None,
            free=is_free,
        ),
    )


async def prompt_coupon(update: Update, context: ContextTypes.DEFAULT_TYPE, product_id: int, qty: int):
    q = update.callback_query
    p = await db.get_product(product_id)
    if not p:
        await q.answer("Product unavailable", show_alert=True)
        return
    if int(qty) != 1:
        await q.answer(messages.coupon_error("single_only"), show_alert=True)
        return
    context.user_data["coupon_flow"] = {
        "pid": product_id,
        "qty": qty,
        "chat_id": q.message.chat_id,
        "message_id": q.message.message_id,
    }
    await q.edit_message_text(
        messages.coupon_prompt(p, qty),
        parse_mode="HTML",
        reply_markup=keyboards.coupon_cancel_kb(product_id, qty),
    )


async def clear_coupon(update: Update, context: ContextTypes.DEFAULT_TYPE, product_id: int, qty: int):
    _set_coupon(context, product_id, qty, None)
    await choose_payment(update, context, product_id, qty)


async def show_payment_method(update: Update, context: ContextTypes.DEFAULT_TYPE, method: str, product_id: int, qty: int):
    q = update.callback_query
    user = update.effective_user
    p = await db.get_product(product_id)
    if not p:
        await q.edit_message_text(
            messages.out_of_stock("This product"),
            parse_mode="HTML",
            reply_markup=keyboards.back_home(),
        )
        return
    if method != "free" and method not in PAYMENT_ADDRESSES:
        await q.answer("Unknown payment method", show_alert=True)
        return
    stock = int(p.get("stock", 0) or 0)
    if qty <= 0 or qty > stock:
        await q.edit_message_text(
            messages.out_of_stock(p["name"]),
            parse_mode="HTML",
            reply_markup=keyboards.back_home(),
        )
        return

    coupon = _get_coupon(context, product_id, qty) if qty == 1 else None
    if coupon:
        ok, reason, fresh = await db.validate_coupon(coupon["code"], product_id, user.id, qty)
        if not ok:
            _set_coupon(context, product_id, qty, None)
            await q.answer(messages.coupon_error(reason), show_alert=True)
            await choose_payment(update, context, product_id, qty)
            return
        coupon = fresh

    subtotal = db.calc_total(p, qty)
    final_total = db.apply_discount(subtotal, coupon["discount_percent"]) if coupon else subtotal

    if method == "free":
        if final_total > 0.009:
            await q.answer("This order is not free — remove the coupon or pick a payment method.", show_alert=True)
            return
        order = await db.create_order(
            user.id, p, qty, payment_method="free", status="pending", coupon=coupon
        )
        _set_coupon(context, product_id, qty, None)
        await verifier.deliver_free(context.application, order["_id"])
        return

    address = _resolve_address(method)
    order = await db.create_order(
        user.id, p, qty, payment_method=method, status="pending", coupon=coupon,
    )
    _set_coupon(context, product_id, qty, None)
    await q.edit_message_text(
        messages.payment_card(order, p, method, address),
        parse_mode="HTML",
        reply_markup=keyboards.payment_card_kb(order["_id"]),
    )
    verifier.schedule(context.application, order["_id"])


async def check_order_status(update: Update, context: ContextTypes.DEFAULT_TYPE, order_id: int):
    q = update.callback_query
    user = update.effective_user
    order = await db.get_order(order_id)
    if not order or order.get("user_id") != user.id:
        await q.answer("Order not found", show_alert=True)
        return

    status = order.get("status", "pending")
    if status == "pending":
        expires_at = order.get("expires_at")
        from datetime import datetime
        if expires_at and datetime.utcnow() > expires_at:
            order = await db.update_order_status(order_id, "failed", {"fail_reason": "timeout"}) or order
            status = "failed"

    p = await db.get_product(order["product_id"])
    if status == "failed":
        await q.edit_message_text(
            messages.payment_failed(order, order.get("fail_reason") or "timeout"),
            parse_mode="HTML",
            reply_markup=keyboards.contact_owner_kb(),
        )
        return

    await q.edit_message_text(
        messages.order_status(order, p),
        parse_mode="HTML",
        reply_markup=keyboards.order_status_kb(order_id, status),
    )


async def cancel_order(update: Update, context: ContextTypes.DEFAULT_TYPE, order_id: int):
    q = update.callback_query
    user = update.effective_user
    order = await db.get_order(order_id)
    if not order or order.get("user_id") != user.id:
        await q.answer("Order not found", show_alert=True)
        return
    if order.get("status") == "pending":
        order = await db.update_order_status(order_id, "cancelled") or order
    await q.edit_message_text(
        messages.order_cancelled(order),
        parse_mode="HTML",
        reply_markup=keyboards.back_home(),
    )
