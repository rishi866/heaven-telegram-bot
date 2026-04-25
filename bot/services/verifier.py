"""Auto-verification service for pending orders.

Responsibilities per order:
  - Poll the relevant payment source for up to VERIFY_WINDOW_SECONDS.
  - If a valid, confirmed payment is found → mark order paid, deliver product.
  - If nothing is found in the window → mark order failed, notify user.

Supported verifiers:
  - binance     : Binance personal account API (/sapi/v1/pay/transactions).
                  Matches incoming P2P Pay transfer by note + amount.
                  Flash USDT impossible — internal Binance ledger.
  - usdt_bep20  : BscScan token-tx polling (real USDT contract only -> flash USDT rejected)
  - usdc_bep20  : BscScan token-tx polling (real USDC contract only -> flash USDC rejected)
  - upi         : no public API -> always times out -> contact owner
"""

from __future__ import annotations

import os
import hmac
import hashlib
import asyncio
import logging
import time
from datetime import datetime
from typing import Optional
from urllib.parse import urlencode

import httpx

from bot import db
from bot import messages
from bot import keyboards

logger = logging.getLogger(__name__)


VERIFY_WINDOW_SECONDS = int(os.getenv("VERIFY_WINDOW_SECONDS", "120"))
VERIFY_POLL_INTERVAL = int(os.getenv("VERIFY_POLL_INTERVAL", "10"))

REAL_USDT_BSC = "0x55d398326f99059ff775485246999027b3197955"
REAL_USDC_BSC = "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d"
BSC_CONTRACTS = {
    "usdt_bep20": REAL_USDT_BSC,
    "usdc_bep20": REAL_USDC_BSC,
}

MIN_CONFIRMATIONS = 3
AMOUNT_TOLERANCE = 0.001

BINANCE_API_BASE = "https://api.binance.com"


# ---------------------------------------------------------------------------
# Binance personal account API  —  /sapi/v1/pay/transactions
# ---------------------------------------------------------------------------

def _sign_sha256(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


async def _binance_pay_transactions(start_time_ms: int) -> list[dict]:
    api_key = os.getenv("BINANCE_API_KEY", "").strip()
    api_secret = os.getenv("BINANCE_API_SECRET", "").strip()
    if not api_key or not api_secret:
        return []

    params = {
        "startTime": start_time_ms,
        "endTime": int(time.time() * 1000),
        "limit": 100,
        "timestamp": int(time.time() * 1000),
        "recvWindow": 15000,
    }
    query = urlencode(params)
    query = f"{query}&signature={_sign_sha256(api_secret, query)}"
    url = f"{BINANCE_API_BASE}/sapi/v1/pay/transactions?{query}"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(url, headers={"X-MBX-APIKEY": api_key})
            r.raise_for_status()
            body = r.json()
    except httpx.HTTPStatusError as e:
        logger.warning("Binance /pay/transactions %s: %s", e.response.status_code, e.response.text[:200])
        return []
    except Exception as e:
        logger.warning("Binance /pay/transactions failed: %s", e)
        return []

    if str(body.get("code")) != "000000":
        logger.warning("Binance /pay/transactions error: %s", body)
        return []
    return body.get("data") or []


async def _verify_binance(order: dict) -> Optional[str]:
    created_at: datetime = order["created_at"]
    note = order["payment_note"].strip()
    expected_amount = float(order["amount"])
    currency = (order.get("currency") or "USDT").upper()

    start_ms = int(created_at.timestamp() * 1000) - 60_000  # small cushion
    txs = await _binance_pay_transactions(start_ms)

    for tx in txs:
        if (tx.get("currency") or "").upper() != currency:
            continue
        tx_note = (tx.get("note") or tx.get("remark") or "").strip()
        if tx_note != note:
            continue
        try:
            amount = float(tx.get("amount") or 0)
        except (TypeError, ValueError):
            continue
        if abs(amount - expected_amount) > AMOUNT_TOLERANCE:
            continue
        tx_id = str(tx.get("transactionId") or tx.get("orderId") or "")
        if not tx_id:
            continue
        if await db.record_tx(f"binance:{tx_id}", order["_id"]):
            return tx_id
    return None


# ---------------------------------------------------------------------------
# BscScan polling (BEP20 USDT / USDC)
# ---------------------------------------------------------------------------

async def _bscscan_token_transfers(address: str, contract: str) -> list[dict]:
    api_key = os.getenv("BSCSCAN_API_KEY", "").strip() or "YourApiKeyToken"
    url = "https://api.bscscan.com/api"
    params = {
        "module": "account",
        "action": "tokentx",
        "address": address,
        "contractaddress": contract,
        "page": 1,
        "offset": 25,
        "sort": "desc",
        "apikey": api_key,
    }
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(url, params=params)
            r.raise_for_status()
            data = r.json()
    except Exception as e:
        logger.warning("BscScan query failed: %s", e)
        return []
    if str(data.get("status")) != "1":
        return []
    return data.get("result") or []


async def _verify_bep20(order: dict) -> Optional[str]:
    method = order["payment_method"]
    expected_contract = BSC_CONTRACTS.get(method)
    if not expected_contract:
        return None

    from bot.handlers.shop import PAYMENT_ADDRESSES
    env_key, default = PAYMENT_ADDRESSES.get(method, ("", ""))
    receiver = (os.getenv(env_key, default) if env_key else default).lower().strip()
    if not receiver.startswith("0x"):
        return None

    created_at: datetime = order["created_at"]
    expected_amount = float(order["amount"])
    transfers = await _bscscan_token_transfers(receiver, expected_contract)

    for tx in transfers:
        tx_hash = (tx.get("hash") or "").lower()
        if not tx_hash:
            continue
        if (tx.get("to") or "").lower() != receiver:
            continue
        # flash USDT/USDC guard: only accept the official contract
        if (tx.get("contractAddress") or "").lower() != expected_contract:
            continue
        try:
            decimals = int(tx.get("tokenDecimal") or 18)
            amount = int(tx.get("value") or 0) / (10 ** decimals)
            confirmations = int(tx.get("confirmations") or 0)
            ts = int(tx.get("timeStamp") or 0)
        except (TypeError, ValueError):
            continue
        if confirmations < MIN_CONFIRMATIONS:
            continue
        if abs(amount - expected_amount) > AMOUNT_TOLERANCE:
            continue
        if ts and datetime.utcfromtimestamp(ts) < created_at:
            continue

        # reserve the tx hash — if another order already claimed it, skip.
        if await db.record_tx(tx_hash, order["_id"]):
            return tx_hash
    return None


# ---------------------------------------------------------------------------
# Delivery + failure notifications
# ---------------------------------------------------------------------------

async def _deliver(app, order: dict, tx_ref: Optional[str]):
    paid_order = await db.mark_order_paid(order["_id"], tx_ref=tx_ref)
    if not paid_order:
        return
    codes = await db.claim_inventory(paid_order["product_id"], paid_order["quantity"], paid_order["_id"])
    product = await db.get_product(paid_order["product_id"])

    text = messages.delivery_message(paid_order, product, codes)
    try:
        await app.bot.send_message(
            chat_id=paid_order["user_id"],
            text=text,
            parse_mode="HTML",
            reply_markup=keyboards.back_home(),
        )
    except Exception as e:
        logger.error("Failed to deliver order %s: %s", paid_order["_id"], e)


async def _fail(app, order: dict, reason: str):
    updated = await db.update_order_status(order["_id"], "failed", {"fail_reason": reason})
    target = updated or order
    try:
        await app.bot.send_message(
            chat_id=target["user_id"],
            text=messages.payment_failed(target, reason),
            parse_mode="HTML",
            reply_markup=keyboards.contact_owner_kb(),
        )
    except Exception as e:
        logger.error("Failed to notify failure for order %s: %s", target["_id"], e)


# ---------------------------------------------------------------------------
# Per-order polling loop
# ---------------------------------------------------------------------------

async def _run_verifier(app, order_id: int):
    deadline = asyncio.get_event_loop().time() + VERIFY_WINDOW_SECONDS
    while asyncio.get_event_loop().time() < deadline:
        order = await db.get_order(order_id)
        if not order:
            return
        if order.get("status") != "pending":
            return

        method = order.get("payment_method")
        tx_ref: Optional[str] = None
        if method == "binance":
            tx_ref = await _verify_binance(order)
        elif method in BSC_CONTRACTS:
            tx_ref = await _verify_bep20(order)
        # upi has no auto-verify

        if tx_ref:
            await _deliver(app, order, tx_ref)
            return

        await asyncio.sleep(VERIFY_POLL_INTERVAL)

    order = await db.get_order(order_id)
    if order and order.get("status") == "pending":
        reason = "timeout" if order.get("payment_method") != "upi" else "manual_method"
        await _fail(app, order, reason)


def schedule(app, order_id: int):
    """Fire-and-forget. Safe to call from any async context."""
    asyncio.create_task(_run_verifier(app, order_id))


async def deliver_free(app, order_id: int) -> None:
    """Immediately mark a 0-amount (100% coupon) order paid and deliver."""
    order = await db.get_order(order_id)
    if not order or order.get("status") != "pending":
        return
    await _deliver(app, order, tx_ref="free_coupon")
