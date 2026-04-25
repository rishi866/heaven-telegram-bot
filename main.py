import os
import logging
import asyncio
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    filters,
)

from bot.db import init_db, get_db
from bot.handlers.start import start_command
from bot.handlers.callbacks import router as callback_router
from bot.handlers.text_input import handle_text as text_input_router
from bot.handlers.admin_cmd import getemoji_cmd, cancel_cmd, myid_cmd
from bot.services import verifier, emoji_fx
from bot.admin.app import create_admin_app
import uvicorn

BOT_TOKEN = os.getenv("BOT_TOKEN", "")

# Railway (and similar) set PORT and expect the app to listen on all interfaces.
_port_env = os.getenv("PORT")
if _port_env:
    ADMIN_PORT = int(_port_env)
else:
    ADMIN_PORT = int(os.getenv("ADMIN_PORT", "8080"))
_admin_h = os.getenv("ADMIN_HOST", "").strip()
if _admin_h:
    ADMIN_HOST = _admin_h
else:
    ADMIN_HOST = "0.0.0.0" if _port_env else "127.0.0.1"


async def _resume_pending_verifiers(app):
    db = get_db()
    pending = await db.orders.find({"status": "pending"}).to_list(None)
    for o in pending:
        verifier.schedule(app, o["_id"])
    if pending:
        logger.info("Resumed %d pending verifier(s)", len(pending))


async def run():
    if not BOT_TOKEN:
        logger.error("BOT_TOKEN is missing in .env")
        return

    await init_db()
    logger.info("Database initialized")
    await emoji_fx.load()

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("getemoji", getemoji_cmd))
    app.add_handler(CommandHandler("cancel", cancel_cmd))
    app.add_handler(CommandHandler("myid", myid_cmd))
    app.add_handler(CallbackQueryHandler(callback_router))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_input_router))

    logger.info("Starting bot polling...")
    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)
    await _resume_pending_verifiers(app)

    admin_config = uvicorn.Config(
        create_admin_app(app),
        host=ADMIN_HOST,
        port=ADMIN_PORT,
        log_level="warning",
        access_log=False,
    )
    admin_server = uvicorn.Server(admin_config)
    admin_task = asyncio.create_task(admin_server.serve())
    logger.info("Admin panel live at http://%s:%d", ADMIN_HOST, ADMIN_PORT)

    logger.info("Bot is live! Press Ctrl+C to stop.")

    try:
        await asyncio.Event().wait()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Shutting down...")
    finally:
        admin_server.should_exit = True
        await admin_task
        await app.updater.stop()
        await app.stop()
        await app.shutdown()


if __name__ == "__main__":
    asyncio.run(run())
