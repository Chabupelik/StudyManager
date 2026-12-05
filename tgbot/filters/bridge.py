from __future__ import annotations

from aiogram import types
from aiogram.filters import BaseFilter

from tgbot.services.context_service import BotContextService


class IsBridgedMessageFilter(BaseFilter):
    """Matches non-command, non-bot messages inside TG chats bridged to VK."""

    async def __call__(
        self, message: types.Message, context_service: BotContextService
    ) -> bool:
        if not message.from_user or message.from_user.is_bot:
            return False
        if message.text and message.text.startswith("/"):
            return False
        return context_service.get_vk_peer_id(message.chat.id) is not None


class IsBridgedEditFilter(BaseFilter):
    """Matches edited non-bot messages inside TG chats bridged to VK."""

    async def __call__(
        self, message: types.Message, context_service: BotContextService
    ) -> bool:
        if not message.from_user or message.from_user.is_bot:
            return False
        return context_service.get_vk_peer_id(message.chat.id) is not None
