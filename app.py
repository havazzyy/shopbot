
import os
import asyncio
import logging
import sqlite3

from aiohttp import web
from aiogram import Bot, Dispatcher, Router
from aiogram.filters import CommandStart
from aiogram.types import Message
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = {
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip()
}

DB = "chatbot.db"

router = Router()


def db():
    return sqlite3.connect(DB)


def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                name TEXT,
                username TEXT
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                admin_chat_id INTEGER,
                admin_message_id INTEGER,
                user_id INTEGER,
                PRIMARY KEY (admin_chat_id, admin_message_id)
            )
        """)


def save_user(user):
    with db() as con:
        con.execute("""
            INSERT INTO users(user_id, name, username)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                name=excluded.name,
                username=excluded.username
        """, (
            user.id,
            user.full_name,
            user.username
        ))


def save_message(admin_id, message_id, user_id):
    with db() as con:
        con.execute("""
            INSERT OR REPLACE INTO messages
            (admin_chat_id, admin_message_id, user_id)
            VALUES (?, ?, ?)
        """, (admin_id, message_id, user_id))


def get_target(admin_id, message_id):
    with db() as con:
        result = con.execute("""
            SELECT user_id FROM messages
            WHERE admin_chat_id=? AND admin_message_id=?
        """, (admin_id, message_id)).fetchone()

    return result[0] if result else None


@router.message(CommandStart())
async def start(message: Message, bot: Bot):

    user = message.from_user
    save_user(user)

    await message.answer(
        "✨ Welcome to APOCALYPSE!\n\n"
        "Thank you for contacting us.\n"
        "Please send your message here. "
        "Our team will reply to you shortly."
    )

    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(
                admin_id,
                "🆕 NEW USER STARTED THE BOT\n\n"
                f"👤 Name: {user.full_name}\n"
                f"🔗 Username: @{user.username if user.username else 'Not available'}\n"
                f"🆔 User ID: {user.id}"
            )
        except Exception:
            logger.exception("Could not notify admin %s", admin_id)


@router.message()
async def handle_messages(message: Message, bot: Bot):

    user = message.from_user

    if not user:
        return

    # ADMIN REPLY HANDLER
    if user.id in ADMIN_IDS:

        if not message.reply_to_message:
            await message.answer(
                "💬 To reply to a customer, use Telegram's "
                "Reply feature on their received message."
            )
            return

        target_id = get_target(
            message.chat.id,
            message.reply_to_message.message_id
        )

        if not target_id:
            await message.answer(
                "❌ Customer not found. Reply directly to a "
                "customer message copied by this bot."
            )
            return

        try:
            await bot.copy_message(
                chat_id=target_id,
                from_chat_id=message.chat.id,
                message_id=message.message_id
            )

            await message.answer("✅ Reply delivered successfully!")

        except TelegramBadRequest:
            await message.answer(
                "❌ Could not deliver the reply. "
                "The customer may have blocked the bot."
            )
        except Exception:
            logger.exception("Admin reply failed")
            await message.answer("❌ Something went wrong.")

        return

    # CUSTOMER MESSAGE HANDLER
    save_user(user)

    sent_count = 0

    for admin_id in ADMIN_IDS:
        try:
            info = await bot.send_message(
                admin_id,
                "📩 NEW CUSTOMER MESSAGE\n\n"
                f"👤 {user.full_name}\n"
                f"🔗 @{user.username if user.username else 'No username'}\n"
                f"🆔 {user.id}\n\n"
                "👇 Reply directly to the message below:"
            )

            copied = await bot.copy_message(
                chat_id=admin_id,
                from_chat_id=message.chat.id,
                message_id=message.message_id
            )

            save_message(
                admin_id,
                copied.message_id,
                user.id
            )

            sent_count += 1

        except Exception:
            logger.exception("Message forwarding failed for admin %s", admin_id)

    if sent_count:
        await message.answer("✅ Your message has been sent. We will reply soon.")
    else:
        await message.answer(
            "⚠️ Your message could not be delivered. Please try again later."
        )


async def health(request):
    return web.Response(text="APOCALYPSE Bot is running!")


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", health)

    runner = web.AppRunner(app)
    await runner.setup()

    port = int(os.getenv("PORT", "8080"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


async def main():

    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing!")

    if not ADMIN_IDS:
        raise RuntimeError("ADMIN_IDS is missing!")

    init_db()

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(
            parse_mode=ParseMode.HTML
        )
    )

    dp = Dispatcher()
    dp.include_router(router)

    await start_web_server()

    logger.info("APOCALYPSE bot started!")

    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
