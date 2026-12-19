from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
    BotCommandScopeChatMember,
    BotCommandScopeDefault,
)

from tgbot.services.context_service import BotContextService

logger = logging.getLogger(__name__)

USER_PRIVATE_COMMANDS = [
    BotCommand(command="start", description="Запустить бота"),
    BotCommand(command="help", description="Справка"),
]

ADMIN_PRIVATE_COMMANDS = [
    BotCommand(command="start", description="Запустить бота"),
    BotCommand(command="help", description="Справка по командам"),
    BotCommand(command="vk_names", description="Проверить привязку VK ID"),
]

ADMIN_GROUP_COMMANDS = [
    BotCommand(command="vk_names", description="Проверить привязку VK ID"),
    BotCommand(command="clear_media", description="Очистить медиа из VK (ответом)"),
    BotCommand(command="help", description="Справка по командам"),
]


class BotCommandsService:
    """Synchronizes role-scoped Telegram bot command menus with the backend context."""

    def __init__(self, context_service: BotContextService) -> None:
        self.context_service = context_service
        self._initialized = False
        self._synced_private_admins: set[int] = set()
        self._synced_group_admins: set[tuple[int, int]] = set()

    async def sync(self, bot: Bot) -> None:
        if not self._initialized:
            await self._sync_global_scopes(bot)
            self._initialized = True

        private_admins = self.context_service.get_all_admin_tg_ids()
        group_admins = {
            (chat_id, admin_id)
            for chat_id in self.context_service.get_tg_group_chats()
            for admin_id in self.context_service.get_chat_admin_tg_ids(chat_id)
        }

        for admin_id in sorted(private_admins - self._synced_private_admins):
            try:
                await bot.set_my_commands(
                    ADMIN_PRIVATE_COMMANDS,
                    scope=BotCommandScopeChat(chat_id=admin_id),
                )
            except Exception as exc:
                logger.debug("Could not set private commands for admin %s: %s", admin_id, exc)

        for admin_id in sorted(self._synced_private_admins - private_admins):
            try:
                await bot.delete_my_commands(
                    scope=BotCommandScopeChat(chat_id=admin_id),
                )
            except Exception as exc:
                logger.debug("Could not delete private commands for admin %s: %s", admin_id, exc)

        for chat_id, admin_id in sorted(group_admins - self._synced_group_admins):
            try:
                await bot.set_my_commands(
                    ADMIN_GROUP_COMMANDS,
                    scope=BotCommandScopeChatMember(chat_id=chat_id, user_id=admin_id),
                )
            except Exception as exc:
                logger.debug(
                    "Could not set group commands for admin %s in chat %s: %s",
                    admin_id,
                    chat_id,
                    exc,
                )

        for chat_id, admin_id in sorted(self._synced_group_admins - group_admins):
            try:
                await bot.delete_my_commands(
                    scope=BotCommandScopeChatMember(chat_id=chat_id, user_id=admin_id),
                )
            except Exception as exc:
                logger.debug(
                    "Could not delete group commands for admin %s in chat %s: %s",
                    admin_id,
                    chat_id,
                    exc,
                )

        self._synced_private_admins = private_admins
        self._synced_group_admins = group_admins

    @staticmethod
    async def _sync_global_scopes(bot: Bot) -> None:
        try:
            await bot.set_my_commands(
                USER_PRIVATE_COMMANDS,
                scope=BotCommandScopeDefault(),
            )
            await bot.set_my_commands(
                USER_PRIVATE_COMMANDS,
                scope=BotCommandScopeAllPrivateChats(),
            )
            await bot.set_my_commands(
                [],
                scope=BotCommandScopeAllGroupChats(),
            )
            await bot.delete_my_commands(
                scope=BotCommandScopeAllChatAdministrators(),
            )
        except Exception as exc:
            logger.warning("Failed to sync global bot commands: %s", exc)
