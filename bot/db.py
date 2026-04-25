import os
import logging
import secrets
import string
import certifi
from datetime import datetime, timedelta
from motor.motor_asyncio import AsyncIOMotorClient

ORDER_EXPIRY_MINUTES = 2

logger = logging.getLogger(__name__)

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "heaven_bot")

_client: AsyncIOMotorClient | None = None
_db = None


def _tls_kwargs(uri: str) -> dict:
    if uri.startswith("mongodb+srv://") or "tls=true" in uri.lower() or "ssl=true" in uri.lower():
        return {"tls": True, "tlsCAFile": certifi.where()}
    return {}


def get_db():
    global _client, _db
    if _db is None:
        _client = AsyncIOMotorClient(MONGO_URI, **_tls_kwargs(MONGO_URI))
        _db = _client[MONGO_DB]
    return _db


async def init_db():
    db = get_db()
    await db.users.create_index("telegram_id", unique=True)
    await db.orders.create_index("user_id")
    await db.orders.create_index("status")
    await db.products.create_index([("category_id", 1), ("is_active", 1)])
    await db.categories.create_index("is_active")
    await db.deposits.create_index("user_id")
    await db.inventory.create_index([("product_id", 1), ("delivered_to", 1)])
    await db.used_txhashes.create_index("tx_hash", unique=True)
    await db.coupons.create_index("code", unique=True)
    await db.coupons.create_index([("product_id", 1), ("is_active", 1)])
    await db.coupon_redemptions.create_index(
        [("coupon_id", 1), ("user_id", 1)], unique=True
    )
    await db.custom_emojis.create_index("fallback", unique=True)
    await db.custom_emojis.create_index("keyword", sparse=True)
    await db.stickers.create_index("file_unique_id", unique=True)
    await db.stickers.create_index("keyword", sparse=True)
    await db.stickers.create_index("is_random_pool")

    await _seed_catalog(db)
    logger.info("MongoDB initialized")


SEED_CATEGORIES = [
    {"_id": 1, "name": "OTT Subscriptions", "emoji": "📺", "is_active": 1},
    {"_id": 2, "name": "VPN & Privacy", "emoji": "🔒", "is_active": 1},
    {"_id": 3, "name": "Music & Tools", "emoji": "🎧", "is_active": 1},
    {"_id": 4, "name": "Gift Cards", "emoji": "🎁", "is_active": 1},
]

SEED_PRODUCTS = [
    {"_id": 1, "name": "Netflix Premium — 1 Month", "price": 4.99, "category_id": 1,
     "description": "4K UHD • 4 screens • instant delivery", "stock": 50, "is_active": 1},
    {"_id": 2, "name": "Disney+ Hotstar — 1 Month", "price": 2.99, "category_id": 1,
     "description": "Premium plan • mobile + TV", "stock": 30, "is_active": 1},
    {"_id": 3, "name": "Prime Video — 1 Month", "price": 1.99, "category_id": 1,
     "description": "Prime Video premium • all devices", "stock": 40, "is_active": 1},
    {"_id": 4, "name": "NordVPN — 1 Year", "price": 9.99, "category_id": 2,
     "description": "Unlimited bandwidth • 60+ countries", "stock": 25, "is_active": 1},
    {"_id": 5, "name": "Spotify Premium — 1 Month", "price": 2.49, "category_id": 3,
     "description": "Ad-free music • offline downloads", "stock": 60, "is_active": 1},
    {"_id": 6, "name": "Amazon Gift Card — $25", "price": 22.00, "category_id": 4,
     "description": "Delivered instantly as code", "stock": 10, "is_active": 1},
]


async def _seed_catalog(db):
    for cat in SEED_CATEGORIES:
        await db.categories.update_one({"_id": cat["_id"]}, {"$setOnInsert": cat}, upsert=True)
    for prod in SEED_PRODUCTS:
        await db.products.update_one({"_id": prod["_id"]}, {"$setOnInsert": prod}, upsert=True)


async def ensure_user(telegram_id: int, username: str | None, full_name: str | None, referred_by: int | None = None):
    db = get_db()
    await db.users.update_one(
        {"telegram_id": telegram_id},
        {
            "$setOnInsert": {
                "telegram_id": telegram_id,
                "balance": 0.0,
                "referred_by": referred_by,
                "created_at": datetime.utcnow(),
            },
            "$set": {"username": username, "full_name": full_name},
        },
        upsert=True,
    )


async def get_user(telegram_id: int) -> dict | None:
    return await get_db().users.find_one({"telegram_id": telegram_id})


async def get_balance(telegram_id: int) -> float:
    u = await get_user(telegram_id)
    return float(u.get("balance", 0.0)) if u else 0.0


async def credit_balance(telegram_id: int, amount: float) -> float:
    db = get_db()
    res = await db.users.find_one_and_update(
        {"telegram_id": telegram_id},
        {"$inc": {"balance": float(amount)}},
        return_document=True,
    )
    return float(res.get("balance", 0.0)) if res else 0.0


async def deduct_balance(telegram_id: int, amount: float) -> bool:
    db = get_db()
    res = await db.users.find_one_and_update(
        {"telegram_id": telegram_id, "balance": {"$gte": float(amount)}},
        {"$inc": {"balance": -float(amount)}},
        return_document=True,
    )
    return res is not None


async def count_orders(telegram_id: int) -> int:
    return await get_db().orders.count_documents({"user_id": telegram_id})


async def list_categories() -> list[dict]:
    return await get_db().categories.find({"is_active": 1}).sort("_id", 1).to_list(None)


async def available_inventory(product_id: int) -> int:
    return await get_db().inventory.count_documents(
        {"product_id": int(product_id), "delivered_to": None}
    )


async def list_products_by_category(category_id: int) -> list[dict]:
    prods = await get_db().products.find(
        {"category_id": category_id, "is_active": 1}
    ).sort("_id", 1).to_list(None)
    for p in prods:
        p["stock"] = await available_inventory(p["_id"])
    return prods


async def get_product(product_id: int) -> dict | None:
    p = await get_db().products.find_one({"_id": product_id, "is_active": 1})
    if p:
        p["stock"] = await available_inventory(product_id)
    return p


async def all_user_ids() -> list[int]:
    cur = get_db().users.find({}, {"telegram_id": 1, "_id": 0})
    return [u["telegram_id"] async for u in cur if "telegram_id" in u]


def resolve_unit_price(product: dict, qty: int) -> float:
    """Return the per-unit price for this quantity based on bulk tiers.

    Tiers live on the product as ``bulk_tiers`` — a list of
    ``{"min_qty": int, "max_qty": int, "unit_price": float}`` entries.
    If no tier matches, the product's base ``price`` is used.
    """
    q = int(qty)
    tiers = product.get("bulk_tiers") or []
    for t in tiers:
        try:
            lo = int(t["min_qty"])
            hi = int(t["max_qty"])
            up = float(t["unit_price"])
        except (KeyError, TypeError, ValueError):
            continue
        if lo <= q <= hi:
            return up
    return float(product.get("price", 0))


def calc_total(product: dict, qty: int) -> float:
    return round(resolve_unit_price(product, int(qty)) * int(qty), 2)


def apply_discount(total: float, discount_percent: float | int | None) -> float:
    if not discount_percent:
        return round(float(total), 2)
    pct = max(0.0, min(100.0, float(discount_percent)))
    return round(float(total) * (1 - pct / 100.0), 2)


# ---------------------------------------------------------------------------
# Coupons
# ---------------------------------------------------------------------------

def _normalize_code(code: str) -> str:
    return (code or "").strip().upper()


async def create_coupon(
    code: str,
    product_id: int,
    discount_percent: int,
    max_uses: int | None = None,
    expires_at: datetime | None = None,
) -> tuple[bool, str]:
    code = _normalize_code(code)
    if not code or not code.replace("_", "").replace("-", "").isalnum():
        return False, "Code must be alphanumeric (dashes/underscores allowed)."
    pct = int(discount_percent)
    if pct < 1 or pct > 100:
        return False, "Discount must be between 1 and 100."
    db = get_db()
    if not await db.products.find_one({"_id": int(product_id)}):
        return False, "Product not found."
    doc = {
        "code": code,
        "product_id": int(product_id),
        "discount_percent": pct,
        "max_uses": int(max_uses) if max_uses else None,
        "used_count": 0,
        "expires_at": expires_at,
        "is_active": 1,
        "created_at": datetime.utcnow(),
    }
    try:
        await db.coupons.insert_one(doc)
    except Exception as e:
        if "duplicate" in str(e).lower():
            return False, f"Coupon '{code}' already exists."
        return False, f"Insert failed: {e}"
    return True, code


async def delete_coupon(coupon_id) -> None:
    from bson import ObjectId
    if not isinstance(coupon_id, ObjectId):
        coupon_id = ObjectId(str(coupon_id))
    await get_db().coupons.delete_one({"_id": coupon_id})


async def toggle_coupon(coupon_id) -> None:
    from bson import ObjectId
    if not isinstance(coupon_id, ObjectId):
        coupon_id = ObjectId(str(coupon_id))
    c = await get_db().coupons.find_one({"_id": coupon_id})
    if c:
        await get_db().coupons.update_one(
            {"_id": coupon_id},
            {"$set": {"is_active": 0 if int(c.get("is_active", 1)) else 1}},
        )


async def list_coupons(product_id: int | None = None) -> list[dict]:
    q = {"product_id": int(product_id)} if product_id is not None else {}
    return await get_db().coupons.find(q).sort("_id", -1).to_list(None)


async def validate_coupon(
    code: str,
    product_id: int,
    user_id: int,
    qty: int = 1,
) -> tuple[bool, str, dict | None]:
    """Return (ok, reason_code_or_code, coupon_doc).

    Coupons are only valid for single-unit purchases (qty == 1).
    """
    code = _normalize_code(code)
    if not code:
        return False, "empty", None
    if int(qty) != 1:
        return False, "single_only", None
    db = get_db()
    coupon = await db.coupons.find_one({"code": code})
    if not coupon:
        return False, "invalid", None
    if int(coupon.get("is_active", 1)) != 1:
        return False, "inactive", coupon
    if int(coupon.get("product_id")) != int(product_id):
        return False, "wrong_product", coupon
    exp = coupon.get("expires_at")
    if exp and exp < datetime.utcnow():
        return False, "expired", coupon
    max_uses = coupon.get("max_uses")
    if max_uses and int(coupon.get("used_count", 0)) >= int(max_uses):
        return False, "exhausted", coupon
    already = await db.coupon_redemptions.find_one(
        {"coupon_id": coupon["_id"], "user_id": int(user_id)}
    )
    if already:
        return False, "already_used", coupon
    return True, code, coupon


async def _redeem_coupon(coupon_id, user_id: int, order_id: int) -> None:
    db = get_db()
    try:
        await db.coupon_redemptions.insert_one({
            "coupon_id": coupon_id,
            "user_id": int(user_id),
            "order_id": int(order_id),
            "redeemed_at": datetime.utcnow(),
        })
    except Exception:
        return  # already redeemed — don't double-count
    await db.coupons.update_one(
        {"_id": coupon_id}, {"$inc": {"used_count": 1}}
    )


def _gen_order_ref() -> str:
    return "ORD-" + secrets.token_hex(5).upper()


def _gen_payment_note() -> str:
    prefix = "".join(secrets.choice(string.ascii_uppercase) for _ in range(4))
    digits = "".join(secrets.choice(string.digits) for _ in range(4))
    suffix = "".join(secrets.choice(string.ascii_uppercase) for _ in range(5))
    return f"{prefix}-{digits}-{suffix}"


async def create_order(
    user_id: int,
    product: dict,
    quantity: int = 1,
    payment_method: str | None = None,
    status: str = "paid",
    coupon: dict | None = None,
) -> dict:
    db = get_db()
    counter = await db.counters.find_one_and_update(
        {"_id": "orders"}, {"$inc": {"seq": 1}}, upsert=True, return_document=True
    )
    order_id = counter["seq"]
    unit_price = resolve_unit_price(product, quantity)
    original_total = round(unit_price * int(quantity), 2)
    discount_pct = int(coupon.get("discount_percent")) if coupon else 0
    total = apply_discount(original_total, discount_pct) if discount_pct else original_total
    now = datetime.utcnow()
    doc = {
        "_id": order_id,
        "order_ref": _gen_order_ref(),
        "payment_note": _gen_payment_note(),
        "user_id": user_id,
        "product_id": product["_id"],
        "product_name": product["name"],
        "unit_price": unit_price,
        "quantity": int(quantity),
        "original_amount": original_total,
        "amount": total,
        "discount_percent": discount_pct or 0,
        "coupon_id": coupon["_id"] if coupon else None,
        "coupon_code": coupon.get("code") if coupon else None,
        "currency": os.getenv("CURRENCY", "USDT"),
        "payment_method": payment_method,
        "status": status,
        "created_at": now,
        "expires_at": now + timedelta(minutes=ORDER_EXPIRY_MINUTES) if status == "pending" else None,
    }
    await db.orders.insert_one(doc)
    return doc


async def get_order(order_id: int) -> dict | None:
    return await get_db().orders.find_one({"_id": int(order_id)})


async def update_order_status(order_id: int, status: str, extra: dict | None = None) -> dict | None:
    payload = {"status": status, "updated_at": datetime.utcnow()}
    if extra:
        payload.update(extra)
    return await get_db().orders.find_one_and_update(
        {"_id": int(order_id)},
        {"$set": payload},
        return_document=True,
    )


async def mark_order_paid(order_id: int, tx_ref: str | None = None) -> dict | None:
    db = get_db()
    order = await db.orders.find_one_and_update(
        {"_id": int(order_id), "status": "pending"},
        {"$set": {
            "status": "paid",
            "paid_at": datetime.utcnow(),
            "tx_ref": tx_ref,
            "updated_at": datetime.utcnow(),
        }},
        return_document=True,
    )
    if order and order.get("coupon_id"):
        await _redeem_coupon(order["coupon_id"], order["user_id"], order["_id"])
    return order


async def claim_inventory(product_id: int, quantity: int, order_id: int) -> list[str]:
    db = get_db()
    claimed: list[str] = []
    for _ in range(int(quantity)):
        doc = await db.inventory.find_one_and_update(
            {"product_id": int(product_id), "delivered_to": None},
            {"$set": {
                "delivered_to": int(order_id),
                "delivered_at": datetime.utcnow(),
            }},
        )
        if not doc:
            break
        claimed.append(doc["payload"])
    return claimed


async def record_tx(tx_hash: str, order_id: int) -> bool:
    try:
        await get_db().used_txhashes.insert_one({
            "tx_hash": tx_hash.lower(),
            "order_id": int(order_id),
            "at": datetime.utcnow(),
        })
        return True
    except Exception:
        return False


async def pending_orders_for_method(method: str) -> list[dict]:
    return await get_db().orders.find(
        {"status": "pending", "payment_method": method}
    ).to_list(None)


async def recent_orders(user_id: int, limit: int = 10) -> list[dict]:
    return await get_db().orders.find({"user_id": user_id}).sort("_id", -1).limit(limit).to_list(None)


async def count_referrals(user_id: int) -> int:
    return await get_db().users.count_documents({"referred_by": user_id})


# ───────────────────────────────────────────────────────────────────
# Stickers (auto-attached to product cards based on keyword match)
# ───────────────────────────────────────────────────────────────────

async def add_sticker(*, file_id: str, file_unique_id: str,
                      keyword: str | None, emoji: str = "",
                      set_name: str = "", is_random_pool: bool = False,
                      is_animated: bool = False) -> None:
    db = get_db()
    await db.stickers.update_one(
        {"file_unique_id": file_unique_id},
        {"$set": {
            "file_id": file_id,
            "file_unique_id": file_unique_id,
            "keyword": (keyword or "").strip().lower() or None,
            "emoji": emoji or "",
            "set_name": set_name or "",
            "is_random_pool": bool(is_random_pool),
            "is_animated": bool(is_animated),
            "updated_at": datetime.utcnow(),
        }},
        upsert=True,
    )


async def list_stickers() -> list[dict]:
    return await get_db().stickers.find().sort("_id", -1).to_list(None)


async def delete_sticker(sticker_id) -> None:
    from bson import ObjectId
    try:
        oid = ObjectId(str(sticker_id))
    except Exception:
        return
    await get_db().stickers.delete_one({"_id": oid})
