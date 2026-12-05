from __future__ import annotations

import asyncio
import logging

from aiogram import Bot

from tgbot.repositories.vk_api import VkApiRepository
from tgbot.services.bridge_service import BridgeService

logger = logging.getLogger(__name__)


class VkLongPollService:
    """Runs the VK LongPoll loop and dispatches events into BridgeService."""

    def __init__(
        self,
        vk_api: VkApiRepository,
        bridge_service: BridgeService,
    ) -> None:
        self.vk_api = vk_api
        self.bridge_service = bridge_service

    async def start(self, bot: Bot) -> None:
        if not self.vk_api.is_configured:
            logger.info("VK_TOKEN or VK_GROUP_ID is not set — VK LongPoll disabled.")
            return

        logger.info("VK LongPoll started.")
        while True:
            try:
                server_info = await self.vk_api.get_longpoll_server()
                if server_info is None:
                    logger.warning("VK getLongPollServer returned empty response.")
                    await asyncio.sleep(5)
                    continue

                server, key, ts = server_info
                while True:
                    payload = await self.vk_api.poll_longpoll(server, key, ts)
                    if "failed" in payload:
                        break
                    ts = str(payload.get("ts", ts))
                    for update in payload.get("updates", []):
                        await self.bridge_service.handle_vk_update(update, bot)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error("VK LongPoll error: %s", exc)
                await asyncio.sleep(5)
