"""Animated / custom emoji helpers.

- Admin stores mappings ``{fallback_char -> custom_emoji_id}`` (+ optional
  ``keyword``) in the ``custom_emojis`` Mongo collection.
- ``decorate(text)`` wraps every known emoji character with the
  ``<tg-emoji emoji-id="...">X</tg-emoji>`` HTML tag Telegram understands
  (Bot API 6.4+). Premium clients render the animated version, non-premium
  clients see the fallback character.
- ``insert_keywords(text)`` injects the matching emoji character next to
  any configured keyword so product descriptions get animated icons.
- ``reload()`` is called by the admin panel after any mutation.
"""

from __future__ import annotations

import re
import logging

logger = logging.getLogger(__name__)

_EMOJI_MAP: dict[str, str] = {}          # fallback_char -> custom_id
_KW_MAP: dict[str, str] = {}             # keyword_lower -> fallback_char
_EMOJI_RE: re.Pattern | None = None
_KW_RE: re.Pattern | None = None
_LEADING_RE: re.Pattern | None = None    # match leading mapped emoji

# Unicode "variation selector" characters that can decorate emojis
# (e.g. ⬅ vs ⬅️, ❤ vs ❤️). Telegram packs usually store the bare codepoint
# while UI labels often include the VS16 selector — normalise both sides
# to keep lookups consistent.
_VS_RE = re.compile(r"[\uFE0E\uFE0F]")


def _norm(ch: str) -> str:
    """Strip variation selectors so 'X' and 'X\uFE0F' resolve identically."""
    return _VS_RE.sub("", ch or "")


# Auto-keyword hints used when bulk-importing emojis. If admin doesn't
# specify a keyword, we pick a sensible default for common emojis so
# product text auto-decoration starts working immediately.
KEYWORD_HINTS: dict[str, str] = {
    "🏪": "shop",       "🛒": "cart",       "🛍": "buy",
    "💰": "money",      "💳": "pay",        "🪙": "coin",
    "👛": "wallet",     "💎": "premium",    "🎁": "gift",
    "🎬": "movie",      "🎞": "film",       "📺": "tv",
    "🎵": "music",      "🎧": "audio",      "🎤": "song",
    "🎮": "game",       "📱": "mobile",     "💻": "laptop",
    "🛡": "vpn",        "🔒": "secure",     "🔐": "private",
    "✅": "verified",   "❌": "cancel",     "⚠️": "warning",
    "❤️": "love",       "💕": "lovable",    "💖": "favorite",
    "🔥": "hot",        "✨": "magic",      "🌟": "shine",
    "⭐": "star",       "🚀": "fast",       "💯": "best",
    "🎉": "celebration","🎊": "party",      "🏆": "winner",
    "👑": "king",       "🥇": "first",      "📦": "delivery",
    "🆘": "support",    "👤": "profile",    "🏠": "home",
    "📞": "contact",    "🤝": "referral",   "🔔": "alert",
    "⚡": "instant",    "💸": "discount",   "🎟": "coupon",
    "📅": "month",     "🗓": "short",      "🗂": "folder",
    "🦏": "ott",       "🔒": "lock",
}


async def load() -> None:
    from bot import db

    global _EMOJI_MAP, _KW_MAP, _EMOJI_RE, _KW_RE, _LEADING_RE
    items = await db.get_db().custom_emojis.find().to_list(None)
    emoji_map: dict[str, str] = {}
    kw_map: dict[str, str] = {}
    for it in items:
        fb = (it.get("fallback") or "").strip()
        cid = (it.get("custom_id") or "").strip()
        kw = (it.get("keyword") or "").strip().lower()
        if not fb or not cid:
            continue
        # Index every form a UI label might use:
        # 1) the raw stored character
        # 2) the codepoint without VS selectors
        # 3) the codepoint *with* a VS16 selector (common in user UIs)
        forms = {fb, _norm(fb)}
        bare = _norm(fb)
        if bare:
            forms.add(bare + "\uFE0F")
        for f in forms:
            if f:
                emoji_map.setdefault(f, cid)
        if kw:
            kw_map[kw] = fb

    _EMOJI_MAP = emoji_map
    _KW_MAP = kw_map

    if emoji_map:
        # Sort longest-first so 'X\uFE0F' is tried before bare 'X'
        alts = "|".join(
            re.escape(ch) for ch in sorted(emoji_map, key=len, reverse=True)
        )
        _EMOJI_RE = re.compile(alts)
        _LEADING_RE = re.compile(rf"^\s*({alts})\s*")
    else:
        _EMOJI_RE = None
        _LEADING_RE = None

    if kw_map:
        kw_alts = "|".join(
            re.escape(k) for k in sorted(kw_map, key=len, reverse=True)
        )
        _KW_RE = re.compile(rf"\b({kw_alts})\b", re.IGNORECASE)
    else:
        _KW_RE = None

    logger.info(
        "emoji_fx loaded: %d emojis, %d keywords",
        len(_EMOJI_MAP), len(_KW_MAP),
    )


reload = load


async def bulk_save(pairs: list[tuple[str, str]], *,
                    label: str = "", auto_keywords: bool = True) -> int:
    """Persist a batch of ``(fallback_char, custom_emoji_id)`` pairs.

    - Upserts on ``fallback`` so duplicates are idempotent.
    - When ``auto_keywords`` is set and a fallback char is in
      ``KEYWORD_HINTS``, the helper assigns the suggested keyword if
      the existing record has none.
    Returns the number of unique entries written.
    """
    from bot import db
    from datetime import datetime

    coll = db.get_db().custom_emojis
    seen: set[str] = set()
    for fb, cid in pairs:
        fb = (fb or "").strip()
        cid = (cid or "").strip()
        if not fb or not cid or fb in seen:
            continue
        seen.add(fb)
        existing = await coll.find_one({"fallback": fb})
        kw_now = (existing or {}).get("keyword")
        if not kw_now and auto_keywords:
            kw_now = KEYWORD_HINTS.get(fb)
        await coll.update_one(
            {"fallback": fb},
            {"$set": {
                "fallback": fb,
                "custom_id": cid,
                "keyword": kw_now,
                "label": (existing or {}).get("label") or (label or None),
                "updated_at": datetime.utcnow(),
            }},
            upsert=True,
        )
    if seen:
        await load()
    return len(seen)  # alias


def decorate(text: str) -> str:
    """Wrap known emoji characters in ``<tg-emoji>`` tags."""
    if not text or not _EMOJI_RE:
        return text
    if "<tg-emoji" in text:  # already wrapped — leave it alone
        return text

    def _sub(m: re.Match) -> str:
        ch = m.group(0)
        cid = _EMOJI_MAP.get(ch) or _EMOJI_MAP.get(_norm(ch))
        if not cid:
            return ch
        return f'<tg-emoji emoji-id="{cid}">{ch}</tg-emoji>'

    return _EMOJI_RE.sub(_sub, text)


_SKIP_RE = re.compile(r'(<code>.*?</code>|<a\s[^>]*>.*?</a>|<tg-emoji[^>]*>.*?</tg-emoji>)',
                      re.DOTALL | re.IGNORECASE)


def extract_button_icon(label: str) -> tuple[str | None, str]:
    """Pull the leading emoji off a button label and return its custom-emoji ID.

    Returns ``(icon_custom_emoji_id, stripped_label)``. If the label
    doesn't start with a known/configured emoji, returns ``(None, label)``
    unchanged.

    Uses **longest-prefix** matching (longest key first) so multi-codepoint
    emojis and any ``custom_emojis`` entry resolve reliably — not just what
    a single pre-built regex alternation happens to order.

    This is used by ``keyboards._btn`` to upgrade button labels:
    ``"🏪 Shop"`` becomes a button with the animated 🏪 icon set via
    ``icon_custom_emoji_id`` and clean text ``"Shop"``.
    """
    if not label or not _EMOJI_MAP:
        return None, label
    i = 0
    while i < len(label) and label[i] in " \t\n":
        i += 1
    s = label[i:]
    for ch in sorted(_EMOJI_MAP.keys(), key=len, reverse=True):
        if not ch or not s.startswith(ch):
            continue
        custom_id = _EMOJI_MAP.get(ch) or _EMOJI_MAP.get(_norm(ch))
        if not custom_id:
            continue
        tail = s[len(ch) :]
        j = 0
        while j < len(tail) and tail[j] in " \t\n":
            j += 1
        return custom_id, tail[j:]
    return None, label


def insert_keywords(text: str) -> str:
    """Append the configured emoji right after every keyword match.

    E.g. with mapping ``{"netflix": "🎬"}``, ``"Netflix Premium"`` becomes
    ``"Netflix 🎬 Premium"``. A later ``decorate()`` pass will animate it.

    Content inside ``<code>``, ``<a>``, and ``<tg-emoji>`` is preserved
    unchanged so URLs, addresses, order IDs, and already-decorated
    emojis are not damaged.
    """
    if not text or not _KW_RE:
        return text

    def _make_sub(segment: str):
        def _sub(m: re.Match) -> str:
            hit = m.group(0)
            emoji = _KW_MAP.get(hit.lower())
            if not emoji:
                return hit
            end = m.end()
            # idempotent: don't duplicate emoji if it already follows
            if segment[end:end + 1 + len(emoji)] == " " + emoji:
                return hit
            return f"{hit} {emoji}"
        return _sub

    parts = _SKIP_RE.split(text)
    for i, part in enumerate(parts):
        if part and not _SKIP_RE.fullmatch(part):
            parts[i] = _KW_RE.sub(_make_sub(part), part)
    return "".join(parts)
