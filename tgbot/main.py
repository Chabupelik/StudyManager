from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
from typing import Any

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.memory import MemoryStorage

from tgbot.core.config import BotSettings, get_settings
from tgbot.middlewares.response import ResponseMiddleware
from tgbot.repositories.backend_api import BackendApiRepository
from tgbot.repositories.vk_api import VkApiRepository
from tgbot.routers import setup_routers
from tgbot.services.admin_service import AdminService
from tgbot.services.bridge_service import BridgeService
from tgbot.services.commands_service import BotCommandsService
from tgbot.services.context_service import BotContextService
from tgbot.services.duty_undo_service import DutyUndoService
from tgbot.services.report_service import ReportService
from tgbot.services.vk_longpoll_service import VkLongPollService

logger = logging.getLogger(__name__)


def create_container(
    settings: BotSettings | None = None,
    backend_api: BackendApiRepository | None = None,
    vk_api: VkApiRepository | None = None,
) -> dict[str, Any]:
    cfg = settings or get_settings()
    backend_repo = backend_api or BackendApiRepository(cfg.backend_url, cfg.internal_secret)
    vk_repo = vk_api or VkApiRepository(cfg.vk_token, cfg.vk_group_id, cfg.vk_api_version)
    context_service = BotContextService(backend_repo)
    bridge_service = BridgeService(
        backend_api=backend_repo,
        vk_api=vk_repo,
        context_service=context_service,
        vk_group_id=cfg.vk_group_id,
    )
    return {
        "settings": cfg,
        "backend_api": backend_repo,
        "vk_api": vk_repo,
        "context_service": context_service,
        "commands_service": BotCommandsService(context_service),
        "report_service": ReportService(backend_repo),
        "admin_service": AdminService(backend_repo, vk_repo, context_service),
        "duty_undo_service": DutyUndoService(backend_repo, vk_repo, context_service),
        "bridge_service": bridge_service,
        "vk_longpoll_service": VkLongPollService(vk_repo, bridge_service),
    }


def create_dispatcher(container: dict[str, Any]) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    for key, value in container.items():
        dp[key] = value

    response_mw = ResponseMiddleware()
    dp.message.outer_middleware(response_mw)
    dp.callback_query.outer_middleware(response_mw)
    setup_routers(dp)
    return dp


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
    )

    container = create_container()
    settings: BotSettings = container["settings"]
    if not settings.bot_token:
        raise RuntimeError("BOT_TOKEN environment variable is required")

    backend_api: BackendApiRepository = container["backend_api"]
    vk_api: VkApiRepository = container["vk_api"]
    context_service: BotContextService = container["context_service"]
    commands_service: BotCommandsService = container["commands_service"]
    bridge_service: BridgeService = container["bridge_service"]
    vk_longpoll_service: VkLongPollService = container["vk_longpoll_service"]

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode="HTML"),
    )
    dp = create_dispatcher(container)

    await backend_api.open()
    await vk_api.open()

    vk_task: asyncio.Task[None] | None = None
    try:
        logger.info("Starting StudyManager Telegram Bot...")
        await context_service.refresh_with_retry()
        await commands_service.sync(bot)
        context_service.start_refresh_loop(
            settings.context_refresh_interval,
            on_refresh=lambda: commands_service.sync(bot),
        )

        await bot.delete_webhook(drop_pending_updates=True)
        vk_task = asyncio.create_task(vk_longpoll_service.start(bot))
        await dp.start_polling(bot)
    finally:
        if vk_task is not None and not vk_task.done():
            vk_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await vk_task
        await context_service.stop()
        await bridge_service.stop()
        await vk_api.close()
        await backend_api.close()
        await bot.session.close()
