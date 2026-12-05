from __future__ import annotations

from aiogram import Router, types
from aiogram.filters import Command

from tgbot.schemas.response import BotReply
from tgbot.services.admin_service import AdminService

router = Router(name="admin_commands")


@router.message(Command("vk_names"))
async def vk_names_command(
    message: types.Message, admin_service: AdminService
) -> BotReply:
    return await admin_service.check_vk_names(
        message.from_user.id if message.from_user else 0, message.chat.id
    )


@router.message(Command("clear_media"))
async def clear_media_command(
    message: types.Message, admin_service: AdminService
) -> BotReply | None:
    return await admin_service.clear_media(
        message.bot,
        message.from_user.id if message.from_user else 0,
        message.chat.id,
        message.reply_to_message.message_id if message.reply_to_message else None,
    )
