"""FastAPI admin panel for Heaven Store bot.

Runs inside the same asyncio loop as the Telegram bot. Provides:
  - Dashboard (totals + recent orders)
  - Members list + detail
  - Products CRUD with per-product credential inventory (bulk add supported)
  - Orders list with status filter

Auth: HTTP Basic (ADMIN_USER / ADMIN_PASS from .env).
"""

from __future__ import annotations

import os
import re
import asyncio
import secrets
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Request, Depends, HTTPException, Form, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates

from bot import db
from bot.services import broadcast, emoji_fx


def _parse_tiers(text: str) -> list[dict]:
    """Parse bulk tier text (one per line: ``min-max = price``)."""
    tiers: list[dict] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^\s*(\d+)\s*[-–]\s*(\d+)\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*$", line)
        if not m:
            continue
        lo, hi, price = int(m.group(1)), int(m.group(2)), float(m.group(3))
        if lo > hi or lo < 1 or price <= 0:
            continue
        tiers.append({"min_qty": lo, "max_qty": hi, "unit_price": price})
    tiers.sort(key=lambda t: t["min_qty"])
    return tiers


def _tiers_to_text(tiers: list[dict] | None) -> str:
    out: list[str] = []
    for t in tiers or []:
        try:
            out.append(f"{int(t['min_qty'])}-{int(t['max_qty'])} = {float(t['unit_price']):.2f}")
        except (KeyError, TypeError, ValueError):
            continue
    return "\n".join(out)


BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

security = HTTPBasic()


def _require_auth(creds: HTTPBasicCredentials = Depends(security)):
    user = os.getenv("ADMIN_USER", "admin")
    pwd = os.getenv("ADMIN_PASS", "heavenstore2026")
    ok_user = secrets.compare_digest(creds.username, user)
    ok_pwd = secrets.compare_digest(creds.password, pwd)
    if not (ok_user and ok_pwd):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized",
            headers={"WWW-Authenticate": "Basic"},
        )
    return creds.username


def _fmt_currency() -> str:
    return os.getenv("CURRENCY", "USDT")


def _fmt_dt(val) -> str:
    if not val:
        return "—"
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d %H:%M")
    return str(val)


def create_admin_app(ptb_app=None) -> FastAPI:
    app = FastAPI(title="Heaven Store Admin", docs_url=None, redoc_url=None)

    @app.get("/health")
    async def health():
        """Public endpoint for Railway / load balancer health checks (no auth)."""
        return {"status": "ok"}

    templates.env.filters["dt"] = _fmt_dt
    templates.env.globals["CURRENCY"] = _fmt_currency()
    templates.env.globals["STORE_NAME"] = os.getenv("STORE_NAME", "Heaven Store")

    # -----------------------------------------------------------------
    # Dashboard
    # -----------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    async def dashboard(request: Request, _: str = Depends(_require_auth)):
        d = db.get_db()

        total_members = await d.users.count_documents({})
        total_orders = await d.orders.count_documents({})
        paid_orders = await d.orders.count_documents({"status": "paid"})
        pending_orders = await d.orders.count_documents({"status": "pending"})
        failed_orders = await d.orders.count_documents({"status": "failed"})

        revenue_cur = d.orders.aggregate([
            {"$match": {"status": "paid"}},
            {"$group": {"_id": None, "total": {"$sum": "$amount"}}},
        ])
        rev_doc = await revenue_cur.to_list(1)
        revenue = float(rev_doc[0]["total"]) if rev_doc else 0.0

        inv_total = await d.inventory.count_documents({})
        inv_available = await d.inventory.count_documents({"delivered_to": None})

        recent = await d.orders.find().sort("_id", -1).limit(10).to_list(10)

        return templates.TemplateResponse("dashboard.html", {
            "request": request,
            "active": "dashboard",
            "total_members": total_members,
            "total_orders": total_orders,
            "paid_orders": paid_orders,
            "pending_orders": pending_orders,
            "failed_orders": failed_orders,
            "revenue": revenue,
            "inv_total": inv_total,
            "inv_available": inv_available,
            "recent_orders": recent,
        })

    # -----------------------------------------------------------------
    # Members
    # -----------------------------------------------------------------
    @app.get("/members", response_class=HTMLResponse)
    async def members(request: Request, q: str = "", _: str = Depends(_require_auth)):
        d = db.get_db()
        query = {}
        if q.strip():
            qs = q.strip()
            clauses = [
                {"username": {"$regex": qs, "$options": "i"}},
                {"full_name": {"$regex": qs, "$options": "i"}},
            ]
            if qs.isdigit():
                clauses.append({"telegram_id": int(qs)})
            query = {"$or": clauses}

        users = await d.users.find(query).sort("_id", -1).to_list(500)
        total = await d.users.count_documents({})

        enriched = []
        for u in users:
            order_count = await d.orders.count_documents({"user_id": u["telegram_id"]})
            referrals = await d.users.count_documents({"referred_by": u["telegram_id"]})
            enriched.append({**u, "order_count": order_count, "referrals": referrals})

        return templates.TemplateResponse("members.html", {
            "request": request,
            "active": "members",
            "users": enriched,
            "total": total,
            "q": q,
        })

    @app.get("/members/{telegram_id}", response_class=HTMLResponse)
    async def member_detail(request: Request, telegram_id: int, _: str = Depends(_require_auth)):
        d = db.get_db()
        user = await d.users.find_one({"telegram_id": telegram_id})
        if not user:
            raise HTTPException(404, "Member not found")
        orders = await d.orders.find({"user_id": telegram_id}).sort("_id", -1).to_list(200)
        referrals = await d.users.count_documents({"referred_by": telegram_id})
        return templates.TemplateResponse("member_detail.html", {
            "request": request,
            "active": "members",
            "u": user,
            "orders": orders,
            "referrals": referrals,
        })

    @app.post("/members/{telegram_id}/balance")
    async def adjust_balance(telegram_id: int, delta: float = Form(...), _: str = Depends(_require_auth)):
        await db.credit_balance(telegram_id, float(delta))
        return RedirectResponse(f"/members/{telegram_id}", status_code=303)

    # -----------------------------------------------------------------
    # Products
    # -----------------------------------------------------------------
    @app.get("/products", response_class=HTMLResponse)
    async def products_page(request: Request, _: str = Depends(_require_auth)):
        d = db.get_db()
        cats = await d.categories.find().sort("_id", 1).to_list(None)
        prods = await d.products.find().sort("_id", 1).to_list(None)
        cat_map = {c["_id"]: c for c in cats}
        enriched = []
        for p in prods:
            available = await d.inventory.count_documents({"product_id": p["_id"], "delivered_to": None})
            enriched.append({**p, "available": available, "cat_name": cat_map.get(p["category_id"], {}).get("name", "—")})
        return templates.TemplateResponse("products.html", {
            "request": request,
            "active": "products",
            "products": enriched,
            "categories": cats,
        })

    @app.post("/products/new")
    async def product_create(
        name: str = Form(...),
        price: float = Form(...),
        category_id: int = Form(...),
        description: str = Form(""),
        is_active: int = Form(1),
        tiers: str = Form(""),
        _: str = Depends(_require_auth),
    ):
        d = db.get_db()
        counter = await d.counters.find_one_and_update(
            {"_id": "products"}, {"$inc": {"seq": 1}},
            upsert=True, return_document=True,
        )
        start = counter.get("seq", 1)
        last = await d.products.find_one(sort=[("_id", -1)])
        pid = max(start, (last["_id"] if last else 0) + 1)
        await d.products.insert_one({
            "_id": pid,
            "name": name.strip(),
            "price": float(price),
            "category_id": int(category_id),
            "description": description.strip(),
            "stock": 0,
            "is_active": int(is_active),
            "bulk_tiers": _parse_tiers(tiers),
        })
        return RedirectResponse(f"/products/{pid}", status_code=303)

    @app.get("/products/{pid}", response_class=HTMLResponse)
    async def product_detail(request: Request, pid: int, _: str = Depends(_require_auth)):
        d = db.get_db()
        p = await d.products.find_one({"_id": pid})
        if not p:
            raise HTTPException(404, "Product not found")
        cats = await d.categories.find().sort("_id", 1).to_list(None)
        available = await d.inventory.count_documents({"product_id": pid, "delivered_to": None})
        delivered = await d.inventory.count_documents({"product_id": pid, "delivered_to": {"$ne": None}})
        inventory = await d.inventory.find({"product_id": pid}).sort("_id", -1).limit(300).to_list(300)
        coupons = await d.coupons.find({"product_id": pid}).sort("_id", -1).to_list(None)
        return templates.TemplateResponse("product_detail.html", {
            "request": request,
            "active": "products",
            "p": p,
            "categories": cats,
            "available": available,
            "delivered": delivered,
            "inventory": inventory,
            "coupons": coupons,
            "tiers_text": _tiers_to_text(p.get("bulk_tiers")),
            "now": datetime.utcnow(),
        })

    @app.post("/products/{pid}/update")
    async def product_update(
        pid: int,
        name: str = Form(...),
        price: float = Form(...),
        category_id: int = Form(...),
        description: str = Form(""),
        is_active: int = Form(1),
        tiers: str = Form(""),
        _: str = Depends(_require_auth),
    ):
        await db.get_db().products.update_one(
            {"_id": pid},
            {"$set": {
                "name": name.strip(),
                "price": float(price),
                "category_id": int(category_id),
                "description": description.strip(),
                "is_active": int(is_active),
                "bulk_tiers": _parse_tiers(tiers),
            }},
        )
        return RedirectResponse(f"/products/{pid}", status_code=303)

    @app.post("/products/{pid}/delete")
    async def product_delete(pid: int, _: str = Depends(_require_auth)):
        d = db.get_db()
        await d.inventory.delete_many({"product_id": pid, "delivered_to": None})
        await d.products.update_one({"_id": pid}, {"$set": {"is_active": 0}})
        return RedirectResponse("/products", status_code=303)

    @app.post("/products/{pid}/credentials")
    async def credentials_add(pid: int, payloads: str = Form(...), _: str = Depends(_require_auth)):
        d = db.get_db()
        lines = [ln.strip() for ln in payloads.splitlines() if ln.strip()]
        if lines:
            now = datetime.utcnow()
            await d.inventory.insert_many([
                {"product_id": pid, "payload": ln, "delivered_to": None, "created_at": now}
                for ln in lines
            ])
            product = await d.products.find_one({"_id": pid})
            if product and int(product.get("is_active", 1)) == 1:
                asyncio.create_task(broadcast.broadcast_stock_added(ptb_app, product, len(lines)))
        return RedirectResponse(f"/products/{pid}", status_code=303)

    @app.post("/products/{pid}/credentials/{cid}/delete")
    async def credential_delete(pid: int, cid: str, _: str = Depends(_require_auth)):
        from bson import ObjectId
        d = db.get_db()
        try:
            oid = ObjectId(cid)
        except Exception:
            raise HTTPException(400, "Bad id")
        doc = await d.inventory.find_one({"_id": oid, "product_id": pid})
        if doc and doc.get("delivered_to") is None:
            await d.inventory.delete_one({"_id": oid})
        return RedirectResponse(f"/products/{pid}", status_code=303)

    # -----------------------------------------------------------------
    # Orders
    # -----------------------------------------------------------------
    @app.get("/orders", response_class=HTMLResponse)
    async def orders_page(request: Request, st: str = "", _: str = Depends(_require_auth)):
        d = db.get_db()
        q = {"status": st} if st else {}
        orders = await d.orders.find(q).sort("_id", -1).limit(500).to_list(500)
        counts = {}
        for key in ("pending", "paid", "failed", "cancelled"):
            counts[key] = await d.orders.count_documents({"status": key})
        return templates.TemplateResponse("orders.html", {
            "request": request,
            "active": "orders",
            "orders": orders,
            "counts": counts,
            "current": st,
        })

    @app.post("/orders/{oid}/mark-paid")
    async def manual_mark_paid(oid: int, _: str = Depends(_require_auth)):
        await db.mark_order_paid(oid, tx_ref="manual_admin")
        return RedirectResponse("/orders", status_code=303)

    # -----------------------------------------------------------------
    # Coupons
    # -----------------------------------------------------------------
    @app.get("/coupons", response_class=HTMLResponse)
    async def coupons_page(request: Request, _: str = Depends(_require_auth)):
        d = db.get_db()
        coupons = await d.coupons.find().sort("_id", -1).to_list(None)
        prods = await d.products.find({"is_active": 1}).sort("_id", 1).to_list(None)
        prod_map = {p["_id"]: p for p in prods}
        for c in coupons:
            c["product_name"] = prod_map.get(c.get("product_id"), {}).get("name", "—")
        return templates.TemplateResponse("coupons.html", {
            "request": request,
            "active": "coupons",
            "coupons": coupons,
            "products": prods,
            "now": datetime.utcnow(),
        })

    @app.post("/coupons/new")
    async def coupon_create(
        code: str = Form(...),
        product_id: int = Form(...),
        discount_percent: int = Form(...),
        max_uses: int = Form(0),
        expires_at: str = Form(""),
        _: str = Depends(_require_auth),
    ):
        exp_dt: datetime | None = None
        exp_raw = (expires_at or "").strip()
        if exp_raw:
            for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                try:
                    exp_dt = datetime.strptime(exp_raw, fmt)
                    break
                except ValueError:
                    continue
        ok, _msg = await db.create_coupon(
            code=code,
            product_id=int(product_id),
            discount_percent=int(discount_percent),
            max_uses=int(max_uses) if max_uses else None,
            expires_at=exp_dt,
        )
        return RedirectResponse("/coupons", status_code=303)

    @app.post("/coupons/{cid}/delete")
    async def coupon_delete(cid: str, _: str = Depends(_require_auth)):
        await db.delete_coupon(cid)
        return RedirectResponse("/coupons", status_code=303)

    @app.post("/coupons/{cid}/toggle")
    async def coupon_toggle(cid: str, _: str = Depends(_require_auth)):
        await db.toggle_coupon(cid)
        return RedirectResponse("/coupons", status_code=303)

    # -----------------------------------------------------------------
    # Custom / animated emojis
    # -----------------------------------------------------------------
    @app.get("/emojis", response_class=HTMLResponse)
    async def emojis_page(request: Request, _: str = Depends(_require_auth)):
        d = db.get_db()
        emojis = await d.custom_emojis.find().sort("_id", -1).to_list(None)
        return templates.TemplateResponse("emojis.html", {
            "request": request,
            "active": "emojis",
            "emojis": emojis,
        })

    @app.post("/emojis/add")
    async def emoji_add(
        fallback: str = Form(...),
        custom_id: str = Form(...),
        keyword: str = Form(""),
        label: str = Form(""),
        _: str = Depends(_require_auth),
    ):
        d = db.get_db()
        fb = (fallback or "").strip()
        cid = (custom_id or "").strip()
        if not fb or not cid:
            return RedirectResponse("/emojis", status_code=303)
        await d.custom_emojis.update_one(
            {"fallback": fb},
            {"$set": {
                "fallback": fb,
                "custom_id": cid,
                "keyword": (keyword or "").strip().lower() or None,
                "label": (label or "").strip() or None,
                "updated_at": datetime.utcnow(),
            }},
            upsert=True,
        )
        await emoji_fx.reload()
        return RedirectResponse("/emojis", status_code=303)

    @app.post("/emojis/{eid}/delete")
    async def emoji_delete(eid: str, _: str = Depends(_require_auth)):
        from bson import ObjectId
        try:
            oid = ObjectId(eid)
        except Exception:
            raise HTTPException(400, "Bad id")
        await db.get_db().custom_emojis.delete_one({"_id": oid})
        await emoji_fx.reload()
        return RedirectResponse("/emojis", status_code=303)

    @app.post("/emojis/import-pack")
    async def emoji_import_pack(
        pack: str = Form(...),
        _: str = Depends(_require_auth),
    ):
        """Import every custom emoji from a Telegram emoji pack URL/name."""
        if ptb_app is None:
            return RedirectResponse(
                "/emojis?import_err=Bot+not+available", status_code=303
            )

        raw = (pack or "").strip()
        if not raw:
            return RedirectResponse("/emojis", status_code=303)

        # Accept full URL, @name or bare pack name.
        name = raw
        for marker in ("addemoji/", "addstickers/"):
            if marker in name:
                name = name.split(marker, 1)[1]
                break
        name = name.split("?", 1)[0].split("/", 1)[0].lstrip("@").strip()
        if not name:
            return RedirectResponse(
                "/emojis?import_err=Invalid+pack+name", status_code=303
            )

        try:
            sset = await ptb_app.bot.get_sticker_set(name)
        except Exception as exc:  # noqa: BLE001
            from urllib.parse import quote
            return RedirectResponse(
                f"/emojis?import_err={quote(str(exc)[:140])}", status_code=303
            )

        pairs: list[tuple[str, str]] = []
        for s in sset.stickers or []:
            cid = getattr(s, "custom_emoji_id", None)
            ch = getattr(s, "emoji", None)
            if cid and ch:
                pairs.append((ch, str(cid)))

        if not pairs:
            return RedirectResponse(
                "/emojis?import_err=Pack+has+no+custom+emojis", status_code=303
            )

        added = await emoji_fx.bulk_save(
            pairs, label=sset.title or name, auto_keywords=True
        )
        return RedirectResponse(
            f"/emojis?imported={added}&pack={sset.title or name}",
            status_code=303,
        )

    return app
