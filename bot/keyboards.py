from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from bot.services import emoji_fx


# Shortcut aliases for the Telegram Bot API ``style`` field (Bot API 9.6,
# python-telegram-bot 22.7). Older clients silently ignore styling.
PRIMARY = "primary"   # 🟦 blue  — navigation / info
SUCCESS = "success"   # 🟩 green — proceed / confirm
DANGER = "danger"     # 🟥 red  — destructive / failure


def _stagger(i: int) -> str:
    """Cycle Telegram button styles: green / blue / red (repeat)."""
    return (SUCCESS, PRIMARY, DANGER)[i % 3]


def _btn(
    text: str,
    *,
    callback_data: str | None = None,
    url: str | None = None,
    style: str | None = None,
    icon_custom_emoji_id: str | None = None,
) -> InlineKeyboardButton:
    """Build an InlineKeyboardButton with optional style + animated icon.

    If the caller does not supply ``icon_custom_emoji_id`` and the label
    starts with a unicode emoji that the admin has mapped on the
    ``/emojis`` page, that mapping is auto-applied: the emoji becomes
    the animated button icon (Bot API 9.6 ``icon_custom_emoji_id``) and
    is stripped from the visible text. On clients that don't render
    custom-emoji icons it falls back gracefully — Telegram shows the
    plain text without the leading emoji, and on much older clients we
    keep the original label.
    """
    icon_id = icon_custom_emoji_id
    label = text
    if icon_id is None:
        auto_id, stripped = emoji_fx.extract_button_icon(label)
        if auto_id:
            icon_id = auto_id
            label = stripped or label  # never end up with an empty label

    kwargs = {}
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    if url is not None:
        kwargs["url"] = url
    if style is not None:
        kwargs["style"] = style
    if icon_id is not None:
        kwargs["icon_custom_emoji_id"] = icon_id
    return InlineKeyboardButton(label, **kwargs)


def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("🏪 Shop", callback_data="menu:shop", style=SUCCESS)],
        [
            _btn("🪙 Deposit",    callback_data="menu:deposit", style=SUCCESS),
            _btn("👤 My Profile", callback_data="menu:profile", style=PRIMARY),
        ],
        [_btn("🆘 Support",       callback_data="menu:support",  style=DANGER)],
        [_btn("⭐ Refer & Earn",  callback_data="menu:referral", style=PRIMARY)],
    ])


def back_home() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("🏠 Main Menu", callback_data="menu:home", style=PRIMARY)],
    ])


def categories_kb(categories: list) -> InlineKeyboardMarkup:
    rows = []
    for i, c in enumerate(categories):
        em = (c.get("emoji") or "🗂").strip() or "🗂"
        rows.append([_btn(
            f"{em} {c['name']}",
            callback_data=f"shop:cat:{c['_id']}",
            style=_stagger(i),
        )])
    rows.append([_btn("🏠 Main Menu", callback_data="menu:home", style=PRIMARY)])
    return InlineKeyboardMarkup(rows)


def products_kb(products: list, category_id: int) -> InlineKeyboardMarkup:
    rows = []
    for i, p in enumerate(products):
        rows.append([_btn(
            f"💎 {p['name']} — {p['price']:.2f}",
            callback_data=f"shop:prod:{p['_id']}",
            style=_stagger(i),
        )])
    rows.append([
        _btn("⬅️ Back",      callback_data="menu:shop",  style=SUCCESS),
        _btn("🏠 Main Menu", callback_data="menu:home", style=DANGER),
    ])
    return InlineKeyboardMarkup(rows)


def product_detail_kb(product_id: int, stock: int = 1) -> InlineKeyboardMarkup:
    if stock > 0:
        buy = _btn("🛒 Buy Now", callback_data=f"shop:qty:{product_id}", style=SUCCESS)
    else:
        buy = _btn("❌ Out of Stock", callback_data=f"shop:prod:{product_id}", style=DANGER)
    return InlineKeyboardMarkup([
        [buy],
        [_btn("⬅️ Back", callback_data="menu:shop", style=SUCCESS)],
    ])


def quantity_kb(product: dict, stock: int) -> InlineKeyboardMarkup:
    from bot import db as _db

    product_id = product["_id"]
    presets = {1, 2, 3, 5, 10}
    for t in product.get("bulk_tiers") or []:
        try:
            presets.add(int(t["min_qty"]))
            presets.add(int(t["max_qty"]))
        except (KeyError, TypeError, ValueError):
            continue
    allowed = sorted(q for q in presets if q <= max(stock, 0))
    if not allowed and stock > 0:
        allowed = [stock]

    rows, row = [], []
    for idx, q in enumerate(allowed):
        total = _db.calc_total(product, q)
        label = f"×{q} · {total:.2f}"
        row.append(
            _btn(
                label,
                callback_data=f"shop:pick:{product_id}:{q}",
                style=_stagger(idx),
            )
        )
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)

    if stock > 0 and stock not in allowed:
        total = _db.calc_total(product, stock)
        n = len(allowed)
        rows.append([_btn(
            f"🔝 Max ×{stock} · {total:.2f}",
            callback_data=f"shop:pick:{product_id}:{stock}",
            style=_stagger(n),
        )])

    rows.append([
        _btn("⬅️ Back",      callback_data=f"shop:prod:{product_id}", style=SUCCESS),
        _btn("🏠 Main Menu", callback_data="menu:home",                style=DANGER),
    ])
    return InlineKeyboardMarkup(rows)


def payment_methods_kb(
    product_id: int,
    qty: int,
    coupon_code: str | None = None,
    free: bool = False,
) -> InlineKeyboardMarkup:
    rows = []
    if free:
        rows.append([_btn(
            "🎁 Redeem Free",
            callback_data=f"pay:sel:free:{product_id}:{qty}",
            style=SUCCESS,
        )])
    else:
        pay_rows = [
            ("🟡 Binance Pay",   f"pay:sel:binance:{product_id}:{qty}"),
            ("🟢 USDT (BEP20)",  f"pay:sel:usdt_bep20:{product_id}:{qty}"),
            ("🟣 USDC (BEP20)",  f"pay:sel:usdc_bep20:{product_id}:{qty}"),
            ("🇮🇳 UPI (India)",  f"pay:sel:upi:{product_id}:{qty}"),
        ]
        for i, (text, cbd) in enumerate(pay_rows):
            rows.append([_btn(text, callback_data=cbd, style=_stagger(i))])
    if int(qty) == 1:
        if coupon_code:
            rows.append([_btn(
                f"❌ Remove Coupon ({coupon_code})",
                callback_data=f"shop:coup:clear:{product_id}:{qty}",
                style=DANGER,
            )])
        else:
            rows.append([_btn(
                "🎟 Apply Coupon",
                callback_data=f"shop:coup:apply:{product_id}:{qty}",
                style=PRIMARY,
            )])
    rows.append([
        _btn("✏️ Change Qty", callback_data=f"shop:qty:{product_id}",  style=SUCCESS),
        _btn("❌ Cancel",      callback_data=f"shop:prod:{product_id}", style=DANGER),
    ])
    return InlineKeyboardMarkup(rows)


def coupon_cancel_kb(product_id: int, qty: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn(
            "⬅️ Back to Checkout",
            callback_data=f"shop:pick:{product_id}:{qty}",
            style=PRIMARY,
        )],
    ])


def payment_card_kb(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("🔄 Check Status", callback_data=f"order:status:{order_id}", style=PRIMARY)],
        [_btn("❌ Cancel Order", callback_data=f"order:cancel:{order_id}", style=DANGER)],
        [_btn("🏠 Main Menu",    callback_data="menu:home",                style=PRIMARY)],
    ])


def order_status_kb(order_id: int, status: str) -> InlineKeyboardMarkup:
    rows = []
    if status == "pending":
        rows.append([_btn("🔄 Refresh",     callback_data=f"order:status:{order_id}", style=PRIMARY)])
        rows.append([_btn("❌ Cancel Order", callback_data=f"order:cancel:{order_id}", style=DANGER)])
    rows.append([_btn("🏠 Main Menu", callback_data="menu:home", style=PRIMARY)])
    return InlineKeyboardMarkup(rows)


def deposit_methods_kb() -> InlineKeyboardMarkup:
    methods = [
        ("🪙 USDT (TRC20)", "dep:method:usdt_trc20"),
        ("🟡 USDT (BEP20)", "dep:method:usdt_bep20"),
        ("🟢 USDC (BEP20)", "dep:method:usdc_bep20"),
        ("🟠 BTC",          "dep:method:btc"),
    ]
    lines = [
        [_btn(t, callback_data=cb, style=_stagger(i))] for i, (t, cb) in enumerate(methods)
    ]
    lines.append([_btn("🏠 Main Menu", callback_data="menu:home", style=PRIMARY)])
    return InlineKeyboardMarkup(lines)


def deposit_confirm_kb(method: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("✅ I've Paid", callback_data=f"dep:paid:{method}", style=SUCCESS)],
        [_btn("⬅️ Back",      callback_data="menu:deposit",      style=PRIMARY)],
    ])


def profile_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("📦 My Orders", callback_data="profile:orders", style=PRIMARY)],
        [
            _btn("🪙 Deposit",      callback_data="menu:deposit",  style=SUCCESS),
            _btn("⭐ Refer & Earn", callback_data="menu:referral", style=PRIMARY),
        ],
        [_btn("🏠 Main Menu", callback_data="menu:home", style=PRIMARY)],
    ])


def support_kb() -> InlineKeyboardMarkup:
    items = [
        ("🛒 How to Order",    "support:faq:order"),
        ("💳 Payment Methods", "support:faq:payment"),
        ("📦 Delivery Info",   "support:faq:delivery"),
        ("↩️ Refunds",         "support:faq:refund"),
    ]
    lines = [
        [_btn(t, callback_data=cb, style=_stagger(i))] for i, (t, cb) in enumerate(items)
    ]
    lines.append([_btn("💬 Contact Admin",   callback_data="support:contact",      style=SUCCESS)])
    lines.append([_btn("🏠 Main Menu",       callback_data="menu:home",            style=PRIMARY)])
    return InlineKeyboardMarkup(lines)


def faq_back_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("⬅️ Back to FAQ", callback_data="menu:support", style=PRIMARY)],
        [_btn("🏠 Main Menu",   callback_data="menu:home",    style=PRIMARY)],
    ])


def contact_owner_kb() -> InlineKeyboardMarkup:
    import os
    handle = (os.getenv("SUPPORT_USERNAME", "") or "").lstrip("@").strip()
    rows = []
    if handle:
        rows.append([_btn("💬 Contact Owner", url=f"https://t.me/{handle}", style=SUCCESS)])
    rows.append([_btn("🏠 Main Menu", callback_data="menu:home", style=PRIMARY)])
    return InlineKeyboardMarkup(rows)


def insufficient_balance_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_btn("🪙 Deposit Now", callback_data="menu:deposit", style=SUCCESS)],
        [
            _btn("⬅️ Back to Shop", callback_data="menu:shop", style=SUCCESS),
            _btn("🏠 Main Menu",    callback_data="menu:home", style=DANGER),
        ],
    ])


def referral_kb(ref_link: str) -> InlineKeyboardMarkup:
    share_url = f"https://t.me/share/url?url={ref_link}&text=Join%20Heaven%20Store%20and%20shop%20premium%20digital%20products!"
    return InlineKeyboardMarkup([
        [_btn("📤 Share Link", url=share_url,            style=SUCCESS)],
        [_btn("🏠 Main Menu",  callback_data="menu:home", style=PRIMARY)],
    ])
