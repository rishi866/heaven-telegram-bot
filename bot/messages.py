import os

STORE_NAME = os.getenv("STORE_NAME", "Heaven Store")
CURRENCY = os.getenv("CURRENCY", "USDT")
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "@yoursupport")
REF_PCT = float(os.getenv("REFERRAL_REWARD_PCT", "5"))


def welcome(first_name: str) -> str:
    name = (first_name or "there").strip() or "there"
    return (
        f"🎉 <b>Welcome to {STORE_NAME}!</b>\n\n"
        f"Hey {name}! 👋\n\n"
        f"We offer premium digital products at the best prices. "
        f"Fast, secure, and fully automated delivery.\n\n"
        f"<blockquote>"
        f"🏪 <b>Shop</b> — Browse &amp; buy products\n"
        f"🪙 <b>Deposit</b> — Add funds to your wallet\n"
        f"👤 <b>My Profile</b> — Balance, orders &amp; settings\n"
        f"🆘 <b>Support</b> — Get help\n"
        f"⭐ <b>Refer &amp; Earn</b> — Invite friends &amp; earn rewards"
        f"</blockquote>\n\n"
        f"Choose an option below to continue ! 👇"
    )


def shop_home() -> str:
    return (
        f"🏪 <b>{STORE_NAME} — Shop</b>\n\n"
        f"Pick a category to explore our catalog.\n"
        f"All products are delivered instantly after purchase."
    )


def category_view(category: dict, count: int) -> str:
    emoji = category.get("emoji", "🗂")
    return (
        f"{emoji} <b>{category['name']}</b>\n\n"
        f"{count} product(s) available. Tap any item to view details."
    )


def product_detail(p: dict, balance: float) -> str:
    desc = (p.get("description") or "").strip()
    tiers = p.get("bulk_tiers") or []
    lines = [f"💎 <b>{p['name']}</b>"]
    if desc:
        lines.append("")
        lines.append(desc)
    lines.append("")
    if tiers:
        lines.append("💰 <b>Pricing:</b>")
        lines.append(f"  • 1 × <b>{float(p['price']):.2f} {CURRENCY}</b>")
        for t in tiers:
            try:
                lo = int(t["min_qty"]); hi = int(t["max_qty"]); up = float(t["unit_price"])
            except (KeyError, TypeError, ValueError):
                continue
            rng = f"{lo}" if lo == hi else f"{lo}–{hi}"
            lines.append(f"  • {rng} × <b>{up:.2f} {CURRENCY}</b> <i>each</i>")
    else:
        lines.append(f"💰 Price: <b>{float(p['price']):.2f} {CURRENCY}</b>")
    lines.append(f"📦 Stock: <b>{p.get('stock', 0)}</b>")
    lines.append("")
    lines.append(f"👛 Your balance: <b>{balance:.2f} {CURRENCY}</b>")
    return "\n".join(lines)


def _pricing_table(p: dict) -> str:
    """Render unit-price table including bulk discount tiers (if any)."""
    tiers = p.get("bulk_tiers") or []
    base = float(p.get("price", 0))
    if not tiers:
        return f"Unit price: <b>{base:.2f} {CURRENCY}</b>"
    lines = ["<b>Pricing:</b>"]
    lines.append(f"  • 1 × <b>{base:.2f} {CURRENCY}</b>")
    for t in tiers:
        try:
            lo = int(t["min_qty"])
            hi = int(t["max_qty"])
            up = float(t["unit_price"])
        except (KeyError, TypeError, ValueError):
            continue
        rng = f"{lo}" if lo == hi else f"{lo}–{hi}"
        lines.append(f"  • {rng} × <b>{up:.2f} {CURRENCY}</b> <i>each</i>")
    return "\n".join(lines)


def quantity_prompt(p: dict, balance: float) -> str:
    return (
        f"🧮 <b>Select Quantity</b>\n\n"
        f"Product: <b>{p['name']}</b>\n"
        f"{_pricing_table(p)}\n"
        f"Max available: <b>{p.get('stock', 0)}</b>\n\n"
        f"👛 Your balance: <b>{balance:.2f} {CURRENCY}</b>\n\n"
        f"Choose a quantity below 👇 Buttons show the <b>live total</b> for each."
    )


def payment_select(
    p: dict,
    qty: int,
    subtotal: float,
    coupon: dict | None = None,
    coupon_error: str | None = None,
) -> str:
    """Render the payment selection card.

    ``subtotal`` = tiered price × qty (before any coupon).
    """
    base_price = float(p.get("price", 0))
    base_total = round(base_price * int(qty), 2)
    bulk_savings = round(base_total - subtotal, 2)

    from bot import db as _db
    final_total = subtotal
    coupon_savings = 0.0
    if coupon:
        pct = int(coupon.get("discount_percent", 0))
        final_total = _db.apply_discount(subtotal, pct)
        coupon_savings = round(subtotal - final_total, 2)

    unit = round(final_total / max(int(qty), 1), 2) if final_total > 0 else 0.0

    lines = [
        f"💳 <b>Checkout</b>\n",
        f"🛒 <b>{p['name']}</b> × <b>{qty}</b>",
    ]
    if coupon and subtotal != final_total:
        lines.append(
            f"Subtotal: <s>{subtotal:.2f} {CURRENCY}</s>  "
            f"→ <b>{final_total:.2f} {CURRENCY}</b>"
        )
    else:
        lines.append(f"Total: <b>{final_total:.2f} {CURRENCY}</b>")
    if final_total > 0:
        lines.append(f"Unit price: <b>{unit:.2f} {CURRENCY}</b>")
    if bulk_savings > 0.009:
        lines.append(f"🎉 Bulk discount: <b>−{bulk_savings:.2f} {CURRENCY}</b>")
    if coupon:
        pct = int(coupon.get("discount_percent", 0))
        lines.append(
            f"🎟 Coupon <code>{coupon['code']}</code> applied — <b>{pct}% off</b> "
            f"(−{coupon_savings:.2f} {CURRENCY})"
        )
    if coupon_error:
        lines.append(f"\n⚠️ <i>{coupon_error}</i>")

    if final_total <= 0:
        lines.append("\n🎁 <b>This order is free!</b> Tap <b>Redeem</b> to claim instantly.")
    else:
        lines.append("\nHave a coupon? Tap below. Otherwise choose a payment method 👇")
    return "\n".join(lines)


def coupon_prompt(p: dict, qty: int) -> str:
    return (
        f"🎟 <b>Apply Coupon</b>\n\n"
        f"Product: <b>{p['name']}</b> × {qty}\n\n"
        f"Send your coupon <b>code</b> as a message (e.g. <code>SAVE10</code>).\n"
        f"Codes are case-insensitive and only valid for this product.\n\n"
        f"<i>Tap Cancel below to go back.</i>"
    )


_COUPON_ERRORS = {
    "empty":         "Please send a non-empty code.",
    "invalid":       "Coupon code not found.",
    "inactive":      "This coupon is no longer active.",
    "wrong_product": "This coupon is not valid for this product.",
    "expired":       "This coupon has expired.",
    "exhausted":     "This coupon has reached its maximum uses.",
    "already_used":  "You have already used this coupon.",
    "single_only":   "Coupons only apply to single-unit orders (qty = 1).",
}


def coupon_error(reason: str) -> str:
    return _COUPON_ERRORS.get(reason, "Coupon is invalid.")


PAYMENT_METHODS = {
    "binance":    ("Binance Pay",    "🟡"),
    "usdt_bep20": ("USDT (BEP20)",   "🟢"),
    "usdc_bep20": ("USDC (BEP20)",   "🟣"),
    "upi":        ("UPI",            "🇮🇳"),
}


def _method_instructions(method_key: str, address: str, amount: float, note: str) -> str:
    if method_key == "binance":
        return (
            f"Open your <b>Binance</b> app\n"
            f"Go to <b>Pay → Send</b>\n"
            f"Send to UID: <code>{address}</code>\n"
            f"Amount: <b>{amount:.2f} {CURRENCY}</b>\n"
            f"Add this note exactly:\n\n"
            f"<code>{note}</code>"
        )
    if method_key in ("usdt_bep20", "usdc_bep20"):
        coin = "USDT" if method_key == "usdt_bep20" else "USDC"
        return (
            f"Open your wallet and switch to <b>BEP20 (BSC)</b> network\n"
            f"Send exactly <b>{amount:.2f} {coin}</b> to the address below:\n\n"
            f"<code>{address}</code>\n\n"
            f"If your wallet supports a memo/tag, add:\n\n"
            f"<code>{note}</code>\n\n"
            f"⚠️ Network fee must <b>not</b> be deducted from the amount."
        )
    if method_key == "upi":
        return (
            f"Open your UPI app (PhonePe / GPay / Paytm)\n"
            f"Send <b>{amount:.2f} {CURRENCY}</b> worth to:\n\n"
            f"<code>{address}</code>\n\n"
            f"In the <b>note / remark</b> field add exactly:\n\n"
            f"<code>{note}</code>"
        )
    return f"Send <b>{amount:.2f} {CURRENCY}</b> to <code>{address}</code>\n\nNote: <code>{note}</code>"


def payment_card(order: dict, p: dict, method_key: str, address: str) -> str:
    name, emoji = PAYMENT_METHODS.get(method_key, (method_key, "💳"))
    note = order["payment_note"]
    ref = order["order_ref"]
    qty = order["quantity"]
    amount = float(order["amount"])
    original = float(order.get("original_amount") or amount)
    pct = int(order.get("discount_percent") or 0)
    code = order.get("coupon_code")

    amount_line = f"Amount: <b>{amount:.2f} {CURRENCY}</b>"
    if code and pct and original != amount:
        amount_line = (
            f"Amount: <s>{original:.2f}</s> → <b>{amount:.2f} {CURRENCY}</b>  "
            f"<i>({pct}% off · {code})</i>"
        )
    return (
        f"{emoji} <b>Pay via {name}</b>\n\n"
        f"🛒 <b>{p['name']}</b> × {qty}\n"
        f"{amount_line}\n"
        f"Order: <code>{ref}</code>\n\n"
        f"{_method_instructions(method_key, address, amount, note)}\n\n"
        f"The note is <b>required</b> to verify your payment.\n"
        f"If {name} shows its own order or transaction ID after payment, "
        f"keep it in case support asks for it.\n\n"
        f"<i>Waiting for payment... auto-verifies within 2 min.</i>"
    )


_STATUS_LABEL = {
    "pending":   ("⏳", "Pending payment — auto-verifying"),
    "paid":      ("✅", "Paid — credentials sent in chat"),
    "delivered": ("📦", "Delivered — check your chat for the details"),
    "cancelled": ("❌", "Cancelled by user"),
    "expired":   ("⌛", "Expired — payment window closed"),
    "failed":    ("⚠️", "Payment failed — contact owner"),
}


def order_status(order: dict, p: dict | None) -> str:
    method_key = order.get("payment_method") or ""
    name, emoji = PAYMENT_METHODS.get(method_key, (method_key or "—", "💳"))
    status = order.get("status", "pending")
    s_emoji, s_text = _STATUS_LABEL.get(status, ("•", status.title()))
    product_line = f"{p['name']}" if p else order.get("product_name", "—")
    return (
        f"🧾 <b>Order Status</b>\n\n"
        f"Order: <code>{order['order_ref']}</code>\n"
        f"Product: <b>{product_line}</b> × {order['quantity']}\n"
        f"Amount: <b>{order['amount']:.2f} {CURRENCY}</b>\n"
        f"Method: {emoji} {name}\n\n"
        f"Payment note: <code>{order['payment_note']}</code>\n\n"
        f"Status: {s_emoji} <b>{s_text}</b>"
    )


def order_cancelled(order: dict) -> str:
    return (
        f"❌ <b>Order Cancelled</b>\n\n"
        f"Order <code>{order['order_ref']}</code> has been cancelled.\n"
        f"If you already sent the payment, contact support with the payment note "
        f"<code>{order['payment_note']}</code> and we'll process a refund."
    )


_FAIL_REASON = {
    "timeout":        "Payment not received within 2 minutes.",
    "manual_method":  "This payment method requires manual verification.",
    "flash_rejected": "Received token is not the official USDT/USDC contract (flash token blocked).",
    "amount_mismatch": "Amount received does not match the order total.",
}


def payment_failed(order: dict, reason: str) -> str:
    detail = _FAIL_REASON.get(reason, "We couldn't confirm your payment automatically.")
    return (
        f"⚠️ <b>Payment Failed — Contact Owner</b>\n\n"
        f"Order <code>{order['order_ref']}</code>\n"
        f"Product: <b>{order.get('product_name', '—')}</b> × {order.get('quantity', 1)}\n"
        f"Amount: <b>{order['amount']:.2f} {CURRENCY}</b>\n"
        f"Payment note: <code>{order['payment_note']}</code>\n\n"
        f"{detail}\n\n"
        f"If you already sent the payment, message the owner with your transaction ID "
        f"and the payment note above — it will be verified manually."
    )


def delivery_message(order: dict, product: dict | None, codes: list[str]) -> str:
    name = product["name"] if product else order.get("product_name", "—")
    lines = [
        f"✅ <b>Payment Confirmed — Delivery</b>\n",
        f"Order <code>{order['order_ref']}</code>",
        f"Product: <b>{name}</b> × {order['quantity']}",
        f"Amount: <b>{order['amount']:.2f} {CURRENCY}</b>",
    ]
    if order.get("tx_ref"):
        lines.append(f"Tx: <code>{order['tx_ref']}</code>")
    lines.append("")
    if codes:
        lines.append("🔑 <b>Your credentials:</b>\n")
        for i, code in enumerate(codes, 1):
            prefix = f"{i}. " if len(codes) > 1 else ""
            lines.append(f"<code>{prefix}{code}</code>")
        lines.append("")
        lines.append("<i>Save these now — they won't be shown again.</i>")
    else:
        lines.append(
            "Your credentials will be delivered by the owner within a few minutes.\n"
            f"If you don't hear back, contact {SUPPORT_USERNAME} with order "
            f"<code>{order['order_ref']}</code>."
        )
    return "\n".join(lines)


def order_success(order_id: int, p: dict, qty: int, total: float, new_balance: float) -> str:
    return (
        f"✅ <b>Purchase Successful!</b>\n\n"
        f"Order <b>#{order_id}</b>\n"
        f"Product: <b>{p['name']}</b>\n"
        f"Quantity: <b>{qty}</b>\n"
        f"Total paid: <b>{total:.2f} {CURRENCY}</b>\n\n"
        f"Your delivery will be sent here shortly.\n\n"
        f"👛 Remaining balance: <b>{new_balance:.2f} {CURRENCY}</b>"
    )


def deposit_home(balance: float) -> str:
    return (
        f"🪙 <b>Deposit Funds</b>\n\n"
        f"Current balance: <b>{balance:.2f} {CURRENCY}</b>\n\n"
        f"Pick a payment method below to top up your wallet. "
        f"Funds are credited automatically after confirmation."
    )


def deposit_method(method: str, address: str) -> str:
    return (
        f"💳 <b>Deposit via {method}</b>\n\n"
        f"Send any amount to the address below:\n\n"
        f"<code>{address}</code>\n\n"
        f"After sending, tap <b>I've Paid</b> and we'll verify the transaction.\n"
        f"Minimum: 1.00 {CURRENCY}"
    )


def profile_view(user: dict, orders: int, referrals: int) -> str:
    uname = user.get("username")
    handle = f"@{uname}" if uname else "—"
    return (
        f"👤 <b>My Profile</b>\n\n"
        f"Name: <b>{user.get('full_name', '—')}</b>\n"
        f"Username: {handle}\n"
        f"ID: <code>{user['telegram_id']}</code>\n\n"
        f"👛 Balance: <b>{user.get('balance', 0):.2f} {CURRENCY}</b>\n"
        f"📦 Orders: <b>{orders}</b>\n"
        f"🤝 Referrals: <b>{referrals}</b>"
    )


def orders_list(orders: list) -> str:
    if not orders:
        return "📦 <b>My Orders</b>\n\nYou have no orders yet."
    lines = ["📦 <b>My Orders</b>\n"]
    for o in orders:
        lines.append(
            f"• <b>#{o['_id']}</b> — {o['product_name']} — "
            f"{o['amount']:.2f} {o.get('currency', CURRENCY)} — {o['status'].upper()}"
        )
    return "\n".join(lines)


def support_home() -> str:
    return (
        f"🆘 <b>Support Center</b>\n\n"
        f"Need help? Choose a topic below or contact our admin directly.\n\n"
        f"Typical response time: under 10 minutes."
    )


FAQS = {
    "order": ("How to Order", "Browse the shop, pick a product, and tap <b>Buy Now</b>. "
                                "Payment is deducted from your wallet balance."),
    "payment": ("Payment Methods", "We accept crypto deposits (USDT, BTC, ETH, BNB). "
                                     "Funds are credited to your wallet balance after confirmation."),
    "delivery": ("Delivery", "All products are digital and delivered instantly after purchase. "
                               "You'll receive the credentials in this chat."),
    "refund": ("Refunds", "If a product doesn't work within 24 hours, contact support for a replacement or refund."),
}


def faq_answer(key: str) -> str:
    title, body = FAQS.get(key, ("", ""))
    return f"❓ <b>{title}</b>\n\n{body}"


def referral_view(ref_link: str, referrals: int) -> str:
    return (
        f"⭐ <b>Refer &amp; Earn</b>\n\n"
        f"Share your link below with friends. You earn "
        f"<b>{REF_PCT:.0f}%</b> of their first purchase as bonus balance.\n\n"
        f"👥 Total referrals: <b>{referrals}</b>\n\n"
        f"🔗 Your referral link:\n<code>{ref_link}</code>"
    )


def error_text(msg: str = "Something went wrong. Please try /start again.") -> str:
    return f"❗ {msg}"


def insufficient_balance(required: float, balance: float) -> str:
    return (
        f"❗ <b>Insufficient Balance</b>\n\n"
        f"Required: <b>{required:.2f} {CURRENCY}</b>\n"
        f"Available: <b>{balance:.2f} {CURRENCY}</b>\n"
        f"Shortfall: <b>{max(required - balance, 0):.2f} {CURRENCY}</b>\n\n"
        f"Please deposit funds to complete this purchase."
    )


def out_of_stock(product_name: str) -> str:
    return (
        f"❗ <b>Out of Stock</b>\n\n"
        f"Sorry, <b>{product_name}</b> is no longer available.\n"
        f"Please choose another product."
    )


# --------------------------------------------------------------------------
# Auto-wrap all public string-returning functions above with emoji_fx.decorate
# so every outgoing message body gets its configured animated/custom emojis.
# --------------------------------------------------------------------------

def _install_emoji_fx():
    """Auto-pipe every public message function through the emoji_fx pipeline.

    1. ``insert_keywords`` injects a configured emoji char next to any
       keyword admin set up (e.g. "Netflix" → "Netflix 🎬").
    2. ``decorate`` then wraps every known emoji character with a
       ``<tg-emoji>`` tag so Premium clients render it animated.
    """
    from functools import wraps
    import inspect
    from bot.services import emoji_fx as _fx

    g = globals()
    for name in list(g):
        if name.startswith("_") or name.isupper():
            continue
        fn = g[name]
        if not inspect.isfunction(fn) or fn.__module__ != __name__:
            continue

        @wraps(fn)
        def _wrapper(*a, __orig=fn, **kw):
            out = __orig(*a, **kw)
            if isinstance(out, str):
                out = _fx.insert_keywords(out)
                out = _fx.decorate(out)
            return out

        g[name] = _wrapper


_install_emoji_fx()
