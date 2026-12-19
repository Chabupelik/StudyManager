from __future__ import annotations

from aiogram import Router, types
from aiogram.filters import Command, CommandObject, CommandStart

from tgbot.schemas.response import BotReply
from tgbot.services.admin_service import AdminService
from tgbot.services.report_service import ReportService

router = Router(name="common_commands")


@router.message(CommandStart())
async def start_command(
    message: types.Message, command: CommandObject, report_service: ReportService
) -> BotReply:
    return await report_service.handle_start(
        message.from_user.id if message.from_user else 0, command.args
    )


@router.message(Command("help"))
async def help_command(message: types.Message, admin_service: AdminService) -> BotReply:
    return admin_service.help_reply(
        message.from_user.id if message.from_user else 0,
        message.chat.id,
    )
