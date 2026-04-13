import asyncio
try:
    import uvloop  # type: ignore
    asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
except Exception:
    pass
from aiogram import Bot, Dispatcher

from .config import load_config
from .api import AdminApi
from .google import GoogleSheets
from .handlers import register_handlers

async def main():
    cfg = load_config()

    bot = Bot(token=cfg.bot_token)
    dp = Dispatcher()

    api = AdminApi(cfg.admin_api_base, cfg.bot_api_token)
    gs = GoogleSheets(cfg.google_sa_file)

    register_handlers(dp, cfg, api, gs, cfg.superadmin_ids)

    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
